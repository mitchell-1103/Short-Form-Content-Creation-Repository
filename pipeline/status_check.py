"""Direct health checks for the daily Shorts pipeline -> status.json (the "lights" page).

    python pipeline/status_check.py --out _site/status.json            # real checks (needs GITHUB_TOKEN, YouTube token)
    python pipeline/status_check.py --out s.json --no-youtube          # skip the YouTube checks

Every check asks the source itself (GitHub's API, YouTube's API, YouTube's public oEmbed page) and
records WHEN it asked and WHAT it asked. A check that could not ask is "unknown" (grey), never green.
States: ok (green), warn (amber), fail (red), unknown (grey).
Nothing here changes a job or a video; it only reads.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import jobrecord  # noqa: E402

WORKFLOW = "daily-shorts.yml"
CRON_UTC_HOUR = 12          # keep in step with .github/workflows/daily-shorts.yml
CRON_GRACE_MIN = 60         # GitHub's timer can run late; past this the run counts as missed
UPLOAD_WINDOW_MIN = 10      # a fresh upload must show on the channel within this long
PUBLISH_GRACE_MIN = 15      # after publishAt, YouTube may take a few minutes to flip it public
TRIGGER_NAMES = {"schedule": "Automatic (daily timer)", "issue_comment": "Your issue reply",
                 "workflow_dispatch": "Run by hand"}
RANK = {"ok": 0, "unknown": 1, "warn": 2, "fail": 3}


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse(text) -> dt.datetime | None:
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except ValueError:
        return None


def iso(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def check(cid, group, label, state, detail, source, now, url=None) -> dict:
    return {"id": cid, "group": group, "label": label, "state": state, "detail": detail,
            "source": source, "checked_at": iso(now), **({"url": url} if url else {})}


# --------------------------------------------------------------------------
# GitHub: did the daily timer fire, did the runs pass, who started them
# --------------------------------------------------------------------------

def github_get(repo: str, path: str, token: str | None):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}{path}",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "shorts-status",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def run_summary(run: dict) -> dict:
    return {"id": run.get("id"), "trigger": run.get("event"),
            "who": TRIGGER_NAMES.get(run.get("event"), run.get("event")),
            "status": run.get("status"), "conclusion": run.get("conclusion"),
            "started": run.get("run_started_at") or run.get("created_at"), "url": run.get("html_url")}


def judge_timer(runs: list, now: dt.datetime) -> tuple[str, str]:
    """Did today's automatic run happen? Pure function of the run list and the clock."""
    due = now.replace(hour=CRON_UTC_HOUR, minute=0, second=0, microsecond=0)
    auto = [r for r in runs if r.get("trigger") == "schedule"]
    today = [r for r in auto if (parse(r["started"]) or due) >= due - dt.timedelta(minutes=5)] if now >= due else []
    if now < due + dt.timedelta(minutes=CRON_GRACE_MIN) and not today:
        last = auto[0]["started"] if auto else None
        return "ok", f"Not due yet (runs at {CRON_UTC_HOUR}:00 UTC). Last automatic run: {last or 'none seen'}"
    if not today:
        return "fail", (f"No automatic run has started since {CRON_UTC_HOUR}:00 UTC today. "
                        "GitHub's timer can skip or run late; start it by hand if needed")
    r = today[0]
    if r["status"] != "completed":
        return "warn", f"Today's automatic run is {r['status']} (started {r['started']})"
    if r["conclusion"] == "success":
        return "ok", f"Today's automatic run finished OK (started {r['started']})"
    return "fail", f"Today's automatic run ended '{r['conclusion']}' (started {r['started']})"


def github_checks(repo: str, token: str | None, now: dt.datetime, fetch=github_get) -> tuple[list, list]:
    out, runs = [], []
    try:
        data = fetch(repo, f"/actions/workflows/{WORKFLOW}/runs?per_page=15", token)
        runs = [run_summary(r) for r in data.get("workflow_runs", [])]
    except Exception as e:
        msg = f"could not ask GitHub ({type(e).__name__}: {e})"
        return [check("timer", "Daily run", "Daily timer fired", "unknown", msg, "GitHub API", now),
                check("lastrun", "Daily run", "Latest run result", "unknown", msg, "GitHub API", now)], []
    url = f"https://github.com/{repo}/actions/workflows/{WORKFLOW}"
    st, detail = judge_timer(runs, now)
    out.append(check("timer", "Daily run", "Daily timer fired (7 AM ET)", st, detail, "GitHub API", now, url))
    if runs:
        r = runs[0]
        st = ("warn" if r["status"] != "completed" else "ok" if r["conclusion"] == "success" else "fail")
        out.append(check("lastrun", "Daily run", "Latest run result", st,
                         f"{r['who']}: {r['status']}{'/' + str(r['conclusion']) if r['conclusion'] else ''}, started {r['started']}",
                         "GitHub API", now, r["url"]))
    else:
        out.append(check("lastrun", "Daily run", "Latest run result", "unknown", "No runs yet", "GitHub API", now, url))
    return out, runs


