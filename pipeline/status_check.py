"""Direct health checks for the daily Shorts pipeline -> status.json (the "lights" page).

    python pipeline/status_check.py --out _site/status.json            # real checks (needs GITHUB_TOKEN, YouTube token)
    python pipeline/status_check.py --out s.json --no-youtube          # skip the YouTube checks

Every check asks the source itself (GitHub's API, YouTube's API, YouTube's public oEmbed page) and
records WHEN it asked and WHAT it asked. A check that could not ask is "unknown" (yellow), never green; a guess is pink.
States: ok, guess, unknown, warn, fail (see RANK).
Nothing here changes a job or a video; it only reads.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import flowstep  # noqa: E402
import youtube_limit  # noqa: E402
import jobrecord  # noqa: E402

WORKFLOW = "daily-shorts.yml"
CRON_UTC_HOUR = 12          # keep in step with .github/workflows/daily-shorts.yml
CRON_GRACE_MIN = 60         # GitHub's timer can run late; past this the run counts as missed
UPLOAD_WINDOW_MIN = 10      # a fresh upload must show on the channel within this long
PUBLISH_GRACE_MIN = 15      # after publishAt, YouTube may take a few minutes to flip it public
TRIGGER_NAMES = {"schedule": "Automatic (daily timer)", "issue_comment": "Your issue reply",
                 "workflow_dispatch": "Run by hand"}
# States: info grey (calm note, never counted) | ok green | guess pink (probably fine, not verified) | unknown yellow (could not reach the source)
#         | warn amber (needs a look) | fail red (broken, direct evidence)
RANK = {"info": 0, "ok": 0, "guess": 1, "unknown": 2, "warn": 3, "fail": 4}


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


def check(cid, group, label, state, detail, source, now, url=None, fix=None, confidence="direct", word=None) -> dict:
    """label = short name shown on the page; detail = one plain sentence; fix = what to do (only when not ok).

    confidence: direct = asked the source of truth itself; indirect = a record or an unofficial endpoint;
    estimate = a guess from timing. RULE: a light is red (fail) only on direct evidence; anything less is
    capped at amber (warn) so a weak check can never raise a false alarm."""
    assert confidence in CONFIDENCE
    if state == "fail" and confidence != "direct":
        state, detail = "warn", detail + " (not proven: " + confidence + " check)"
    return {"id": cid, "group": group, "label": label, "state": state, "detail": detail, "confidence": confidence,
            "source": source, "checked_at": iso(now), **({"url": url} if url else {}),
            **({"fix": fix} if fix and state not in ("ok", "guess", "info") else {}),
            **({"word": word} if word else {})}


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


BACKUP_START_MIN = 20       # the "7 AM Daily Shorts starter" dispatches the run at ~12:07 UTC when GitHub's cron did not.
                            # A dispatch inside [due, due+20 min] is that backup (or Mitch's tap): it IS today's run, not a skipped one.


DAY_START_HOURS_BEFORE_DUE = 7   # "today" for a job = since midnight New York (05:00 UTC in winter), so a pick list made before 7 AM still counts


def todays_job(jobs: list, now: dt.datetime) -> dict | None:
    """The newest job created today whose research finished (a pick list exists, or it is further along), else None.
    This is the real answer to "did today's research happen?": it does not care WHO started the run (GitHub's timer, the
    backup starter, a tap) and a later duplicate run that failed cannot undo it."""
    due = now.replace(hour=CRON_UTC_HOUR, minute=0, second=0, microsecond=0)
    start = due - dt.timedelta(hours=DAY_START_HOURS_BEFORE_DUE)
    if now < start:
        start -= dt.timedelta(days=1)
    for j in sorted(jobs, key=lambda j: j.get("created_at") or "", reverse=True):
        made = parse(j.get("created_at"))
        if jobrecord.mode(j) == "auto":
            continue   # the automatic video has its own light (auto_check); it is not the Daily's research
        if made and made >= start and (j.get("stage") != "research" or j.get("status") in ("awaiting", "done")):
            return j
    return None


def judge_timer(runs: list, now: dt.datetime, job: dict | None = None) -> tuple[str, str]:
    """Did today's research happen? Judged by OUTCOME first (job = todays_job): if today's job exists and is past research
    it is green, whoever started it. Otherwise by the run list: GitHub's 7 AM cron, or the backup starter right after it."""
    due = now.replace(hour=CRON_UTC_HOUR, minute=0, second=0, microsecond=0)
    since = due - dt.timedelta(minutes=5)
    if job:
        via = ("GitHub's 7 AM timer" if any(r.get("trigger") == "schedule" and (parse(r["started"]) or due) >= since for r in runs)
               else "the backup starter" if any(r.get("trigger") == "workflow_dispatch" and since <= (parse(r["started"]) or due) <= due + dt.timedelta(minutes=BACKUP_START_MIN) for r in runs)
               else "a run started outside the 7 AM slot")
        return "ok", f"Today's research ran: {job.get('id')} ({via}). Later failed or duplicate runs do not change that."
    auto = [r for r in runs if r.get("trigger") == "schedule"]
    today = [r for r in auto if (parse(r["started"]) or due) >= since] if now >= due else []
    backup = False
    if not today and now >= due:   # no cron run: a dispatch in the first minutes after 7 AM counts as today's run
        today = [r for r in runs if r.get("trigger") == "workflow_dispatch"
                 and since <= (parse(r["started"]) or due) <= due + dt.timedelta(minutes=BACKUP_START_MIN)]
        backup = bool(today)
    who = "backup start" if backup else "auto-run"
    hand = [r for r in runs if r.get("trigger") == "workflow_dispatch" and (parse(r["started"]) or due) >= since] \
        if now >= due else []
    if not today:
        if now < due + dt.timedelta(minutes=CRON_GRACE_MIN):
            return "ok", "Not due yet. It runs every day at 7 AM ET."
        if hand:
            return "warn", f"The 7 AM auto-run was skipped today. You ran it by hand at {hand[-1]['started']}."
        return "fail", "The 7 AM auto-run did not start today (GitHub skipped it)."
    r = today[0]
    if r["conclusion"] == "cancelled":
        return "warn", f"Today's {who} was cancelled (started {r['started']})."
    if r["status"] != "completed":
        return "warn", f"Today's {who} is {r['status'].replace('_', ' ')} (started {r['started']})."
    if r["conclusion"] == "success":
        return "ok", f"Today's {who} passed (started {r['started']})." + (" GitHub's timer was late, the backup starter covered it." if backup else "")
    return "fail", f"Today's {who} ended '{r['conclusion']}' (started {r['started']})."


