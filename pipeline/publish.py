"""Upload an approved job's video to YouTube as a Short (YouTube Data API v3).

    python pipeline/publish.py --auth               # once: sign in to your channel in the browser
    python pipeline/publish.py --job job-0001 --dry-run   # show the title/description, upload nothing
    python pipeline/publish.py --job job-0001       # upload (only if the job is "approved")
    python pipeline/publish.py --all-approved       # upload every approved job
    python pipeline/publish.py --set-cover job-0001 # send the cover again for an uploaded job
    python pipeline/publish.py --check job-0001     # title/description rules only, any status (reviewer)
    python pipeline/publish.py --whoami             # which YouTube channel the saved sign-in uploads to
    python pipeline/publish.py --preview job-0001   # before approval: upload private for Mitch to watch

Rules (CLAUDE.md, .claude/agents/publisher.md):
- Acts only on jobs whose status is "approved". It never sets "approved" itself.
- One exception, Mitch's choice (2026-12-15): --preview uploads a reviewed job (review/awaiting) as a
  private video with no publish time, so he can watch it in YouTube Studio before deciding. It never
  makes it public and does not change the job's status. On approval the same video gets its publish
  time (videos.update) instead of a second upload.
- Channel guard: before any upload, schedule or cover, it asks YouTube which channel the saved sign-in
  belongs to and refuses unless its handle matches templates/youtube-channel.json (--whoami shows it).
  The channel is saved in the job record with the video; an approved preview on another channel is refused.
- Privacy is private unless YOUTUBE_PRIVACY in .env says otherwise.
- Title, description and hashtags come from scripts/<id>.json and must pass the rules in
  templates/publish-rules.json (YouTube's hard limits and every number in the title found in the
  script, banned advice/spam wording and more than 15 hashtags are errors; the softer rules and the
  script's "packaging" block are warnings in the log; the pattern fields are saved to outputs.packaging). The description is assembled as:
  script description, hashtags, Sources (from the scenes), the not-advice line, Credits (every
  credit_line from assets/<id>/sources.json with credit_required true, with its license URL).
- Scheduling (templates/schedule.json): when enabled, the video is uploaded private with a publishAt
  time, the next free daily slot, and YouTube makes it public then. YOUTUBE_SCHEDULE=off in .env
  turns it off for one machine.
- Cover: assets/<id>/cover.jpg (made by pipeline/cover.py if missing) is sent with thumbnails.set
  once YouTube has processed the video. A cover problem is logged as a warning; the upload still counts.
- Success: stage publish, status done, video id saved. Failure: stage publish, status failed,
  error in logs. Clicking Approve again in the dashboard retries.
- Credentials are read from files named in .env and are never printed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobrecord  # noqa: E402

REPO = jobrecord.REPO
# upload: videos.insert. youtube (manage): videos.update to schedule an approved preview,
# videos.list to wait for processing, thumbnails.set for the cover.
SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube"]
# Asked for only at sign-in, so pipeline/retention.py can read the audience-retention curve (read only).
# Uploads keep refreshing with SCOPES alone, so a token signed in before this still posts.
SIGN_IN_SCOPES = SCOPES + ["https://www.googleapis.com/auth/yt-analytics.readonly"]
RULES_FILE = Path("templates") / "publish-rules.json"
CHANNEL_FILE = Path("templates") / "youtube-channel.json"
SCHEDULE_FILE = Path("templates") / "schedule.json"
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
PROCESSING_WAIT_S = 600
PROCESSING_POLL_S = 15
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
    schedule = load_schedule(root)
    if (os.environ.get("YOUTUBE_SCHEDULE") or "").strip().lower() in ("off", "0", "false", "no"):
        schedule["enabled"] = False
    return {
        "schedule": schedule,
        "rules": load_rules(root),
        "channel_handle": expected_handle(root),
        "client_secrets": path_of("YOUTUBE_CLIENT_SECRETS_FILE", "client_secret.json"),
        "token": path_of("YOUTUBE_TOKEN_FILE", "token-youtube.json"),
        "privacy": privacy,
        "category": (os.environ.get("YOUTUBE_CATEGORY_ID") or "27").strip(),
    }


def expected_handle(root: Path) -> str | None:
    """The channel handle uploads must go to: YOUTUBE_CHANNEL_HANDLE, else templates/youtube-channel.json."""
    handle = (os.environ.get("YOUTUBE_CHANNEL_HANDLE") or "").strip()
    path = root / CHANNEL_FILE
    if not handle and path.exists():
        handle = str(jobrecord.read_json(path).get("handle") or "").strip()
    return handle or None


def load_rules(root: Path) -> dict:
    path = root / RULES_FILE
    return jobrecord.read_json(path) if path.exists() else {}


def load_schedule(root: Path) -> dict:
    path = root / SCHEDULE_FILE
    if not path.exists():
        return {"enabled": False}
    sched = jobrecord.read_json(path)
    if sched.get("enabled"):
        from zoneinfo import ZoneInfo
        try:
            ZoneInfo(sched.get("timezone") or "")
        except Exception:
            raise PublishError(f"{SCHEDULE_FILE}: unknown timezone {sched.get('timezone')!r}") from None
        for slot in sched.get("slots") or []:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(slot)):
                raise PublishError(f"{SCHEDULE_FILE}: slot {slot!r} must look like 16:00")
        if not sched.get("slots"):
            raise PublishError(f"{SCHEDULE_FILE}: enabled but no slots")
        bad = [d for d in sched.get("days") or DAYS if d not in DAYS]
        if bad:
            raise PublishError(f"{SCHEDULE_FILE}: unknown days {bad}")
    return sched


# --------------------------------------------------------------------------
# Scheduling
# --------------------------------------------------------------------------

def _parse_utc(text: str) -> dt.datetime | None:
    try:
        return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def instant_public(root: Path) -> bool:
    """templates/automation.json instant_public_on_approve: Instant workflows go public on approve (else they queue)."""
    try:
        return bool(jobrecord.read_json(root / "templates" / "automation.json").get("instant_public_on_approve"))
    except (OSError, ValueError):
        return False


def taken_slots(root: Path, skip_id: str, now: dt.datetime | None = None) -> set:
    """publishAt times other jobs still hold (UTC datetimes). A rejected or failed job, or a time already past, holds nothing."""
    now = now or dt.datetime.now(dt.timezone.utc)
    taken = set()
    for job in jobrecord.list_jobs(root):
        if job.get("id") == skip_id or job.get("status") in ("rejected", "failed"):
            continue
        if (job.get("outputs") or {}).get("cancelled_at"):
            continue
        t = _parse_utc((job.get("outputs") or {}).get("youtube_publish_at"))
        if t and t > now:
            taken.add(t)
    return taken


def snap_to_grid(hhmm: str, step: int) -> str:
    """Round an HH:MM time UP to the slot grid (6:07 pm on a 15 min grid -> 18:15); 24:00 wraps to 23:45."""
    h, m = map(int, hhmm.split(":"))
    total = min(-(-(h * 60 + m) // step) * step, 24 * 60 - step)
    return f"{total // 60:02d}:{total % 60:02d}"


def next_slot(sched: dict, now: dt.datetime, taken: set) -> dt.datetime:
    """Earliest free publish time (UTC).

    Each anchor in `slots` (for example 16:00) can stack more videos every `slot_minutes` after it (4:00, 4:15, 4:30...)
    up to `max_per_anchor` per day. A time is free when it is at least min_lead_minutes away and no other video goes
    public within slot_minutes of it (a time Mitch set by hand in YouTube Studio counts too).
    """
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(sched["timezone"])
    days = sched.get("days") or DAYS
    step = max(1, int(sched.get("slot_minutes", 15)))
    stack = max(1, int(sched.get("max_per_anchor", 1)))
    gap = dt.timedelta(minutes=step)
    earliest = now + dt.timedelta(minutes=int(sched.get("min_lead_minutes", 45)))
    local_today = now.astimezone(tz).date()
    for offset in range(int(sched.get("max_days_ahead", 14)) + 1):
        day = local_today + dt.timedelta(days=offset)
        if DAYS[day.weekday()] not in days:
            continue
        for slot in sorted(sched["slots"]):
            h, m = map(int, slot.split(":"))
            for i in range(stack):
                t = (dt.datetime(day.year, day.month, day.day, h, m, tzinfo=tz) + i * gap).astimezone(dt.timezone.utc)
                if t >= earliest and not any(abs(t - o) < gap for o in taken):
                    return t
    raise PublishError(f"no free publish slot in the next {sched.get('max_days_ahead', 14)} days: "
                       f"add slots in {SCHEDULE_FILE}")


def auto_publish_hour(root: Path | None = None) -> int:
    try:
        return int((jobrecord.read_json(root / "templates" / "automation.json").get("auto_daily") or {}).get("publish_hour", 12))
    except (OSError, ValueError, AttributeError, TypeError):
        return 12


def auto_publish_time(sched: dict, now: dt.datetime, taken: set, hour: int = 12, late_minutes: int = 4) -> dt.datetime:
    """When the automatic daily video goes public (UTC): today at `hour`:00 New York (stacking 15 minutes later when
    another video holds that time), if that is at least 5 minutes away; otherwise `late_minutes` from now, moved off any
    other video's time by less than slot_minutes."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(sched["timezone"])
    gap = dt.timedelta(minutes=max(1, int(sched.get("slot_minutes", 15))))
    today = now.astimezone(tz).date()
    for i in range(int(sched.get("max_per_anchor", 4))):
        t = (dt.datetime(today.year, today.month, today.day, hour, 0, tzinfo=tz) + i * gap).astimezone(dt.timezone.utc)
        if t >= now + dt.timedelta(minutes=5) and not any(abs(t - o) < gap for o in taken):
            return t
    t = (now + dt.timedelta(minutes=late_minutes)).replace(second=0, microsecond=0)
    while any(abs(t - o) < gap for o in taken):
        t += gap
    return t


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


NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set:
    return {n.replace(",", "") for n in NUMBER_RE.findall(text or "")}


def script_text(script: dict) -> str:
    parts = [script.get("description") or ""]
    for sc in script.get("scenes") or []:
        if isinstance(sc, dict):
            parts += [str(sc.get("voiceover") or ""), str(sc.get("on_screen_text") or "")]
    for h in script.get("hooks") or []:
        parts.append(str(h.get("text") if isinstance(h, dict) else h))
    return "\n".join(parts)


def check_metadata(script: dict, rules: dict, demo: bool = False) -> tuple[list, list]:
    """Errors (block the upload) and warnings (logged) for the title, hashtags and description."""
    errors, warnings = [], []
    t_rules, h_rules = rules.get("title", {}), rules.get("hashtags", {})
    title = _clean(script.get("title") or "")
    if not title:
        errors.append("the script has no title")
    elif len(title) > TITLE_MAX:
        errors.append(f"title is {len(title)} characters; YouTube allows {TITLE_MAX}")
    elif len(title) > t_rules.get("max_chars", TITLE_MAX):
        warnings.append(f"title is {len(title)} characters; the rule is {t_rules['max_chars']} or fewer")
    if "#" in title:
        warnings.append("title has a hashtag; hashtags go in the description")
    letters = [c for c in re.sub(r"#\w+", "", title) if c.isalpha()]
    if len(letters) > 8 and all(c.isupper() for c in letters):
        warnings.append("title is all capitals")
    missing = _numbers(title) - _numbers(script_text(script))
    if missing:
        errors.append(f"title has numbers not found in the script: {', '.join(sorted(missing))}")
    n = len(hashtags_of(script))
    lo, hi = h_rules.get("min", 0), h_rules.get("max", 99)
    if n < lo or n > hi:
        warnings.append(f"{n} hashtags; the rule is {lo} to {hi} (including #shorts)")
    desc = script.get("description") or ""
    if not desc.strip():
        warnings.append("the script has no description")
    first_max = rules.get("description", {}).get("first_line_max_chars")
    if first_max and len(desc.split(". ")[0]) > first_max:
        warnings.append(f"the description's first sentence is over {first_max} characters")
    if re.search(r"\bsample\b", desc, re.I) and not demo:
        errors.append("the description says SAMPLE: this is not a publishable script")
    errors2, warnings2 = check_packaging(script, rules, title, demo)
    return errors + errors2, warnings + warnings2


