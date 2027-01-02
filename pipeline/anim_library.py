"""Animation library (Mitch, 2026-12-19): several polished, varied animated scenes for the empty stretch of a card
scene, picked automatically by what the voice says and what topic.json can prove, never the same one twice in a row.

Scenes (all our own work, drawn in HTML/SVG and captured with Chromium, free, no new site):
  analyst_say      an analyst character, a speech bubble counting "NN% of analysts rate <company> a <step>" and the
                   five-step scale growing underneath (analyst_anim.py)
  consensus_gauge  a dial whose needle swings to the step most analysts chose, with the percent counting up
  rating_shift     last month vs now: how many analysts say strong buy (or buy), bars growing, a "+N" badge
  target_gauge     analysts' lowest, average and highest price target on a range, the current price marked
                   (only when topic.json has a verified price target and the voice talks about it)
  past_moves       the stock's own earlier moves of the same size and what it did next (one bar per earlier case, green up /
                   red down, "N of M went up" counting) (only with topic.json similar_moves and the voice saying the count)
  price_line       the real price line drawing itself with a glowing head (pulse_anim.py, always possible)

Permanent rules every scene follows: the number on screen is the number the voice says at that moment (each scene's
counter lands on its number at `reach`, the moment the editor found the voice saying it); numbers come only from
topic.json helpful_data (Yahoo Finance analyst ratings, Finnhub price target); source line on screen; no text over
text (one panel, no overlapping boxes); the editor places the panel inside the safe zone and the centred column.

    python pipeline/anim_library.py --sheet /tmp/sheet.png      # contact sheet of every scene with sample data
    python pipeline/anim_library.py --pick "voice line" --job job-0005
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyst_card  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
SIZE = (1200, 800)
FPS = 30
KINDS = ("analyst_say", "consensus_gauge", "rating_shift", "target_gauge", "past_moves", "price_line",
         "char_analyst_flat", "char_analyst_glow", "char_chart_flat", "char_chart_glow", "hf_stat", "hf_price")

# ----------------------------------------------------------------------------- shared page pieces

PRELUDE = r"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{font-family:M;src:url('__HEAD__');font-weight:800}
@font-face{font-family:I;src:url('__BODY__');font-weight:500}
@font-face{font-family:I;src:url('__BOLD__');font-weight:700}
html,body{margin:0;background:transparent}
#panel{position:absolute;left:0;top:0;width:1200px;height:800px;border-radius:36px;overflow:hidden;
 background:linear-gradient(160deg,#1b2250 0%,#0f1328 70%);box-shadow:inset 0 0 0 3px rgba(255,255,255,.12)}
#grid{position:absolute;inset:0;opacity:.07;background-image:linear-gradient(#fff 1px,transparent 1px),linear-gradient(90deg,#fff 1px,transparent 1px);background-size:60px 60px}
#src{position:absolute;left:0;width:1200px;top:752px;text-align:center;font:500 24px/1 I;color:#8a90a8}
.t{position:absolute;left:0;width:1200px;text-align:center;white-space:nowrap}
__CSS__
</style></head><body><div id="panel"><div id="grid"></div>__BODY_HTML__
<div id="src">Source: __SOURCE__</div></div>
<script>
const D=__DATA__;
const clamp=x=>Math.min(1,Math.max(0,x));
const ease=x=>1-Math.pow(1-clamp(x),3);
const back=x=>{x=clamp(x);return 1+2*Math.pow(x-1,3)+Math.pow(x-1,2)};
const $=id=>document.getElementById(id);
__JS__
</script></body></html>"""