TIMER_FIX = {"MISSED": "Tap 'Start research now' (top bar). GitHub dropped today's 7 AM timer; nothing else to repair",
             "SKIPPED": "Nothing needed today. Tomorrow's 7 AM run is the next test.",
             "RUNNING": "Wait for it to finish (a few minutes)",
             "CANCELLED": "Nothing needed if you cancelled it. Otherwise tap 'Start research now' (top bar)",
             "FAILED": "Tap 'Start research now' (top bar) to run it again"}


def timer_word(state: str, detail: str) -> str:
    if state == "ok":
        return "DONE" if "research ran" in detail else ("BACKUP OK" if "backup" in detail else "ON TIME") if "passed" in detail else "WAITING"
    if "cancelled" in detail:
        return "CANCELLED"
    if "skipped" in detail:
        return "SKIPPED"
    return {"warn": "RUNNING", "fail": "MISSED"}.get(state, "?")


# A run that did nothing is not a failure: every job skipped = a comment that is not a workflow command (e.g. on a pull
# request or a non-shorts issue, which GitHub also reports as issue_comment), cancelled = someone stopped it on purpose.
NOT_A_RESULT = ("skipped", "cancelled", "neutral")


def last_real_run(runs: list):
    """Newest run that actually did something, else None."""
    return next((r for r in runs if r.get("conclusion") not in NOT_A_RESULT), None)


def guard_fix(fix, cur: dict | None, today: dict | None):
    """Every suggested fix is checked against the step the video is at NOW. 'Start research now' starts a second copy of the
    run, so it is only advice when today's job is not in flight (steps 2 to 7). The page applies the same rule (guardFix)."""
    if fix and "Start research now" in fix and cur and today and cur.get("job") == today.get("id") \
            and 2 <= int(cur.get("step") or 0) <= 7 and cur.get("who") != "ended":
        return (f"Nothing to do for this tile: {cur.get('title') or cur.get('job')} is already at step {cur['step']} of 8 ({cur.get('label')}). "
                "Starting research now would run a second copy. To start over: Restart workflow > From the very beginning")
    return fix


def run_fix(step: str | None, job: dict | None = None) -> str:
    """One exact action for a failed run, from the failed step's name. Never tells you to start new research while
    today's job exists: that would create a second run next to it."""
    s = (step or "").lower()
    if job and ("research" in s or "pick" in s):
        return "Nothing to do: today's job is fine. If you want a different story, Restart workflow > From the very beginning"
    if "preview" in s or "upload" in s or "youtube" in s:
        return "Reply `retry` on the job's issue. If it fails again, the YouTube sign-in tile will say if the token is the problem"
    if "research" in s or "pick" in s:
        return "Tap 'Start research now' (top bar) to run research again"
    if "build" in s or "gate" in s or "helpful" in s:
        return "Reply `retry` on the job's issue (or tap Retry above) to rebuild"
    return "Reply `retry` on the job's issue. If it fails again, tell Claude: 'Daily Shorts failed at " + (step or "an unknown step") + "'"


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


def issue_check(repo, token, now, runs, fetch, job: dict | None = None) -> dict:
    """Did research open today's 'pick a story' issue (label shorts-job)? Asked of GitHub's issue list."""
    due = now.replace(hour=CRON_UTC_HOUR, minute=0, second=0, microsecond=0)
    url = f"https://github.com/{repo}/issues?q=label%3Ashorts-job"
    try:
        issues = fetch(repo, "/issues?labels=shorts-job&state=all&per_page=5", token)
        if not isinstance(issues, list):
            raise ValueError("unexpected answer")
    except Exception as e:
        return check("issue", "Daily run", "Pick issue", "unknown", f"Could not reach GitHub ({type(e).__name__})",
                     "GitHub API", now, url, fix="Nothing to do: GitHub did not answer this check. It asks again in 10 min")
    today = [i for i in issues if (parse(i.get("created_at")) or due) >= due - dt.timedelta(minutes=5)] if now >= due else []
    jissue = ((job or {}).get("outputs") or {}).get("github_issue")
    if job and jissue:   # today's job has its own issue: that is the pick issue, whatever time it was opened
        return check("issue", "Daily run", "Pick issue", "ok", f"Issue #{jissue} is today's pick issue ({job.get('id')})",
                     "GitHub API", now, f"https://github.com/{repo}/issues/{jissue}")
    if today:
        return check("issue", "Daily run", "Pick issue", "ok", f"Issue #{today[0]['number']} opened {today[0]['created_at']}",
                     "GitHub API", now, today[0].get("html_url"))
    if now < due + dt.timedelta(minutes=CRON_GRACE_MIN):
        return check("issue", "Daily run", "Pick issue", "ok", "Not due yet.", "GitHub API", now, url)
    auto_ok = any(r.get("trigger") == "schedule" and r.get("conclusion") == "success"
                  and (parse(r["started"]) or due) >= due - dt.timedelta(minutes=5) for r in runs) \
        or any(r.get("trigger") == "workflow_dispatch" and r.get("conclusion") == "success"
               and due - dt.timedelta(minutes=5) <= (parse(r["started"]) or due) <= due + dt.timedelta(minutes=BACKUP_START_MIN) for r in runs)
    if auto_ok:
        return check("issue", "Daily run", "Pick issue", "fail", "The auto-run passed but opened no pick issue",
                     "GitHub API", now, url, fix="Tap 'Start research now' (top bar). Today's run ended without a pick list")
    return check("issue", "Daily run", "Pick issue", "warn", "No pick issue today (no passing auto-run)",
                 "GitHub API", now, url, fix="Tap 'Start research now' (top bar) to get today's pick list")


