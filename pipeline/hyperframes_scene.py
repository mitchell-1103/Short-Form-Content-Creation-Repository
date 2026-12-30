"""HyperFrames text animations (Mitch, 2026-12-26): kinetic-text scenes made with HyperFrames (HeyGen, Apache-2.0, free,
no account, no API key). A scene is a small HTML page whose GSAP timeline HyperFrames renders frame by frame in headless
Chrome and encodes with ffmpeg. We turn the video back into 1200x800 RGBA frames (rounded panel like every library
scene), so the editor places, times and checks it exactly like the other animation-library scenes.

Pinned in tools/hyperframes/package.json (npm ci). If Node, the package or Chrome is missing, `render_frames` raises and
the editor falls back to another scene with a warning (same path as any failing library scene), so a video never breaks
because of this bonus visual.

Three looks (slam, sweep, rise) are picked by job and by what already ran, so a video never repeats one.
Headline cutouts (article screenshots) enter with a HyperFrames motion too (flip, wipe, drop), see `cutout_intro`.
Scene kinds (anim_library.HF_KINDS):
  hf_price  the company name, then the share price counting to the price the voice says (last close from the real closes).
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
#root{position:relative;width:1200px;height:800px;overflow:hidden;__BG__}
.c{position:absolute;left:0;width:1200px;text-align:center;white-space:nowrap}
#co{top:112px;font:800 96px/1 M;color:#fff;letter-spacing:-2px}
#bar{position:absolute;left:450px;top:252px;width:300px;height:8px;border-radius:4px;background:__COLOR__;transform-origin:left}
#val{top:308px;font:800 __VALPX__px/1 M;color:__COLOR__;letter-spacing:-6px}
#lab{top:586px;font:700 46px/1 I;color:#c9ccd6}
#sw{position:absolute;top:-100px;left:-400px;width:260px;height:1000px;background:linear-gradient(90deg,transparent,rgba(255,255,255,.16),transparent);transform:rotate(18deg);opacity:0}
__CSS__
</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="__DUR__" data-width="1200" data-height="800">
<div id="sw" class="clip" data-start="0" data-duration="__DUR__" data-track-index="5"></div>
<div id="co" class="c clip" data-start="0" data-duration="__DUR__" data-track-index="0">__COMPANY__</div>
<div id="bar" class="clip" data-start="0" data-duration="__DUR__" data-track-index="1"></div>
<div id="val" class="c clip" data-start="0" data-duration="__DUR__" data-track-index="2"></div>
<div id="lab" class="c clip" data-start="0" data-duration="__DUR__" data-track-index="3">__LABEL__</div>
</div>
<script>
const tl=gsap.timeline({paused:true});
const reach=__REACH__, target=__TARGET__, dec=__DEC__, pre="__PRE__", suf="__SUF__";
const o={v:0}, val=document.getElementById("val");
const show=()=>{val.textContent=pre+o.v.toLocaleString("en-US",{minimumFractionDigits:dec,maximumFractionDigits:dec})+suf};
show();
const count=(at)=>tl.to(o,{v:target,duration:Math.max(.3,reach-at),ease:"power2.out",onUpdate:show},at);
__JS__
window.__timelines["main"]=tl;tl.seek(0);
</script></body></html>"""