def _all_text(*parts) -> str:
    return "\n".join(str(p) for p in parts if p)


HOOK_WORDS = re.compile(r"\d|\b(but|yet|despite|why|how|barely|only|never|first|biggest|worst|while|instead)\b", re.I)


def title_cutoff_warnings(title: str, rules: dict) -> list:
    """Retention (Mitch, 2026-12-16): the feed cuts a title near 40 characters, so the hook (a number or a
    contradiction word) must sit inside the first 40 and the abbreviation EU never leads a title."""
    out = []
    within = rules.get("title", {}).get("hook_within_chars", 40)
    if len(title) > within:
        head, tail = title[:within], title[within:]
        if HOOK_WORDS.search(tail) and not HOOK_WORDS.search(head):
            out.append(f"the hook is cut off: the first {within} characters (\"{head}...\") carry no number or "
                       f"contradiction; lead the title with the hook")
    words = len(title.split())
    if words > 10 or words < 3:
        out.append(f"the title has {words} words; aim for 4-8 (more than 10 or fewer than 3 reads weak in the feed)")
    if re.search(r"\bEU\b", title):
        out.append("the title uses \"EU\"; say \"the European Union\" (or lead with the hook and mention it later)")
    return out


def check_packaging(script: dict, rules: dict, title: str, demo: bool = False) -> tuple[list, list]:
    """Policy and packaging-block checks (templates/publish-rules.json: policy, packaging_block,
    first_comment, cta, hashtags.hard_cap_official). Errors block the upload; warnings are logged."""
    errors, warnings = [], []
    pk = script.get("packaging")
    pol = rules.get("policy", {})
    cap = rules.get("hashtags", {}).get("hard_cap_official")
    raw_tags = hashtags_of(script)
    if cap and len(raw_tags) > cap:
        errors.append(f"{len(raw_tags)} hashtags; YouTube ignores all hashtags past {cap}")
    pk_obj = pk if isinstance(pk, dict) else {}
    fc = str(pk_obj.get("first_comment") or "")
    cta = pk_obj.get("cta_text") or ""
    text = _all_text(title, script.get("description"), fc, cta).lower()
    for phrase in pol.get("banned_phrases", []):
        if phrase.lower() in text:
            errors.append(f"banned or advice/spam wording: '{phrase.strip()}'")
    if not rules.get("packaging_block"):
        return errors, warnings
    if not pk_obj:
        warnings.append("the script has no packaging block (keyword, title_pattern, hook_type, hashtag_set, "
                        "cta_type, first_comment, comment_type)")
        return errors, warnings
    for key in rules["packaging_block"].get("required", []):
        if not pk_obj.get(key):
            warnings.append(f"packaging.{key} is missing")
    kw = str(pk_obj.get("keyword") or "").strip()
    within = rules.get("title", {}).get("keyword_within_chars", 40)
    if kw and kw.lower() not in title[:within].lower():
        warnings.append(f"the keyword '{kw}' is not in the first {within} characters of the title")
    warnings += title_cutoff_warnings(title, rules)
    pattern = pk_obj.get("title_pattern")
    patterns = rules.get("title", {}).get("patterns", {})
    if pattern and patterns and pattern not in patterns:
        warnings.append(f"packaging.title_pattern '{pattern}' is not one of: {', '.join(patterns)}")
    hset = pk_obj.get("hashtag_set")
    sets = rules.get("hashtags", {}).get("sets", {})
    if hset and sets and hset not in sets:
        warnings.append(f"packaging.hashtag_set '{hset}' is not one of: {', '.join(sets)}")
    cta_type = pk_obj.get("cta_type")
    ctas = rules.get("cta", {}).get("types", [])
    if cta_type and ctas and cta_type not in ctas:
        warnings.append(f"packaging.cta_type '{cta_type}' is not one of: {', '.join(ctas)}")
    ctype = pk_obj.get("comment_type")
    ctypes = rules.get("first_comment", {}).get("types", [])
    if ctype and ctypes and ctype not in ctypes:
        warnings.append(f"packaging.comment_type '{ctype}' is not one of: {', '.join(ctypes)}")
    if fc:
        mx = rules.get("first_comment", {}).get("max_chars")
        if mx and len(fc) > mx:
            warnings.append(f"the first comment is {len(fc)} characters; the rule is {mx} or fewer")
        if fc.count("?") > 1:
            warnings.append("the first comment asks more than one question")
    if pk_obj.get("part") and not pk_obj.get("series"):
        warnings.append("packaging.part is set without a series name")
    return errors, warnings


