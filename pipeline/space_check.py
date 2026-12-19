"""Does every scene fill the screen? Measures empty space inside the safe zone of the finished video.

    python pipeline/space_check.py --job aff-0001            (or --video file.mp4)

Mitch (2026-12-19): videos must look clean and fill up the space well. For the middle frame of every scene this finds
the tallest horizontal band inside templates/brand.json safe_zone_px with nothing in it (no edges: a flat or softly
graded background), as a percent of the safe zone's height. It looks at the finished pixels, so it also
catches what a layout plan misses (a card that faded out, an animation that ended early). Same limit as the Shorts channel (composition
max_empty_band_percent, 20 percent): above it the video-maker makes text bigger or adds a real visual; above
FAIL_PERCENT the reviewer fails the video. Free: ffmpeg only, no extra packages. Writes output/<id>.space.json.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W, H = 1080, 1920
SCALE = 5                   # measure on a 216x384 copy: fast, and still finer than any caption line
EDGE = 18                   # grey-level step that counts as an edge (soft gradients and grain stay under it)
MIN_EDGES = 2               # edges a row needs to count as "something is here"
WARN_PERCENT = 20
FAIL_PERCENT = 30
TOP_WARN, TOP_FAIL = 6, 10      # percent of the safe height left empty above the first element
GAP_WARN, GAP_FAIL = 12, 20     # tallest empty stretch between two elements, percent of the safe height


def frame_gray(video: Path, t: float) -> bytes:
    w, h = W // SCALE, H // SCALE
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True)
    if len(r.stdout) < w * h:
        raise RuntimeError(f"no frame at {t:.2f}s")
    return r.stdout[: w * h]


def empty_band(px: bytes, safe: dict) -> tuple[float, int, int]:
    """(percent of the safe height, band top px, band bottom px) for the tallest empty band."""
    w, h = W // SCALE, H // SCALE
    top, bottom = safe["top"] // SCALE, (H - safe["bottom"]) // SCALE
    left, right = safe["left"] // SCALE, (W - safe["right"]) // SCALE
    best, run, start, best_at = 0, 0, top, top
    for y in range(top, bottom):
        row, nxt = y * w, min(y + 1, h - 1) * w
        edges = 0
        for x in range(left, right - 1):
            p = px[row + x]
            if abs(p - px[row + x + 1]) > EDGE or abs(p - px[nxt + x]) > EDGE:
                edges += 1
                if edges >= MIN_EDGES:
                    break
        if edges >= MIN_EDGES:
            run = 0
            continue
        if run == 0:
            start = y
        run += 1
        if run > best:
            best, best_at = run, start
    pct = 100.0 * best / max(bottom - top, 1)
    return round(pct, 1), best_at * SCALE, (best_at + best) * SCALE


def layout_metrics(px: bytes, safe: dict) -> tuple[float, float, int, int]:
    """(top margin %, tallest gap between two filled rows %, gap top px, gap bottom px), as percents of the safe height.
    Mitch, 2026-12-19: the Novo video had its text spread far apart and a blank top strip; both look wrong even when
    the tallest empty band is under the limit. The top margin is the empty stretch above the first filled row; the gap
    is the tallest empty stretch BETWEEN filled rows (margins excluded)."""
    w, h = W // SCALE, H // SCALE
    top, bottom = safe["top"] // SCALE, (H - safe["bottom"]) // SCALE
    left, right = safe["left"] // SCALE, (W - safe["right"]) // SCALE
    filled = []
    for y in range(top, bottom):
        row, nxt = y * w, min(y + 1, h - 1) * w
        edges = 0
        for x in range(left, right - 1):
            p = px[row + x]
            if abs(p - px[row + x + 1]) > EDGE or abs(p - px[nxt + x]) > EDGE:
                edges += 1
                if edges >= MIN_EDGES:
                    break
        filled.append(edges >= MIN_EDGES)
    if not any(filled):
        return 100.0, 0.0, 0, 0
    first = filled.index(True)
    last = len(filled) - 1 - filled[::-1].index(True)
    best, run, start, best_at = 0, 0, 0, 0
    for i in range(first, last + 1):
        if filled[i]:
            run = 0
            continue
        if run == 0:
            start = i
        run += 1
        if run > best:
            best, best_at = run, start
    n = max(len(filled), 1)
    return (round(100.0 * first / n, 1), round(100.0 * best / n, 1),
            (top + best_at) * SCALE, (top + best_at + best) * SCALE)


def scene_middles(job: str | None, video: Path) -> list[float]:
    if job:
        t = ROOT / "assets" / job / "timing.json"
        n = ROOT / "assets" / job / "narration.json"
        if n.exists() and not t.exists():           # Shorts: scene times before the final speed-up
            k = speed()
            return [round((sc["start"] + sc["end"]) / 2 / k, 2) for sc in json.loads(n.read_text())["scenes"]]
        if t.exists():
            secs, out, at = json.loads(t.read_text())["scene_seconds"], [], 0.0
            for s in secs:
                out.append(round(at + s / 2, 2))
                at += s
            return out
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True, check=True)
    dur = float(r.stdout.strip())
    return [round(x + 1.5, 2) for x in range(0, int(dur - 1), 3)]


def brand(root: Path = ROOT) -> dict:
    return json.loads((root / "templates" / "brand.json").read_text())


def speed(root: Path = ROOT) -> float:
    return float((brand(root).get("final_speed") or {}).get("factor", 1.0)) or 1.0


def safe_px(b: dict) -> dict:
    """safe_zone_px (affiliate) or safe_zone percents (Shorts), as pixels."""
    if "safe_zone_px" in b:
        return b["safe_zone_px"]
    z = b["safe_zone"]
    return {"top": round(H * z["top_percent"] / 100), "bottom": round(H * z["bottom_percent"] / 100),
            "left": round(W * z["left_percent"] / 100), "right": round(W * z["right_percent"] / 100)}


def check(video: Path, job: str | None = None, root: Path = ROOT) -> dict:
    b = brand(root)
    safe = safe_px(b)
    warn_at = float((b.get("composition") or {}).get("max_empty_band_percent", WARN_PERCENT))
    scenes = []
    for i, t in enumerate(scene_middles(job, video), 1):
        gray = frame_gray(video, t)
        pct, a, b = empty_band(gray, safe)
        top_m, gap, g0, g1 = layout_metrics(gray, safe)
        level = "fail" if pct > FAIL_PERCENT else "warn" if pct > warn_at else "ok"
        # Even, tight spacing (Mitch, 2026-12-19): a blank top strip or a wide hole between elements fails too
        # (a chart scene fills its own frame, so only its hole counts).
        why = []
        if top_m > TOP_FAIL or gap > GAP_FAIL:
            level = "fail"
        elif top_m > TOP_WARN or gap > GAP_WARN:
            level = level if level == "fail" else "warn"
        if top_m > TOP_WARN:
            why.append(f"{top_m:g}% blank above the first element")
        if gap > GAP_WARN:
            why.append(f"{gap:g}% gap between elements (y {g0}-{g1} px)")
        scenes.append({"scene": i, "at_s": t, "empty_percent": pct, "band_px": [a, b], "level": level,
                       "top_margin_percent": top_m, "max_gap_percent": gap, "why": why})
    worst = max(scenes, key=lambda s: s["empty_percent"]) if scenes else None
    res = {"ok": all(s["level"] != "fail" for s in scenes), "warn_percent": warn_at, "fail_percent": FAIL_PERCENT,
           "worst": worst, "scenes": scenes}
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job")
    ap.add_argument("--video")
    a = ap.parse_args(argv)
    if not (a.job or a.video):
        ap.error("--job or --video")
    video = Path(a.video) if a.video else ROOT / "output" / f"{a.job}.mp4"
    res = check(video, a.job)
    for s in res["scenes"]:
        print(f"scene {s['scene']:>2} at {s['at_s']:>5.1f}s: {s['empty_percent']:>5.1f}% empty "
              f"(y {s['band_px'][0]}-{s['band_px'][1]} px), top blank {s['top_margin_percent']:g}%, widest gap "
              f"{s['max_gap_percent']:g}% {s['level'].upper() if s['level'] != 'ok' else 'ok'}" + (f" ({'; '.join(s['why'])})" if s["why"] else ""))
    if a.job:
        (ROOT / "output").mkdir(exist_ok=True)
        (ROOT / "output" / f"{a.job}.space.json").write_text(json.dumps(res, indent=1) + "\n")
    w = res["worst"]
    print(("OK" if res["ok"] else "FAIL") + (f": worst scene {w['scene']} is {w['empty_percent']}% empty "
          f"(limit {res['warn_percent']:g}%, fail above {FAIL_PERCENT}%)" if w else ""))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
