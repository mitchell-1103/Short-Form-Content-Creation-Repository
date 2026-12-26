"""HyperFrames text animations (Mitch, 2026-12-26): kinetic-text scenes made with HyperFrames (HeyGen, Apache-2.0, free,
no account, no API key). A scene is a small HTML page whose GSAP timeline HyperFrames renders frame by frame in headless
Chrome and encodes with ffmpeg. We turn the video back into 1200x800 RGBA frames (rounded panel like every library
scene), so the editor places, times and checks it exactly like the other animation-library scenes.

Pinned in tools/hyperframes/package.json (npm ci). If Node, the package or Chrome is missing, `render_frames` raises and
the editor falls back to another scene with a warning (same path as any failing library scene), so a video never breaks
because of this bonus visual.

Scene kinds (anim_library.HF_KINDS):
  hf_stat   the company name slams in, then the move percent counts to the exact number the voice says (reach second),
            red for a drop, green for a rise, with a short label. Only with topic.json move_percent and the voice saying it.

    python pipeline/hyperframes_scene.py --sample /tmp/hf_stat.mp4        # preview with sample data
"""
from __future__ import annotations

import argparse
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parent.parent
TOOL = REPO / "tools" / "hyperframes"
PINNED = "0.10.75"
SIZE = (1200, 800)
FPS = 30
RADIUS = 36

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="UTF-8"/><meta name="viewport" content="width=1200, height=800"/>
<script src="gsap.min.js"></script>
<style>
@font-face{font-family:M;src:url('M.ttf');font-weight:800}
@font-face{font-family:I;src:url('I.ttf');font-weight:700}
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1200px;height:800px;overflow:hidden;background:#0f1328}
#root{position:relative;width:1200px;height:800px;background:linear-gradient(160deg,#1b2250 0%,#0f1328 70%);overflow:hidden}
.c{position:absolute;left:0;width:1200px;text-align:center;white-space:nowrap}
#co{top:112px;font:800 96px/1 M;color:#fff;letter-spacing:-2px}
#bar{position:absolute;left:450px;top:252px;width:300px;height:8px;border-radius:4px;background:__COLOR__;transform-origin:left}
#val{top:308px;font:800 220px/1 M;color:__COLOR__;letter-spacing:-6px}
#lab{top:586px;font:700 46px/1 I;color:#c9ccd6}
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="__DUR__" data-width="1200" data-height="800">
<div id="co" class="c clip" data-start="0" data-duration="__DUR__" data-track-index="0">__COMPANY__</div>
<div id="bar" class="clip" data-start="0" data-duration="__DUR__" data-track-index="1"></div>
<div id="val" class="c clip" data-start="0" data-duration="__DUR__" data-track-index="2">__START__</div>
<div id="lab" class="c clip" data-start="0" data-duration="__DUR__" data-track-index="3">__LABEL__</div>
</div>
<script>
const tl=gsap.timeline({paused:true});
const reach=__REACH__, target=__TARGET__, dec=__DEC__, sign="__SIGN__";
tl.fromTo("#co",{opacity:0,y:-70,scale:.7},{opacity:1,y:0,scale:1,duration:.45,ease:"back.out(2.2)"},0);
tl.fromTo("#bar",{scaleX:0},{scaleX:1,duration:.4,ease:"power3.out"},.15);
tl.fromTo("#val",{opacity:0,scale:.6},{opacity:1,scale:1,duration:.35,ease:"back.out(2)"},.2);
const o={v:0};
tl.to(o,{v:target,duration:Math.max(.3,reach-.2),ease:"power2.out",onUpdate:()=>{document.getElementById("val").textContent=sign+o.v.toFixed(dec)+"%"}},.2);
tl.fromTo("#lab",{opacity:0,y:30},{opacity:1,y:0,duration:.4,ease:"power3.out"},Math.max(.5,reach-.1));
window.__timelines["main"]=tl;tl.seek(0);
</script></body></html>"""


def binary() -> list[str]:
    local = TOOL / "node_modules" / ".bin" / "hyperframes"
    if local.exists():
        return [str(local)]
    if shutil.which("npx"):
        return ["npx", "--yes", f"hyperframes@{PINNED}"]
    raise RuntimeError("HyperFrames needs Node 22+ (tools/hyperframes: npm ci)")


def _gsap() -> Path:
    for base in (TOOL / "node_modules" / "hyperframes" / "dist" / "vendor" / "npm",):
        hits = sorted(base.glob("gsap@*/dist/gsap.min.js"))
        if hits:
            return hits[-1]
    raise RuntimeError("HyperFrames' bundled GSAP not found (npm ci in tools/hyperframes)")


def stat_page(data: dict, source: str) -> str:
    up = data["value"] >= 0
    page = PAGE
    rep = {"__COLOR__": "#5fe0b4" if up else "#ff5470", "__DUR__": f"{data['total']:.3f}", "__COMPANY__": html.escape(data["company"]),
           "__START__": "", "__LABEL__": html.escape(data["label"]),            "__REACH__": f"{data['reach']:.3f}", "__TARGET__": f"{abs(data['value'])}", "__DEC__": str(data["decimals"]),
           "__SIGN__": ("+" if up else "-")}
    for k, v in rep.items():
        page = page.replace(k, v)
    return page


def render_frames(kind: str, data: dict, source: str, total_s: float, fonts: dict, fps: int = FPS) -> list[Image.Image]:
    """RGBA frames (1200x800, rounded panel) of one HyperFrames scene."""
    if kind != "hf_stat":
        raise ValueError(kind)
    data = {**data, "total": total_s}
    gsap = _gsap()
    with tempfile.TemporaryDirectory() as td:
        proj, out = Path(td) / "p", Path(td) / "out.mp4"
        proj.mkdir()
        shutil.copy(gsap, proj / "gsap.min.js")
        shutil.copy(fonts["Montserrat-ExtraBold.ttf"], proj / "M.ttf")
        shutil.copy(fonts["Inter-Bold.ttf"], proj / "I.ttf")
        (proj / "index.html").write_text(stat_page(data, source))
        (proj / "hyperframes.json").write_text(json.dumps({}))
        env = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "HYPERFRAMES_SKIP_SKILLS": "1"}
        r = subprocess.run([*binary(), "render", str(proj), "-o", str(out), "--fps", str(fps), "--quality", "delivery", "--quiet"],
                           capture_output=True, text=True, timeout=240, env=env, cwd=td)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError(f"HyperFrames render failed: {(r.stderr or r.stdout)[-300:]}")
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-vf", f"scale={SIZE[0]}:{SIZE[1]}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True, timeout=120)
        if raw.returncode != 0:
            raise RuntimeError("ffmpeg could not read the HyperFrames video")
    step = SIZE[0] * SIZE[1] * 3
    mask = Image.new("L", SIZE, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SIZE[0] - 1, SIZE[1] - 1), RADIUS, fill=255)
    frames = []
    for i in range(0, len(raw.stdout) - step + 1, step):
        im = Image.frombytes("RGB", SIZE, raw.stdout[i:i + step]).convert("RGBA")
        im.putalpha(mask)
        frames.append(im)
    if len(frames) < 2:
        raise RuntimeError("HyperFrames produced no frames")
    return frames


def stat_data(company: str, move_percent: float, spoken: float, decimals: int, reach: float, label: str) -> dict:
    """`spoken` is the number the voice says (rounding allowed), so the number on screen is the number heard."""
    sign = -1 if move_percent < 0 else 1
    return {"company": company, "value": sign * spoken, "decimals": decimals, "reach": reach, "label": label}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sample", required=True, help="write a sample MP4 (hf_stat with sample data)")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import price_chart as pc
    fonts = pc.ensure_fonts()
    fr = render_frames("hf_stat", stat_data("Nike", -6.65, 6.65, 2, 1.4, "in one day"), "Yahoo Finance price history", 3.0, fonts)
    first = Path(a.sample)
    with tempfile.TemporaryDirectory() as td:
        for i, f in enumerate(fr):
            f.convert("RGB").save(Path(td) / f"{i:04d}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-i", f"{td}/%04d.png", "-pix_fmt", "yuv420p", str(first)], check=True)
    print(f"{first}: {len(fr)} frames")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