def narration_voice(root: Path, job_id: str):
    """The voice id used for this job's narration (assets/<id>/narration.json), or None."""
    try:
        n = jobrecord.read_json(root / "assets" / job_id / "narration.json")
    except (OSError, ValueError):
        return None
    v = n.get("voice")
    return f"{n.get('engine', 'kokoro')}:{v}" if v else None


def packaging_record(script: dict, body: dict, format_id=None, voice=None) -> dict:
    """The pattern fields saved in the job record at upload, for pipeline/packaging_loop.py (learning loop)."""
    pk = script.get("packaging") if isinstance(script.get("packaging"), dict) else {}
    sn = body.get("snippet", {})
    hook = pk.get("hook_type")
    if not hook:
        hooks = script.get("hooks")
        if isinstance(hooks, list) and hooks and isinstance(hooks[0], dict):
            hook = hooks[0].get("type") or hooks[0].get("hook_type")
    return {
        "title": sn.get("title"), "title_chars": len(sn.get("title") or ""),
        "title_pattern": pk.get("title_pattern"), "hook_type": hook,
        "format": script.get("format") or format_id,
        "hashtag_set": pk.get("hashtag_set"),
        "hashtags": [t for t in (sn.get("tags") or [])],
        "cta_type": pk.get("cta_type"), "comment_type": pk.get("comment_type"),
        "series": pk.get("series"), "first_comment": pk.get("first_comment"),
        "publish_at": (body.get("status") or {}).get("publishAt"),
        # narration voice for the A/B test (narrate.py writes it); packaging_loop.py compares by voice
        "voice": voice,
    }


# A script "source" that is only a definition is never shown (Mitch, 2026-12-15): same pattern as
# editor.NOT_A_SOURCE (a test keeps them equal).
NOT_A_SOURCE = re.compile(r"plain[- ]?(language|english|words)|definition|general knowledge|our own|explainer", re.I)


def scene_sources(script: dict) -> list[str]:
    out, seen = [], set()
    for sc in script.get("scenes") or []:
        src = _clean((sc or {}).get("source") or "") if isinstance(sc, dict) else ""
        if src and NOT_A_SOURCE.search(src):
            continue
        if src and src.lower() not in seen:
            seen.add(src.lower())
            out.append(src)
    return out