# Three looks (Mitch, 2026-12-26: variety, never repetitive). Each one is the same four elements (name, bar, number, label)
# laid out in the same place, so spacing and the no-touch rule hold for every look; only the motion and finish differ.
LOOKS = {
    "slam": dict(bg="background:linear-gradient(160deg,#1b2250 0%,#0f1328 70%)", css="", js="""
tl.fromTo("#co",{opacity:0,y:-70,scale:.7},{opacity:1,y:0,scale:1,duration:.45,ease:"back.out(2.2)"},0);
tl.fromTo("#bar",{scaleX:0},{scaleX:1,duration:.4,ease:"power3.out"},.15);
tl.fromTo("#val",{opacity:0,scale:.6},{opacity:1,scale:1,duration:.35,ease:"back.out(2)"},.2);
count(.2);
tl.fromTo("#lab",{opacity:0,y:30},{opacity:1,y:0,duration:.4,ease:"power3.out"},Math.max(.5,reach-.1));"""),
    "sweep": dict(bg="background:radial-gradient(circle at 20% 15%,#243a7a 0%,#10162f 62%)", css="#co{color:#e8ecff;letter-spacing:6px;text-transform:uppercase;font-size:84px}", js="""
tl.fromTo("#co",{opacity:0,x:-520},{opacity:1,x:0,duration:.5,ease:"expo.out"},0);
tl.fromTo("#bar",{scaleX:0},{scaleX:1,duration:.5,ease:"expo.out"},.1);
tl.fromTo("#val",{opacity:0,x:560},{opacity:1,x:0,duration:.55,ease:"expo.out"},.12);
count(.12);
tl.fromTo("#sw",{opacity:1,x:0},{x:1900,duration:.9,ease:"power2.inOut"},.1);
tl.fromTo("#lab",{opacity:0,x:-80},{opacity:1,x:0,duration:.4,ease:"power3.out"},Math.max(.5,reach-.1));"""),
    "rise": dict(bg="background:radial-gradient(circle at 80% 90%,#3a2a6e 0%,#120f2a 65%)", css="#lab{background:rgba(255,255,255,.1);border-radius:40px;padding:14px 34px;left:50%;width:auto;transform:translateX(-50%);font-size:40px}#bar{display:none}", js="""
tl.fromTo("#co",{opacity:0,y:90,letterSpacing:"28px"},{opacity:1,y:0,letterSpacing:"-2px",duration:.6,ease:"power4.out"},0);
tl.fromTo("#val",{opacity:0,y:140,rotationX:60,transformPerspective:900},{opacity:1,y:0,rotationX:0,duration:.5,ease:"power4.out"},.12);
count(.12);
tl.fromTo("#lab",{opacity:0,scale:.5},{opacity:1,scale:1,duration:.4,ease:"back.out(2.4)"},Math.max(.5,reach-.1));"""),
}
LOOK_NAMES = tuple(LOOKS)

# The hook (Mitch, 2026-12-16/26, permanent): the number is on screen and exact from the very first frame, never blank and
# never counting through other values (Nike job-0012: "-3.62% at 0.5 s" in the hook, then -6.65%). So in the hook the
# page starts in its final state; the only motion is a quick scale punch on the number.
HOLD = dict(bg="background:radial-gradient(circle at 50% 42%,#2a2f6a 0%,#10142e 60%,#0b0e22 100%)", css="""
.fx{position:absolute;pointer-events:none}
.ring{left:600px;top:392px;width:520px;height:520px;margin:-260px 0 0 -260px;border-radius:50%;border:5px solid #5a67d8;opacity:0}
.bar{bottom:0;width:30px;border-radius:8px 8px 0 0;background:__COLOR__;opacity:.2}
.bar.t{bottom:auto;top:0;border-radius:0 0 8px 8px}""", js="""
o.v=target; show();
tl.set(["#co","#val","#lab","#bar"],{opacity:1,x:0,y:0,scale:1,scaleX:1},0);
tl.fromTo("#val",{scale:1.1},{scale:1,duration:.35,ease:"power3.out"},0);
/* epic but quiet: the number never moves after frame 1; only dark, low-opacity decoration behind it breathes */
const root=document.getElementById("root"), mk=(c)=>{const e=document.createElement("div");e.className="fx "+c;root.insertBefore(e,root.firstChild);return e};
for(let i=0;i<3;i++){const r=mk("ring");
  tl.fromTo(r,{scale:.35,opacity:.28},{scale:1.9,opacity:0,duration:1.5,ease:"power1.out",repeat:2,repeatDelay:0},i*.5);}
const N=24;
for(let i=0;i<N;i++){const t=i%2===0, b=mk("bar"+(t?" t":"")), h=24+((i*37)%52);
  b.style.left=(24+i*47)+"px"; b.style.height=h+"px";
  tl.fromTo(b,{height:h*.4},{height:h*1.6,duration:.7+((i*13)%5)/10,ease:"sine.inOut",yoyo:true,repeat:3},((i*7)%10)/20);}""")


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


