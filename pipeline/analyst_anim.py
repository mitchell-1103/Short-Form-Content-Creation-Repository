"""Animated analyst scene (Mitch, 2026-12-18): a cartoon analyst talks, a speech bubble counts up
"NN% of analysts rate <company> a <step>", and Yahoo Finance's five-step scale grows under it.

It replaces the still scale card (analyst_card.py) as a "spotlight" when the script has the analyst tip.
Everything is drawn in HTML/SVG and captured frame by frame with Chromium (already used for article
screenshots and logos), so no new tool or site is needed; the clip is our own work and free to use.

Sync (the number on screen is the number the narrator says): the counter reaches its final value at
`reach_s`, the editor sets that to the moment the voice says the percentage. Numbers come only from
topic.json helpful_data.analysts (source "Yahoo Finance analyst ratings").

    python pipeline/analyst_anim.py --job job-0005 --out /tmp/anim     # writes frames + a contact sheet
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyst_card  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SIZE = (1200, 800)
FPS = 30
STEP_COLORS = {"Strong sell": "#ff7b7b", "Sell": "#ffa27b", "Hold": "#c9ccd6", "Buy": "#8fe3c0", "Strong buy": "#5fe0b4"}

HTML = r"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{font-family:M;src:url('%(head)s');font-weight:800}
@font-face{font-family:I;src:url('%(body)s');font-weight:500}
@font-face{font-family:I;src:url('%(bold)s');font-weight:700}
html,body{margin:0;background:transparent}
#panel{position:absolute;left:0;top:0;width:1200px;height:800px;border-radius:36px;overflow:hidden;
 background:linear-gradient(160deg,#1b2250 0%%,#0f1328 70%%);box-shadow:inset 0 0 0 3px rgba(255,255,255,.12)}
#grid{position:absolute;inset:0;opacity:.07;background-image:linear-gradient(#fff 1px,transparent 1px),linear-gradient(90deg,#fff 1px,transparent 1px);background-size:60px 60px}
#fig{position:absolute;left:30px;top:30px;width:340px;height:460px}
#bubble{position:absolute;left:400px;top:44px;width:740px;height:410px;background:#fff;border-radius:44px;
 box-shadow:0 10px 30px rgba(0,0,0,.35);transform-origin:0%% 60%%}
#tail{position:absolute;left:-34px;top:170px;width:0;height:0;border-top:34px solid transparent;border-bottom:34px solid transparent;border-right:46px solid #fff}
#num{position:absolute;left:46px;top:14px;font:800 170px/1 M;color:#0b8f66;letter-spacing:-4px;white-space:nowrap}
#num small{font-size:96px;margin-left:6px}
#track{position:absolute;left:46px;top:196px;width:648px;height:26px;border-radius:13px;background:#e3e7f3;overflow:hidden}
#fill{height:100%%;width:0;border-radius:13px;background:linear-gradient(90deg,#27c999,#0b8f66)}
#of{position:absolute;left:46px;top:240px;width:650px;font:700 40px/1.12 I;color:#0f1328}
#pill{position:absolute;left:46px;top:340px;padding:6px 26px;border-radius:30px;font:800 40px/1.25 M;color:#0f1328;white-space:nowrap}
#bars{position:absolute;left:0;top:490px;width:1200px;height:260px}
.col{position:absolute;width:200px;text-align:center}
.bar{position:absolute;left:0;bottom:44px;width:200px;border-radius:16px;background:#2a3050}
.pct{position:absolute;width:200px;text-align:center;font:800 44px/1 M;color:#fff}
.lab{position:absolute;width:200px;text-align:center;font:700 30px/1 I;color:#c9ccd6;bottom:2px}
#src{position:absolute;left:0;width:1200px;top:760px;text-align:center;font:500 24px/1 I;color:#8a90a8}
</style></head><body><div id="panel"><div id="grid"></div>
<svg id="fig" viewBox="0 0 340 460"><g id="all">
 <path d="M10 460 C10 350 70 300 170 300 C270 300 330 350 330 460Z" fill="#2f4cb3"/>
 <path d="M128 300 L170 392 L212 300Z" fill="#fff"/>
 <path d="M162 330 L178 330 L186 398 L170 420 L154 398Z" fill="#ffd84d"/>
 <rect x="146" y="262" width="48" height="50" rx="14" fill="#e8b48e"/>
 <g id="head">
  <ellipse cx="86" cy="196" rx="14" ry="22" fill="#e8b48e"/><ellipse cx="254" cy="196" rx="14" ry="22" fill="#e8b48e"/>
  <circle cx="170" cy="190" r="86" fill="#f2c6a0"/>
  <path d="M82 178 C80 100 130 82 172 84 C220 84 262 104 258 178 C240 140 210 128 170 128 C130 128 100 140 82 178Z" fill="#2b2233"/>
  <g id="eyes"><circle cx="138" cy="190" r="9" fill="#1b1730"/><circle cx="202" cy="190" r="9" fill="#1b1730"/></g>
  <g fill="none" stroke="#1b1730" stroke-width="7"><rect x="104" y="166" width="68" height="52" rx="18"/><rect x="168" y="166" width="68" height="52" rx="18"/><path d="M172 188 H168"/></g>
  <path d="M112 150 Q138 138 164 148 M176 148 Q202 138 228 150" stroke="#2b2233" stroke-width="8" fill="none" stroke-linecap="round"/>
  <ellipse id="mouth" cx="170" cy="244" rx="22" ry="5" fill="#8b2c3b"/>
 </g></g></svg>
<div id="bubble"><div id="tail"></div><div id="num">0<small>%%</small></div><div id="track"><div id="fill"></div></div>
 <div id="of">of analysts rate %(company)s</div><div id="pill"></div></div>
<div id="bars"></div><div id="src">Source: %(source)s</div></div>
<script>
const D=%(data)s;
const ease=x=>1-Math.pow(1-Math.min(1,Math.max(0,x)),3);
const back=x=>{x=Math.min(1,Math.max(0,x));const c=1.0;return 1+(c+1)*Math.pow(x-1,3)+c*Math.pow(x-1,2)};
const $=id=>document.getElementById(id);
const mx=Math.max(...D.rows.map(r=>r.pct),1);
const bars=$('bars');
D.rows.forEach((r,i)=>{const x=(1200-(5*200+4*12))/2+i*212;
 bars.insertAdjacentHTML('beforeend',`<div class="col" style="left:${x}px;top:0;height:260px"><div class="bar" id="b${i}"></div><div class="pct" id="p${i}"></div><div class="lab" style="color:${r.hi?'#ffd84d':'#c9ccd6'}">${r.label}</div></div>`)});
$('pill').textContent='a '+D.top.label; $('pill').style.background=D.top.color;
function setT(t){
 $('pill').style.top=($('of').offsetTop+$('of').offsetHeight+10)+'px';
 // analyst: bounce in, idle bob, blink, talks from 0.35 s until just after the number lands
 const a=back(t/0.45); $('all').setAttribute('transform',`translate(0,${(1-a)*60+Math.sin(t*3.2)*3})`);
 $('fig').style.opacity=Math.min(1,t/0.2);
 const talk=t>0.35&&t<D.reach+0.9; const m=talk?5+13*Math.abs(Math.sin(t*15)):5;
 $('mouth').setAttribute('ry',m); $('mouth').setAttribute('rx',talk?18+6*Math.abs(Math.sin(t*15+1)):24);
 const bl=(t%%2.6)>2.5?0.1:1; $('eyes').setAttribute('transform',`translate(0,190) scale(1,${bl}) translate(0,-190)`);
 $('head').setAttribute('transform',`rotate(${Math.sin(t*2.1)*2.2} 170 280)`);
 // speech bubble pops
 const b=Math.max(0,back((t-0.25)/0.4)); $('bubble').style.transform=`scale(${b})`; $('bubble').style.opacity=t<0.25?0:1;
 // counter
 const k=ease((t-0.45)/Math.max(0.2,D.reach-0.45)); const v=Math.round(D.pct*k);
 const pulse=t>=D.reach?1+0.12*Math.sin(Math.min(1,(t-D.reach)/0.4)*Math.PI):1;
 $('num').innerHTML=v+'<small>%%</small>'; $('num').style.transform=`scale(${pulse})`; $('num').style.transformOrigin='0 60%%';
 $('fill').style.width=(D.pct*k)+'%%';
 const pill=t<D.reach?0:back((t-D.reach)/0.35); $('pill').style.transform=`scale(${pill})`; $('pill').style.transformOrigin='0 50%%';
 // scale bars grow one by one
 D.rows.forEach((r,i)=>{const g=ease((t-0.5-i*0.1)/0.55); const h=Math.max(26,150*r.pct/mx)*g;
  const el=$('b'+i); el.style.height=h+'px'; el.style.background=r.hi?r.color:'#2a3050';
  el.style.boxShadow=r.hi&&t>=D.reach?'0 0 0 6px #ffd84d':'none';
  const p=$('p'+i); p.style.bottom=(h+260-260+14)+'px'; p.style.opacity=g>0.2?1:0; p.textContent=Math.round(r.pct*Math.min(1,g))+'%%'; p.style.top='auto';p.style.bottom=(h+54)+'px';
  p.style.color=r.hi?'#ffd84d':'#fff'; p.style.fontSize=(r.hi?56:44)+'px'});
}
</script></body></html>"""


