"""Capture a cropped screenshot of a news article's headline for a Short.

Opens the article in headless Chromium at phone width, finds the headline
(<h1>, checked against the page's og:title), and saves a PNG of just the
headline block with the outlet and date: no article body, no photos. It logs
the page, outlet and date in assets/<id>/sources.json.

It never clicks, logs in, closes banners or hides paywalls. If anything covers
the headline, or the page is blocked, it stops with a reason and no image, and
the editor uses a text headline card instead.

  python pipeline/article_shot.py --job job-0001 --scene 3 --url https://example.com/news/story
"""

from __future__ import annotations

import math
import argparse
import datetime as dt
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
ALLOWED_PATH = REPO / "templates" / "screenshot-sources.json"
sys.path.insert(0, str(Path(__file__).resolve().parent))
VIEWPORT = {"width": 430, "height": 932}   # a large phone; captured at 3x for sharpness
SCALE = 3
PAD = 8                                     # CSS px around the headline block
MAX_BLOCK_HEIGHT = 520                      # CSS px: headline, outlet line and date only
TIMEOUT_MS = 30000
USER_AGENT = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36")

# Words that mean the page shows a wall, not the article.
BLOCK_WORDS = re.compile(
    r"subscribe to (continue|read)|sign in to (continue|read)|log in to (continue|read)|"
    r"create a free account|are you a robot|verify you are human|access denied|"
    r"enable javascript and cookies", re.I)


class ShotError(Exception):
    """The page can't be used; the message says why."""


@dataclass
class Shot:
    file: Path
    url: str
    outlet: str
    headline: str
    published: str | None
    width: int
    height: int


# --------------------------------------------------------------------------
# Pure helpers (tested without a browser)
# --------------------------------------------------------------------------

def allowed_outlet(url: str, allowed: list[dict]) -> dict | None:
    """The approved outlet entry this URL belongs to, or None. A host matches a
    listed domain exactly or as a subdomain (www.cnbc.com matches cnbc.com)."""
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    for entry in allowed:
        domain = entry["domain"].lower()
        if host == domain or host.endswith("." + domain):
            return entry
    return None


def load_allowed(path: Path = ALLOWED_PATH) -> list[dict]:
    return json.loads(path.read_text())["allowed"]


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def headline_matches(h1: str, og_title: str | None) -> bool:
    """True when the on-page headline is the article's title (sites often add
    " | Outlet" to og:title, or shorten one of the two)."""
    a, b = norm(h1), norm(og_title or "")
    if not a:
        return False
    if not b:
        return True
    if a in b or b in a:
        return True
    wa, wb = set(a.split()), set(b.split())
    return len(wa & wb) / max(min(len(wa), len(wb)), 1) >= 0.8


def outlet_name(meta: dict, url: str) -> str:
    name = (meta.get("og:site_name") or "").strip()
    if name:
        return name
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.")


def published_date(meta: dict) -> str | None:
    for key in ("article:published_time", "og:article:published_time", "datePublished",
                "pubdate", "date", "parsely-pub-date", "dc.date"):
        value = meta.get(key)
        if value:
            m = re.match(r"\d{4}-\d{2}-\d{2}", value.strip())
            if m:
                return m.group(0)
    return None


def clip_box(h1: dict, extras: list[dict], viewport_w: int) -> dict:
    """The area to capture: the headline plus nearby byline/date lines, padded,
    only as wide as that text, never taller than MAX_BLOCK_HEIGHT."""
    top = h1["y"]
    bottom = h1["y"] + h1["height"]
    left, right = h1["x"], h1["x"] + h1["width"]
    for e in extras:
        # only lines just above (kicker/section) or just below (byline/date)
        near_above = e["y"] + e["height"] <= top and top - (e["y"] + e["height"]) < 60
        near_below = e["y"] >= bottom and e["y"] - bottom < 80
        if near_above:
            top = e["y"]
        elif near_below:
            bottom = max(bottom, e["y"] + e["height"])
        if near_above or near_below:
            left = min(left, e["x"])
    left = max(left - PAD, 0)
    right = min(right + PAD, viewport_w)
    top = max(top - PAD, 0)
    bottom = min(bottom + PAD, top + MAX_BLOCK_HEIGHT)
    return {"x": left, "y": top, "width": right - left, "height": bottom - top}


def credit_line(outlet: str, published: str | None) -> str:
    """On-screen credit, e.g. "Source: Example News, Dec 11, 2026"."""
    if not published:
        return f"Source: {outlet}"
    d = dt.date.fromisoformat(published)
    return f"Source: {outlet}, {d.strftime('%b')} {d.day}, {d.year}"