def build_metadata(root: Path, job_id: str, cfg: dict, now: dt.datetime | None = None,
                   demo: bool = False) -> dict:
    script_path = root / "scripts" / f"{job_id}.json"
    if not script_path.exists():
        raise PublishError(f"missing {script_path.relative_to(root)}")
    script = jobrecord.read_json(script_path)
    errors, warnings = check_metadata(script, cfg.get("rules", {}), demo=demo)
    if errors:
        raise PublishError("; ".join(errors))
    title = _clean(script.get("title") or "")

    tags = hashtags_of(script)
    max_tags = cfg.get("rules", {}).get("hashtags", {}).get("max")
    if max_tags and len(tags) > max_tags:   # keep the first ones and #shorts
        rest = [t for t in tags if t.lower() != "#shorts"][: max_tags - 1]
        tags = rest + ["#shorts"]
    sources_path = root / "assets" / job_id / "sources.json"
    credits = credit_lines(jobrecord.read_json(sources_path)) if sources_path.exists() else []

    # The script's own description may already end with its hashtag line: drop it, we add the final one.
    body = "\n".join(l for l in _clean(script.get("description") or "").splitlines()
                     if not (l.strip() and all(w.startswith("#") for w in l.split()))).strip()
    parts = [body, " ".join(tags)]
    srcs = scene_sources(script)
    if srcs:
        parts.append("Sources:\n" + "\n".join(srcs))
    if DISCLAIMER.lower() not in parts[0].lower():  # parts[0] is the description text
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

    status = {"privacyStatus": cfg["privacy"], "selfDeclaredMadeForKids": False}
    sched = cfg.get("schedule") or {}
    try:
        job_now = jobrecord.load(root, job_id)
    except (OSError, ValueError):
        job_now = {}   # metadata previews (tests, issue text) may have no record: a daily video
    if not cfg.get("preview") and jobrecord.mode(job_now) == "instant" and instant_public(root) and not demo \
            and not (job_now.get("inputs") or {}).get("publish_time"):   # "approve 6pm" still schedules it
        # An Instant workflow (Create new workflow): public the moment Mitch approves, no 4 PM slot, so it never takes
        # or moves the Daily video's publish time (Mitch, 2026-12-17).
        status["privacyStatus"] = "public"
        sched = {}
    if not cfg.get("preview") and jobrecord.mode(job_now) == "auto" and not demo and sched.get("enabled"):
        # The automatic daily video (Mitch, 2026-12-30): noon New York, today. Always the proven publishAt route (a direct
        # public upload of an unaudited API project may be locked private): noon when it is at least 5 minutes away,
        # else a few minutes from now, so a late build still goes out the same day instead of waiting for tomorrow.
        now = now or dt.datetime.now(dt.timezone.utc)
        status["privacyStatus"] = "private"
        status["publishAt"] = auto_publish_time(sched, now, taken_slots(root, job_id, now), hour=auto_publish_hour(root)).strftime("%Y-%m-%dT%H:%M:%SZ")
    elif sched.get("enabled"):
        now = now or dt.datetime.now(dt.timezone.utc)
        chosen = ((jobrecord.load(root, job_id).get("inputs") or {}).get("publish_time"))   # from "approve 6pm"
        if chosen and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(chosen)):
            step = int(sched.get("slot_minutes", 15))
            # A time asked for by hand is the anchor; if it is busy the video takes the next free step after it
            sched = {**sched, "slots": [snap_to_grid(chosen, step)], "max_per_anchor": max(1, (24 * 60) // step)}
        when = next_slot(sched, now, taken_slots(root, job_id, now))
        status["privacyStatus"] = "private"   # YouTube needs private for publishAt
        status["publishAt"] = when.strftime("%Y-%m-%dT%H:%M:%SZ")

    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": plain_tags,
            "categoryId": cfg["category"],
        },
        "status": status,
        "_warnings": warnings,
    }


# --------------------------------------------------------------------------
# Google auth and upload
# --------------------------------------------------------------------------

def authorize(cfg: dict) -> None:
    """One-time browser sign-in. Saves a refresh token to the token file."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not cfg["client_secrets"].exists():
        raise PublishError(f"OAuth client file not found: {cfg['client_secrets']} (see dashboard/README.md)")
    flow = InstalledAppFlow.from_client_secrets_file(str(cfg["client_secrets"]), SIGN_IN_SCOPES)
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


def _handle_key(handle) -> str:
    return str(handle or "").strip().lstrip("@").lower()


def channel_info(youtube) -> dict:
    """The channel the saved sign-in belongs to: {"id", "title", "handle"}."""
    from googleapiclient.errors import HttpError
    try:
        resp = youtube.channels().list(part="snippet", mine=True).execute()
    except HttpError as e:
        raise PublishError(f"could not ask YouTube which channel this sign-in is for: "
                           f"{getattr(e.resp, 'status', None)} {_http_reason(e)}") from None
    items = resp.get("items") or []
    if not items:
        raise PublishError("this YouTube sign-in has no channel: sign in again with "
                           "`python pipeline/publish.py --auth` and pick your channel")
    snippet = items[0].get("snippet") or {}
    return {"id": items[0].get("id"), "title": snippet.get("title"), "handle": snippet.get("customUrl")}


def wrong_channel_message(info: dict, want: str) -> str:
    return (f"this sign-in is for the wrong YouTube channel: {info.get('title')} "
            f"({info.get('handle') or 'no handle'}), but uploads must go to {want}. Nothing was uploaded. "
            "Run `python pipeline/publish.py --auth` again, pick that channel at the Google prompt, "
            "then replace the YOUTUBE_TOKEN_JSON secret")


def check_channel(youtube, cfg: dict) -> dict:
    """Refuse unless the sign-in's channel is the expected one. Returns channel_info."""
    info = channel_info(youtube)
    want = cfg.get("channel_handle")
    if want and _handle_key(info.get("handle")) != _handle_key(want):
        raise PublishError(wrong_channel_message(info, want))
    return info


def api_body(body: dict) -> dict:
    return {k: v for k, v in body.items() if not k.startswith("_")}


def update_video(youtube, video_id: str, body: dict) -> None:
    """Give an already uploaded (preview) video its final title, description and publish time."""
    from googleapiclient.errors import HttpError
    req = dict(api_body(body), id=video_id)
    for attempt in range(MAX_RETRIES + 1):
        try:
            youtube.videos().update(part="snippet,status", body=req).execute()
            return
        except HttpError as e:
            code = getattr(e.resp, "status", None)
            if code not in RETRY_STATUS or attempt >= MAX_RETRIES:
                raise PublishError(f"YouTube API error {code}: {_http_reason(e)}") from None
        time.sleep(min(60, 2 ** (attempt + 1)) + random.random())


