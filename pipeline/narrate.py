"""Turn a Short's script into a natural-sounding narration track.

Reads scripts/<id>.json (the script writer's scenes), speaks each scene's
voiceover line with Kokoro-82M (open-weight neural TTS, Apache 2.0, runs
locally on CPU, free for commercial use), and writes to assets/<id>/:

  narration.wav    24 kHz mono, the master track
  narration.mp3    the same audio for quick listening
  narration.json   scene start/end times and word timings for captions
  sources.json     a "narration" entry (model, voice, license) is merged in

Word timings for captions come from the voice model itself: the v1.1 export
reports how long it speaks each phoneme, so every word's start and end is
exact, with no Whisper pass. If a model without durations is used, words are
spread over their scene by length instead (scene times stay exact).

Model files are not in git. Fetch them once with --download-models.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MODEL_DIR = REPO / "models" / "kokoro"
SAMPLE_RATE = 24000

# kokoro-onnx's model-files-v1.1 release: Kokoro-82M v1.0 weights exported with
# a phoneme "duration" output (exact word timings), plus the voice pack.
MODEL_FILES = {
    "kokoro-v1.0.onnx": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx",
        "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a",
    ),
    "voices-v1.0.bin": (
        "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin",
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
    ),
}

BACKUP_VOICES = ["bm_george", "am_michael"]  # Mitch, 2026-12-20: Aiden first, then the British male, then am_michael (Kokoro, free)
DEFAULT_VOICE = "am_michael"  # LOCKED (Mitch, 2026-12-15): am_michael best, am_eric second best, am_fenrir before
DEFAULT_SPEED = 1.2          # Shorts pacing: a little faster than audiobook speed
# Human pauses at punctuation (seconds of silence after the mark, at any speed).
# The voice model barely stops at a comma (about 0.03 s) and runs straight
# through a dash, so add_pauses() puts these in after synthesis.
DEFAULT_SENTENCE_PAUSE = 0.24  # . ! ?  a breath between sentences
DEFAULT_CLAUSE_PAUSE = 0.14    # , ; :  a quick breath or shift of thought
DEFAULT_BEAT_PAUSE = 0.38      # ... … —  a dramatic beat or mid-thought pivot
# Intonation. The voice model says "Is it over?" and "It's over!" with the same
# falling pitch as "It's over." (measured 2026-12-15), so add_intonation() bends
# the pitch afterwards, keeping every sound where it was (word timings stay exact).
DEFAULT_QUESTION_RISE = 4.0    # semitones the last word of a yes/no question rises
DEFAULT_WH_QUESTION_RISE = 2.5 # "why/what/how..." questions rise a little less
DEFAULT_EXCLAIM_LIFT = 1.5     # semitones an exclamation is raised, and it ends level
DEFAULT_EXCLAIM_GAIN_DB = 2.0  # and a little louder
# Excited delivery: the hook, any line ending in "!", and scenes the script marks
# "delivery": "excited". The model has no excitement control, so the line is
# spoken a little faster, its pitch range is widened and lifted (an animated
# voice moves more), the key number gets a pitch and volume punch, and the
# line is a touch louder. Timing beyond the faster speed is untouched.
DEFAULT_EXCITED_SPEED = 1.08   # x the normal speed
DEFAULT_EXCITED_LIFT = 1.0     # semitones higher overall
DEFAULT_EXCITED_RANGE = 1.5    # pitch movement widened 1.5x around the line's median
DEFAULT_EXCITED_GAIN_DB = 1.5
DEFAULT_PUNCH_SEMITONES = 2.0  # extra rise on the key number
DEFAULT_PUNCH_GAIN_DB = 2.5
# Consonant clarity. Kokoro often gives a word-first stop after another sound
# only one 25 ms frame ("says day": the d of "day"), with a faint release burst,
# so Mitch sometimes couldn't hear it. A gentle presence lift around 4 kHz,
# where the bursts of d, t, k, p and the hiss of s sit, makes them clearer
# without changing the voice's character (a standard voiceover EQ move).
DEFAULT_PRESENCE_DB = 0.0      # dB lift on everything; off since voice_tone() lifts consonants only
PRESENCE_HZ, PRESENCE_Q = 4000.0, 0.8
# Buzz (Mitch, 2026-12-15: "less buzzy, that's the robotic effect, mimic a man's
# voice"). The voice model's vowels carry crisp harmonics all the way up to
# 12 kHz, where a real voice is soft and breathy: in vowels, the energy above
# 4 kHz measured -32.5 dB below 80-1000 Hz for am_fenrir, -47.8 dB for the
# deep am_onyx voice. voice_tone() turns down only the vowels' top end (the
# s, sh, t and d sounds keep theirs, and get a small lift for clarity), and
# adds a little low-end warmth, like a man's chest voice.
DEFAULT_DEBUZZ_DB = -16.0      # vowel top end, ramped in from 3.5 to 6 kHz; 0 = off
DEFAULT_CONSONANT_DB = 2.0     # 2.5-6 kHz lift on consonant frames only
DEFAULT_WARMTH_DB = 2.0        # low shelf at 180 Hz
DEFAULT_SCENE_PAUSE = 0.18   # seconds of silence between scenes
DEFAULT_HOOK_PAUSE = 0.30    # a beat after the hook lands
def _final_speed() -> float:
    try:
        v = float((json.loads((Path(__file__).resolve().parent.parent / "templates" / "brand.json").read_text())
                   .get("final_speed") or {}).get("factor", 1.0))
        return v if 0.9 <= v <= 1.2 else 1.0
    except Exception:
        return 1.0


# The 25-45 s rule is for the finished video, which plays final_speed times faster (Mitch: 1.13 since 2026-12-20, hard rule).
MIN_SECONDS, MAX_SECONDS = round(25.0 * _final_speed(), 2), round(45.0 * _final_speed(), 2)

LICENSE_NOTE = {
    "asset": "narration",
    "type": "voiceover",
    "tool": "Kokoro-82M v1.0 via kokoro-onnx",
    "source": "https://github.com/hexgrad/kokoro (weights: https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.1)",
    "license": "Apache-2.0 (model and voices); kokoro-onnx MIT",
    "commercial_use": True,
    "credit_required": False,
    "synthetic_voice": True,
}

# ---------------------------------------------------------------------------
# Script reading
# ---------------------------------------------------------------------------

VO_KEYS = ("voiceover", "voiceover_line", "vo", "narration", "line", "text")


def scene_lines(script: dict) -> list[str]:
    """Return the voiceover line of each scene, in order."""
    scenes = script.get("scenes")
    if scenes is None and isinstance(script.get("script"), dict):
        scenes = script["script"].get("scenes")
    if scenes is None and isinstance(script.get("script"), list):
        scenes = script["script"]
    if not scenes:
        raise ValueError("script has no scenes")
    lines = []
    for i, scene in enumerate(scenes):
        if isinstance(scene, str):
            text = scene
        else:
            text = next((scene[k] for k in VO_KEYS if isinstance(scene.get(k), str)), None)
        if not text or not text.strip():
            raise ValueError(f"scene {i + 1} has no voiceover line")
        lines.append(" ".join(text.split()))
    return lines


# ---------------------------------------------------------------------------
# Spoken-text normalization (what the voice says, not what is on screen)
# ---------------------------------------------------------------------------

MONTHS = {
    "jan": "January", "feb": "February", "mar": "March", "apr": "April",
    "jun": "June", "jul": "July", "aug": "August", "sep": "September",
    "sept": "September", "oct": "October", "nov": "November", "dec": "December",
}
FULL_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
SCALE = {"k": "thousand", "m": "million", "b": "billion", "t": "trillion"}


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


CENTS_BELOW = 40.0  # Mitch (2026-12-15): say cents only for prices under about $40


def spoken_dollars(value: float) -> int:
    """The whole-dollar amount a viewer hears for a price (Mitch, 2026-12-15):
    nearest dollar, nearest 10 from $1,000 and nearest 100 from $10,000.
    Prices under CENTS_BELOW keep their cents and don't come through here."""
    step = 100 if value >= 10_000 else 10 if value >= 1_000 else 1
    return int((value / step) + 0.5) * step


def _money(m: re.Match) -> str:
    sign, whole, cents, scale = m.group(1), m.group(2).replace(",", ""), m.group(3), m.group(4)
    prefix = "minus " if sign == "-" else ""
    if scale:
        word = SCALE.get(scale.lower(), scale.lower())
        num = whole + (f".{cents}" if cents else "")
        return f"{prefix}{num} {word} dollars"
    value = float(f"{whole}.{cents}" if cents else whole)
    if cents and int(cents) != 0 and value < CENTS_BELOW:
        cents = cents.ljust(2, "0")[:2]
        unit = "dollar" if whole == "1" else "dollars"
        return f"{prefix}{whole} {unit} and {int(cents)} {'cent' if int(cents) == 1 else 'cents'}"
    dollars = spoken_dollars(value) if value >= CENTS_BELOW else int(whole)
    return f"{prefix}{dollars} {'dollar' if dollars == 1 else 'dollars'}"


def _unit_once(m: re.Match) -> str:
    seen = [False]

    def drop(d: re.Match) -> str:
        if seen[0]:
            return d.group(1)
        seen[0] = True
        return d.group(0)
    # "31 dollars and 75 cents" keeps its unit: without it "31 and 75 cents" is unclear
    return re.sub(r"\b(\d[\d.]*) dollars\b(?! and \d+ cents?\b)", drop, m.group(0))


