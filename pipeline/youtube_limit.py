"""YouTube's daily upload limit, told the same way on every dashboard that uploads to YouTube (Mitch, 2026-12-19).

The same file lives in both repos (stock Shorts and AI-voice affiliate); keep them identical.

YouTube's Data API gives a Google Cloud project 10,000 units a day and an upload costs 1,600, so about 6 uploads a day.
The count resets at midnight Pacific time (3 AM Toronto/New York), not on a rolling 24 hours. Both repos are signed in
through the same Google project (docs/setup.md says to reuse it), so their uploads share ONE budget: each repo's
status.json carries its own uploads today ("youtube_limit"), and every dashboard adds the sister repo's to its own.

Two real signals beat the count:
- "quotaExceeded" / "dailyLimitExceeded" in a log today: the shared API quota is gone, nothing that talks to
  YouTube works until the reset (shared with the sister repo).
- "uploadLimitExceeded" in a log today: that CHANNEL hit YouTube's own upload limit (only that repo's channel).

    python pipeline/youtube_limit.py            # print the combined status for this repo
"""
from __future__ import annotations

import json
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

PACIFIC, EASTERN = ZoneInfo("America/Los_Angeles"), ZoneInfo("America/New_York")
UNITS_PER_DAY, UNITS_PER_UPLOAD = 10_000, 1_600
DEFAULT_BUDGET = UNITS_PER_DAY // UNITS_PER_UPLOAD          # 6
QUOTA_WORDS = ("quotaExceeded", "dailyLimitExceeded", "quota exceeded", "API quota used up")
CHANNEL_WORDS = ("uploadLimitExceeded", "exceeded the number of videos")


def _dt(v) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def day_start(now: datetime | None = None) -> datetime:
    """The start of YouTube's quota day: midnight Pacific."""
    now = (now or datetime.now(timezone.utc)).astimezone(PACIFIC)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def resets_at(now: datetime | None = None) -> datetime:
    """The next midnight Pacific (DST-safe: step past it, then back to midnight)."""
    return day_start(day_start(now) + timedelta(hours=26))


def uploads_today(jobs: list, now: datetime | None = None) -> list[datetime]:
    """Every upload since the reset, from each job's outputs.youtube_uploads (previews and posts), oldest first."""
    start = day_start(now)
    seen = []
    for j in jobs:
        for t in (j.get("outputs") or {}).get("youtube_uploads") or []:
            at = _dt(t)
            if at and at >= start:
                seen.append(at)
    return sorted(seen)


def limit_hits(jobs: list, now: datetime | None = None) -> dict:
    """The newest time today a log said the API quota ("quota") or the channel's upload limit ("channel") was hit."""
    start, out = day_start(now), {"quota": None, "channel": None}
    for j in jobs:
        for e in j.get("logs") or []:
            if not isinstance(e, dict):
                continue
            at, text = _dt(e.get("time") or e.get("at") or ""), str(e.get("message") or e.get("msg") or "")
            if not at or at < start:
                continue
            for kind, words in (("quota", QUOTA_WORDS), ("channel", CHANNEL_WORDS)):
                if any(w.lower() in text.lower() for w in words) and (out[kind] is None or at > _dt(out[kind])):
                    out[kind] = _iso(at)
    return out


def report(name: str, jobs: list, budget: int, pending: list | None = None, now: datetime | None = None,
           quota_seen_now: bool = False, shared_with: dict | None = None) -> dict:
    """This repo's part, saved in status.json as "youtube_limit". pending = job ids that will upload soon (a Shorts
    build makes a private preview; an approved affiliate video waits to be posted)."""
    now = now or datetime.now(timezone.utc)
    hits = limit_hits(jobs, now)
    if quota_seen_now:
        hits["quota"] = _iso(now)
    return {"name": name, "budget": int(budget or DEFAULT_BUDGET), "uploads": [_iso(t) for t in uploads_today(jobs, now)],
            "pending": list(pending or []), "quota_hit_at": hits["quota"], "channel_hit_at": hits["channel"],
            "shared_with": shared_with or None, "checked_at": _iso(now)}


def fetch_sister(url: str | None, timeout: float = 6, opener=urllib.request.urlopen) -> dict | None:
    """The sister repo's "youtube_limit" from its public status.json (GitHub Pages). None when it can't be read."""
    if not url:
        return None
    try:
        with opener(urllib.request.Request(url, headers={"User-Agent": "youtube-limit-check"}), timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - a missing sister page never blocks this repo
        return None
    part = data.get("youtube_limit") if isinstance(data, dict) else None
    return part if isinstance(part, dict) else None


def combine(own: dict, sister: dict | None = None, now: datetime | None = None) -> dict:
    """One status for every dashboard: uploads today (both repos), what is still coming, and whether uploads are off.
    full = the count is at the budget; hard = YouTube itself said no today (then approving a preview fails too)."""
    now = now or datetime.now(timezone.utc)
    start = day_start(now)
    parts = [own] + ([sister] if sister else [])
    used, mine = 0, 0
    for i, p in enumerate(parts):
        n = sum(1 for t in p.get("uploads") or [] if (a := _dt(t)) and a >= start)
        used += n
        mine = n if i == 0 else mine
    pending = len(own.get("pending") or [])
    budget = int(own.get("budget") or DEFAULT_BUDGET)
    today = lambda v: bool(v) and (a := _dt(v)) is not None and a >= start   # noqa: E731
    quota_hit = any(today(p.get("quota_hit_at")) for p in parts)
    channel_hit = today(own.get("channel_hit_at"))
    reset = resets_at(now)
    reset_et = reset.astimezone(EASTERN).strftime("%-I %p").replace(" 0", " ")
    hard = quota_hit or channel_hit
    full = hard or used + pending >= budget
    left = max(0, budget - used - pending)
    who = f" ({mine} here, {used - mine} on {sister.get('name') or 'the other channel'})" if sister and used - mine else ""
    if quota_hit:
        reason = f"YouTube said the daily limit is used up. Nothing can upload until it resets at {reset_et} Toronto time."
    elif channel_hit:
        reason = f"YouTube said this channel hit its daily upload limit. Try again after {reset_et} Toronto time."
    elif full:
        soon = f" plus {pending} on the way" if pending else ""
        reason = f"{used} of {budget} uploads used today{who}{soon}. Uploads turn back on at {reset_et} Toronto time."
    else:
        reason = f"{used} of {budget} uploads used today{who}; {left} left. Resets at {reset_et} Toronto time."
    return {"used": used, "here": mine, "budget": budget, "pending": pending, "left": left, "full": full, "hard": hard,
            "quota_hit": quota_hit, "channel_hit": channel_hit, "resets_at": _iso(reset), "resets_et": reset_et,
            "sister_seen": sister is not None, "reason": reason}


def refusal(own: dict, sister: dict | None = None, now: datetime | None = None) -> str | None:
    """The sentence a refused upload command answers with, or None when an upload may start."""
    c = combine(own, sister, now)
    return None if not c["full"] else f"YouTube's daily upload limit is reached: {c['reason']}"


if __name__ == "__main__":   # quick look: python pipeline/youtube_limit.py <status.json>
    data = json.loads(Path(sys.argv[1]).read_text()) if len(sys.argv) > 1 else {}
    print(json.dumps(combine(data.get("youtube_limit") or report("this repo", [], DEFAULT_BUDGET)), indent=1))
