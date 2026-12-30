"""Sample only (Mitch, 2026-12-30): the same Nike lines with Chatterbox's default voice, once written as the pipeline writes
them and once written and directed for speech. Not used by any build. Run inside the Chatterbox venv:
  python tools/voice_directed_sample.py OUT_DIR
Writes OUT_DIR/A-as-now.wav (the real narrate.py path) and OUT_DIR/B-directed.wav (per-sentence expressiveness, slower and
deeper on the dramatic line, real pauses, no pace flattening). The caller speeds both to 1.13x like the finished video."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "pipeline"))
import narrate_chatterbox as cb  # noqa: E402

SR = cb.SAMPLE_RATE
NOW = ["Nike admitted it's losing customers. The stock fell 6.65%.",
       "It's the sneaker brand everyone knows, so this one stings. Nike's finance chief told staff, and rivals are winning.",
       "The shares slid from 34.01 to 31.75 dollars.",
       "Sales fell 11% last quarter, and rivals picked up 5 billion dollars of business."]
# (text, exaggeration, cfg_weight, pitch semitones, pause after in s): the same facts, written for the ear.
DIRECTED = [
    ("Nike admitted it's losing customers.", 0.70, 0.40, 0.0, 0.30),
    ("The stock fell 6.65%.", 0.75, 0.35, 0.0, 0.55),
    ("It's the sneaker brand everyone knows,", 0.50, 0.50, 0.0, 0.35),
    ("so this one stings.", 0.65, 0.30, -0.5, 0.45),
    ("Nike's finance chief told staff, and rivals are winning.", 0.55, 0.45, 0.0, 0.45),
    ("The shares slid.", 0.70, 0.30, -1.0, 0.55),
    ("From 34 dollars and 1 cent, down to 31 dollars and 75 cents.", 0.75, 0.25, -1.0, 0.65),
    ("Sales fell 11% last quarter, and rivals picked up 5 billion dollars of business.", 0.55, 0.45, 0.0, 0.0),
]


HORROR_NOW = ["The ringing in your ears stops. Now you can hear something breathing. It is inside the wall behind your head. "
              "You reach for your phone and the screen lights up on its own. There are three words on it, typed from your own number. "
              "Do not turn around."]
HORROR_DIRECTED = [
    ("The ringing in your ears stops.", 0.60, 0.30, -0.5, 0.80),
    ("And now,", 0.55, 0.30, -0.5, 0.30),
    ("you can hear something breathing.", 0.70, 0.25, -1.0, 0.90),
    ("It's not in the room.", 0.60, 0.30, -1.0, 0.55),
    ("It's inside the wall,", 0.65, 0.25, -1.0, 0.35),
    ("right behind your head.", 0.75, 0.20, -1.5, 0.95),
    ("You reach for your phone,", 0.55, 0.40, -0.5, 0.30),
    ("and the screen lights up on its own.", 0.65, 0.30, -0.5, 0.70),
    ("Three words.", 0.70, 0.25, -1.0, 0.55),
    ("Typed from your own number.", 0.75, 0.25, -1.0, 0.95),
    ("Do not turn around.", 0.85, 0.15, -2.0, 0.0),
]


def pitch(audio, st):
    if not st:
        return audio
    f = 2 ** (st / 12)
    src, dst = Path("/tmp/_p_in.wav"), Path("/tmp/_p_out.wav")
    sf.write(src, audio, SR)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af",
                    f"asetrate={int(SR * f)},aresample={SR},atempo={1 / f:.5f}", str(dst)], check=True)
    return sf.read(dst, dtype="float32")[0]


SETS = {"nike": (NOW, DIRECTED), "horror": (HORROR_NOW, HORROR_DIRECTED)}


def main(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    eng = cb.Engine("default", None)
    for name, (now, directed) in SETS.items():
        one_set(out, name, now, directed, eng)


def one_set(out: Path, name: str, now: list, directed: list, eng) -> None:
    script = out / f"{name}-now.json"
    script.write_text(json.dumps({"scenes": [{"voiceover": t, "delivery": "excited" if (i == 0 and name == "nike") else None}
                                             for i, t in enumerate(now)]}))
    subprocess.run([sys.executable, str(REPO / "pipeline/narrate.py"), str(script), "--engine", "chatterbox",
                    "--voice", "default", "--out", str(out / f"{name}-now")], check=True)
    sf.write(out / f"{name}-A-as-now.wav", sf.read(out / f"{name}-now" / "narration.wav", dtype="float32")[0], SR)
    parts = []
    eng.params = None
    for text, exag, cfg, st, pause in directed:
        eng.params = (exag, cfg)
        r = eng.speak_checked(text)
        hw = r["heard_words"]
        a, _ = cb.trim(r["audio"], first_start=hw[0]["start"] if hw else None, last_end=hw[-1]["end"] if hw else None)
        parts += [pitch(a, st), np.zeros(int(SR * pause), dtype=np.float32)]
        print(f"{text!r}: {r['tries']} tries, ok={r['ok']}", flush=True)
    eng.params = None
    sf.write(out / f"{name}-B-directed.wav", np.concatenate(parts), SR)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
