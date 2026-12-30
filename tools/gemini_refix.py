"""Fix the two Gemini samples Mitch heard (2026-12-30) without asking Gemini again (its free tier allows few requests a day).
Takes the RAW takes (branch gemini-diag, raw/*.wav), finds the script's first and last word with Whisper, and keeps only that
stretch (+ small margins, fades): the director's notes Gemini read aloud at the start and the loud scrape after the last word are gone.
Usage: gemini_refix.py RAW_DIR OUT_DIR -> OUT_DIR/<set>-fixed.wav, and a printed before/after level of the end."""
import re
import sys
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import narrate_gemini as gm  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402
from scipy.signal import resample_poly  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gemini_tts_sample as g  # noqa: E402

SR = gm.SAMPLE_RATE
wm = WhisperModel("base.en", device="cpu", compute_type="int8")
raw_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
for name, (_direction, text) in g.SETS.items():
    with wave.open(str(raw_dir / f"{name}-gemini.wav")) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    segs, _ = wm.transcribe(resample_poly(a, 2, 3).astype(np.float32), word_timestamps=True)
    heard = [{"word": x.word.strip(), "start": x.start, "end": x.end} for s in segs for x in (s.words or [])]
    (i0, i1), = gm.split_lines([text], heard)
    start = max(heard[i0]["start"] - gm.LEAD_KEEP, 0.0)
    end = min(heard[i1]["end"] + gm.TAIL_KEEP, len(a) / SR)
    seg = gm.fade(a[int(start * SR):int(end * SR)])
    print(f"{name}: raw {len(a) / SR:.1f} s -> kept {start:.2f}-{end:.2f} s ({len(seg) / SR:.1f} s); tail check: {gm.finished_tail_ok(seg)}; "
          f"peak before {np.abs(a[int(end * SR):]).max():.2f} (cut off), after {np.abs(seg).max():.2f}")
    print("   starts with:", " ".join(h["word"] for h in heard[i0:i0 + 6]), "| skipped lead-in words:", i0)
    sf.write(out / f"{name}-fixed.wav", seg, SR, subtype="PCM_16")