def auto_check(jobs: list, now: dt.datetime) -> dict:
    """The automatic daily video (Mitch, 2026-12-30): is today's one on its way or out? Read from the job records, so
    indirect (never red). Before 10:20 AM New York nothing is due; after it, no automatic video today is a warning."""
    from zoneinfo import ZoneInfo
    local = now.astimezone(ZoneInfo("America/New_York"))
    today = local.strftime("%Y-%m-%d")
    mine = [j for j in jobs if jobrecord.mode(j) == "auto" and (j.get("inputs") or {}).get("research_date") == today]
    label = "Auto daily video"
    if mine:
        j = sorted(mine, key=lambda j: j.get("created_at") or "")[-1]
        d = flowstep.daily_step(j, now)
        if d["who"] == "failed":
            return check("auto_daily", "Daily run", label, "warn", f"{j['id']}: {d['label']}. {d['next']}", "job record", now,
                         fix="Nothing to press: it tries once more today, then tomorrow", confidence="indirect")
        return check("auto_daily", "Daily run", label, "ok", f"{j['id']} is at step {d['step']} of 8: {d['label']}", "job record", now, confidence="indirect")
    if local.hour + local.minute / 60 < 16.5 + 0.4:
        return check("auto_daily", "Daily run", label, "ok", "Not due yet: it starts building at 4:30 PM New York time, after the market close", "job record", now, confidence="indirect")
    return check("auto_daily", "Daily run", label, "warn", "No automatic video has started today (it should start at 4:30 PM New York time)",
                 "job record", now, fix="Start it from the video menu, or check the 4:30 PM starter", confidence="indirect")


def github_checks(repo: str, token: str | None, now: dt.datetime, fetch=github_get, jobs: list | None = None) -> tuple[list, list]:
    out, runs = [], []
    try:
        data = fetch(repo, f"/actions/workflows/{WORKFLOW}/runs?per_page=15", token)
        runs = [run_summary(r) for r in data.get("workflow_runs", [])]
    except Exception as e:
        msg = f"Could not reach GitHub ({type(e).__name__})."
        fix_gh = "Nothing to do: GitHub did not answer this check. It asks again in 10 min"
        return [check("timer", "Daily run", "7 AM auto-run", "unknown", msg, "GitHub API", now, fix=fix_gh),
                check("lastrun", "Daily run", "Last workflow run", "unknown", msg, "GitHub API", now, fix=fix_gh)], []
    url = f"https://github.com/{repo}/actions/workflows/{WORKFLOW}"
    today = todays_job(jobs or [], now)
    st, detail = judge_timer(runs, now, today)
    out.append(check("timer", "Daily run", "7 AM auto-run", st, detail, "GitHub API", now, url,
                     fix=TIMER_FIX[timer_word(st, detail)] if timer_word(st, detail) in TIMER_FIX else TIMER_FIX["MISSED"],
                     word=timer_word(st, detail)))
    out.append(issue_check(repo, token, now, runs, fetch, today))
    out.append(auto_check(jobs or [], now))
    r = last_real_run(runs)
    if runs and r:
        st = ("warn" if r["status"] != "completed" else "ok" if r["conclusion"] == "success" else "fail")
        step = failed_step(repo, token, r, fetch) if st == "fail" else None
        detail = (f"{r['who']}: {r['conclusion'] or r['status']}, started {r['started']}" + (f". It broke at: {step}" if step else ""))
        fix = run_fix(step, today) if st == "fail" else "Wait for it to finish (a few minutes)" if st == "warn" else None
        made = parse((today or {}).get("created_at"))
        if st == "fail" and today and (step or "").lower().startswith("research") and made and (parse(r["started"]) or made) > made:
            # a research run that started AFTER today's job already existed is a late duplicate: it cannot hurt that job
            st, fix = "ok", None
            detail = f"A late duplicate research run failed at '{step}' ({r['started']}), but {today.get('id')} was already made and is not affected."
        c = check("lastrun", "Daily run", "Last workflow run", st, detail, "GitHub API", now, r["url"], fix=fix)
        c["run_id"] = r["id"]
        out.append(c)
    elif runs:   # only skipped / cancelled runs: nothing real has run yet, which is not a problem
        out.append(check("lastrun", "Daily run", "Last workflow run", "ok",
                         f"No real run yet. The newest {len(runs)} were skipped or cancelled (e.g. a comment that is not a workflow command)",
                         "GitHub API", now, url))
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
            else (f" but YouTube's publish time is {pat}, record says {o.get('youtube_publish_at')}" if pat else
                  f" but the API shows no publish time (record says {o.get('youtube_publish_at')}); Studio can show Scheduled anyway, so check it there")
        if not ok and privacy in ("public", "unlisted"):   # live earlier than planned: a calm note, never an alarm
            out.append(("visibility", "info", f"Already {privacy}, earlier than planned ({why})"))
        else:
            out.append(("visibility", "ok" if ok and not extra else "warn" if ok else "fail",
                        f"{privacy.capitalize()}, as expected ({why}){extra}" if ok and not extra else f"{privacy.capitalize()}, expected private ({why}){extra}"))
    else:
        out.append(("visibility", "ok" if privacy == "public" else "fail",
                    (f"Public, as expected ({why})" if privacy == "public" else
                     f"{privacy.capitalize()}, expected public ({why})")))
    if public is None:
        out.append(("publicpage", "unknown", "Could not reach YouTube's public page. Fix: allow www.youtube.com in the checker"))
    else:
        should = privacy in ("public", "unlisted")
        if public == should:
            out.append(("publicpage", "ok", f"Public page agrees: video is {privacy}"))
        elif should:  # API says public, page says no: most likely fine, but it is a guess
            out.append(("publicpage", "guess", "Probably fine: the API says public. Guess only: YouTube's public page did not confirm it."))
        else:
            out.append(("publicpage", "fail", f"API says {privacy} but the public page serves the video"))
    return out