def stat_page(data: dict, source: str = "") -> str:
    """One page for every HyperFrames number scene: name, number counting to the spoken value, label."""
    look = HOLD if data.get("hold") else LOOKS[data.get("look", "slam")]
    big = len(f"{data['pre']}{data['target']}{data['suf']}") > 7
    rep = {"__BG__": look["bg"], "__CSS__": look["css"], "__JS__": look["js"], "__COLOR__": data["color"],
           "__VALPX__": "170" if big else "220", "__DUR__": f"{data['total']:.3f}", "__COMPANY__": html.escape(data["company"]),
           "__LABEL__": html.escape(data["label"]), "__REACH__": f"{data['reach']:.3f}", "__TARGET__": f"{data['target']}",
           "__DEC__": str(data["decimals"]), "__PRE__": data["pre"], "__SUF__": data["suf"]}
    page = PAGE
    for k in ("__JS__", "__CSS__", "__BG__"):   # the look first, its own placeholders next
        page = page.replace(k, rep[k])
    for k, v in rep.items():
        page = page.replace(k, v)
    return page


def render_frames(kind: str, data: dict, source: str, total_s: float, fonts: dict, fps: int = FPS) -> list[Image.Image]:
    """RGBA frames (1200x800, rounded panel) of one HyperFrames scene."""
    if kind not in ("hf_stat", "hf_price"):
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


# ----------------------------------------------------------------------------- headline cutout entrances
# The article headline cutout (a 1080x1920 transparent layer) used to fade in. HyperFrames now plays it in with a short
# motion. Every look stays INSIDE the cutout's own box (scale only shrinks toward it, flips are pre-shrunk), so the safe
# zone, the centred column and the no-overlap checks that run on the final box hold for every frame, and a runtime check
# (`check_inside`) refuses any frame that would leave it.
CUTOUT_PAGE = r"""<!doctype html><html><head><meta charset="UTF-8"/><meta name="viewport" content="width=1080, height=1920"/>
<script src="gsap.min.js"></script>
<style>*{margin:0;padding:0}html,body{width:1080px;height:1920px;overflow:hidden;background:transparent}
#root{position:relative;width:1080px;height:1920px;background:transparent}
#ov{position:absolute;left:0;top:0;width:1080px;height:1920px;transform-origin:__OX__px __OY__px}
#sh{position:absolute;left:0;top:0;width:1080px;height:1920px;opacity:0;transform-origin:__OX__px __OY__px;
 background:linear-gradient(100deg,transparent 35%,rgba(255,255,255,.55) 50%,transparent 65%);mix-blend-mode:soft-light}</style></head><body>
<div id="root" data-composition-id="main" data-start="0" data-duration="__DUR__" data-width="1080" data-height="1920">
<img id="ov" class="clip" src="ov.png" data-start="0" data-duration="__DUR__" data-track-index="0"/></div>
<script>const tl=gsap.timeline({paused:true});
__JS__
window.__timelines["main"]=tl;tl.seek(0);</script></body></html>"""

CUTOUT_LOOKS = {
    "flip": 'tl.fromTo("#ov",{opacity:0,scale:.9,rotationX:48,transformPerspective:2600},{opacity:1,scale:1,rotationX:0,duration:__DUR__,ease:"power3.out"},0);',
    "wipe": 'tl.fromTo("#ov",{clipPath:"inset(0 100% 0 0)",scale:.97,opacity:.4},{clipPath:"inset(0 0% 0 0)",scale:1,opacity:1,duration:__DUR__,ease:"expo.out"},0);',
    "drop": 'tl.fromTo("#ov",{opacity:0,scale:.82,rotation:-2.2},{opacity:1,scale:1,rotation:0,duration:__DUR__,ease:"power4.out"},0);',
}
CUTOUT_LOOK_NAMES = tuple(CUTOUT_LOOKS)
CUT_W, CUT_H = 1080, 1920


class CutoutError(RuntimeError):
    """A cutout entrance frame would leave the cutout's own box (never shipped)."""


def check_inside(frames: list[Image.Image], box: tuple, tol: float = 8.0) -> None:
    import numpy as np
    x0, y0, x1, y1 = box
    for i, fr in enumerate(frames):
        a = np.asarray(fr)[..., 3]
        rows, cols = np.where(a.max(axis=1) > 40)[0], np.where(a.max(axis=0) > 40)[0]
        if len(rows) and (cols.min() < x0 - tol or cols.max() + 1 > x1 + tol or rows.min() < y0 - tol or rows.max() + 1 > y1 + tol):
            raise CutoutError(f"entrance frame {i} leaves the cutout box")


