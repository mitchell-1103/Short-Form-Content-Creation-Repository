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


CONFIDENCE = ("direct", "indirect", "estimate")


def check(cid, group, label, state, detail, source, now, url=None, fix=None, confidence="direct") -> dict:
    """label = short name shown on the page; detail = one plain sentence; fix = what to do (only when not ok).

    confidence: direct = asked the source of truth itself; indirect = a record or an unofficial endpoint;
    estimate = a guess from timing. RULE: a light is red (fail) only on direct evidence; anything less is
    capped at amber (warn) so a weak check can never raise a false alarm."""
    assert confidence in CONFIDENCE
    if state == "fail" and confidence != "direct":
        state, detail = "warn", detail + " (not proven: " + confidence + " check)"
    return {"id": cid, "group": group, "label": label, "state": state, "detail": detail, "confidence": confidence,
            "source": source, "checked_at": iso(now), **({"url": url} if url else {}),
            **({"fix": fix} if fix and state != "ok" else {})}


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
        return "ok", f"Not due yet (cron runs {CRON_UTC_HOUR}:00 UTC). Last cron run: {last or 'none seen'}"
    if not today:
        return "fail", f"Today's cron run never started ({CRON_UTC_HOUR}:00 UTC + {CRON_GRACE_MIN} min passed)"
    r = today[0]
    if r["status"] != "completed":
        return "warn", f"Today's cron run is {r['status']}, started {r['started']}"
    if r["conclusion"] == "success":
        return "ok", f"Today's cron run passed, started {r['started']}"
    return "fail", f"Today's cron run {r['conclusion']}, started {r['started']}"


def failed_step(repo, token, run, fetch) -> str | None:
    """Name of the first failed step of a run ("job > step"), straight from GitHub; None if it can't tell."""
    try:
        for j in fetch(repo, f"/actions/runs/{run['id']}/jobs", token).get("jobs", []):
            for st in j.get("steps", []):
                if st.get("conclusion") == "failure":
                    return f"{j.get('name')} > {st.get('name')}"
    except Exception:
        pass
    return None


def issue_check(repo, token, now, runs, fetch) -> dict:
    """Did research open today's 'pick a story' issue (label shorts-job)? Asked of GitHub's issue list."""
    due = now.replace(hour=CRON_UTC_HOUR, minute=0, second=0, microsecond=0)
    url = f"https://github.com/{repo}/issues?q=label%3Ashorts-job"
    try:
        issues = fetch(repo, "/issues?labels=shorts-job&state=all&per_page=5", token)
        if not isinstance(issues, list):
            raise ValueError("unexpected answer")
    except Exception as e:
        return check("issue", "Daily run", "Pick issue", "unknown", f"Could not reach GitHub ({type(e).__name__})",
                     "GitHub API", now, url)
    today = [i for i in issues if (parse(i.get("created_at")) or due) >= due - dt.timedelta(minutes=5)] if now >= due else []
    if today:
        return check("issue", "Daily run", "Pick issue", "ok", f"Issue #{today[0]['number']} opened {today[0]['created_at']}",
                     "GitHub API", now, today[0].get("html_url"))
    if now < due + dt.timedelta(minutes=CRON_GRACE_MIN):
        return check("issue", "Daily run", "Pick issue", "ok", "Not due yet", "GitHub API", now, url)
    auto_ok = any(r.get("trigger") == "schedule" and r.get("conclusion") == "success"
                  and (parse(r["started"]) or due) >= due - dt.timedelta(minutes=5) for r in runs)
    if auto_ok:
        return check("issue", "Daily run", "Pick issue", "fail", "Cron run passed but opened no pick issue today",
                     "GitHub API", now, url, fix="Open the cron run's log, step 'Open the pick issue'")
    return check("issue", "Daily run", "Pick issue", "warn", "No pick issue today (no passing cron run either)",
                 "GitHub API", now, url, fix="Run the Daily Shorts workflow by hand")