GAUGE = dict(css=r"""
#hd{top:36px;font:800 46px/1 M;color:#fff}
#val{top:506px;font:800 150px/1 M;color:#5fe0b4;letter-spacing:-3px}
#val small{font-size:84px;margin-left:4px}
#of{top:676px;font:700 40px/1 I;color:#c9ccd6}
#of b{color:#ffd84d;font-weight:700}
.end{position:absolute;top:514px;width:240px;text-align:center;font:700 28px/1 I;color:#c9ccd6}
""", html=r"""
<div class="t" id="hd">Analyst consensus</div>
<svg id="dial" width="1200" height="520" viewBox="0 0 1200 520" style="position:absolute;left:0;top:0"><g id="segs"></g>
 <g id="needle"><path d="M-14 0 L0 -300 L14 0Z" fill="#fff"/><circle r="26" fill="#fff"/><circle r="11" fill="#0f1328"/></g></svg>
<div class="end" style="left:200px">Strong sell</div><div class="end" style="left:760px">Strong buy</div>
<div class="t" id="val">0<small>%</small></div><div class="t" id="of"></div>
""", js=r"""
const CX=600,CY=470,R1=372,R0=258,COL=D.rows.map(r=>r.color);
const pt=(r,a)=>[CX+r*Math.cos(a),CY-r*Math.sin(a)];
D.rows.forEach((r,i)=>{const a0=Math.PI-i*Math.PI/5-0.012,a1=Math.PI-(i+1)*Math.PI/5+0.012;
 const [x0,y0]=pt(R1,a0),[x1,y1]=pt(R1,a1),[x2,y2]=pt(R0,a1),[x3,y3]=pt(R0,a0);
 $('segs').insertAdjacentHTML('beforeend',`<path id="s${i}" d="M${x0} ${y0}A${R1} ${R1} 0 0 1 ${x1} ${y1}L${x2} ${y2}A${R0} ${R0} 0 0 0 ${x3} ${y3}Z" fill="${COL[i]}" opacity=".32"/>`)});
const topI=D.rows.findIndex(r=>r.hi);
const target=-90+(topI+0.5)*36;   // degrees, -90 = far left, +90 = far right
$('of').innerHTML='of analysts rate '+D.company+' a <b>'+D.top.label+'</b>';
function setT(t){
 const sw=ease((t-0.25)/Math.max(0.3,D.reach-0.25));
 // swing: sweep right to the far end, then settle on the target (a little overshoot, like a real dial)
 const wob=t>=D.reach?Math.sin((t-D.reach)*14)*5*Math.exp(-(t-D.reach)*4):0;
 const ang=-90+(target+90)*sw+wob;
 $('needle').setAttribute('transform',`translate(${CX} ${CY}) rotate(${ang})`);
 D.rows.forEach((r,i)=>{const lit=(i<=topI&&sw>0)&&(ang>=-90+i*36-1);$('s'+i).setAttribute('opacity',i===topI?(t>=D.reach?1:.5):(lit?.6:.3))});
 const v=Math.round(D.pct*sw); const pulse=t>=D.reach?1+0.1*Math.sin(clamp((t-D.reach)/0.4)*Math.PI):1;
 $('val').innerHTML=v+'<small>%</small>'; $('val').style.transform='scale('+pulse+')';
 $('of').style.opacity=clamp((t-0.3)/0.3);
 $('hd').style.opacity=clamp(t/0.2);
}""")

SHIFT = dict(css=r"""
#hd{top:34px;font:800 44px/1.1 M;color:#fff;white-space:normal;left:50px;width:1100px}
.col{position:absolute;width:300px;text-align:center}
.bar{position:absolute;left:30px;width:240px;bottom:0;border-radius:20px 20px 6px 6px}
.num{position:absolute;left:0;width:300px;text-align:center;font:800 110px/1 M}
.lab{position:absolute;left:0;width:300px;text-align:center;font:700 36px/1 I;color:#c9ccd6;top:656px}
#badge{position:absolute;left:470px;top:330px;width:260px;text-align:center;padding:12px 0;border-radius:44px;background:#ffd84d;color:#0f1328;font:800 78px/1 M}
""", html=r"""
<div class="t" id="hd"></div>
<div class="col" style="left:150px;top:0;height:650px"><div class="bar" id="b0" style="background:#4a5280"></div><div class="num" id="n0" style="color:#c9ccd6"></div></div>
<div class="col" style="left:750px;top:0;height:650px"><div class="bar" id="b1" style="background:linear-gradient(180deg,#5fe0b4,#27c999)"></div><div class="num" id="n1" style="color:#5fe0b4"></div></div>
<div class="lab" style="left:150px">Last month</div><div class="lab" style="left:750px">Now</div>
<div id="badge"></div>
""", js=r"""
const BASE=650,MAXH=370,mx=Math.max(D.before,D.now,1);
$('hd').innerHTML=D.company+': analysts who say <span style="color:#ffd84d">'+D.metric+'</span>';
$('badge').textContent=(D.now>=D.before?'+':'−')+Math.abs(D.now-D.before);
if(D.now<D.before)$('badge').style.background='#ff7b7b';
function place(i,h,v,on){const b=$('b'+i);b.style.height=h+'px';
 const n=$('n'+i);n.style.top=(BASE-h-120)+'px';n.textContent=on?v:'';}
function setT(t){
 $('hd').style.opacity=clamp(t/0.25);
 const g0=ease((t-0.2)/0.5);place(0,MAXH*D.before/mx*g0,D.before,g0>0.05);
 const g1=ease((t-0.5)/Math.max(0.3,D.reach-0.5));place(1,MAXH*D.now/mx*g1,Math.round(D.now*g1),g1>0.02);
 const s=t<D.reach?0:back((t-D.reach)/0.35);$('badge').style.transform='scale('+s+')';$('badge').style.opacity=t<D.reach?0:1;
}""")

