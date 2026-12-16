"""The analyst scale card (Mitch, 2026-12-16): Yahoo Finance's five-step analyst scale
(Strong sell, Sell, Hold, Buy, Strong buy) with the share of analysts in each step and
the one the script talks about highlighted. A 3:2 card (1200x800) shown about 2 seconds
as a "spotlight" while the voice says the matching line. Numbers come only from topic.json
"helpful_data.analysts" (source "Yahoo Finance analyst ratings"); with no such data it makes nothing.

    python pipeline/analyst_card.py --job job-0005     # writes assets/job-0005/card-analyst-scale.png and logs it
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parent.parent
STEPS = [("Strong sell", "strong_sell", "#ff7b7b"), ("Sell", "sell", "#ffa27b"), ("Hold", "hold", "#c9ccd6"),
         ("Buy", "buy", "#8fe3c0"), ("Strong buy", "strong_buy", "#5fe0b4")]


def shares(now: dict) -> list[tuple[str, int, str, bool]]:
    """(label, percent, colour, highlighted) per step; the biggest step is highlighted."""
    counts = [int(now.get(k, 0)) for _, k, _ in STEPS]
    total = sum(counts)
    if not total:
        return []
    pcts = [round(100.0 * c / total) for c in counts]
    top = max(range(5), key=lambda i: counts[i])
    return [(STEPS[i][0], pcts[i], STEPS[i][2], i == top) for i in range(5)]


def render(now: dict, company: str, out: Path, source: str = "Yahoo Finance analyst ratings", fonts: dict | None = None) -> Path:
    rows = shares(now)
    if not rows:
        raise ValueError("no analyst counts")
    W, H = 1200, 800
    im = Image.new("RGB", (W, H), "#0f1328")
    d = ImageDraw.Draw(im)
    f = fonts or {}
    head = f.get("head") or ImageFont.load_default(size=56)
    body = f.get("body") or ImageFont.load_default(size=38)
    big = f.get("big") or ImageFont.load_default(size=70)
    d.text((W // 2, 90), f"{company} analyst ratings", font=head, fill="#ffffff", anchor="mm")
    bw, gap, base = 200, 12, 640
    x0 = (W - (5 * bw + 4 * gap)) // 2
    for i, (label, pct, col, hi) in enumerate(rows):
        x = x0 + i * (bw + gap)
        h = max(30, int(380 * pct / max(1, max(r[1] for r in rows))))
        d.rounded_rectangle((x, base - h, x + bw, base), 16, fill=col if hi else "#2a3050",
                            outline="#ffd84d" if hi else None, width=6)
        d.text((x + bw // 2, base - h - 40), f"{pct}%", font=big if hi else body, fill="#ffffff", anchor="mm")
        d.text((x + bw // 2, base + 44), label, font=body, fill="#ffd84d" if hi else "#c9ccd6", anchor="mm")
    d.text((W // 2, 760), f"Source: {source}", font=body, fill="#8a90a8", anchor="mm")
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--job", required=True)
    a = ap.parse_args(argv)
    topic = json.loads((REPO / "data" / a.job / "topic.json").read_text())
    an = (topic.get("helpful_data") or {}).get("analysts")
    if not an or "Yahoo" not in an.get("source", ""):
        print("no Yahoo analyst data in topic.json helpful_data; no card made (only Yahoo's own scale is shown)")
        return 0
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import editor
    F = editor.Fonts()
    out = render(an["now"], topic.get("company") or topic.get("ticker", ""), REPO / "assets" / a.job / "card-analyst-scale.png",
                 an["source"], {"head": F.get("head", 56), "body": F.get("body", 36), "big": F.get("head", 72)})
    sp = REPO / "assets" / a.job / "sources.json"
    data = json.loads(sp.read_text()) if sp.exists() else {"assets": []}
    lst = data["assets"] if isinstance(data, dict) else data
    lst[:] = [e for e in lst if e.get("file") != out.name]
    lst.append({"file": out.name, "role": "spotlight", "source": "generated", "license": "own work",
                "data_source": an["source"]})
    sp.write_text(json.dumps(data, indent=2))
    print(f"wrote {out.relative_to(REPO)} and logged it in sources.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
