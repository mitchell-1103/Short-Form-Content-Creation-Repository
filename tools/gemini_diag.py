"""Diagnosis (Mitch, 2026-12-30): where does the loud scraping at the end of the Gemini clips come from? Prints Whisper's words with
times and the level and noisiness of the last seconds of the RAW wav (before any speed-up or loudness step). Usage: gemini_diag.py DIR"""
import sys
import wave
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel
from scipy.signal import resample_poly

m = WhisperModel("base.en", device="cpu", compute_type="int8")
for name in ("nike", "horror"):
    with wave.open(str(Path(sys.argv[1]) / f"{name}-gemini.wav")) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    sr = 24000
    print(f"== {name}: {len(a) / sr:.2f} s raw, peak {np.abs(a).max():.2f}")
    segs, _ = m.transcribe(resample_poly(a, 2, 3).astype(np.float32), word_timestamps=True)
    words = [(x.word.strip(), x.start, x.end) for s in segs for x in (s.words or [])]
    print("words:", " ".join(f"{w}@{s:.2f}-{e:.2f}" for w, s, e in words))
    last_end = words[-1][2] if words else 0
    print(f"last word ends {last_end:.2f}; audio {len(a) / sr - last_end:.2f} s longer than the last word")
    n = len(a) // 2400
    for i in range(max(0, n - 60), n):
        s = a[i * 2400:(i + 1) * 2400]
        sp = np.abs(np.fft.rfft(s * np.hanning(len(s)))) + 1e-9
        fl = float(np.exp(np.mean(np.log(sp))) / np.mean(sp))
        hf = float(np.sum(sp[len(sp) // 2:] ** 2) / np.sum(sp ** 2))
        print(f"{i / 10:5.1f}s rms {20 * np.log10(np.sqrt(np.mean(s ** 2)) + 1e-9):6.1f} dB flat {fl:.2f} hf {hf:.2f} peak {np.abs(s).max():.2f}")
