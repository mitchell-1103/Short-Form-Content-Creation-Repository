"""Pick a free background music track for a Short by mood and length.

Sources, tried in this order with --source auto (the default):

  1. incompetech  Kevin MacLeod's catalog (incompetech.com), about 2,000 tracks
                  tagged by feel and genre, CC BY 4.0. Public JSON catalog, no key.
  2. openverse    Openverse audio search (Jamendo, Freesound, Wikimedia Commons),
                  CC0 and CC BY only, music category only. Optional key.
  3. generated    A simple music bed made on this machine from code. Our own work:
                  no license, no credit, no Content ID claim. Always works offline.

The track is cut to the video length (starting where the music is already
playing, so there is no quiet intro), with a short fade at the end, and saved as
assets/<id>/music.wav (44.1 kHz stereo). The editor mixes and ducks it under the
voice; this tool does no mixing. A "music" entry with source, author, license and
the credit line is merged into assets/<id>/sources.json; the publisher copies
credit lines into the video description.

Music under CC BY-SA, any NC or ND license, Pixabay Music, the YouTube Audio
Library and anything with an unclear license are never used: see
.claude/agents/asset-finder.md, "Music".
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parent.parent
CACHE = REPO / "models" / "music-cache"   # models/ is gitignored
BLOCKLIST = REPO / "templates" / "music-blocklist.json"
SR = 44100
USER_AGENT = "ShortsPipeline-music/0.1"
MIN_SECONDS, MAX_SECONDS = 25.0, 45.0
END_FADE = 0.6

MOODS = ("tense", "upbeat", "neutral", "dramatic")
KIND_TO_MOOD = {"drop": "tense", "climb": "upbeat", "news": "neutral", "general": "neutral"}

# Feel tags as incompetech uses them. Good feels score, avoid feels disqualify.
FEELS = {
    "tense": {"intense", "suspenseful", "dark", "driving", "mysterious", "unnerving", "aggressive"},
    "upbeat": {"bright", "uplifting", "driving", "bouncy", "grooving", "action", "epic"},
    "neutral": {"mysterious", "grooving", "driving", "relaxed", "calming", "bright"},
    "dramatic": {"epic", "intense", "dark", "action", "driving"},
}
AVOID_FEELS = {"humorous", "eerie", "somber", "silly"}
GOOD_GENRES = {"electronica", "cinematic", "contemporary", "hip hop", "funk", "pop", "rock", "ambient"}
AVOID_GENRES = {"holiday", "polka", "silent film score", "horror", "children", "comedy", "classical"}

OPENVERSE_QUERY = {
    "tense": "tense music",
    "upbeat": "upbeat music",
    "neutral": "background music",
    "dramatic": "epic cinematic music",
}

INCOMPETECH_CATALOG = "https://incompetech.com/music/royalty-free/pieces.json"
INCOMPETECH_MP3 = "https://incompetech.com/music/royalty-free/mp3-royaltyfree/"
CC_BY_4 = "https://creativecommons.org/licenses/by/4.0/"

# Openverse license code -> (name, allowed). BY-SA is refused: under CC 4.0,
# music synced to video is an adaptation, so the whole video would become BY-SA.
OV_LICENSES = {"cc0": "CC0 1.0", "by": "CC BY", "pdm": "Public Domain Mark"}


class MusicError(RuntimeError):
    pass


@dataclass
class Track:
    source: str
    title: str
    author: str
    url: str               # audio file to download
    page_url: str          # human page for the track
    license: str
    license_url: str | None
    credit_required: bool
    seconds: float | None
    feels: list[str]
    genre: str | None = None
    isrc: str | None = None

    def credit_line(self, modified: str) -> str | None:
        if not self.credit_required:
            return None
        if self.source == "incompetech":
            # The wording Kevin MacLeod asks for, plus the change we made.
            return (f'"{self.title}" Kevin MacLeod (incompetech.com)\n'
                    f"Licensed under Creative Commons: By Attribution 4.0 License\n"
                    f"{CC_BY_4} ({modified})")
        return (f'Music: "{self.title}" by {self.author} / {self.source}, {self.license} '
                f"{self.license_url or ''} ({modified})").replace("  ", " ")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def user_agent(url: str) -> str:
    """Wikimedia blocks generic clients: send the project's identifying User-Agent."""
    host = urllib.parse.urlparse(url).hostname or ""
    if host.endswith("wikimedia.org") and os.environ.get("WIKIMEDIA_USER_AGENT"):
        return os.environ["WIKIMEDIA_USER_AGENT"]
    return USER_AGENT


