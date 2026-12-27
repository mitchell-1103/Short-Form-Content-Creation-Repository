"""Pick the strongest frame of a rendered Short and save it as the cover (thumbnail).

    python pipeline/cover.py --job job-0001          # output/job-0001.mp4 -> assets/job-0001/cover.jpg
    python pipeline/cover.py --video in.mp4 --out cover.jpg

Where it looks: the hook (0.5 s to 3 s) first, because that is the frame that shows what the title
promises (the big number or question, the hype name). Only if no hook frame is usable (too dark or
too bright) does it pick from the whole video.

How a frame is scored (every frame sampled 4 times a second, each measure ranked among the candidates):
- sharp: detail and edges (variance of the Laplacian), so text and logos are crisp, not mid-blur
- colorful: colour strength (Hasler and Suesstrunk), so it pops in the feed
- contrast: spread of brightness, so the big text stands out
- settled: little change from the frames 0.25 s before and after, so it is not caught mid-transition
  or mid-animation (word-pop captions, slides, zooms)
Frames that are black or too bright, and the first 0.5 s and last 1 s, are skipped.
Tried on the TTWO and Chipotle renders (2026-12-15): a mid-video headline frame often scores a bit
higher on its own, but the hook frame is the one that matches the title, so the hook comes first.

Wide copy (2026-12-16): the feed shows Shorts 9:16, but search, suggested and the home page can show the
thumbnail as a 16:9 centre crop, which cuts the top and bottom of our layout (the hook text sits above the
middle band). So a second file, cover_wide.jpg (1280x720), is cut from the same frame: the 608 px tall
window (full width) that starts just above the hook text, inside the safe zone. publish.py still sends
only cover.jpg; the wide file is for Mitch to compare and for a later upload test (unvalidated: no data yet
shows a 16:9 thumbnail changes views).

publish.py makes the cover if it is missing and sends it to YouTube after the upload.
Writes assets/<id>/cover.json with the chosen time and scores. Needs ffmpeg, numpy and Pillow.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobrecord  # noqa: E402

REPO = jobrecord.REPO
SAMPLE_FPS = 4
SMALL_W, SMALL_H = 270, 480
SKIP_START, SKIP_END = 0.5, 1.0
HOOK_END = 3.0
MIN_BRIGHTNESS = 12   # only near-black frames are skipped: our navy brand background (#0f1328) averages about 20-31, so a higher floor threw the whole hook out (found 2026-12-16 on the Tesla render)
WEIGHTS = {"sharp": 0.30, "colorful": 0.20, "contrast": 0.20, "settled": 0.30}
JPEG_MAX_BYTES = 2 * 1024 * 1024   # YouTube's thumbnail limit in older docs; stay under it


class CoverError(Exception):
    pass


def video_duration(video: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(video)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        raise CoverError(f"can't read the length of {video}") from None


def sample_frames(video: Path) -> np.ndarray:
    """Small RGB frames, SAMPLE_FPS per second: array (n, H, W, 3) uint8."""
    cmd = ["ffmpeg", "-v", "error", "-i", str(video), "-vf",
           f"fps={SAMPLE_FPS},scale={SMALL_W}:{SMALL_H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    out = subprocess.run(cmd, capture_output=True)
    if out.returncode != 0:
        raise CoverError(f"ffmpeg could not read {video}: {out.stderr.decode(errors='replace')[-300:]}")
    size = SMALL_W * SMALL_H * 3
    n = len(out.stdout) // size
    if n == 0:
        raise CoverError(f"no frames in {video}")
    return np.frombuffer(out.stdout[: n * size], np.uint8).reshape(n, SMALL_H, SMALL_W, 3)


def _luma(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(np.float32)
    return 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]


def measures(frames: np.ndarray) -> list[dict]:
    lum = [_luma(f) for f in frames]
    rows = []
    for i, (f, y) in enumerate(zip(frames, lum)):
        lap = (-4 * y[1:-1, 1:-1] + y[:-2, 1:-1] + y[2:, 1:-1] + y[1:-1, :-2] + y[1:-1, 2:])
        rgb = f.astype(np.float32)
        rg = rgb[..., 0] - rgb[..., 1]
        yb = 0.5 * (rgb[..., 0] + rgb[..., 1]) - rgb[..., 2]
        colorful = float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean()))
        diffs = [float(np.abs(y - lum[j]).mean()) for j in (i - 1, i + 1) if 0 <= j < len(lum)]
        rows.append({"t": round(i / SAMPLE_FPS, 2), "sharp": float(lap.var()), "colorful": colorful,
                     "contrast": float(y.std()), "change": max(diffs) if diffs else 0.0,
                     "brightness": float(y.mean())})
    return rows


def _rank(values: list[float]) -> list[float]:
    """0 for the lowest value in the video, 1 for the highest."""
    order = np.argsort(np.argsort(values))
    return [float(r) / max(1, len(values) - 1) for r in order]


def usable(rows: list[dict], duration: float, counting: list | None = None) -> list[dict]:
    """Frames the cover may use. `counting` = [start, end] windows (finished clock) where an animation's number is still
    counting up; a cover is never taken inside one (it would show a half-counted number, Nike job-0012)."""
    counting = counting or []
    return [r for r in rows if SKIP_START <= r["t"] <= max(SKIP_START, duration - SKIP_END)
            and MIN_BRIGHTNESS <= r["brightness"] <= 220
            and not any(a - 0.05 <= r["t"] <= b + 0.15 for a, b in counting)]


def candidates(rows: list[dict], duration: float, counting: list | None = None) -> tuple[str, list[dict]]:
    ok = usable(rows, duration, counting)
    hook = [r for r in ok if r["t"] <= HOOK_END]
    if hook:
        return "hook", hook
    return "whole video", ok or rows


def score(keep: list[dict]) -> list[dict]:
    ranks = {k: _rank([r[k] for r in keep]) for k in ("sharp", "colorful", "contrast")}
    ranks["settled"] = _rank([-r["change"] for r in keep])
    for i, r in enumerate(keep):
        r["score"] = round(sum(WEIGHTS[k] * ranks[k][i] for k in WEIGHTS), 4)
    return sorted(keep, key=lambda r: r["score"], reverse=True)


def save_frame(video: Path, t: float, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    for q in (2, 4, 6, 9):
        cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1",
               "-q:v", str(q), str(out)]
        res = subprocess.run(cmd, capture_output=True)
        if res.returncode != 0 or not out.exists():
            raise CoverError(f"ffmpeg could not save the frame at {t:.2f} s")
        if out.stat().st_size <= JPEG_MAX_BYTES:
            return
    raise CoverError(f"cover is still over {JPEG_MAX_BYTES} bytes")


WIDE_W, WIDE_H = 1280, 720


def wide_top(img, safe_top: float = 0.13, safe_bottom: float = 0.28) -> int:
    """Top y of the 16:9 window (full width). The hook is the cover's job, so the window starts just above
    the first busy row (the hook text) inside the safe zone, then is clamped so it stays in the safe zone."""
    a = np.asarray(img.convert("L"), dtype=np.float32)
    h, w = a.shape
    win = int(round(w * 9 / 16))
    row = (np.abs(np.diff(a, axis=0, prepend=a[:1])) + np.abs(np.diff(a, axis=1, prepend=a[:, :1]))).sum(axis=1)
    lo, hi = int(h * safe_top), int(h * (1 - safe_bottom)) - win
    if hi <= lo:
        return max(0, min(lo, h - win))
    busy = np.where(row[lo:] > 0.25 * row[lo:].max())[0]
    first = lo + int(busy[0]) if len(busy) else lo
    return int(min(max(first - 40, lo), hi))


def save_wide(cover: Path, out: Path) -> int:
    from PIL import Image
    img = Image.open(cover).convert("RGB")
    top = wide_top(img)
    win = int(round(img.width * 9 / 16))
    img.crop((0, top, img.width, top + win)).resize((WIDE_W, WIDE_H), Image.LANCZOS).save(out, quality=92)
    return top


def counting_windows(video: Path) -> list:
    """The editor's count-up windows from output/<id>.edit.json (none when the file or key is missing)."""
    try:
        rec = json.loads(video.with_suffix(".edit.json").read_text(encoding="utf-8"))
        return [w for w in rec.get("count_windows") or [] if len(w) == 2]
    except (OSError, ValueError):
        return []