def slug(text: str, n: int = 40) -> str:
    return norm(text).replace(" ", "-")[:n].rstrip("-") or "article"


def source_entry(shot: Shot, job: str | None, scene: int | None) -> dict:
    rel = shot.file.relative_to(REPO) if shot.file.is_relative_to(REPO) else shot.file
    return {
        "file": str(rel),
        "scene": scene,
        "type": "article screenshot",
        "source": shot.outlet,
        "source_url": shot.url,
        "author": shot.outlet,
        "license": "Not licensed: copyrighted news page, shown briefly for commentary (fair use claim)",
        "license_url": None,
        "credit_required": True,
        "credit_line": credit_line(shot.outlet, shot.published),
        "modified": "cropped to the headline block; scaled and slow zoom in the video",
        "real_person": None,
        "headline": shot.headline,
        "date_published": shot.published,
        "downloaded_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "job": job,
    }


def merge_sources(path: Path, entry: dict) -> None:
    data = json.loads(path.read_text()) if path.exists() else []
    if isinstance(data, dict):
        data = data.get("assets", [])
    data = [d for d in data if d.get("file") != entry["file"]]
    data.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


# --------------------------------------------------------------------------
# Browser part
# --------------------------------------------------------------------------

PAGE_INFO_JS = """
() => {
  const meta = {};
  for (const m of document.querySelectorAll('meta[property], meta[name], meta[itemprop]')) {
    const k = (m.getAttribute('property') || m.getAttribute('name') || m.getAttribute('itemprop')).toLowerCase();
    if (!(k in meta)) meta[k] = m.getAttribute('content') || '';
  }
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const items = [].concat(JSON.parse(s.textContent));
      for (const it of items.flatMap(i => i['@graph'] || [i])) {
        if (it.datePublished && !meta.datepublished) meta.datePublished = it.datePublished;
      }
    } catch (e) {}
  }
  const t = document.querySelector('time[datetime]');
  if (t && !meta.date) meta.date = t.getAttribute('datetime');
  const h1s = [...document.querySelectorAll('h1')].filter(h => {
    const r = h.getBoundingClientRect(); const cs = getComputedStyle(h);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
  });
  const h1 = h1s[0];
  if (!h1) return {meta, h1: null, bodyText: document.body ? document.body.innerText.slice(0, 4000) : ''};
  h1.scrollIntoView({block: 'start'});
  window.scrollBy(0, -120);
  const box = el => { const r = el.getBoundingClientRect();
    return {x: r.x + scrollX, y: r.y + scrollY, width: r.width, height: r.height}; };
  const hb = box(h1);
  // Is the headline covered by something else (modal, banner, paywall)?
  const cx = hb.x - scrollX + Math.min(hb.width / 2, 150), cy = hb.y - scrollY + Math.min(hb.height / 2, 20);
  const top = document.elementFromPoint(cx, cy);
  const covered = !!top && !h1.contains(top) && !top.contains(h1);
  // Short text lines near the headline: kicker, byline, date
  const extras = [...document.querySelectorAll('time, [class*="byline" i], [class*="author" i], [class*="date" i], [class*="kicker" i], [class*="eyebrow" i]')]
    .filter(e => e.innerText && e.innerText.trim().length < 120 && !e.querySelector('img, picture, video, iframe'))
    .map(box).filter(b => b.width > 0 && b.height > 0 && b.height < 60);
  return {meta, h1: hb, h1Text: h1.innerText.trim(), extras, covered,
          bodyText: document.body.innerText.slice(0, 4000)};
}
"""

HIDE_MEDIA_IN_CLIP_JS = """
(clip) => {
  // Article photos are often agency images (Getty, AP, Reuters): never capture them.
  let hidden = 0;
  for (const el of document.querySelectorAll('img, picture, video, iframe, svg image, [style*="background-image"]')) {
    const r = el.getBoundingClientRect();
    const y = r.y + scrollY;
    if (r.width > 40 && r.height > 40 && y < clip.y + clip.height && y + r.height > clip.y) {
      el.style.visibility = 'hidden'; hidden++;
    }
  }
  return hidden;
}
"""


def chromium_path() -> str | None:
    env = os.environ.get("CHROMIUM_PATH")
    if env:
        return env
    default = Path("/opt/pw-browsers/chromium")
    return str(default) if default.exists() else None


