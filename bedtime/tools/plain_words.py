"""bedtime/tools/plain_words.py <story>   (plain-language check, Mitch 2026-12-28, permanent)

Every word of a short must be easy for almost anyone: a 10-year-old, someone whose first language is not English, a
viewer with zero context. More people understand, so more people stay. This checks the script's narration:

  ERROR  a rare word: wordfreq's Zipf frequency under RARE (3.6, roughly "not in everyday talk"), e.g. mast, overboard,
         hissing, ironed. Fix it with an everyday word ("the pole that holds the sail", "into the sea"). A rare word the
         story truly needs may stay only if the script explains it in plain words and lists it in script.json "plain_ok".
  ERROR  a sentence over MAX_WORDS (18) words.
  warn   a long word (4+ syllables) or a sentence over 14 words: say it simpler if you can.

Idioms, figures of speech and words used in an unusual sense ("her" for a ship, "feeding the sea") cannot be found by
counting: the writer and the reviewer read every line as a stranger would (README rule 12).
Needs: pip install wordfreq
"""
import json
import re
import sys
from pathlib import Path

from wordfreq import zipf_frequency

RARE = 3.6
MAX_WORDS, LONG_SENTENCE = 18, 14
ROOT = Path(__file__).resolve().parents[1]


def syllables(word: str) -> int:
    w = word.lower().rstrip("e")
    return max(1, len(re.findall(r"[aeiouy]+", w)))


def frequency(word: str) -> float:
    """Zipf frequency of the word or its plain base form (axes -> axe, smooths -> smooth, thinner -> thin)."""
    forms = {word}
    for suf in ("s", "es", "ed", "d", "ing", "er", "est", "ly"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            stem = word[: -len(suf)]
            forms |= {stem, stem + "e"}
            if len(stem) > 3 and stem[-1] == stem[-2]:
                forms.add(stem[:-1])
    return max(zipf_frequency(f, "en") for f in forms)


def check(story: str) -> int:
    script = json.loads((ROOT / "stories" / story / "script.json").read_text())
    ok = {w.lower() for w in script.get("plain_ok", [])}
    errors = warns = 0
    for i, sc in enumerate(script["scenes"]):
        line = sc["voiceover"]
        words = re.findall(r"[A-Za-z']+", line)
        if len(words) > MAX_WORDS:
            print(f"ERROR line {i}: {len(words)} words, keep sentences to {MAX_WORDS} or fewer: {line}"); errors += 1
        elif len(words) > LONG_SENTENCE:
            print(f"warn  line {i}: {len(words)} words, shorter is easier: {line}"); warns += 1
        for w in words:
            base = w.lower().strip("'")
            base = re.sub(r"'s$", "", base)
            if base in ok or len(base) <= 2:
                continue
            z = frequency(base)
            if z < RARE:
                print(f"ERROR line {i}: rare word \"{w}\" (frequency {z:.2f} < {RARE}): use an everyday word"); errors += 1
            elif syllables(base) >= 4:
                print(f"warn  line {i}: long word \"{w}\""); warns += 1
    print(f"plain words: {errors} errors, {warns} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(check(sys.argv[1]))