def upload(youtube, video: Path, body: dict, say=print) -> str:
    """Resumable upload with retries on server errors. Returns the video id."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=api_body(body), media_body=media)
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


def wait_until_processed(youtube, video_id: str, say=print) -> None:
    """Wait for YouTube to finish processing, so the cover sticks (thumbnails.set docs, Shorts)."""
    waited = 0
    while True:
        resp = youtube.videos().list(part="processingDetails", id=video_id).execute()
        items = resp.get("items") or []
        state = ((items[0].get("processingDetails") or {}).get("processingStatus")) if items else None
        if state in ("succeeded", "terminated", "failed"):
            if state != "succeeded":
                raise PublishError(f"YouTube processing {state}")
            return
        if waited >= PROCESSING_WAIT_S:
            raise PublishError(f"YouTube was still processing after {PROCESSING_WAIT_S // 60} minutes")
        say(f"waiting for YouTube to process the video ({state or 'unknown'})")
        time.sleep(PROCESSING_POLL_S)
        waited += PROCESSING_POLL_S


def set_cover(root: Path, job_id: str, youtube, video_id: str, say=print) -> str:
    """Make the cover if needed and send it. Returns a log message. Raises PublishError."""
    cover = root / "assets" / job_id / "cover.jpg"
    if not cover.exists():
        import cover as cover_mod
        try:
            cover_mod.cover_for_job(root, job_id)
        except Exception as e:
            raise PublishError(f"could not make the cover: {e}") from None
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    wait_until_processed(youtube, video_id, say=say)
    try:
        youtube.thumbnails().set(videoId=video_id,
                                 media_body=MediaFileUpload(str(cover), mimetype="image/jpeg")).execute()
    except HttpError as e:
        code = getattr(e.resp, "status", None)
        hint = (" (custom thumbnails need a verified channel: youtube.com/verify)" if code == 403 else "")
        raise PublishError(f"YouTube API error {code}: {_http_reason(e)}{hint}") from None
    return f"Cover set from assets/{job_id}/cover.jpg"


def cover_step(root: Path, job_id: str, youtube, video_id: str, say=print) -> None:
    """Send the cover and log the result; a failure is a warning, not a failed job."""
    try:
        msg, level, ok = set_cover(root, job_id, youtube, video_id, say=say), "info", True
    except Exception as e:
        msg, level, ok = (f"Cover not set: {e}. Retry: python pipeline/publish.py --set-cover {job_id}",
                          "warning", False)
    job = jobrecord.load(root, job_id)
    job.setdefault("outputs", {})["youtube_cover_set"] = ok
    jobrecord.log(job, msg, level)
    jobrecord.save(root, job)
    say(msg)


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

    outputs = job.get("outputs") or {}
    preview_id = outputs.get("youtube_video_id") if outputs.get("youtube_preview") else None
    try:
        cfg = settings(root)
        video = root / "output" / f"{job_id}.mp4"
        if not preview_id and (not video.exists() or video.stat().st_size == 0):
            raise PublishError(f"missing or empty output/{job_id}.mp4")
        demo = bool((job.get("inputs") or {}).get("demo"))
        body = build_metadata(root, job_id, cfg, demo=demo)
        if dry_run:
            return {"dry_run": True, "video": str(video), "body": body}
        when = body["status"].get("publishAt")
        what = f"scheduling preview video {preview_id}" if preview_id else "upload started"
        jobrecord.log(job, f"Publisher: {what} (" + (f"private, goes public at {when}" if when
                                                     else body["status"]["privacyStatus"]) + ")")
        for w in body.get("_warnings", []):
            jobrecord.log(job, f"Title/description rule: {w}", "warning")
        jobrecord.save(root, job)
        if youtube is None:
            youtube = youtube_client(cfg)
        channel = check_channel(youtube, cfg)
        saved = outputs.get("youtube_channel_id")
        if preview_id and saved and saved != channel.get("id"):
            raise PublishError("the private preview is on a different YouTube channel than this sign-in. "
                               "Reply `preview` on the job's issue to upload it again to the right channel")
        if preview_id:
            update_video(youtube, preview_id, body)
            video_id = preview_id
        else:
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
    when = body["status"].get("publishAt")
    if when:
        outputs["youtube_publish_at"] = when
    outputs["youtube_preview"] = False
    outputs["youtube_uploaded_at"] = outputs.get("youtube_uploaded_at") or jobrecord.now()
    if not preview_id:      # a new upload (not just a publish time on the preview) counts toward the daily budget
        note_upload(outputs)
    try:
        script = jobrecord.read_json(root / "scripts" / f"{job_id}.json")
        outputs["packaging"] = packaging_record(script, body, voice=narration_voice(root, job_id))
        outputs["packaging"]["workflow_mode"] = jobrecord.mode(job)   # daily or instant, for the Studio comparison later
        if outputs["packaging"].get("first_comment"):
            jobrecord.log(job, "First comment to pin in YouTube Studio: " + outputs["packaging"]["first_comment"])
    except (OSError, ValueError):
        pass
    outputs["youtube_channel_id"], outputs["youtube_channel"] = channel.get("id"), channel.get("handle")
    jobrecord.set_state(job, "publish", "done",
                        ("Scheduled the approved preview video " if preview_id else "Uploaded to YouTube as ")
                        + f"{video_id} ({body['status']['privacyStatus']}"
                        + (f", scheduled to go public at {when}" if when else "") + ")")
    jobrecord.save(root, job)
    if not (preview_id and outputs.get("youtube_cover_set")):
        cover_step(root, job_id, youtube, video_id, say=say)
    return jobrecord.load(root, job_id)


def preview_job(root: Path, job_id: str, youtube=None, say=print, again: bool = False) -> dict:
    """Upload a reviewed job as a private video with no publish time, for Mitch to watch.

    Leaves stage and status as they are (review/awaiting). Returns the record.
    """
    job = jobrecord.load(root, job_id)
    if (job.get("stage"), job.get("status")) != ("review", "awaiting"):
        raise PublishError(f"{job_id} is {job.get('stage')}/{job.get('status')}; a preview needs review/awaiting")
    outputs = job.get("outputs") or {}
    if outputs.get("youtube_preview") and outputs.get("youtube_video_id") and not again:
        say(f"{job_id} already has a preview: {outputs.get('youtube_url')}")
        return job
    video = root / "output" / f"{job_id}.mp4"
    if not video.exists() or video.stat().st_size == 0:
        raise PublishError(f"missing or empty output/{job_id}.mp4")
    if outputs.get("youtube_preview") and outputs.get("youtube_video_id"):
        # A new preview replaces the old one. Forget the old link now, so if the new upload fails (for example
        # YouTube's daily upload limit) nobody is sent to the stale video: the issue comment and the dashboard
        # say there is no preview yet, and the approve step uploads the fresh video from the build artifact.
        job["outputs"]["previous_youtube_video_id"] = outputs.get("youtube_video_id")
        for k in ("youtube_video_id", "youtube_url", "youtube_studio_url", "youtube_uploaded_at"):
            job["outputs"].pop(k, None)
        job["outputs"]["youtube_preview"] = False
        jobrecord.log(job, f"Old preview {job['outputs']['previous_youtube_video_id']} replaced by a new upload", "info")
        jobrecord.save(root, job)
    cfg = settings(root)
    cfg["schedule"] = {"enabled": False}
    cfg["privacy"] = "private"
    cfg["preview"] = True   # a preview is never public, even for an Instant workflow (job-0006 AMD went public unapproved)
    body = build_metadata(root, job_id, cfg, demo=bool((job.get("inputs") or {}).get("demo")))
    try:
        if youtube is None:
            youtube = youtube_client(cfg)
        channel = check_channel(youtube, cfg)
        video_id = upload(youtube, video, body, say=say)
    except Exception as e:
        msg = str(e) if isinstance(e, PublishError) else f"{type(e).__name__}: {e}"
        job = jobrecord.load(root, job_id)
        jobrecord.log(job, f"Preview upload failed: {msg}", "error")
        jobrecord.save(root, job)
        raise PublishError(msg) from None
    job = jobrecord.load(root, job_id)
    out = job.setdefault("outputs", {})
    out.update({"youtube_video_id": video_id, "youtube_url": f"https://www.youtube.com/shorts/{video_id}",
                "youtube_studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
                "youtube_privacy": "private", "youtube_preview": True, "youtube_uploaded_at": jobrecord.now(), "youtube_cover_set": False,
                "youtube_channel_id": channel.get("id"), "youtube_channel": channel.get("handle")})
    note_upload(out)
    jobrecord.log(job, f"Preview uploaded private as {video_id} to {channel.get('handle') or channel.get('title')} "
                       "(not public; Approve adds the publish time)")
    for w in body.get("_warnings", []):
        jobrecord.log(job, f"Title/description rule: {w}", "warning")
    jobrecord.save(root, job)
    cover_step(root, job_id, youtube, video_id, say=say)
    return jobrecord.load(root, job_id)


def note_upload(outputs: dict) -> None:
    """Remember every upload's time (outputs.youtube_uploads), so the pick guard can count today's uploads
    against YouTube's daily budget (templates/automation.json daily_upload_budget). Rebuilds keep the list."""
    outputs.setdefault("youtube_uploads", []).append(jobrecord.now())