def github_checks(repo: str, token: str | None, now: dt.datetime, fetch=github_get) -> tuple[list, list]:
    out, runs = [], []
    try:
        data = fetch(repo, f"/actions/workflows/{WORKFLOW}/runs?per_page=15", token)
        runs = [run_summary(r) for r in data.get("workflow_runs", [])]
    except Exception as e:
        msg = f"Could not reach GitHub ({type(e).__name__})"
        return [check("timer", "Daily run", "Cron run (7 AM ET)", "unknown", msg, "GitHub API", now),
                check("lastrun", "Daily run", "Last workflow run", "unknown", msg, "GitHub API", now)], []
    url = f"https://github.com/{repo}/actions/workflows/{WORKFLOW}"
    st, detail = judge_timer(runs, now)
    out.append(check("timer", "Daily run", "Cron run (7 AM ET)", st, detail, "GitHub API", now, url,
                     fix="Actions > Daily Shorts > Run workflow (starts research now)"))
    out.append(issue_check(repo, token, now, runs, fetch))
    if runs:
        r = runs[0]
        st = ("warn" if r["status"] != "completed" else "ok" if r["conclusion"] == "success" else "fail")
        step = failed_step(repo, token, r, fetch) if st == "fail" else None
        out.append(check("lastrun", "Daily run", "Last workflow run", st,
                         f"{r['who']}: {r['conclusion'] or r['status']}, started {r['started']}"
                         + (f". Failed step: {step}" if step else ""),
                         "GitHub API", now, r["url"], fix="Open the run and read the red step"))
    else:
        out.append(check("lastrun", "Daily run", "Last workflow run", "unknown", "No runs yet", "GitHub API", now, url))
    return out, runs


# --------------------------------------------------------------------------
# YouTube: is the video there, on the right channel, in the right visibility
# --------------------------------------------------------------------------

def oembed_public(video_id: str, opener=urllib.request.urlopen):
    """True/False if YouTube's public oEmbed page serves the video (needs no sign-in); None if it could not ask."""
    # Try the watch URL first (the form oEmbed documents); the /shorts/ form is only a second chance.
    answers = []
    for target in (f"https://www.youtube.com/watch?v={video_id}", f"https://www.youtube.com/shorts/{video_id}"):
        url = f"https://www.youtube.com/oembed?format=json&url={target}"
        try:
            with opener(urllib.request.Request(url, headers={"User-Agent": "shorts-status"}), timeout=20) as r:
                if r.status == 200:
                    return True
                answers.append(None)
        except urllib.error.HTTPError as e:
            answers.append(False if e.code in (401, 403, 404) else None)
        except Exception:
            answers.append(None)
    return False if all(a is False for a in answers) else None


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
            out.append(("onchannel", "warn", f"Not found yet, uploaded {age:.0f} min ago (limit {UPLOAD_WINDOW_MIN} min)"))
        else:
            out.append(("onchannel", "fail", f"YouTube has no video with id {vid}: deleted, wrong account, or never uploaded"))
        return out
    cid = item.get("snippet", {}).get("channelId")
    if channel_id and cid and cid != channel_id:
        out.append(("onchannel", "fail", f"Video is on the wrong channel ({cid})"))
    else:
        seen = parse(item.get("snippet", {}).get("publishedAt"))
        lag = f", appeared {abs((seen - uploaded).total_seconds()) / 60:.0f} min after upload" if seen and uploaded else ""
        us = item.get("status", {}).get("uploadStatus")
        out.append(("onchannel", "ok" if us in ("uploaded", "processed") else "warn",
                    f"Found on the channel, upload {us}{lag}"))
    privacy, pat = item.get("status", {}).get("privacyStatus"), item.get("status", {}).get("publishAt")
    want, why = expected_state(o, now)
    if want == "either":
        out.append(("visibility", "warn", f"{privacy.capitalize()} now; {why}"))
    elif want == "private":
        ok = privacy == "private"
        extra = "" if not o.get("youtube_publish_at") or parse(pat) == parse(o.get("youtube_publish_at")) or o.get("youtube_preview") \
            else f" but YouTube's publish time is {pat}, record says {o.get('youtube_publish_at')}"
        out.append(("visibility", "ok" if ok and not extra else "warn" if ok else "fail",
                    f"{privacy.capitalize()}, as expected ({why}){extra}" if ok and not extra else f"{privacy.capitalize()}, expected private ({why}){extra}"))
    else:
        out.append(("visibility", "ok" if privacy == "public" else "fail",
                    (f"Public, as expected ({why})" if privacy == "public" else
                     f"{privacy.capitalize()}, expected public ({why})")))
    if public is None:
        out.append(("publicpage", "unknown", "Could not reach YouTube's public page"))
    else:
        should = privacy in ("public", "unlisted")
        if public == should:
            out.append(("publicpage", "ok", f"Public page agrees: video is {privacy}"))
        elif should:  # API says public, page says no: could be our query, so only amber
            out.append(("publicpage", "warn", "API says public but the oEmbed page did not confirm it (maybe a lookup limit)"))
        else:
            out.append(("publicpage", "fail", f"API says {privacy} but the public page serves the video"))
    return out