def spoken(text: str) -> str:
    """Rewrite symbols and abbreviations so the voice reads them naturally."""
    t = text
    # Bare prices (Mitch, 2026-12-20, Nike: "from 34.01 to 31.75 dollars" was read "thirty four number O one"): a decimal
    # next to the word "dollars" is a price whether or not the script wrote the $; it goes through the price rules.
    t = re.sub(r"(?<![\w.$])(\d[\d,]*\.\d+)(\s+(?:to|and|or|through)\s+)\$?(\d[\d,]*\.\d+)\s+dollars?\b", r"$\1\2$\3", t)
    t = re.sub(r"(?<![\w.$])(\d[\d,]*\.\d+)\s+dollars?\b", r"$\1", t)
    # $3.5B, $3.5 billion, $210.15, -$4
    # commas only between digits ("$1,200"), so the comma after "$860," stays a pause
    t = re.sub(r"(-)?\$(\d(?:[\d,]*\d)?)(?:\.(\d+))?(?:\s*(billion|million|trillion|thousand|[kmbtKMBT])\b)?",
               _money, t)
    # Say the unit once (Mitch, 2026-12-18): "from 120 dollars to 98 dollars" -> "from 120 to 98 dollars"
    t = re.sub(r"\b(\d[\d.]*) dollars? (to|and|or|through) (\d[\d.]*) dollars?\b", r"\1 \2 \3 dollars", t)
    # ...and once per sentence (Mitch, 2026-12-19, "dollars" twice sounded robotic): "closed at 860 dollars,
    # now 803 dollars" -> "closed at 860 dollars, now 803". Scaled amounts ("3.5 billion dollars") keep theirs.
    t = re.sub(r"[^.?!]+[.?!]*", _unit_once, t)
    # -9.4% / +3.2% / 9.4%
    t = re.sub(r"(?<![\w.])-(\d[\d.]*)\s*%", r"minus \1 percent", t)
    t = re.sub(r"(?<![\w.])\+(\d[\d.]*)\s*%", r"plus \1 percent", t)
    t = re.sub(r"(\d[\d.]*)\s*%", r"\1 percent", t)
    # Any other decimal is said as "point": 34.01 is "34 point oh 1", never a bare ".01" the voice mangles
    t = re.sub(r"(?<![\w.])(\d[\d,]*)\.0(\d)(?![\d.])", r"\1 point oh \2", t)
    # Nov 19 -> November 19th ; December 10 -> December 10th
    def month_day(m: re.Match) -> str:
        month = MONTHS.get(m.group(1).lower().rstrip("."), m.group(1))
        return f"{month} {ordinal(int(m.group(2)))}"
    t = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?\s+(\d{1,2})\b(?!\s*(?:st|nd|rd|th|,\s*\d{4}))",
               month_day, t)
    t = re.sub(rf"\b({FULL_MONTHS})\s+(\d{{1,2}})\b(?!st|nd|rd|th)",
               lambda m: f"{m.group(1)} {ordinal(int(m.group(2)))}", t)
    t = t.replace("&", " and ")
    # Dashes and ellipses are dramatic beats: keep them (add_pauses gives them a
    # longer pause than a comma) and attach them to the word before, so each
    # spoken word stays one caption token. A dash with no word before is dropped.
    t = re.sub(r"(\S)\s*(?:—|–|\s-\s|(?<=\s)--\s)\s*", r"\1— ", t)
    t = re.sub(r"(?:^|\s)[—–]+(?=\s|$)", " ", t)
    t = re.sub(r"(\S)\s+(\.\.\.|…)", r"\1\2", t)
    t = re.sub(r"(?:^|(?<=\s))(\.\.\.|…)(?=\s|$)", " ", t)
    return " ".join(t.split())


# ---------------------------------------------------------------------------
# Word timing
# ---------------------------------------------------------------------------

WORD_RE = re.compile(r"\S+")
VOWELS = set("aeiouyAEIOUY")


def word_weight(word: str) -> float:
    """Rough spoken length of a word: letters, plus extra for digits and pauses."""
    core = re.sub(r"[^\w$%.]", "", word)
    weight = 0.0
    for ch in core:
        if ch.isdigit():
            weight += 2.2       # a digit is a whole spoken word or syllable
        elif ch in "$%":
            weight += 4.0       # "dollars", "percent"
        elif ch.isalpha():
            weight += 1.0
    weight = max(weight, 2.0)
    if re.search(r"[.!?]$", word):
        weight += 3.0           # sentence pause after the word
    elif re.search(r"[,;:]$", word):
        weight += 1.5
    return weight


def estimate_word_times(text: str, start: float, end: float) -> list[dict]:
    """Spread the scene's words over [start, end] by estimated spoken length.

    Fallback for model files that report no phoneme durations.
    """
    words = WORD_RE.findall(text)
    if not words:
        return []
    weights = [word_weight(w) for w in words]
    # the trailing pause of the last word is not inside the trimmed audio
    if re.search(r"[.!?,;:]$", words[-1]):
        weights[-1] = max(weights[-1] - 3.0, 2.0)
    total = sum(weights)
    span = max(end - start, 0.0)
    out, t = [], start
    for w, wt in zip(words, weights):
        dur = span * wt / total
        out.append({"word": w, "start": round(t, 3), "end": round(t + dur, 3)})
        t += dur
    out[-1]["end"] = round(end, 3)
    return out


SKIP = set(" .,!?;:\u2014\u2026\"'()ˈˌ")  # spaces, punctuation and stress marks