# --------------------------------------------------------------------------
# YouTube: is the video there, on the right channel, in the right visibility
# --------------------------------------------------------------------------

def oembed_public(video_id: str, opener=urllib.request.urlopen):
    """True/False if YouTube's public oEmbed page serves the video (needs no sign-in); None if it could not ask."""
    url = f"https://www.youtube.com/oembed?format=json&url=https://www.youtube.com/shorts/{video_id}"
    try:
        with opener(urllib.request.Request(url, headers={"User-Agent": "shorts-status"}), timeout=20) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        return False if e.code in (401, 403, 404) else None
    except Exception:
        return None


def expected_state(job_outputs: dict, now: dt.datetime) -> tuple[str, str | None]:
    """What privacy the video SHOULD have right now: ('private'|'public', why)."""
    at = parse(job_outputs.get("youtube_publish_at"))
    if job_outputs.get("youtube_preview") or not at:
        return "private", "preview waiting for your approve" if job_outputs.get("youtube_preview") else "no publish time set"
    if now < at:
        return "private", f"scheduled to go public {iso(at)}"
    if now < at + dt.timedelta(minutes=PUBLISH_GRACE_MIN):
        return "either", "publish time just passed; YouTube may take a few minutes"
    return "public", f"publish time {iso(at)} has passed"


def judge_video(job: dict, item: dict | None, public: bool | None, channel_id: str | None, now: dt.datetime):
    """Three lights for one video: on channel, visibility, public-page agrees. item = videos.list result or None."""
    o = job.get("outputs") or {}
    vid = o.get("youtube_video_id")
    uploaded = parse(o.get("youtube_uploaded_at"))
    out = []
    if item is None:
        age = (now - uploaded).total_seconds() / 60 if uploaded else None
        if age is not None and age <= UPLOAD_WINDOW_MIN:
            out.append(("onchannel", "warn", f"Not visible yet, uploaded {age:.0f} min ago (window {UPLOAD_WINDOW_MIN} min)"))
        else:
            out.append(("onchannel", "fail", "YouTube does not know this video id: deleted, wrong account, or never uploaded"))
        return out
    cid = item.get("snippet", {}).get("channelId")
    if channel_id and cid and cid != channel_id:
        out.append(("onchannel", "fail", f"Video is on a different channel ({cid})"))
    else:
        seen = parse(item.get("snippet", {}).get("publishedAt"))
        lag = f", appeared {abs((seen - uploaded).total_seconds()) / 60:.0f} min after upload" if seen and uploaded else ""
        us = item.get("status", {}).get("uploadStatus")
        out.append(("onchannel", "ok" if us in ("uploaded", "processed") else "warn",
                    f"On the channel, upload status '{us}'{lag}"))
    privacy, pat = item.get("status", {}).get("privacyStatus"), item.get("status", {}).get("publishAt")
    want, why = expected_state(o, now)
    if want == "either":
        out.append(("visibility", "warn", f"Is {privacy}; {why}"))
    elif want == "private":
        ok = privacy == "private"
        extra = "" if not o.get("youtube_publish_at") or parse(pat) == parse(o.get("youtube_publish_at")) or o.get("youtube_preview") \
            else f" but YouTube's publish time is {pat}, record says {o.get('youtube_publish_at')}"
        out.append(("visibility", "ok" if ok and not extra else "warn" if ok else "fail",
                    f"Is {privacy}, expected private ({why}){extra}"))
    else:
        out.append(("visibility", "ok" if privacy == "public" else "fail",
                    f"Is {privacy}, expected public ({why})" + ("" if privacy == "public" else
                    ". If it stays private after publish time, YouTube may be locking it until the API audit passes")))
    if public is None:
        out.append(("publicpage", "unknown", "Could not ask YouTube's public page"))
    else:
        should = privacy in ("public", "unlisted")
        out.append(("publicpage", "ok" if public == should else "fail",
                    f"Public page {'serves' if public else 'does not serve'} the video; API says {privacy}"))
    return out


