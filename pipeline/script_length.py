"""Estimate how long a Short's script takes to speak, and reject it if it falls
outside 25-45 seconds.

Run it on every draft before saving the script (the script writer must), and
again after any edit:

    python pipeline/script_length.py --job job-0001          # reads scripts/<id>.json
    python pipeline/script_length.py path/to/script.json
    python pipeline/script_length.py --job job-0001 --json   # machine-readable result

Exit code 0: inside 25-45 s. Exit code 1: too short or too long (the message
says by how much and roughly how many words to cut or add). Exit code 2: the
file could not be read.

How the estimate works: each voiceover line is rewritten the way narrate.py
speaks it ("$210.15" -> "210 dollars and 15 cents", "-9.4%" -> "minus 9.4
percent"), then syllables are counted (numbers by how they are said). Time =
syllables x 0.211 s (scaled by the voice speed), plus narrate.py's human
pauses inside the line: 0.24 s per sentence end, 0.14 s per comma, semicolon
or colon, 0.38 s per ellipsis or em-dash, plus the pauses between scenes
(0.30 s after the hook, 0.18 s after the others). The mark that ends a line
adds nothing: the scene pause follows it. The syllable rate was fitted on
2026-12-15 to am_fenrir at speed 1.2 reading 22 scenes (the Take-Two example
before and after the spoken-word rewrite, plus a punctuation-heavy test set);
each scene came within 0.7 s and the total within 0.5 s. It is an estimate:
narrate.py measures the real length and warns again if the audio ends up
outside 25-45 s.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import narrate  # noqa: E402  (spoken-text rules and pacing defaults)
import loop_check  # noqa: E402  (the last line must run into the hook)
import script_rules  # noqa: E402  (no spoken sources, no ticker/basics, no filler in the hook)

REPO = narrate.REPO
MIN_SECONDS, MAX_SECONDS = narrate.MIN_SECONDS, narrate.MAX_SECONDS
SECONDS_PER_SYLLABLE = 0.226  # am_michael at speed 1.2, pauses excluded (am_fenrir was 0.211; am_michael reads the same script 7.1% slower, measured 2026-12-15)
REFERENCE_SPEED = 1.2
# The main voice is Chatterbox's own built-in voice (Mitch, 2026-12-28). It read job-0012 (Nike) in 27.4 s and job-0014
# (Anthropic) in 29.1 s where the Aiden-fitted estimate (x1.08) said 30.4 s and 33.7 s: about x0.95 of the Kokoro fit, so
# scripts written for Aiden came out too short (Nike: a 24.3 s video). This is the narration's own clock; the finished
# video's speed-up (final_speed 1.13) is already in narrate.MIN_SECONDS/MAX_SECONDS. Re-fit later. (Aiden x1.08, George x1.15.)
VOICE_PACE = 0.95
SYLLABLES_PER_WORD = 1.45     # for the "about N words" hint only
# Soft target inside the hard 25-45 s rule (Mitch, 2026-12-16; sources put the sweet spot near 20-40 s, third-party
# and unvalidated until our own Studio numbers say otherwise). Only a warning, never an error.
TARGET_MIN, TARGET_MAX = 28.0, 38.0
NEAR_LIMIT = 1.5              # seconds: warn when this close to a limit

_ONES = [2, 1, 1, 1, 1, 1, 1, 2, 1, 1]  # zero, one ... nine
_TEENS = {10: 1, 11: 3, 12: 1, 13: 2, 14: 2, 15: 2, 16: 2, 17: 3, 18: 2, 19: 2}


def _under_1000(v: int) -> int:
    n = 0
    if v >= 100:
        n += _ONES[v // 100] + 2  # "two hundred"
        v %= 100
    if 10 <= v < 20:
        return n + _TEENS[v]
    if v >= 20:
        n += 2  # "twenty", "forty" ...
        v %= 10
    if v:
        n += _ONES[v]
    return n


def number_syllables(token: str) -> int:
    """Syllables in a number as spoken: 210 -> "two hundred ten", 9.4 -> "nine point four"."""
    whole, _, dec = token.replace(",", "").partition(".")
    v = int(whole) if whole.isdigit() else 0
    n = 0
    for size, word_syl in ((10**9, 2), (10**6, 2), (1000, 2)):  # billion, million, thousand
        if v >= size:
            n += _under_1000(v // size) + word_syl
            v %= size
    if v or n == 0:
        n += _under_1000(v) if v else 2  # "zero"
    if dec.isdigit():
        n += 1 + sum(_ONES[int(c)] for c in dec)  # "point" + each digit
    return n


def word_syllables(word: str) -> int:
    w = re.sub(r"[^A-Za-z0-9.,']", "", word).strip(".,'")
    if not w:
        return 0
    if re.fullmatch(r"[\d][\d.,]*", w):
        return number_syllables(w)
    if re.search(r"\d", w):  # mixed, like "GTA6" or "Q3"
        return sum(word_syllables(p) for p in re.findall(r"[A-Za-z']+|\d[\d.,]*", w))
    if w.isupper() and 1 < len(w) <= 4 and not re.search(r"[AEIOU]", w[1:-1] or "x"):
        return len(w) + (2 * w.count("W"))  # spelled out: "GTA", "AMD"
    w = w.lower()
    n = len(re.findall(r"[aeiouy]+", w))
    if n > 1 and w.endswith("e") and not w.endswith(("le", "ee")):
        n -= 1
    if n > 1 and w.endswith("ed") and not w.endswith(("ted", "ded")):
        n -= 1
    return max(n, 1)


def pause_counts(text: str) -> tuple[int, int, int]:
    """(sentence ends, commas/semicolons/colons, ellipses/dashes) inside a spoken
    line, the marks narrate.py pauses at. The mark that ends the line is left out."""
    body = text.rstrip(" .!?,;:…—")
    beats = len(re.findall(r"(?:\.\.\.|…|—)(?=\s)", body))
    ends = len(re.findall(r"(?<!\.)[.!?](?!\.)(?=\s)", body))
    clauses = len(re.findall(r"[,;:](?=\s)", body))
    return ends, clauses, beats


def scene_seconds(line: str, speed: float = narrate.DEFAULT_SPEED) -> tuple[float, int, int]:
    """(seconds, syllables, sentence ends) for one voiceover line."""
    text = narrate.spoken(line)
    syl = sum(word_syllables(w) for w in text.split())
    ends, clauses, beats = pause_counts(text)
    secs = (syl * SECONDS_PER_SYLLABLE * REFERENCE_SPEED / speed
            + ends * narrate.DEFAULT_SENTENCE_PAUSE
            + clauses * narrate.DEFAULT_CLAUSE_PAUSE
            + beats * narrate.DEFAULT_BEAT_PAUSE)
    return secs, syl, ends + 1


TITLE_VAGUE_IT = re.compile(r"\b(?:admit(?:s|ted)?|said|says|confess(?:es|ed)?|reveal(?:s|ed)?|did|knew|know|saw|found)\s+(?:it|this|that)\b(?!['’]\w)", re.I)
HOOK_MAX_S = 3.0         # the editor fails a hook whose first sentence ends later (editor.py hook_max_s)
MAX_BEATS = 2            # ellipses / em-dashes per script
MAX_WORDS_WITHOUT_PAUSE = 15  # spoken words in a row with no comma, dash or full stop
FORMATTING_RE = re.compile(r"[\[\]{}()*#_<>|]|^\s*[-•]\s|\*\*")
CONTRACTABLE_RE = re.compile(r"\b(it is|do not|does not|did not|we are|they are|that is|here is|"
                             r"you are|is not|are not|was not|can not|cannot|will not|there is|what is)\b", re.I)


def style_check(lines: list[str], ticker: str | None = None,
                company: str | None = None, move_pct: float | None = None) -> tuple[list[str], list[str]]:
    """Spoken-word rules from .claude/agents/script-writer.md.

    Returns (errors, warnings). Errors are things the voice would read out or
    stumble on: brackets, stage directions, markdown. Warnings are style.
    """
    errors, warnings, beats = [], [], 0
    if lines:
        # Nike job-0012 (2026-12-26): a 10-word hook with a number ran 4.84 s; the editor fails a first sentence over
        # hook_max_s (3.0 s), so catch it here, where the writer can still cut it.
        first = re.split(r"(?<=[.!?])\s", lines[0].strip(), maxsplit=1)[0]
        secs = scene_seconds(first)[0]
        if secs > HOOK_MAX_S:
            errors.append(f"scene 1 (hook): the first sentence takes about {secs:.1f} s to say (limit {HOOK_MAX_S:.1f} s, "
                          f"numbers like 6.65% take long to say); cut it to the number and what happened")
    for i, line in enumerate(lines, 1):
        if FORMATTING_RE.search(line):
            errors.append(f"scene {i}: visual formatting or a stage direction in the voiceover "
                          f"(brackets, *, #, bullets); write only the spoken words")
        beats += len(re.findall(r"\.\.\.|…|—|–|\s-\s", line))
        for run in re.split(r"[,;:.!?…—–]|\s-\s", narrate.spoken(line)):
            if len(run.split()) > MAX_WORDS_WITHOUT_PAUSE:
                warnings.append(f"scene {i}: {len(run.split())} words without a pause; add a comma "
                                f"where a speaker would breathe, or split the sentence")
                break
        m = CONTRACTABLE_RE.search(line)
        if m:
            warnings.append(f"scene {i}: \"{m.group(0)}\" reads stiff; use the contraction")
    if beats > MAX_BEATS:
        warnings.append(f"{beats} ellipses/dashes; use at most {MAX_BEATS} per script, for real dramatic beats")
    rule_errors, rule_warnings = script_rules.check([l for l in lines if l.strip()], ticker, company, move_pct)
    return errors + rule_errors, warnings + rule_warnings


def estimate(script: dict, speed: float = narrate.DEFAULT_SPEED, topic: dict | None = None) -> dict:
    lines = narrate.scene_lines(script)
    scenes, total = [], 0.0
    for i, line in enumerate(lines):
        secs, syl, ends = scene_seconds(line, speed)
        scenes.append({"scene": i + 1, "seconds": round(secs, 2), "syllables": syl,
                       "words": len(line.split())})
        total += secs
    if len(lines) > 1:
        total += narrate.DEFAULT_HOOK_PAUSE + narrate.DEFAULT_SCENE_PAUSE * (len(lines) - 2)
    total = round(total * VOICE_PACE, 1)
    words = sum(s["words"] for s in scenes)
    style_errors, style_warnings = style_check(lines, (topic or {}).get("ticker"), (topic or {}).get("company"),
                                                  script_rules._topic_move(topic or {}))
    title = str(script.get("title") or (script.get("packaging") or {}).get("title") or "")
    if TITLE_VAGUE_IT.search(title):
        # Nike job-0012 (2026-12-26): "Nike's CFO admitted it, stock fell 6.65%" made a cold reader ask "admitted what?"
        style_errors.append(f"title \"{title}\" leans on \"it\"/\"this\"; a stranger would ask what; say the thing "
                            "(\"admits it's losing ground\")")
    try:
        hook_card = (script.get("scenes") or [{}])[0]
        card = hook_card.get("card") or {}
        shown = " ".join(str(v) for k, v in card.items() if k in ("kicker", "title", "big", "sub")) or str(hook_card.get("on_screen_text") or "")
        said = re.sub(r"[^a-z0-9.%$ ]", " ", (lines[0] if lines else "").lower())
        missing = [w for w in re.sub(r"[^a-z0-9.%$ ]", " ", shown.lower()).split()
                   if len(w) > 3 and w.strip(".") not in said and not re.search(r"\d", w)]
        if missing:
            style_errors.append("scene 1 (hook): the hook card shows words the voice never says in the hook ("
                                + ", ".join(missing[:5]) + "); write the card from the spoken words")
    except (AttributeError, TypeError):
        pass
    result = {"seconds": total, "words": words, "speed": speed, "scenes": scenes,
              "min_seconds": MIN_SECONDS, "max_seconds": MAX_SECONDS, "ok": True, "message": "",
              "style_errors": style_errors, "style_warnings": style_warnings}
    per_word = SYLLABLES_PER_WORD * SECONDS_PER_SYLLABLE * REFERENCE_SPEED / speed * VOICE_PACE
    if total > MAX_SECONDS:
        over = total - MAX_SECONDS
        result.update(ok=False, message=(
            f"too long: about {total:.1f} s, {over:.1f} s over the {MAX_SECONDS:.0f} s limit. "
            f"Cut about {max(1, round(over / per_word))} words or more."))
    elif total < MIN_SECONDS:
        under = MIN_SECONDS - total
        result.update(ok=False, message=(
            f"too short: about {total:.1f} s, {under:.1f} s under the {MIN_SECONDS:.0f} s minimum. "
            f"Add about {max(1, round(under / per_word))} words or more."))
    else:
        result["message"] = f"ok: about {total:.1f} s ({words} words)"
        if total > TARGET_MAX or total < TARGET_MIN:
            style_warnings.append(
                f"about {total:.1f} s is outside the {TARGET_MIN:.0f}-{TARGET_MAX:.0f} s target; fine only if the "
                "story really needs it, never pad and cut anything the payoff does not need")
        if total > MAX_SECONDS - NEAR_LIMIT or total < MIN_SECONDS + NEAR_LIMIT:
            result["message"] += "; close to a limit, so check the narration length after narrate.py"
    loop_errors, seam = loop_check.check([l for l in lines if l.strip()])
    result["loop_errors"], result["seam"] = loop_errors, seam
    if loop_errors:
        result["ok"] = False
        result["message"] = (result["message"] + "; " if not result["message"].startswith("ok") else "") + "; ".join(loop_errors)
    if style_errors:
        length_msg = result["message"]
        result["ok"] = False
        result["message"] = "style: " + "; ".join(style_errors) + f" (length {length_msg})"
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("script", nargs="?", help="script JSON (scripts/<id>.json)")
    p.add_argument("--job", help="job id; reads scripts/<id>.json")
    p.add_argument("--speed", type=float, default=narrate.DEFAULT_SPEED,
                   help=f"voice speed narrate.py will use (default {narrate.DEFAULT_SPEED})")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    a = p.parse_args(argv)
    if a.job:
        path = REPO / "scripts" / f"{a.job}.json"
    elif a.script:
        path = Path(a.script)
    else:
        p.error("give a script path or --job")
    topic = {}
    try:
        topic = json.loads((path.parent.parent / "data" / path.stem / "topic.json").read_text())
    except (OSError, ValueError):
        pass
    try:
        result = estimate(json.loads(path.read_text()), a.speed, topic)
    except (OSError, ValueError) as e:
        print(f"error: {path}: {e}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(result, indent=2))
    else:
        for s in result["scenes"]:
            print(f"scene {s['scene']}: {s['seconds']:.1f} s ({s['words']} words)")
        for w in result["style_warnings"]:
            print(f"style warning: {w}")
        print(f"loop seam reads: {result['seam']}")
        print(("" if result["ok"] else "REJECTED, ") + result["message"])
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