def capture(url: str, out: Path) -> Shot:
    from playwright.sync_api import Error as PWError
    from playwright.sync_api import sync_playwright

    if urlparse(url).scheme not in ("http", "https", "file"):
        raise ShotError("only http(s) article URLs are supported")
    if urlparse(url).scheme != "file" and not allowed_outlet(url, load_allowed()):
        raise ShotError(f"{urlparse(url).hostname} is not an approved outlet in "
                        f"templates/screenshot-sources.json; use a text headline card")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=chromium_path())
        try:
            ctx = browser.new_context(viewport=VIEWPORT, device_scale_factor=SCALE,
                                      user_agent=USER_AGENT, locale="en-US",
                                      color_scheme="light", java_script_enabled=True)
            page = ctx.new_page()
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT_MS)
            except PWError as exc:
                host = urlparse(url).hostname
                raise ShotError(f"could not open {host}: {exc.message.splitlines()[0]}. "
                                f"If the cloud proxy blocks it, add {host} to the environment's allowed domains") from exc
            if resp is not None and resp.status >= 400:
                host = urlparse(url).hostname
                raise ShotError(f"{host} answered HTTP {resp.status}. If the cloud proxy refused it, "
                                f"add {host} to the environment's allowed domains; otherwise the site blocks bots")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except PWError:
                pass  # busy news pages never go fully idle; the headline is there by now
            final = resp.url if resp is not None else url
            if urlparse(final).scheme != "file" and not allowed_outlet(final, load_allowed()):
                raise ShotError(f"the page redirected to {urlparse(final).hostname}, which is not an approved outlet")
            info = page.evaluate(PAGE_INFO_JS)
            if not info.get("h1"):
                why = "a login, paywall or bot check" if BLOCK_WORDS.search(info.get("bodyText", "")) else "no headline"
                raise ShotError(f"page shows {why}; use a text headline card")
            if info.get("covered"):
                raise ShotError("something covers the headline (cookie banner, sign-up box or paywall); "
                                "not closing it, use a text headline card")
            headline = info["h1Text"]
            if not headline_matches(headline, info["meta"].get("og:title")):
                raise ShotError(f"on-page headline {headline!r} doesn't match the article title "
                                f"{info['meta'].get('og:title')!r}")
            clip = clip_box(info["h1"], info.get("extras", []), VIEWPORT["width"])
            page.evaluate(HIDE_MEDIA_IN_CLIP_JS, clip)
            out.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out), clip=clip, full_page=True)
            return Shot(file=out, url=resp.url if resp is not None else url,
                        outlet=outlet_name(info["meta"], url), headline=headline,
                        published=published_date(info["meta"]),
                        width=int(clip["width"] * SCALE), height=int(clip["height"] * SCALE))
        finally:
            browser.close()


# --------------------------------------------------------------------------
# Overlay for the editor: just the headline panel, laid over the running scene
# --------------------------------------------------------------------------

PANEL_PAD = 20       # px of white around the screenshot
CREDIT_SIZE = 30     # px, Inter Medium, inside the panel under the headline
CREDIT_GAP = 10
SCRIM_ALPHA = 255    # brand background behind the panel, so covered text is hidden, not cut
SCRIM_EXTRA = 80     # px of solid scrim below the panel (covers a cut-off line of text)
SCRIM_FADE = 120     # px fade to clear