def youtube_checks(jobs: list, now: dt.datetime, yt=None, want_handle: str | None = None, oembed=oembed_public):
    out = []
    G = "YouTube"
    if yt is None:
        return [check("token", G, "YouTube sign-in", "unknown", "No YouTube token available to this check", "YouTube API", now)]
    try:
        chan = yt.channels().list(part="snippet", mine=True).execute()["items"][0]
        handle = chan["snippet"].get("customUrl")
        good = not want_handle or str(handle).lstrip("@").lower() == want_handle.lstrip("@").lower()
        out.append(check("token", G, "YouTube sign-in", "ok" if good else "fail",
                         f"Signed in as {handle}" + ("" if good else f", must be {want_handle}"),
                         "YouTube API", now, fix="Run tools/sign-in-youtube.bat, update YOUTUBE_TOKEN_JSON"))
        channel_id = chan["id"]
    except Exception as e:
        why = "API quota used up" if "quotaExceeded" in str(e) else f"YouTube refused the saved token ({type(e).__name__})"
        return [check("token", G, "YouTube sign-in", "fail", why,
                      "YouTube API", now, fix="Run tools/sign-in-youtube.bat, update YOUTUBE_TOKEN_JSON")]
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
            label = {"onchannel": "on channel", "visibility": "privacy vs publishAt", "publicpage": "public page"}[key]
            fix = {"onchannel": "Open Studio, check the video and the channel", "publicpage": "Open the video link in a private window",
                   "visibility": "Open Studio > Visibility: check publishAt, or YouTube may keep it private until the API audit passes"}[key]
            src = "YouTube public page + API" if key == "publicpage" else "YouTube API"
            c = check(f"{j['id']}:{key}", G, f"{j['id']} {label}", st, detail, src, now,
                      j["outputs"].get("youtube_url"), fix=fix,
                      confidence="indirect" if key == "publicpage" else "direct")
            if key == "publicpage":  # the page re-asks live and compares against what the API said
                c["api_public"] = item.get("status", {}).get("privacyStatus") in ("public", "unlisted")
            out.append(c)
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


STUCK_MIN = 90


def job_checks(jobs: list, now: dt.datetime) -> list:
    """Two lights for the newest job, read from its job record (what the pipeline itself wrote: indirect)."""
    if not jobs:
        return []
    j = jobs[0]
    o, stage, status = j.get("outputs") or {}, j.get("stage"), j.get("status")
    since = parse((j.get("timestamps") or {}).get(f"{stage}_{status}"))
    mins = (now - since).total_seconds() / 60 if since else None
    if status == "failed":
        errs = [l.get("message") for l in j.get("logs", []) if isinstance(l, dict) and l.get("level") == "error"]
        st, d = "fail", f"{stage} failed" + (f": {errs[-1][:70]}" if errs else "")
    elif status in ("running", "queued") and mins is not None and mins > STUCK_MIN:
        st, d = "fail", f"{stage} {status} for {mins:.0f} min (stuck?)"
    elif status == "awaiting":
        st, d = "ok", f"{stage} done, waiting for you"
    else:
        st, d = "ok", f"{stage}: {status}"
    if status == "approved" and stage == "publish" and not o.get("youtube_publish_at"):
        st, d = "warn", "Approved but no publishAt saved"
    if stage == "review" and status == "awaiting" and not o.get("youtube_video_id"):
        st, d = "warn", "Ready, but no private preview was uploaded"
    if stage == "publish" and status == "done" and o.get("youtube_cover_set") is False:
        st, d = "warn", d + "; cover not set"
    out = [check("jobstage", "Job", f"{j['id']} stage", st, d, "job record", now, confidence="indirect",
                 fix="Open the issue / Actions run for this job")]
    fails = [c.get("check") for c in j.get("checks", []) if isinstance(c, dict)
             and (c.get("result") == "fail" or c.get("ok") is False)]
    total = len([c for c in j.get("checks", []) if isinstance(c, dict)])
    if total:
        out.append(check("review", "Job", f"{j['id']} review checks", "fail" if fails else "ok",
                         (f"{len(fails)} of {total} failed: " + ", ".join(str(f) for f in fails[:2])) if fails
                         else f"All {total} reviewer checks passed", "job record", now, confidence="indirect",
                         fix="Read the reviewer notes in the job record"))
    return out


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
    checks = gh + yc + job_checks(jobs, now)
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
