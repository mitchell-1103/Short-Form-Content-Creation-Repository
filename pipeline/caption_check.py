"""Check the caption timing against the real audio with faster-whisper (MIT).

Kokoro gives exact word timings (narration.json), so Whisper is not used to
make captions. It is a second opinion: it listens to narration.wav, lines its
words up with the caption words and reports words it did not hear and words
whose caption time is off by more than a tolerance.

    python pipeline/caption_check.py --job job-0001 [--model tiny.en] [--tolerance 0.35]

Prints a report and exits 0 (all fine) or 1 (problems). Advisory only: the
reviewer reads it, it never blocks a render. Needs huggingface.co the first
time (model download, about 75 MB for tiny.en).
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def norm(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", word.lower())


def heard_words(wav: Path, model_size: str = "tiny.en") -> list[dict]:
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(wav), word_timestamps=True, language="en", vad_filter=False,
                                   condition_on_previous_text=False)
    out = []
    for seg in segments:
        for w in seg.words or []:
            if norm(w.word):
                out.append({"word": w.word.strip(), "start": float(w.start), "end": float(w.end)})
    return out


def plain(words: list[dict]) -> list[dict]:
    """Only ordinary words (letters and apostrophes). Numbers, prices and hyphenated names are written
    differently by Whisper ("3.79", "Take-2") than in the script, so they would only add false misses."""
    return [w for w in words if re.fullmatch(r"[A-Za-z']+[.,!?;:]*", w["word"].strip())]


def compare(expected: list[dict], heard: list[dict], tolerance: float = 0.35) -> dict:
    """Line the caption words up with the heard words and measure the timing gap."""
    expected, heard = plain(expected), plain(heard)
    a = [norm(w["word"]) for w in expected]
    b = [norm(w["word"]) for w in heard]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    offsets, late = [], []
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            e, h = expected[blk.a + k], heard[blk.b + k]
            off = h["start"] - e["start"]
            offsets.append(off)
            if abs(off) > tolerance:
                late.append({"word": e["word"], "caption_start": round(e["start"], 2),
                             "heard_start": round(h["start"], 2), "offset": round(off, 2)})
    matched = len(offsets)
    missing = [expected[i]["word"] for i in range(len(expected))
               if i not in {blk.a + k for blk in sm.get_matching_blocks() for k in range(blk.size)}]
    return {"words": len(expected), "matched": matched,
            "match_rate": round(matched / len(expected), 3) if expected else 1.0,
            "median_offset_s": round(statistics.median(offsets), 3) if offsets else None,
            "off_by_more_than_tolerance": late, "not_heard": missing}


def verdict(r: dict) -> list[str]:
    problems = []
    if r["match_rate"] < 0.85:
        problems.append(f"Whisper matched only {r['match_rate']:.0%} of the caption words")
    if r["off_by_more_than_tolerance"]:
        problems.append(f"{len(r['off_by_more_than_tolerance'])} caption words are off by more than the tolerance")
    return problems


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--job", required=True)
    p.add_argument("--model", default="tiny.en")
    p.add_argument("--tolerance", type=float, default=0.35, help="seconds")
    p.add_argument("--root", type=Path, default=REPO)
    a = p.parse_args(argv)
    nar = json.loads((a.root / "assets" / a.job / "narration.json").read_text())
    wav = Path(nar.get("files", {}).get("wav") or a.root / "assets" / a.job / "narration.wav")
    expected = [w for s in nar["scenes"] for w in s["words"]]
    report = compare(expected, heard_words(wav, a.model), a.tolerance)
    report["problems"] = verdict(report)
    out = a.root / "output" / f"{a.job}.captioncheck.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "off_by_more_than_tolerance"}, indent=2))
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
