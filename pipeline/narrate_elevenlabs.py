"""ElevenLabs voice engine for narrate.py: the channel's locked voice since 2026-12-19.

Mitch compared the Micron Short with the old Chatterbox voice and with the affiliate channel's voice and
picked George: "lock it in for good forever, only rare exceptions use other" (2026-12-19).
George is an ElevenLabs premade library voice (JBFqnCBsd6RMkjVDRZzb), never a clone of a real person.
Each line is spoken on its own, sped up to 1.08x (the editor then plays the whole video 5% faster) with ffmpeg atempo (pitch kept), and narrate.py joins the
lines with 0.2 s between them. Word times come from ElevenLabs' character timestamps.

Needs ELEVENLABS_API_KEY (environment or .env; a key with Text to Speech access is enough). Never printed.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

VOICE = "george"
VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"
VOICES = {VOICE: "ElevenLabs George (premade library voice), 1.08x (about 1.13x after the video speed-up)"}
MODELS = ["eleven_v4", "eleven_multilingual_v2"]
SPEED = 1.08          # Mitch, 2026-12-18: slightly faster, same pitch. His "5% faster" (2026-12-19) is the editor's
                      # final_speed (templates/brand.json, 1.05) on the whole video, so viewers hear about 1.13x.
SCENE_PAUSE = 0.2     # seconds between lines, the hook included
API = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps?output_format=mp3_44100_128"
REPO = Path(__file__).resolve().parent.parent


class MissingKey(RuntimeError):
    pass


def api_key() -> str:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    env = REPO / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("ELEVENLABS_API_KEY="):
                key = line.split("=", 1)[1].strip()
    if not key:
        raise MissingKey("ELEVENLABS_API_KEY is not set: add it as a GitHub secret of this repo "
                         "(Settings > Secrets and variables > Actions), the same key as the affiliate repo's")
    return key


def tts(text: str, key: str, tries: int = 3) -> tuple[bytes, dict, str]:
    last = None
    for attempt in range(tries):
        for model in MODELS:
            req = urllib.request.Request(API.format(voice=VOICE_ID), method="POST",
                                         data=json.dumps({"text": text, "model_id": model}).encode(),
                                         headers={"xi-api-key": key, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    d = json.loads(r.read())
                return base64.b64decode(d["audio_base64"]), d.get("alignment") or {}, model
            except urllib.error.HTTPError as e:
                last = f"{model}: HTTP {e.code} {e.read()[:200].decode(errors='replace')}"
                if e.code in (401, 403) and "model" not in last.lower():
                    raise RuntimeError(f"ElevenLabs refused the key ({last})")
            except (urllib.error.URLError, TimeoutError) as e:
                last = f"{model}: {e}"
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"ElevenLabs failed ({last})")


def word_times(text: str, al: dict, dur: float) -> list[dict]:
    """Word start/end in seconds after the speed-up, relative to the line. Even spread if the alignment
    text does not match the words sent."""
    words, cur = [], None
    for c, s, e in zip(al.get("characters") or [], al.get("character_start_times_seconds") or [],
                       al.get("character_end_times_seconds") or []):
        if c.isspace():
            if cur:
                words.append(cur)
            cur = None
        elif cur is None:
            cur = {"word": c, "start": s, "end": e}
        else:
            cur["word"] += c
            cur["end"] = e
    if cur:
        words.append(cur)
    want = text.split()
    if [w["word"] for w in words] != want:
        step = dur / max(1, len(want))
        return [{"word": w, "start": round(i * step, 3), "end": round((i + 1) * step - 0.02, 3)} for i, w in enumerate(want)]
    fix_number_spans(words)
    return [{"word": w["word"], "start": round(min(dur, w["start"] / SPEED), 3), "end": round(min(dur, w["end"] / SPEED), 3)}
            for w in words]


def fix_number_spans(words: list[dict]) -> None:
    """ElevenLabs sometimes gives a number's digits almost no time and books the spoken number
    ("eight hundred sixty") on the next word. Then share the two words' time by their spoken length."""
    from narrate import word_weight
    for i in range(len(words) - 1):
        w, nxt = words[i], words[i + 1]
        digits = sum(c.isdigit() for c in w["word"])
        if digits and w["end"] - w["start"] < 0.12 * digits:
            a, b = word_weight(w["word"]), word_weight(nxt["word"])
            cut = w["start"] + (nxt["end"] - w["start"]) * a / (a + b)
            w["end"], nxt["start"] = round(cut - 0.02, 3), round(cut, 3)


def synthesize(spoken_lines: list[str], sample_rate: int) -> list[tuple]:
    """[(audio float32 at sample_rate, words, word times relative to the line, info)] per line."""
    import numpy as np
    import soundfile as sf

    key = api_key()
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, say in enumerate(spoken_lines):
            audio, al, model = tts(say, key)
            raw, wav = Path(tmp) / f"{i}.mp3", Path(tmp) / f"{i}.wav"
            raw.write_bytes(audio)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af", f"atempo={SPEED}",
                            "-ar", str(sample_rate), "-ac", "1", str(wav)], check=True)
            x, _ = sf.read(wav, dtype="float32")
            x = np.asarray(x, dtype=np.float32)
            dur = len(x) / sample_rate
            out.append((x, say.split(), word_times(say, al, dur), {"model": model}))
    return out
