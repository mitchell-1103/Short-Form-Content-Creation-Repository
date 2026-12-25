"""Prepare a bedtime short for the render: word times and the sound mix.

python bedtime/tools/prep.py <story>
Reads  bedtime/stories/<story>/script.json, narration/narration.json and narration.wav (from the Bedtime voice workflow),
       and bedtime/stories/<story>/sound.json (sound cues keyed to words).
Writes bedtime/remotion/public/<story>/words.json  (one entry per sentence: script words with the voice's word times)
       bedtime/remotion/public/<story>/mix.wav     (voice -16 LUFS, our own generated music bed -28.5 LUFS ducked under
                                                    the voice, code-made sound effects, master about -14 LUFS)
Everything in the mix is free: the Chatterbox voice (MIT), music made by pipeline/music.py's own generator, effects made here.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline"))
SR = 48000
TAIL = 0.35  # the video cuts dead this long after the last word (kit: 0.10-0.45 s)


def norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("\u2019", "'"))


def words_file(story: Path, out: Path) -> dict:
    script = json.loads((story / "script.json").read_text())
    nar = json.loads((story / "narration" / "narration.json").read_text())
    lines = []
    for sc, ns in zip(script["scenes"], nar["scenes"]):
        toks = sc["voiceover"].split()
        timed = ns["words"]
        if len(timed) == len(toks):
            words = [{"w": t, "start": w["start"], "end": w["end"]} for t, w in zip(toks, timed)]
        else:  # keep the voice's words (captions then show exactly what is spoken)
            print(f"note: scene {ns['scene']}: {len(toks)} script words, {len(timed)} timed words; using the timed words")
            words = [{"w": w.get("word", w.get("w")), "start": w["start"], "end": w["end"]} for w in timed]
        lines.append({"text": sc["voiceover"], "start": words[0]["start"], "end": words[-1]["end"], "words": words})
    duration = round(lines[-1]["end"] + TAIL, 3)
    data = {"lines": lines, "duration": duration, "voice": nar.get("voice"), "engine": nar.get("engine")}
    (out / "words.json").write_text(json.dumps(data, indent=1) + "\n")
    return data


def at(data: dict, ref) -> float:
    """[line, "word"] or [line, "word", n] or a number of seconds -> seconds."""
    if isinstance(ref, (int, float)):
        return float(ref)
    i, word = ref[0], ref[1]
    n = ref[2] if len(ref) > 2 else 0
    hits = [w for w in data["lines"][i]["words"] if norm(w["w"]) == norm(word)]
    if not hits:
        raise SystemExit(f"sound cue word {word!r} is not in sentence {i}")
    return hits[min(n, len(hits) - 1)]["start"]


# ---------------------------------------------------------------- effects (made from code: no license needed)
rng = np.random.default_rng(7)


def lowpass(x, hz):
    from scipy.signal import butter, sosfilt
    return sosfilt(butter(2, hz, "low", fs=SR, output="sos"), x)


def bandpass(x, lo, hi):
    from scipy.signal import butter, sosfilt
    return sosfilt(butter(2, [lo, hi], "band", fs=SR, output="sos"), x)


def env(n, a=0.01, r=0.3):
    e = np.ones(n)
    na, nr = max(1, int(a * SR)), max(1, int(r * SR))
    e[:na] = np.linspace(0, 1, na)
    e[-nr:] *= np.linspace(1, 0, nr)
    return e


def fx(kind: str, seconds: float) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    if kind == "storm":   # wind + rain, slowly breathing
        wind = lowpass(noise, 500) * (0.6 + 0.4 * np.sin(t * 0.7) ** 2)
        rain = bandpass(rng.standard_normal(n), 2500, 8000) * 0.35
        return (wind * 0.8 + rain) * env(n, 0.5, 1.0)
    if kind == "calm_sea":  # gentle waves
        return lowpass(noise, 700) * (0.3 + 0.7 * (0.5 + 0.5 * np.sin(t * 2 * np.pi / 5)) ** 2) * env(n, 1.0, 1.0)
    if kind == "thunder":
        return lowpass(noise, 180) * np.exp(-t * 1.6) * env(n, 0.02, 0.5) * 2.2
    if kind == "splash":
        return (bandpass(noise, 300, 6000) * np.exp(-t * 3.0) + lowpass(noise, 200) * np.exp(-t * 2)) * env(n, 0.005, 0.3) * 1.6
    if kind == "whoosh":
        f = bandpass(noise, 600, 3500)
        return f * np.sin(np.pi * np.clip(t / seconds, 0, 1)) ** 2
    if kind == "roll":     # barrel rolling on wood
        return lowpass(noise, 260) * (0.6 + 0.4 * np.sign(np.sin(t * 2 * np.pi * 4))) * env(n, 0.05, 0.2) * 1.2
    if kind == "pour":
        return bandpass(noise, 400, 2500) * (0.7 + 0.3 * np.sin(t * 40)) * env(n, 0.1, 0.3) * 0.6
    if kind == "ding":
        return (np.sin(2 * np.pi * 1320 * t) + 0.5 * np.sin(2 * np.pi * 1980 * t)) * np.exp(-t * 4) * 0.5
    if kind == "pop":
        return np.sin(2 * np.pi * (500 + 900 * np.exp(-t * 30)) * t) * np.exp(-t * 18) * 0.7
    if kind == "laugh":    # a bouncy "ha ha ha" murmur, not a voice
        return bandpass(noise, 300, 1200) * (np.sin(t * 2 * np.pi * 6) > 0.2) * env(n, 0.02, 0.2) * 0.6
    if kind == "chime":
        return sum(np.sin(2 * np.pi * f * t) * np.exp(-t * 2.5) for f in (784, 988, 1175)) * 0.25
    raise SystemExit(f"unknown sound {kind}")


def fable_bed(seconds: float, bpm: float = 84) -> np.ndarray:
    """Our own storybook music bed (no license, no credit, no Content ID): a soft pad and a music-box arpeggio over
    D minor, B flat, F, C. Stereo, starts at full level so there is no quiet intro."""
    n = int(seconds * SR)
    t = np.arange(n) / SR
    beat = 60 / bpm
    bar = 4 * beat
    chords = [[62, 65, 69], [58, 62, 65], [65, 69, 72], [60, 64, 67]]  # MIDI notes
    hz = lambda m: 440 * 2 ** ((m - 69) / 12)
    pad = np.zeros(n)
    box = np.zeros(n)
    for b in range(int(seconds / bar) + 2):
        ch = chords[b % 4]
        a, z = int(b * bar * SR), min(n, int((b + 1) * bar * SR))
        if a >= n:
            break
        tt = t[a:z] - b * bar
        seg = sum(np.sin(2 * np.pi * hz(m - 12) * tt) + 0.5 * np.sin(2 * np.pi * hz(m - 12) * 1.003 * tt) for m in ch)
        pad[a:z] += seg * np.minimum(1, np.minimum(tt / 0.4, (bar - tt) / 0.4)) * 0.12
        for k in range(8):  # eighth-note arpeggio, up and down
            m = ch[[0, 1, 2, 1, 0, 1, 2, 1][k]] + 12
            s0 = a + int(k * beat / 2 * SR)
            if s0 >= n:
                break
            ln = min(n - s0, int(1.2 * SR))
            tk = np.arange(ln) / SR
            box[s0:s0 + ln] += (np.sin(2 * np.pi * hz(m) * tk) + 0.3 * np.sin(2 * np.pi * hz(m) * 3 * tk)) * np.exp(-tk * 5) * 0.22
    pad = lowpass(pad, 1200)
    left, right = pad + box * 0.8, pad + np.roll(box, int(0.012 * SR))
    st = np.stack([left, right], 1)
    return st / (np.max(np.abs(st)) or 1) * 0.8


def place(track: np.ndarray, sig: np.ndarray, start: float, gain_db: float) -> None:
    a = int(start * SR)
    if a >= len(track):
        return
    s = sig[: len(track) - a] * 10 ** (gain_db / 20)
    track[a: a + len(s)] += s


BEDS = {"storm", "calm_sea"}
# Integrated loudness of each stem before the final -14 LUFS master. Voice on top; music 13 LU under it (quiet but heard);
# one-shot effects 16 LU under; rain and sea beds 22 LU under.
LEVELS = {"voice": -16.0, "music": -29.0, "shots": -32.0, "beds": -38.0}


def lufs(path: Path) -> float:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    vals = [l for l in r.stderr.splitlines() if l.strip().startswith("I:")]
    return float(vals[-1].split()[1]) if vals else float("nan")


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def main(name: str) -> None:
    story = REPO / "bedtime" / "stories" / name
    out = REPO / "bedtime" / "remotion" / "public" / name
    out.mkdir(parents=True, exist_ok=True)
    data = words_file(story, out)
    dur = data["duration"]
    n = int(dur * SR)

    # Sound effects in two stems: beds (rain and wind, calm sea) and one-shots (thunder, splash, whoosh...).
    beds, shots = np.zeros(n), np.zeros(n)
    cues = json.loads((story / "sound.json").read_text()) if (story / "sound.json").exists() else []
    for c in cues:
        a = at(data, c["at"])
        b = at(data, c["to"]) if "to" in c else a + c.get("seconds", 1.5)
        place(beds if c["kind"] in BEDS else shots, fx(c["kind"], max(0.2, b - a)), a, c.get("db", -6))
    for arr, f in ((beds, "beds.wav"), (shots, "shots.wav")):
        peak = np.max(np.abs(arr)) or 1
        sf.write(out / f, (arr / peak * 0.9).astype(np.float32), SR)

    # Our own score on real CC0 instruments (bedtime/tools/score.py); the old synth bed only if the samples are missing.
    try:
        subprocess.run([sys.executable, str(Path(__file__).with_name("score.py")), name], check=True)
    except subprocess.CalledProcessError:
        print("warning: score.py failed (no instrument samples?); using the simple generated bed")
        sf.write(out / "music.wav", fable_bed(dur + 1)[:n].astype(np.float32), SR)

    # The mix (Mitch, 2026-12-25: effects were louder than the voice and the music could not be heard).
    # The voice is compressed and always on top; the music sits LEVELS["music"] LU under it, ducked only a little while
    # someone speaks, so it stays audible but quiet; one-shot effects sit well under the voice; rain and sea beds lower still.
    voice = story / "narration" / "narration.wav"
    L = LEVELS
    ff("-i", str(voice), "-af", "aresample=48000,acompressor=threshold=-20dB:ratio=3:attack=5:release=120,"
       f"loudnorm=I={L['voice']}:TP=-1.5:LRA=7", "-ac", "2", str(out / "voice_n.wav"))
    ff("-i", str(out / "music.wav"), "-af", f"aresample=48000,loudnorm=I={L['music']}:TP=-6:LRA=12", "-ac", "2", str(out / "music_n.wav"))
    ff("-i", str(out / "shots.wav"), "-af", f"aresample=48000,loudnorm=I={L['shots']}:TP=-8", "-ac", "2", str(out / "shots_n.wav"))
    ff("-i", str(out / "beds.wav"), "-af", f"aresample=48000,loudnorm=I={L['beds']}:TP=-9", "-ac", "2", str(out / "beds_n.wav"))
    ff("-i", str(out / "voice_n.wav"), "-i", str(out / "music_n.wav"), "-i", str(out / "shots_n.wav"), "-i", str(out / "beds_n.wav"),
       "-filter_complex",
       "[0:a]asplit=2[v][sc];[1:a][sc]sidechaincompress=threshold=0.06:ratio=1.6:attack=60:release=600:makeup=1[m];"
       "[v][m][2:a][3:a]amix=inputs=4:normalize=0,loudnorm=I=-14:TP=-1.0:LRA=9,atrim=0:%.3f" % dur, str(out / "mix.wav"))
    stems = {k: lufs(out / f) for k, f in (("voice", "voice_n.wav"), ("music", "music_n.wav"), ("effects", "shots_n.wav"),
                                           ("rain/sea", "beds_n.wav"), ("final mix", "mix.wav"))}
    print("loudness (LUFS): " + ", ".join(f"{k} {v:.1f}" for k, v in stems.items()))
    for f in ("voice_n.wav", "music_n.wav", "shots_n.wav", "beds_n.wav", "shots.wav", "beds.wav", "music.wav"):
        (out / f).unlink(missing_ok=True)
    print(f"{name}: {len(data['lines'])} sentences, {dur:.2f} s before the speed-up, voice {data['engine']} {data['voice']}")


if __name__ == "__main__":
    main(sys.argv[1])
