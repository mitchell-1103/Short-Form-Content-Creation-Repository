#!/usr/bin/env python3
"""Turn a failed step's last output into a plain WHY and an exact FIX (Mitch, 2026-12-19, job-0012 Nike:
"Build failed, Tap Restart" said nothing). Used by issuebot.failure_text, so the issue comment and the dashboard card
show the real reason for any failed step. Order matters: the first matching rule wins; the last rule is the fallback."""
from __future__ import annotations

import re

# (kind, regex, why, fix). Fixes name a real button or a real link, never a guess.
RULES = [
    ("claude_limit", r"usage limit|limit reached|hit your [\w-]+(?: \w+)? limit|out of (?:extra )?usage|credit balance is too low|rate.?limit|\b429\b",
     "Claude's usage limit is used up (not a bug).", "Tap Restart after your Claude usage resets{reset}. Nothing was uploaded."),
    ("upload_quota", r"quotaExceeded|uploadLimitExceeded|exceeded the number of videos",
     "YouTube's daily upload limit is used up.", "Tap Approve again after midnight Pacific (3 AM Toronto). Nothing is lost."),
    ("youtube_auth", r"invalid_grant|Token has been expired or revoked|unauthorized_client|invalid_client",
     "The YouTube login token expired or was revoked.", "Make a new token (python pipeline/publish.py --auth) and update the YOUTUBE_TOKEN_JSON secret, then tap Approve again."),
    ("voice", r"Qwen3|qwen_tts|ElevenLabs|ELEVENLABS|chatterbox|narration step|clipped edge|different word than the script|no fallback voice|SHORTS_REQUIRE_CHATTERBOX|narrate\.py",
     "The voice step failed (Qwen3 Aiden could not make a clean take: a word stayed wrong or an edge stayed clipped after 4 tries). Aiden and both backup voices (the British male, then Michael) failed their word check.", "Tap Restart: every line is spoken again with new takes. Still failing: open the run log and look for the line starting with 'Qwen3 voice failed', which quotes the line; a rare word or number in it may need rewording in the script."),
    ("script_rules", r"script_rules|script_length|loop_check|stranger test|hook (?:fails|rejected)",
     "The script broke a content rule (hook, wording or loop).", "Tap Restart for a new script. The rule that failed is in the run log."),
    ("music", r"music\.py --check|no licensed music|music check",
     "The video came out without licensed music.", "Tap Restart. If it repeats, the music sources are down: open the run log."),
    ("render", r"editor\.py|element overlaps|safe.?zone|animations fill the column|ffmpeg",
     "The render failed a layout check or ffmpeg crashed.", "Tap Restart to render again. If it repeats, open the run log: the failed check is named there."),
    ("timeout", r"timed out|timeout|was cancelled|runner.*lost|exceeded the maximum execution time",
     "The build ran out of time or was cancelled.", "Tap Restart."),
    ("network", r"Connection (?:reset|refused)|Max retries exceeded|Temporary failure in name resolution|HTTP (?:5\d\d)|403 Forbidden",
     "A website the build needs was unreachable.", "Tap Restart in a few minutes."),
]


def reset_hint(text: str) -> str:
    m = re.search(r"resets? (?:at )?(\d{1,2}(?::\d\d)?\s*[ap]m(?: \(?[A-Za-z/_]+\)?)?)", text or "", re.I)
    return f" ({m.group(1)})" if m else ""


def classify(text: str) -> dict:
    """{kind, why, fix} for the text of a failed step. Unknown errors keep their own last line as the why."""
    text = text or ""
    for kind, rx, why, fix in RULES:
        if re.search(rx, text, re.I):
            return {"kind": kind, "why": why, "fix": fix.replace("{reset}", reset_hint(text) if kind == "claude_limit" else "")}
    last = next((l.strip() for l in reversed(text.splitlines()) if l.strip()), "")
    return {"kind": "unknown", "why": (last[:200] or "The build run stopped before the video was ready."),
            "fix": "Tap Restart. If it fails again, open the run log (link on this card) and send the last lines to Claude."}


def limit_sentence(text: str) -> str:
    """"Claude hit its 5-hour limit. It resets at 5 PM Toronto time. Tap Restart then." from claude's own message."""
    import datetime as dt
    t = text or ""
    w = re.search(r"hit your ([\w-]+(?: \w+)?) limit", t, re.I)
    window = (w.group(1) if w else "usage").lower()
    r = re.search(r"resets? (?:at )?(\d{1,2})(?::(\d\d))?\s*([ap])m\s*\(?(UTC|GMT)?", t, re.I)
    when = ""
    if r:
        h = int(r.group(1)) % 12 + (12 if r.group(3).lower() == "p" else 0)
        if (r.group(4) or "").upper() in ("UTC", "GMT"):
            h = (h - 5) % 24   # Toronto (EST, winter)
            when = f" It resets at {h % 12 or 12}{':' + r.group(2) if r.group(2) else ''} {'PM' if h >= 12 else 'AM'} Toronto time."
        else:
            when = f" It resets at {r.group(1)}{':' + r.group(2) if r.group(2) else ''} {r.group(3).upper()}M."
    return f"Claude hit its {window} limit (not a bug).{when} Nothing was uploaded. Tap Restart after that and the build runs again."
