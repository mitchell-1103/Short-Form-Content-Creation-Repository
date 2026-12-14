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
import hashlib
import json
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

DEFAULT_VOICE = "am_fenrir"  # male voice Mitch picked (2026-12-14)
DEFAULT_SPEED = 1.2          # Shorts pacing: a little faster than audiobook speed
DEFAULT_SENTENCE_PAUSE = 0.12  # Kokoro's own default (0.25 s) sounds slow on Shorts
DEFAULT_CLAUSE_PAUSE = 0.05
DEFAULT_SCENE_PAUSE = 0.18   # seconds of silence between scenes
DEFAULT_HOOK_PAUSE = 0.30    # a beat after the hook lands
MIN_SECONDS, MAX_SECONDS = 25.0, 45.0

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


def _money(m: re.Match) -> str:
    sign, whole, cents, scale = m.group(1), m.group(2).replace(",", ""), m.group(3), m.group(4)
    prefix = "minus " if sign == "-" else ""
    if scale:
        word = SCALE.get(scale.lower(), scale.lower())
        num = whole + (f".{cents}" if cents else "")
        return f"{prefix}{num} {word} dollars"
    if cents and int(cents) != 0:
        cents = cents.ljust(2, "0")
        return f"{prefix}{whole} dollars and {int(cents)} cents"
    return f"{prefix}{whole} dollars"


def spoken(text: str) -> str:
    """Rewrite symbols and abbreviations so the voice reads them naturally."""
    t = text
    # $3.5B, $3.5 billion, $210.15, -$4
    t = re.sub(r"(-)?\$(\d[\d,]*)(?:\.(\d+))?(?:\s*(billion|million|trillion|thousand|[kmbtKMBT])\b)?",
               _money, t)
    # -9.4% / +3.2% / 9.4%
    t = re.sub(r"(?<![\w.])-(\d[\d.]*)\s*%", r"minus \1 percent", t)
    t = re.sub(r"(?<![\w.])\+(\d[\d.]*)\s*%", r"plus \1 percent", t)
    t = re.sub(r"(\d[\d.]*)\s*%", r"\1 percent", t)
    # Nov 19 -> November 19th ; December 10 -> December 10th
    def month_day(m: re.Match) -> str:
        month = MONTHS.get(m.group(1).lower().rstrip("."), m.group(1))
        return f"{month} {ordinal(int(m.group(2)))}"
    t = re.sub(r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?\s+(\d{1,2})\b(?!\s*(?:st|nd|rd|th|,\s*\d{4}))",
               month_day, t)
    t = re.sub(rf"\b({FULL_MONTHS})\s+(\d{{1,2}})\b(?!st|nd|rd|th)",
               lambda m: f"{m.group(1)} {ordinal(int(m.group(2)))}", t)
    t = t.replace("&", " and ")
    t = re.sub(r"\s*(—|–| - )\s*", ", ", t)  # dashes read better as a short pause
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
    lang: str = "en-us"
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


def build_track(clips: list, settings: Settings, sr: int = SAMPLE_RATE):
    """Join scene clips with pauses; return the track and each scene's [start, end]."""
    import numpy as np
    parts, spans, t = [], [], 0.0
    for i, clip in enumerate(clips):
        if i > 0:
            gap = settings.hook_pause if i == 1 else settings.scene_pause
            parts.append(np.zeros(int(round(gap * sr)), dtype=np.float32))
            t += gap
        clip = fade(np.asarray(clip, dtype=np.float32).copy(), sr)
        start = t  # the hook starts at 0.0 s: no lead-in silence
        t += len(clip) / sr
        spans.append((round(start, 3), round(t, 3)))
        parts.append(clip)
    track = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    peak = float(np.max(np.abs(track))) if len(track) else 0.0
    if peak > 0:
        track = track * (0.89 / peak)  # about -1 dBFS peak
    return track.astype(np.float32), spans