def http_get(url: str, timeout: float = 30, headers: dict | None = None, tries: int = 3) -> bytes:
    """GET with a short backoff on 429/503 (Wikimedia and Openverse rate-limit shared cloud IPs)."""
    import time
    import urllib.error
    req = urllib.request.Request(url, headers={"User-Agent": user_agent(url), **(headers or {})})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or attempt == tries - 1:
                raise
            wait = e.headers.get("Retry-After", "")
            time.sleep(min(float(wait) if wait.isdigit() else 3 * 2 ** attempt, 20))
    raise RuntimeError("unreachable")


def parse_length(value) -> float | None:
    """'3:12' or '1:02:03' or 192 or '192' -> seconds."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = s.split(":")
    if all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        total = 0.0
        for p in parts:
            total = total * 60 + float(p)
        return total
    return None


def split_tags(value) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v).strip().lower() for v in value if str(v).strip()]
    return [t.strip().lower() for t in re.split(r"[,/;|]", str(value)) if t.strip()]


def stable_rank(key: str, salt: str) -> int:
    return int(hashlib.sha256(f"{salt}|{key}".encode()).hexdigest()[:8], 16)


def load_blocklist() -> set[str]:
    if not BLOCKLIST.exists():
        return set()
    data = json.loads(BLOCKLIST.read_text())
    return {str(t.get("title", "")).lower() for t in data.get("tracks", [])}


def recently_used(exclude_job: str | None, limit: int = 30) -> set[str]:
    """Titles of music used by other jobs, so videos don't all sound the same."""
    used: list[tuple[float, str]] = []
    assets = REPO / "assets"
    if not assets.exists():
        return set()
    for src in assets.glob("*/sources.json"):
        if exclude_job and src.parent.name == exclude_job:
            continue
        try:
            data = json.loads(src.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        for d in data if isinstance(data, list) else data.get("assets", []):
            if d.get("asset") == "music" and d.get("title"):
                used.append((src.stat().st_mtime, d["title"].lower()))
    used.sort(reverse=True)
    return {t for _, t in used[:limit]}


# ---------------------------------------------------------------------------
# Source 1: incompetech (Kevin MacLeod, CC BY 4.0)
# ---------------------------------------------------------------------------

def incompetech_catalog(refresh: bool = False) -> list[dict]:
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / "incompetech-pieces.json"
    fresh = path.exists() and (datetime.now().timestamp() - path.stat().st_mtime) < 7 * 86400
    if not fresh or refresh:
        try:
            raw = http_get(INCOMPETECH_CATALOG, timeout=60)
            json.loads(raw)
            path.write_bytes(raw)
        except Exception as e:  # noqa: BLE001
            if not path.exists():
                raise MusicError(f"incompetech catalog not reachable ({e}). "
                                 "Allow incompetech.com in the cloud environment's network settings.")
    data = json.loads(path.read_text())
    if isinstance(data, dict):
        data = data.get("pieces") or data.get("tracks") or list(data.values())
    return [p for p in data if isinstance(p, dict)]


def incompetech_tracks(pieces: list[dict]) -> list[Track]:
    out = []
    for p in pieces:
        title = (p.get("title") or "").strip()
        if not title:
            continue
        filename = (p.get("filename") or f"{title}.mp3").strip()
        out.append(Track(
            source="incompetech",
            title=title,
            author="Kevin MacLeod",
            url=INCOMPETECH_MP3 + urllib.parse.quote(filename),
            page_url="https://incompetech.com/music/royalty-free/music.html",
            license="CC BY 4.0",
            license_url=CC_BY_4,
            credit_required=True,
            seconds=parse_length(p.get("length")),
            feels=split_tags(p.get("feel")),
            genre=(p.get("genre") or "").strip() or None,
            isrc=p.get("isrc") or None,
        ))
    return out


def rank_tracks(tracks: list[Track], mood: str, need: float, salt: str,
                blocked: set[str], used: set[str]) -> list[Track]:
    """Best first. A track must be at least as long as the video (plus a few
    seconds to skip a quiet intro), match the mood and avoid comedy/holiday feels."""
    good = FEELS[mood]
    scored = []
    for t in tracks:
        if t.title.lower() in blocked:
            continue
        if t.seconds is None or t.seconds < need + 8 or t.seconds > 600:
            continue
        feels = set(t.feels)
        genres = set(split_tags(t.genre))
        if feels & AVOID_FEELS or genres & AVOID_GENRES:
            continue
        match = len(feels & good)
        if match == 0:
            continue
        score = 3 * match + (2 if genres & GOOD_GENRES else 0) - (5 if t.title.lower() in used else 0)
        scored.append((score, stable_rank(t.title, salt), t))
    # Highest score first; ties broken per job so different jobs get different tracks.
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [t for _, _, t in scored]


# ---------------------------------------------------------------------------
# Source 2: Openverse audio (CC0 / CC BY music only)
# ---------------------------------------------------------------------------

def openverse_token() -> str | None:
    cid, secret = os.environ.get("OPENVERSE_CLIENT_ID"), os.environ.get("OPENVERSE_CLIENT_SECRET")
    if not cid or not secret:
        return None
    body = urllib.parse.urlencode({"client_id": cid, "client_secret": secret,
                                   "grant_type": "client_credentials"}).encode()
    req = urllib.request.Request("https://api.openverse.org/v1/auth_tokens/token/", data=body,
                                 headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())["access_token"]


def openverse_tracks(mood: str) -> list[Track]:
    q = urllib.parse.urlencode({
        # No category filter: Freesound items carry none, so it would hide them.
        "q": OPENVERSE_QUERY[mood], "license": "cc0,by,pdm",
        "mature": "false", "page_size": 20,   # 20 is the anonymous maximum (more gives 401)
    })
    headers = {}
    token = openverse_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        data = json.loads(http_get(f"https://api.openverse.org/v1/audio/?{q}", headers=headers))
    except Exception as e:  # noqa: BLE001
        raise MusicError(f"Openverse search failed ({e})") from e
    if "results" not in data:
        raise MusicError(f"Openverse: {data.get('detail', data)}")
    out = []
    for r in data["results"]:
        code = (r.get("license") or "").lower()
        if code not in OV_LICENSES or r.get("category") in NOT_MUSIC:
            continue
        version = r.get("license_version") or ""
        name = OV_LICENSES[code] if code != "by" else f"CC BY {version}".strip()
        out.append(Track(
            source=f"Openverse ({r.get('source', '?')})",
            title=r.get("title") or "Untitled",
            author=r.get("creator") or "",
            url=r.get("url") or "",
            page_url=r.get("foreign_landing_url") or "",
            license=name,
            license_url=r.get("license_url"),
            credit_required=code == "by",
            seconds=(r["duration"] / 1000) if r.get("duration") else None,
            feels=sorted(FEELS[mood]),   # matched by the search words
            genre=", ".join(r.get("genres") or []) or None,
        ))
    # Every credited track needs a named author.
    return [t for t in out if t.url and t.page_url and (t.author or not t.credit_required)]


NOT_MUSIC = {"pronunciation", "sound_effect", "podcast", "audiobook", "news"}

LICENSE_MARKERS = {
    "cc0": ("publicdomain/zero", "cc0"),
    "by": ("licenses/by/", "attribution 4.0", "attribution 3.0"),
    "pdm": ("publicdomain/mark", "public domain"),
}


def confirm_license_at_source(t: Track) -> bool:
    """Openverse only indexes: confirm the license on the original page, and make
    sure the page does not show a non-commercial or share-alike license."""
    try:
        page = http_get(t.page_url, timeout=30).decode("utf-8", "replace").lower()
    except Exception:  # noqa: BLE001
        return False
    if any(bad in page for bad in ("licenses/by-nc", "licenses/by-nd", "licenses/by-sa")) \
            and "licenses/by/" not in page and "publicdomain" not in page:
        return False
    code = "cc0" if t.license.startswith("CC0") else "pdm" if "Mark" in t.license else "by"
    return any(m in page for m in LICENSE_MARKERS[code])


# ---------------------------------------------------------------------------
# Audio: download, decode, find where the music is playing, cut
# ---------------------------------------------------------------------------

def download(t: Track) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(t.url.encode()).hexdigest()[:16] + Path(urllib.parse.urlparse(t.url).path).suffix
    path = CACHE / name
    if not path.exists() or path.stat().st_size < 10_000:
        try:
            path.write_bytes(http_get(t.url, timeout=120))
        except Exception as e:  # noqa: BLE001
            host = urllib.parse.urlparse(t.url).hostname
            raise MusicError(f"download failed from {host} ({e})") from e
    return path


def decode(path: Path) -> np.ndarray:
    """Any audio file -> float32 stereo array at 44.1 kHz (needs FFmpeg)."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"]
    try:
        raw = subprocess.run(cmd, check=True, capture_output=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        raise MusicError(f"could not decode {path.name}: {e}") from e
    audio = np.frombuffer(raw, dtype=np.float32).reshape(-1, 2)
    if len(audio) < SR:
        raise MusicError(f"{path.name} decoded to less than a second of audio")
    return audio


def playing_start(audio: np.ndarray, need: float) -> float:
    """First moment the track is at full energy, so the video starts with music
    already playing (CLAUDE.md: no fade-ins). Leaves room for `need` seconds."""
    win = SR // 2
    n = len(audio) // win
    rms = np.sqrt((audio[: n * win] ** 2).mean(axis=1).reshape(n, win).mean(axis=1) + 1e-12)
    target = 0.6 * np.median(rms)
    latest = max(0, n - int(np.ceil(need * 2)) - 1)
    for i in range(min(n, latest + 1)):
        if rms[i] >= target:
            return i * 0.5
    return 0.0


def cut(audio: np.ndarray, start: float, seconds: float, fade: float = END_FADE) -> np.ndarray:
    a = int(start * SR)
    clip = audio[a: a + int(round(seconds * SR))].copy()
    if len(clip) < int(round(seconds * SR)):
        raise MusicError("track is shorter than the video after skipping its intro")
    f = min(int(fade * SR), len(clip))
    clip[-f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)[:, None]
    # 5 ms declick at the cut-in without an audible fade.
    d = int(0.005 * SR)
    clip[:d] *= np.linspace(0.0, 1.0, d, dtype=np.float32)[:, None]
    return normalize(clip)


def normalize(clip: np.ndarray, peak_db: float = -1.0) -> np.ndarray:
    peak = float(np.abs(clip).max()) or 1.0
    return (clip * (10 ** (peak_db / 20) / peak)).astype(np.float32)


def write_wav(path: Path, audio: np.ndarray) -> None:
    import soundfile as sf
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, audio, SR, subtype="PCM_16")


# ---------------------------------------------------------------------------
# Source 3: generated bed (our own work, no license needed)
# ---------------------------------------------------------------------------

NOTE = {n: i for i, n in enumerate(["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"])}

# (bpm, chords as (root, minor?), which drum layers)
STYLES = {
    "upbeat": (112, [("C", 0), ("G", 0), ("A", 1), ("F", 0)], {"kick4", "clap", "hat8", "pluck"}),
    "tense": (94, [("A", 1), ("A", 1), ("F", 0), ("E", 0)], {"pulse16", "tick", "heart"}),
    "neutral": (100, [("A", 1), ("F", 0), ("C", 0), ("G", 0)], {"kick4", "hat8", "pluck"}),
    "dramatic": (84, [("D", 1), ("A#", 0), ("G", 1), ("A", 0)], {"boom", "pulse16", "tick"}),
}


def hz(semitone_from_a4: float) -> float:
    return 440.0 * 2 ** (semitone_from_a4 / 12)


def chord_freqs(root: str, minor: int, octave: int) -> list[float]:
    base = NOTE[root] - 9 + 12 * (octave - 4)   # semitones from A4
    third = 3 if minor else 4
    return [hz(base), hz(base + third), hz(base + 7), hz(base + 12)]


def smooth(x: np.ndarray, cutoff: float) -> np.ndarray:
    """One-pole low-pass filter."""
    from scipy.signal import lfilter
    a = np.exp(-2 * np.pi * cutoff / SR)
    return lfilter([1 - a], [1, -a], x).astype(np.float32)


def generate_bed(mood: str, seconds: float, seed: int = 0) -> np.ndarray:
    """A loop-friendly bed: soft pad, bass and light drums. Starts at full level."""
    rng = np.random.default_rng(seed)
    bpm, chords, layers = STYLES[mood]
    beat = 60.0 / bpm
    bar = 4 * beat
    n = int(round(seconds * SR))
    t = np.arange(n, dtype=np.float32) / SR
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)

    def add(sig: np.ndarray, start: float, gain: float, pan: float = 0.0) -> None:
        a = int(start * SR)
        if a >= n:
            return
        s = sig[: n - a] * gain
        left[a: a + len(s)] += s * (1 - max(0.0, pan))
        right[a: a + len(s)] += s * (1 + min(0.0, pan))

    # Pad: detuned saws per chord, filtered, held a bar each.
    nbars = int(np.ceil(seconds / bar)) + 1
    pad = np.zeros(n, dtype=np.float32)
    for b in range(nbars):
        root, minor = chords[b % len(chords)]
        a, z = int(b * bar * SR), min(n, int((b + 1) * bar * SR))
        if a >= n:
            break
        tt = t[a:z] - b * bar
        seg = np.zeros(z - a, dtype=np.float32)
        for f in chord_freqs(root, minor, 3 if mood in ("tense", "dramatic") else 4):
            for det in (-0.12, 0.12):
                ph = (f * 2 ** (det / 12)) * tt
                seg += (2 * (ph - np.floor(ph + 0.5))).astype(np.float32)
        env = np.minimum(1.0, tt / 0.02) * np.minimum(1.0, (bar - tt) / 0.08)
        pad[a:z] += seg * env.astype(np.float32)
    pad = smooth(pad, 900 if mood == "upbeat" else 600)
    add(pad / np.abs(pad).max(), 0, 0.22)

    def tone(freq: float, dur: float, decay: float, kind: str = "sine") -> np.ndarray:
        tt = np.arange(int(dur * SR), dtype=np.float32) / SR
        ph = freq * tt
        w = np.sin(2 * np.pi * ph) if kind == "sine" else 2 * (ph - np.floor(ph + 0.5))
        return (w * np.exp(-tt / decay)).astype(np.float32)

    def kick() -> np.ndarray:
        tt = np.arange(int(0.25 * SR), dtype=np.float32) / SR
        f = 45 + 90 * np.exp(-tt / 0.03)
        return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt / 0.09)).astype(np.float32)

    def noise(dur: float, decay: float, cutoff: float | None = None) -> np.ndarray:
        x = rng.standard_normal(int(dur * SR)).astype(np.float32)
        x = x - smooth(x, cutoff) if cutoff else x
        tt = np.arange(len(x), dtype=np.float32) / SR
        return x * np.exp(-tt / decay).astype(np.float32)

    k, hat, clap = kick(), noise(0.05, 0.012, 6000), noise(0.18, 0.05, 1200)
    nbeats = int(np.ceil(seconds / beat)) + 1
    for i in range(nbeats):
        bt = i * beat
        root, minor = chords[int(bt // bar) % len(chords)]
        bass_f = chord_freqs(root, minor, 2)[0]
        if "kick4" in layers:
            add(k, bt, 0.55)
        if "clap" in layers and i % 2 == 1:
            add(clap, bt, 0.16, 0.1)
        if "hat8" in layers:
            add(hat, bt + beat / 2, 0.12, -0.3)
        if "pluck" in layers:
            for j, step in enumerate((0, 0.75, 1.5)):
                notes = chord_freqs(root, minor, 5)
                add(tone(notes[(i + j) % 3], 0.25, 0.07, "saw") * 0.5, bt + step * beat / 1.5, 0.05,
                    0.35 if j % 2 else -0.35)
            add(tone(bass_f, beat * 0.9, 0.25), bt, 0.30)
        if "pulse16" in layers:
            for s in range(4):
                add(tone(bass_f, beat / 4 * 0.9, 0.06, "saw"), bt + s * beat / 4, 0.12)
        if "tick" in layers:
            add(hat, bt + beat / 2, 0.08, 0.4)
            add(hat, bt, 0.05, -0.4)
        if "heart" in layers and i % 2 == 0:
            add(k, bt, 0.45)
            add(k, bt + 0.22, 0.30)
        if "boom" in layers and i % 4 == 0:
            add(k, bt, 0.7)
            add(noise(1.2, 0.4, 200), bt, 0.03)
    if "pulse16" in layers:
        left[:] = smooth(left, 2500)
        right[:] = smooth(right, 2500)
    audio = np.stack([left, right], axis=1)
    f = min(int(END_FADE * SR), n)
    audio[-f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)[:, None]
    return normalize(audio)


# ---------------------------------------------------------------------------
# Job inputs and the sources.json entry
# ---------------------------------------------------------------------------

def mood_for_job(job: str) -> str | None:
    topic = REPO / "data" / job / "topic.json"
    if not topic.exists():
        return None
    data = json.loads(topic.read_text())
    if data.get("music_mood") in MOODS:
        return data["music_mood"]
    kind = (data.get("chart") or {}).get("kind") or data.get("kind")
    return KIND_TO_MOOD.get(kind)


def length_for_job(job: str) -> float | None:
    n = REPO / "assets" / job / "narration.json"
    if n.exists():
        return float(json.loads(n.read_text())["duration"])
    return None


def merge_sources(path: Path, entry: dict) -> None:
    data = []
    if path.exists():
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data = data.get("assets", [])
    data = [d for d in data if d.get("asset") != entry["asset"]]
    data.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def source_entry(t: Track | None, mood: str, seconds: float, start: float, out_file: str) -> dict:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    modified = f"cut to {seconds:.1f} s from {start:.1f} s, faded out, level matched"
    if t is None:
        return {
            "asset": "music", "type": "music", "file": out_file, "scene": None,
            "source": "generated", "source_url": None, "title": f"Generated {mood} bed",
            "author": "generated by pipeline/music.py", "license": "Own work (generated)",
            "license_url": None, "credit_required": False, "credit_line": None,
            "commercial_use": True, "content_id_risk": "none", "mood": mood,
            "seconds": round(seconds, 3), "start_in_track": 0.0, "modified": None,
            "downloaded_at": None, "created_at": now,
        }
    return {
        "asset": "music", "type": "music", "file": out_file, "scene": None,
        "source": t.source if t.source != "incompetech" else "incompetech.com (Kevin MacLeod)",
        "source_url": t.page_url, "download_url": t.url, "title": t.title, "author": t.author,
        "license": t.license, "license_url": t.license_url, "credit_required": t.credit_required,
        "credit_line": t.credit_line(modified), "commercial_use": True,
        "isrc": t.isrc, "feels": t.feels, "genre": t.genre, "mood": mood,
        "track_seconds": t.seconds, "seconds": round(seconds, 3), "start_in_track": round(start, 2),
        "modified": modified, "downloaded_at": now,
        "content_id_note": ("Kevin MacLeod does not use Content ID. If a claim appears, dispute it "
                            "citing CC BY 4.0 and this credit line, and add the track to "
                            "templates/music-blocklist.json." if t.source == "incompetech" else None),
    }


# ---------------------------------------------------------------------------
# Main flow
# ---------------------------------------------------------------------------

def pick_and_save(mood: str, seconds: float, out_dir: Path, source: str = "auto",
                  salt: str = "", exclude_job: str | None = None, refresh: bool = False,
                  log=print) -> dict:
    if mood not in MOODS:
        raise MusicError(f"mood must be one of {', '.join(MOODS)}")
    out_wav = out_dir / "music.wav"
    # Logged relative to the repo (assets/<id>/music.wav), as editor.py --music matches it.
    try:
        out_file = str(out_wav.resolve().relative_to(REPO))
    except ValueError:
        out_file = str(out_wav.resolve())
    order = ["incompetech", "openverse", "generated"] if source == "auto" else [source]
    blocked, used = load_blocklist(), recently_used(exclude_job)
    errors = []
    for src in order:
        if src == "generated":
            audio = generate_bed(mood, seconds, seed=stable_rank(mood, salt))
            write_wav(out_wav, audio)
            entry = source_entry(None, mood, seconds, 0.0, out_file)
            merge_sources(out_dir / "sources.json", entry)
            if errors:
                entry["fallback_reasons"] = errors
            return entry
        try:
            if src == "incompetech":
                ranked = rank_tracks(incompetech_tracks(incompetech_catalog(refresh)),
                                     mood, seconds, salt, blocked, used)
            elif src == "openverse":
                ranked = rank_tracks(openverse_tracks(mood), mood, seconds, salt, blocked, used)
            else:
                raise MusicError(f"unknown source {src}")
        except MusicError as e:
            errors.append(f"{src}: {e}")
            log(f"[music] {src}: {e}", file=sys.stderr)
            continue
        if not ranked:
            errors.append(f"{src}: no {mood} track of at least {seconds:.0f} s")
            continue
        for t in ranked[:5]:
            try:
                if src == "openverse" and not confirm_license_at_source(t):
                    host = urllib.parse.urlparse(t.page_url).hostname
                    msg = f"{t.title}: license not confirmed on {host}"
                    errors.append(f"{src}: {msg}")
                    log(f"[music] skip {msg}", file=sys.stderr)
                    continue
                audio = decode(download(t))
                start = playing_start(audio, seconds)
                clip = cut(audio, start, seconds)
            except MusicError as e:
                errors.append(f"{src}: {t.title}: {e}")
                log(f"[music] {src}: {t.title}: {e}", file=sys.stderr)
                continue
            write_wav(out_wav, clip)
            entry = source_entry(t, mood, seconds, start, out_file)
            merge_sources(out_dir / "sources.json", entry)
            return entry
    raise MusicError("no music found: " + "; ".join(errors))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--job", help="job id: mood from data/<id>/topic.json, length from "
                                 "assets/<id>/narration.json, saves to assets/<id>/")
    p.add_argument("--mood", choices=MOODS, help="override the mood")
    p.add_argument("--kind", choices=sorted(KIND_TO_MOOD), help="story kind instead of a mood")
    p.add_argument("--length", type=float, help="seconds (default: the narration length)")
    p.add_argument("--source", default="auto", choices=["auto", "incompetech", "openverse", "generated"])
    p.add_argument("--out", help="output folder (default assets/<id>/)")
    p.add_argument("--refresh-catalog", action="store_true")
    a = p.parse_args(argv)

    if not a.job and not a.out:
        p.error("give --job or --out")
    out_dir = Path(a.out) if a.out else REPO / "assets" / a.job
    mood = a.mood or (KIND_TO_MOOD[a.kind] if a.kind else None) or (mood_for_job(a.job) if a.job else None) \
        or "neutral"
    seconds = a.length or (length_for_job(a.job) if a.job else None)
    if not seconds:
        p.error("no length: give --length or run narrate.py for this job first")
    if not MIN_SECONDS - 5 <= seconds <= MAX_SECONDS + 15:
        print(f"[music] note: {seconds:.1f} s is outside the usual 25-45 s", file=sys.stderr)

    try:
        entry = pick_and_save(mood, seconds, out_dir, a.source, salt=a.job or str(out_dir),
                              exclude_job=a.job, refresh=a.refresh_catalog)
    except MusicError as e:
        print(f"[music] error: {e}", file=sys.stderr)
        return 1
    print(json.dumps({k: entry.get(k) for k in ("file", "source", "title", "author", "license",
                                                  "mood", "seconds", "credit_line")}, indent=2))
    if entry.get("fallback_reasons"):
        print("[music] used the generated bed because: " + "; ".join(entry["fallback_reasons"]),
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