TARGET = dict(css=r"""
#hd{top:34px;font:800 46px/1 M;color:#fff}
#mean{top:150px;font:800 160px/1 M;color:#ffd84d;letter-spacing:-3px}
#meanl{top:324px;font:700 38px/1 I;color:#c9ccd6}
#track{position:absolute;left:120px;top:470px;width:960px;height:22px;border-radius:11px;background:#2a3050}
#rng{position:absolute;top:0;height:22px;border-radius:11px;background:linear-gradient(90deg,#ff7b7b,#ffd84d,#5fe0b4);width:0}
.dot{position:absolute;top:-17px;width:56px;height:56px;margin-left:-28px;border-radius:50%}
.lo,.hi{position:absolute;top:530px;width:240px;margin-left:-120px;text-align:center;font:800 46px/1 M;color:#fff}
.sm{position:absolute;top:586px;width:240px;margin-left:-120px;text-align:center;font:700 28px/1 I;color:#c9ccd6}
#nowl{position:absolute;top:396px;width:300px;margin-left:-150px;text-align:center;font:800 42px/1 M;color:#fff}
""", html=r"""
<div class="t" id="hd">Analyst price target</div><div class="t" id="mean">$0</div><div class="t" id="meanl">average target</div>
<div id="track"><div id="rng"></div><div class="dot" id="dn" style="background:#fff"></div><div class="dot" id="dm" style="background:#ffd84d;box-shadow:0 0 0 8px rgba(255,216,77,.3)"></div></div>
<div class="lo" id="lo"></div><div class="sm" id="lol">lowest</div><div class="hi" id="hi"></div><div class="sm" id="hil">highest</div><div id="nowl"></div>
""", js=r"""
const L=120,W=960,span=(D.high-D.low)||1;
const X=v=>L+W*(Math.min(D.high,Math.max(D.low,v))-D.low)/span;
const xm=X(D.mean),xn=X(D.now),xl=L,xh=L+W;
$('lo').style.left=xl+'px';$('lol').style.left=xl+'px';$('hi').style.left=xh+'px';$('hil').style.left=xh+'px';
$('lo').textContent=D.fmt(D.low);$('hi').textContent=D.fmt(D.high);
$('dm').style.left=(xm-L)+'px';$('dn').style.left=(xn-L)+'px';
$('nowl').style.left=xn+'px';$('nowl').textContent='Now '+D.fmt(D.now);
function setT(t){
 $('hd').style.opacity=clamp(t/0.2);
 const g=ease((t-0.2)/0.5);$('rng').style.width=(W*g)+'px';$('dn').style.opacity=g;$('nowl').style.opacity=g;$('lo').style.opacity=g;$('lol').style.opacity=g;$('hi').style.opacity=g;$('hil').style.opacity=g;
 const k=ease((t-0.5)/Math.max(0.3,D.reach-0.5));
 $('mean').textContent=D.fmt(D.mean*k);$('meanl').style.opacity=k>0.05?1:0;
 const dm=$('dm');dm.style.opacity=clamp((t-0.5)/0.2);
 dm.style.transform='translateY('+(-10*Math.sin(clamp((t-D.reach)/0.5)*Math.PI))+'px) scale('+(1+0.25*Math.sin(clamp((t-D.reach)/0.5)*Math.PI))+')';
}""")

PAST = dict(css=r"""
#hd{top:30px;font:800 42px/1.1 M;color:#fff;white-space:normal;left:50px;width:1100px}
#cnt{top:150px;font:800 150px/1 M;color:#ffd84d;letter-spacing:-3px}
#cnt small{font-size:64px;color:#c9ccd6;margin-left:10px;letter-spacing:0}
#sub{top:322px;font:700 36px/1 I;color:#c9ccd6}
#zero{position:absolute;left:80px;width:1040px;top:575px;height:3px;background:rgba(255,255,255,.35)}
.b{position:absolute;width:88px;border-radius:10px}
.d{position:absolute;width:120px;margin-left:-16px;text-align:center;top:690px;font:700 24px/1 I;color:#8a90a8}
""", html=r"""
<div class="t" id="hd"></div><div class="t" id="cnt">0<small>of 0</small></div><div class="t" id="sub"></div><div id="zero"></div><div id="bars"></div>
""", js=r"""
const n=D.vals.length,gap=(1040-n*88)/(n+1),sc=150/Math.max(...D.vals.map(Math.abs),1);
$('hd').innerHTML=D.company+' '+D.lead;
$('sub').textContent='went up '+D.horizon;
D.vals.forEach((v,i)=>{const x=80+gap+i*(88+gap);
 $('bars').insertAdjacentHTML('beforeend',`<div class="b" id="b${i}" style="left:${x}px;background:${v>=0?'#5fe0b4':'#ff7b7b'}"></div><div class="d" style="left:${x+44-60+16}px">${D.dates[i]}</div>`)});
function setT(t){
 $('hd').style.opacity=clamp(t/0.25);
 D.vals.forEach((v,i)=>{const g=ease((t-0.3-i*0.12)/0.5),h=Math.max(8,Math.abs(v)*sc)*g,el=$('b'+i);
  el.style.height=h+'px';el.style.top=(v>=0?575-h:578)+'px'});
 const k=ease((t-0.3)/Math.max(0.3,D.reach-0.3));
 $('cnt').innerHTML=Math.round(D.up*k)+'<small>of '+D.of+'</small>';
 $('cnt').style.transform='scale('+(t>=D.reach?1+0.1*Math.sin(clamp((t-D.reach)/0.4)*Math.PI):1)+')';
 $('sub').style.opacity=clamp((t-0.3)/0.3);
}""")

SCENES = {"consensus_gauge": GAUGE, "rating_shift": SHIFT, "target_gauge": TARGET, "past_moves": PAST}


def _fmt_js(prices: list[float]) -> str:
    """Whole dollars from $100 up, cents below (the editor's on-screen price rule)."""
    return "v=>'$'+(Math.max(...%s)>=100?Math.round(v).toLocaleString('en-US'):v.toFixed(2))" % json.dumps(prices)


