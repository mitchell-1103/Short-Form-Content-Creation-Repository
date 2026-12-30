"""Which of the 8 daily steps a job is on, from its job record (and the video's visibility if known).

Used by the status page (status_check.py) and by the issue bot (issuebot.py) so both say the same thing.

 1 Research     the 7 AM auto-run finds stories
 2 Pick         YOU pick one
 3 Build        the pipeline writes, edits and reviews the video, then uploads a private preview
 4 Review       YOU watch the preview and approve or reject
 5 Schedule     the pipeline gives it a publishAt time
 6 Wait         scheduled, waiting for publishAt
 7 Go public    YouTube flips it to public (publishAt just passed)
 8 Pin comment  YOU pin the first comment in YouTube Studio (cannot be checked)
"""
from __future__ import annotations

import datetime as dt

STEPS = ["Research", "Pick", "Build", "Review", "Schedule", "Wait", "Go public", "Pin comment"]
BUILD_STAGES = ("script", "assets", "edit", "review")
PUBLIC_GRACE_MIN = 15
# stop / redo commands that make sense once something is running or uploaded
STOP = ["cancel", "restart_topic", "restart_all"]
# A failed or paused research has no pick issue yet, so the dashboard runs these as a workflow dispatch (retire_job):
# restart_all = retire the dead job and start research again, cancel = just retire it. Never a state with no action.
RESEARCH_FIX = ["restart_all", "cancel"]
STOP_COMMANDS = ("cancel", "restart_topic", "restart_all")


def _t(text):
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def daily_step(job: dict, now: dt.datetime | None = None, privacy: str | None = None) -> dict:
    """Same as _daily_step; the automatic daily video (inputs.mode auto) never offers a button."""
    d = _daily_step(job, now, privacy)
    if (job.get("inputs") or {}).get("mode") == "auto":
        d["allowed"] = []
    return d


def _daily_step(job: dict, now: dt.datetime | None = None, privacy: str | None = None) -> dict:
    """{step 1-8, label, who: you|pipeline|failed|done|ended, next, allowed: [commands that make sense now]}"""
    now = now or dt.datetime.now(dt.timezone.utc)
    stage, status = job.get("stage"), job.get("status")
    o = job.get("outputs") or {}

    def out(step, label, who, nxt, allowed=()):
        return {"step": step, "of": 8, "label": label, "who": who, "next": nxt, "allowed": list(allowed)}

    if status == "rejected" and o.get("cancelled_at"):
        return out(0, "Cancelled", "ended", "Nothing to do.")
    if status == "rejected":
        return out(0, "Rejected", "ended", "Nothing to do.")
    if status == "failed" and o.get("claude_limit") and stage != "publish":
        # Claude's usage limit, not a bug: grey "Paused" on the page (it keys on the word), one plain line, one fix.
        says = (o["claude_limit"] or {}).get("says") if isinstance(o["claude_limit"], dict) else None
        if stage == "research":
            return out(1, "Paused: Claude limit", "failed", says or "Claude usage is used up. After it resets, tap Restart research. Nothing is lost.", RESEARCH_FIX)
        return out(3, "Paused: Claude limit", "failed", says or "Claude usage is used up. Tap Restart after it resets.", ["retry"] + STOP)
    if status == "failed":
        if stage == "publish":
            f = o.get("failure") or {}
            return out(5, "Upload failed", "failed", (f"{f['why']} {f['fix']}" if f.get("why") else "Tap Approve to try again."), ["approve", "reject"] + STOP)
        if stage == "research":
            return out(1, "Research failed", "failed", "Tap Restart research to try again.", RESEARCH_FIX)
        f = o.get("failure") or {}
        return out(3, f"Build failed ({stage})", "failed", (f"{f['why']} {f['fix']}" if f.get("why") else "Tap Restart. The reason is in the run log (link below)."), ["retry"] + STOP)
    if stage == "research" and status in ("queued", "running"):
        return out(1, "Finding stories", "pipeline", "Research usually takes 5 to 10 minutes. Your story list will show up here.")
    auto = (job.get("inputs") or {}).get("mode") == "auto"
    if stage == "research" and status == "awaiting" and auto:
        return out(2, "Choosing the story by itself", "pipeline", "Nothing to do. The best story is picked automatically.")
    if stage == "research" and status == "awaiting":
        return out(2, "Pick a story", "you", "Tap Pick on one story.", ["pick", "cancel", "restart_all"])
    if (stage == "research" and status == "done") or (stage in BUILD_STAGES and stage != "review" and status in ("queued", "running", "done")) \
            or (stage == "review" and status in ("queued", "running")):
        return out(3, "Building video" + (f" ({stage})" if stage in BUILD_STAGES else ""), "pipeline",
                   "Wait about 10 to 20 minutes. The preview will show up here.", STOP)
    if stage == "review" and status == "awaiting" and auto:
        return out(4, "Checking, then publishing by itself", "pipeline", "Nothing to do. It is approved automatically when the checks pass.")
    if stage == "review" and status == "awaiting":
        return out(4, "Watch, then approve", "you", "Watch it. Then tap Approve or Reject.", ["approve", "reject"] + STOP)
    if status == "approved" or (stage == "publish" and status in ("queued", "running")):
        return out(5, "Posting to YouTube", "pipeline", "Wait about 1 to 2 minutes. YouTube is taking the video.", STOP)
    if stage == "publish" and status == "done":
        at = _t(o.get("youtube_publish_at"))
        privacy = privacy or (o.get("youtube_privacy") if o.get("youtube_privacy") == "public" else None)   # an Instant video
        if privacy == "public" or (privacy is None and at and now >= at + dt.timedelta(minutes=PUBLIC_GRACE_MIN)):
            return out(8, "Live! Pin the first comment", "you",
                       "Post the comment below and pin it.")
        if at and now < at:
            return out(6, "Scheduled", "pipeline", "Nothing to do. It will go live on its own at the set time.", STOP)
        if at:
            return out(7, "Going live", "pipeline", "Wait about 15 minutes. YouTube is making it public.")
        return out(6, "Uploaded, no time set", "pipeline", "Set it in YouTube Studio.")
    return out(0, f"{stage}: {status}", "pipeline", "")


def refusal(job: dict, command: str, now: dt.datetime | None = None) -> str | None:
    """Plain reason a command is out of step now, or None if it is fine."""
    if (job.get("inputs") or {}).get("mode") == "auto":
        return "This is the automatic daily video: it picks, approves and publishes by itself, so there is nothing to press."
    d = daily_step(job, now)
    if command in d["allowed"]:
        return None
    if command in STOP_COMMANDS and d["step"] in (7, 8):
        return (f"Step {d['step']} of 8: {d['label']}. It is public or about to be. "
                "Cancel and restart never delete or hide a public video, so they are off now.")
    where = f"Step {d['step']} of 8: {d['label']}." if d["step"] else d["label"] + "."
    return f"{where} {d['next']}".strip()
