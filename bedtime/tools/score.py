"""Our own original storybook score for a bedtime short, played on real recorded instruments (free, CC0).

python bedtime/tools/score.py <story>      -> bedtime/remotion/public/<story>/music.wav (48 kHz stereo)

The instruments come from Versilian Studios' VSCO 2 Community Edition and VCSL (both CC0 1.0, no credit needed), played through the
MIT-licensed sampler of Lemo-Opuscar (github.com/lemomo-ai/lemo-opuscar, core/audio/sampler.py). Set LEMO_OPUSCAR_HOME
to a clone of it (default ~/lemo-opuscar, or lemo-opuscar next to this repo); `sh tools/fetch.sh instruments vsco2ce` and `... vcsl` there download the samples once.

The music follows the story's beats, read from stories/<story>/music.json: each section has a mood and starts on a
word ("at": [sentence, "word"]), so the music changes exactly when the story turns, like the picture does.
Moods: storm (low strings, tremolo, harp in D minor, timpani on the hits), hush (the head fake: almost nothing),
rise (pizzicato climbing, strings swelling), curious (light pizzicato and glockenspiel for the explainer),
warm (harp and soft strings in F major for the ending). "hits" add a timpani or glockenspiel accent on a word.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

REPO = Path(__file__).resolve().parents[2]
LEMO = Path(os.environ.get("LEMO_OPUSCAR_HOME") or next(
    (p for p in (Path.home() / "lemo-opuscar", REPO.parent / "lemo-opuscar") if (p / "core").is_dir()), Path.home() / "lemo-opuscar"))
sys.path.insert(0, str(LEMO))
os.environ.setdefault("LEMO_FETCH", "0")
from core.audio import sampler as S  # noqa: E402
from core.audio.sfx import SR  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent))
from prep import at  # noqa: E402

BPM = 84
BEAT = 60 / BPM
BAR = 4 * BEAT
# chords as MIDI roots + quality
MINOR = [(50, "m"), (46, ""), (43, "m"), (45, "")]          # Dm Bb Gm A
MAJOR = [(53, ""), (48, ""), (50, "m"), (46, "")]           # F C Dm Bb
CURIOUS = [(53, ""), (50, "m"), (46, ""), (48, "")]         # F Dm Bb C


# Per-mood balance so the quiet, light sections are not lost next to the full storm strings.
GAIN = {"storm": 0.55, "hush": 1.0, "rise": 0.9, "curious": 1.9, "warm": 1.7}


def triad(root: int, q: str) -> list[int]:
    return [root, root + (3 if q == "m" else 4), root + 7]


def bars(a: float, b: float):
    t, i = a, 0
    while t < b - 0.05:
        yield t, min(BAR, b - t), i
        t += BAR
        i += 1


def section(mood: str, a: float, b: float) -> list:
    ev = []
    if mood == "storm":
        for t, d, i in bars(a, b):
            r, q = MINOR[i % 4]
            c = triad(r, q)
            ev += [(t, "contrabass", r - 12, d, .38, -.1), (t, "cellos", r, d, .5, -.25),
                   (t, "violins_trem", c[2] + 24, d, .32, .35), (t, "violas", c[1] + 12, d, .38, .15)]
            for k in range(8):
                n = [c[0], c[1], c[2], c[1] + 12][k % 4] + 12
                ev.append((t + k * BEAT / 2, "harp", n, BEAT, .42, -.4 + .1 * (k % 4)))
    elif mood == "hush":
        ev.append((a, "violins", 74, b - a, .22, .2))  # one thin held note: the world holds its breath
    elif mood == "rise":
        steps = int((b - a) / (BEAT / 2))
        for k in range(steps):
            n = 50 + [0, 2, 3, 5, 7, 9, 10, 12][k % 8] + 12 * (k // 8)
            ev.append((a + k * BEAT / 2, "violins_pizz", min(n + 12, 96), BEAT, .35 + .4 * k / max(1, steps), .3))
        ev += [(a, "cellos", 50, b - a, .45, -.25), (a + (b - a) / 2, "violins", 74, (b - a) / 2, .4, .3)]
    elif mood == "curious":
        for t, d, i in bars(a, b):
            r, q = CURIOUS[i % 4]
            c = triad(r, q)
            for k in range(4):
                ev.append((t + k * BEAT, "cellos_pizz", [r - 12, r - 5, r - 12, r - 5][k], BEAT, .5, -.25))
                ev.append((t + k * BEAT + BEAT / 2, "violins_pizz", c[k % 3] + 24, BEAT, .38, .3))
            ev.append((t, "glockenspiel", c[2] + 24, BEAT * 2, .28, .1))
            ev.append((t + 2.5 * BEAT, "glockenspiel", c[1] + 24, BEAT, .24, .1))
    elif mood == "warm":
        for t, d, i in bars(a, b):
            r, q = MAJOR[i % 4]
            c = triad(r, q)
            ev += [(t, "cellos", r - 12, d, .4, -.25), (t, "violas", c[1], d, .32, .1), (t, "violins", c[2] + 12, d, .3, .3)]
            for k in range(8):
                n = [c[0], c[1], c[2], c[1]][k % 4] + 24
                ev.append((t + k * BEAT / 2, "harp", n, BEAT * 2, .45, -.3))
    else:
        raise SystemExit(f"unknown mood {mood}")
    return ev


def main(name: str) -> None:
    story = REPO / "bedtime" / "stories" / name
    out = REPO / "bedtime" / "remotion" / "public" / name
    data = json.loads((out / "words.json").read_text())
    plan = json.loads((story / "music.json").read_text())
    dur = data["duration"]
    starts = [at(data, s["at"]) for s in plan["sections"]] + [dur]
    events = []
    for s, a, b in zip(plan["sections"], starts, starts[1:]):
        g = GAIN[s["mood"]] * s.get("gain", 1.0)
        events += [(*e, g) for e in section(s["mood"], a, b)]
    for h in plan.get("hits", []):
        t = at(data, h["at"])
        if h["kind"] == "timpani":
            events.append((t, "timpani", 38, 2.0, .7, 0))
        elif h["kind"] == "bell":
            events.append((t, "glockenspiel", 81, 1.5, .45, .1))
    S.seed(7)
    mix = S.render(events, dur=dur + 0.5)
    mix = S.room(mix, size=.55, mix=.22)
    fade = int(0.25 * SR)
    mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
    sf.write(out / "music.wav", mix.astype(np.float32), SR)
    used = sorted({e[1] for e in events})
    print(f"{name}: score {dur:.1f} s, {len(events)} notes, instruments {', '.join(used)} (VSCO 2 CE, CC0)")


if __name__ == "__main__":
    main(sys.argv[1])