def build_html(kind: str, data: dict, source: str, fonts: dict) -> str:
    s = SCENES[kind]
    d = json.dumps(data)
    if kind == "target_gauge":  # the formatter is a function, so splice it in after the JSON
        d = d[:-1] + ',"fmt":%s}' % _fmt_js([data["low"], data["mean"], data["high"], data["now"]])
    esc = lambda x: str(x).replace("&", "&amp;").replace("<", "&lt;")
    page = PRELUDE
    for k, v in {"__CSS__": s["css"], "__BODY_HTML__": s["html"], "__JS__": s["js"], "__SOURCE__": esc(source),
                 "__HEAD__": Path(fonts["Montserrat-ExtraBold.ttf"]).as_uri(),
                 "__BODY__": Path(fonts["Inter-Medium.ttf"]).as_uri(), "__BOLD__": Path(fonts["Inter-Bold.ttf"]).as_uri()}.items():
        page = page.replace(k, v)
    return page.replace("__DATA__", d)


class OverlapError(RuntimeError):
    """Two pieces of text in a scene touch or overlap (Mitch, 2026-12-25, permanent)."""


# every visible element that holds its own words, as [x0, y0, x1, y1, text] (page pixels)
TEXT_BOXES_JS = """() => { const out = [];
  for (const el of document.querySelectorAll('body *')) {
    const own = [...el.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim()).map(n => n.textContent.trim()).join(' ');
    if (!own) continue;
    let o = 1, e = el; while (e && e !== document.body) { const cs = getComputedStyle(e); o *= parseFloat(cs.opacity); if (cs.display === 'none' || cs.visibility === 'hidden') o = 0; e = e.parentElement; }
    if (o < 0.15) continue;
    const r = document.createRange(); r.selectNodeContents(el); const b = r.getBoundingClientRect();
    if (b.width < 2 || b.height < 2) continue;
    const fs = parseFloat(getComputedStyle(el).fontSize) || 16;   // the range is the whole line box: trim it to about the glyph height
    out.push([b.left, b.top + 0.22 * fs, b.right, b.bottom - 0.17 * fs, own]);
  } return out; }"""
TEXT_GAP_PX = 2.0


def check_text_no_touch(boxes, what: str, gap: float = TEXT_GAP_PX):
    """Words never touch or overlap other words. A box wholly inside another (a label in its own pill) is fine."""
    def holds(a, b): return a[0] <= b[0] + 1 and a[1] <= b[1] + 1 and a[2] >= b[2] - 1 and a[3] >= b[3] - 1
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if holds(a, b) or holds(b, a): continue
            if max(a[0] - b[2], b[0] - a[2], a[1] - b[3], b[1] - a[3]) < gap:
                raise OverlapError(f"{what}: '{a[4]}' and '{b[4]}' touch or overlap")


def render_frames(kind: str, data: dict, source: str, total_s: float, fonts: dict, fps: int = FPS) -> list[Image.Image]:
    """RGBA frames (1200x800) of one scene. data["reach"] is the second its number lands on the final value."""
    if kind in CHAR_CHART or kind in CHAR_ANALYST:
        import char_scene
        return char_scene.render_frames(kind, data, total_s, fonts, fps)
    if kind in HF_KINDS:   # HyperFrames text animation (Apache-2.0): pipeline/hyperframes_scene.py
        import hyperframes_scene
        return hyperframes_scene.render_frames(kind, data, source, total_s, fonts, fps)
    from playwright.sync_api import sync_playwright
    import article_shot
    html = build_html(kind, data, source, fonts)
    n = max(2, int(round(total_s * fps)))
    out: list[Image.Image] = []
    with sync_playwright() as p:
        kw = {"executable_path": article_shot.chromium_path()} if article_shot.chromium_path() else {}
        browser = p.chromium.launch(args=["--no-sandbox"], **kw)
        page = browser.new_page(viewport={"width": SIZE[0], "height": SIZE[1]})
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "anim.html"
            f.write_text(html)
            page.goto(f.as_uri())
            page.evaluate("document.fonts.ready")
            page.wait_for_timeout(250)
            checks = sorted({round(min(n - 1, max(0, x)) ) for x in (n * 0.25, n * 0.5, n * 0.75, n - 1, data.get("reach", 1.4) * fps + 2)})
            for i in range(n):
                page.evaluate(f"setT({i / fps})")
                if i in checks:
                    check_text_no_touch(page.evaluate(TEXT_BOXES_JS), f"{kind} at {i / fps:.2f}s")
                out.append(Image.open(io.BytesIO(page.screenshot(omit_background=True))).convert("RGBA"))
        browser.close()
    return out


# ----------------------------------------------------------------------------- what is possible, what fits

def analysts_block(topic: dict | None) -> dict:
    an = ((topic or {}).get("helpful_data") or {}).get("analysts") or {}
    return an if an.get("now") and "Yahoo" in an.get("source", "") else {}


