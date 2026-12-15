"""Tests for pipeline/article_shot.py. The browser tests open local HTML files
in pipeline/tests/fixtures/, never a real news site.
Run: python -m pytest pipeline/tests"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import article_shot as ash  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"
BRAND = json.loads((ash.REPO / "templates" / "brand.json").read_text())


# --- helpers ----------------------------------------------------------------

@pytest.mark.parametrize("h1, og, ok", [
    ("Chipmaker shares jump after record quarter", "Chipmaker shares jump after record quarter | Example News", True),
    ("Chipmaker Shares Jump After Record Quarter", "Chipmaker shares jump after record quarter", True),
    ("Take-Two slides 7% days after OpenAI launch", "Take-Two Interactive slides 7% days after OpenAI launch", True),
    ("Anything", None, True),
    ("Top stories today", "Chipmaker shares jump after record quarter", False),
    ("", "Chipmaker shares jump", False),
])
def test_headline_matches(h1, og, ok):
    assert ash.headline_matches(h1, og) is ok


def test_outlet_and_date():
    assert ash.outlet_name({"og:site_name": " Example News "}, "https://x.com/a") == "Example News"
    assert ash.outlet_name({}, "https://www.example.com/a/b") == "example.com"
    assert ash.published_date({"article:published_time": "2026-12-11T14:05:00Z"}) == "2026-12-11"
    assert ash.published_date({"datePublished": "2026-12-10"}) == "2026-12-10"
    assert ash.published_date({"date": "yesterday"}) is None
    assert ash.credit_line("Example News", "2026-12-01") == "Source: Example News, Dec 1, 2026"
    assert ash.credit_line("Example News", None) == "Source: Example News"


def test_clip_box_keeps_only_nearby_lines():
    h1 = {"x": 18, "y": 100, "width": 390, "height": 70}
    kicker = {"x": 18, "y": 75, "width": 80, "height": 16}      # just above: kept
    byline = {"x": 18, "y": 180, "width": 200, "height": 18}    # just below: kept
    footer = {"x": 18, "y": 900, "width": 200, "height": 18}    # far below: ignored
    box = ash.clip_box(h1, [kicker, byline, footer], 430)
    assert box["y"] == 75 - ash.PAD
    assert box["y"] + box["height"] == 198 + ash.PAD
    assert box["x"] == 18 - ash.PAD and box["x"] + box["width"] == 408 + ash.PAD   # no side filler


def test_clip_box_height_is_capped():
    box = ash.clip_box({"x": 0, "y": 50, "width": 400, "height": 2000}, [], 430)
    assert box["height"] == ash.MAX_BLOCK_HEIGHT


def test_overlay_layout_stays_in_safe_zone_and_above_captions():
    sz = BRAND["safe_zone"]
    W = BRAND["frame"]["width"]
    for w, h in [(1290, 444), (1290, 1200), (600, 120), (1242, 308), (1290, 381)]:
        lay = ash.overlay_layout(w, h, BRAND)
        left, top, right, caption_top = lay["limits"]
        x0, y0, x1, y1 = lay["panel"]
        assert x0 >= left and x1 <= right and y0 >= top
        # whole pixels: the panel's last column is inside the exact safe zone (e.g. 950.4)
        assert x0 >= W * sz["left_percent"] / 100 and x1 <= W * (1 - sz["right_percent"] / 100)
        assert y1 + 16 <= caption_top                   # panel and credit clear the captions
        assert y0 < lay["credit"][1] < y1               # credit sits inside the panel


def test_source_entry_and_merge(tmp_path):
    shot = ash.Shot(file=tmp_path / "article-x.png", url="https://example.com/a", outlet="Example News",
                    headline="Chipmaker shares jump", published="2026-12-11", width=1290, height=444)
    entry = ash.source_entry(shot, "job-0001", 3)
    assert entry["credit_required"] is True
    assert entry["credit_line"] == "Source: Example News, Dec 11, 2026"
    assert entry["license"].startswith("Not licensed")
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{"file": "chart.mp4"}, {"file": entry["file"], "old": True}]))
    ash.merge_sources(path, entry)
    data = json.loads(path.read_text())
    assert [d["file"] for d in data] == ["chart.mp4", entry["file"]] and "old" not in data[1]


# --- browser ----------------------------------------------------------------

def _browser_ok():
    try:
        import playwright  # noqa: F401
    except ImportError:
        return False
    return ash.chromium_path() is not None


needs_browser = pytest.mark.skipif(not _browser_ok(), reason="Playwright/Chromium not installed")


@needs_browser
def test_capture_headline_only(tmp_path):
    from PIL import Image
    shot = ash.capture((FIXTURES / "article.html").as_uri(), tmp_path / "a.png")
    assert shot.headline == "Chipmaker shares jump after record quarter"
    assert shot.outlet == "Example News" and shot.published == "2026-12-11"
    img = Image.open(shot.file)
    assert img.size == (shot.width, shot.height)
    assert img.height < 600 * ash.SCALE            # the headline block, not the whole page
    # the hero photo (solid blue-gray) must not be in the capture
    colors = img.convert("RGB").getcolors(maxcolors=1 << 20)
    assert not any(c == (0x44, 0x66, 0x88) and n > 500 for n, c in colors)


@needs_browser
def test_capture_refuses_covered_headline(tmp_path):
    with pytest.raises(ash.ShotError, match="covers the headline"):
        ash.capture((FIXTURES / "article_paywall.html").as_uri(), tmp_path / "b.png")
    assert not (tmp_path / "b.png").exists()


@needs_browser
def test_capture_refuses_wrong_headline(tmp_path):
    with pytest.raises(ash.ShotError, match="doesn't match"):
        ash.capture((FIXTURES / "article_mismatch.html").as_uri(), tmp_path / "c.png")


@needs_browser
def test_make_overlay_is_transparent_outside_the_top_panel(tmp_path):
    from PIL import Image
    shot = ash.capture((FIXTURES / "article.html").as_uri(), tmp_path / "a.png")
    img = Image.open(ash.make_overlay(shot, tmp_path / "a-overlay.png"))
    assert img.mode == "RGBA" and img.size == (BRAND["frame"]["width"], BRAND["frame"]["height"])
    x0, y0, x1, y1 = ash.overlay_layout(*Image.open(shot.file).size, BRAND)["panel"]
    alpha = img.getchannel("A")
    assert alpha.getpixel(((x0 + x1) // 2, (y0 + y1) // 2)) == 255         # panel is solid
    assert alpha.getpixel((540, y1 + ash.SCRIM_EXTRA // 2)) == 255           # hides text cut by the panel
    assert alpha.getbbox()[3] <= y1 + ash.SCRIM_EXTRA + ash.SCRIM_FADE + 1   # the rest of the scene shows
    assert alpha.getpixel((540, 1500)) == 0


# --- approved outlets --------------------------------------------------------

def test_allowed_outlet_matching():
    allowed = [{"outlet": "CNBC", "domain": "cnbc.com"}, {"outlet": "Yahoo Finance", "domain": "finance.yahoo.com"}]
    assert ash.allowed_outlet("https://www.cnbc.com/2026/12/11/x.html", allowed)["outlet"] == "CNBC"
    assert ash.allowed_outlet("https://finance.yahoo.com/news/x", allowed)["outlet"] == "Yahoo Finance"
    assert ash.allowed_outlet("https://news.yahoo.com/x", allowed) is None       # only the listed subdomain
    assert ash.allowed_outlet("https://evilcnbc.com/x", allowed) is None
    assert ash.allowed_outlet("https://cnbc.com.evil.io/x", allowed) is None
    assert ash.allowed_outlet("https://example.com/x", allowed) is None


def test_allowed_list_file_is_valid():
    allowed = ash.load_allowed()
    assert allowed and all(e["outlet"] and e["domain"] and "/" not in e["domain"] for e in allowed)


def test_capture_refuses_unlisted_site(tmp_path):
    with pytest.raises(ash.ShotError, match="not an approved outlet"):
        ash.capture("https://unlisted-news.example/story", tmp_path / "x.png")
    assert not (tmp_path / "x.png").exists()
