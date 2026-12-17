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
STOP_COMMANDS = ("cancel", "restart_topic", "restart_all")


def _t(text):
    try:
        return dt.datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def daily_step(job: dict, now: dt.datetime | None = None, privacy: str | None = None) -> dict:
    """{step 1-8, label, who: you|pipeline|failed|done|ended, next, allowed: [commands that make sense now]}"""
    now = now or dt.datetime.now(dt.timezone.utc)
    stage, status = job.get("stage"), job.get("status")
    o = job.get("outputs") or {}

    def out(step, label, who, nxt, allowed=()):
        return {"step": step, "of": 8, "label": label, "who": who, "next": nxt, "allowed": list(allowed)}

    if status == "rejected" and o.get("cancelled_at"):
        return out(0, "Cancelled: nothing more will happen", "ended", "Nothing to do. New stories come with tomorrow's 7 AM run.")
    if status == "rejected":
        return out(0, "Rejected: nothing will be published", "ended", "Nothing to do. New stories come with tomorrow's 7 AM run.")
    if status == "failed":
        if stage == "publish":
            return out(5, "Upload failed", "failed", "Approve again to retry the upload.", ["approve", "reject"] + STOP)
        if stage == "research":
            return out(1, "Research failed", "failed", "Run Daily Shorts by hand (Actions > Daily Shorts > Run workflow).")
        return out(3, f"Build failed at {stage}", "failed", "Tap Restart: from the topic, or from the very beginning. If it fails again, open the run log.", ["retry"] + STOP)
    if stage == "research" and status in ("queued", "running"):
        return out(1, "Finding today's stories", "pipeline", "Nothing to do. A pick list appears here when it finishes.")
    if stage == "research" and status == "awaiting":
        return out(2, "Waiting for your pick", "you", "Pick one story from the list.", ["pick", "cancel", "restart_all"])
    if (stage == "research" and status == "done") or (stage in BUILD_STAGES and stage != "review" and status in ("queued", "running", "done")) \
            or (stage == "review" and status in ("queued", "running")):
        return out(3, "Building the video" + (f" ({stage})" if stage in BUILD_STAGES else ""), "pipeline",
                   "Nothing to do. Watch and Approve buttons appear when the private preview is ready.", STOP)
    if stage == "review" and status == "awaiting":
        return out(4, "Preview ready: waiting for you", "you", "Watch the preview, then Approve or Reject.", ["approve", "reject"] + STOP)
    if status == "approved" or (stage == "publish" and status in ("queued", "running")):
        return out(5, "Scheduling it on YouTube", "pipeline", "Nothing to do. This moves on when the publish time is set.", STOP)
    if stage == "publish" and status == "done":
        at = _t(o.get("youtube_publish_at"))
        privacy = privacy or (o.get("youtube_privacy") if o.get("youtube_privacy") == "public" else None)   # an Instant video
        if privacy == "public" or (privacy is None and at and now >= at + dt.timedelta(minutes=PUBLIC_GRACE_MIN)):
            return out(8, "Public. Your last step: pin the first comment", "you",
                       "Post the first comment below as your channel and pin it. The page can't check this step.")
        if at and now < at:
            return out(6, "Scheduled: waiting for its publish time", "pipeline", "Nothing to do. YouTube makes it public at publishAt.", STOP)
        if at:
            return out(7, "Going public now", "pipeline", "Nothing to do. YouTube flips it within about 15 minutes.")
        return out(6, "Uploaded, no publish time set", "pipeline", "Open YouTube Studio to set visibility.")
    return out(0, f"{stage}: {status}", "pipeline", "")


def refusal(job: dict, command: str, now: dt.datetime | None = None) -> str | None:
    """Plain reason a command is out of step now, or None if it is fine."""
    d = daily_step(job, now)
    if command in d["allowed"]:
        return None
    if command in STOP_COMMANDS and d["step"] in (7, 8):
        return (f"Step {d['step']} of 8: {d['label']}. It is public or about to be. "
                "Cancel and restart never delete or hide a public video, so they are off now.")
    where = f"Step {d['step']} of 8: {d['label']}." if d["step"] else d["label"] + "."
    return f"{where} {d['next']}".strip()