def youtube_checks(jobs: list, now: dt.datetime, yt=None, want_handle: str | None = None, oembed=oembed_public, seen=None, at_seen=None):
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
                         "YouTube API", now, fix="Run tools/sign-in-youtube.bat on your PC with the @stocksimple-n7h account, then paste the new token into the YOUTUBE_TOKEN_JSON secret" if not good else None))
        channel_id = chan["id"]
    except Exception as e:
        why = "API quota used up" if "quotaExceeded" in str(e) else f"YouTube refused the saved token ({type(e).__name__})"
        quota = "quotaExceeded" in str(e)
        return [check("token", G, "YouTube sign-in", "fail", why, "YouTube API", now,
                      fix="Nothing to fix: YouTube's daily quota resets at midnight Pacific" if quota else
                      "Run tools/sign-in-youtube.bat on your PC, then paste the new token into the YOUTUBE_TOKEN_JSON secret")]
    with_video = [j for j in jobs if (j.get("outputs") or {}).get("youtube_video_id")]
    ids = [j["outputs"]["youtube_video_id"] for j in with_video]
    items = {}
    if ids:
        try:
            resp = yt.videos().list(part="snippet,status", id=",".join(ids)).execute()
            items = {i["id"]: i for i in resp.get("items", [])}
        except Exception as e:
            out.append(check("videos", G, "Video lookup", "unknown", f"videos.list failed ({type(e).__name__})", "YouTube API", now, fix="Nothing to do: YouTube did not answer. It asks again in 10 min"))
            return out
    for j in with_video:
        vid = j["outputs"]["youtube_video_id"]
        item = items.get(vid)
        if seen is not None and item:
            seen[j["id"]] = item.get("status", {}).get("privacyStatus")
        if at_seen is not None and item:   # what YouTube itself says the publish time is (empty = not scheduled)
            at_seen[j["id"]] = item.get("status", {}).get("publishAt") or ""
        for key, st, detail in judge_video(j, item, oembed(vid) if item else None, channel_id, now):
            label = {"onchannel": "on channel", "visibility": "privacy vs publishAt", "publicpage": "public page"}[key]
            fix = {"onchannel": "Open the video link. If it is missing it was deleted or went to another account: reply `retry` on the job's issue",
                   "publicpage": "Nothing to do: YouTube's public page did not answer. It asks again in 10 min",
                   "visibility": "Open Studio > Visibility. If it says Scheduled, ignore this (the API sometimes hides the time)"}[key]
            src = "YouTube public page + API" if key == "publicpage" else "YouTube API"
            c = check(f"{j['id']}:{key}", G, f"{j['id']} {label}", st, detail, src, now,
                      j["outputs"].get("youtube_url"), fix=fix,
                      confidence=("estimate" if st == "guess" else "indirect") if key == "publicpage" else "direct")
            if key == "publicpage":  # the page re-asks live and compares against what the API said
                c["api_public"] = item.get("status", {}).get("privacyStatus") in ("public", "unlisted")
            out.append(c)
    return out


# --------------------------------------------------------------------------
# Jobs and the whole report
# --------------------------------------------------------------------------

def todo_window_jobs(root: Path, shown: list) -> list:
    """Older jobs (past load_jobs' limit) whose publish time sits in an open to-do's job_public window, so
    the to-do can still be closed by what YouTube says (Dec 17 4 PM item never closed: its job was the 9th)."""
    try:
        items = json.loads((root / "dashboard" / "status" / "todo.json").read_text(encoding="utf-8")).get("items", [])
    except (OSError, ValueError):
        return []
    wins = [r["publish_between"] for i in items if not i.get("done") for r in [i.get("done_when") or {}]
            if r.get("type") == "job_public" and r.get("publish_between")]
    if not wins:
        return []
    have = {j.get("id") for j in shown}
    out = []
    for j in load_jobs(root, limit=10**6):
        at = parse((j.get("outputs") or {}).get("youtube_publish_at"))
        if j.get("id") in have or not at or j.get("status") == "rejected":
            continue
        if any(parse(a) <= at <= parse(b) for a, b in wins):
            out.append(j)
    return out


def load_jobs(root: Path, limit: int = 8) -> list:   # up to 3 videos at once + the scheduled/public ones
    jobs = []
    for p in sorted((root / "jobs").glob("job-*.json")):
        try:
            jobs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    jobs.sort(key=lambda j: j.get("created_at") or "", reverse=True)
    return jobs[:limit]


def review_fails(job: dict) -> list[str]:
    """Names of the reviewer checks that FAILED. A video with one is still uploaded as a private preview (so Mitch can see
    it) but the dashboard says so instead of calling it ready (Mitch, 2026-12-26, Nike: never hand over a fail unmarked)."""
    return [str(c.get("name") or "check") for c in job.get("checks") or []
            if isinstance(c, dict) and str(c.get("result", "")).lower() == "fail" and c.get("name")]


def needs_you(job: dict, repo: str) -> str | None:
    o, stage, status = job.get("outputs") or {}, job.get("stage"), job.get("status")
    if jobrecord.mode(job) == "auto":
        return None   # automatic: nothing waits on Mitch
    if stage == "review" and status == "awaiting" and review_fails(job):
        names = review_fails(job)
        return f"Preview has {len(names)} reviewer fail(s) ({'; '.join(names[:3])}): read them before you approve"
    if stage == "research" and status == "awaiting":
        return "Pick a story"
    if stage == "review" and status == "awaiting":
        return "Watch the private preview, then approve or reject"
    if stage == "publish" and status == "failed":
        return "Upload failed: approve again to retry"
    if status == "failed" and stage in RETRY_STAGES:
        return f"{stage} failed: retry the build"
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
    if stage == "review" and status == "awaiting" and review_fails(j):
        st, d = "warn", f"Not ready: the reviewer failed {len(review_fails(j))} check(s): " + "; ".join(review_fails(j)[:3])
    if stage == "publish" and status == "done" and o.get("youtube_cover_set") is False:
        st, d = "warn", d + "; cover not set"
    out = [check("jobstage", "Job", f"{j['id']} stage", st, d, "job record", now, confidence="indirect",
                 fix=("Reply `retry` on the job's issue (or tap Retry above)" if status == "failed" else
                      "Tap Cancel workflow, then Restart from the topic" if "stuck" in d else
                      "Reply `approve 6pm` (any time) on the job's issue to set it again" if "no publishAt" in d else
                      "Reply `retry` on the job's issue to upload the preview" if "no private preview" in d else
                      "Nothing needed. Upload the cover in Studio if you want one" if "cover not set" in d else None))]
    fails = [(c.get("check") or c.get("name")) for c in j.get("checks", []) if isinstance(c, dict)
             and (c.get("result") == "fail" or c.get("ok") is False)]
    total = len([c for c in j.get("checks", []) if isinstance(c, dict)])
    if total:
        out.append(check("review", "Job", f"{j['id']} review checks", "fail" if fails else "ok",
                         (f"{len(fails)} of {total} failed: " + ", ".join(str(f) for f in fails[:2])) if fails
                         else f"All {total} reviewer checks passed", "job record", now, confidence="indirect",
                         fix="Reply `retry` on the job's issue to rebuild; the failed checks are named above" if fails else None))
    return out