def synthesize(lines: list[str], settings: Settings, model_path: Path, voices_path: Path):
    """Speak each line; return [(audio, spoken words, each word's phonemes, timings)]."""
    from kokoro_onnx import Kokoro
    kokoro = Kokoro(str(model_path), str(voices_path))
    if settings.voice not in kokoro.get_voices():
        raise SystemExit(f"unknown voice {settings.voice!r}. Try: {', '.join(sorted(kokoro.get_voices()))}")
    out = []
    for line in lines:
        text = spoken(line)
        audio, sr, timings = kokoro.create_timed(
            text, voice=settings.voice, speed=settings.speed, lang=settings.lang,
            sentence_pause=settings.sentence_pause, clause_pause=settings.clause_pause)
        assert sr == SAMPLE_RATE
        words = WORD_RE.findall(text)
        word_phonemes = [kokoro.tokenizer.phonemize(w, settings.lang) for w in words]
        out.append((audio, words, word_phonemes, timings))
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


def narrate(script_path: Path, out_dir: Path, settings: Settings, download: bool = False) -> dict:
    import soundfile as sf

    script = json.loads(script_path.read_text())
    lines = scene_lines(script)
    model_path, voices_path = ensure_models(download)
    spoken_lines = synthesize(lines, settings, model_path, voices_path)
    track, spans = build_track([c[0] for c in spoken_lines], settings)

    out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / "narration.wav"
    sf.write(wav, track, SAMPLE_RATE, subtype="PCM_16")
    mp3_ok = write_mp3(wav, out_dir / "narration.mp3")

    scenes, methods = [], set()
    for i, (line, (start, end), (_, words, word_phonemes, timings)) in enumerate(zip(lines, spans, spoken_lines)):
        timed = timed_word_times(words, word_phonemes, timings, start) if timings else None
        methods.add("model" if timed else "estimate")
        scenes.append({"scene": i + 1, "text": line, "spoken": " ".join(words),
                       "start": start, "end": end,
                       "words": timed or estimate_word_times(" ".join(words), start, end)})
    method = methods.pop() if len(methods) == 1 else "mixed"

    duration = round(len(track) / SAMPLE_RATE, 3)
    result = {
        "duration": duration,
        "sample_rate": SAMPLE_RATE,
        "voice": settings.voice,
        "speed": settings.speed,
        "word_timing": method,
        "scenes": scenes,
        "files": {"wav": str(wav), "mp3": str(out_dir / "narration.mp3") if mp3_ok else None},
    }
    warnings = []
    if not MIN_SECONDS <= duration <= MAX_SECONDS:
        warnings.append(f"narration is {duration:.1f} s; videos must be {MIN_SECONDS:.0f}-{MAX_SECONDS:.0f} s")
    result["warnings"] = warnings
    (out_dir / "narration.json").write_text(json.dumps(result, indent=2) + "\n")
    merge_sources(out_dir / "sources.json", {**LICENSE_NOTE, "file": "narration.wav",
                                             "voice": settings.voice})
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("script", nargs="?", help="scripts/<id>.json")
    p.add_argument("--job", help="job id; reads scripts/<id>.json and writes assets/<id>/")
    p.add_argument("--out", help="output folder (default assets/<id>/)")
    p.add_argument("--voice", default=DEFAULT_VOICE, help=f"Kokoro voice (default {DEFAULT_VOICE})")
    p.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    p.add_argument("--scene-pause", type=float, default=DEFAULT_SCENE_PAUSE)
    p.add_argument("--hook-pause", type=float, default=DEFAULT_HOOK_PAUSE)
    p.add_argument("--sentence-pause", type=float, default=DEFAULT_SENTENCE_PAUSE)
    p.add_argument("--clause-pause", type=float, default=DEFAULT_CLAUSE_PAUSE)
    p.add_argument("--download-models", action="store_true",
                   help="fetch the Kokoro model files into models/kokoro/ if missing")
    a = p.parse_args(argv)

    if a.job:
        script_path = REPO / "scripts" / f"{a.job}.json"
        out_dir = Path(a.out) if a.out else REPO / "assets" / a.job
    elif a.script:
        script_path = Path(a.script)
        out_dir = Path(a.out) if a.out else REPO / "assets" / script_path.stem
    else:
        p.error("give a script path or --job")
    if not script_path.exists():
        print(f"error: {script_path} not found", file=sys.stderr)
        return 1
    settings = Settings(voice=a.voice, speed=a.speed, scene_pause=a.scene_pause, hook_pause=a.hook_pause,
                        sentence_pause=a.sentence_pause, clause_pause=a.clause_pause)
    result = narrate(script_path, out_dir, settings, a.download_models)
    print(f"{result['files']['wav']}: {result['duration']:.1f} s, voice {result['voice']}, "
          f"word timing {result['word_timing']}")
    for w in result["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