def youtube_checks(jobs: list, now: dt.datetime, yt=None, want_handle: str | None = None, oembed=oembed_public):
    out = []
    G = "YouTube"
    if yt is None:
        return [check("token", G, "Sign-in works", "unknown", "No YouTube sign-in available to this check", "YouTube API", now)]
    try:
        chan = yt.channels().list(part="snippet", mine=True).execute()["items"][0]
        handle = chan["snippet"].get("customUrl")
        good = not want_handle or str(handle).lstrip("@").lower() == want_handle.lstrip("@").lower()
        out.append(check("token", G, "Sign-in works, right channel", "ok" if good else "fail",
                         f"Signed in as {chan['snippet'].get('title')} ({handle})" + ("" if good else f", expected {want_handle}"),
                         "YouTube API", now))
        channel_id = chan["id"]
    except Exception as e:
        return [check("token", G, "Sign-in works, right channel", "fail",
                      f"YouTube refused the saved sign-in ({type(e).__name__}); sign in again with tools/sign-in-youtube.bat",
                      "YouTube API", now)]
    with_video = [j for j in jobs if (j.get("outputs") or {}).get("youtube_video_id")]
    ids = [j["outputs"]["youtube_video_id"] for j in with_video]
    items = {}
    if ids:
        try:
            resp = yt.videos().list(part="snippet,status", id=",".join(ids)).execute()
            items = {i["id"]: i for i in resp.get("items", [])}
        except Exception as e:
            out.append(check("videos", G, "Video lookup", "unknown", f"videos.list failed ({type(e).__name__})", "YouTube API", now))
            return out
    for j in with_video:
        vid = j["outputs"]["youtube_video_id"]
        item = items.get(vid)
        for key, st, detail in judge_video(j, item, oembed(vid) if item else None, channel_id, now):
            label = {"onchannel": "On the channel", "visibility": "Right visibility", "publicpage": "Public page agrees"}[key]
            src = "YouTube public page + API" if key == "publicpage" else "YouTube API"
            out.append(check(f"{j['id']}:{key}", G, f"{j['id']} · {label}", st, detail, src, now,
                             j["outputs"].get("youtube_url")))
    return out


# --------------------------------------------------------------------------
# Jobs and the whole report
# --------------------------------------------------------------------------

def load_jobs(root: Path, limit: int = 4) -> list:
    jobs = []
    for p in sorted((root / "jobs").glob("job-*.json")):
        try:
            jobs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    jobs.sort(key=lambda j: j.get("created_at") or "", reverse=True)
    return jobs[:limit]


def needs_you(job: dict, repo: str) -> str | None:
    o, stage, status = job.get("outputs") or {}, job.get("stage"), job.get("status")
    if stage == "research" and status == "awaiting":
        return "Pick a story: reply `pick N` on the issue"
    if stage == "review" and status == "awaiting":
        return "Watch the private preview, then reply `approve` or `reject` on the issue"
    if stage == "publish" and status == "failed":
        return "Upload failed: reply `approve` again to retry"
    return None


def job_rows(jobs: list, repo: str) -> list:
    rows = []
    for j in jobs:
        o = j.get("outputs") or {}
        st = "fail" if j.get("status") == "failed" else "warn" if j.get("status") in ("awaiting", "approved") else "ok"
        issue = o.get("github_issue")
        rows.append({"id": j.get("id"), "topic": j.get("topic"), "stage": j.get("stage"), "status": j.get("status"),
                     "state": st, "needs_you": needs_you(j, repo),
                     "issue_url": f"https://github.com/{repo}/issues/{issue}" if issue else None,
                     "youtube_url": o.get("youtube_url"), "publish_at": o.get("youtube_publish_at"),
                     "updated": (j.get("timestamps") or {}).get(f"{j.get('stage')}_{j.get('status')}")})
    return rows


def overall(checks: list) -> str:
    return max((c["state"] for c in checks), key=lambda s: RANK[s], default="unknown")


def build_report(root: Path, repo: str, now: dt.datetime, token=None, yt=None, want_handle=None,
                 fetch=github_get, oembed=oembed_public) -> dict:
    jobs = load_jobs(root)
    gh, runs = github_checks(repo, token, now, fetch)
    yc = youtube_checks(jobs, now, yt, want_handle, oembed)
    checks = gh + yc
    return {"generated_at": iso(now), "repo": repo, "overall": overall(checks), "checks": checks,
            "runs": runs[:8], "jobs": job_rows(jobs, repo),
            "note": "Each light says when it asked and whom. The page marks a snapshot STALE after 45 minutes."}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True)
    ap.add_argument("--root", default=str(HERE.parent))
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "mitchell-1103/Short-Form-Content-Creation-Repository"))
    ap.add_argument("--no-youtube", action="store_true")
    a = ap.parse_args(argv)
    root = Path(a.root)
    yt, handle = None, None
    if not a.no_youtube:
        try:
            import publish
            cfg = publish.settings(root)
            handle = cfg.get("channel_handle")
            yt = publish.youtube_client(cfg)
        except Exception as e:
            print(f"YouTube checks skipped: {e}", file=sys.stderr)
    report = build_report(root, a.repo, now_utc(), os.environ.get("GITHUB_TOKEN"), yt, handle)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"overall: {report['overall']}; " + ", ".join(f"{c['id']}={c['state']}" for c in report["checks"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