RETRY_STAGES = ("script", "assets", "edit", "review")


def pick_candidates(root: Path, job: dict) -> list:
    """The day's candidates the page offers as Pick buttons (never the rejected ones). Text only, no secrets."""
    date = (job.get("inputs") or {}).get("research_date")
    if not date:
        return []
    try:
        data = jobrecord.read_json(root / (jobrecord.candidates_file(job) or f"data/research/{date}/candidates.json"))
    except Exception:
        return []
    cands = data.get("candidates", []) if isinstance(data, dict) else data
    ok = sorted([c for c in cands if isinstance(c, dict) and not c.get("rejected") and c.get("rank") is not None],
                key=lambda c: c["rank"])
    return [{"rank": c["rank"], "company": c.get("company"), "ticker": c.get("ticker"),
             "move_percent": c.get("move_percent"), "score": c.get("total_score"),
             "confirmed": bool(c.get("cause_confirmed")), "hook": c.get("hook_idea"),
             "cause": c.get("cause"), "price": c.get("price"),
             "format": c.get("format_id"), "recommended": i == 0} for i, c in enumerate(ok)]


def job_actions(job: dict) -> list:
    """Which buttons make sense now: the same replies the issue bot understands."""
    stage, status = job.get("stage"), job.get("status")
    if jobrecord.mode(job) == "auto":
        return []   # automatic: nothing to press (Mitch, 2026-12-30)
    if stage == "research" and status == "awaiting":
        return ["pick"]
    if (stage == "review" and status == "awaiting") or (stage == "publish" and status == "failed"):
        return ["approve", "reject"]
    if status == "failed" and stage in RETRY_STAGES:
        return ["retry"]
    return []


def script_title(root: Path, job: dict):
    try:
        return jobrecord.read_json(root / "scripts" / f"{job['id']}.json").get("title")
    except Exception:
        return None


PREVIEW_TAG = "previews"   # the GitHub release the Make preview workflow keeps its mp4s in (no login to watch, no YouTube quota)


def preview_videos(repo: str, token, fetch=github_get) -> dict:
    """{job id: {url, at}} from the 'previews' release; empty when there is none or GitHub does not answer."""
    try:
        rel = fetch(repo, f"/releases/tags/{PREVIEW_TAG}", token)
    except Exception:  # noqa: BLE001
        return {}
    out, posters = {}, {}
    for a in rel.get("assets") or []:
        m = re.fullmatch(r"preview-(job-\d+)\.(mp4|jpg)", a.get("name") or "")
        if not (m and a.get("browser_download_url")):
            continue
        if m.group(2) == "jpg":
            posters[m.group(1)] = a["browser_download_url"]
        else:   # the label is the real build time (ISO); the upload time is only the fallback
            built = a.get("label") if parse(a.get("label")) else None
            out[m.group(1)] = {"url": a["browser_download_url"], "at": built or a.get("updated_at") or a.get("created_at")}
    for j, v in out.items():
        v["poster"] = posters.get(j)
    return out


def job_rows(jobs: list, repo: str, root: Path | None = None, previews: dict | None = None) -> list:
    rows = []
    for j in jobs:
        o = j.get("outputs") or {}
        st = "fail" if j.get("status") == "failed" else "warn" if j.get("status") in ("awaiting", "approved") else "ok"
        issue = o.get("github_issue")
        rows.append({"id": j.get("id"), "topic": j.get("topic"), "stage": j.get("stage"), "status": j.get("status"),
                     "state": st, "needs_you": needs_you(j, repo),
                     "issue_url": f"https://github.com/{repo}/issues/{issue}" if issue else None,
                     "preview_video_url": ((previews or {}).get(j.get("id")) or {}).get("url"),
                     "preview_video_at": ((previews or {}).get(j.get("id")) or {}).get("at"),
                     "preview_poster_url": ((previews or {}).get(j.get("id")) or {}).get("poster"),
                     "youtube_url": o.get("youtube_url"), "publish_at": o.get("youtube_publish_at"),
                     "uploaded_at": o.get("youtube_uploaded_at"),
                     "updated": (j.get("timestamps") or {}).get(f"{j.get('stage')}_{j.get('status')}"),
                     "issue": issue, "actions": job_actions(j), "mode": jobrecord.mode(j),
                     "candidates": pick_candidates(root, j) if root and (j.get("inputs") or {}).get("research_date") else [],
                     "picked_rank": (j.get("inputs") or {}).get("picked_rank"),
                     "step": flowstep.daily_step(j),
                     "title": script_title(root, j) if root and job_actions(j) and "pick" not in job_actions(j) else None})
    return rows