def unschedule(root: Path, job_id: str, youtube=None, say=print, dry_run: bool = False) -> str:
    """Cancel support: keep the video PRIVATE and clear its publishAt so it never goes public on its own.

    Returns "public" (already public: left completely alone), "cleared" (publish time removed),
    "private" (was private with no publish time: nothing to change), "none" (no video) or "gone".
    A public video is never changed or deleted. Raises PublishError if YouTube can't be reached.
    dry_run=True does every read (sign-in, channel guard, the video's status) but sends no update and saves nothing: it
    returns what a real cancel WOULD do, so the whole path can be checked against real YouTube without touching a video."""
    job = jobrecord.load(root, job_id)
    out = job.get("outputs") or {}
    vid = out.get("youtube_video_id")
    if not vid:
        return "none"
    try:
        cfg = settings(root)
        if youtube is None:
            youtube = youtube_client(cfg)
        check_channel(youtube, cfg)
        items = youtube.videos().list(part="status", id=vid).execute().get("items") or []
        if not items:
            return "gone"
        st = items[0].get("status") or {}
        if st.get("privacyStatus") == "public":
            return "public"
        had_time = bool(st.get("publishAt") or out.get("youtube_publish_at"))
        # The API can leave publishAt out of its answer even when Studio shows "Scheduled" (seen on job-0002), so a missing
        # value proves nothing: always send the update, which drops any publish time.
        if dry_run:
            return "would clear" if had_time else "would keep private"
        youtube.videos().update(part="status", body={"id": vid, "status": {
            "privacyStatus": "private", "selfDeclaredMadeForKids": bool(st.get("selfDeclaredMadeForKids", False))}}).execute()
    except PublishError:
        raise
    except Exception as e:  # noqa: BLE001
        code = getattr(getattr(e, "resp", None), "status", None)
        raise PublishError(f"YouTube API error {code}: {_http_reason(e)}" if code else f"{type(e).__name__}: {e}") from None
    job = jobrecord.load(root, job_id)
    o = job.setdefault("outputs", {})
    o.pop("youtube_publish_at", None)
    o["youtube_privacy"] = "private"
    jobrecord.log(job, f"Cancelled: cleared the publish time on {vid}; it stays private")
    jobrecord.save(root, job)
    return "cleared" if had_time else "private"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", help="job id, for example job-0001")
    ap.add_argument("--all-approved", action="store_true", help="upload every job whose status is approved")
    ap.add_argument("--auth", action="store_true", help="sign in to YouTube in the browser and save a token")
    ap.add_argument("--dry-run", action="store_true", help="show what would be uploaded; change nothing")
    ap.add_argument("--check", metavar="ID", help="check the title, hashtags and description rules; any status")
    ap.add_argument("--preview", metavar="ID", help="upload a reviewed job private (no publish time) to watch first")
    ap.add_argument("--again", action="store_true", help="with --preview: upload a new preview even if one exists")
    ap.add_argument("--whoami", action="store_true", help="show which YouTube channel the saved sign-in uploads to")
    ap.add_argument("--verify-cancel", action="store_true", help="read-only: for every uploaded job, say what Cancel would do on YouTube (changes nothing)")
    ap.add_argument("--set-cover", metavar="ID", help="send the cover again for a job that is already uploaded")
    ap.add_argument("--root", default=str(REPO), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    root = Path(a.root)
    load_env(root)

    try:
        if a.auth:
            authorize(settings(root))
            return 0
        if a.check:
            job = jobrecord.load(root, a.check)
            script = jobrecord.read_json(root / "scripts" / f"{a.check}.json")
            errors, warnings = check_metadata(script, load_rules(root),
                                              demo=bool((job.get("inputs") or {}).get("demo")))
            for e in errors:
                print(f"error: {e}")
            for w in warnings:
                print(f"warning: {w}")
            fc = (script.get("packaging") or {}).get("first_comment") if isinstance(script.get("packaging"), dict) else None
            if fc:
                print(f"first comment to pin: {fc}")
            print("ok" if not errors else "blocked: fix the errors before upload")
            return 1 if errors else 0
        if a.whoami:
            cfg = settings(root)
            info = channel_info(youtube_client(cfg))
            print(f"signed in to: {info['title']} ({info['handle'] or 'no handle'}), channel id {info['id']}")
            want = cfg.get("channel_handle")
            if want and _handle_key(info["handle"]) != _handle_key(want):
                print(f"WRONG CHANNEL: uploads must go to {want}", file=sys.stderr)
                return 1
            print(f"matches the expected channel {want}" if want else "no expected channel is set")
            return 0
        if a.verify_cancel:
            bad = 0
            for j in jobrecord.list_jobs(root):
                if not (j.get("outputs") or {}).get("youtube_video_id"):
                    continue
                try:
                    print(f"{j['id']}: Cancel would {unschedule(root, j['id'], dry_run=True)} (video {j['outputs']['youtube_video_id']})")
                except PublishError as e:
                    bad += 1
                    print(f"{j['id']}: Cancel would FAIL: {e}")
            print("cancel path verified against YouTube, nothing changed" if not bad else f"{bad} job(s) would fail to cancel")
            return 1 if bad else 0
        if a.preview:
            job = preview_job(root, a.preview, again=a.again)
            print(f"{a.preview}: preview {job['outputs']['youtube_url']} (private)")
            return 0
        if a.set_cover:
            job = jobrecord.load(root, a.set_cover)
            vid = (job.get("outputs") or {}).get("youtube_video_id")
            if not vid:
                raise PublishError(f"{a.set_cover} has no uploaded video yet")
            cfg = settings(root)
            yt = youtube_client(cfg)
            check_channel(yt, cfg)
            print(set_cover(root, a.set_cover, yt, vid))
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
                print(json.dumps(result, indent=2, ensure_ascii=False))
            else:
                o = result["outputs"]
                print(f"{job_id}: uploaded {o['youtube_url']} ({o['youtube_privacy']}"
                      + (f", public at {o['youtube_publish_at']}" if o.get("youtube_publish_at") else "") + ")")
        except (PublishError, ValueError, FileNotFoundError) as e:
            failed += 1
            print(f"{job_id}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
