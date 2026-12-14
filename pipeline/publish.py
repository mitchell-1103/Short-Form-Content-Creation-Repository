"""Upload an approved job's video to YouTube as a Short (YouTube Data API v3).

    python pipeline/publish.py --auth               # once: sign in to your channel in the browser
    python pipeline/publish.py --job job-0001 --dry-run   # show the title/description, upload nothing
    python pipeline/publish.py --job job-0001       # upload (only if the job is "approved")
    python pipeline/publish.py --all-approved       # upload every approved job

Rules (CLAUDE.md, .claude/agents/publisher.md):
- Acts only on jobs whose status is "approved". It never sets "approved" itself.
- Privacy is private unless YOUTUBE_PRIVACY in .env says otherwise.
- Title, description and hashtags come from scripts/<id>.json. Every credit_line from
  assets/<id>/sources.json with credit_required true is appended, with its license URL.
- Success: stage publish, status done, video id saved. Failure: stage publish, status failed,
  error in logs. Clicking Approve again in the dashboard retries.
- Credentials are read from files named in .env and are never printed.
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobrecord  # noqa: E402

REPO = jobrecord.REPO
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
PRIVACY_VALUES = ("private", "unlisted", "public")
DISCLAIMER = "This is information, not financial advice."
TITLE_MAX = 100          # YouTube limit
DESCRIPTION_MAX = 5000   # YouTube limit (bytes)
TAGS_MAX = 500           # YouTube limit for all tags together
RETRY_STATUS = {500, 502, 503, 504}
MAX_RETRIES = 5


class PublishError(Exception):
    pass


# --------------------------------------------------------------------------
# Settings
# --------------------------------------------------------------------------

def load_env(root: Path) -> None:
    """Read KEY=value lines from .env into os.environ (values already set win)."""
    path = root / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def settings(root: Path) -> dict:
    def path_of(var, default):
        p = Path(os.environ.get(var) or default).expanduser()
        return p if p.is_absolute() else root / p
    privacy = (os.environ.get("YOUTUBE_PRIVACY") or "private").strip().lower()
    if privacy not in PRIVACY_VALUES:
        raise PublishError(f"YOUTUBE_PRIVACY must be one of {', '.join(PRIVACY_VALUES)}, not {privacy!r}")
    return {
        "client_secrets": path_of("YOUTUBE_CLIENT_SECRETS_FILE", "client_secret.json"),
        "token": path_of("YOUTUBE_TOKEN_FILE", "token-youtube.json"),
        "privacy": privacy,
        "category": (os.environ.get("YOUTUBE_CATEGORY_ID") or "27").strip(),
    }


# --------------------------------------------------------------------------
# Metadata from the script and sources
# --------------------------------------------------------------------------

def _clean(text: str) -> str:
    # YouTube rejects "<" and ">" in titles and descriptions.
    return str(text).replace("<", "").replace(">", "").strip()


def hashtags_of(script: dict) -> list[str]:
    raw = script.get("hashtags") or []
    if isinstance(raw, str):
        raw = raw.replace(",", " ").split()
    tags, seen = [], set()
    for t in raw:
        t = "#" + str(t).strip().lstrip("#").replace(" ", "")
        if len(t) > 1 and t.lower() not in seen:
            seen.add(t.lower())
            tags.append(t)
    if "#shorts" not in seen:
        tags.append("#shorts")
    return tags


def credit_lines(sources) -> list[str]:
    if isinstance(sources, dict):
        sources = sources.get("assets", [])
    lines, seen = [], set()
    for s in sources or []:
        if not isinstance(s, dict) or not s.get("credit_required"):
            continue
        line = (s.get("credit_line") or "").strip()
        if not line:
            raise PublishError(f"sources.json: {s.get('file')} needs credit but has no credit_line")
        if s.get("license_url"):
            line += f" ({s['license_url']})"
        elif s.get("source_url"):
            line += f" ({s['source_url']})"
        if line not in seen:
            seen.add(line)
            lines.append(_clean(line))
    return lines


def build_metadata(root: Path, job_id: str, cfg: dict) -> dict:
    script_path = root / "scripts" / f"{job_id}.json"
    if not script_path.exists():
        raise PublishError(f"missing {script_path.relative_to(root)}")
    script = jobrecord.read_json(script_path)
    title = _clean(script.get("title") or "")
    if not title:
        raise PublishError(f"{script_path.relative_to(root)} has no title")
    if len(title) > TITLE_MAX:
        raise PublishError(f"title is {len(title)} characters; YouTube allows {TITLE_MAX}")

    tags = hashtags_of(script)
    sources_path = root / "assets" / job_id / "sources.json"
    credits = credit_lines(jobrecord.read_json(sources_path)) if sources_path.exists() else []

    parts = [_clean(script.get("description") or ""), " ".join(tags)]
    if DISCLAIMER.lower() not in parts[0].lower():
        parts.append(DISCLAIMER)
    if credits:
        parts.append("Credits:\n" + "\n".join(credits))
    description = "\n\n".join(p for p in parts if p)
    if len(description.encode("utf-8")) > DESCRIPTION_MAX:
        raise PublishError(f"description is over YouTube's {DESCRIPTION_MAX}-byte limit")

    plain_tags, total = [], 0
    for t in tags:
        t = t.lstrip("#")
        if total + len(t) + 1 > TAGS_MAX:
            break
        plain_tags.append(t)
        total += len(t) + 1

    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": plain_tags,
            "categoryId": cfg["category"],
        },
        "status": {
            "privacyStatus": cfg["privacy"],
            "selfDeclaredMadeForKids": False,
        },
    }


# --------------------------------------------------------------------------
# Google auth and upload
# --------------------------------------------------------------------------

def authorize(cfg: dict) -> None:
    """One-time browser sign-in. Saves a refresh token to the token file."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not cfg["client_secrets"].exists():
        raise PublishError(f"OAuth client file not found: {cfg['client_secrets']} (see dashboard/README.md)")
    flow = InstalledAppFlow.from_client_secrets_file(str(cfg["client_secrets"]), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    cfg["token"].parent.mkdir(parents=True, exist_ok=True)
    cfg["token"].write_text(creds.to_json(), encoding="utf-8")
    os.chmod(cfg["token"], 0o600)
    print(f"Signed in. Token saved to {cfg['token']} (keep it private; it is gitignored).")


def youtube_client(cfg: dict):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    if not cfg["token"].exists():
        raise PublishError("not signed in to YouTube: run `python pipeline/publish.py --auth` first")
    creds = Credentials.from_authorized_user_file(str(cfg["token"]), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:  # message from Google never contains the token itself
                raise PublishError(f"YouTube sign-in expired or was revoked ({type(e).__name__}); "
                                   "run `python pipeline/publish.py --auth` again") from None
            cfg["token"].write_text(creds.to_json(), encoding="utf-8")
        else:
            raise PublishError("YouTube token is invalid: run `python pipeline/publish.py --auth` again")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(youtube, video: Path, body: dict, say=print) -> str:
    """Resumable upload with retries on server errors. Returns the video id."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response, retries = None, 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                say(f"uploaded {int(status.progress() * 100)}%")
        except HttpError as e:
            code = getattr(e.resp, "status", None)
            if code not in RETRY_STATUS or retries >= MAX_RETRIES:
                raise PublishError(f"YouTube API error {code}: {_http_reason(e)}") from None
            retries += 1
        except (ConnectionError, TimeoutError, OSError) as e:
            if retries >= MAX_RETRIES:
                raise PublishError(f"network error: {e}") from None
            retries += 1
        else:
            continue
        wait = min(60, 2 ** retries) + random.random()
        say(f"retrying in {wait:.0f} s (attempt {retries} of {MAX_RETRIES})")
        time.sleep(wait)
    if "id" not in response:
        raise PublishError(f"unexpected YouTube response: {response}")
    return response["id"]


def _http_reason(e) -> str:
    try:
        import json
        err = json.loads(e.content.decode("utf-8"))["error"]
        reasons = ", ".join(x.get("reason", "") for x in err.get("errors", []) if x.get("reason"))
        return f"{err.get('message', '')} [{reasons}]" if reasons else err.get("message", str(e))
    except Exception:
        return str(e)


# --------------------------------------------------------------------------
# Job flow
# --------------------------------------------------------------------------

def publish_job(root: Path, job_id: str, youtube=None, dry_run: bool = False, say=print) -> dict:
    """Upload one approved job and update its record. Returns the record.

    `youtube` is an API client; when None one is built from the saved token.
    """
    job = jobrecord.load(root, job_id)
    if job.get("status") != "approved":
        raise PublishError(f"{job_id} is {job.get('stage')}/{job.get('status')}, not approved: skipped")

    try:
        cfg = settings(root)
        video = root / "output" / f"{job_id}.mp4"
        if not video.exists() or video.stat().st_size == 0:
            raise PublishError(f"missing or empty output/{job_id}.mp4")
        body = build_metadata(root, job_id, cfg)
        if dry_run:
            return {"dry_run": True, "video": str(video), "body": body}
        jobrecord.log(job, f"Publisher: upload started ({cfg['privacy']})")
        jobrecord.save(root, job)
        if youtube is None:
            youtube = youtube_client(cfg)
        video_id = upload(youtube, video, body, say=say)
    except Exception as e:
        if dry_run:
            raise
        msg = str(e) if isinstance(e, PublishError) else f"{type(e).__name__}: {e}"
        job = jobrecord.load(root, job_id)
        jobrecord.set_state(job, "publish", "failed", f"Upload failed: {msg}", level="error")
        jobrecord.save(root, job)
        raise PublishError(msg) from None

    job = jobrecord.load(root, job_id)
    outputs = job.setdefault("outputs", {})
    outputs["youtube_video_id"] = video_id
    outputs["youtube_url"] = f"https://www.youtube.com/shorts/{video_id}"
    outputs["youtube_privacy"] = body["status"]["privacyStatus"]
    jobrecord.set_state(job, "publish", "done",
                        f"Uploaded to YouTube as {video_id} ({body['status']['privacyStatus']})")
    jobrecord.save(root, job)
    return job


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", help="job id, for example job-0001")
    ap.add_argument("--all-approved", action="store_true", help="upload every job whose status is approved")
    ap.add_argument("--auth", action="store_true", help="sign in to YouTube in the browser and save a token")
    ap.add_argument("--dry-run", action="store_true", help="show what would be uploaded; change nothing")
    ap.add_argument("--root", default=str(REPO), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    load_env(root)

    try:
        if a.auth:
            authorize(settings(root))
            return 0
        if a.all_approved:
            ids = [j["id"] for j in jobrecord.list_jobs(root) if j.get("status") == "approved"]
        elif a.job:
            ids = [a.job]
        else:
            ap.error("give --job ID, --all-approved or --auth")
        if not ids:
            print("No approved jobs.")
            return 0
    except PublishError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    failed = 0
    for job_id in ids:
        try:
            result = publish_job(root, job_id, dry_run=a.dry_run)
            if a.dry_run:
                import json
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                print(f"{job_id}: uploaded {result['outputs']['youtube_url']} "
                      f"({result['outputs']['youtube_privacy']})")
        except (PublishError, ValueError, FileNotFoundError) as e:
            failed += 1
            print(f"{job_id}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