def typical_build_minutes(jobs: list):
    """A typical build time in minutes: the middle value of the last 5 finished builds (script queued -> review awaiting).
    A span over 60 min is not a build (a rebuild days later, a retry after a failure, a night in a queue) and is left out,
    so one odd job can't show "the last build took about 112 min". A build run stamps build_started (2026-12-17), which
    is used first: script queued also counts the wait before a retry."""
    spans = []
    for j in jobs:
        ts = j.get("timestamps") or {}
        b = parse(ts.get("review_awaiting"))
        a = parse(ts.get("build_started"))
        if not (a and b and b > a):
            a = parse(ts.get("script_queued"))
        if a and b and b > a:
            m = (b - a).total_seconds() / 60
            if 3 <= m <= 60:
                spans.append(m)
        if len(spans) == 5:
            break
    if not spans:
        return None
    spans.sort()
    return round(spans[len(spans) // 2])


def live_at_of(j: dict) -> str | None:
    """When a public video went live: its publish time when it was scheduled, else its upload time (Instant: public at once)."""
    o = j.get("outputs") or {}
    return o.get("youtube_publish_at") or o.get("youtube_uploaded_at")


def last_live(jobs: list, rows: list, privacy_of: dict | None, now) -> dict | None:
    """The newest video that is live (step 8), for the small "went live at" line on the dashboard (Mitch, 2026-12-31)."""
    best = None
    for j, r in zip(jobs, rows):
        if flowstep.daily_step(j, now, (privacy_of or {}).get(j.get("id")))["step"] != 8:
            continue
        at = parse(live_at_of(j))
        if at and (best is None or at > best[0]):
            best = (at, j, r)
    if not best:
        return None
    at, j, r = best
    o = j.get("outputs") or {}
    return {"job": j.get("id"), "title": r.get("title") or r.get("topic") or j.get("id"), "youtube_url": o.get("youtube_url") or (f"https://www.youtube.com/shorts/{o['youtube_video_id']}" if o.get("youtube_video_id") else None),
            "live_at": iso(at), "mode": jobrecord.mode(j)}


def first_comment_of_unused(j: dict) -> str | None:   # kept for old callers; the pinned-comment step is gone
    """The comment Mitch posts and pins by hand (the API can't post comments): from the packaging record, else the log line."""
    pk = (j.get("outputs") or {}).get("packaging") or {}
    if pk.get("first_comment"):
        return str(pk["first_comment"])
    marker = "First comment to pin in YouTube Studio: "
    for l in reversed(j.get("logs") or []):
        m = l.get("message") if isinstance(l, dict) else None
        if m and m.startswith(marker):
            return m[len(marker):]
    return None


def _bar_item(j: dict, r: dict, d: dict, jobs: list) -> dict:
    """Everything the step bar needs for one video."""
    item = {"job": j.get("id"), "title": (r.get("title") or r.get("topic") or j.get("id")), **d,
            "issue": r.get("issue"), "issue_url": r.get("issue_url"), "youtube_url": r.get("youtube_url"), "uploaded_at": r.get("uploaded_at"),
            "publish_at": (j.get("outputs") or {}).get("youtube_publish_at"),
            "publish_at_source": (j.get("outputs") or {}).get("_publish_at_source") or "record",
            "since": r.get("updated"), "typical_build_min": typical_build_minutes(jobs),
            "stage": j.get("stage"), "status": j.get("status"), "mode": jobrecord.mode(j), "created_at": j.get("created_at")}
    return item


def pick_current(jobs: list, rows: list, privacy_of: dict | None = None, now=None, research_running: bool = False):
    """(current, last_video). `current` is the newest job that is still moving (steps 1 to 7).
    Step 8 (public, only the manual pin-comment left) owns the bar only while that job is the NEWEST job of all:
    no newer job has started, been cancelled or rejected, and no research run is going. Anything else with
    nothing active is Step 0. While a research run is going, the step-8 job is only `last_video` (a small note).
    `current` is the dashboard's default; the video menu can show any of `workflows()`."""
    for i, (j, r) in enumerate(zip(jobs, rows)):
        d = flowstep.daily_step(j, now, (privacy_of or {}).get(j.get("id")))
        if d["who"] == "ended":
            continue
        item = _bar_item(j, r, d, jobs)
        if d["step"] == 8:
            if i != 0:
                continue                      # a newer job exists (even a rejected one): the pin reminder is over
            return (None, item) if research_running else (item, None)
        return item, None
    return None, None


def workflows(jobs: list, rows: list, privacy_of: dict | None = None, now=None) -> list:
    """Every video still on its way (steps 1 to 7), newest first: the dashboard's video menu. Each has the same
    fields as `current`. Ended and public videos are not listed (the public one's pin reminder stays on `current`)."""
    out = []
    for j, r in zip(jobs, rows):
        d = flowstep.daily_step(j, now, (privacy_of or {}).get(j.get("id")))
        if d["who"] != "ended" and 1 <= d["step"] <= 7:
            out.append(_bar_item(j, r, d, jobs))
    return out


def scheduled_daily(wfs: list, now) -> dict | None:
    """The Daily video that has no job yet (today's ended, or tomorrow's research hasn't run). The menu always lists
    a Daily entry: the live one in `workflows`, otherwise this scheduled one (Mitch, 2026-12-17: never "no Daily")."""
    if any(w.get("mode") == "daily" for w in wfs):
        return None
    now = now or dt.datetime.now(dt.timezone.utc)
    t = now.replace(hour=CRON_UTC_HOUR, minute=0, second=0, microsecond=0)
    if t <= now:
        t += dt.timedelta(days=1)
    return {"mode": "daily", "at": iso(t), "et": _et(t), "in": _left(t, now)}


def auto_button(root: Path, now) -> dict:
    """Can the dashboard's "Make today's Auto video now" button do anything right now? Same rules as the workflow
    (issuebot.auto_check), so a click never starts a second video. {"ok", "why" (short, plain), "public_at" (ISO), "public_et"}."""
    import issuebot
    from zoneinfo import ZoneInfo
    try:
        c = issuebot.auto_check(root, now.astimezone(ZoneInfo("America/New_York")), force=True)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "why": "could not check", "detail": type(e).__name__}
    if c["ok"]:
        t = c["target"].astimezone(dt.timezone.utc)
        return {"ok": True, "why": "", "public_at": iso(t), "public_et": _et(t)}
    why = c["why"]
    short = ("Already making it" if "already being built" in why else "Today's Auto video is already made" if "already exists" in why
             else "Starts by itself at 4:30 PM" if "too early" in why else "Too late today, starts tomorrow 4:30 PM" if "too late" in why
             else "Switched off" if "switched off" in why else why)
    return {"ok": False, "why": short, "detail": why}


def scheduled_auto(wfs: list, jobs: list, now) -> dict | None:
    """The automatic daily video's next start (4:30 PM New York), shown in the video menu when none is on its way."""
    from zoneinfo import ZoneInfo
    if any(w.get("mode") == "auto" for w in wfs):
        return None
    tz = ZoneInfo("America/New_York")
    local = now.astimezone(tz)
    t = local.replace(hour=16, minute=30, second=0, microsecond=0)
    done_today = any(jobrecord.mode(j) == "auto" and (j.get("inputs") or {}).get("research_date") == local.strftime("%Y-%m-%d")
                     and flowstep.daily_step(j)["who"] != "failed" for j in jobs)
    if t <= local or done_today:
        t += dt.timedelta(days=1)
    t = t.astimezone(dt.timezone.utc)
    return {"mode": "auto", "at": iso(t), "et": _et(t), "in": _left(t, now)}


def _limits(root: Path, jobs: list, privacy_of: dict, now) -> dict:
    """How many videos may be on their way at once (steps 1 to 5) and how many are (templates/automation.json)."""
    try:
        cfg = json.loads((root / "templates" / "automation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    active = sum(1 for j in jobs if (d := flowstep.daily_step(j, now, privacy_of.get(j.get("id"))))["who"] != "ended" and 1 <= d["step"] <= 5)
    return {"max_active": int(cfg.get("max_active_workflows") or 3), "active": active,
            "upload_budget": int(cfg.get("daily_upload_budget") or 6)}


def youtube_limit_part(root: Path, now, checks: list | None = None) -> dict:
    """status.json "youtube_limit": our uploads today, the builds that will upload soon, and any "quota used up" YouTube
    gave today (Mitch, 2026-12-19: every uploading dashboard shows the limit and greys the upload buttons at it)."""
    try:
        cfg = json.loads((root / "templates" / "automation.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    jobs = jobrecord.list_jobs(root)
    building = [j["id"] for j in jobs if (d := flowstep.daily_step(j, now))["who"] != "ended" and d["step"] == 3]
    seen = any(c.get("id") == "token" and "quota" in str(c.get("detail", "")).lower() for c in checks or [])
    return youtube_limit.report("Stock Shorts channel", jobs, int(cfg.get("daily_upload_budget") or 6), building, now,
                                quota_seen_now=seen, shared_with=cfg.get("youtube_quota_shared_with"))


def current_job(jobs: list, rows: list, privacy_of: dict | None = None, now=None, research_running: bool = False):
    return pick_current(jobs, rows, privacy_of, now, research_running)[0]


def overall(checks: list) -> str:
    return max((c["state"] for c in checks), key=lambda s: RANK[s], default="unknown")


def _et(t: dt.datetime) -> str:
    from zoneinfo import ZoneInfo
    return t.astimezone(ZoneInfo("America/New_York")).strftime("%a %b %d, %I:%M %p ET").replace(" 0", " ")


def _left(t: dt.datetime, now: dt.datetime) -> str:
    m = max(0, int((t - now).total_seconds() // 60))
    return f"{m // 1440}d {m % 1440 // 60}h" if m >= 1440 else f"{m // 60}h {m % 60}m" if m >= 60 else f"{m}m"


def upcoming(jobs: list, now: dt.datetime, count: int = 3) -> list:
    """What is scheduled: the next daily runs (12:00 UTC, backup 12:30 UTC only if the first doesn't run) and every
    video's go-public time (publishAt). The private preview upload is NOT scheduled: it happens when a build finishes."""
    out = []
    day = now.date()
    for k in range(count):
        d = day + dt.timedelta(days=k)
        for hh, mm, what in ((12, 0, "Daily Shorts run starts (research, then the pick issue)"),
                             (12, 30, "Backup Daily Shorts run (skipped if the 12:00 run already started)")):
            t = dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=dt.timezone.utc)
            if t > now and len([e for e in out if e["kind"] == "run"]) < count * 2 - 1:
                out.append({"kind": "run", "at": iso(t), "et": _et(t), "in": _left(t, now), "what": what})
    from zoneinfo import ZoneInfo
    ny = ZoneInfo("America/New_York")
    for k in range(count):   # the automatic daily video builds from 4:30 PM New York (an outside starter, then GitHub's timer)
        d = now.astimezone(ny).date() + dt.timedelta(days=k)
        t = dt.datetime(d.year, d.month, d.day, 16, 30, tzinfo=ny).astimezone(dt.timezone.utc)
        if t > now:
            out.append({"kind": "run", "at": iso(t), "et": _et(t), "in": _left(t, now), "what": "Auto daily video starts building (public at 9 PM)"})
    for j in jobs:
        o = j.get("outputs") or {}
        at = parse(o.get("youtube_publish_at"))
        if at and at > now and j.get("status") not in ("rejected",) and not o.get("youtube_preview"):
            out.append({"kind": "go_public", "at": iso(at), "et": _et(at), "in": _left(at, now), "job": j.get("id"),
                        "what": f"{j.get('id')} goes public on YouTube"})
    return sorted(out, key=lambda e: e["at"])


def next_step_eta(cur, jobs: list, now: dt.datetime):
    """Time left until the next step, when we are in a waiting phase; else None (waiting on you, or unknown)."""
    if not cur:
        return None
    if cur["step"] in (6, 7) and cur.get("publish_at"):
        at = parse(cur["publish_at"])
        if at:
            return {"until": "go public" if now < at else "going public now", "at": iso(at), "et": _et(at), "left": _left(at, now) if now < at else "0m"}
    if cur["step"] == 3 and cur.get("since") and cur.get("typical_build_min"):
        t0 = parse(cur["since"])
        if t0:
            end = t0 + dt.timedelta(minutes=cur["typical_build_min"])
            return {"until": "preview ready (estimate from the last build)", "at": iso(end), "et": _et(end),
                    "left": _left(end, now) if end > now else "any minute now (past the usual time)"}
    return None


def chat_block(cur, last, runs: list, jobs: list, now: dt.datetime | None = None) -> dict:
    """What a chat helper needs in one place (docs/chat-control.md): is anything active, which step, which
    commands make sense, and the private preview link at step 4. Read-only; the commands are the same issue
    replies the dashboard buttons post, checked again by issuebot.guard."""
    running = [r for r in runs if r.get("status") in ("in_progress", "queued", "waiting", "pending")]
    cmds = []
    if cur:
        j = next((x for x in jobs if x.get("id") == cur.get("job")), {})
        cmds = flowstep.daily_step(j)["allowed"]
        if cur["step"] == 2:
            cmds = ["pick N"] + [c for c in cmds if c != "pick"]
        if "approve" in cmds:
            cmds = ["approve", "approve 6pm"] + [c for c in cmds if c != "approve"]
        preview = bool((j.get("outputs") or {}).get("youtube_preview"))
    else:
        preview = False
    active = (bool(cur) and cur["step"] != 8) or bool(running)   # step 8 is only the manual pin-comment: a new run may start
    now = now or now_utc()
    return {"upcoming": upcoming(jobs, now), "next_step_eta": next_step_eta(cur, jobs, now), "idle": not active, "active_runs": len(running),
            "step": cur["step"] if cur else 0, "label": cur["label"] if cur else "Nothing active",
            "who": cur["who"] if cur else None, "job": cur["job"] if cur else None,
            "issue": cur.get("issue") if cur else None,
            "commands": cmds, "preview_link": cur.get("youtube_url") if cur and cur["step"] == 4 else None,
            "preview_is_private": preview if cur and cur["step"] == 4 else None,
            "publish_at": cur.get("publish_at") if cur else None,
            "last_video": last.get("youtube_url") if last else None}


CHATTERBOX_VOICES = ("af_heart", "bm_george", "af_heart_uk")


def todo_done(root: Path, repo: str, token, now: dt.datetime, runs: list, jobs: list, privacy_map: dict, fetch=github_get) -> dict:
    """To-do items that close THEMSELVES: dashboard/status/todo.json items with a "done_when" rule. Returns {item id: why}.
    Free: only GitHub calls the status job already makes (plus one cached list per workflow rule) and the job records. Items
    without a rule stay manual. Rules: workflow_success {workflow}, daily_run_since {at}, chatterbox_build {since},
    job_public {publish_between: [from, to]}. A rule that cannot be checked just leaves the item open."""
    done: dict = {}
    try:
        items = json.loads((root / "dashboard" / "status" / "todo.json").read_text(encoding="utf-8")).get("items", [])
    except (OSError, ValueError):
        return done
    for i in items:
        rule, iid = i.get("done_when") or {}, i.get("id")
        if not iid or not rule:
            continue
        try:
            t = rule.get("type")
            if t == "workflow_success":
                data = fetch(repo, f"/actions/workflows/{rule['workflow']}/runs?status=success&per_page=3", token)
                since = parse(rule.get("since"))
                ok = [r for r in data.get("workflow_runs", []) if not since or (parse(r.get("run_started_at") or r.get("created_at")) or since) >= since]
                if ok:
                    done[iid] = f"a successful {rule['workflow']} run exists"
            elif t == "daily_run_since":
                at = parse(rule["at"])
                hit = [r for r in runs if r.get("trigger") in ("schedule", "workflow_dispatch") and r.get("conclusion") not in ("cancelled", "skipped")
                       and (parse(r["started"]) or at) >= at]
                if hit:
                    done[iid] = f"Daily Shorts started {hit[-1]['started']}"
            elif t == "chatterbox_build":
                since = parse(rule["since"])
                hit = [j for j in jobs if (parse(j.get("created_at")) or since) >= since
                       and ((j.get("outputs") or {}).get("packaging") or {}).get("voice") in CHATTERBOX_VOICES]
                if hit:
                    done[iid] = f"{hit[0].get('id')} was narrated with Chatterbox ({hit[0]['outputs']['packaging']['voice']}), no Kokoro fallback"
            elif t == "job_public":
                lo, hi = (parse(x) for x in rule["publish_between"])
                hit = [j for j in jobs if lo <= (parse((j.get("outputs") or {}).get("youtube_publish_at")) or lo - dt.timedelta(days=1)) <= hi
                       and privacy_map.get(j.get("id")) == "public"]
                if hit:
                    done[iid] = f"{hit[0].get('id')} is public"
        except Exception:  # noqa: BLE001  (unknown or failing rule: the item simply stays open)
            continue
    return done


def build_report(root: Path, repo: str, now: dt.datetime, token=None, yt=None, want_handle=None,
                 fetch=github_get, oembed=oembed_public) -> dict:
    jobs = load_jobs(root)
    gh, runs = github_checks(repo, token, now, fetch, jobs)
    privacy_map: dict = {}
    at_map: dict = {}
    yc = youtube_checks([j for j in jobs + todo_window_jobs(root, jobs) if j.get("status") != "rejected"], now, yt, want_handle, oembed, seen=privacy_map, at_seen=at_map)
    # finished jobs (rejected, cancelled, public and waiting only for the pin-comment) never raise warning or red tiles
    open_jobs = [j for j in jobs if flowstep.daily_step(j, now, privacy_map.get(j.get("id")))["who"] != "ended"
                 and flowstep.daily_step(j, now, privacy_map.get(j.get("id")))["step"] != 8]
    checks = gh + yc + job_checks(open_jobs, now)
    rows = job_rows(jobs, repo, root, preview_videos(repo, token, fetch))
    live_jobs = []   # the step logic uses the publish time YouTube reports (you may change it in Studio), not just our record
    for j in jobs:
        at = at_map.get(j.get("id"))
        o = dict(j.get("outputs") or {})
        if at and not o.get("youtube_preview"):
            o["youtube_publish_at"], o["_publish_at_source"] = at, "youtube"
        live_jobs.append(dict(j, outputs=o))
    for r, j in zip(rows, live_jobs):   # the title for the current-job bar, whatever step it is on
        r["title"] = r.get("title") or script_title(root, j)
        r["step"] = flowstep.daily_step(j, now, privacy_map.get(j.get("id")))
    research_running = any(r.get("status") != "completed" and r.get("trigger") != "issue_comment" for r in runs)
    cur, last = pick_current(live_jobs, rows, privacy_map, now, research_running)
    chat = chat_block(cur, last, runs, jobs, now)
    rtj = todays_job(jobs, now)
    for c in checks:   # a fix must never be wrong for where today's video is now (see guard_fix)
        c["fix"] = guard_fix(c.get("fix"), cur, rtj)
    return {"generated_at": iso(now), "build": {"sha": os.environ.get("GITHUB_SHA", "")[:12]}, "repo": repo, "overall": overall(checks), "checks": checks,
            "current": cur, "last_video": last, "last_live": last_live(live_jobs, rows, privacy_map, now), "chat": chat,
            "workflows": (wfs := workflows(live_jobs, rows, privacy_map, now)), "scheduled_daily": scheduled_daily(wfs, now), "scheduled_auto": scheduled_auto(wfs, live_jobs, now), "auto_button": auto_button(root, now), "limits": _limits(root, live_jobs, privacy_map, now),
            "youtube_limit": youtube_limit_part(root, now, checks), "runs": runs[:8], "jobs": rows,
            "todo_done": todo_done(root, repo, token, now, runs, jobs + todo_window_jobs(root, jobs), privacy_map, fetch),
            "research_today": ({"job": rt.get("id"), "created_at": rt.get("created_at")} if (rt := todays_job(jobs, now)) else None),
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
