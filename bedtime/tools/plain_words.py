"""bedtime/tools/plain_words.py <story>   (plain-language check, Mitch 2026-12-28, permanent)

Every word of a short must be easy for almost anyone: a 10-year-old, someone whose first language is not English, a
viewer with zero context. More people understand, so more people stay. This checks the script's narration:

  FIND THE LINE (Mitch, 2026-12-28): plain, not dumbed down. Words everyone knows stay ("ripples", "storm", "barrel"):
  do not swap them for clumsier ones. If unsure, lean to the clearer word.
  ERROR  a very rare word: Zipf frequency under RARE (3.0), e.g. hissing, flattens.
  ERROR  a niche or insider term from NICHE (mast, overboard, first mate...), however common it is in books.
  warn   an uncommon word (Zipf RARE-CHECK, 3.0-3.6): decide by ear. Keep it if any 10-year-old knows it (ripples,
         cliffs); replace it if it belongs to one hobby or job (mast). Words that passed the human check go in
         script.json "plain_ok" so the warning goes away.
  ERROR  a sentence over MAX_WORDS (18) words.
  warn   a long word (4+ syllables) or a sentence over 14 words: say it simpler if you can.

CLEAR ON FIRST LISTEN (Mitch, 2026-12-28: "smiling with pink gums" used easy words, yet he had to stop and guess what it
meant). Easy words are not enough: the MEANING must land the moment the line is heard.
  ERROR  a line without "means" in script.json: one plain sentence saying what the viewer should understand. If the line
         does not say that by itself, rewrite the line (say "he can walk again", not a clue such as "pink gums").
  ERROR  a phrase from IDIOMS that says one thing and means another ("back on their feet" = healthy).

Other idioms, figures of speech and words used in an unusual sense ("her" for a ship, "feeding the sea") cannot be found by
counting: the writer and the reviewer read every line as a stranger would (README rule 12).
Needs: pip install wordfreq
"""
import json
import re
import sys
from pathlib import Path

from wordfreq import zipf_frequency

RARE, CHECK = 3.0, 3.6
# niche/insider words that frequency alone lets through: always say the everyday thing instead
NICHE = {"mast", "overboard", "starboard", "hull", "deckhand", "helm", "galley", "aft",
         "mate", "rigging", "keel", "bosun", "squall", "leeward", "windward"}
MAX_WORDS, LONG_SENTENCE = 18, 14
ROOT = Path(__file__).resolve().parents[1]


IDIOMS = ["back on their feet", "back on his feet", "back on her feet", "under the weather", "at sea about", "pink gums",
          "turns the tide", "on thin ice", "in the same boat", "a drop in the ocean", "bite the bullet", "falls on deaf ears",
          "keeps at bay", "out of the woods", "the last straw", "pays off", "pulls through", "on board with", "takes its toll"]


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
        if not sc.get("means", "").strip():
            print(f"ERROR line {i}: no \"means\" (what a stranger should understand at once): {line}"); errors += 1
        for idiom in IDIOMS:
            if idiom in line.lower():
                print(f"ERROR line {i}: \"{idiom}\" says one thing and means another: say what happened"); errors += 1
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
            if base in NICHE or (base.endswith("s") and base[:-1] in NICHE):
                print(f"ERROR line {i}: niche word \"{w}\": say the everyday thing"); errors += 1
            elif z < RARE:
                print(f"ERROR line {i}: rare word \"{w}\" (frequency {z:.2f} < {RARE}): use an everyday word"); errors += 1
            elif z < CHECK:
                print(f"warn  line {i}: uncommon word \"{w}\" ({z:.2f}): keep it only if any 10-year-old knows it"); warns += 1
            elif syllables(base) >= 4:
                print(f"warn  line {i}: long word \"{w}\""); warns += 1
    print(f"plain words: {errors} errors, {warns} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(check(sys.argv[1]))
