"""Check that a Short loops: the last voiceover line must run into the first one.

When a Short replays, the viewer hears the last line and the hook back to back.
The seam must read as one natural sentence:

    "...Nvidia hasn't confirmed it. So the real question is" + "Why did Nvidia just drop 3.56%?"

Bad seams this rejects (Mitch, 2026-12-15: the NVIDIA preview ended "...Why did" and
opened "Why did Nvidia...", so the loop said "why did, why did Nvidia"):
  1. the last line ends with the hook's own opening words (a repeated opening);
  2. the last line ends with a full stop, question or exclamation mark, so nothing runs
     into the hook (a hard stop is a clean end, not a loop);
  3. the last line does not end on a lead-in word or phrase (LEAD_INS) the hook can finish.

Run it on every draft (script_length.py runs it too, so the script-writer's required
length check fails on a bad loop), and on the final script before upload:

    python pipeline/loop_check.py --job job-0002
    python pipeline/loop_check.py scripts/job-0002.json

Exit 0: the loop reads. Exit 1: rejected (the message says what to fix). Exit 2: unreadable.
It cannot judge taste: the reviewer still reads the seam aloud ("seam reads: ...").
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import narrate  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

# Words or short phrases a last line may end on so that the hook finishes the sentence.
LEAD_INS = (
    "so", "and", "because", "but", "now", "then", "even though", "although", "while", "since", "after", "before", "which is why", "that's why", "and that's why",
    "the question is", "the real question is", "the big question is", "here's the question",
    "the question", "which brings us to", "that brings us to", "which brings us back to",
    "ask yourself", "so ask yourself", "and that's exactly why", "that's exactly why", "and here's the thing",
    "here's the thing", "which raises the question", "so the question is", "so the real question is",
    "and remember", "remember", "and the answer", "so here's what happened", "here's what happened",
    "and that's the story behind", "that's the story behind", "which is the reason",
)
STOP_END = re.compile(r"[.!?]['\")\]]*\s*$")


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9$%.']+", text.lower().replace("’", "'"))


def lines_of(script: dict) -> list[str]:
    return [l for l in narrate.scene_lines(script) if l.strip()]


def first_sentence(line: str) -> str:
    m = re.match(r"\s*(.+?[.!?])(\s|$)", line.strip())
    return m.group(1) if m else line.strip()


def check(lines: list[str]) -> tuple[list[str], str]:
    """Returns (errors, seam): the seam is the last line's tail plus the hook's first sentence."""
    if len(lines) < 2:
        return ["a loop needs at least two voiceover lines"], ""
    first, last = lines[0], lines[-1]
    hook_w, last_w = words(first), words(last)
    errors: list[str] = []
    tail = re.split(r"(?<=[.!?])\s+", last.strip())[-1]
    seam = f"...{tail} | {first_sentence(first)}"
    if not hook_w or not last_w:
        return ["empty first or last voiceover line"], seam
    # 1. repeated opening: the last words of the ending are the first words of the hook
    for n in range(min(4, len(hook_w), len(last_w)), 0, -1):
        if last_w[-n:] == hook_w[:n]:
            errors.append(f"loop: the last line ends with \"{' '.join(last_w[-n:])}\" and the hook opens with the "
                          "same words, so the loop repeats itself; end on a lead-in the hook can finish "
                          "(\"So the real question is\") without repeating the hook's opening words")
            break
    # 2. a hard stop leaves nothing running into the hook
    if STOP_END.search(last.strip()):
        errors.append("loop: the last line ends with a full stop, question or exclamation mark; end on a "
                      "lead-in with no final punctuation (\"... So the real question is\") so it runs into the hook")
    # 3. the ending must be a lead-in the hook can finish
    elif not errors:
        stripped = re.sub(r"[,:;—–…\-]+\s*$", "", last.strip())
        tail_w = words(stripped)
        if not any(tail_w[-len(p.split()):] == words(p) for p in LEAD_INS if len(tail_w) >= len(p.split())):
            errors.append("loop: the last line must end on a lead-in the hook can finish (for example "
                          "\"So\", \"Because\", \"And that's why\", \"So the real question is\"); it ends on "
                          f"\"{' '.join(tail_w[-3:])}\"")
    return errors, seam


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("script", nargs="?", help="script JSON (scripts/<id>.json)")
    p.add_argument("--job", help="job id; reads scripts/<id>.json")
    a = p.parse_args(argv)
    if a.job:
        path = REPO / "scripts" / f"{a.job}.json"
    elif a.script:
        path = Path(a.script)
    else:
        p.error("give a script path or --job")
    try:
        errors, seam = check(lines_of(json.loads(path.read_text())))
    except (OSError, ValueError) as e:
        print(f"error: {path}: {e}", file=sys.stderr)
        return 2
    print(f"seam reads: {seam}")
    for e in errors:
        print(f"REJECTED, {e}")
    if not errors:
        print("ok: the last line runs into the hook")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