def build_html(rows, company: str, source: str, reach_s: float, fonts: dict) -> str:
    top = next(r for r in rows if r[3])
    data = {"rows": [{"label": l, "pct": p, "color": c, "hi": h} for l, p, c, h in rows],
            "top": {"label": top[0], "color": top[2]}, "pct": top[1], "reach": reach_s}
    esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;")
    return HTML % {"head": Path(fonts["Montserrat-ExtraBold.ttf"]).as_uri(), "body": Path(fonts["Inter-Medium.ttf"]).as_uri(),
                   "bold": Path(fonts["Inter-Bold.ttf"]).as_uri(), "company": esc(company), "source": esc(source),
                   "data": json.dumps(data)}


def render_frames(now: dict, company: str, reach_s: float, total_s: float, fonts: dict,
                  source: str = "Yahoo Finance analyst ratings", fps: int = FPS) -> list[Image.Image]:
    """RGBA frames (1200x800) of the animation; the counter lands on the final percent at reach_s."""
    rows = analyst_card.shares(now)
    if not rows:
        raise ValueError("no analyst counts")
    import io

    from playwright.sync_api import sync_playwright
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import article_shot
    reach_s = max(0.7, float(reach_s))
    html = build_html(rows, company, source, reach_s, fonts)
    n = max(2, int(round(total_s * fps)))
    out: list[Image.Image] = []
    with sync_playwright() as p:
        kw = {"executable_path": article_shot.chromium_path()} if article_shot.chromium_path() else {}
        browser = p.chromium.launch(args=["--no-sandbox"], **kw)
        page = browser.new_page(viewport={"width": SIZE[0], "height": SIZE[1]})
        import tempfile
        with tempfile.TemporaryDirectory() as td:  # file:// page, so the font files can load
            f = Path(td) / "anim.html"
            f.write_text(html)
            page.goto(f.as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(300)
            for i in range(n):
                page.evaluate(f"setT({i / fps})")
                if i in (round(total_s * fps * 0.5), round(reach_s * fps) + 2, int(total_s * fps) - 1):
                    from anim_library import TEXT_BOXES_JS, check_text_no_touch     # Mitch, 2026-12-25: words never touch
                    check_text_no_touch(page.evaluate(TEXT_BOXES_JS), f"analyst_say at {i / fps:.2f}s")
                out.append(Image.open(io.BytesIO(page.screenshot(omit_background=True))).convert("RGBA"))
        browser.close()
    return out



def final_percent(now: dict) -> int | None:
    rows = analyst_card.shares(now)
    return next((p for _, p, _, hi in rows if hi), None)


def top_label(now: dict) -> str | None:
    rows = analyst_card.shares(now)
    return next((l for l, _, _, hi in rows if hi), None)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--job")
    ap.add_argument("--now", help='JSON of counts, e.g. {"strong_buy":20,"buy":14,"hold":9,"sell":1,"strong_sell":0}')
    ap.add_argument("--company", default="the company")
    ap.add_argument("--reach", type=float, default=1.6)
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    if a.job:
        topic = json.loads((REPO / "data" / a.job / "topic.json").read_text())
        an = (topic.get("helpful_data") or {}).get("analysts") or {}
        now, company = an.get("now"), topic.get("company") or a.company
    else:
        now, company = json.loads(a.now), a.company
    import editor
    frames = render_frames(now, company, a.reach, a.seconds, editor.pc.ensure_fonts())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(frames):
        f.save(out / f"f{i:03d}.png")
    print(f"{len(frames)} frames in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