def cutout_intro(overlay: Image.Image, box: tuple, look: str, seconds: float = 0.4, fps: int = FPS) -> list[Image.Image]:
    """Full-frame RGBA frames of the cutout entering (it ends exactly on the cutout itself)."""
    if look not in CUTOUT_LOOKS:
        raise ValueError(look)
    dur = max(0.2, seconds)
    ox, oy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    with tempfile.TemporaryDirectory() as td:
        proj, out = Path(td) / "p", Path(td) / "out.webm"
        proj.mkdir()
        shutil.copy(_gsap(), proj / "gsap.min.js")
        overlay.convert("RGBA").save(proj / "ov.png")
        page = CUTOUT_PAGE
        for k, v in {"__JS__": CUTOUT_LOOKS[look], "__DUR__": f"{dur:.3f}", "__OX__": f"{ox:.0f}", "__OY__": f"{oy:.0f}"}.items():
            page = page.replace(k, v)
        (proj / "index.html").write_text(page)
        (proj / "hyperframes.json").write_text(json.dumps({}))
        env = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "HYPERFRAMES_SKIP_SKILLS": "1"}
        r = subprocess.run([*binary(), "render", str(proj), "-o", str(out), "--format", "webm", "--fps", str(fps), "--quiet"],
                           capture_output=True, text=True, timeout=240, env=env, cwd=td)
        if r.returncode != 0 or not out.exists():
            raise RuntimeError(f"HyperFrames render failed: {(r.stderr or r.stdout)[-300:]}")
        raw = subprocess.run(["ffmpeg", "-v", "error", "-c:v", "libvpx-vp9", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "rgba", "-"],
                             capture_output=True, timeout=120)
        if raw.returncode != 0:
            raise RuntimeError("ffmpeg could not read the HyperFrames cutout video")
    step = CUT_W * CUT_H * 4
    frames = [Image.frombytes("RGBA", (CUT_W, CUT_H), raw.stdout[i:i + step]) for i in range(0, len(raw.stdout) - step + 1, step)]
    if len(frames) < 3:
        raise RuntimeError("HyperFrames produced no cutout frames")
    frames[-1] = overlay.convert("RGBA")   # lands exactly on the real cutout
    check_inside(frames, box)
    return frames


def stat_data(company: str, move_percent: float, spoken: float, decimals: int, reach: float, label: str, look: str = "slam") -> dict:
    """`spoken` is the number the voice says (rounding allowed), so the number on screen is the number heard."""
    up = move_percent >= 0
    return {"company": company, "target": abs(spoken), "pre": "+" if up else "-", "suf": "%", "decimals": decimals, "reach": reach,
            "label": label, "look": look, "color": "#5fe0b4" if up else "#ff5470"}


def price_data(company: str, spoken: float, decimals: int, reach: float, look: str = "slam") -> dict:
    return {"company": company, "target": spoken, "pre": "$", "suf": "", "decimals": decimals, "reach": reach,
            "label": "share price", "look": look, "color": "#7fb2ff"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sample", required=True, help="write a sample MP4 (every HyperFrames scene and look, sample data)")
    a = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import price_chart as pc
    fonts = pc.ensure_fonts()
    out, parts = Path(a.sample), []
    with tempfile.TemporaryDirectory() as td:
        cases = [("hf_stat", stat_data("Nike", -6.65, 6.65, 2, 1.4, "price move", look)) for look in LOOK_NAMES]
        cases += [("hf_price", price_data("Micron", 860, 0, 1.4, look)) for look in LOOK_NAMES]
        for n, (kind, d) in enumerate(cases):
            for i, f in enumerate(render_frames(kind, d, "sample", 3.0, fonts)):
                f.convert("RGB").save(Path(td) / f"{n:02d}{i:04d}.png")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(FPS), "-pattern_type", "glob", "-i", f"{td}/*.png", "-pix_fmt", "yuv420p", str(out)], check=True)
    print(f"{out}: {len(cases)} scenes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
