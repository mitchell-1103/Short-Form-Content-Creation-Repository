"""YouTube upload limit status (Mitch, 2026-12-19): one small, reusable piece.

YouTube's API quota is 10,000 units a day per Google Cloud project and resets at midnight Pacific time (3 AM New York).
An upload costs 1,600, so about 6 a day. Every upload we make is remembered in the job record (outputs.youtube_uploads).
`status(root, budget)` turns that into the block that goes in status.json as `limits.uploads` (see docs/youtube-upload-status.md):

    {"used": 3, "budget": 6, "remaining": 3, "blocked": false, "resets_at": "2026-12-20T08:00:00Z",
     "resets_text": "3:00 AM New York", "text": "YouTube uploads today: 3 of 6, resets 3:00 AM New York"}
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


def quota_day_start(now=None):
    now = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/Los_Angeles"))
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def upload_times(job_records, now=None) -> list:
    """Every upload since the last quota reset, oldest first. job_records: iterable of job dicts."""
    start, out = quota_day_start(now), []
    for j in job_records:
        for t in (j.get("outputs") or {}).get("youtube_uploads") or []:
            try:
                at = datetime.fromisoformat(str(t).replace("Z", "+00:00"))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            if at >= start:
                out.append(at)
    return sorted(out)


def status(job_records, budget: int = 6, now=None) -> dict:
    ups = upload_times(job_records, now)
    reset = (quota_day_start(now) + timedelta(days=1)).astimezone(timezone.utc)
    ny = reset.astimezone(ZoneInfo("America/New_York")).strftime("%-I:%M %p") + " New York"
    used = len(ups)
    return {"used": used, "budget": budget, "remaining": max(0, budget - used), "blocked": used >= budget,
            "resets_at": reset.strftime("%Y-%m-%dT%H:%M:%SZ"), "resets_text": ny,
            "text": f"YouTube uploads today: {used} of {budget}, resets {ny}"}
