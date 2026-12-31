"""GitHub issue remote control for the daily run (.github/workflows/daily-shorts.yml).

Mitch's choice (2026-12-15): a reply from his own GitHub account on a job's issue counts the same as
the dashboard's Pick and Approve buttons, so the daily run works with his PC off.

    python pipeline/issuebot.py research-issue --job job-0005     # open "Pick today's story" with the candidates
    python pipeline/issuebot.py handle-comment                    # read the issue_comment event, act on it
    python pipeline/issuebot.py preview-comment --job job-0005    # post the private preview for review
    python pipeline/issuebot.py published-comment --job job-0005  # post the publish time, close the issue
    python pipeline/issuebot.py failure-comment --job job-0005 --stage build

Commands Mitch types as a reply (first line, any case):
    pick 3       pick candidate #3 (only while the job waits for a pick)
    approve      approve the reviewed video: it gets the next publish slot
    reject       reject it: nothing is published; the private preview stays private
    retry        build again after a failed build (script, assets, edit or review failed)
    restart topic   redo the video from the chosen topic (same story, new build)
    restart all     cancel this job and start a fresh research run
    cancel       stop the job wherever it is (handled by .github/workflows/cancel-workflow.yml): stops any
                 running build, marks the job rejected with outputs.cancelled_at, closes the issue. A public
                 video is never touched or deleted; an uploaded video stays private with its publishAt cleared.

Only comments by the approver count: the login in APPROVER_LOGIN (default: the repository owner) whose
author_association is OWNER. Everything else is ignored. Nothing here sets "approved" except Mitch's
own "approve" reply, which is the same action as his dashboard button (CLAUDE.md, Manual approval).

Needs GITHUB_TOKEN and GITHUB_REPOSITORY (set by Actions). Writes action=<build|publish|none> and
job=<id> to GITHUB_OUTPUT for the workflow. Tokens are never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import jobrecord  # noqa: E402

REPO = jobrecord.REPO
LABEL = "shorts-job"
JOB_MARK_RE = re.compile(r"<!--\s*shorts-job:\s*(job-\d{4,})\s*-->")
CMD_RE = re.compile(r"^\s*(?:/)?(pick)\s*#?\s*(\d{1,2})\b|^\s*(?:/)?(approve|reject|retry)\b", re.I)
RETRY_STAGES = ("script", "assets", "edit", "review")


class BotError(Exception):
    pass


# --------------------------------------------------------------------------
# GitHub REST (stdlib only)
# --------------------------------------------------------------------------

class GitHub:
    def __init__(self, repo: str, token: str, api: str = "https://api.github.com"):
        self.repo, self.token, self.api = repo, token, api.rstrip("/")

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(
            f"{self.api}/repos/{self.repo}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "shorts-issuebot"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            raise BotError(f"GitHub API {method} {path}: {e.code} {e.reason}") from None
        return json.loads(raw) if raw else {}

    def create_issue(self, title, body, labels):
        return self.call("POST", "/issues", {"title": title, "body": body, "labels": labels})

    def comment(self, number, body):
        return self.call("POST", f"/issues/{number}/comments", {"body": body})

    def ensure_label(self, name):
        """Create the label if it is missing (the workflow only reacts on issues that carry it)."""
        try:
            self.call("GET", f"/labels/{name}")
        except BotError:
            self.call("POST", "/labels", {"name": name, "color": "d93f0b",
                                          "description": "Daily Shorts job: reply pick N / approve / reject"})

    def close(self, number):
        return self.call("PATCH", f"/issues/{number}", {"state": "closed"})


def github_from_env() -> GitHub:
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        raise BotError("GITHUB_REPOSITORY and GITHUB_TOKEN must be set (they are in GitHub Actions)")
    return GitHub(repo, token, os.environ.get("GITHUB_API_URL", "https://api.github.com"))


def set_output(**values) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    lines = [f"{k}={v}" for k, v in values.items()]
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print(" ".join(lines))


# --------------------------------------------------------------------------
# Text of the issue and comments
# --------------------------------------------------------------------------

def _pct(v) -> str:
    return f"{v:+g}%" if isinstance(v, (int, float)) else "?"


def research_body(job: dict, data: dict, taken: dict | None = None) -> str:
    """taken: {ticker: job id} stories another video already picked from this list (shown, can't be picked)."""
    taken = taken or {}
    cands = data.get("candidates", [])
    ok = sorted([c for c in cands if not c.get("rejected") and str(c.get("ticker", "")).upper() not in taken],
                key=lambda c: c.get("rank", 99))
    bad = [c for c in cands if c.get("rejected")]
    rec = ok[0] if ok else None
    out = [f"<!-- shorts-job: {job['id']} -->",
           f"**Pick today's story** for {job['id']} (research {data.get('date')}).",
           "", "Reply `pick N` with the number. Only your reply counts.", ""]
    if rec:
        out += [f"**Recommended: #{rec.get('rank')} {rec.get('company')} ({rec.get('ticker')})**, "
                f"score {rec.get('total_score')}.", ""]
    for c in ok:
        conf = "confirmed" if c.get("cause_confirmed") else "NOT confirmed"
        srcs = "; ".join(f"{s.get('headline')} ({s.get('outlet')})" for s in c.get("sources") or [] if isinstance(s, dict))
        out += [f"### #{c.get('rank')} {c.get('company')} ({c.get('ticker')}) {_pct(c.get('move_percent'))}"
                f" · score {c.get('total_score')}",
                f"- Move: {_pct(c.get('move_percent'))} to ${c.get('price')} as of {c.get('as_of_et')}",
                f"- Cause ({conf}): {c.get('cause')}",
                f"- Hook idea: {c.get('hook_idea')}",
                f"- Format: {c.get('format_id')}: {c.get('format_reason')}",
                f"- Visual idea: {c.get('visual_idea')}"]
        if srcs:
            out.append(f"- Sources: {srcs}")
        if c.get("risks"):
            out.append(f"- Risks: {c.get('risks')}")
        out.append("")
    if taken:
        out += ["Already being made by another video: " +
                ", ".join(f"{t} ({j})" for t, j in sorted(taken.items())), ""]
    if bad:
        out += ["<details><summary>Rejected by the researcher</summary>", ""]
        out += [f"- {c.get('company')} ({c.get('ticker')}): {c.get('rejected_reason')}" for c in bad]
        out += ["", "</details>"]
    return "\n".join(out)


def preview_body(root: Path, job: dict) -> str:
    import publish
    o = job.get("outputs") or {}
    script = jobrecord.read_json(root / "scripts" / f"{job['id']}.json")
    cfg = publish.settings(root)
    try:
        body = publish.build_metadata(root, job["id"], cfg)
        when = body["status"].get("publishAt")
        desc = body["snippet"]["description"]
        warnings = body.get("_warnings", [])
    except publish.PublishError as e:
        when, desc, warnings = None, f"(blocked: {e})", []
    checks = [c for c in job.get("checks") or [] if isinstance(c, dict)]
    out = [f"**{job['id']} is ready for your review.**", ""]
    failed = [c for c in job.get("checks") or [] if isinstance(c, dict) and str(c.get("result", "")).lower() == "fail"]
    if failed:  # the private preview is still uploaded so Mitch can see it, but a fail is never buried
        out += [f"**WARNING: the reviewer FAILED {len(failed)} check(s). Don't approve until you've read them below.**", ""]
    if o.get("youtube_preview"):
        out += [f"Watch it (private, only you can see it): {o.get('youtube_url')}",
                f"YouTube Studio: {o.get('youtube_studio_url')}", ""]
    else:
        out += ["The private preview upload didn't work, so the video is attached to the workflow run "
                "as an artifact instead.", ""]
    out += [f"**Title:** {script.get('title')}",
            f"**Goes public at:** {when or 'no slot (scheduling is off)'} if you approve now "
            "(the next free slot is picked again at approval)", "",
            "**Description:**", "```", desc, "```"]
    pk = script.get("packaging") if isinstance(script.get("packaging"), dict) else {}
    pattern = ", ".join(f"{k}: {pk[k]}" for k in ("title_pattern", "hashtag_set", "cta_type", "series") if pk.get(k))
    if pattern:
        out += [f"Packaging pattern (logged for the learning loop): {pattern}"]
    if warnings:
        out += ["**Rule warnings:**"] + [f"- {w}" for w in warnings]
    if checks:
        out += ["", "**Reviewer checks:**"]
        out += [f"- {c.get('result', '?')}: {c.get('name')}" + (f" ({c.get('detail')})" if c.get("detail") else "")
                for c in checks]
    out += ["", "Reply `approve` or `reject`."]
    return "\n".join(out)


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------

def approver_ok(comment: dict, approver: str) -> bool:
    user = (comment.get("user") or {}).get("login", "")
    return bool(approver) and user.lower() == approver.lower() and comment.get("author_association") == "OWNER"


def parse_command(text: str):
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    m = CMD_RE.match(first)
    if not m:
        return None
    if m.group(1):
        return ("pick", int(m.group(2)))
    cmd = m.group(3).lower()
    if cmd == "approve":
        rest = first[m.end():].strip()
        if rest and re.match(r"(?:at\s+)?\d", rest, re.I):
            return ("approve", parse_time(rest) or "bad")
    return (cmd, None)


TIME_RE = re.compile(r"^(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", re.I)


def parse_time(text: str):
    """'6pm', '6:30 pm', '18:00', 'at 9am' -> 'HH:MM' (24 h, in the schedule's time zone), or None if it isn't a time."""
    m = TIME_RE.match((text or "").strip())
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if mi > 59 or (ap and not 1 <= h <= 12) or h > 23:
        return None
    if ap == "pm" and h != 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not ap and not m.group(2):
        return None   # a bare number like "approve 6" is a guess
    return f"{h:02d}:{mi:02d}"


STOP_RE = re.compile(r"^\s*/?(cancel|restart)\b(?:\s+(all|topic|pick))?", re.I)


def parse_stop(comment: dict):
    """cancel | restart_topic | restart_all, or None. A bare `restart` is not a command (it would be a guess)."""
    body = (comment.get("body") or "").strip()
    m = STOP_RE.match(body.splitlines()[0]) if body else None
    if not m:
        return None
    if m.group(1).lower() == "cancel":
        return "cancel"
    return {"all": "restart_all", "topic": "restart_topic", "pick": "restart_topic"}.get((m.group(2) or "").lower())


def is_cancel(comment: dict) -> bool:   # kept for older callers
    return parse_stop(comment) == "cancel"


def cancel_check(root: Path, event: dict, gh, approver: str) -> dict:
    """First half of cancel / restart, before any run is stopped: owner only, and only a step where it makes
    sense. {"ok": bool, "job": id}. A refusal is posted on the issue."""
    comment, issue = event.get("comment") or {}, event.get("issue") or {}
    job_id, cmd = job_of_issue(issue), parse_stop(comment)
    if not job_id or not cmd or not approver_ok(comment, approver):
        return {"ok": False, "job": job_id or ""}
    why = guard(root, job_id, cmd)
    if why:
        gh.comment(issue.get("number"), f"Can't do that now. {why}")
        return {"ok": False, "job": job_id}
    return {"ok": True, "job": job_id}


def reset_for_rebuild(root: Path, job_id: str, via: str) -> None:
    """Restart from the chosen topic: same story, everything built so far is dropped. The old YouTube video (already
    made private by unschedule) is forgotten by the record so a fresh preview gets made."""
    job = jobrecord.load(root, job_id)
    keep = {k: v for k, v in (job.get("outputs") or {}).items() if k in ("github_issue", "youtube_uploads")}
    old = (job.get("outputs") or {}).get("youtube_video_id")
    job["outputs"], job["checks"] = keep, []
    keep["restarted_at"] = jobrecord.now()
    if old:
        keep["previous_youtube_video_id"] = old
    jobrecord.set_state(job, "script", "queued", f"Restarted from the chosen topic {via}")
    jobrecord.save(root, job)
    script = root / "scripts" / f"{job_id}.json"
    if script.exists():
        script.unlink()


def cancel_job(root: Path, event: dict, gh, approver: str, youtube=None) -> dict:
    """Second half, after the running build/publish was stopped. Handles cancel, restart_topic, restart_all.

    - never deletes a video, never touches a public one
    - uploaded but not public yet (private preview, or private with a publishAt): it stays private and the
      publish time is cleared, so it can't go public on its own. If YouTube can't be reached nothing changes.
    - returns {"follow": "build" | "research" | ""}: what the workflow starts next
    """
    import publish
    comment, issue = event.get("comment") or {}, event.get("issue") or {}
    job_id, num, cmd = job_of_issue(issue), issue.get("number"), parse_stop(comment)
    none = {"action": "none", "job": job_id or "", "follow": ""}
    if not job_id or not cmd or not approver_ok(comment, approver):
        return none
    why = guard(root, job_id, cmd)
    if why:
        gh.comment(num, f"Can't do that now. {why}")
        return none
    job = jobrecord.load(root, job_id)
    via = f"by @{comment['user']['login']} on GitHub issue #{num}"
    result = "none"
    if (job.get("outputs") or {}).get("youtube_video_id"):
        try:
            result = publish.unschedule(root, job_id, youtube=youtube)
        except publish.PublishError as e:
            gh.comment(num, f"Couldn't {cmd.replace('_', ' ')} safely: {e}\n\nThe running build was stopped, but the video "
                            "was not changed. Try again, or set it to private in YouTube Studio.")
            return none
    if result == "public":
        gh.comment(num, "It already went public, so I left it alone. Nothing was deleted or hidden.")
        return none
    old = {"cleared": "The old video stays private and its publish time is cleared, so it can never go public on its own.",
           "private": "The old video stays private. Delete it in YouTube Studio if you like.",
           "gone": "The old YouTube video no longer exists.",
           "none": "Nothing had been uploaded."}[result]
    if cmd == "restart_topic":
        reset_for_rebuild(root, job_id, via)
        topic = (job.get("topic") or "the chosen story")
        gh.comment(num, f"Restarting from the chosen topic: {topic}. Building the video again; I'll post the preview here. {old}")
        return {**none, "follow": "build"}
    job = jobrecord.load(root, job_id)
    job.setdefault("outputs", {})["cancelled_at"] = jobrecord.now()
    jobrecord.set_state(job, job["stage"], "rejected", f"Cancelled {via} at step {job.get('stage')}")
    jobrecord.save(root, job)
    extra = " Starting a fresh run from the very beginning: new research, new stories." if cmd == "restart_all" else ""
    gh.comment(num, f"Cancelled. Any running build was stopped. {old}{extra}")
    gh.close(num)
    return {**none, "follow": "research" if cmd == "restart_all" else ""}


def owns_run(display_title: str, job_id: str) -> bool:
    """Is this Daily Shorts run working on job_id? Its run-name starts with the job id: an issue reply run is named
    after the job's issue ("job-0005 · Pick today's story ..."), a restart build "job-0005 · Build again".
    A research run ("Daily Shorts") or another video's run is never this job's, so cancel leaves it alone."""
    t = (display_title or "").strip()
    return bool(job_id) and (t == job_id or t.startswith(job_id + " "))


def runs_to_stop(runs: list, job_id: str) -> list:
    """The ids of the active runs that belong to job_id only (cancel/restart must never stop another video's run)."""
    return [r["id"] for r in runs if owns_run(r.get("display_title") or "", job_id)]


def job_of_issue(issue: dict) -> str | None:
    labels = [(l.get("name") if isinstance(l, dict) else l) for l in issue.get("labels") or []]
    if LABEL not in labels:
        return None
    m = JOB_MARK_RE.search(issue.get("body") or "")
    return m.group(1) if m else None


def guard(root: Path, job_id: str, command: str) -> str | None:
    """Why this command is out of step right now (a plain sentence), or None when it is fine.

    Belt and braces behind the status page: a stray or stale button press must not start, approve
    or break a job that is at a different step."""
    import flowstep
    try:
        job = jobrecord.load(root, job_id)
    except (OSError, ValueError):
        return None   # the action itself reports a missing record
    why = flowstep.refusal(job, command)
    if why:
        return why
    # Several videos may run at once (up to max_active_workflows), so a pick no longer waits for the other video.
    # The same story twice is refused in handle_comment, where the picked number is known.
    if command in UPLOADING_COMMANDS:
        why = budget_refusal(root, skip=job_id)
        if why:
            return why
    return None


# --------------------------------------------------------------------------
# Several videos at once ("workflows"). Limits live in templates/automation.json.

UPLOADING_COMMANDS = ("pick", "retry", "restart_topic")   # each ends in a new private preview upload


def limits(root: Path) -> dict:
    try:
        cfg = jobrecord.read_json(root / "templates" / "automation.json")
    except (OSError, ValueError):
        cfg = {}
    return {"max_active": int(cfg.get("max_active_workflows") or 3),
            "upload_budget": int(cfg.get("daily_upload_budget") or 6)}


def active_jobs(root: Path, skip: str | None = None) -> list:
    """Videos still on their way (steps 1 to 5: research, pick, build, preview, scheduling). A scheduled or public
    video, or an ended one, no longer takes a workflow slot."""
    import flowstep
    out = []
    for j in jobrecord.list_jobs(root):
        if j.get("id") == skip or jobrecord.mode(j) == "auto":   # the automatic daily video never uses a workflow slot
            continue
        d = flowstep.daily_step(j)
        if d["who"] != "ended" and 1 <= d["step"] <= 5:
            out.append((j, d))
    return out


def quota_day_start(now=None):
    """YouTube's API quota resets at midnight Pacific time (3 AM New York), not on a rolling 24 hours."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Los_Angeles"))
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def uploads_last_24h(root: Path, now=None) -> list:
    """Times of every YouTube upload (previews and direct uploads) since the quota reset (midnight Pacific), oldest first.
    The name stayed; Mitch's 3 restart presses on 2026-12-19 were refused by a rolling 24 hours that counted
    yesterday's evening uploads, which YouTube had already forgotten."""
    from datetime import datetime, timezone
    start = quota_day_start(now)
    seen = []
    for j in jobrecord.list_jobs(root):
        for t in (j.get("outputs") or {}).get("youtube_uploads") or []:
            try:
                at = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if at >= start:
                seen.append(at)
    return sorted(seen)


def budget_refusal(root: Path, now=None, skip: str | None = None, sister=None) -> str | None:
    """YouTube allows about 6 uploads a day (API quota 10,000 units, an upload costs 1,600). Every pick, retry and
    restart ends in a new upload, so refuse when today's uploads PLUS the other videos still building (each
    will upload its preview soon) already use the budget. Shared by every workflow, so parallel videos can't overrun it.
    Since 2026-12-19 (Mitch: the limit is the same on every dashboard) it also counts the affiliate channel's uploads
    today (same Google project, same quota; templates/automation.json youtube_quota_shared_with) and refuses when
    YouTube itself said "quota used up" or "upload limit" in a log today."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    import youtube_limit
    budget, ups = limits(root)["upload_budget"], uploads_last_24h(root, now)
    building = [j["id"] for j, d in active_jobs(root, skip=skip) if d["step"] == 3]
    if sister is None:
        sister = youtube_limit.fetch_sister(_shared_with_url(root))
    start = quota_day_start(now)
    there = sum(1 for t in (sister or {}).get("uploads") or [] if (a := youtube_limit._dt(t)) and a >= start)
    reset = (start + timedelta(days=1)).astimezone(ZoneInfo("America/New_York")).strftime('%-I:%M %p')
    hits = youtube_limit.limit_hits(jobrecord.list_jobs(root), now)
    sister_hit = (sister or {}).get("quota_hit_at")
    if hits["quota"] or (sister_hit and youtube_limit._dt(sister_hit) >= start):
        return f"YouTube said today's upload limit is used up. It resets at {reset} New York time; try again then"
    if hits["channel"]:
        return f"YouTube said this channel hit its daily upload limit. It resets at {reset} New York time; try again then"
    if len(ups) + there + len(building) < budget:
        return None
    soon = f" plus {len(building)} still building ({', '.join(building)})" if building else ""
    other = f" and {there} on the {sister.get('name') or 'other channel'}" if there else ""
    if len(ups) + there < budget:
        return (f"YouTube's daily upload budget is full: {len(ups)} uploads today{other}{soon}, of {budget}. "
                "Wait for a build to finish, or try again after 3 AM New York time")
    return (f"YouTube's daily upload budget is used up ({len(ups) + there} of {budget} uploads since its 3 AM New York reset"
            f"{f', {there} of them on the ' + (sister.get('name') or 'other channel') if there else ''}{soon}). "
            f"It resets at {reset} New York time; try again then")


def _shared_with_url(root: Path) -> str | None:
    try:
        cfg = jobrecord.read_json(root / "templates" / "automation.json")
    except (OSError, ValueError):
        return None
    return ((cfg or {}).get("youtube_quota_shared_with") or {}).get("status_url")


def taken_stories(root: Path, date: str | None, skip: str | None = None) -> dict:
    """{TICKER: job id} stories from the same research day that another, not ended, video already picked."""
    import flowstep
    out = {}
    for j in jobrecord.list_jobs(root):
        inp = j.get("inputs") or {}
        if j.get("id") == skip or not inp.get("ticker") or inp.get("research_date") != date:
            continue
        if flowstep.daily_step(j)["who"] != "ended":
            out[str(inp["ticker"]).upper()] = j["id"]
    return out


def new_workflow(root: Path, today: str | None = None) -> dict:
    """'Create new workflow': one more video, the WHOLE process like any other (Mitch, 2026-12-17): its own research,
    own story list, own pick issue, build, preview, approve. This only reserves the job (research/running) with its own
    list file, so the research step writes there and never overwrites another video's list.
    Returns {"result": "reserved" | "refused", "job", "file", "avoid", "why"}."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = today or datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    lim, active = limits(root), active_jobs(root)
    if len(active) >= lim["max_active"]:
        names = ", ".join(f"{j['id']} (step {d['step']})" for j, d in active)
        return {"result": "refused", "why": f"{len(active)} of {lim['max_active']} workflows are already running: {names}. "
                                            "Finish, schedule or cancel one first"}
    why = budget_refusal(root)
    if why:
        return {"result": "refused", "why": why}
    job_id = jobrecord.next_id(root)
    file = f"data/research/{today}/{job_id}.json"
    avoid = sorted(taken_stories(root, today))
    job = {"id": job_id, "topic": f"Research {today}", "stage": "research", "status": "running",
           "inputs": {"research_date": today, "candidates_file": file, "started_as": "new workflow", "mode": "instant",
                      "avoid_tickers": avoid},
           "outputs": {"candidates": file}, "logs": [], "checks": [], "created_at": jobrecord.now()}
    jobrecord.log(job, "New workflow: own research started" + (f" (skipping {', '.join(avoid)}, already being made)" if avoid else ""))
    jobrecord.save(root, job)
    return {"result": "reserved", "job": job_id, "file": file, "avoid": " ".join(avoid)}


def handle_comment(root: Path, event: dict, gh: GitHub, approver: str) -> dict:
    """Returns {"action": build|publish|none, "job": id, "reply": text or None}."""
    import server
    comment, issue = event.get("comment") or {}, event.get("issue") or {}
    job_id = job_of_issue(issue)
    cmd = parse_command(comment.get("body"))
    if not job_id or not cmd:
        return {"action": "none", "job": job_id or "", "reply": None}
    if not approver_ok(comment, approver):
        return {"action": "none", "job": job_id, "reply": None}   # silently ignore other people
    num = issue.get("number")
    via = f"by @{comment['user']['login']} on GitHub issue #{num}"
    why = guard(root, job_id, cmd[0])
    if why:
        return {"action": "none", "job": job_id, "reply": f"Can't do that now. {why}"}
    try:
        if cmd[0] == "pick":
            job = jobrecord.load(root, job_id)
            date = (job.get("inputs") or {}).get("research_date")
            try:
                ticker = str(server.find_candidate(server.load_candidates(root, date, jobrecord.candidates_file(job)), rank=cmd[1]).get("ticker", "")).upper()
            except server.ActionError:
                ticker = ""
            other = taken_stories(root, date, skip=job_id).get(ticker) if ticker else None
            if other:
                return {"action": "none", "job": job_id,
                        "reply": f"Can't do that now. {ticker} is already being made by {other}. Pick another number"}
            job = server.pick(root, date, rank=cmd[1], job_id=job_id, via=via)
            note_streak(root, "pick", cmd[1] == recommended_rank(root, date, jobrecord.candidates_file(job)))
            return {"action": "build", "job": job_id,
                    "reply": f"Picked #{cmd[1]}: {job.get('topic')}. Building the video now; "
                             "I'll post the preview here."}
        if cmd[0] == "retry":
            with server.LOCK:
                job = jobrecord.load(root, job_id)
                if job.get("status") != "failed" or job.get("stage") not in RETRY_STAGES:
                    raise server.ActionError(f"{job_id} is {job.get('stage')}/{job.get('status')}; "
                                             "retry is for a failed build")
                (job.get("outputs") or {}).pop("claude_limit", None)
                jobrecord.set_state(job, "script", "queued", f"Build retried {via}")
                jobrecord.save(root, job)
            return {"action": "build", "job": job_id, "reply": "Building it again. I'll post the preview here."}
        if cmd[0] == "approve":
            if cmd[1] == "bad":
                return {"action": "none", "job": job_id, "reply": "Can't read that time, so nothing was approved. "
                        "Reply `approve` for the usual slot, or `approve 6pm` / `approve 18:00` (New York time)."}
            server.approve(root, job_id, via=via)
            job = jobrecord.load(root, job_id)
            if cmd[1]:
                job.setdefault("inputs", {})["publish_time"] = cmd[1]
                jobrecord.log(job, f"Publish time {cmd[1]} chosen in the approve reply")
                jobrecord.save(root, job)
            elif (job.get("inputs") or {}).pop("publish_time", None):
                # A plain `approve` after an earlier `approve 6pm` means the usual way again: an old time must not stick
                # (it would keep an Instant video from going public right away, or hold a Daily one off its slot).
                jobrecord.log(job, "Plain approve: the earlier chosen publish time is cleared")
                jobrecord.save(root, job)
            note_streak(root, "approve", True)
            return {"action": "publish", "job": job_id,
                    "reply": "Approved. Scheduling it now" + (f" for {cmd[1]} (next time that is at least 45 min away)." if cmd[1] else ".")}
        server.reject(root, job_id, via=via)
        note_streak(root, "approve", False)
        return {"action": "none", "job": job_id,
                "reply": "Rejected. Nothing will be published; the private preview stays private "
                         "(delete it in YouTube Studio if you like).", "close": True}
    except server.ActionError as e:
        return {"action": "none", "job": job_id, "reply": f"Can't do that: {e}"}


def recommended_rank(root: Path, date: str | None, file: str | None = None):
    try:
        cands = jobrecord.read_json(root / (file or f"data/research/{date}/candidates.json"))
    except (OSError, ValueError):
        return None
    if isinstance(cands, dict):
        cands = cands.get("candidates", [])
    ok = sorted([c for c in cands if not c.get("rejected")], key=lambda c: c.get("rank", 99))
    return ok[0].get("rank") if ok else None


def note_streak(root: Path, item: str, matched_suggestion: bool) -> None:
    """Approval-confidence rule (Mitch, 2026-12-14): count how often the suggestion was taken in a row.

    Only counts. Auto-pick and auto-approve stay off (templates/automation.json); turning either on
    needs Mitch's say-so and, for approve, a CLAUDE.md change.
    """
    path = root / "data" / "automation-streaks.json"
    try:
        data = jobrecord.read_json(path)
    except (OSError, ValueError):
        data = {}
    entry = data.setdefault(item, {"in_a_row": 0})
    entry["in_a_row"] = entry["in_a_row"] + 1 if matched_suggestion else 0
    entry["updated_at"] = jobrecord.now()
    jobrecord.write_json(path, data)


class AlreadyOpen(Exception):
    """Today's pick issue exists already (for example a second manual run the same day)."""


def waiting_for_pick(root: Path) -> str:
    """The newest job waiting for a pick that has no issue yet."""
    open_issue = None
    for job in jobrecord.list_jobs(root):
        if (job.get("stage"), job.get("status")) == ("research", "awaiting"):
            issue = (job.get("outputs") or {}).get("github_issue")
            if not issue:
                return job["id"]
            open_issue = open_issue or (job["id"], issue)
    if open_issue:
        raise AlreadyOpen(f"{open_issue[0]} is already waiting for your pick on issue #{open_issue[1]}")
    # Today's research already ran and was picked (for example a very late cron after a manual run): not an error.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    for job in jobrecord.list_jobs(root):
        past_research = (job.get("stage"), job.get("status")) != ("research", "failed") and job.get("stage") != "research"
        if (job.get("inputs") or {}).get("research_date") == today and past_research:
            raise AlreadyOpen(f"today's research ({today}) already ran and {job['id']} is past the pick, so no new issue")
    raise BotError("no job is waiting for a pick: did the research step finish?")


def open_research_issue(root: Path, job_id: str, gh: GitHub) -> int:
    import server
    if job_id in (None, "", "auto"):
        job_id = waiting_for_pick(root)
    job = jobrecord.load(root, job_id)
    date = (job.get("inputs") or {}).get("research_date")
    data = server.load_candidates(root, date, jobrecord.candidates_file(job))
    if data.get("sample"):
        raise BotError("the candidates file is made-up sample data; no issue opened")
    gh.ensure_label(LABEL)
    issue = gh.create_issue(f"{job_id} · Pick today's story ({date})", research_body(job, data, taken_stories(root, date, skip=job_id)), [LABEL])
    job = jobrecord.load(root, job_id)
    job.setdefault("outputs", {})["github_issue"] = issue.get("number")
    jobrecord.log(job, f"Pick requested on GitHub issue #{issue.get('number')}")
    jobrecord.save(root, job)
    return issue.get("number")


def issue_number(root: Path, job_id: str) -> int:
    n = (jobrecord.load(root, job_id).get("outputs") or {}).get("github_issue")
    if not n:
        raise BotError(f"{job_id} has no GitHub issue")
    return int(n)


def failure_info(root: Path, job_id: str, errs: list) -> dict:
    """The real why + exact fix of a failed step (failure_reason.classify), from the last claude output and the record's errors."""
    import failure_reason
    text = "\n".join(str(e) for e in errs)
    try:
        last = json.loads((root / "data" / "usage" / "last_run.txt").read_text())
        if last.get("job") in (job_id, None) and last.get("rc"):
            text = str(last.get("tail") or "") + "\n" + text
    except (OSError, ValueError):
        pass
    return failure_reason.classify(text)


def failure_text(root: Path, job_id: str, stage: str) -> str:
    try:
        if (jobrecord.load(root, job_id).get("outputs") or {}).get("claude_limit"):
            return (f"Claude usage limit reached for {job_id}. Nothing is broken and nothing was uploaded; "
                    "the dashboard, approving, rejecting and scheduling still work.\n\n"
                    "Reply `retry` after your Claude usage resets.")
    except (OSError, ValueError):
        pass
    try:
        job = jobrecord.load(root, job_id)
        errs = [l.get("message") for l in job.get("logs") or [] if isinstance(l, dict) and l.get("level") == "error"]
    except (OSError, ValueError):
        errs = []
    run = ""
    if os.environ.get("GITHUB_SERVER_URL") and os.environ.get("GITHUB_RUN_ID"):
        run = (f"\n\nRun log: {os.environ['GITHUB_SERVER_URL']}/{os.environ.get('GITHUB_REPOSITORY')}"
               f"/actions/runs/{os.environ['GITHUB_RUN_ID']}")
    r = failure_info(root, job_id, errs)
    last = f"\n\nWhy: {r['why']}\nFix: {r['fix']}" + (f"\n\nLast error: {errs[-1]}" if errs else "")
    retry = {"build": "Reply `retry` to build it again.",
             "publish": "Reply `approve` again to retry the upload."}.get(stage, "")
    return f"The {stage} step failed for {job_id}.{last}{run}\n\n{retry}".strip()


# --------------------------------------------------------------------------
# Auto daily (Mitch, 2026-12-30): ONE fully automatic video a day, no pick and no approve. Builds from 10 AM New York,
# goes public at 9 PM. Only one can be on its way at a time. templates/automation.json "auto_daily" holds the numbers.

AUTO_DEFAULTS = {"enabled": True, "start_hour": 16.5, "start_until_hour": 19.5, "publish_hour": 21, "min_build_hours": 1.5, "max_attempts_a_day": 2,
                 "fresh_move_percent": 3.0, "fresh_max_age_hours": 44}

# Words that go wrong when the video is watched later (Mitch, 2026-12-31: built after the 4 PM close, public at 9 PM the same
# day). "today" is allowed (it is made and public on the same trading day) but a weekday is clearer and still right later.
STALE_WORDS = re.compile(r"\b(tonight|this (?:morning|afternoon|evening|week)|right now|just now|yesterday|tomorrow|"
                         r"moments ago|minutes ago|hours ago|so far|currently|as we speak)\b", re.I)

# US stock market holidays (full closes), New York dates; weekends are closed too.
MARKET_HOLIDAYS = {"2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
                   "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}


def market_open_on(day) -> bool:
    """Did the US stock market trade on this date (a datetime.date)?"""
    return day.weekday() < 5 and day.strftime("%Y-%m-%d") not in MARKET_HOLIDAYS


def auto_config(root: Path) -> dict:
    try:
        cfg = jobrecord.read_json(root / "templates" / "automation.json").get("auto_daily") or {}
    except (OSError, ValueError):
        cfg = {}
    return {**AUTO_DEFAULTS, **cfg}


def auto_jobs(root: Path, day: str) -> list:
    """Automatic videos whose publish day (New York date) is `day`."""
    return [j for j in jobrecord.list_jobs(root)
            if jobrecord.mode(j) == "auto" and (j.get("inputs") or {}).get("publish_day") == day]


def _clock(h) -> str:
    """16.5 -> '4:30 PM'."""
    h = float(h); hh, mm = int(h), int(round((h - int(h)) * 60))
    return f"{(hh - 1) % 12 + 1}:{mm:02d} {'PM' if hh >= 12 else 'AM'}"


def auto_target(now, cfg: dict):
    """The next publish time (9 PM New York) a video started `now` can still make: today when at least min_build_hours
    are left, else tomorrow. Returns an aware datetime in New York time."""
    from datetime import timedelta
    noon = now.replace(hour=int(cfg["publish_hour"]), minute=0, second=0, microsecond=0)
    if now + timedelta(hours=float(cfg["min_build_hours"])) > noon:
        noon += timedelta(days=1)
    return noon


def auto_check(root: Path, now=None, force: bool = False) -> dict:
    """Can an Auto video be started right now? {"ok": True, "target": <9 PM New York>, "mine": [...]} or {"ok": False, "why": ...}.
    Used by auto_start and by the dashboard button (status.json auto_button), so both always agree."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    import flowstep
    cfg = auto_config(root)
    now = now or datetime.now(ZoneInfo("America/New_York"))
    if not cfg["enabled"]:
        return {"ok": False, "why": "the automatic daily video is switched off (templates/automation.json auto_daily.enabled)"}
    autos = [j for j in jobrecord.list_jobs(root) if jobrecord.mode(j) == "auto"]
    for j in autos:   # only one on its way
        d = flowstep.daily_step(j, now.astimezone(timezone.utc))
        if d["who"] not in ("ended", "failed") and 1 <= d["step"] <= 5:
            return {"ok": False, "why": f"{j['id']} (automatic) is already being built: only one can exist"}
    hr = now.hour + now.minute / 60   # Mitch, 2026-12-31: builds after the 4 PM close, same day, public at 9 PM (also for the button)
    if hr < float(cfg["start_hour"]):
        return {"ok": False, "why": f"too early: it starts at {_clock(cfg['start_hour'])} New York time, after the 4 PM market close"}
    if hr >= float(cfg["start_until_hour"]):
        return {"ok": False, "why": f"too late for today ({_clock(cfg['start_until_hour'])} New York time passed); it starts again tomorrow at {_clock(cfg['start_hour'])}"}
    target = now.replace(hour=int(cfg["publish_hour"]), minute=0, second=0, microsecond=0)
    day = target.strftime("%Y-%m-%d")
    mine = auto_jobs(root, day)
    ok = [j for j in mine if flowstep.daily_step(j, now.astimezone(timezone.utc))["who"] != "failed" and j.get("status") != "rejected"]
    if ok:
        return {"ok": False, "why": f"the video for {day} 9 PM already exists: {ok[0]['id']}"}
    if not force and len(mine) >= int(cfg["max_attempts_a_day"]):
        return {"ok": False, "why": f"{len(mine)} attempts for {day} already failed; it tries again tomorrow at {_clock(cfg['start_hour'])}"}
    return {"ok": True, "target": target, "day": day, "mine": mine, "now": now}


def auto_start(root: Path, force: bool = False, now=None) -> dict:
    """Reserve today's automatic video (see auto_check for when). It starts at 4:30 PM New York time (Mitch, 2026-12-31: the
    market closed at 4, so the whole day's stories and prices are out) and goes public at 9 PM the same day. Result
    "reserved" (job, file, avoid) or "skip" (why). `force` (the dashboard button) ignores only the 2-attempts limit: the
    hours, one-at-a-time and one-per-day rules always hold, so the button can never start a second video."""
    from datetime import timezone
    c = auto_check(root, now, force)
    if not c["ok"]:
        return {"result": "skip", "why": c["why"]}
    target, day, mine, now = c["target"], c["day"], c["mine"], c["now"]
    why = budget_refusal(root)
    if why:
        return {"result": "skip", "why": why}
    today = now.strftime("%Y-%m-%d")
    job_id = jobrecord.next_id(root)
    file = f"data/research/{today}/{job_id}.json"
    avoid = sorted(taken_stories(root, today))
    hours = max(0, round((target - now).total_seconds() / 3600, 1))
    job = {"id": job_id, "topic": f"Research {today}", "stage": "research", "status": "running",
           "inputs": {"research_date": today, "candidates_file": file, "started_as": "auto daily", "mode": "auto",
                      "avoid_tickers": avoid, "attempt": len(mine) + 1,
                      "publish_target": target.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "publish_day": day, "publish_weekday": target.strftime("%A %B %-d"), "hours_to_publish": hours},
           "outputs": {"candidates": file}, "logs": [], "checks": [], "created_at": jobrecord.now()}
    jobrecord.log(job, f"Auto daily: research started by itself for {target.strftime('%A %B %-d')} 9 PM, {hours} h from now"
                       + (f" (skipping {', '.join(avoid)}, already being made)" if avoid else ""))
    jobrecord.save(root, job)
    return {"result": "reserved", "job": job_id, "file": file, "avoid": " ".join(avoid)}


def auto_note(root: Path, job_id: str) -> str:
    """One paragraph for the research and build agents: when this video goes public and what that means for the story and wording."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    inp = jobrecord.load(root, job_id).get("inputs") or {}
    day = datetime.fromisoformat(inp["publish_day"]).date() if inp.get("publish_day") else datetime.now(ZoneInfo("America/New_York")).date()
    text = (f"This video is made after the 4 PM US market close and goes public on {inp.get('publish_weekday', 'the same day')} at 9 PM New York "
            "time, so it can use the whole day's stories. Use only that trading day's OFFICIAL CLOSE (check that the data source's "
            "latest daily bar is that day's, not an earlier day or a live quote), and say so honestly ('closed at', 'ended the day'). "
            "It may be watched days later: prefer the weekday ('on Thursday') to 'today', and never use tonight, this morning, this "
            "afternoon, right now, just now, yesterday, tomorrow, currently or so far. Never a live price or 'is trading at'.")
    text += (" HOW TO RANK THE STORIES (Mitch, every day): recency first, then the best chance of views and interaction, for example a "
             "popular or controversial topic people argue about. Rank 1 is the one that will perform best.")
    if not market_open_on(day):
        text += (f" The US market was CLOSED on {day.strftime('%A %B %-d')} (weekend or holiday): there is no price move of that day, so "
                 "the story does not have to be that day's news: take something recent with the most potential for traction (earnings coming, "
                 "a company's news, a popular or controversial topic), and never call an older close today's: name its day ('Wednesday's close').")
    return text


def stale_words(script) -> list:
    """Time-bound words in the script's own words (not the description, hashtags or sources)."""
    skip = {"description", "hashtags", "sources", "source", "url", "credit", "credits"}
    found = []

    def walk(x, key=""):
        if isinstance(x, dict):
            for k, v in x.items():
                if k not in skip:
                    walk(v, k)
        elif isinstance(x, list):
            for v in x:
                walk(v, key)
        elif isinstance(x, str):
            found.extend(m.group(0).lower() for m in STALE_WORDS.finditer(x))
    walk(script)
    return sorted(set(found))


def auto_fresh(root: Path, now=None, price_of=None, unschedule=None) -> list:
    """Freshness check before a pre-built video goes public (the morning of its publish day). A video built the day
    before is stale when its stock moved by fresh_move_percent or more since the build, or it is older than
    fresh_max_age_hours. A stale one is taken back to private (publish time cleared), marked rejected with the reason, and
    the next auto-start builds a fresh one for the same 9 PM. Returns [(job id, reason)] of the ones taken back."""
    from datetime import datetime, timedelta, timezone
    cfg = auto_config(root)
    now = now or datetime.now(timezone.utc)
    out = []
    for j in jobrecord.list_jobs(root):
        o, inp = j.get("outputs") or {}, j.get("inputs") or {}
        at = o.get("youtube_publish_at")
        if jobrecord.mode(j) != "auto" or j.get("status") in ("rejected", "failed") or not at or o.get("cancelled_at"):
            continue
        t = datetime.fromisoformat(at.replace("Z", "+00:00"))
        if not (now < t <= now + timedelta(hours=4)):   # only on the publish morning, while it can still be taken back
            continue
        built = jobrecord.parse_time((j.get("timestamps") or {}).get("review_awaiting") or j.get("created_at"))
        reason = None
        if built and (now - built).total_seconds() / 3600 > float(cfg["fresh_max_age_hours"]):
            reason = f"built {round((now - built).total_seconds() / 3600)} hours ago, over the {cfg['fresh_max_age_hours']} hour limit"
        else:
            try:
                topic = jobrecord.read_json(root / "data" / j["id"] / "topic.json")
                old, ticker = float(topic["price"]), str(topic["ticker"])
                new = float((price_of or live_price)(ticker))
                move = (new / old - 1) * 100
                if abs(move) >= float(cfg["fresh_move_percent"]):
                    reason = f"{ticker} moved {move:+.1f}% since the video was built (${old:g} to ${new:g})"
            except Exception as e:  # noqa: BLE001  (no price: keep the video; never take back what we cannot judge)
                jobrecord.log(j, f"Freshness check could not read a price ({type(e).__name__}); kept as scheduled", "warning")
                jobrecord.save(root, j)
        if reason:
            if unschedule:
                unschedule(root, j["id"])
            j = jobrecord.load(root, j["id"])
            j.setdefault("outputs", {})["cancelled_at"] = jobrecord.now()
            j["outputs"]["stale_reason"] = reason
            jobrecord.set_state(j, j["stage"], "rejected", f"Auto daily took it back before it went public: {reason}", "warn")
            jobrecord.save(root, j)
            out.append((j["id"], reason))
    return out


def live_price(ticker: str) -> float:
    import yfinance as yf
    info = yf.Ticker(ticker).fast_info
    return float(info["last_price"])


def auto_pick(root: Path, job_id: str) -> dict:
    """The researcher's best story that no other video already took (candidates are ranked best first)."""
    import server
    job = jobrecord.load(root, job_id)
    if (job.get("stage"), job.get("status")) != ("research", "awaiting"):
        return {"result": "fail", "why": f"{job_id} is {job.get('stage')}/{job.get('status')}, so there is nothing to pick"}
    date = (job.get("inputs") or {}).get("research_date")
    try:
        data = server.load_candidates(root, date, jobrecord.candidates_file(job))
    except server.ActionError as e:
        return {"result": "fail", "why": str(e)}
    cands = data.get("candidates", []) if isinstance(data, dict) else data
    taken = taken_stories(root, date, skip=job_id)
    for c in sorted([c for c in cands if not c.get("rejected")], key=lambda c: c.get("rank", 99)):
        ticker = str(c.get("ticker", "")).upper()
        if ticker in taken:
            continue
        try:
            server.pick(root, date, rank=c.get("rank"), job_id=job_id, via="automatically (Auto daily: the researcher's best story)")
        except server.ActionError as e:
            return {"result": "fail", "why": str(e)}
        return {"result": "picked", "why": f"picked #{c.get('rank')} {ticker} for {job_id}"}
    return {"result": "fail", "why": "every story on the list was rejected or already taken by another video"}


def review_fail_names(job: dict) -> list:
    import status_check
    return status_check.review_fails(job)


def auto_approve(root: Path, job_id: str) -> dict:
    """Approve the finished video by itself (Mitch's permission for this workflow only, 2026-12-30), unless the reviewer
    lists a FAIL: a video with a real fault is not published without Mitch seeing it."""
    import server
    job = jobrecord.load(root, job_id)
    if jobrecord.mode(job) != "auto":
        return {"result": "refused", "why": f"{job_id} is not an automatic video; only Mitch approves those"}
    if (job.get("stage"), job.get("status")) != ("review", "awaiting"):
        return {"result": "refused", "why": f"{job_id} is {job.get('stage')}/{job.get('status')}; not ready to approve"}
    fails = review_fail_names(job)
    try:
        words = stale_words(jobrecord.read_json(root / "scripts" / f"{job_id}.json"))
    except (OSError, ValueError):
        words = []
    if words:   # a word that goes wrong when the video is watched later
        fails = fails + ["time-bound wording that is wrong a day later: " + ", ".join(words)]
    if fails:
        jobrecord.set_state(job, "review", "failed", "Auto daily did not publish: the reviewer lists " + "; ".join(fails[:3]), "error")
        jobrecord.save(root, job)
        return {"result": "blocked", "why": "reviewer FAIL: " + "; ".join(fails[:3])}
    server.approve(root, job_id, via="automatically (Auto daily, the reviewer found no fail)")
    return {"result": "approved", "why": f"{job_id} approved automatically"}


def auto_failure(root: Path, job_id: str, stage: str) -> None:
    """The dashboard's why + fix for a failed automatic video (there is no issue to comment on)."""
    job = jobrecord.load(root, job_id)
    errs = [l.get("message") for l in job.get("logs") or [] if isinstance(l, dict) and l.get("level") == "error"]
    info = failure_info(root, job_id, errs)
    info["fix"] = "Nothing to press: it tries again once today, then tomorrow. The run log has the details."
    job.setdefault("outputs", {})["failure"] = info
    jobrecord.save(root, job)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["research-issue", "handle-comment", "cancel-check", "cancel-comment", "preview-comment",
                                        "published-comment", "failure-comment", "runs-to-stop", "new-workflow",
                                        "auto-start", "auto-pick", "auto-approve", "auto-failure", "auto-note", "auto-wording", "auto-fresh"])
    ap.add_argument("--job")
    ap.add_argument("--stage", default="build")
    ap.add_argument("--force", action="store_true", help="auto-start: ignore the start window and the daily attempt limit")
    ap.add_argument("--root", default=str(REPO), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.command == "new-workflow":   # needs no GitHub token: it only reserves the job record
        res = new_workflow(root)
        print(f"new workflow {res['job']}: researching into {res['file']}" if res["result"] == "reserved"
              else f"no new workflow: {res.get('why')}")
        set_output(result=res["result"], job=res.get("job", ""), file=res.get("file", ""), avoid=res.get("avoid", ""))
        return 0
    if a.command in ("auto-note", "auto-wording", "auto-fresh"):
        if a.command == "auto-note":
            print(auto_note(root, a.job))
        elif a.command == "auto-wording":   # exit 1 + the words when the script has time-bound words (the build fixes them)
            words = stale_words(jobrecord.read_json(root / "scripts" / f"{a.job}.json"))
            print("time-bound words to remove: " + ", ".join(words) if words else "wording ok")
            return 1 if words else 0
        else:
            import publish
            taken = auto_fresh(root, unschedule=publish.unschedule)
            print("took back: " + "; ".join(f"{j} ({why})" for j, why in taken) if taken else "nothing stale")
            set_output(stale=",".join(j for j, _ in taken))
        return 0
    if a.command in ("auto-start", "auto-pick", "auto-approve", "auto-failure"):   # no GitHub token needed
        if a.command == "auto-start":
            res = auto_start(root, force=a.force)
            print(f"auto daily {res['result']}: {res.get('job') or res.get('why', '')}")
            set_output(result=res["result"], job=res.get("job", ""), file=res.get("file", ""), avoid=res.get("avoid", ""))
        elif a.command == "auto-pick":
            res = auto_pick(root, a.job)
            print(res["why"]); set_output(result=res["result"])
        elif a.command == "auto-approve":
            res = auto_approve(root, a.job)
            print(res["why"]); set_output(result=res["result"])
        else:
            auto_failure(root, a.job, a.stage)
        return 0
    if a.command == "runs-to-stop":   # stdin: JSON list of {id, display_title}; prints the ids that are this job's
        for rid in runs_to_stop(json.load(sys.stdin), a.job or ""):
            print(rid)
        return 0
    try:
        gh = github_from_env()
        if a.command == "research-issue":
            try:
                n = open_research_issue(root, a.job, gh)
                print(f"opened issue #{n}")
            except AlreadyOpen as e:
                print(f"nothing new to open: {e}")
        elif a.command == "handle-comment":
            event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
            approver = os.environ.get("APPROVER_LOGIN") or (event.get("repository") or {}).get("owner", {}).get("login", "")
            res = handle_comment(root, event, gh, approver)
            if res.get("reply"):
                gh.comment(event["issue"]["number"], res["reply"])
            if res.get("close"):
                gh.close(event["issue"]["number"])
            set_output(action=res["action"], job=res["job"])
        elif a.command in ("cancel-check", "cancel-comment"):
            event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
            approver = os.environ.get("APPROVER_LOGIN") or (event.get("repository") or {}).get("owner", {}).get("login", "")
            if a.command == "cancel-check":
                res = cancel_check(root, event, gh, approver)
                set_output(ok="true" if res["ok"] else "false", job=res["job"])
            else:
                set_output(follow=cancel_job(root, event, gh, approver).get("follow", ""), job=job_of_issue(event.get("issue") or {}) or "")
        elif a.command == "preview-comment":
            gh.comment(issue_number(root, a.job), preview_body(root, jobrecord.load(root, a.job)))
        elif a.command == "published-comment":
            o = jobrecord.load(root, a.job).get("outputs") or {}
            when = o.get("youtube_publish_at")
            gh.comment(issue_number(root, a.job),
                       f"Done. {o.get('youtube_url')} " + (f"goes public at {when} (UTC)." if when else
                                                           f"is uploaded ({o.get('youtube_privacy')})."))
            gh.close(issue_number(root, a.job))
        elif a.command == "failure-comment":
            gh.comment(issue_number(root, a.job), failure_text(root, a.job, a.stage))
            try:   # the snapshot (flowstep) shows the same why + fix
                job = jobrecord.load(root, a.job)
                job.setdefault("outputs", {})["failure"] = failure_info(root, a.job, [l.get("message") for l in job.get("logs") or [] if isinstance(l, dict) and l.get("level") == "error"])
                jobrecord.save(root, job)
            except (OSError, ValueError):
                pass
    except (BotError, KeyError, OSError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