def timed_word_times(words: list[str], word_phonemes: list[str], timings, offset: float) -> list[dict] | None:
    """Exact word times from the model's phoneme timings.

    The model reports when each phoneme of the whole line is spoken. Each word
    is phonemized on its own too, and the two phoneme strings are lined up
    (in context espeak may join words, "of the" -> "ʌvðə", or move stress), so
    every word gets the start of its first phoneme and the end of its last.
    Returns None when the strings don't line up well enough to trust.
    """
    from difflib import SequenceMatcher

    hyp = [t for t in timings if t.phoneme not in SKIP]
    ref, owner = [], []
    for i, ph in enumerate(word_phonemes):
        for ch in ph:
            if ch not in SKIP:
                ref.append(ch)
                owner.append(i)
    if not words or not hyp or not ref:
        return None
    matcher = SequenceMatcher(None, ref, [t.phoneme for t in hyp], autojunk=False)
    if matcher.ratio() < 0.8:
        return None
    ref_to_hyp: dict[int, int] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("equal", "replace") or (tag == "delete" and j2 > j1):
            for k in range(i1, i2):
                ref_to_hyp[k] = min(j1 + (k - i1) * max(j2 - j1, 1) // max(i2 - i1, 1), len(hyp) - 1)
    out, last_end = [], 0.0
    for w, word in enumerate(words):
        idx = [ref_to_hyp[k] for k, o in enumerate(owner) if o == w and k in ref_to_hyp]
        if not idx:
            return None
        start = max(hyp[min(idx)].start, last_end)
        end = max(hyp[max(idx)].end, start)
        last_end = end
        out.append({"word": word, "start": round(offset + start, 3), "end": round(offset + end, 3)})
    return out


# ---------------------------------------------------------------------------
# Human pauses at punctuation
# ---------------------------------------------------------------------------

SENTENCE_MARKS = set(".!?")
CLAUSE_MARKS = set(",;:")
BEAT_MARKS = set("…—")
_FRAME = 0.01        # seconds per loudness frame
_QUIET_DB = -40      # a frame this far below the loudest frame is silence
_BEFORE = 0.12       # look this far before a mark for the gap after its word,
_BEFORE_WORD_END = 0.01  # but no earlier than this before the word's last phoneme ends
_AFTER = 0.06        # and this far after it (never into the next word)
_FADE = 0.025        # fade around a beat cut into sound: a soft release, never a chop


def pause_marks(timings) -> list[tuple[int, str]]:
    """(index of the mark's last timing, kind) for every pause mark in a line.

    kind is "sentence", "clause" or "beat". Three full stops in a row ("...")
    are one beat. A mark at the very end of the line gets no pause here: the
    gap between scenes follows it.
    """
    marks, i, n = [], 0, len(timings)
    while i < n:
        ph = timings[i].phoneme
        if ph == ".":
            j = i
            while j + 1 < n and timings[j + 1].phoneme == ".":
                j += 1
            marks.append((j, "beat" if j > i else "sentence"))
            i = j + 1
            continue
        if ph in SENTENCE_MARKS:
            marks.append((i, "sentence"))
        elif ph in CLAUSE_MARKS:
            marks.append((i, "clause"))
        elif ph in BEAT_MARKS:
            marks.append((i, "beat"))
        i += 1
    last_sound = max((k for k, t in enumerate(timings) if t.phoneme.strip() and t.phoneme not in SKIP),
                     default=-1)
    return [(k, kind) for k, kind in marks if k < last_sound]


def add_pauses(audio, timings, settings: "Settings", sr: int = SAMPLE_RATE):
    """Make every comma, full stop, dash and ellipsis pause like a person would.

    Where the model already left a gap at the mark, it is topped up to the
    wanted length (never shortened). Where it ran straight through (it always
    does at a dash), silence is cut in at the quietest point between the word
    and the mark, with a tiny fade. Every later phoneme timing moves along, so
    word timings for captions stay exact. Returns (audio, timings).
    """
    import numpy as np
    want = {"sentence": settings.sentence_pause, "clause": settings.clause_pause,
            "beat": settings.beat_pause}
    if not timings or len(audio) == 0:
        return audio, list(timings)
    frame = max(1, int(_FRAME * sr))
    usable = len(audio) // frame * frame
    if usable == 0:
        return audio, list(timings)
    loud = np.sqrt((np.asarray(audio[:usable], dtype=np.float64).reshape(-1, frame) ** 2).mean(1))
    quiet = loud <= float(loud.max()) * 10 ** (_QUIET_DB / 20)
    nf = len(quiet)

    # sample index where silence goes, and how much, for each mark
    cuts: list[tuple[int, float, int, bool]] = []  # (sample, seconds, after timing k, in sound)
    floor = 0
    for k, kind in pause_marks(timings):
        target = want[kind]
        if target <= 0:
            continue
        mark = timings[k]
        nxt = next((t.start for t in timings[k + 1:] if t.phoneme.strip() and t.phoneme not in SKIP), None)
        # never inside the word before the mark (a stop consonant's closure is
        # quiet too, and a pause there splits the word): start at its last phoneme's end
        prev = next((t for t in reversed(timings[:k]) if t.phoneme.strip() and t.phoneme not in SKIP), None)
        lo_t = max(prev.end - _BEFORE_WORD_END, mark.start - _BEFORE) if prev else mark.start - _BEFORE
        lo = max(int(round(lo_t / _FRAME)), floor)
        hi = int((mark.end + _AFTER) / _FRAME)
        if nxt is not None:
            hi = min(hi, max(int(nxt / _FRAME), lo))
        hi = min(hi, nf - 1)
        if lo > hi:
            continue
        window = range(lo, hi + 1)
        quiet_frames = [f for f in window if quiet[f]]
        if quiet_frames:
            # the gap the model left: the quiet run nearest the mark's end
            at = min(quiet_frames, key=lambda f: abs(f - mark.end / _FRAME))
            s = at
            while s > floor and quiet[s - 1]:
                s -= 1
            e = at
            while e + 1 < nf and quiet[e + 1]:
                e += 1
            missing = target - (e - s + 1) * _FRAME
            if missing <= 0.005:
                floor = e + 1
                continue
            cuts.append((((s + e + 1) // 2) * frame, missing, k, False))
            floor = e + 1
        elif kind == "beat":
            # the model ran straight through a dash: cut a beat in at the quietest point.
            # A comma or full stop it ran through is left alone: silence cut into
            # running sound is what made the joins sound choppy (Mitch, 2026-12-15).
            # Full stops never get here: each sentence is spoken on its own (speak_line).
            at = min(window, key=lambda f: loud[f])
            cuts.append((at * frame, target, k, True))
            floor = at + 1
    if not cuts:
        return audio, list(timings)

    audio = np.asarray(audio, dtype=np.float32).copy()
    fade_n = max(1, int(_FADE * sr))
    parts, prev = [], 0
    for sample, secs, _, in_sound in cuts:
        if in_sound:
            a = max(sample - fade_n, prev)
            audio[a:sample] *= np.linspace(1.0, 0.0, sample - a, dtype=np.float32)
            b = min(sample + fade_n, len(audio))
            audio[sample:b] *= np.linspace(0.0, 1.0, b - sample, dtype=np.float32)
        parts += [audio[prev:sample], np.zeros(int(round(secs * sr)), dtype=np.float32)]
        prev = sample
    parts.append(audio[prev:])

    moved, shift, ci = [], 0.0, 0
    for k, t in enumerate(timings):
        moved.append(type(t)(t.phoneme, t.start + shift, t.end + shift))
        while ci < len(cuts) and cuts[ci][2] == k:
            shift += round(cuts[ci][1] * sr) / sr
            ci += 1
    return np.concatenate(parts), moved


# ---------------------------------------------------------------------------
# Intonation: questions rise, exclamations lift
# ---------------------------------------------------------------------------

WH_WORDS = {"why", "what", "how", "who", "where", "when", "which", "whose", "whom",
            "why'd", "what's", "how's", "who's", "where's", "when's", "how'd", "what'd"}
MIN_RISE_SECONDS = 0.30  # a question's rise is spread over at least this long
MAX_RATIO = 1.4          # never bend pitch more than this (about 6 semitones)
PITCH_FLOOR, PITCH_CEILING = 60.0, 320.0  # Hz, for Praat's pitch analysis
PSOLA_GRID = 0.005       # seconds between checks of the wanted pitch ratio
_MARK_RE = re.compile(r"[.!?…]+(?=[\s\"”']|$)")


def f0_track(x, sr: int = SAMPLE_RATE, hop: float = 0.005, win: float = 0.04,
             fmin: float = 50.0, fmax: float = 320.0, floor: float = 0.02, corr: float = 0.3):
    """Pitch in Hz every `hop` seconds (autocorrelation); nan where unvoiced.
    Returns (track, hop in samples)."""
    import numpy as np
    x = np.asarray(x, dtype=np.float64)
    n, h = int(win * sr), max(1, int(hop * sr))
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    lo, hi = int(sr / fmax), int(sr / fmin)
    out = []
    for c in range(0, len(x), h):
        seg = x[max(0, c - n // 2): max(0, c - n // 2) + n]
        if peak == 0 or len(seg) < 2 * hi or np.sqrt(np.mean(seg ** 2)) < floor * peak:
            out.append(np.nan)
            continue
        seg = seg - seg.mean()
        ac = np.correlate(seg, seg, "full")[len(seg) - 1:]
        j = lo + int(np.argmax(ac[lo:hi]))
        out.append(sr / j if ac[0] > 0 and ac[j] > corr * ac[0] else np.nan)
    return np.array(out), h


def psola(x, ratio_at, sr: int = SAMPLE_RATE):
    """Pitch-shift by ratio_at(sample) (1 = unchanged) without changing timing.

    Uses Praat's PSOLA (overlap-add resynthesis, via parselmouth). Mitch heard
    a robotic effect on the bent lines (2026-12-15). The first version here
    placed pitch marks by the waveform peak, which jitters on this voice, so
    every grain was a slightly different length: measured on the hook, a
    1-semitone shift raised jitter from 2.5% to 3.0%. Praat places its marks
    by cross-correlation and the same shift comes out at 1.8%, with a cleaner
    harmonics-to-noise ratio. Where the ratio is 1 the original samples are
    kept, with a short blend into the bent stretch so joins never click.
    """
    import numpy as np
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    if n == 0:
        return x.astype(np.float32)
    step = max(1, int(PSOLA_GRID * sr))
    grid = np.arange(0, n, step)
    ratios = np.array([float(ratio_at(int(i))) for i in grid])
    semis = np.abs(12 * np.log2(np.maximum(ratios, 1e-6)))
    if semis.max() < 1e-3:
        return x.astype(np.float32)
    import parselmouth
    from parselmouth.praat import call
    snd = parselmouth.Sound(x, sampling_frequency=sr)
    manip = call(snd, "To Manipulation", 0.005, PITCH_FLOOR, PITCH_CEILING)
    tier = call(manip, "Extract pitch tier")
    points = int(call(tier, "Get number of points"))
    if points == 0:
        return x.astype(np.float32)
    bent = call("Create PitchTier", "bent", snd.xmin, snd.xmax)
    for k in range(1, points + 1):
        t = call(tier, "Get time from index", k)
        f = call(tier, "Get value at index", k)
        call(bent, "Add point", t, f * float(ratio_at(min(int(t * sr), n - 1))))
    call([bent, manip], "Replace pitch tier")
    y = np.asarray(call(manip, "Get resynthesis (overlap-add)").values[0], dtype=np.float64)
    y = y[:n] if len(y) >= n else np.pad(y, (0, n - len(y)))
    # Praat's overlap-add can leave a constant offset (DC) in silent stretches,
    # measured up to -28 dB below the peak on a sentence's silent tail; where the
    # clip then ends it steps back to zero with a thump (Mitch: choppy between
    # sentences). So: high-pass it out, and keep the original wherever the
    # original is silent.
    from scipy.signal import butter, sosfiltfilt
    from scipy.ndimage import uniform_filter1d, maximum_filter1d
    if n > 64:
        y = sosfiltfilt(butter(2, 30.0, "highpass", fs=sr, output="sos"), y)
    win = max(1, int(0.01 * sr))
    level = np.sqrt(np.maximum(uniform_filter1d(x ** 2, size=win), 0.0))
    peak = float(level.max()) or 1.0
    voiced = uniform_filter1d(maximum_filter1d((level > peak * 10 ** (-45 / 20)).astype(np.float64), size=3 * win), size=2 * win)
    # keep the original where nothing is bent; full Praat output from a quarter semitone up
    w = np.interp(np.arange(n), grid, np.clip(semis / 0.25, 0.0, 1.0)) * voiced
    return (x * (1 - w) + y * w).astype(np.float32)


def intonation_marks(text: str, timings) -> list[dict]:
    """Each ? and ! sentence: kind ("question", "wh_question", "exclaim"), the index
    of its mark in the timings, and where its sentence and last word start."""
    sentences, start = [], 0
    for m in _MARK_RE.finditer(text):
        sentences.append((text[start:m.end()].strip(), m.group(0)))
        start = m.end()
    marks = [k for k, t in enumerate(timings) if t.phoneme in ".!?…"]
    # "..." is three timings but one mark in the text
    merged = [k for i, k in enumerate(marks) if not (i + 1 < len(marks) and marks[i + 1] == k + 1
                                                    and timings[k].phoneme == timings[k + 1].phoneme == ".")]
    if len(merged) != len(sentences):
        return []  # text and phonemes don't line up: leave the voice alone
    out, prev = [], -1
    sound = lambda t: t.phoneme.strip() and t.phoneme not in SKIP
    for (sent, punct), k in zip(sentences, merged):
        kind = None
        if "?" in punct:
            first = re.sub(r"[^\w']", "", (sent.split() or [""])[0]).lower()
            kind = "wh_question" if first in WH_WORDS or (first in {"so", "but", "and", "then"} and len(
                sent.split()) > 1 and re.sub(r"[^\w']", "", sent.split()[1]).lower() in WH_WORDS) else "question"
        elif "!" in punct:
            kind = "exclaim"
        if kind:
            body = [j for j in range(prev + 1, k) if sound(timings[j])]
            if body:
                spaces = [j for j in range(body[0], k) if timings[j].phoneme == " "]
                word0 = next((j for j in body if not spaces or j > spaces[-1]), body[0])
                out.append({"kind": kind, "mark": k, "sentence_start": timings[body[0]].start,
                            "word_start": timings[word0].start, "word_end": timings[body[-1]].end})
        prev = k
    return out


def add_intonation(audio, text: str, timings, settings: "Settings", sr: int = SAMPLE_RATE):
    """Make questions rise and exclamations lift. Only pitch (and an exclamation's
    loudness) changes; every sound stays at its time, so word timings stay exact."""
    import numpy as np
    from scipy.ndimage import median_filter
    spots = intonation_marks(text, timings)
    if not spots or len(audio) == 0:
        return audio
    audio = np.asarray(audio, dtype=np.float32).copy()
    for spot in spots:
        kind = spot["kind"]
        semi = {"question": settings.question_rise, "wh_question": settings.wh_question_rise,
                "exclaim": settings.exclaim_lift}[kind]
        if semi == 0 and (kind != "exclaim" or settings.exclaim_gain_db == 0):
            continue
        tail = 0.15
        # a rise needs room: on a short last word ("up?") it starts in the word before
        spot = {**spot, "word_start": max(spot["sentence_start"],
                                          min(spot["word_start"], spot["word_end"] - MIN_RISE_SECONDS))}
        a = max(0, int(((spot["sentence_start"] if kind == "exclaim" else spot["word_start"]) - 0.05) * sr))
        b = min(len(audio), int((spot["word_end"] + tail) * sr))
        if b - a < int(0.1 * sr):
            continue
        seg = audio[a:b]
        f, h = f0_track(seg, sr)
        good = np.isfinite(f)
        if good.sum() < 4:
            continue
        idx = np.arange(len(f))
        smooth = median_filter(np.interp(idx, idx[good], f[good]), 9)
        ws, we = int(spot["word_start"] * sr) - a, int(spot["word_end"] * sr) - a
        in_word = [smooth[i] for i in range(max(ws // h, 0), min(we // h + 1, len(smooth))) if good[i]]
        if not in_word:
            continue
        ref = float(np.median(in_word[:max(2, len(in_word) // 3)]))
        ramp = 0.04 * sr

        def ratio_at(i: int) -> float:
            fi = smooth[min(i // h, len(smooth) - 1)]
            edge = min(np.clip((i - 0.05 * sr) / ramp, 0, 1), np.clip((len(seg) - i) / ramp, 0, 1))
            if kind == "exclaim":
                lift = 2 ** (semi / 12)
                # the last word keeps the lifted pitch instead of dropping away
                prog = float(np.clip((i - ws) / max(we - ws, 1), 0, 1)) if i >= ws else 0.0
                r = lift * (1 + (float(np.clip(ref / fi, 1.0, 1.25)) - 1) * prog)
            else:
                if i < ws:
                    return 1.0
                prog = float(np.clip((i - ws) / max(we - ws, 1), 0, 1)) ** 1.5  # level, then up
                undo_fall = float(np.clip(ref / fi, 1.0, 1.3))  # cancel the model's own drop
                r = min(2 ** (semi * prog / 12) * (1 + (undo_fall - 1) * prog), MAX_RATIO)
            return 1 + (r - 1) * edge

        new = psola(seg, ratio_at, sr)
        if kind == "exclaim" and settings.exclaim_gain_db:
            g = 10 ** (settings.exclaim_gain_db / 20)
            env = np.minimum(np.clip(np.arange(len(new)) / ramp, 0, 1), np.clip((len(new) - np.arange(len(new))) / ramp, 0, 1))
            new = new * (1 + (g - 1) * env)
        audio[a:b] = new
    return audio


# ---------------------------------------------------------------------------
# Excited delivery: hook and shocking lines
# ---------------------------------------------------------------------------

UNIT_WORDS = {"percent", "dollars", "dollar", "cents", "billion", "million", "trillion", "thousand"}


def scene_deliveries(script: dict, lines: list[str]) -> list[str]:
    """ "excited" for every scene. Mitch (2026-12-15): the hook's delivery is
    THE voice, use it ALWAYS; the plain delivery sounded robotic next to it.
    (--no-excited still turns it off everywhere, for tests and comparisons.)"""
    return ["excited"] * len(lines)


def key_word_span(word_times: list[dict]) -> tuple[float, float] | None:
    """When the line's key number is said: its first number, with a unit word
    after it ("9.4 percent", "3.5 billion dollars"). None if it has no number."""
    for i, w in enumerate(word_times):
        if re.search(r"\d", w["word"]):
            j = i
            while j + 1 < len(word_times) and re.sub(r"\W", "", word_times[j + 1]["word"]).lower() in UNIT_WORDS:
                j += 1
            return word_times[i]["start"], word_times[j]["end"]
    return None


def excite(audio, word_times: list[dict] | None, settings: "Settings", sr: int = SAMPLE_RATE):
    """Livelier pitch (lifted, wider range), a punch on the key number, a touch
    louder. Pitch-only changes keep every sound at its time."""
    import numpy as np
    from scipy.ndimage import median_filter
    audio = np.asarray(audio, dtype=np.float32)
    if len(audio) < int(0.2 * sr):
        return audio
    f, h = f0_track(audio, sr)
    good = np.isfinite(f)
    span = key_word_span(word_times) if word_times else None
    n = len(audio)
    if good.sum() >= 4:
        idx = np.arange(len(f))
        smooth = median_filter(np.interp(idx, idx[good], f[good]), 9)
        med = float(np.median(f[good]))
        lift = 2 ** (settings.excited_lift / 12)
        k = settings.excited_range - 1.0
        ramp = 0.03 * sr

        def punch_env(i: int) -> float:
            if not span:
                return 0.0
            a, b = span[0] * sr, span[1] * sr
            if i < a or i > b:
                return 0.0
            x = (i - a) / max(b - a, 1)
            return float(np.sin(np.pi * min(1.0, x * 1.6)) if x < 0.625 else 1.0)  # up fast, hold

        def ratio_at(i: int) -> float:
            fi = smooth[min(i // h, len(smooth) - 1)]
            r = lift * float(np.clip((fi / med) ** k, 0.85, 1.25))
            r *= 2 ** (settings.punch_semitones * punch_env(i) / 12)
            edge = min(np.clip(i / ramp, 0, 1), np.clip((n - i) / ramp, 0, 1))
            return min(1 + (r - 1) * edge, MAX_RATIO)

        audio = psola(audio, ratio_at, sr)
    gain = np.full(n, 10 ** (settings.excited_gain_db / 20), dtype=np.float32)
    if span and settings.punch_gain_db:
        a, b = int(span[0] * sr), min(int(span[1] * sr), n)
        if b > a:
            env = np.sin(np.linspace(0, np.pi, b - a)) ** 0.5
            gain[a:b] *= (1 + (10 ** (settings.punch_gain_db / 20) - 1) * env).astype(np.float32)
    return limit(audio * gain, sr)


def limit(x, sr: int = SAMPLE_RATE, ceiling: float = 0.99):
    """Turn down only the few loud peaks above the ceiling, smoothly over ~10 ms.
    (The first version bent the whole line through a tanh curve whenever one
    peak went over, which adds distortion to every word, a harsh, robotic edge.)"""
    import numpy as np
    from scipy.ndimage import maximum_filter1d, uniform_filter1d
    x = np.asarray(x, dtype=np.float32)
    if len(x) == 0 or float(np.max(np.abs(x))) <= ceiling:
        return x
    size = max(1, int(0.01 * sr))
    env = maximum_filter1d(np.abs(x), size=2 * size + 1)
    g = np.minimum(1.0, ceiling / np.maximum(env, 1e-9))
    g = np.minimum(g, uniform_filter1d(g, size=size))  # smooth, never above the needed cut
    y = x * g
    peak = float(np.max(np.abs(y)))
    if peak > ceiling:
        y = y * (ceiling / peak)
    return y.astype(np.float32)


# ---------------------------------------------------------------------------
# Synthesis
# ---------------------------------------------------------------------------

@dataclass
class Settings:
    voice: str = DEFAULT_VOICE
    speed: float = DEFAULT_SPEED
    scene_pause: float = DEFAULT_SCENE_PAUSE
    hook_pause: float = DEFAULT_HOOK_PAUSE
    sentence_pause: float = DEFAULT_SENTENCE_PAUSE
    clause_pause: float = DEFAULT_CLAUSE_PAUSE
    beat_pause: float = DEFAULT_BEAT_PAUSE
    question_rise: float = DEFAULT_QUESTION_RISE
    wh_question_rise: float = DEFAULT_WH_QUESTION_RISE
    exclaim_lift: float = DEFAULT_EXCLAIM_LIFT
    exclaim_gain_db: float = DEFAULT_EXCLAIM_GAIN_DB
    excited: bool = True       # False: every line in the normal delivery
    excited_speed: float = DEFAULT_EXCITED_SPEED
    excited_lift: float = DEFAULT_EXCITED_LIFT
    excited_range: float = DEFAULT_EXCITED_RANGE
    excited_gain_db: float = DEFAULT_EXCITED_GAIN_DB
    punch_semitones: float = DEFAULT_PUNCH_SEMITONES
    punch_gain_db: float = DEFAULT_PUNCH_GAIN_DB
    presence_db: float = DEFAULT_PRESENCE_DB
    debuzz_db: float = DEFAULT_DEBUZZ_DB
    consonant_db: float = DEFAULT_CONSONANT_DB
    warmth_db: float = DEFAULT_WARMTH_DB
    lang: str = "en-us"
    engine: str = "kokoro"     # "elevenlabs" (CLI default, the main voice), "chatterbox" or "kokoro" (explicit only)
    extras: dict = field(default_factory=dict)


def ensure_models(download: bool) -> tuple[Path, Path]:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    for name, (url, sha) in MODEL_FILES.items():
        path = MODEL_DIR / name
        if path.exists():
            continue
        if not download:
            raise SystemExit(f"missing {path}. Run once with --download-models (about 350 MB from github.com).")
        print(f"downloading {name} ...", file=sys.stderr)
        tmp = path.with_suffix(path.suffix + ".part")
        with urllib.request.urlopen(url) as r, open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        if sha256(tmp) != sha:
            tmp.unlink()
            raise SystemExit(f"checksum mismatch for {name}; not using it")
        tmp.rename(path)
    return MODEL_DIR / "kokoro-v1.0.onnx", MODEL_DIR / "voices-v1.0.bin"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fade(samples, sr: int = SAMPLE_RATE, ms: float = 8.0):
    """Tiny fade in/out so scene joins never click."""
    import numpy as np
    n = min(int(sr * ms / 1000), len(samples) // 2)
    if n > 0:
        ramp = np.linspace(0.0, 1.0, n, dtype=samples.dtype)
        samples[:n] *= ramp
        samples[-n:] *= ramp[::-1]
    return samples


def presence(x, db: float, sr: int = SAMPLE_RATE, hz: float = PRESENCE_HZ, q: float = PRESENCE_Q):
    """Peaking EQ (RBJ cookbook biquad): lift `db` around `hz`, zero-phase."""
    import numpy as np
    from scipy.signal import sosfiltfilt
    x = np.asarray(x, dtype=np.float32)
    if db == 0 or len(x) < 16:
        return x
    a_ = 10 ** (db / 80)  # half the gain per pass: filtfilt runs the filter twice
    w0 = 2 * np.pi * hz / sr
    alpha = np.sin(w0) / (2 * q)
    b = [1 + alpha * a_, -2 * np.cos(w0), 1 - alpha * a_]
    a = [1 + alpha / a_, -2 * np.cos(w0), 1 - alpha / a_]
    sos = np.array([[b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0]]])
    return sosfiltfilt(sos, x).astype(np.float32)


def _shelf(kind: str, hz: float, db: float, sr: int, q: float = 0.7):
    """RBJ shelf biquad as one sos row (half gain: it runs forward and back)."""
    import numpy as np
    A = 10 ** (db / 80)
    w = 2 * np.pi * hz / sr
    c, al = np.cos(w), np.sin(w) / (2 * q)
    r = 2 * np.sqrt(A) * al
    if kind == "low":
        b = [A * ((A + 1) - (A - 1) * c + r), 2 * A * ((A - 1) - (A + 1) * c), A * ((A + 1) - (A - 1) * c - r)]
        a = [(A + 1) + (A - 1) * c + r, -2 * ((A - 1) + (A + 1) * c), (A + 1) + (A - 1) * c - r]
    else:
        b = [A * ((A + 1) + (A - 1) * c + r), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - r)]
        a = [(A + 1) - (A - 1) * c + r, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - r]
    return np.array([[b[0] / a[0], b[1] / a[0], b[2] / a[0], 1.0, a[1] / a[0], a[2] / a[0]]])


def voice_tone(x, settings: "Settings", sr: int = SAMPLE_RATE):
    """Less buzz, clearer consonants, a little warmth (see DEFAULT_DEBUZZ_DB).

    Per 43 ms frame (STFT), how vowel-like the sound is comes from its energy
    below 1 kHz against above 3.5 kHz. Vowel frames get their top end turned
    down; consonant frames (s, sh, t, d bursts) get a small 2.5-6 kHz lift."""
    import numpy as np
    from scipy.signal import stft, istft, sosfiltfilt
    from scipy.ndimage import uniform_filter1d
    x = np.asarray(x, dtype=np.float64)
    n = len(x)
    debuzz, cons, warmth = settings.debuzz_db, settings.consonant_db, settings.warmth_db
    if n < 2048 or (debuzz == 0 and cons == 0 and warmth == 0):
        return x.astype(np.float32)
    nper = 1024
    f, _, Z = stft(x, sr, nperseg=nper, noverlap=nper * 3 // 4)
    P = np.abs(Z) ** 2
    low = P[(f >= 80) & (f < 1000)].sum(0)
    high = P[f >= 3500].sum(0)
    ratio = 10 * np.log10((low + 1e-12) / (high + 1e-12))
    vowel = uniform_filter1d(np.clip((ratio - 6) / 12, 0, 1), 3)        # 1: clear vowel
    loud = P.sum(0) > P.sum(0).max() * 1e-4
    consonant = uniform_filter1d(np.clip((6 - ratio) / 12, 0, 1) * loud, 3)  # 1: clear s/sh/burst
    top = np.clip((f - 3500) / 2500, 0, 1)[:, None]
    band = (np.clip((f - 2000) / 500, 0, 1) * np.clip((7000 - f) / 1000, 0, 1))[:, None]
    gain_db = debuzz * top * vowel[None, :] + cons * band * consonant[None, :]
    _, y = istft(Z * 10 ** (gain_db / 20), sr, nperseg=nper, noverlap=nper * 3 // 4)
    y = y[:n] if len(y) >= n else np.pad(y, (0, n - len(y)))
    if warmth:
        y = sosfiltfilt(_shelf("low", 180.0, warmth, sr), y)
    return y.astype(np.float32)


def build_track(clips: list, settings: Settings, sr: int = SAMPLE_RATE, tone: bool = True):
    """Join scene clips with pauses; return the track and each scene's [start, end]."""
    import numpy as np
    parts, spans, t = [], [], 0.0
    for i, clip in enumerate(clips):
        if i > 0:
            gap = settings.hook_pause if i == 1 else settings.scene_pause
            parts.append(np.zeros(int(round(gap * sr)), dtype=np.float32))
            t += gap
        clip = np.asarray(clip, dtype=np.float32).copy()
        if tone:  # Kokoro-only EQ; Chatterbox is left as spoken
            clip = voice_tone(presence(clip, settings.presence_db, sr), settings, sr)
        clip = fade(clip, sr)
        start = t  # the hook starts at 0.0 s: no lead-in silence
        t += len(clip) / sr
        spans.append((round(start, 3), round(t, 3)))
        parts.append(clip)
    track = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    peak = float(np.max(np.abs(track))) if len(track) else 0.0
    if peak > 0:
        track = track * (0.89 / peak)  # about -1 dBFS peak
    return track.astype(np.float32), spans


# Kokoro under-articulates the very first sound it says: with nothing before it,
# the first consonant of a line comes out half there ("Take" loses its t burst,
# "Shares" its sh, measured 2026-12-15: the first 40 ms are 2-3x quieter than
# when something comes before). Mitch heard it as the start of every line being
# cut off. So each line is spoken after a full stop, as if mid-speech, and the
# audio before the line's first sound is cut away.
LEAD_IN = ". "
START_MARGIN = 0.015  # seconds kept before the first sound's timing, for its onset


def clean_start(audio, timings, sr: int = SAMPLE_RATE):
    """Cut the LEAD_IN off the front: keep from just before the first real
    sound, with a short fade in, and move every timing back to match."""
    import numpy as np
    first = next((k for k, t in enumerate(timings) if t.phoneme.strip() and t.phoneme not in SKIP), None)
    if first is None:
        return audio, list(timings)
    cut = max(0, int(round((timings[first].start - START_MARGIN) * sr)))
    out = np.asarray(audio[cut:], dtype=np.float32).copy()
    n = min(int(0.005 * sr), len(out))
    if n:
        out[:n] *= np.linspace(0.0, 1.0, n, dtype=np.float32)
    # stress marks just before the first sound belong to it: keep them
    keep = first
    while keep > 0 and timings[keep - 1].phoneme in "ˈˌ":
        keep -= 1
    shift = cut / sr
    moved = [type(t)(t.phoneme, max(0.0, t.start - shift), max(0.0, t.end - shift)) for t in timings[keep:]]
    return out, moved


_PIECE_RE = re.compile(r"(\.\.\.|…|[.!?]+|—)(?=\s|$)|—")
TAIL_FLOOR_DB = -45.0  # a piece ends where its voice falls this far below its loudest 10 ms
TAIL_KEEP = 0.04       # plus this much of the dying-away release
TAIL_FADE = 0.03


def split_pieces(text: str) -> list[tuple[str, str | None]]:
    """Cut a line into pieces at each full stop, ?, !, ellipsis and dash, with
    the pause kind that follows each piece ("sentence", "beat", None for the last)."""
    pieces, start = [], 0
    for m in _PIECE_RE.finditer(text):
        piece = text[start:m.end()].strip()
        if piece:
            kind = "beat" if m.group(0) in ("...", "…", "—") else "sentence"
            pieces.append([piece, kind])
        start = m.end()
    rest = text[start:].strip()
    if rest:
        pieces.append([rest, None])
    if pieces:
        pieces[-1][1] = None
    return [(p, k) for p, k in pieces]


def clean_end(audio, timings, sr: int = SAMPLE_RATE):
    """End a piece where its voice has died away: the last 10 ms stretch above
    TAIL_FLOOR_DB, plus TAIL_KEEP of release, then a short fade, so a sentence
    never stops dead and the pause after it is only the set pause. (The model's
    last phoneme timing runs past the sound, so it is not used for this.)"""
    import numpy as np
    from scipy.ndimage import uniform_filter1d
    audio = np.asarray(audio, dtype=np.float32)
    if len(audio) == 0:
        return audio, list(timings)
    win = max(1, int(0.01 * sr))
    level = np.sqrt(np.maximum(uniform_filter1d(audio.astype(np.float64) ** 2, size=win), 0.0))
    peak = float(level.max()) or 1.0
    loud = np.nonzero(level > peak * 10 ** (TAIL_FLOOR_DB / 20))[0]
    if len(loud) == 0:
        return audio, list(timings)
    e = min(len(audio), int(loud[-1] + TAIL_KEEP * sr))
    out = audio[:e].copy()
    n = min(int(TAIL_FADE * sr), len(out))
    if n:
        out[-n:] *= np.linspace(1.0, 0.0, n, dtype=np.float32)
    end = len(out) / sr
    return out, [type(t)(t.phoneme, min(t.start, end), min(t.end, end)) for t in timings]


def speak_line(kokoro, text: str, settings: "Settings", speed: float, excited: bool = False):
    """Speak one line sentence by sentence. Each sentence is said on its own,
    after a lead-in (clean_start) and with its natural release kept (clean_end),
    then the sentences are joined with the sentence or beat pause. Kokoro said a
    whole line in one breath and often ran straight through full stops, and the
    pauses cut into that running sound made the joins choppy (Mitch, 2026-12-15).
    Excited pieces get excite() first, as before; only the line's first number
    gets the punch. Returns (audio, timings) for the whole line."""
    import numpy as np
    want = {"sentence": settings.sentence_pause, "beat": settings.beat_pause}
    parts, timings, t0, punched = [], [], 0.0, False
    for piece, after in split_pieces(text):
        phonemes = " ".join(kokoro.tokenizer.phonemize(piece, settings.lang).split())
        if not phonemes.strip():
            continue
        audio, sr, tl = kokoro.create_timed(
            LEAD_IN + phonemes, voice=settings.voice, speed=speed, lang=settings.lang,
            is_phonemes=True, trim=False, sentence_pause=0.0, clause_pause=0.0)
        assert sr == SAMPLE_RATE
        audio, tl = clean_start(audio, tl)
        audio, tl = clean_end(audio, tl)
        if tl:
            if excited:
                words = WORD_RE.findall(piece)
                wt = timed_word_times(words, [kokoro.tokenizer.phonemize(w, settings.lang) for w in words], tl, 0.0)
                if wt and (punched or key_word_span(wt) is None):
                    wt = None  # no punch here: the line's number was earlier, or this piece has none
                punched = punched or wt is not None
                audio = excite(audio, wt, settings)
            audio = add_intonation(audio, piece, tl, settings)
            audio, tl = add_pauses(audio, tl, settings)
        timings += [type(t)(t.phoneme, t.start + t0, t.end + t0) for t in tl]
        parts.append(np.asarray(audio, dtype=np.float32))
        t0 += len(audio) / SAMPLE_RATE
        gap = want.get(after, 0.0) if after else 0.0
        if gap > 0:
            parts.append(np.zeros(int(round(gap * SAMPLE_RATE)), dtype=np.float32))
            if timings:
                timings.append(type(timings[-1])(" ", t0, t0 + gap))
            t0 += gap
    audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    return audio, timings


def synthesize(lines: list[str], settings: Settings, model_path: Path, voices_path: Path,
               deliveries: list[str] | None = None):
    """Speak each line; return [(audio, spoken words, each word's phonemes, timings)]."""
    from kokoro_onnx import Kokoro
    kokoro = Kokoro(str(model_path), str(voices_path))
    if settings.voice not in kokoro.get_voices():
        raise SystemExit(f"unknown voice {settings.voice!r}. Try: {', '.join(sorted(kokoro.get_voices()))}")
    deliveries = deliveries or ["normal"] * len(lines)
    out = []
    for line, delivery in zip(lines, deliveries):
        text = spoken(line)
        excited = settings.excited and delivery == "excited"
        speed = settings.speed * (settings.excited_speed if excited else 1.0)
        audio, timings = speak_line(kokoro, text, settings, speed, excited)
        words = WORD_RE.findall(text)
        word_phonemes = [kokoro.tokenizer.phonemize(w, settings.lang) for w in words]
        out.append((audio, words, word_phonemes, timings))
    return out


# Chatterbox time limits in seconds, model download included (see synthesize_chatterbox).
CHATTERBOX_SOFT_S = int(os.environ.get("CHATTERBOX_SOFT_S", "900"))
CHATTERBOX_BUDGET_S = int(os.environ.get("CHATTERBOX_BUDGET_S", "1800"))


# Directed delivery (Mitch, 2026-12-30: Nike sample "2" beat "as now"). The setup threw the drama away: one flat
# expressiveness for every sentence, and every sentence stretched onto one pace. Now each sentence is directed from its own
# words: the hook and numbers push harder, questions rise, the last sentence of a line drops and slows, long sentences
# break at a comma, and the pauses are real. Same voice, same word checks. SHORTS_NO_DIRECTED=1 returns to the old path.
DIRECT_COMMA_MIN_WORDS = 7   # a clause this long on each side of a comma becomes its own take


def directed_enabled() -> bool:
    return os.environ.get("SHORTS_NO_DIRECTED") != "1"


def direct_piece(piece: str, first_line: bool, last_in_line: bool) -> dict:
    """(exaggeration, cfg_weight, pitch semitones, pause after in s) for one spoken sentence, from its own words."""
    exag, cfg, st, pause = 0.55, 0.45, 0.0, 0.40
    has_number = bool(re.search(r"\d|percent|dollar", piece, re.I))
    if first_line:
        exag, cfg = 0.70, 0.35
    if has_number:
        exag, cfg, st = max(exag, 0.72), 0.30, -0.5
    if piece.rstrip().endswith("?"):
        exag, cfg, st, pause = max(exag, 0.65), 0.35, 0.0, 0.45
    if piece.rstrip().endswith("!"):
        exag = max(exag, 0.75)
    if piece.rstrip().endswith(","):
        pause = 0.25
    elif last_in_line:
        exag, cfg, st, pause = max(exag, 0.65), min(cfg, 0.30), min(st, -1.0), 0.55
    return {"exag": round(exag, 2), "cfg": round(cfg, 2), "pitch": st, "pause": pause}


def split_clauses(piece: str) -> list[str]:
    """Break a long sentence at one comma so each half is a take of its own (a real breath between)."""
    parts = piece.split(", ")
    if len(parts) < 2:
        return [piece]
    for i in range(1, len(parts)):
        head, tail = ", ".join(parts[:i]), ", ".join(parts[i:])
        if len(head.split()) >= DIRECT_COMMA_MIN_WORDS and len(tail.split()) >= DIRECT_COMMA_MIN_WORDS:
            return [head + ",", tail]
    return [piece]


def synthesize_chatterbox(lines: list[str], settings: Settings, download: bool = False):
    """Chatterbox engine: [(audio, words, word times relative to the line, info)] per line.
    Each sentence is spoken and checked (narrate_chatterbox.check_piece), spoken again on a fail.
    Time limit (2026-12-17, the W6_Live build died during a slow narration): after CHATTERBOX_SOFT_S each
    sentence gets one try (a fail is still marked unverified); past CHATTERBOX_BUDGET_S it raises TimeoutError,
    and narrate() falls back to Kokoro, so a slow runner can never eat the whole build."""
    import time
    import numpy as np
    import narrate_chatterbox as cb
    start, soft, budget = time.monotonic(), CHATTERBOX_SOFT_S, CHATTERBOX_BUDGET_S
    kokoro_files = ensure_models(download)
    ref = cb.make_reference(settings.voice, MODEL_DIR.parent / "chatterbox", kokoro_files)
    engine = cb.Engine(settings.voice, ref)

    directed = directed_enabled()

    def take(piece: str, first_seed: int = cb.SEED_BASE, direction: dict | None = None) -> dict:
        engine.params = (direction["exag"], direction["cfg"]) if direction else None
        spent = time.monotonic() - start
        if spent > budget:
            raise TimeoutError(f"Chatterbox took over {budget // 60} min")
        r = engine.speak_checked(piece, tries=cb.MAX_TRIES if spent < soft else 1, first_seed=first_seed)
        hw = r["heard_words"]
        audio, lead = cb.trim(r["audio"], first_start=hw[0]["start"] if hw else None,
                              last_end=hw[-1]["end"] if hw else None)  # Whisper's times are on the untrimmed audio
        # word times on the trimmed audio, so they can follow a stretch
        r["heard_words"] = [{**h, "start": h["start"] - lead, "end": h["end"] - lead} for h in hw]
        if direction and direction["pitch"]:
            audio = cb.pitch_shift(audio, direction["pitch"])
        r["audio"], r["rate"] = audio, cb.speech_rate(piece, audio)
        return r

    # 1. Speak every sentence (checked and re-rolled as before).
    pieces = []  # [line index, piece, pause after, take]
    tries_by_line = [0] * len(lines)
    directions = {}  # id(take) -> direction, for the pause after each piece
    for li, line in enumerate(lines):
        base = split_pieces(spoken(line))
        todo = []  # (text, pause kind after, forced pause in s or None)
        for piece, after in base:
            clauses = split_clauses(piece) if directed else [piece]
            for ci, c in enumerate(clauses):
                todo.append((c, after if ci == len(clauses) - 1 else "clause", ci == 0))
        for ti, (piece, after, _first) in enumerate(todo):
            d = direct_piece(piece, li == 0, ti == len(todo) - 1) if directed else None
            r = take(piece, direction=d)
            tries_by_line[li] += r["tries"]
            pieces.append([li, piece, after, r])
            if d:
                directions[id(r)] = d

    # 2. One steady pace (Mitch, 2026-12-28): a sentence far off the video's pace is spoken again, keeping the take
    #    nearest the pace that still passes every check; then every sentence is stretched onto the pace.
    target = None if directed else cb.pace_target(p[3]["rate"] for p in pieces)
    if target:
        for p in pieces:
            r = p[3]
            for extra in range(cb.PACE_REROLLS):
                if not r["rate"] or abs(r["rate"] / target - 1) < cb.PACE_REROLL or not r["ok"]:
                    break
                if time.monotonic() - start > soft:
                    break
                again = take(p[1], first_seed=cb.SEED_BASE + 50 + 10 * extra)
                tries_by_line[p[0]] += again["tries"]
                if again["ok"] and again["rate"] and abs(again["rate"] / target - 1) < abs(r["rate"] / target - 1):
                    r = again
            p[3] = r
        target = cb.pace_target(p[3]["rate"] for p in pieces)
    factors = [1.0 if directed else cb.pace_factor(p[3]["rate"], target) for p in pieces]
    measured = [f for f, p in zip(factors, pieces) if p[3]["rate"]]
    usual = float(np.median(measured)) if measured else 1.0  # short sentences follow the video's usual stretch

    # 3. Stretch, check the edges again and put each line together.
    out, per_line = [], {li: [] for li in range(len(lines))}
    for f, p in zip(factors, pieces):
        per_line[p[0]].append((f if p[3]["rate"] else usual, p))
    for li, line in enumerate(lines):
        text = spoken(line)
        parts, times, t0, bad, edge_fails, pace = [], [], 0.0, [], [], []
        for f, (_li, piece, after, r) in per_line[li]:
            if not r["ok"]:
                bad.append(f"{piece!r}: {r['why']}")
            audio = cb.stretch(r["audio"], f) if f != 1.0 else r["audio"]
            hw = [{**h, "start": h["start"] / f, "end": h["end"] / f} for h in r["heard_words"]]
            rate_after = cb.speech_rate(piece, audio)
            pace.append({"piece": piece, "rate": round(r["rate"], 2) if r["rate"] else None,
                         "stretch": round(f, 3), "rate_after": round(rate_after, 2) if rate_after else None})
            if rate_after and target and abs(rate_after / target - 1) > cb.PACE_WARN:
                bad.append(f"{piece!r}: pace {rate_after:.1f} syllables/s, video pace {target:.1f}")
            clipped = cb.edge_clipped(audio)  # Mitch, 2026-12-19: no sentence may start or end mid-sound
            if clipped:
                bad.append(f"{piece!r}: {clipped}")
                edge_fails.append(f"{piece!r}: {clipped}")
            words = WORD_RE.findall(piece)
            times += cb.piece_word_times(words, hw, 0.0, len(audio) / SAMPLE_RATE, t0, estimate_word_times)
            parts.append(audio)
            t0 += len(audio) / SAMPLE_RATE
            gap = {"sentence": settings.sentence_pause, "beat": settings.beat_pause}.get(after, 0.0) if after else 0.0
            if directed and after:  # the director's pause, never shorter than the script's own punctuation pause
                gap = max(gap, directions.get(id(r), {}).get("pause", 0.0)) if after != "clause" else directions.get(id(r), {}).get("pause", 0.25)
            if gap > 0:
                parts.append(np.zeros(int(round(gap * SAMPLE_RATE)), dtype=np.float32))
                t0 += gap
        audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
        out.append((audio, WORD_RE.findall(text), times,
                    {"tries": tries_by_line[li], "unverified": bad, "clipped": edge_fails,
                     "pace": {"video_syllables_per_s": round(target, 2) if target else None, "sentences": pace}}))
    all_clipped = [f for _a, _w, _t, i in out for f in i["clipped"]]
    # A changed or missing word OR number never ships (Mitch, 2026-12-20): job-0014's "155" heard as "55" only warned.
    # Failing here makes voice #1 hand over to Aiden (narrate.py --engine auto), written into narration.json.
    wrong = [f"{b}" for _a, _w, _t, i in out for b in i["unverified"]
             if "word differs" in b or "words differ" in b or "numbers differ" in b]
    if wrong:  # Mitch, 2026-12-20: "rock fell" for "stock fell" must never ship; each sentence was re-rolled first
        raise SystemExit("narration says a different word than the script after every re-roll: " + "; ".join(wrong))
    if all_clipped:  # fails the build (SystemExit is not caught by narrate()'s Kokoro fallback)
        raise SystemExit("narration has clipped sentence edges (a first or last word is cut): " + "; ".join(all_clipped))
    return out


def write_mp3(wav: Path, mp3: Path) -> bool:
    if not shutil.which("ffmpeg"):
        return False
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav),
                        "-codec:a", "libmp3lame", "-b:a", "192k", str(mp3)])
    return r.returncode == 0


def merge_sources(path: Path, entry: dict) -> None:
    data = []
    if path.exists():
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data = data.get("assets", [])
    data = [d for d in data if d.get("asset") != entry["asset"]]
    data.append(entry)
    path.write_text(json.dumps(data, indent=2) + "\n")


def _backup_voices(lines, settings, model_path, voices_path, deliveries, notes):
    """The backup voices in Mitch's order (BACKUP_VOICES): each is spoken, then heard by Whisper; the first whose every
    line has the script's words (a changed or missing word fails, as for Aiden) is used and written down in `notes`.
    All failing stops the step: no voice could make a clean take."""
    import narrate_chatterbox as cbx
    why_all = []
    checker = None
    for voice in BACKUP_VOICES:
        st = dataclasses.replace(settings, engine="kokoro", voice=voice)
        try:
            out = synthesize(lines, st, model_path, voices_path, deliveries)
            if checker is None:
                import narrate_elevenlabs as elv
                checker = elv.Checker()
            bad = []
            for line, (audio, _w, _p, _t) in zip(lines, out):
                ok, why = cbx.words_match(spoken(line), checker.listen(audio, SAMPLE_RATE))
                if not ok:
                    bad.append(f"{line!r}: {why}")
            if bad:
                raise ValueError("; ".join(bad[:2]))
        except Exception as e:
            why_all.append(f"{voice}: {type(e).__name__}: {str(e)[:160]}")
            notes.append(f"backup voice {voice} also failed ({type(e).__name__})")
            continue
        notes.append(f"VOICE BACKUP USED: {voice} (Kokoro), in Mitch's order after Aiden")
        return out, st
    first = os.environ.get("SHORTS_PRIOR_VOICE_FAILURE", "") or PRIOR_VOICE_FAILURE
    # the voice #1 reason leads (Mitch, 2026-12-31: two builds failed and nothing said why Gemini did not get through)
    raise SystemExit("no voice could make a clean take. " + (first[:400] + ". " if first else "") +
                     "Then Aiden, then " + "; ".join(why_all))


def narrate(script_path: Path, out_dir: Path, settings: Settings, download: bool = False) -> dict:
    import soundfile as sf

    script = json.loads(script_path.read_text())
    lines = scene_lines(script)
    model_path, voices_path = ensure_models(download)
    deliveries = scene_deliveries(script, lines)
    notes, cb_info = [], None
    if PRIOR_VOICE_FAILURE:  # the #1 voice (Chatterbox) failed in main(); this is the next one
        notes.append("VOICE BACKUP USED: " + PRIOR_VOICE_FAILURE[:300])
    if os.environ.get("SHORTS_PRIOR_VOICE_FAILURE"):  # Gemini (#1) failed in the parent run; this process is the next voice
        notes.append("VOICE BACKUP USED: " + os.environ["SHORTS_PRIOR_VOICE_FAILURE"][:300])
    spoken_lines = None
    if settings.engine == "gemini":
        # Voice #1 (Mitch, 2026-12-30). Explicit failure, never a silent switch: main() runs the next voice and writes why.
        import narrate_gemini as gm
        try:
            gm_lines = gm.synthesize(lines, spoken, estimate_word_times, style=script.get("voice_style", "stocks"))
        except gm.GeminiFailed as e:
            (out_dir).mkdir(parents=True, exist_ok=True)
            (out_dir / ".gemini_failure").write_text(str(e)[:400])
            raise SystemExit(f"Gemini voice failed: {e}")
        spoken_lines = [(a, w, None, None) for a, w, _t, _i in gm_lines]
        cb_info = gm_lines
    if settings.engine == "elevenlabs":
        # Main voice (Mitch, 2026-12-20): ElevenLabs George at 1.08x (x1.05 video speed-up in the editor), 0.2 s between
        # lines. NEVER a silent switch to another voice: a missing or refused key, an outage or a word that stays wrong
        # stops the build (the dashboard shows it as a voice failure). Other voices only by an explicit --engine.
        import narrate_elevenlabs as elv
        try:
            el_lines = elv.synthesize([spoken(line) for line in lines], SAMPLE_RATE)
        except (elv.MissingKey, elv.VoiceRefused, elv.VoiceCheckFailed) as e:
            raise SystemExit(f"ElevenLabs George voice failed ({type(e).__name__}): {e}. No other voice was used.")
        spoken_lines = [(a, w, None, None) for a, w, _t, _i in el_lines]
        cb_info = el_lines
        settings = dataclasses.replace(settings, hook_pause=elv.SCENE_PAUSE, scene_pause=elv.SCENE_PAUSE, speed=elv.SPEED)
    if settings.engine == "qwen3":
        # Free candidate (Mitch, 2026-12-20): explicit --engine qwen3 only, never a fallback. A wrong word stops the step.
        import narrate_qwen3 as q3
        try:
            el_lines = q3.synthesize([spoken(line) for line in lines], SAMPLE_RATE, settings.voice)
            spoken_lines = [(a, w, None, None) for a, w, _t, _i in el_lines]
            cb_info = el_lines
            settings = dataclasses.replace(settings, hook_pause=q3.SCENE_PAUSE, scene_pause=q3.SCENE_PAUSE, speed=q3.SPEED)
        except Exception as e:
            # Mitch, 2026-12-20 ("lock those 3 voices in our order"): Aiden first, then the British male, then am_michael.
            # A backup is never silent: it is printed, written into narration.json (voice_backup, warnings) and shown
            # by the reviewer; only if all three fail does the step stop ("no voice could make a clean take").
            if os.environ.get("SHORTS_NO_VOICE_BACKUP") == "1":
                raise SystemExit(f"Qwen3 voice failed: {e}. No other voice was used.")
            notes.append(f"VOICE BACKUP USED: Aiden (Qwen3) failed ({type(e).__name__}: {str(e)[:200]})")
            print(f"warning: Aiden failed ({type(e).__name__}: {e}); trying the backup voices in order", file=sys.stderr)
            settings = dataclasses.replace(settings, engine="kokoro", voice=BACKUP_VOICES[0])
    if spoken_lines is None and settings.engine == "chatterbox":
        try:
            cb_lines = synthesize_chatterbox(lines, settings, download)
            spoken_lines = [(a, w, None, None) for a, w, _t, _i in cb_lines]
            cb_info = cb_lines
        except Exception as e:  # missing packages, no model download, out of memory: Kokoro still works
            # Mitch, 2026-12-20 (permanent, every workflow): never a silent voice change. Only the voices he chose
            # are ever used; if Chatterbox cannot run the build FAILS, loudly. The Kokoro fallback is an explicit
            # opt-in (SHORTS_ALLOW_KOKORO_FALLBACK=1, for local tests) and is never used by a build.
            if os.environ.get("SHORTS_ALLOW_KOKORO_FALLBACK") != "1":
                raise SystemExit(f"Chatterbox failed ({type(e).__name__}: {e}); no fallback voice is used, "
                                 "the narration step fails instead (Mitch's rule: only his chosen voices)")
            print(f"warning: Chatterbox failed ({type(e).__name__}: {e}); using Kokoro {DEFAULT_VOICE}", file=sys.stderr)
            notes.append(f"Chatterbox failed ({type(e).__name__}); fell back to Kokoro {DEFAULT_VOICE}")
            settings = dataclasses.replace(settings, engine="kokoro", voice=DEFAULT_VOICE)
    if spoken_lines is None and notes and any(n.startswith("VOICE BACKUP USED") for n in notes):
        spoken_lines, settings = _backup_voices(lines, settings, model_path, voices_path, deliveries, notes)
    if spoken_lines is None:
        spoken_lines = synthesize(lines, settings, model_path, voices_path, deliveries)
    track, spans = build_track([c[0] for c in spoken_lines], settings, tone=settings.engine == "kokoro")

    out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / "narration.wav"
    sf.write(wav, track, SAMPLE_RATE, subtype="PCM_16")
    mp3_ok = write_mp3(wav, out_dir / "narration.mp3")

    scenes, methods = [], set()
    for i, (line, (start, end), (_, words, word_phonemes, timings)) in enumerate(zip(lines, spans, spoken_lines)):
        if cb_info is not None:
            timed = [{**w, "start": round(w["start"] + start, 3), "end": round(w["end"] + start, 3)}
                     for w in cb_info[i][2]]
            methods.add("elevenlabs" if settings.engine == "elevenlabs" else "whisper")
        else:
            timed = timed_word_times(words, word_phonemes, timings, start) if timings else None
            methods.add("model" if timed else "estimate")
        scenes.append({"scene": i + 1, "text": line, "spoken": " ".join(words), "delivery": deliveries[i],
                       "start": start, "end": end,
                       "words": timed or estimate_word_times(" ".join(words), start, end)})
    method = methods.pop() if len(methods) == 1 else "mixed"

    duration = round(len(track) / SAMPLE_RATE, 3)
    result = {
        "duration": duration,
        "sample_rate": SAMPLE_RATE,
        "engine": settings.engine,
        "voice": settings.voice,
        "voice_backup": any(n.startswith("VOICE BACKUP USED") for n in notes),
        "voice_label": ("Gemini TTS, voice Charon" if settings.engine == "gemini" else
                        __import__("narrate_chatterbox").VOICES.get(settings.voice, "")
                        if settings.engine == "chatterbox" else
                        __import__("narrate_elevenlabs").VOICES.get(settings.voice, "")
                        if settings.engine == "elevenlabs" else
                        __import__("narrate_qwen3").VOICES.get(settings.voice, "")
                        if settings.engine == "qwen3" else "Kokoro voice (explicit backup)"),
        "speed": settings.speed,
        "pauses": {"sentence": settings.sentence_pause, "clause": settings.clause_pause,
                   "beat": settings.beat_pause},
        "intonation": {"question_rise": settings.question_rise, "wh_question_rise": settings.wh_question_rise,
                       "exclaim_lift": settings.exclaim_lift, "exclaim_gain_db": settings.exclaim_gain_db},
        "excited": {"on": settings.excited, "speed": settings.excited_speed, "lift": settings.excited_lift,
                    "range": settings.excited_range, "gain_db": settings.excited_gain_db,
                    "punch_semitones": settings.punch_semitones, "punch_gain_db": settings.punch_gain_db},
        "presence_db": settings.presence_db,
        "tone": {"debuzz_db": settings.debuzz_db, "consonant_db": settings.consonant_db,
                 "warmth_db": settings.warmth_db},
        "word_timing": method,
        "scenes": scenes,
        "files": {"wav": str(wav), "mp3": str(out_dir / "narration.mp3") if mp3_ok else None},
    }
    warnings = list(notes)
    if cb_info is not None and settings.engine in ("gemini", "chatterbox", "elevenlabs", "qwen3"):
        for i, (_a, _w, _t, info) in enumerate(cb_info):
            result["scenes"][i]["checks"] = info
            warnings += [f"scene {i + 1} not verified after {info['tries']} tries: {b}" for b in info["unverified"]]
    if not MIN_SECONDS <= duration <= MAX_SECONDS:
        warnings.append(f"narration is {duration:.1f} s; videos must be {MIN_SECONDS:.0f}-{MAX_SECONDS:.0f} s")
    result["warnings"] = warnings
    (out_dir / "narration.json").write_text(json.dumps(result, indent=2) + "\n")
    note = dict(LICENSE_NOTE)
    if settings.engine == "elevenlabs":
        note.update({"tool": "ElevenLabs text to speech, premade library voice George (not a real person's clone)",
                     "source": "https://elevenlabs.io", "voice_id": __import__("narrate_elevenlabs").VOICE_ID,
                     "license": "ElevenLabs terms for the account's plan"})
    elif settings.engine == "gemini":
        note.update({"tool": "Gemini text to speech (Google), prebuilt voice Charon (not a real person's clone)",
                     "source": "https://ai.google.dev/gemini-api/docs/speech-generation",
                     "license": "Gemini API terms (free tier); generated audio"})
    elif settings.engine == "qwen3":
        note.update({"tool": "Qwen3-TTS 1.7B CustomVoice (built-in speaker, not a clone)",
                     "source": "https://github.com/QwenLM/Qwen3-TTS", "license": "Apache-2.0 (code and weights)"})
    elif settings.engine == "chatterbox":
        note.update({"tool": "Chatterbox TTS (Resemble AI) with a Kokoro-made reference voice",
                     "source": "https://github.com/resemble-ai/chatterbox",
                     "license": "MIT (Chatterbox code and weights); reference voice from Kokoro-82M, Apache-2.0"})
    merge_sources(out_dir / "sources.json", {**note, "file": "narration.wav", "voice": settings.voice,
                                             "engine": settings.engine})
    return result


PRIOR_VOICE_FAILURE = ""  # set by _chatterbox_first when voice #1 could not run


def argv_for_child(a, script_path: Path, out_dir: Path) -> list[str]:
    """The narrate.py arguments for the Chatterbox run (same script and output folder, the rest stays default)."""
    return [str(script_path), "--out", str(out_dir), "--engine", "chatterbox", "--voice", "default"]


def _gemini_first(a, script_path: Path, out_dir: Path) -> int:
    """Voice #1 (Mitch, 2026-12-30): Gemini TTS, run as a child so a failure (no key, quota, outage, a noisy or wrong take) leaves
    nothing behind and the next voice (Chatterbox, then Aiden...) runs with the reason, which narration.json then shows as
    "VOICE BACKUP USED". SHORTS_NO_GEMINI=1 skips it."""
    import subprocess
    global PRIOR_VOICE_FAILURE
    if os.environ.get("SHORTS_NO_GEMINI") == "1":
        return 1
    if not os.environ.get("GEMINI_API_KEY"):
        os.environ["SHORTS_PRIOR_VOICE_FAILURE"] = "Gemini (#1) has no key here (GEMINI_API_KEY), so the next voice was used"
        return 1
    flag = out_dir / ".gemini_failure"
    flag.unlink(missing_ok=True)
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(script_path), "--out", str(out_dir),
                        "--engine", "gemini"], check=False)
    if r.returncode == 0:
        return 0
    why = flag.read_text() if flag.exists() else f"exit {r.returncode}"
    flag.unlink(missing_ok=True)
    os.environ["SHORTS_PRIOR_VOICE_FAILURE"] = f"Gemini (#1) failed ({why}), so the next voice was used"
    print(f"warning: Gemini failed ({why}); trying Chatterbox", file=sys.stderr)
    return r.returncode


def _chatterbox_first(child_args: list[str]) -> int:
    """Voice #1 (Mitch, 2026-12-28): Chatterbox's own voice. It needs libraries that cannot live next to Qwen3's (a different
    transformers), so it runs in its own virtualenv named by SHORTS_CHATTERBOX_PYTHON (made by the setup action). Without it,
    or when it fails, returns non-zero and the caller goes on with Aiden; the fall-back is written into narration.json."""
    import subprocess
    global PRIOR_VOICE_FAILURE
    py = os.environ.get("SHORTS_CHATTERBOX_PYTHON", "")
    if not py or not Path(py).exists():
        PRIOR_VOICE_FAILURE = "Chatterbox (#1) is not installed here, so Aiden was used"
        print("warning: Chatterbox is not installed here; using Aiden", file=sys.stderr)
        return 1
    r = subprocess.run([py, str(Path(__file__).resolve())] + child_args, check=False)
    if r.returncode == 0:
        return 0
    PRIOR_VOICE_FAILURE = f"Chatterbox (#1) failed (exit {r.returncode}), so Aiden was used"
    print("warning: Chatterbox failed; using Aiden", file=sys.stderr)
    return r.returncode


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("script", nargs="?", help="scripts/<id>.json")
    p.add_argument("--job", help="job id; reads scripts/<id>.json and writes assets/<id>/")
    p.add_argument("--out", help="output folder (default assets/<id>/)")
    p.add_argument("--engine", choices=["auto", "gemini", "elevenlabs", "chatterbox", "kokoro", "qwen3"], default="auto",
                   help="voice engine (default auto = Mitch's order: 1 Gemini (Charon, free tier, needs GEMINI_API_KEY), 2 "
                        "Chatterbox's own voice, 3 Aiden (qwen3), 4 Kokoro bm_george, 5 Kokoro am_michael, all word-checked, "
                        "a fall-back is always written down; "
                        "elevenlabs only when asked)")
    p.add_argument("--voice", default=None,
                   help="chatterbox: af_heart or bm_george (default alternates by day, the A/B test); "
                        f"kokoro: any Kokoro voice (default {DEFAULT_VOICE})")
    p.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    p.add_argument("--scene-pause", type=float, default=DEFAULT_SCENE_PAUSE)
    p.add_argument("--hook-pause", type=float, default=DEFAULT_HOOK_PAUSE)
    p.add_argument("--sentence-pause", type=float, default=DEFAULT_SENTENCE_PAUSE)
    p.add_argument("--clause-pause", type=float, default=DEFAULT_CLAUSE_PAUSE,
                   help="pause at a comma, semicolon or colon")
    p.add_argument("--beat-pause", type=float, default=DEFAULT_BEAT_PAUSE,
                   help="pause at an ellipsis or em-dash (dramatic beat)")
    p.add_argument("--question-rise", type=float, default=DEFAULT_QUESTION_RISE,
                   help="semitones a yes/no question rises at the end (0 = off)")
    p.add_argument("--wh-question-rise", type=float, default=DEFAULT_WH_QUESTION_RISE,
                   help="semitones a why/what/how question rises at the end (0 = off)")
    p.add_argument("--exclaim-lift", type=float, default=DEFAULT_EXCLAIM_LIFT,
                   help="semitones an exclamation is raised (0 = off)")
    p.add_argument("--exclaim-gain-db", type=float, default=DEFAULT_EXCLAIM_GAIN_DB)
    p.add_argument("--no-excited", action="store_true",
                   help="speak the hook and shocking lines in the normal delivery")
    p.add_argument("--excited-speed", type=float, default=DEFAULT_EXCITED_SPEED)
    p.add_argument("--excited-lift", type=float, default=DEFAULT_EXCITED_LIFT)
    p.add_argument("--excited-range", type=float, default=DEFAULT_EXCITED_RANGE)
    p.add_argument("--excited-gain-db", type=float, default=DEFAULT_EXCITED_GAIN_DB)
    p.add_argument("--punch-semitones", type=float, default=DEFAULT_PUNCH_SEMITONES)
    p.add_argument("--punch-gain-db", type=float, default=DEFAULT_PUNCH_GAIN_DB)
    p.add_argument("--presence-db", type=float, default=DEFAULT_PRESENCE_DB,
                   help="lift around 4 kHz for clearer consonants (0 = off)")
    p.add_argument("--debuzz-db", type=float, default=DEFAULT_DEBUZZ_DB,
                   help="turn down vowels' top end by this many dB (0 = off)")
    p.add_argument("--consonant-db", type=float, default=DEFAULT_CONSONANT_DB)
    p.add_argument("--warmth-db", type=float, default=DEFAULT_WARMTH_DB)
    p.add_argument("--download-models", action="store_true",
                   help="fetch the Kokoro model files into models/kokoro/ if missing")
    a = p.parse_args(argv)

    if a.job:
        script_path = REPO / "scripts" / f"{a.job}.json"
        out_dir = Path(a.out) if a.out else REPO / "assets" / a.job
    elif a.script:
        script_path = Path(a.script)
        out_dir = Path(a.out) if a.out else REPO / "assets" / script_path.stem
    elif a.download_models:  # only fetch the model files (used by the daily run's setup)
        model, voices = ensure_models(True)
        print(f"models ready: {model} and {voices}")
        return 0
    else:
        p.error("give a script path or --job (or only --download-models)")
    if not script_path.exists():
        print(f"error: {script_path} not found", file=sys.stderr)
        return 1
    if a.engine == "auto":
        if a.voice:
            p.error("--voice goes with an explicit --engine; auto uses Mitch's order")
        if _gemini_first(a, script_path, out_dir) == 0:
            return 0
        code = _chatterbox_first(argv_for_child(a, script_path, out_dir))
        if code == 0:
            return 0
        a.engine = "qwen3"
    if a.engine == "elevenlabs":
        import narrate_elevenlabs as elv
        voice = a.voice or elv.VOICE
        if voice not in elv.VOICES:
            p.error(f"elevenlabs voice must be one of {', '.join(elv.VOICES)}")
    elif a.engine == "qwen3":
        import narrate_qwen3 as q3
        voice = a.voice or "aiden"
        if voice not in q3.VOICES:
            p.error(f"qwen3 voice must be one of {', '.join(q3.VOICES)}")
    elif a.engine == "gemini":
        voice = a.voice or "charon"
    elif a.engine == "chatterbox":
        import narrate_chatterbox as cbx
        voice = a.voice or cbx.voice_for_day()
        if voice not in cbx.VOICES:
            p.error(f"chatterbox voice must be one of {', '.join(cbx.VOICES)}")
    else:
        voice = a.voice or DEFAULT_VOICE
    settings = Settings(engine=a.engine, voice=voice, speed=a.speed, scene_pause=a.scene_pause, hook_pause=a.hook_pause,
                        sentence_pause=a.sentence_pause, clause_pause=a.clause_pause,
                        beat_pause=a.beat_pause, question_rise=a.question_rise,
                        wh_question_rise=a.wh_question_rise, exclaim_lift=a.exclaim_lift,
                        exclaim_gain_db=a.exclaim_gain_db, excited=not a.no_excited,
                        excited_speed=a.excited_speed, excited_lift=a.excited_lift,
                        excited_range=a.excited_range, excited_gain_db=a.excited_gain_db,
                        punch_semitones=a.punch_semitones, punch_gain_db=a.punch_gain_db,
                        presence_db=a.presence_db, debuzz_db=a.debuzz_db,
                        consonant_db=a.consonant_db, warmth_db=a.warmth_db)
    result = narrate(script_path, out_dir, settings, a.download_models)
    print(f"{result['files']['wav']}: {result['duration']:.1f} s, voice {result['voice']}, "
          f"word timing {result['word_timing']}")
    for w in result["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