def overlay_layout(shot_w: int, shot_h: int, brand: dict) -> dict:
    """Where the panel goes on the 1080x1920 frame: full safe-zone width at the
    top of the safe zone, ending above the middle third where captions sit.
    The panel is only as tall as the headline block plus the credit line."""
    import composition  # the panel is centered on the same axis as every other element
    brand = composition.centered_brand(brand)
    W, H = brand["frame"]["width"], brand["frame"]["height"]
    sz = brand["safe_zone"]
    # whole pixels inside the safe zone (950.4 -> 950), so the panel's last column is inside too
    left, right = math.ceil(W * sz["left_percent"] / 100), math.floor(W * (1 - sz["right_percent"] / 100))
    top = H * sz["top_percent"] / 100
    caption_top = H / 3
    credit_h = CREDIT_SIZE + CREDIT_GAP + 6
    max_w = right - left - 2 * PANEL_PAD
    max_h = caption_top - top - 2 * PANEL_PAD - credit_h - 16
    scale = min(max_w / shot_w, max_h / shot_h)
    w, h = int(shot_w * scale), int(shot_h * scale)
    x0 = int(left + (right - left - w - 2 * PANEL_PAD) / 2)
    y0 = -int(-top // 1)  # round up: stay inside the safe zone
    panel = (x0, y0, x0 + w + 2 * PANEL_PAD, y0 + h + 2 * PANEL_PAD + credit_h)
    return {"img": (x0 + PANEL_PAD, y0 + PANEL_PAD, w, h), "panel": panel,
            # line the credit up with the headline text inside the screenshot
            "credit": (x0 + PANEL_PAD + int(PAD * SCALE * scale), y0 + PANEL_PAD + h + CREDIT_GAP),
            "limits": (left, top, right, caption_top)}


def make_overlay(shot: Shot, out: Path) -> Path:
    """A transparent 1080x1920 PNG holding only the headline panel (with the
    source credit inside it), for the editor to lay over whatever scene is
    playing, such as the price chart. Everything outside the panel is clear."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    import price_chart  # fonts and brand file live there

    brand = json.loads(price_chart.BRAND_PATH.read_text())
    fonts = price_chart.ensure_fonts()
    W, H = brand["frame"]["width"], brand["frame"]["height"]
    src = Image.open(shot.file).convert("RGB")
    lay = overlay_layout(*src.size, brand)
    x, y, w, h = lay["img"]
    x0, y0, x1, y1 = lay["panel"]

    # A scrim in the brand background color behind the panel, fading out below
    # it, so text under the panel (a chart header, say) is hidden, not cut in half.
    import numpy as np
    bg = tuple(int(brand["colors"]["background"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    solid_to, fade = y1 + SCRIM_EXTRA, SCRIM_FADE
    alpha = np.zeros((H, 1), dtype=np.float32)
    alpha[:solid_to] = SCRIM_ALPHA
    alpha[solid_to:solid_to + fade, 0] = SCRIM_ALPHA * np.linspace(1, 0, fade)
    scrim = np.zeros((H, W, 4), dtype=np.uint8)
    scrim[..., :3] = bg
    scrim[..., 3] = np.repeat(alpha, W, axis=1).astype(np.uint8)
    frame = Image.fromarray(scrim, "RGBA")
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x0, y0 + 8, x1, y1 + 8), 22, fill=(0, 0, 0, 140))
    frame = Image.alpha_composite(frame, shadow.filter(ImageFilter.GaussianBlur(14)))
    draw = ImageDraw.Draw(frame)
    draw.rounded_rectangle((x0, y0, x1, y1), 22, fill=(255, 255, 255, 255))
    frame.paste(src.resize((w, h), Image.LANCZOS), (x, y))
    credit = credit_line(shot.outlet, shot.published)
    font = ImageFont.truetype(str(fonts["Inter-Medium.ttf"]), CREDIT_SIZE)
    cx, cy = lay["credit"]
    while draw.textlength(credit, font=font) > x1 - PANEL_PAD - cx and len(credit) > 10:
        credit = credit[:-2].rstrip() + "…"
    draw.text((cx, cy), credit, font=font, fill=(85, 85, 85, 255))
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", required=True, help="the article page (not a search or home page)")
    ap.add_argument("--job", help="job id: saves to assets/<id>/ and logs in its sources.json")
    ap.add_argument("--scene", type=int, help="scene number in scripts/<id>.json")
    ap.add_argument("--out", help="PNG path (default assets/<id>/article-<headline>.png)")
    ap.add_argument("--overlay", action="store_true",
                    help="also save <name>-overlay.png: a transparent 1080x1920 layer with just the headline "
                         "panel and its credit, to lay over the running scene")
    a = ap.parse_args(argv)
    if not a.job and not a.out:
        ap.error("give --job or --out")

    out_dir = REPO / "assets" / a.job if a.job else Path(a.out).parent
    tmp_out = Path(a.out) if a.out else out_dir / "article-capture.png"
    try:
        shot = capture(a.url, tmp_out)
    except ShotError as exc:
        print(f"no screenshot: {exc}", file=sys.stderr)
        return 2
    if not a.out:
        final = out_dir / f"article-{slug(shot.headline)}.png"
        tmp_out.replace(final)
        shot.file = final
    merge_sources(out_dir / "sources.json", source_entry(shot, a.job, a.scene))
    overlay = make_overlay(shot, shot.file.with_name(shot.file.stem + "-overlay.png")) if a.overlay else None
    print(json.dumps({"file": str(shot.file), "overlay": str(overlay) if overlay else None, "outlet": shot.outlet, "headline": shot.headline,
                      "published": shot.published, "size": [shot.width, shot.height]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