def target_block(topic: dict | None, price: float | None) -> dict | None:
    t = ((topic or {}).get("helpful_data") or {}).get("price_target") or {}
    try:
        low, mean, high = float(t["low"]), float(t["mean"]), float(t["high"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 < low <= mean <= high) or price is None or price <= 0 or high <= low:
        return None
    return {"low": low, "mean": mean, "high": high, "now": float(price), "source": t.get("source", "Finnhub price target")}


def shift_block(topic: dict | None, voice: str) -> dict | None:
    """Last month vs now for "strong buy" (when the voice says it) or "buy or strong buy"; the voice must say the
    new count, so it can land on screen at that moment."""
    an = analysts_block(topic)
    before = an.get("before") or {}
    now = {**an.get("now", {})}
    for src in (now, before):
        if "buy_or_strong_buy" not in src and "buy" in src:
            src["buy_or_strong_buy"] = int(src.get("buy", 0)) + int(src.get("strong_buy", 0))
    strong = re.search(r"strong\s+buy", voice, re.I) is not None
    key = "strong_buy" if strong else "buy_or_strong_buy"
    try:
        n, b = int(now[key]), int(before[key])
    except (KeyError, TypeError, ValueError):
        return None
    if n == b or not re.search(r"(?<![\d.])" + str(n) + r"(?![\d.%])", voice):
        return None
    return {"now": n, "before": b, "metric": "strong buy" if strong else "buy or strong buy"}


def past_block(topic: dict | None, voice: str) -> dict | None:
    """Earlier moves of the same size and what the stock did N days later; the voice must say how many went up."""
    sm = ((topic or {}).get("helpful_data") or {}).get("similar_moves") or {}
    n = 20 if re.search(r"\b(?:month|20 days)\b", voice, re.I) else 1 if re.search(r"\b(?:next day|day later|following day)\b", voice, re.I) else 5
    evs = [e for e in sm.get("events", []) if f"after_{n}d_pct" in e]
    up, of = sm.get(f"up_after_{n}d"), sm.get(f"of_{n}d")
    if len(evs) < 3 or up is None or not of or of < 3 or not re.search(r"(?<![\d.])" + str(up) + r"(?![\d.%])", voice):
        return None
    word = {1: "the next day", 5: "after 5 days", 20: "after a month"}[n]
    lead = "fell like this before. What came next?" if (sm.get("events") or [{}])[-1].get("move_pct", 0) < 0 else "jumped like this before. What came next?"
    return {"vals": [e[f"after_{n}d_pct"] for e in evs[-8:]], "dates": [e["date"][5:] for e in evs[-8:]],
            "up": int(up), "of": int(of), "horizon": word, "lead": lead}


ANALYST_KINDS = ("analyst_say", "consensus_gauge", "rating_shift", "char_analyst_flat", "char_analyst_glow")   # one of these per video (Mitch, 2026-12-19)
CHAR_ANALYST = ("char_analyst_flat", "char_analyst_glow")
CHAR_CHART = ("char_chart_flat", "char_chart_glow")
CLASSIC_ANALYST = ("analyst_say", "consensus_gauge")
HF_KINDS = ("hf_stat", "hf_price")   # HyperFrames text animations (Mitch, 2026-12-26): more variety for text scenes


def is_lib_kind(kind: str | None) -> bool:
    """A scene the library renders by itself (HTML pages or the character scenes), not a still or the price line."""
    return bool(kind) and (kind in SCENES or kind in CHAR_CHART or kind in CHAR_ANALYST or kind in HF_KINDS)


def job_number(salt: str) -> int:
    m = re.search(r"job-(\d+)", salt or "")
    return int(m.group(1)) if m else int(hashlib.sha256((salt or "").encode()).hexdigest(), 16) % 1000


def char_look(used: list[str] | None = None) -> str:
    """'flat' or 'glow' for the next character scene (chart or analyst). Mitch, 2026-12-28, permanent: the flat vector goes
    first, and the glow sketch only comes in when the flat vector already ran in this video, so it is not repetitive.
    `used` is this video's animations so far; what the previous video showed does not count."""
    ran = [k for k in (used or []) if k in CHAR_CHART or k in CHAR_ANALYST]
    flat = sum(k.endswith("_flat") for k in ran)
    return "flat" if flat <= len(ran) - flat else "glow"


def eligible(voice: str, topic: dict | None, price: float | None, have_closes: bool) -> list[str]:
    out: list[str] = []
    an = analysts_block(topic)
    talks_analysts = re.search(r"\banalysts?\b", voice, re.I) is not None
    has_pct = re.search(r"\d\s?(?:%|percent)", voice) is not None
    # The analyst number must be on screen when the narrator says it (Mitch, permanent), so these scenes show only in a
    # scene whose voice says "analysts" and the percent. The script-writer must say it whenever analyst data exists
    # (2026-12-19: job-0012 showed a 57% gauge in the hook while the voice said 57% at 23 s).
    if an and talks_analysts and has_pct:
        out += ["analyst_say", "consensus_gauge", *CHAR_ANALYST]
    if an and talks_analysts and shift_block(topic, voice):
        out.append("rating_shift")
    if past_block(topic, voice):
        out.append("past_moves")
    if re.search(r"\btargets?\b", voice, re.I) and target_block(topic, price):
        out.append("target_gauge")
    if not (an and talks_analysts) and stat_block(topic, voice):
        out.append("hf_stat")   # the analyst scenes lead whenever the voice talks about analysts
    if not (an and talks_analysts) and price_block(topic, voice, price):
        out.append("hf_price")
    if have_closes:
        out.append("price_line")
    return out


def price_block(topic: dict | None, voice: str, price: float | None) -> dict | None:
    """The share price card: only when the real last close is known and the voice says that price (rounding allowed);
    the card shows the price the voice says."""
    company = (topic or {}).get("company")
    if not company or price is None or price <= 0:
        return None
    import sync_check
    for n in sync_check.parse(voice):
        if n.kind == "usd" and abs(n.value - price) <= max(0.5 * 10 ** (-n.decimals), 0.005 * price):
            return {"spoken": n.value, "decimals": n.decimals, "company": company}
    return None


def hf_look(salt: str, used: list[str] | None = None) -> str:
    """slam, sweep or rise: rotates by job and by what already ran in this video, so no two HyperFrames scenes look alike."""
    import hyperframes_scene as hf
    n = job_number(salt) + sum(1 for k in (used or []) if k in HF_KINDS)
    return hf.LOOK_NAMES[n % len(hf.LOOK_NAMES)]


def stat_block(topic: dict | None, voice: str) -> dict | None:
    """The move percent for the HyperFrames stat card: only with topic.json move_percent and the voice saying that number
    (rounding allowed). The card shows the number the voice says, so voice and screen always agree."""
    t = topic or {}
    mv, company = t.get("move_percent"), t.get("company")
    if not isinstance(mv, (int, float)) or isinstance(mv, bool) or not company or abs(mv) < 0.1:
        return None
    import sync_check
    for n in sync_check.parse(voice):
        if n.kind == "pct" and abs(n.value - abs(mv)) <= max(0.5 * 10 ** (-n.decimals), 0.005 * abs(mv)):
            return {"spoken": n.value, "decimals": n.decimals, "move": float(mv), "company": company}
    return None


MAX_CHART_VISUALS = 3   # Mitch, 2026-12-25: 4 chart pictures was acceptable, 5 too many; 3 is the cap (script chart scenes count)


def chart_pick(used: list[str]) -> str | None:
    """Mitch, 2026-12-24, permanent: no chart animation twice in a video. The three chart animations are the flat vector
    chart, the glow sketch chart and the original glowing price line. The first chart of a video is a character chart
    (they lead), flat vector before glow sketch (char_look, 2026-12-28); the next one is the other family so a video with two charts shows two different ones; a third takes the
    one still unused. None when all three ran (the scene gets a card or photo instead)."""
    ran = [u for u in used if u in CHAR_CHART or u == "price_line"]
    look = char_look(used)
    flat_glow = [f"char_chart_{look}", f"char_chart_{'glow' if look == 'flat' else 'flat'}"]
    last = ran[-1] if ran else None
    order = ["price_line", *flat_glow] if last in CHAR_CHART else [*flat_glow, "price_line"]
    return next((c for c in order if c not in ran), None)


PRICE_TALK = re.compile(r"\b(?:stock|shares?|price|closed|trading|traded|dollars?|market value)\b|\$\s?\d", re.I)
BUSINESS_TALK = re.compile(r"\b(?:sales|revenues?|profits?|earnings|income|customers?|orders|users|subscribers|deliveries|margins?|"
                           r"costs?|layoffs?|employees|staff|market share|rivals?)\b", re.I)


MOVE_TALK = re.compile(r"\b(?:rose|rise[sn]?|rising|fell|fall(?:s|ing|en)?|drop(?:s|ped|ping)?|jump(?:s|ed|ing)?|slid|slide[s]?|sliding|sank|sink(?:s|ing)?|"
                       r"surg(?:e|es|ed|ing)|plung(?:e|es|ed|ing)|tumbl(?:e|es|ed|ing)|climb(?:s|ed|ing)?|gain(?:s|ed|ing)?|lost|los(?:e|es|ing)|"
                       r"slip(?:s|ped|ping)?|soar(?:s|ed|ing)?|crash(?:es|ed|ing)?|tank(?:s|ed|ing)?|rall(?:y|ies|ied)|dip(?:s|ped|ping)?|"
                       r"mov(?:e|es|ed|ing)|higher|lower|peak(?:s|ed)?|bounc(?:e|es|ed|ing))\b|\d\s?(?:%|percent)", re.I)


def voice_is_about_price(voice: str, topic: dict | None = None) -> bool:
    """A chart picture (flat vector chart, glow sketch chart, glowing price line) only runs while the voice is about the
    stock's price or its move (Mitch, 2026-12-25 permanent: visuals follow what is being said, never added to fill space).
    Nike job-0012 (2026-12-26): scene 4 said "Sales dropped 11% last quarter..." and showed the stock's price chart.
    Anthropic job-0026 (2027-01-01): scene 2 said "Anthropic is the company behind the Claude chatbot." and got a price chart,
    the reviewer failed it and nothing was published: a voice that says nothing about price or a move gets NO chart.
    True only on positive evidence: the voice says stock/price/dollars, the story's own move percent, a percent, or a
    movement verb (rose, fell, slid, jumped...), and the first clause is not about the company's business (sales, rivals...)
    unless it also names the stock or price."""
    voice = voice or ""
    if PRICE_TALK.search(voice):
        return True
    mv = (topic or {}).get("move_percent")
    try:
        if mv is not None and re.search(rf"\b{abs(float(mv)):g}\s?(?:%|percent)", voice):
            return True
    except (TypeError, ValueError):
        pass
    first = re.split(r"[,.;:!?]", voice, maxsplit=1)[0]   # what the scene is about is its first clause ("Sales dropped 11%")
    return bool(MOVE_TALK.search(voice)) and not BUSINESS_TALK.search(first)


def choose(voice: str, topic: dict | None, price: float | None, have_closes: bool, prev: str | None,
           salt: str = "", analyst_used: bool = False, used: list[str] | None = None, hook: bool = False) -> str | None:
    used = list(used or [])
    k = _choose(voice, topic, price, have_closes, prev, salt, analyst_used, used, hook)
    # Mitch, 2026-12-20: the character looks are the most-used visuals. A classic analyst scene becomes the flat vector
    # analyst (glow sketch when flat already ran, 2026-12-28); chart scenes rotate through the three chart animations (variety, 2026-12-24).
    if k in CLASSIC_ANALYST and any(e in eligible(voice, topic, price, have_closes) for e in CHAR_ANALYST):
        cand = f"char_analyst_{char_look(used)}"
        if cand not in used:
            return cand
    if k == "price_line":
        return chart_pick(used) if have_closes and voice_is_about_price(voice, topic) else None
    return k


def _choose(voice: str, topic: dict | None, price: float | None, have_closes: bool, prev: str | None,
            salt: str = "", analyst_used: bool = False, used: list[str] | None = None, hook: bool = False) -> str | None:
    """The scene to show. Never the one just shown (prev); among the rest the voice decides first (a price target
    line gets the target gauge, "up from" the rating shift), otherwise the job id picks, so videos differ."""
    ok = [k for k in eligible(voice, topic, price, have_closes) if k not in CHAR_ANALYST]   # they only come in by rotation (choose)
    ok = [k for k in ok if k not in (used or []) or k == "price_line"]   # no animation twice in a video (Mitch, 2026-12-24); chart_pick rules the chart family
    if analyst_used:   # the analyst scene is the best one: once per video, and the rest of the video gets other scenes
        ok = [k for k in ok if k not in ANALYST_KINDS]
    if not ok:
        return None
    if hook and "price_line" in ok and not any(k in ANALYST_KINDS for k in ok):
        # Mitch, 2026-12-30: openers that are only text get skipped. When the hook is about the price and nothing better
        # (the analyst scene) is possible, the opener is the animated chart (a character chart, via choose), whose number
        # is on screen from frame 1, never a plain number card. The script still leads: no chart unless the voice is about the price.
        return "price_line"
    pool = [k for k in ok if k != prev] or ok
    if len(pool) > 1:
        specific = [k for k in pool if k in ("target_gauge", "rating_shift", "past_moves")]
        if specific and re.search(r"\b(?:target|up from|last month|before|times|out of)\b", voice, re.I):
            pool = specific
        else:
            nonline = [k for k in pool if k != "price_line"]
            big = abs(float((topic or {}).get("move_percent") or 0)) >= 5
            # a big move alternates: analyst scene, then the fast glowing price line, then analysts again
            if big and "price_line" in pool and prev in ("analyst_say", "consensus_gauge", "rating_shift", "target_gauge", "past_moves"):
                pool = ["price_line"]
            else:
                pool = nonline or pool
    h = int(hashlib.sha256(salt.encode()).hexdigest(), 16)
    return sorted(pool, key=lambda k: KINDS.index(k))[h % len(pool)]


def previous_video_kind(root: Path, job_id: str) -> str | None:
    """The scene kind the newest earlier job ended on (outputs.animations), so two videos in a row differ too."""
    best, best_n = None, ""
    for f in sorted((root / "jobs").glob("job-*.json")):
        if f.stem >= job_id or f.stem <= best_n:
            continue
        try:
            kinds = (json.loads(f.read_text()).get("outputs") or {}).get("animations") or []
        except Exception:
            continue
        if kinds:
            best, best_n = kinds[-1], f.stem
    return best


def scene_data(kind: str, voice_say_s: float | None, topic: dict, voice: str, price: float | None,
               closes: list[float] | None = None, look: str = "slam", hold: bool = False) -> tuple[dict, list[str]]:
    """(data for the page, numbers the editor registers as on screen once `reach` is hit)."""
    company = (topic or {}).get("company") or (topic or {}).get("ticker", "")
    reach = 1.4 if voice_say_s is None else voice_say_s
    if kind == "hf_stat":
        import hyperframes_scene
        sb = stat_block(topic, voice)
        text = f"{'+' if sb['move'] >= 0 else '-'}{sb['spoken']:.{sb['decimals']}f}%"
        label = "price move"
        return {**hyperframes_scene.stat_data(sb["company"], sb["move"], sb["spoken"], sb["decimals"], reach, label, look), "hold": hold}, [text]
    if kind == "hf_price":
        import hyperframes_scene
        pb = price_block(topic, voice, price)
        return {**hyperframes_scene.price_data(pb["company"], pb["spoken"], pb["decimals"], reach, look), "hold": hold}, [f"${pb['spoken']:,.{pb['decimals']}f}"]
    if kind in CHAR_CHART:
        import char_scene
        mv = (topic or {}).get("move_percent")
        d = char_scene.chart_data(closes or [], mv if isinstance(mv, (int, float)) else None, source="Yahoo Finance price history")
        return d, [d["price_text"], *([d["chip"]] if d["chip"] else [])]
    if kind in CHAR_ANALYST:
        import char_scene
        an = analysts_block(topic)
        rows = analyst_card.shares(an["now"])
        top = next(r for r in rows if r[3])
        return (char_scene.analyst_data([(l, p, h) for l, p, c, h in rows], top[1], company, reach, "Yahoo Finance analyst ratings"), [f"{top[1]}%"])
    if kind == "consensus_gauge":
        an = analysts_block(topic)
        rows = analyst_card.shares(an["now"])
        top = next(r for r in rows if r[3])
        return ({"rows": [{"label": l, "pct": p, "color": c, "hi": h} for l, p, c, h in rows], "company": company,
                 "top": {"label": top[0]}, "pct": top[1], "reach": reach}, [f"{top[1]}%"])
    if kind == "rating_shift":
        s = shift_block(topic, voice)
        return ({**s, "company": company, "reach": reach}, [])
    if kind == "past_moves":
        pb = past_block(topic, voice)
        return ({**pb, "company": company, "reach": reach}, [])
    if kind == "target_gauge":
        t = target_block(topic, price)
        return ({**{k: t[k] for k in ("low", "mean", "high", "now")}, "reach": reach},
                [_money(t["mean"], t), _money(t["low"], t), _money(t["high"], t), _money(t["now"], t)])
    raise ValueError(kind)


def _money(v: float, t: dict) -> str:
    big = max(t["low"], t["mean"], t["high"], t["now"]) >= 100
    return f"${v:,.0f}" if big else f"${v:.2f}"


# ----------------------------------------------------------------------------- cli

SAMPLE_TOPIC = {"company": "Micron", "helpful_data": {
    "analysts": {"source": "Yahoo Finance analyst ratings",
                 "now": {"strong_buy": 14, "buy": 20, "hold": 9, "sell": 1, "strong_sell": 0, "buy_or_strong_buy": 34},
                 "before": {"strong_buy": 9, "buy": 22, "hold": 11, "sell": 1, "strong_sell": 0, "buy_or_strong_buy": 31}},
    "similar_moves": {"source": "Yahoo Finance price history", "up_after_5d": 5, "of_5d": 8, "events": [
        {"date": "2025-03-04", "move_pct": -9.1, "after_5d_pct": 6.2}, {"date": "2025-05-19", "move_pct": -8.7, "after_5d_pct": -3.1},
        {"date": "2025-07-08", "move_pct": -9.8, "after_5d_pct": 4.4}, {"date": "2025-08-27", "move_pct": -10.2, "after_5d_pct": 8.9},
        {"date": "2025-09-30", "move_pct": -8.9, "after_5d_pct": -5.6}, {"date": "2025-10-21", "move_pct": -9.5, "after_5d_pct": 2.3},
        {"date": "2025-11-12", "move_pct": -9.0, "after_5d_pct": 5.1}, {"date": "2025-12-03", "move_pct": -9.6, "after_5d_pct": -1.8}]},
    "price_target": {"low": 520.0, "mean": 860.0, "high": 1100.0, "source": "Finnhub price target"}}}
SAMPLE_VOICE = {"consensus_gauge": "45 percent of analysts rate Micron a buy", "rating_shift": "14 analysts say strong buy, up from 9",
                "target_gauge": "analysts' average price target is $860",
                "past_moves": "after a drop like this it went up 5 times out of 8 within 5 days"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sheet", help="write a contact sheet PNG (every scene with sample data, 5 moments each)")
    ap.add_argument("--video", help="write an MP4 that plays every scene (sample data)")
    a = ap.parse_args(argv)
    import editor
    fonts = editor.pc.ensure_fonts()
    import analyst_anim
    rows = []
    for kind in ("analyst_say", "consensus_gauge", "rating_shift", "target_gauge", "past_moves"):
        if kind == "analyst_say":
            fr = analyst_anim.render_frames(SAMPLE_TOPIC["helpful_data"]["analysts"]["now"], "Micron", 1.5, 3.0, fonts)
        else:
            data, _ = scene_data(kind, 1.5, SAMPLE_TOPIC, SAMPLE_VOICE[kind], 720.0)
            fr = render_frames(kind, data, "sample data", 3.0, fonts)
        rows.append((kind, fr))
    if a.sheet:
        w, h = 400, 267
        sheet = Image.new("RGB", (5 * w, len(rows) * h), (10, 12, 24))
        for r, (_, fr) in enumerate(rows):
            for c, t in enumerate((0.25, 0.7, 1.2, 1.6, 2.9)):
                im = fr[min(len(fr) - 1, int(t * FPS))].resize((w, h))
                sheet.paste(im.convert("RGB"), (c * w, r * h), im.split()[3])
        sheet.save(a.sheet)
    if a.video:
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            n = 0
            for _, fr in rows:
                for im in fr:
                    bg = Image.new("RGB", SIZE, (10, 12, 24))
                    bg.paste(im, (0, 0), im.split()[3])
                    bg.save(Path(td) / f"{n:05d}.png")
                    n += 1
            subprocess.run([editor.pc.require_ffmpeg(), "-y", "-loglevel", "error", "-framerate", str(FPS), "-i",
                            str(Path(td) / "%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", a.video], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