def pick_cover(video: Path, out: Path) -> dict:
    if not video.exists() or video.stat().st_size == 0:
        raise CoverError(f"missing or empty {video}")
    duration = video_duration(video)
    pool, keep = candidates(measures(sample_frames(video)), duration, counting_windows(video))
    ranked = score(keep)
    best = ranked[0]
    save_frame(video, best["t"], out)
    wide = out.with_name(out.stem + "_wide.jpg")
    wide_top_y = save_wide(out, wide)
    info = {"video": str(video), "cover": str(out), "time_s": best["t"], "score": best["score"],
            "picked_from": pool, "wide_cover": str(wide), "wide_top_px": wide_top_y, "weights": WEIGHTS,
            "runners_up": [{"time_s": r["t"], "score": r["score"]} for r in ranked[1:4]]}
    out.with_suffix(".json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return info


def cover_for_job(root: Path, job_id: str) -> dict:
    video = root / "output" / f"{job_id}.mp4"
    out = root / "assets" / job_id / "cover.jpg"
    info = pick_cover(video, out)
    try:
        job = jobrecord.load(root, job_id)
    except (FileNotFoundError, ValueError):
        return info
    job.setdefault("outputs", {})["cover"] = f"assets/{job_id}/cover.jpg"
    jobrecord.log(job, f"Cover: picked the frame at {info['time_s']:.2f} s (score {info['score']:.2f}, "
                       f"from the {info['picked_from']})")
    jobrecord.save(root, job)
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", help="job id: reads output/<id>.mp4, writes assets/<id>/cover.jpg")
    ap.add_argument("--video", help="any MP4 (with --out)")
    ap.add_argument("--out", help="where to save the JPEG (with --video)")
    ap.add_argument("--root", default=str(REPO), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    try:
        if a.job:
            info = cover_for_job(Path(a.root), a.job)
        elif a.video and a.out:
            info = pick_cover(Path(a.video), Path(a.out))
        else:
            ap.error("give --job ID, or --video and --out")
    except CoverError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"cover: {info['cover']} (frame at {info['time_s']:.2f} s, score {info['score']:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
