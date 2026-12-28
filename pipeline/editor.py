"""Assemble a finished Short from a job: hook, cards, chart, overlays, narration,
word-timed captions and optional music, rendered to output/<id>.mp4.

Usage:
    python pipeline/editor.py --job job-0001
    python pipeline/editor.py --job job-0001 --music assets/job-0001/music.mp3
    python pipeline/editor.py --job job-0001 --demo        # sample prices, SAMPLE DATA label

Reads (CLAUDE.md file layout):
    scripts/<id>.json          scenes: voiceover, on_screen_text, visual, source (+ optional "card")
    assets/<id>/narration.*    from pipeline/narrate.py (run automatically if missing)
    data/<id>/topic.json       the chart story ("chart" section) and the verified numbers
    assets/<id>/sources.json   article overlays, photos and clips per scene, music
    jobs/<id>.json             updated: stage edit, running -> done or failed

Layout rules this tool enforces (the render fails, with no video, if any is broken):
    - Every element sits inside the safe zone from templates/brand.json.
    - Captions have their own band at the bottom of the safe zone. Nothing else
      (chart, numbers, cards, overlays, source lines) may enter that band, so
      captions never cover the chart line or a key number.
    - No two elements of a scene overlap, at any scale they reach while animating.
    - Every number on screen is exact from its first frame: numbers pop in, they
      never count up through made-up values such as -0.0%.

The chosen format is an input: --format, or "format" in the script or in
data/<id>/topic.json, names an entry (id, number or name) in templates/formats.json.
Its "editor" object overrides the layout and timing defaults (DEFAULT_LAYOUT
below), for example the caption band height, type sizes, hook slam and pacing.
Without a format, or before the library exists, the defaults are used.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import price_chart as pc  # noqa: E402
import composition  # noqa: E402
import sync_check  # noqa: E402
import analyst_anim  # noqa: E402
import anim_library  # noqa: E402
import pulse_anim  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
BRAND_PATH = REPO / "templates" / "brand.json"
FORMATS_PATH = REPO / "templates" / "formats.json"
EDIT_STYLES_PATH = REPO / "templates" / "edit-styles.json"
MIN_SECONDS, MAX_SECONDS = 25.0, 45.0


def final_speed(brand: dict | None = None) -> float:
    """Playback speed of the finished video (Mitch: 5 percent faster 2026-12-19, 1.13 = 7.5 percent more 2026-12-20, hard rule; templates/brand.json final_speed)."""
    try:
        brand = brand if brand is not None else json.loads(BRAND_PATH.read_text())
        v = float((brand.get("final_speed") or {}).get("factor", 1.0))
    except Exception:
        return 1.0
    return v if 0.9 <= v <= 1.2 else 1.0
MAX_SCREENSHOTS = 2
MAX_SCREENSHOT_SECONDS = 3.0

NUM_RE = re.compile(r"[-+−▼▲]?\s?\$?\d[\d,]*(?:\.\d+)?\s?[%BMKTbmkt]?")
MONTH_RE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s*$", re.I)


class EditError(RuntimeError):
    """The video cannot be made as asked. No video is written."""


# --------------------------------------------------------------------- layout

DEFAULT_LAYOUT = {
    # Caption band: bottom of the safe zone, its own space. Nothing else enters it.
    "caption_band_px": 150,
    "caption_font_px": 60,
    "caption_min_font_px": 50,
    "caption_max_words": 3,
    # Gap kept clear between the content area and the caption band.
    "band_gap_px": 24,
    # Card type sizes (px).
    "kicker_px": 40,
    "title_px": 96,
    "title_min_px": 64,
    "big_px": 220,
    "big_min_px": 90,
    "sub_px": 46,
    "item_label_px": 44,
    "item_value_px": 150,
    "headline_px": 48,
    "source_px": 26,
    "gap_px": 34,
    # Where the card stack sits in the free space: 0 top, 0.5 centered.
    "card_anchor": 0.5,
    # Accent bar under the title: pops in mid-scene so long cards still change.
    "accent": True,
    # Hook (first 3 s): the number slams in from this scale on frame 1.
    "hook_slam_scale": 1.18,
    "hook_big_px": 270,
    "hook_sub_px": 64,
    "hook_max_words": 10,        # on-screen hook text, so it can be read in ~1.5 s
    "hook_max_s": 3.0,           # the hook's first sentence should be said by then
    # Timing (seconds).
    "transition_s": 0.2,
    "pop_s": 0.28,
    "stagger_s": 0.35,
    "lead_s": 0.08,          # visuals change this long before their words are spoken
    "chart_header_scale": 0.72,   # chart header type size in format layouts (the safe zone leaves less height)
    "chart_first_fill": 0.92,  # first chart scene finishes its animation at this share
    "chart_replay_from": 0.55,  # later chart scenes replay the event from here
    "hook_band_gap_px": 24,    # gap between the hook text above a chart and the chart header
    "chart_min_px": 240,       # the chart's line area must be at least this tall
    "overlay_s": 3.0,
    # "end": the headline cutout joins for the scene's last overlay_s seconds, so it
    # shares the screen with the card that is already up (no swap of half-screens).
    "overlay_align": "end",
    "tail_s": 0.12,
    # Audio.
    "voice_lufs": -16,       # narration level before the master gain
    "music_lufs": -28.5,     # music bed (+1.5 dB = ~10% louder, Mitch 2026-12-16): ~24.5 dB under the voice while words are spoken, ~16.5 dB in pauses
    "hit_gain": 0.35,
    "target_lufs": -14,      # YouTube plays Shorts at about -14 LUFS
}


TEXT_SIZE_KEYS = ("kicker_px", "title_px", "title_min_px", "big_px", "big_min_px", "sub_px", "item_label_px",
                  "item_value_px", "headline_px", "hook_big_px", "hook_sub_px")


def scaled_layout(layout: dict, k: float) -> dict:
    """The layout with the card text sizes scaled by k (fit_size still shrinks anything too wide)."""
    out = dict(layout)
    for key in TEXT_SIZE_KEYS:
        if key in out:
            out[key] = int(round(out[key] * k))
    out["gap_px"] = int(round(out["gap_px"] * k))
    return out


def format_name(*sources) -> str | None:
    """The chosen format: the first of --format, the script's "format", and
    data/<id>/topic.json's "format" that is set (a string, or an object with id/name)."""
    for src in sources:
        if isinstance(src, dict):
            src = src.get("id") or src.get("number") or src.get("name")
        if src:
            return str(src)
    return None


def load_layout(name: str | None, formats_path: Path = FORMATS_PATH) -> tuple[dict, dict | None]:
    """Defaults, with the format's "editor" settings (if any) merged on top.
    Returns the layout and the format entry that was found."""
    layout = dict(DEFAULT_LAYOUT)
    found = None
    if name and formats_path.exists():
        data = json.loads(formats_path.read_text())
        entries = data.get("formats", data) if isinstance(data, dict) else data
        if isinstance(entries, dict):
            entries = [{"id": k, **v} for k, v in entries.items()]
        for f in entries:
            full = f"{f.get('id')}-{f.get('slug')}" if f.get("slug") else None   # "F02-why-did-it-move"
            if str(name) in (str(f.get("id")), str(f.get("name")), str(f.get("number")), str(full)):
                over = f.get("editor") or f.get("layout") or {}
                layout.update({k: v for k, v in over.items() if k in DEFAULT_LAYOUT})
                found = dict(f)
                lay = data.get("layouts", {}) if isinstance(data, dict) else {}
                found["_boxes"] = f.get("boxes") or lay.get("boxes")
                break
    return layout, found


# Editing style built in, used when templates/edit-styles.json is missing. The
# library's styles are merged over it, so a style only needs the keys it changes.
DEFAULT_EDIT_STYLE = {
    "id": None,
    "captions": {"style": "word_pop", "uppercase": True, "box": False, "stroke_px": 7,
                 "active_color": "highlight", "active_scale": 1.12, "number_tone_colors": True, "max_words": 3},
    "pacing": {"max_gap_s": 3.0},
    "camera": {"ken_burns_zoom": 1.08, "ken_burns_pan_px": 30, "punch_in_scale": 1.0,
               "punch_in_every_s": 0.0, "punch_settle_s": 0.18},
    "transition": {"type": "crossfade", "flash_s": 0.08, "flash_alpha": 0.3},
    "emphasis": {"punch_numbers": True},
    "sfx": {"hit_at_start": True, "whoosh_on_cuts": False, "hit_on_numbers": False,
            "whoosh_gain": 0.16, "hit_gain": 0.35, "min_gap_s": 0.6},
    "media": {"backdrop_behind_cards": True, "backdrop_dim": 0.62, "backdrop_blur_px": 7,
              "chart_intro_s": 0, "min_real_visuals": 0,
              # Mitch (2026-12-15): "way too much space not used". A card scene's photo
              # is also shown sharp in the biggest empty stretch of the card, when
              # that stretch is at least spotlight_min_px tall.
              "spotlight": True, "spotlight_min_px": 240, "spotlight_max_px": 620,
              "spotlight_pad_px": 28, "spotlight_radius_px": 30, "spotlight_appear_s": 0.12},
    "loop": {"end_blend_s": 0.0},
}


def load_edit_style(name: str | None, path: Path = EDIT_STYLES_PATH) -> tuple[dict, list[str]]:
    """The editing style (captions, cut rate, zooms, sound hits, loop): the
    library's style `name`, or its default, merged over DEFAULT_EDIT_STYLE."""
    style = copy.deepcopy(DEFAULT_EDIT_STYLE)
    notes: list[str] = []
    if not path.exists():
        if name:
            notes.append(f"edit style {name!r} asked for but {path.name} is missing; used the built-in style")
        return style, notes
    lib = json.loads(path.read_text())
    want = name or lib.get("default")
    def matches(e: dict) -> bool:
        w = str(want or "")
        return bool(w) and (w.split("-")[0].upper() == str(e.get("id")).upper()
                            or w in (e.get("slug"), e.get("name")))
    entry = next((e for e in lib.get("styles", []) if matches(e)), None)
    if entry is None:
        if want:
            notes.append(f"edit style {want!r} not found in {path.name}; used the built-in style")
        return style, notes
    for k, v in entry.items():
        if isinstance(v, dict) and isinstance(style.get(k), dict):
            style[k].update(v)
        else:
            style[k] = v
    return style, notes


MAX_CARD_CROP = 0.03  # Mitch (2026-12-16): a card/photo shown in the spotlight may lose at most 3% of a side


def crop_fraction(img_w: int, img_h: int, box_w: float, box_h: float) -> float:
    """How much of the picture a cover-crop into the box cuts away (0 = nothing, 0.06 = 6% of one side)."""
    a, b = img_w / img_h, box_w / box_h
    return 1.0 - min(a, b) / max(a, b)


def fit_without_clipping(img_w: int, img_h: int, box_w: float, box_h: float,
                         max_crop: float = MAX_CARD_CROP) -> tuple[float, float]:
    """The biggest box inside (box_w x box_h) that shows the whole picture (up to max_crop cut away).
    Cover-cropping a 4:3 card into a 3:2 box cut the bottom word off a card (Tesla, 2026-12-16); a designed
    card must never lose text, so when the crop would be bigger than max_crop the box takes the picture's own
    shape instead, still as large as the room allows."""
    if crop_fraction(img_w, img_h, box_w, box_h) <= max_crop:
        return box_w, box_h
    a = img_w / img_h
    if a > box_w / box_h:
        return box_w, box_w / a
    return box_h * a, box_h


def luma_autocontrast(im: Image.Image, cutoff: float = 1, strength: float = 0.5) -> Image.Image:
    """Autocontrast on brightness only, at half strength, so the picture keeps its colours."""
    y, cb, cr = im.convert("YCbCr").split()
    full = Image.merge("YCbCr", (ImageOps.autocontrast(y, cutoff=cutoff), cb, cr)).convert("RGB")
    return Image.blend(im.convert("RGB"), full, strength)


def collage_sprite(photo: Image.Image, accent_hex: str, side: int, max_w: int, max_h: int) -> Image.Image:
    """Paper-collage look for a photo: white paper border, a slight tilt, a torn
    accent-colored sheet behind it and a hard offset shadow. Returned as one RGBA
    sprite no bigger than max_w x max_h (the tilt is included, so the layout
    checks see the real size)."""
    import random
    rnd = random.Random(7 + side)
    border, tilt = 14, 2.6 * side
    inner = photo.convert("RGB")
    # posterize a touch and add paper grain: a printed, cut-out feel without changing the picture
    # contrast on brightness only: stretching each colour channel on its own shifted hues (a blue flag with
    # gold stars came out with neon green stars, 2026-12-16)
    inner = luma_autocontrast(inner)
    grain = Image.effect_noise(inner.size, 14).convert("RGB")
    inner = Image.blend(inner, ImageChops.multiply(inner, grain), 0.06)
    paper = Image.new("RGBA", (inner.width + 2 * border, inner.height + 2 * border), (248, 244, 232, 255))
    paper.paste(inner, (border, border))
    accent = Image.new("RGBA", paper.size, (*rgb(accent_hex), 255))
    # torn edge on the accent sheet: ragged polygon mask
    mask = Image.new("L", paper.size, 0)
    d = ImageDraw.Draw(mask)
    w, h = paper.size
    pts = [(0, 0)] + [(x, rnd.randint(0, 7)) for x in range(0, w, 18)] + [(w, 0)]
    pts += [(w - rnd.randint(0, 7), y) for y in range(0, h, 18)] + [(w, h)]
    pts += [(x, h - rnd.randint(0, 7)) for x in range(w, 0, -18)] + [(0, h)]
    pts += [(rnd.randint(0, 7), y) for y in range(h, 0, -18)]
    d.polygon(pts, fill=255)
    accent.putalpha(mask)
    pad = 14
    canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("RGBA", paper.size, (0, 0, 0, 150))
    canvas.alpha_composite(accent.rotate(-tilt * 2.2, resample=Image.BICUBIC, expand=False), (pad + 10 * side, pad + 8))
    canvas.alpha_composite(shadow, (pad + 9, pad + 10))
    canvas.alpha_composite(paper, (pad, pad))
    canvas = canvas.rotate(tilt, resample=Image.BICUBIC, expand=True)
    k = min(1.0, max_w / canvas.width, max_h / canvas.height)
    if k < 1.0:
        canvas = canvas.resize((max(1, int(canvas.width * k)), max(1, int(canvas.height * k))), Image.LANCZOS)
    return canvas


@dataclass
class Frame:
    W: int
    H: int
    safe: tuple[float, float, float, float]   # left, top, right, bottom (px)
    band: tuple[float, float]                 # caption band top, bottom
    content: tuple[float, float, float, float]  # where cards may draw
    boxes: dict | None = None  # the format library's layout boxes, when a format is used
    cx: float = 0.0            # the vertical axis everything is centered on (brand composition)
    col: tuple[float, float] = (0.0, 0.0)  # the centered column's left and right edge

    BOX_KEYS = ("hook_text", "main_visual", "captions", "source_line")

    @classmethod
    def build(cls, brand: dict, layout: dict, boxes: dict | None = None) -> "Frame":
        W, H = brand["frame"]["width"], brand["frame"]["height"]
        sb = pc.SafeBox.from_brand(brand)
        safe = (sb.left, sb.top, sb.right, sb.bottom)
        cx, cl, cr = composition.column(brand)
        if boxes:
            missing = [k for k in cls.BOX_KEYS if k not in boxes]
            if missing:
                raise EditError(f"the format's layout boxes miss {', '.join(missing)}")
            for k, b in boxes.items():
                if not inside(b, safe):
                    raise EditError(f"layout box {k} {b} leaves the safe zone {tuple(round(v) for v in safe)}")
            cap = boxes["captions"]
            mv, ht = boxes["main_visual"], boxes["hook_text"]
            content = (mv[0], ht[1], mv[2], mv[3])
            return cls(W, H, safe, (cap[1], cap[3]), content, {k: tuple(v) for k, v in boxes.items()}, cx, (cl, cr))
        band_top = sb.bottom - layout["caption_band_px"]
        content = (sb.left + 6, sb.top + 6, sb.right - 6, band_top - layout["band_gap_px"])
        return cls(W, H, safe, (band_top, sb.bottom), content, None, cx, (cl, cr))


def rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


BACKDROP_MAX_LUMA = 80   # 0-255: nothing behind captions/cards may be as light as the white text on top of it
BACKDROP_MAX_DIM = 0.9


def backdrop_dim_for_contrast(im: Image.Image, bg, dim: float, max_luma: float = BACKDROP_MAX_LUMA) -> float:
    """Same-colour text on text (Mitch, 2026-12-17, universal): a backdrop that is itself a card or headline (white
    letters) shows through the blur as a light ghost word and clashes with the white caption or title over it.
    Raise the dim until the lightest 3 percent of the backdrop is darker than max_luma (never past BACKDROP_MAX_DIM)."""
    small = np.asarray(im.convert("L").resize((96, 170)), dtype=float)
    lo = float(np.dot(np.array(bg, dtype=float), [0.299, 0.587, 0.114]))
    p97 = float(np.percentile(small, 97))
    while dim < BACKDROP_MAX_DIM and lo + (p97 - lo) * (1 - dim) > max_luma:
        dim = min(BACKDROP_MAX_DIM, dim + 0.02)
    return dim


CAPTION_BEHIND_MAX_LUMA = 38   # the caption band is stricter: white captions over dim grey ghost words (Nike job-0012, 2026-12-28) still read as text on text
TEXT_BEHIND_MAX_LUMA = 70  # 0-255: nothing directly behind a text box may be lighter than this (text is white or near it)


def darken_behind_text(img: Image.Image, boxes, max_luma: float = TEXT_BEHIND_MAX_LUMA) -> int:
    """Same-colour text on anything light (Mitch, 2026-12-17, universal): a small logo wordmark, ghost word or bright
    patch in the backdrop is invisible to the whole-image dim (backdrop_dim_for_contrast looks at the lightest 3
    percent, a small logo is less), so it sat under a white title (Micron video, job-0007). For each text box, every
    pixel behind it lighter than max_luma is pulled down to max_luma, with a feathered edge. Edits img in place and
    returns how many pixels it had to darken (0: nothing was behind the text)."""
    from PIL import ImageFilter
    changed = 0
    for box in boxes:
        pad = 14
        x0, y0 = max(0, int(box[0]) - pad), max(0, int(box[1]) - pad)
        x1, y1 = min(img.width, int(box[2]) + pad), min(img.height, int(box[3]) + pad)
        if x1 <= x0 or y1 <= y0:
            continue
        reg = np.asarray(img.crop((x0, y0, x1, y1)).convert("RGB"), dtype=np.float32)
        luma = reg @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
        if float(luma.max()) <= max_luma:
            continue
        f = np.where(luma > max_luma, max_luma / np.maximum(luma, 1.0), 1.0).astype(np.float32)
        fm = Image.fromarray((f * 255).astype(np.uint8), "L")
        fm = fm.filter(ImageFilter.MinFilter(9)).filter(ImageFilter.GaussianBlur(4))
        f = np.minimum(f, np.asarray(fm, dtype=np.float32) / 255.0)  # feathered, never lighter than the clamp
        out = np.clip(reg * f[..., None], 0, 255).astype(np.uint8)
        changed += int((luma > max_luma).sum())
        img.paste(Image.fromarray(out, "RGB").convert(img.mode if img.mode != "RGBA" else "RGB"), (x0, y0))
    return changed


def boxes_overlap(a, b, pad: float = 0.0) -> bool:
    return a[0] < b[2] + pad and b[0] < a[2] + pad and a[1] < b[3] + pad and b[1] < a[3] + pad


def inside(box, area, tol: float = 0.5) -> bool:
    return (box[0] >= area[0] - tol and box[1] >= area[1] - tol
            and box[2] <= area[2] + tol and box[3] <= area[3] + tol)


def _has_libass() -> bool:
    try:
        out = subprocess.run([pc.require_ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    except Exception:
        return False
    return bool(re.search(r"\bass\b", out))


# ---------------------------------------------------------------------- fonts

ANIM_TEXT_SCALES = (1.25, 1.1, 1.0, 0.85, 0.75, 0.65, 0.55)   # card text sizes tried, largest first, until the main visual spans the column
TEXT_DELAY_MAX_S = 0.6   # card words without a number are on screen this soon after the cut at the latest
MAX_PRICE_LINES = 2   # the glowing price line may appear at most this often in one video (no repetition, Mitch 2026-12-19)
UNEVEN_GAP_PX = 30   # stacked gaps may differ by at most this much (Mitch, 2026-12-24: use blank space evenly)
MAX_GAP_PX = 140   # widest allowed gap between two stacked elements of a card scene (Mitch, 2026-12-19)
LIB_KEEP_H = 0.93   # share of an animation-library page kept (its bottom source strip is cropped off)
STILL_MIN_COLUMN = 0.8   # a still card (paper border and shadow included in its width) at least this share of the column
ANIM_MIN_COLUMN = 0.88   # an animation must be at least this share of the safe column's width (Mitch, 2026-12-19)
MAX_AUTO_ANIMS = 3   # animated scenes the editor adds on top of backdrop-photo scenes (variety: photos stay in the rest)


class Fonts:
    def __init__(self):
        self.paths = pc.ensure_fonts()
        self._cache = {}

    def get(self, kind: str, size: int) -> ImageFont.FreeTypeFont:
        name = {"head": "Montserrat-ExtraBold.ttf", "body": "Inter-Medium.ttf",
                "bold": "Inter-Bold.ttf"}[kind]
        key = (name, int(size))
        if key not in self._cache:
            self._cache[key] = ImageFont.truetype(str(self.paths[name]), int(size))
        return self._cache[key]


def text_width(text: str, font) -> float:
    return font.getlength(text)


def fit_size(text: str, fonts: Fonts, kind: str, size: int, min_size: int, max_w: float) -> int:
    while size > min_size and text_width(text, fonts.get(kind, size)) > max_w:
        size -= 2
    return size


def wrap(text: str, font, max_w: float) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and text_width(trial, font) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def text_sprite(text: str, font, color, alpha: float = 1.0) -> Image.Image:
    """Tight RGBA image of one line of text."""
    x0, y0, x1, y1 = font.getbbox(text)
    img = Image.new("RGBA", (max(1, x1 - x0 + 4), max(1, y1 - y0 + 4)), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((2 - x0, 2 - y0), text, font=font,
                             fill=(*color, int(255 * alpha)))
    return img


# ------------------------------------------------------------------- elements

@dataclass
class Element:
    name: str            # for error messages
    text: str            # what it shows (numbers are checked against the data)
    img: Image.Image
    x: float
    y: float
    appear: float = 0.0  # seconds after the scene starts
    pop: bool = True
    preroll: float = 0.0  # 0..1: how far into its pop the element is on its first frame
    slam: float = 0.0     # >1: start this much bigger and land at 1.0 (hook number)
    punch: float | None = None  # a quick bump at this time (when the number is said)
    until: float | None = None  # gone from this time on (a headline cutout takes its place)
    extra_punches: list = field(default_factory=list)   # more bumps, added where a still stretch would pass 3 s (fill_visual_gaps)

    MAX_SCALE = 1.06     # pop overshoot; layout is checked at this scale

    @property
    def box(self):
        return (self.x, self.y, self.x + self.img.width, self.y + self.img.height)

    def max_box(self):
        w, h = self.img.size
        cx, cy = self.x + w / 2, self.y + h / 2
        s = max(self.MAX_SCALE, self.slam) if self.pop else 1.0
        # elements grow from their center (cards are centered on the column axis)
        return (cx - w * s / 2, cy - h * s / 2, cx + w * s / 2, cy + h * s / 2)

    def draw(self, frame: Image.Image, rel: float, pop_s: float):
        if rel < self.appear or (self.until is not None and rel >= self.until):
            return
        p = (rel - self.appear) / pop_s + self.preroll
        pt = next((t for t in ([self.punch] if self.punch is not None else []) + self.extra_punches
                   if p >= 1 and 0 <= rel - t < 0.3), None)
        if pt is not None:
            k = math.sin(math.pi * (rel - pt) / 0.3)
            w, h = self.img.size
            sc = 1 + (self.MAX_SCALE - 1) * k
            im = self.img.resize((max(1, int(w * sc)), max(1, int(h * sc))), Image.BILINEAR)
            frame.alpha_composite(im, (int(round(self.x + (w - im.width) / 2)), int(round(self.y + (h - im.height) / 2))))
            return
        if not self.pop or p >= 1:
            frame.alpha_composite(self.img, (int(round(self.x)), int(round(self.y))))
            return
        # ease-out-back from 0.86 to 1.0 with a small overshoot (max MAX_SCALE)
        if self.slam > 1:
            # lands hard: big to exact size, fully visible from frame 1
            scale = self.slam - (self.slam - 1) * (1 - (1 - p) ** 3)
            alpha = 1.0
        else:
            c = 1.6
            q = p - 1
            e = 1 + (c + 1) * q ** 3 + c * q ** 2
            scale = min(self.MAX_SCALE, 0.86 + 0.14 * e)
            alpha = min(1.0, 0.35 + p * 2.2)
        w, h = self.img.size
        sw, sh = max(1, int(w * scale)), max(1, int(h * scale))
        im = self.img.resize((sw, sh), Image.BILINEAR)
        if alpha < 1:
            a = np.asarray(im).copy()
            a[..., 3] = (a[..., 3] * alpha).astype(np.uint8)
            im = Image.fromarray(a, "RGBA")
        x = self.x + (w - sw) / 2
        frame.alpha_composite(im, (int(round(x)), int(round(self.y + (h - sh) / 2))))


@dataclass
class AnimElement(Element):
    """An animated spotlight (the analyst scene): RGBA frames played from `appear`, then held on the last
    frame. The animation does its own pop-in, so the element itself does not scale."""
    frames: list = field(default_factory=list)
    fps: int = 30
    shown_numbers: list = field(default_factory=list)   # (text, seconds after `appear` it is final on screen)

    def draw(self, frame: Image.Image, rel: float, pop_s: float):
        if rel < self.appear or (self.until is not None and rel >= self.until):
            return
        i = min(len(self.frames) - 1, int((rel - self.appear) * self.fps))
        frame.alpha_composite(self.frames[i], (int(round(self.x)), int(round(self.y))))


# ---------------------------------------------------------------- card specs

NUMERIC_ONLY = re.compile(r"^(?:up to |down |about )?[-+−▼▲]?\s?\$?\d[\d,]*(?:\.\d+)?\s?[%BMKT]?$", re.I)
LABELED = re.compile(r"^(.{1,24}?):\s*([-+−▼▲]?\s?\$?\d[\d,]*(?:\.\d+)?\s?[%BMKT]?)$", re.I)


def tone_of(value: str) -> str:
    v = value.strip().lower()
    if v.startswith(("-", "−", "▼", "down")):
        return "down"
    if v.startswith(("+", "▲")):
        return "up"
    return "highlight"


def card_spec(scene: dict) -> dict:
    """The scene's card content: its "card" object, or one derived from
    on_screen_text ("TITLE / -9.4%" style, " / " or a new line between parts)."""
    if isinstance(scene.get("card"), dict):
        spec = copy.deepcopy(scene["card"])
        if isinstance(spec.get("title"), str):
            spec["title"] = [p.strip() for p in re.split(r"\s/\s|\n", spec["title"]) if p.strip()]
        if isinstance(spec.get("big"), str):
            spec["big"] = {"text": spec["big"]}
        for it in spec.get("items", []) or []:
            it.setdefault("tone", tone_of(it.get("value", "")))
        if spec.get("big"):
            spec["big"].setdefault("tone", tone_of(spec["big"]["text"]))
        return spec
    text = scene.get("on_screen_text") or ""
    parts = [p.strip() for p in re.split(r"\s/\s|\n", text) if p.strip()]
    spec: dict = {"title": [], "items": []}
    for p in parts:
        m = LABELED.match(p)
        if m:
            spec["items"].append({"label": m.group(1), "value": m.group(2), "tone": tone_of(m.group(2))})
        elif NUMERIC_ONLY.match(p) and "big" not in spec:
            spec["big"] = {"text": p, "tone": tone_of(p)}
        elif NUMERIC_ONLY.match(p):
            spec["items"].append({"label": "", "value": p, "tone": tone_of(p)})
        else:
            spec["title"].append(p)
    if scene.get("headline"):
        spec["headline"] = {"text": scene["headline"],
                            "source": clean_source(scene.get("headline_source") or scene.get("source"))}
    return spec


# Mitch (2026-12-15): "the plain language source is never needed". A definition,
# general knowledge or our own explanation is not a data source, so no line is drawn.
NOT_A_SOURCE = re.compile(r"plain[- ]?(language|english|words)|definition|general knowledge|our own|explainer", re.I)


def clean_source(source: str | None) -> str | None:
    """The on-screen source, or None when the script's source is only a definition."""
    if not source or NOT_A_SOURCE.search(source):
        return None
    return source


def visual_kind(visual: str) -> str:
    v = (visual or "").lower()
    if "chart" in v:
        return "chart"
    if "headline" in v:
        return "headline"
    if "comparison" in v or "split" in v:
        return "comparison"
    if "clip" in v or "photo" in v or "stock" in v or "image" in v:
        return "media"
    return "stat"


def number_values(text: str) -> list[tuple[float, int]]:
    """Numbers in a piece of text as (absolute value, decimals), skipping the day
    in dates such as "Dec 10"."""
    out = []
    for m in NUM_RE.finditer(text):
        if MONTH_RE.search(text[:m.start()]):
            continue
        raw = re.sub(r"[^\d.]", "", m.group(0).replace(",", ""))
        if not raw or raw == ".":
            continue
        raw = raw.rstrip(".")
        dec = len(raw.split(".")[1]) if "." in raw else 0
        try:
            out.append((abs(float(raw)), dec))
        except ValueError:
            pass
    return out


# ------------------------------------------------------------------- captions

@dataclass
class Token:
    text: str
    start: float
    end: float


def written_tokens(scene_text: str, scene_words: list[dict]) -> list[Token]:
    """Caption tokens in the script's written form ("$210.15", "-9.4%") with
    times from the spoken words ("210 dollars and 15 cents"). Falls back to the
    spoken words if the two can't be lined up."""
    import narrate

    written = scene_text.split()
    counts, k = [], 0
    for w in written:
        said = narrate.spoken(w).split()
        n = len(said)
        # "dollars" is said once per sentence ("860 dollars, now 803"): a later price has no unit word
        if n >= 2 and said[-1].rstrip(",.;:?!") in ("dollars", "dollar") and \
                not (k + n - 1 < len(scene_words) and scene_words[k + n - 1]["word"].lower().startswith("dollar")):
            n -= 1
        counts.append(n)
        k += n
    if sum(counts) != len(scene_words):
        return [Token(w["word"], w["start"], w["end"]) for w in scene_words]
    out, k = [], 0
    for w, n in zip(written, counts):
        if n == 0:
            if out:
                out[-1].text += " " + w
            continue
        out.append(Token(w, scene_words[k]["start"], scene_words[k + n - 1]["end"]))
        k += n
    return out


def display(word: str) -> str:
    w = word.strip()
    w = re.sub(r"\s*[—–…]+\s*$", "", w)          # a dash or ellipsis is a pause, not caption text
    w = re.sub(r"^[—–…]+\s*", "", w)
    w = re.sub(r"[,;:]+$", "", w)
    w = re.sub(r"(?<![\d])\.+$", "", w)          # sentence full stop, not a decimal
    w = re.sub(r"(?<=\d)\.$", "", w)
    w = re.sub(r"^([-+−]?)\$(\d[\d,]*\.\d+)$", _caption_price, w)
    return w.strip('"“”')


def _caption_price(m: re.Match) -> str:
    """A caption shows a price the way the voice says it ("$210.15" is heard as
    "210 dollars", so the caption reads "$210"); prices under $40 keep cents.
    On-screen cards and the chart still show the exact price."""
    import narrate
    value = float(m.group(2).replace(",", ""))
    if value < narrate.CENTS_BELOW:
        return m.group(0)
    return f"{m.group(1)}${narrate.spoken_dollars(value):,}"


@dataclass
class CaptionGroup:
    tokens: list[Token]
    start: float
    end: float


class Captions:
    """Word-timed captions in their own band. Style (templates/edit-styles.json
    "captions"): "word_pop" shows up to 3 words, the spoken word bigger and in
    the highlight color, signed numbers in their up/down color, with a dark
    outline (stroke) or a box behind the words."""

    def __init__(self, groups: list[CaptionGroup], frame: Frame, fonts: Fonts, brand: dict, layout: dict,
                 style: dict | None = None):
        self.groups = groups
        self.frame = frame
        self.fonts = fonts
        self.layout = layout
        c = brand["colors"]
        self.fg = rgb(c["text"])
        self.style = dict(DEFAULT_EDIT_STYLE["captions"], **(style or {}))
        self.hl = rgb(c.get(self.style.get("active_color", "highlight"), c["highlight"]))
        self.up, self.down = rgb(c["up"]), rgb(c["down"])
        self.highlight = brand.get("captions", {}).get("highlight_spoken_word", True)
        self._cache: dict = {}

    @staticmethod
    def max_width(frame: Frame, style: dict | None) -> float:
        """Room for a caption line, leaving space for the bigger active word."""
        scale = float((style or {}).get("active_scale", 1.0) or 1.0)
        return (frame.col[1] - frame.col[0] - 60) / max(1.0, scale)

    def shown(self, word: str) -> str:
        w = display(word)
        return w.upper() if self.style.get("uppercase") else w

    def tone_color(self, word: str):
        if not self.style.get("number_tone_colors") or not re.search(r"\d", word):
            return None
        if word.startswith(("-", "−", "▼")):
            return self.down
        if word.startswith(("+", "▲")):
            return self.up
        return None

    @classmethod
    def build(cls, narration: dict, scenes: list[dict], frame: Frame, fonts: Fonts,
              brand: dict, layout: dict, style: dict | None = None) -> "Captions":
        max_words = min(layout["caption_max_words"],
                        brand.get("captions", {}).get("max_words_on_screen", 3),
                        int((style or {}).get("max_words", 3)))
        upper = bool((style or {}).get("uppercase"))
        max_w = cls.max_width(frame, style)
        groups: list[CaptionGroup] = []
        for ns, sc in zip(narration["scenes"], scenes):
            toks = [t for t in written_tokens(sc.get("voiceover") or ns["text"], ns["words"])
                    if display(t.text)]
            cur: list[Token] = []
            for t in toks:
                trial = cur + [t]
                words = " ".join(display(x.text) for x in trial)
                words = words.upper() if upper else words
                size = fit_size(words, fonts, "head", layout["caption_font_px"],
                                layout["caption_min_font_px"], max_w)
                too_wide = text_width(words, fonts.get("head", size)) > max_w
                if cur and (len(trial) > max_words or too_wide):
                    groups.append(CaptionGroup(cur, cur[0].start, cur[-1].end))
                    cur = [t]
                else:
                    cur = trial
                if re.search(r"[.!?,;:]$", t.text):
                    groups.append(CaptionGroup(cur, cur[0].start, cur[-1].end))
                    cur = []
            if cur:
                groups.append(CaptionGroup(cur, cur[0].start, cur[-1].end))
        # Each group stays up until the next one, unless there is a long pause.
        for a, b in zip(groups, groups[1:]):
            a.end = b.start if b.start - a.end < 0.6 else a.end + 0.25
        if groups:
            groups[0].start = 0.0
            groups[-1].end += 0.3
        return cls(groups, frame, fonts, brand, layout, style)

    def active(self, t: float) -> int | None:
        for i, g in enumerate(self.groups):
            if g.start <= t < g.end:
                return i
        return None

    def sprite(self, gi: int, hi: int | None) -> Image.Image:
        key = (gi, hi)
        if key in self._cache:
            return self._cache[key]
        st = self.style
        g = self.groups[gi]
        words = [self.shown(t.text) for t in g.tokens]
        size = fit_size(" ".join(words), self.fonts, "head", self.layout["caption_font_px"],
                        self.layout["caption_min_font_px"], self.max_width(self.frame, st))
        act = float(st.get("active_scale", 1.0) or 1.0) if self.highlight else 1.0
        stroke = int(st.get("stroke_px", 0) or 0)
        boxed = bool(st.get("box", True))
        font = self.fonts.get("head", size)
        big = self.fonts.get("head", int(round(size * act)))
        space = text_width(" ", font)
        fonts = [big if (i == hi and act != 1.0) else font for i in range(len(words))]
        widths = [text_width(w, f) for w, f in zip(words, fonts)]
        asc, desc = big.getmetrics()
        pad_x, pad_y = (26, 16) if boxed else (stroke + 4, stroke + 4)
        w = int(sum(widths) + space * (len(words) - 1) + 2 * pad_x)
        h = int(asc + desc + 2 * pad_y)
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        if boxed:
            d.rounded_rectangle((0, 0, w - 1, h - 1), 18, fill=(0, 0, 0, 165))
        base = pad_y + asc  # shared baseline, so the bigger word sits on the same line
        x = pad_x
        for i, (word, ww, f) in enumerate(zip(words, widths, fonts)):
            tone = self.tone_color(word)
            color = tone or (self.hl if (self.highlight and i == hi) else self.fg)
            if tone and self.highlight and i != hi and st.get("style") == "word_pop":
                color = tuple(int(0.55 * c + 0.45 * 255) for c in tone)  # lighter until spoken
            fa, _ = f.getmetrics()
            d.text((x, base - fa), word, font=f, fill=(*color, 255),
                   stroke_width=stroke, stroke_fill=(8, 10, 20, 255))
            x += ww + space
        self._cache[key] = img
        return img

    def box_of(self, img: Image.Image) -> tuple[float, float, float, float]:
        bt, bb = self.frame.band
        x = self.frame.cx - img.width / 2
        y = (bt + bb) / 2 - img.height / 2
        return (x, y, x + img.width, y + img.height)

    def draw(self, frame: Image.Image, t: float):
        gi = self.active(t)
        if gi is None:
            return
        g = self.groups[gi]
        hi = None
        for i, tok in enumerate(g.tokens):
            if tok.start - 0.02 <= t:
                hi = i
        img = self.sprite(gi, hi)
        x0, y0, _, _ = self.box_of(img)
        p = min(1.0, (t - g.start) / 0.09)
        if p < 1:
            s = 0.92 + 0.08 * p
            im = img.resize((max(1, int(img.width * s)), max(1, int(img.height * s))), Image.BILINEAR)
            frame.alpha_composite(im, (int(x0 + (img.width - im.width) / 2), int(y0 + (img.height - im.height) / 2)))
        else:
            frame.alpha_composite(img, (int(x0), int(y0)))

    def check(self) -> list[str]:
        """Every caption, with any word highlighted, fits inside its band."""
        bad = []
        band = (self.frame.safe[0], self.frame.band[0], self.frame.safe[2], self.frame.band[1])
        for gi, g in enumerate(self.groups):
            for hi in [None, *range(len(g.tokens))]:
                box = self.box_of(self.sprite(gi, hi))
                if not inside(box, band):
                    bad.append(f"caption {' '.join(t.text for t in g.tokens)!r} leaves the caption band")
                    break
        return bad


# --------------------------------------------------------------------- scenes

@dataclass
class Scene:
    index: int           # 1-based, as in the script and sources.json
    kind: str            # stat, headline, comparison, media, chart
    start: float
    end: float
    data: dict
    elements: list[Element] = field(default_factory=list)
    overlay: Image.Image | None = None
    overlay_box: tuple | None = None
    overlay_window: tuple[float, float] | None = None
    overlay_intro: list | None = None   # HyperFrames entrance frames of the cutout (full frame RGBA), None = plain fade
    media: dict | None = None
    media_role: str | None = None    # "main" (stock clip beat), "backdrop" (behind a card), "chart_intro"
    intro_s: float = 0.0             # chart_intro: seconds the clip plays before the chart
    chart_range: tuple[float, float] | None = None
    chart_r: object = None           # this scene's own chart renderer (the hook chart is shorter, hook text sits above it)
    tone: str = "highlight"
    text_scale: float = 1.0          # how much the card text was scaled up to fill empty space
    tokens: list = field(default_factory=list)  # the written numbers/words of the voiceover with their times
    hide_price: bool = False         # chart scene: the voice says prices that are not the readout's price, so no running price shows
    hide_change: bool = False        # chart scene: the voice says another percent than the readout's, so the readout shows the price only
    header_final: bool = False       # chart scene: the readout shows the final exact price from frame 1 (the voice says it)

    @property
    def length(self) -> float:
        return self.end - self.start


class CardBuilder:
    """Lays out a scene's card as a stack of elements inside the content area."""

    def __init__(self, frame: Frame, fonts: Fonts, brand: dict, layout: dict):
        self.f, self.fonts, self.layout = frame, fonts, layout
        c = brand["colors"]
        self.colors = {"text": rgb(c["text"]), "up": rgb(c["up"]), "down": rgb(c["down"]),
                       "highlight": rgb(c["highlight"]), "bg": rgb(c["background"])}

    def color(self, tone: str):
        return self.colors.get(tone, self.colors["highlight"])

    def build(self, scene: Scene, spec: dict, top: float, tokens: list[Token], hook: bool,
              bottom_anchor: bool = False, source: str | None = None, credit: str | None = None,
              body_anchor: float | None = None) -> list[Element]:
        """Card elements for one scene. `top` is the first free row (below an
        overlay, if one is showing). With format boxes, the title goes in the
        hook_text box, everything else in main_visual, and source lines in
        source_line; without them, one stack fills the content area."""
        L, f = self.layout, self.f
        boxes = f.boxes
        if boxes:
            head_zone = boxes["hook_text"]
            body_zone = list(boxes["main_visual"])
            if top > head_zone[1] + 12:         # an overlay covers hook_text: one stack below it (a few px of padding do not count)
                head_zone = None
                body_zone[1] = max(body_zone[1], top)
        else:
            head_zone = None
            body_zone = [f.content[0], top, f.content[2], f.content[3]]
        # Everything is centered on the frame's axis (composition in brand.json); the zone's
        # x range is narrowed to the column so left and right margins match.
        cx = f.cx
        half = min(cx - max(body_zone[0], f.col[0]), min(body_zone[2], f.col[1]) - cx)
        left, right = cx - half, cx + half
        width = (right - left) / Element.MAX_SCALE - 2  # room for the pop overshoot

        def at_number(text: str) -> float | None:
            vals = number_values(text)
            if not vals:
                return None
            for tok in tokens:
                tv = number_values(tok.text)
                if any(abs(a - b) < 1e-9 for a, _ in vals for b, _ in tv):
                    return max(0.0, tok.start - scene.start - L["lead_s"])
            return None

        def at_words(text: str) -> float | None:
            """When the first long word of a line is spoken (for lines that come in on cue)."""
            words = [w for w in re.findall(r"[a-z']+", text.lower()) if len(w) > 3]
            for w in words[:2]:
                for tok in tokens:
                    if re.sub(r"[^a-z']", "", tok.text.lower()) == w:
                        return max(0.0, tok.start - scene.start - L["lead_s"])
            return None

        # source and credit lines
        foot: list[Element] = []
        source = clean_source(source)
        lines = [(n, ln) for n, ln in (("source", f"Source: {source}" if source else None), ("credit", credit)) if ln]
        if boxes:
            fz = boxes["source_line"]
            y = fz[1]
            room = 2 * min(cx - max(fz[0], f.col[0]), min(fz[2], f.col[1]) - cx) - 4  # text_sprite adds 4 px around the text
            if len(lines) > 1:
                # The source_line box holds one line: a photo credit joins the source on it.
                joined = "  |  ".join(ln for _, ln in lines)
                size = fit_size(joined, self.fonts, "body", L["source_px"], 16, room)
                if text_width(joined, self.fonts.get("body", size)) <= room:
                    lines = [("source", joined)]
            for name, line in lines:
                size = fit_size(line, self.fonts, "body", L["source_px"], 16, room)
                img = text_sprite(line, self.fonts.get("body", size), self.colors["text"], 0.78)
                foot.append(Element(name, line, img, cx - img.width / 2, y, 0.0, pop=False))
                y += img.height + 8
        else:
            y_foot = body_zone[3]
            for name, line in reversed(lines):
                size = fit_size(line, self.fonts, "body", L["source_px"], 16, width)
                img = text_sprite(line, self.fonts.get("body", size), self.colors["text"], 0.78)
                y_foot -= img.height
                foot.append(Element(name, line, img, cx - img.width / 2, y_foot, 0.0, pop=False))
                y_foot -= 10
            body_zone[3] = y_foot - 14

        def title_blocks(max_px: int, w: float) -> list:
            out = []
            if spec.get("kicker"):
                k = spec["kicker"].upper()
                size = fit_size(k, self.fonts, "bold", L["kicker_px"], 22, w)
                out.append(("kicker", k, text_sprite(k, self.fonts.get("bold", size), self.colors["highlight"]), 0, None))
            title = spec.get("title") or []
            if title:
                # Keep each part of the title on one line if it fits at the minimum size.
                sizes = [fit_size(part.upper(), self.fonts, "head", max_px, min(L["title_min_px"], max_px), w)
                         for part in title]
                fits = all(text_width(part.upper(), self.fonts.get("head", sz)) <= w
                           for part, sz in zip(title, sizes))
                size = min(sizes) if fits else max_px  # too long for one line: wrap
                while True:
                    font = self.fonts.get("head", size)
                    tl = [(ln, i) for i, part in enumerate(title) for ln in wrap(part.upper(), font, w)]
                    if len(tl) <= 4 or size <= 40:
                        break
                    size -= 4
                for j, (ln, part_i) in enumerate(tl):
                    color = self.colors["highlight"] if (len(title) > 1 and part_i == len(title) - 1) else self.colors["text"]
                    img = text_sprite(ln, font, color)
                    out.append((f"title {j + 1}", ln, img, int(img.height * 0.08) + 2 if j or out else 0, None))
                if L.get("accent") and not hook:
                    bar = Image.new("RGBA", (150, 12), (0, 0, 0, 0))
                    ImageDraw.Draw(bar).rounded_rectangle((0, 0, 149, 11), 6, fill=(*self.colors["highlight"], 255))
                    out.append(("accent", "", bar, L["gap_px"] * 0.6, -1.0))
            return out

        def height(bl) -> float:
            return sum((g if i else 0) + (im.height if im is not None else items_h)
                       for i, (_, _, im, g, _) in enumerate(bl))

        body: list = []
        if spec.get("headline"):
            hd = spec["headline"]
            body.append(("headline", hd["text"], self.headline_panel(hd, width), L["gap_px"], None))
        big = spec.get("big")
        if big:
            room = width / (L["hook_slam_scale"] if hook else Element.MAX_SCALE) - 4
            size = fit_size(big["text"], self.fonts, "head", L["hook_big_px"] if hook else L["big_px"],
                            L["big_min_px"], room)
            img = text_sprite(big["text"], self.fonts.get("head", size), self.color(big.get("tone", "highlight")))
            grow = img.height * (L["hook_slam_scale"] - 1) / 2 if hook else img.height * 0.03
            body.append(("big number", big["text"], img, L["gap_px"] * 0.6 + grow,
                         None if hook else at_number(big["text"])))
            if grow > 4:  # room below for the slam / pop so nothing touches it
                body.append(("spacer", "", Image.new("RGBA", (1, int(grow)), (0, 0, 0, 0)), 0, None))
        items = spec.get("items") or []
        if items:
            body.append(("items", " | ".join(f"{i.get('label', '')} {i['value']}" for i in items),
                         None, L["gap_px"], None))
        if spec.get("sub"):
            # On the hook the second line is a headline too: big, bold, in the highlight color.
            kind, size, color = (("head", L["hook_sub_px"], self.colors["highlight"]) if hook
                                 else ("bold", L["sub_px"], self.colors["text"]))
            text = spec["sub"].upper() if hook else spec["sub"]
            sl = wrap(text, self.fonts.get(kind, size), width)
            while len(sl) > 2 and size > 28:
                size -= 2
                sl = wrap(text, self.fonts.get(kind, size), width)
            at = at_words(spec["sub"])
            for j, ln in enumerate(sl[:2]):
                img = text_sprite(ln, self.fonts.get(kind, size), color, 1.0 if hook else 0.92)
                body.append((f"sub {j + 1}", ln, img, int(img.height * 0.1) + 4 if j else L["gap_px"] * 0.6, at))
        if spec.get("note"):
            size = fit_size(spec["note"], self.fonts, "bold", L["sub_px"] - 4, 24, width)
            body.append(("note", spec["note"], text_sprite(spec["note"], self.fonts.get("bold", size),
                                                          self.colors["highlight"]), L["gap_px"] * 0.6, None))

        # items row: label over value, side by side
        item_cols: list[list[tuple[str, str, Image.Image]]] = []
        if items:
            col_w = (width - 40 * (len(items) - 1)) / len(items)
            vsize = min(fit_size(i["value"], self.fonts, "head", L["item_value_px"], 48, col_w) for i in items)
            for it in items:
                col = []
                if it.get("label"):
                    lsize = fit_size(it["label"], self.fonts, "bold", L["item_label_px"], 22, col_w)
                    col.append(("item label", it["label"], text_sprite(it["label"], self.fonts.get("bold", lsize), self.colors["text"], 0.9)))
                col.append(("item value", it["value"], text_sprite(it["value"], self.fonts.get("head", vsize), self.color(it.get("tone")))))
                if it.get("note"):
                    nsize = fit_size(it["note"], self.fonts, "body", 30, 20, col_w)
                    col.append(("item note", it["note"], text_sprite(it["note"], self.fonts.get("body", nsize), self.colors["text"], 0.75)))
                item_cols.append(col)
        items_h = max((sum(im.height for _, _, im in col) + 10 * (len(col) - 1) for col in item_cols), default=0)

        # Place the stacks.
        stacks = []  # (blocks, top, bottom, anchor)
        if head_zone:
            hw = width
            hz_h = head_zone[3] - head_zone[1]
            px = L["title_px"]
            head = title_blocks(px, hw)
            while head and height(head) > hz_h and px > 40:
                px -= 4
                head = title_blocks(px, hw)
            if head and height(head) > hz_h:
                raise EditError(f"scene {scene.index}: the title does not fit the hook_text box; shorten it")
            # One stack from the top of hook_text to the bottom of main_visual (Mitch,
            # 2026-12-15: "space used bad"): a short title and a short body used to sit in
            # their own boxes with a hole between them. Together they are centered, and
            # the checks still hold because nothing else shares the stack's zone.
            # a top-anchored stack (an animation sits under it) starts a few px inside the box so the pop overshoot stays in it
            stacks.append((head + body, head_zone[1] + (10 if body_anchor == 0.0 else 0), body_zone[3], 0.5 if body_anchor is None else body_anchor))
        else:
            blocks = title_blocks(L["title_px"], width) + body
            anchor = 1.0 if bottom_anchor else L["card_anchor"]
            stacks.append((blocks, body_zone[1], body_zone[3], anchor if body_anchor is None else body_anchor))

        elements: list[Element] = []
        t_next = 0.0
        for blocks, s_top, s_bottom, anchor in stacks:
            total = height(blocks)
            free = s_bottom - s_top
            if total > free:
                raise EditError(f"scene {scene.index}: the card needs {total:.0f} px but only {free:.0f} px are free "
                                "in its area; shorten its text")
            y = s_top + (free - total) * anchor
            for i, (name, text, img, gap, at) in enumerate(blocks):
                y += gap if i else 0
                if name == "spacer":
                    appear = 0.0
                elif name == "accent":
                    appear = -1.0  # set below, once the other times are known
                elif hook and (name.startswith(("title", "kicker", "big")) or at is None):
                    appear = 0.0
                elif at is not None:
                    # Words without a number show within TEXT_DELAY_MAX_S of the cut (Mitch, 2026-12-19: the animation was up
                    # for seconds while the text above it had not arrived, a big blank gap). Numbers still land on the word.
                    appear = at if re.search(r"\d", text or "") else min(at, TEXT_DELAY_MAX_S)
                else:
                    appear = t_next
                    t_next += L["stagger_s"] * (0.4 if name.startswith(("title", "kicker")) else 1)
                if img is not None:
                    el = Element(name, text, img, cx - img.width / 2, y, appear, preroll=0.45 if hook else 0.0)
                    if hook and name == "big number":
                        el.slam, el.preroll = L["hook_slam_scale"], 0.0
                        said = at_number(text)
                        if said is not None and said > L["pop_s"] + 0.2:
                            el.punch = said + L["lead_s"]
                    elements.append(el)
                    y += img.height
                    continue
                # items row
                col_w = (width - 40 * (len(item_cols) - 1)) / len(item_cols)
                prev_ap = None
                for ci, (col, it) in enumerate(zip(item_cols, items)):
                    x = left + ci * (col_w + 40)
                    mid = x + col_w / 2
                    cy = y
                    at_i = at_number(it["value"])
                    if hook:
                        ap = 0.0
                    elif at_i is not None:
                        ap = at_i
                    elif prev_ap is not None:
                        ap = prev_ap + L["stagger_s"]
                    else:
                        ap = appear
                    if prev_ap is not None:
                        ap = max(ap, prev_ap + 0.15)  # left to right, always in order
                    prev_ap = ap
                    for (nm, tx, im) in col:
                        elements.append(Element(f"{nm} {ci + 1}", tx, im, mid - im.width / 2, cy, ap, preroll=0.45 if hook else 0.0))
                        cy += im.height + 10
                    if ci:
                        bar = Image.new("RGBA", (3, int(items_h)), (*self.colors["text"], 60))
                        elements.append(Element(f"divider {ci}", "", bar, x - 21, y, ap, pop=False))
                y += items_h
        # The accent bar comes in where the card would otherwise sit still longest.
        for el in elements:
            if el.name == "accent":
                times = sorted({0.0, scene.length} | {e.appear for e in elements if e.name != "accent"})
                a, b = max(zip(times, times[1:]), key=lambda ab: ab[1] - ab[0])
                el.appear = min(a + (b - a) / 2, a + 2.5) if b - a > 2.0 else 0.15
        return elements + foot

    def headline_panel(self, hd: dict, width: float) -> Image.Image:
        pad = 26
        font = self.fonts.get("bold", self.layout["headline_px"])
        lines = wrap(hd["text"], font, width - 2 * pad)
        size = self.layout["headline_px"]
        while len(lines) > 4 and size > 30:
            size -= 2
            font = self.fonts.get("bold", size)
            lines = wrap(hd["text"], font, width - 2 * pad)
        if len(lines) > 4:
            raise EditError(f"headline too long for the card: {hd['text'][:60]}...")
        sfont = self.fonts.get("body", 28)
        asc, desc = font.getmetrics()
        lh = asc + desc + 4
        src = hd.get("source") or ""
        h = int(pad * 2 + lh * len(lines) + (40 if src else 0))
        img = Image.new("RGBA", (int(width), h), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, int(width) - 1, h - 1), 22, fill=(29, 36, 72, 255))
        y = pad
        for ln in lines:
            d.text((pad, y), ln, font=font, fill=(*self.colors["text"], 255))
            y += lh
        if src:
            d.text((pad, y + 6), src, font=sfont, fill=(*self.colors["text"], 190))
        return img


# --------------------------------------------------------------------- inputs

@dataclass
class JobPaths:
    root: Path
    job_id: str

    @property
    def job(self): return self.root / "jobs" / f"{self.job_id}.json"
    @property
    def script(self): return self.root / "scripts" / f"{self.job_id}.json"
    @property
    def topic(self): return self.root / "data" / self.job_id / "topic.json"
    @property
    def assets(self): return self.root / "assets" / self.job_id
    @property
    def sources(self): return self.assets / "sources.json"
    @property
    def narration(self): return self.assets / "narration.json"
    @property
    def out(self): return self.root / "output" / f"{self.job_id}.mp4"


def script_scenes(script: dict) -> list[dict]:
    scenes = script.get("scenes")
    if scenes is None and isinstance(script.get("script"), dict):
        scenes = script["script"].get("scenes")
    if scenes is None and isinstance(script.get("script"), list):
        scenes = script["script"]
    if not scenes:
        raise EditError("the script has no scenes")
    out = []
    for s in scenes:
        s = dict(s)
        s.setdefault("voiceover", next((s[k] for k in ("voiceover_line", "vo", "narration", "line", "text")
                                        if isinstance(s.get(k), str)), ""))
        out.append(s)
    return out


def load_sources(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = json.loads(path.read_text())
    return data.get("assets", []) if isinstance(data, dict) else data


def resolve_path(root: Path, file: str) -> Path:
    p = Path(file)
    return p if p.is_absolute() else root / p


def find_music_entry(sources: list[dict], music: Path, root: Path) -> dict | None:
    for e in sources:
        f = e.get("file")
        if f and resolve_path(root, f).resolve() == music.resolve():
            return e
    return None


def chart_series(topic: dict | None, scene_chart: dict | None, demo: bool, today: dt.date):
    """Resolve the chart story the same way price_chart.py does: prices from
    Yahoo Finance (or made-up with --demo), the event day, the timeframe."""
    fields = {}
    if topic:
        fields = dict(topic.get("chart", topic))
    if scene_chart:
        fields.update(scene_chart)
    if not fields.get("ticker"):
        raise EditError("a price chart scene needs a ticker: add a \"chart\" section to data/<id>/topic.json")
    story = pc.Story(**{k: fields.get(k) for k in ("kind", "event_time", "headline", "headline_source")
                        if fields.get(k) is not None})
    if fields.get("event_date"):
        story.event_date = dt.date.fromisoformat(fields["event_date"])
    pc.validate_story(story)
    start = dt.date.fromisoformat(fields["start"]) if fields.get("start") else None
    end = dt.date.fromisoformat(fields["end"]) if fields.get("end") else None
    ticker = fields["ticker"]

    def get(a, b):
        return pc.demo_prices(ticker, a, b) if demo else pc.fetch_prices(ticker, a, b)

    auto_how = None
    if story.event_date is None and story.wants_auto_event():
        ev = pc.find_event(get(start or today - dt.timedelta(days=pc.AUTO_LOOKBACK_DAYS), end or today), story)
        story.event_date, auto_how = ev.date, ev.how_found
    if story.event_date is not None and not (start and end):
        ds, de = pc.default_window(story.event_date, today)
        start, end = start or ds, end or de
    if not (start and end):
        raise EditError("the chart needs start and end dates, or an event")
    series = get(start, end)
    event = pc.find_event(series, story)
    if event and auto_how:
        event.auto, event.how_found = True, auto_how
        if pc.find_event(series, pc.Story(kind=story.kind)).index != event.index:
            event.how_found = ""
    return series, story, event


def data_numbers(obj, out: list[float]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float)):
        out.append(abs(float(obj)))
    elif isinstance(obj, str):
        out.extend(v for v, _ in number_values(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            data_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            data_numbers(v, out)


def _spoken_price(value: float) -> float | None:
    """A price rounded the way the voiceover says it (nearest 10 or 100 for big prices)."""
    import narrate
    return float(narrate.spoken_dollars(value)) if value >= narrate.CENTS_BELOW else None


WHOLE_DOLLAR_MIN = 100.0   # only prices of $100 or more are rounded to whole dollars; a $15 stock keeps its cents


def round_tiny_price_gaps(text: str, closes: list[float]) -> str:
    """A dollar amount with cents that is a hair off a chart close ($366.24 beside a $366.18 close) is shown
    as the whole-dollar price both round to ($366), so the screen never shows one price two ways
    (Mitch, 2026-12-16). Only for large prices (WHOLE_DOLLAR_MIN, $100): a $15 stock keeps its cents. Exact closes and real differences are left alone."""
    def fix(m):
        v = float(m.group(1).replace(",", ""))
        if v < WHOLE_DOLLAR_MIN or any(abs(v - c) < 0.005 for c in closes):
            return m.group(0)
        near = [c for c in closes if c and abs(v - c) / c < 0.0025 and round(v) == round(c)]
        return f"${round(v):,}" if near else m.group(0)
    return re.sub(r"\$([\d,]+\.\d{2})\b", fix, text or "")


def _round_strings(obj, closes):
    if isinstance(obj, str):
        return round_tiny_price_gaps(obj, closes)
    if isinstance(obj, list):
        return [_round_strings(x, closes) for x in obj]
    if isinstance(obj, dict):
        return {k: _round_strings(v, closes) for k, v in obj.items()}
    return obj


def price_mismatches(texts: list[str], closes: list[float]) -> list[str]:
    """Dollar amounts with cents that sit within 1 percent of a chart close without being one of them:
    the same price shown two ways (for example $366.24 on a card, $366.18 on the chart)."""
    out = []
    for t in texts:
        for m in re.finditer(r"\$([\d,]+\.\d{2})", t or ""):
            v = float(m.group(1).replace(",", ""))
            if any(abs(v - c) < 0.005 for c in closes):
                continue
            near = [c for c in closes if c and abs(v - c) / c < 0.01]
            if near:
                nearest = min(near, key=lambda c: abs(v - c))
                out.append(f"${v:,.2f} vs chart close ${nearest:,.2f}")
    return sorted(set(out))


def untraced_numbers(texts: list[str], known: list[float]) -> list[str]:
    """Numbers shown on screen that match no number in the job's data at the
    precision shown. Years and small counts are allowed."""
    bad = []
    for text in texts:
        for v, dec in number_values(text):
            if dec == 0 and (v <= 10 or 1990 <= v <= 2100):
                continue
            if not any(round(k, dec) == round(v, dec) for k in known) and not (
                    dec == 0 and any(_spoken_price(k) == v for k in known)):
                bad.append(f"{v:.{dec}f} in {text!r}")
    return sorted(set(bad))


# ---------------------------------------------------------------------- audio

def _hit_wave(sr: int) -> np.ndarray:
    """Low thump: a falling sine sweep plus a short click. Peak 1.0."""
    n = int(0.22 * sr)
    t = np.arange(n) / sr
    freq = 95 * np.exp(-t * 9) + 42
    body = np.sin(2 * np.pi * np.cumsum(freq) / sr) * np.exp(-t * 16)
    click = np.random.default_rng(7).standard_normal(n) * np.exp(-t * 180) * 0.35
    sig = body + click
    return sig / np.max(np.abs(sig))


def _whoosh_wave(sr: int, seconds: float = 0.34) -> tuple[np.ndarray, float]:
    """Air whoosh: noise through a band-pass whose center sweeps up then down,
    swelling to a peak. Returns the wave (peak 1.0) and the peak time, so the
    peak can sit on the cut."""
    n = int(seconds * sr)
    rng = np.random.default_rng(11)
    noise = rng.standard_normal(n)
    t = np.arange(n) / n
    center = 500 + 2600 * np.sin(np.pi * t) ** 2          # Hz
    # time-varying 2-pole resonant band-pass (state variable filter)
    low = band = 0.0
    out = np.empty(n)
    q = 0.7
    for i in range(n):
        f = 2 * math.sin(math.pi * center[i] / sr)
        low += f * band
        high = noise[i] - low - q * band
        band += f * high
        out[i] = band
    peak_at = 0.62
    env = np.where(t < peak_at, (t / peak_at) ** 2, ((1 - t) / (1 - peak_at)) ** 1.5)
    sig = out * env
    return sig / (np.max(np.abs(sig)) or 1.0), peak_at * seconds


def make_sfx(path: Path, duration: float, events: list[tuple[float, str]], sfx: dict,
             sr: int = 48000) -> list[dict]:
    """One mono track the length of the video with our own generated sounds:
    "hit" (low thump) and "whoosh" (air sweep peaking on the cut). Events closer
    than sfx["min_gap_s"] to the previous one are dropped, so sounds never
    pile up. Returns the events kept."""
    n = int(math.ceil(duration * sr))
    track = np.zeros(n)
    hit = _hit_wave(sr)
    whoosh, w_peak = _whoosh_wave(sr)
    kept, last = [], -1e9
    gap = float(sfx.get("min_gap_s", 0.6))
    for t, kind in sorted(events):
        if t - last < gap and not (t == 0.0 and kind == "hit"):
            continue
        if kind == "hit":
            snd, offset, gain = hit, 0.0, float(sfx.get("hit_gain", 0.35))
        else:
            snd, offset, gain = whoosh, w_peak, float(sfx.get("whoosh_gain", 0.16))
        i0 = int(round((t - offset) * sr))
        w = snd
        if i0 < 0:
            w, i0 = w[-i0:], 0
        w = w[: max(0, n - i0)]
        track[i0:i0 + len(w)] += w * gain
        kept.append({"time": round(t, 3), "sound": kind})
        last = t
    data = (np.clip(track, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wv:
        wv.setnchannels(1)
        wv.setsampwidth(2)
        wv.setframerate(sr)
        wv.writeframes(data.tobytes())
    return kept


def audio_filter(duration: float, music: bool, music_lufs: float, target_lufs: float = -14,
                 voice_lufs: float = -16) -> str:
    """Voice on top, always. The voice is set to a fixed level, the music sits far
    under it and ducks another ~10 dB while words are spoken. The master is a fixed
    gain plus a peak limiter: a dynamic loudnorm on the full mix would lift the
    music back up in every pause between sentences."""
    d = f"{duration:.3f}"
    master = f"volume={target_lufs - voice_lufs:.1f}dB,alimiter=limit=0.84:attack=5:release=50:level=0,aresample=48000"
    voice = (f"[1:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={voice_lufs}:TP=-3:LRA=7,"
             # Clarity (Mitch, 2026-12-19: the voice sounds good but is not clear enough): rumble out, a presence lift on the
             # consonants (3.2 kHz) and "air" (6.5 kHz), and a gentle compressor so quiet word endings stay audible.
             "highpass=f=80,equalizer=f=3200:t=q:w=1.2:g=3,equalizer=f=6500:t=q:w=1.5:g=1.5,"
             "acompressor=threshold=0.1:ratio=2.2:attack=8:release=120:makeup=1.5,"
             f"apad=whole_dur={d}[voice]")
    hit = f"[2:a]aresample=48000,aformat=channel_layouts=stereo,apad=whole_dur={d}[hit]"
    if not music:
        return f"{voice};{hit};[voice][hit]amix=inputs=2:normalize=0:duration=first,{master}[aout]"
    return (f"{voice};{hit};"
            f"[3:a]aresample=48000,aformat=channel_layouts=stereo,loudnorm=I={music_lufs}:TP=-9:LRA=7,lowpass=f=5200,"
            f"atrim=0:{d},asetpts=N/SR/TB,apad=whole_dur={d}[music];"
            "[voice]asplit=2[v][key];"
            "[music][key]sidechaincompress=threshold=0.03:ratio=6:attack=10:release=400:makeup=1[duck];"
            f"[v][duck][hit]amix=inputs=3:normalize=0:duration=first,{master}[aout]")


# ---------------------------------------------------------------------- media

class MediaSource:
    """A photo or a video clip, cover-cropped to 9:16, with camera motion from
    the edit style: a slow Ken Burns zoom and drift, plus quick punch-ins
    (alternating zoom steps that settle fast, like a jump cut) every few seconds.
    As a backdrop it is also dimmed and blurred so a card on top stays readable.
    Only this background layer ever moves; text sits on top, unmoved."""

    def __init__(self, path: Path, W: int, H: int, fps: int, seconds: float, camera: dict | None = None,
                 backdrop: dict | None = None, direction: int = 1):
        self.path, self.W, self.H, self.fps, self.seconds = path, W, H, fps, seconds
        cam = dict(DEFAULT_EDIT_STYLE["camera"], **(camera or {}))
        self.kb_zoom = max(1.0, float(cam["ken_burns_zoom"]))
        self.pan = float(cam["ken_burns_pan_px"]) * direction
        self.reverse = bool(cam.get("continuous")) and direction < 0   # even scenes play the move backwards
        self.punch = max(1.0, float(cam["punch_in_scale"]))
        self.every = float(cam["punch_in_every_s"] or 0)
        self.settle = max(0.01, float(cam["punch_settle_s"]))
        self.backdrop = backdrop
        self.video = path.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv", ".m4v")
        self.proc = None
        self.last = None
        # Work at the largest zoom so every crop is a downscale.
        self.zmax = self.kb_zoom * self.punch
        self.cw, self.ch = int(W * self.zmax) + 2 * int(abs(self.pan)) + 4, int(H * self.zmax) + 4
        if not self.video:
            im = Image.open(path).convert("RGB")
            s = max(self.cw / im.width, self.ch / im.height)
            im = im.resize((math.ceil(im.width * s), math.ceil(im.height * s)), Image.LANCZOS)
            x, y = (im.width - self.cw) // 2, (im.height - self.ch) // 2
            self.still = self._finish(im.crop((x, y, x + self.cw, y + self.ch)))

    def _finish(self, im: Image.Image) -> Image.Image:
        if not self.backdrop:
            return im
        blur = float(self.backdrop.get("backdrop_blur_px", 0) or 0)
        if blur:
            from PIL import ImageFilter
            im = im.filter(ImageFilter.GaussianBlur(blur))
        bg = self.backdrop.get("_bg", (15, 19, 40))
        dim = backdrop_dim_for_contrast(im, bg, float(self.backdrop.get("backdrop_dim", 0.6)),
                                        float(self.backdrop.get("backdrop_max_luma", BACKDROP_MAX_LUMA)))
        return Image.blend(im, Image.new("RGB", im.size, bg), dim)

    def punch_times(self) -> list[float]:
        if self.every <= 0 or self.punch <= 1.0:
            return []
        out, t = [], self.every
        while t < self.seconds - 0.4:
            out.append(t)
            t += self.every
        return out

    def zoom_at(self, rel: float) -> float:
        p = min(1.0, rel / max(self.seconds, 0.1))
        if self.reverse:
            p = 1.0 - p
        z = 1.0 + (self.kb_zoom - 1.0) * (p * p * (3 - 2 * p))  # smooth slow push-in
        steps = [t for t in self.punch_times() if t <= rel]
        if steps:
            on = len(steps) % 2 == 1          # odd steps punch in, even steps release
            k = min(1.0, (rel - steps[-1]) / self.settle)
            k = 1 - (1 - k) ** 3
            frm, to = (1.0, self.punch) if on else (self.punch, 1.0)
            z *= frm + (to - frm) * k
        return z

    def frame(self, rel: float) -> Image.Image:
        src = self.still if not self.video else self._video_frame(rel)
        z = self.zoom_at(rel)
        w, h = self.W * self.zmax / z, self.H * self.zmax / z
        p = min(1.0, rel / max(self.seconds, 0.1))
        if self.reverse:
            p = 1.0 - p
        cx = src.width / 2 + abs(self.pan) * (p - 0.5) if self.reverse else src.width / 2 + self.pan * (p - 0.5)
        cy = src.height / 2
        box = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        return src.resize((self.W, self.H), Image.BILINEAR, box=box)

    def _video_frame(self, rel: float) -> Image.Image:
        if self.proc is None:
            vf = (f"scale={self.cw}:{self.ch}:force_original_aspect_ratio=increase,"
                  f"crop={self.cw}:{self.ch},fps={self.fps}")
            self.proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-i", str(self.path),
                                          "-vf", vf, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                         stdout=subprocess.PIPE)
        want = int(round(rel * self.fps))
        n = self.cw * self.ch * 3
        while self.last is None or self.last[0] < want:
            buf = self.proc.stdout.read(n)
            if len(buf) < n:
                break
            img = self._finish(Image.frombuffer("RGB", (self.cw, self.ch), buf))
            self.last = ((self.last[0] + 1) if self.last else 0, img)
        return self.last[1]

    def close(self):
        if self.proc:
            self.proc.kill()
            self.proc.wait()


# --------------------------------------------------------------------- editor

class Editor:
    def __init__(self, paths: JobPaths, brand: dict, demo: bool = False, music: Path | None = None,
                 fps: int = 30, today: dt.date | None = None, formats_path: Path = FORMATS_PATH,
                 format_id: str | None = None, edit_style: str | None = None,
                 styles_path: Path = EDIT_STYLES_PATH, caption_mode: str = "pil"):
        if caption_mode == "libass" and not _has_libass():
            caption_mode = "pil"
        self.caption_mode = caption_mode
        self.p, self.brand, self.demo, self.music, self.fps = paths, brand, demo, music, fps
        self.today = today or dt.datetime.now(pc.MARKET_TZ).date()
        self.fonts = Fonts()
        self.script = json.loads(paths.script.read_text())
        self.topic = json.loads(paths.topic.read_text()) if paths.topic.exists() else None
        self.format = format_name(format_id, self.script.get("format"), (self.topic or {}).get("format"))
        self.layout, self.format_entry = load_layout(self.format, formats_path)
        if self.format and self.format_entry is None:
            self.warnings_early = [f"format {self.format!r} not found in {formats_path.name}; used the default layout"]
        else:
            self.warnings_early = []
        over = (self.format_entry or {}).get("editor") or (self.format_entry or {}).get("layout") or {}
        if "caption_band_px" not in over and brand.get("captions", {}).get("band_height_px"):
            self.layout["caption_band_px"] = brand["captions"]["band_height_px"]
        boxes = (self.format_entry or {}).get("_boxes")
        if boxes and not demo and "hook_text" in boxes:
            # Mitch, 2026-12-19: the format's hook_text box starts below the sample-label strip. A real video has no
            # sample label, so that strip (about 100 px) was dead space at the top of every scene; the hook text now
            # starts at the top of the safe zone and the freed height goes to the text and the main visual.
            sb = pc.SafeBox.from_brand(brand)
            ht = list(boxes["hook_text"])
            if sb.top + 4 < ht[1]:
                ht[1] = sb.top + 4
                boxes = {**boxes, "hook_text": ht}
        self.frame = Frame.build(brand, self.layout, boxes)
        style_name = (edit_style or self.script.get("edit_style") or (self.topic or {}).get("edit_style")
                      or (self.format_entry or {}).get("edit_style"))
        self.style, notes = load_edit_style(style_name, styles_path)
        self.warnings_early += notes
        self.scenes_in = script_scenes(self.script)
        self.narration = json.loads(paths.narration.read_text())
        if len(self.narration["scenes"]) != len(self.scenes_in):
            raise EditError("narration.json does not match the script's scenes; run pipeline/narrate.py again")
        self.sources = load_sources(paths.sources)
        self.colors = brand["colors"]
        self.checks: list[dict] = []
        self.anim_kinds: list[str] = []
        self.no_anim = os.environ.get("SHORTS_NO_ANALYST_ANIM") == "1"  # tests and quick previews: still scale card
        self.warnings: list[str] = list(self.warnings_early)
        self.chart = None
        self.chart_series = None
        self._bg_cache: dict = {}

    def _round_screen_prices(self):
        """Round a price on a card that is a hair off the chart's close to the whole dollar (see
        round_tiny_price_gaps). Only fetches the chart data when some on-screen text has a price with cents."""
        shown = [(sc.get("on_screen_text") or "", sc.get("card") or {}) for sc in self.scenes_in]
        if not re.search(r"\$[\d,]+\.\d{2}", json.dumps(shown)):
            return
        try:
            series, _, _ = chart_series(self.topic, None, self.demo, self.today)
        except Exception:
            return
        closes = list(series.closes)
        for sc in self.scenes_in:
            if sc.get("on_screen_text"):
                sc["on_screen_text"] = round_tiny_price_gaps(sc["on_screen_text"], closes)
            if sc.get("card"):
                sc["card"] = _round_strings(sc["card"], closes)

    # ------------------------------------------------------------- planning
    def plan(self) -> list[Scene]:
        L, f = self.layout, self.frame
        dur = self.narration["duration"] + L["tail_s"]
        self.speed = final_speed(self.brand)
        if not MIN_SECONDS <= dur / self.speed <= MAX_SECONDS:
            raise EditError(f"the narration makes a {dur / self.speed:.1f} s video (after the {self.speed:g}x speed-up); it must be "
                            f"{MIN_SECONDS:.0f}-{MAX_SECONDS:.0f} s. Shorten or lengthen the script")
        self.duration = dur
        self._round_screen_prices()
        starts = [0.0] + [max(0.0, s["start"] - L["lead_s"]) for s in self.narration["scenes"][1:]]
        ends = starts[1:] + [dur]
        self.captions = Captions.build(self.narration, self.scenes_in, f, self.fonts, self.brand, L,
                                       self.style.get("captions"))
        builder = CardBuilder(f, self.fonts, self.brand, L)
        scenes: list[Scene] = []
        chart_seen = 0
        shots = 0
        for i, (sc, a, b) in enumerate(zip(self.scenes_in, starts, ends)):
            idx = i + 1
            kind = visual_kind(sc.get("visual", ""))
            scene = Scene(idx, kind, a, b, sc)
            ns = self.narration["scenes"][i]
            tokens = written_tokens(sc.get("voiceover") or ns["text"], ns["words"])
            scene.tokens = tokens
            entries = [e for e in self.sources if e.get("scene") == idx]
            top = f.content[1]
            # article headline overlay over the running scene
            shot = next((e for e in entries if e.get("type") == "article screenshot"), None)
            if shot:
                ov = resolve_path(self.p.root, shot["file"])
                ov = ov.with_name(ov.stem + "-overlay.png")
                if ov.exists() and shots < MAX_SCREENSHOTS:
                    shots += 1
                    img = Image.open(ov).convert("RGBA")
                    if img.size != (f.W, f.H):
                        raise EditError(f"{ov} is not {f.W}x{f.H}")
                    alpha = np.asarray(img)[..., 3]
                    rows = np.where(alpha.max(axis=1) > 40)[0]
                    cols = np.where(alpha.max(axis=0) > 40)[0]
                    scene.overlay = img
                    scene.overlay_box = (float(cols.min()), float(rows.min()), float(cols.max() + 1), float(rows.max() + 1))
                    on = max(0.5, min(scene.length - 0.15, L["overlay_s"]))
                    if L.get("overlay_align") == "end" and scene.length > on:
                        # Joins the card for the scene's last seconds and leaves with the cut.
                        scene.overlay_window = (scene.length - on, scene.length)
                    else:
                        scene.overlay_window = (0.0, on)
                    scene.overlay_intro = self.cutout_intro(scene, idx)
                    top = scene.overlay_box[3] + 16
                elif not ov.exists():
                    self.warnings.append(f"scene {idx}: article screenshot logged but {ov.name} is missing; "
                                         "used the text card")
            if kind == "chart" and chart_seen >= 1:
                swap = self.analyst_card_for(sc)
                if swap is not None:
                    # Mitch, 2026-12-19 (job-0013): the analyst line sat on a chart scene, so no analyst animation ran
                    # when the voice talked about analysts. The chart is already shown; this scene becomes the analyst
                    # card, and the editor's animation picks (never the same one twice in a row) take the spotlight.
                    sc = {**sc, "card": swap}
                    scene.data = sc
                    kind = scene.kind = "stat"
                    self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {idx}: chart scene turned into the analyst card"]
            if kind == "chart" and chart_seen >= 1 and sc.get("on_screen_text"):
                # Mitch, 2026-12-25 (job-0012): scenes 3 and 6 were both the original price chart. A video never shows the same
                # chart picture twice, so a SECOND scripted chart scene becomes a card with its own on-screen words (the script
                # leads; the editor does not add a chart to fill it). Its animation, if any, comes from the usual picks.
                card = self.chart_card_for(sc)
                if card is not None:
                    sc = {**sc, "card": card, "_second_chart": True}
                    scene.data = sc
                    kind = scene.kind = "stat"
                    self.converted_charts = getattr(self, "converted_charts", 0) + 1
                    self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {idx}: second chart scene became a card (no chart twice)"]
            if kind == "chart":
                hook_text = self._hook_text_sprite(sc) if i == 0 else None
                if hook_text is not None:
                    # Hook on a chart (F02): the big hook text sits above a shorter chart, from frame 1
                    # (the chart header is drawn into the chart picture, so it can't carry the text).
                    keep = self.chart
                    self.chart = None
                    self._build_chart(sc.get("chart"), hook_band=hook_text.height + L["hook_band_gap_px"])
                    scene.chart_r = self.chart
                    self.chart = keep
                    top0 = (f.boxes["hook_text"][1] if f.boxes else f.content[1])
                    scene.elements = [Element("hook text", sc["on_screen_text"], hook_text,
                                              (f.col[0] + f.col[1]) / 2 - hook_text.width / 2, top0, 0.0,
                                              preroll=0.45, slam=L["hook_slam_scale"])]
                elif self.chart is None:
                    self._build_chart(sc.get("chart"))
                # Mitch (2026-12-15): never a stock clip before a chart (it showed a generic,
                # zoomed line chart). A "chart_intro" entry in sources.json is ignored.
                if chart_seen == 0:
                    scene.chart_range = (0.0, 1.0)
                else:
                    scene.chart_range = (L["chart_replay_from"], 1.0)
                chart_seen += 1
                scene.header_final = self.says_final_readout(scene, scene.chart_r or self.chart)
                scene.hide_change = self.says_other_percent(scene, scene.chart_r or self.chart)
                scene.hide_price = self.says_other_price(scene, scene.chart_r or self.chart)
                scene.hide_change = scene.hide_change or self.change_contradicts_story(scene, scene.chart_r or self.chart)
                scenes.append(scene)
                continue
            spec = card_spec(sc)
            credit = None
            if kind == "media":
                media = self.pick_media(entries, ("main", None))
                # Mitch, 2026-12-20 (job-0012 Nike): a "stock clip" scene whose voice says "57% of analysts rate Nike a
                # hold" was a bare photo with two words over a big empty lake, and no animation ran in the whole video.
                # The voice's analyst line makes it an analyst card scene: the photo steps back as the dimmed
                # backdrop and the analyst animation takes the spotlight (once per video, like on chart scenes).
                swap = self.analyst_card_for(sc) if media else None
                if swap is not None:
                    sc = {**sc, "card": swap}
                    scene.data = sc
                    spec = card_spec(sc)
                    kind = scene.kind = "stat"
                    scene.media, scene.media_role = media, "backdrop"
                    self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {idx}: photo scene turned into the analyst card (photo behind)"]
                elif media and self.photo_scene_can_animate(sc, idx):
                    # same rule for any photo beat the library can fill with a data-backed animation
                    kind = scene.kind = "stat"
                    spec = card_spec({**sc, "card": sc.get("card") or {"title": (sc.get("on_screen_text") or "").upper()}})
                    scene.media, scene.media_role = media, "backdrop"
                    self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {idx}: photo scene got an animation (photo behind)"]
                elif media:
                    scene.media, scene.media_role = media, "main"
                else:
                    self.warnings.append(f"scene {idx}: no photo or clip in sources.json; made a stat card")
                    kind = scene.kind = "stat"
            if scene.media is None and self.style["media"].get("backdrop_behind_cards"):
                media = self.pick_media(entries, ("backdrop",))
                if media:
                    scene.media, scene.media_role = media, "backdrop"
            if scene.media is not None and scene.media.get("credit_required"):
                credit = scene.media.get("credit_line")
                if not credit:
                    raise EditError(f"scene {idx}: {scene.media['file']} needs a credit but has no credit_line")
            if kind == "headline" and scene.overlay is not None:
                spec.pop("headline", None)  # the real headline is on screen already
            # A sharp photo or themed card in the tallest empty stretch: a "spotlight"
            # entry if the scene has one, else the backdrop photo itself. With one, the
            # card's body sits at the top of its area so the free space is in one piece.
            spot_media = None
            if self.style["media"].get("spotlight"):
                spot_media = self.pick_media(entries, ("spotlight",))
                if spot_media is None and scene.media_role == "backdrop":
                    spot_media = scene.media
                if spot_media is not None and Path(spot_media["file"]).suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                    spot_media = None  # videos stay behind the card
            fallback_media = None
            # Scenes with an article cutout keep their text (it grows to fill the space under the cutout) and their
            # photo; an animation that vanished when the cutout arrived left a smaller card and a gap (Mitch, 2026-12-19).
            if self.style["media"].get("spotlight") and scene.media_role != "main" and scene.overlay is None and (
                    spot_media is None or (spot_media is scene.media and scene.media_role == "backdrop")):
                # Mitch, 2026-12-19: job-0012 had analyst data and big empty bands, but every card scene had a backdrop
                # photo, which took the spotlight, so no animation ever ran. Our animated scene (analyst, gauge, glowing
                # price line) now takes the spotlight in up to MAX_AUTO_ANIMS scenes; the photo stays dimmed behind the
                # card, and is the fallback if the animation does not fit.
                if spot_media is None or getattr(self, "_auto_anims", 0) < MAX_AUTO_ANIMS:
                    auto = self.auto_spotlight(sc, scene)
                    if auto is not None:
                        fallback_media = spot_media
                        spot_media = auto
                        if fallback_media is not None:
                            self._auto_anims = getattr(self, "_auto_anims", 0) + 1
            if spot_media is not None and spot_media is not scene.media and spot_media.get("credit_required"):
                if not spot_media.get("credit_line"):
                    raise EditError(f"scene {idx}: {spot_media['file']} needs a credit but has no credit_line")
                if spot_media["credit_line"] != credit:
                    credit = "  |  ".join(c for c in (credit, spot_media["credit_line"]) if c)
            big = spec.get("big")
            scene.tone = big.get("tone", "highlight") if big else "highlight"
            def make(scale: float, *, spec=spec, top=top, tokens=tokens, i=i, scene=scene, credit=credit,
                     sc=sc, spot_media=spot_media, fallback_media=fallback_media) -> list[Element]:
                b = builder if scale == 1.0 else CardBuilder(f, self.fonts, self.brand, scaled_layout(L, scale))
                els = b.build(scene, spec, top + (6 if spot_media is not None else 0), tokens, hook=(i == 0),
                              bottom_anchor=(scene.media_role == "main"),
                              source=sc.get("source"), credit=credit,
                              body_anchor=0.0 if spot_media is not None else None)
                if spot_media is not None:
                    scene.elements = els
                    spot = self.spotlight(scene, top, spot_media)
                    if spot is None and fallback_media is not None:
                        spot = self.spotlight(scene, top, fallback_media)
                    if spot is None and scene.overlay_window and scene.overlay_window[0] >= 1.0:
                        # No room under the cutout: the photo holds the cutout's spot until
                        # it arrives, so the top of the screen is never empty.
                        spot = self.spotlight(scene, f.content[1], spot_media, bottom=top - 16, alone=True)
                        if spot:
                            spot.until = scene.overlay_window[0] + L["transition_s"]
                    if spot:
                        if i == 0:
                            spot.appear = 0.0  # the hook's card is there on frame 1
                        els = els + [spot]
                return els

            # Mitch, 2026-12-19 (job-0012: animations too small, space not used well): an animated scene is the main
            # visual, so the card's text steps back (ANIM_TEXT_SCALE) and the animation gets the freed height.
            animated = spot_media is not None and (spot_media.get("auto") is not None or
                                                   Path(spot_media.get("file", "")).name == "card-analyst-scale.png")
            # Mitch, 2026-12-19 (job-0013): a themed still card (Novo vs Lilly, Glemway) is a main visual too, and it
            # was a third of the column. Every spotlight that is not just the dimmed backdrop photo follows the same rule.
            featured = spot_media is not None and (animated or spot_media is not scene.media)
            if featured and scene.overlay is None:
                # By design, not by tuning: the main visual must span at least ANIM_MIN_COLUMN of the safe column, so the
                # card text steps back scale by scale until it does. An animation that never gets there is dropped for the
                # photo (or nothing); a still card keeps its widest try. The editor check "animations fill the column"
                # repeats the rule on the finished scene.
                colw = f.col[1] - f.col[0]
                scene.elements, chosen, best, best_w = None, False, None, 0
                kinds_best: list[str] = []
                for k in ANIM_TEXT_SCALES:
                    n_kinds = len(self.anim_kinds)
                    try:
                        els = make(k)
                    except EditError:
                        del self.anim_kinds[n_kinds:]
                        continue
                    added = self.anim_kinds[n_kinds:]
                    del self.anim_kinds[n_kinds:]   # each try would log its animation again; only the chosen one counts
                    if k > 1.0 and not self.fits_safe(els):
                        continue   # bigger text only when it stays inside the column, the safe zone and clear of the rest
                    w = max((el.img.width for el in els if isinstance(el, AnimElement) or el.name == "spotlight photo"), default=0)
                    if w >= (ANIM_MIN_COLUMN if animated else STILL_MIN_COLUMN) * colw:
                        scene.elements, chosen = els, True
                        self.anim_kinds += added
                        break
                    if w > best_w:
                        best, best_w, kinds_best = els, w, added
                if not chosen and not animated and best is not None:
                    scene.elements, chosen = best, True
                    self.anim_kinds += kinds_best
                    self.warnings.append(f"scene {scene.index}: the still card is {best_w} px wide, under {STILL_MIN_COLUMN:.0%} of the column")
                if not chosen:
                    self.warnings.append(f"scene {scene.index}: the animation could not reach {ANIM_MIN_COLUMN:.0%} of the column; "
                                         f"used the photo or card text instead")
                    self._auto_anims = max(0, getattr(self, "_auto_anims", 0) - 1)
                    scene.elements = make(1.0, spot_media=fallback_media)
            else:
                scene.elements = make(1.0)
            # Fill the screen (Mitch, 2026-12-15): a big empty band is first filled by
            # making the text bigger; a photo or themed card (spotlight) is the other way.
            if scene.media_role != "main":
                self.grow_text(scene, make)
            self.balance_stack(scene)
            self.even_gaps(scene)
            scenes.append(scene)
        if self.chart is None:  # the hook chart is the only chart
            self.chart = next((s.chart_r for s in scenes if s.chart_r is not None), None)
        self.scenes = scenes
        return scenes

    def fits_safe(self, els: list) -> bool:
        """True when every element's biggest box (pop-in included) is inside the centred column and the content area,
        and no two overlap: the test a bigger text size must pass before it is used."""
        f = self.frame
        area = (f.col[0], f.content[1], f.col[1], f.band[0] - self.layout["band_gap_px"])
        boxes = [el.max_box() for el in els if not el.name.startswith(("spacer", "divider", "source", "credit"))]
        if any(not inside(b, area) for b in boxes):
            return False
        return not any(boxes_overlap(a, b) for i, a in enumerate(boxes) for b in boxes[i + 1:])

    def balance_stack(self, sc: Scene) -> None:
        """A text-only card scene (no animation, no still card): centre its stack between the top of the content area and
        the source line, so the empty space is split evenly above and below instead of sitting as one hole under the
        text (Mitch, 2026-12-19: "just balance out the spacing")."""
        if sc.kind == "chart" or sc.media_role == "main" or sc.overlay is not None or not sc.elements:
            return
        els = [e for e in sc.elements if not e.name.startswith(("source", "credit"))]
        if not els or any(isinstance(e, AnimElement) or e.name == "spotlight photo" for e in els):
            return
        top, bottom = self.content_area()
        src = next((e for e in sc.elements if e.name.startswith("source")), None)
        if src is not None:
            bottom = min(bottom, src.box[1] - 16)
        s_top = min(e.max_box()[1] for e in els)
        s_bot = max(e.max_box()[3] for e in els)
        shift = ((bottom - s_bot) - (s_top - top)) / 2
        if shift > 24:
            for e in els:
                e.y += shift

    def even_gaps(self, sc: Scene) -> None:
        """Blank space is shared evenly (Mitch, 2026-12-24, permanent): the gaps between the stacked elements of a card
        scene (text, main visual, cutout) are made equal, keeping the stack's top and bottom where they are, then the
        stack is centred in its area. A gap only ever grows to the average, never below the smallest existing one, so
        no overlap is created and nothing leaves the safe zone."""
        if sc.kind == "chart" or sc.media_role == "main" or sc.overlay is not None or not sc.elements:
            return
        els = [e for e in sc.elements if not e.name.startswith(("spacer", "divider", "source", "credit")) and e.until is None]
        if len(els) < 3:
            return
        els.sort(key=lambda e: e.box[1])
        tops = [e.box[1] for e in els]; bots = [e.box[3] for e in els]
        gaps = [tops[i + 1] - bots[i] for i in range(len(els) - 1)]
        if min(gaps) < 0 or max(gaps) - min(gaps) <= UNEVEN_GAP_PX:
            return
        avg = sum(gaps) / len(gaps)
        y = tops[0]
        new = []
        for i, e in enumerate(els):
            new.append(y - tops[i]); y += (bots[i] - tops[i]) + avg
        for e, dy in zip(els, new):
            e.y += dy
        if not self.fits_safe(sc.elements):   # never trade evenness for an overlap or a safe-zone break
            for e, dy in zip(els, new):
                e.y -= dy

    def analyst_used(self) -> bool:
        """An analyst scene already runs in this video (the best animation: once per video, no repetition)."""
        return any(k in anim_library.ANALYST_KINDS for k in self.anim_kinds)

    def chart_card_for(self, sc: dict) -> dict | None:
        """A card made from a chart scene's own on-screen words ("-6.65% / DEC 18": big number, then the label)."""
        parts = [p.strip() for p in str(sc.get("on_screen_text") or "").split("/") if p.strip()]
        if not parts:
            return None
        topic = self.topic or {}
        company = topic.get("company") or topic.get("ticker", "")
        card = {"title": (parts[1] if len(parts) > 1 else company or "").upper(), "big": parts[0]}
        # A bare number and one label left a third of Nike's last scene empty (job-0012, 2026-12-26): add a kicker
        # (company and ticker) and, when the number is the story's own move, one plain line saying what it is.
        ticker = topic.get("ticker", "")
        if company:
            card["kicker"] = f"{company} ({ticker})" if ticker else company
        mv = topic.get("move_percent")
        try:
            if mv is not None and abs(float(parts[0].replace("%", "").replace("\u2212", "-")) - float(mv)) < 0.05:
                card["sub"] = "the stock's move in one day"
        except ValueError:
            pass
        return card

    def analyst_card_for(self, sc: dict) -> dict | None:
        """A card for a scene whose voice says "N% of analysts ..." when the data is Yahoo's: None if it does not apply."""
        if self.no_anim or self.analyst_used():
            return None
        an = anim_library.analysts_block(self.topic)
        vo = sc.get("voiceover", "")
        if not an or not re.search(r"\banalysts?\b", vo, re.I):
            return None
        import analyst_card
        rows = analyst_card.shares(an["now"])
        top = next((r for r in rows if r[3]), None)
        if top is None or not re.search(rf"\b{top[1]}\s?(?:%|percent)", vo):
            return None
        company = (self.topic or {}).get("company") or (self.topic or {}).get("ticker", "")
        return {"title": "ANALYSTS", "big": f"{top[1]}%", "sub": f"rate {company} a {top[0].lower()}".strip()}

    def content_area(self) -> tuple[float, float]:
        """The vertical stretch a scene's visuals may fill: top of the safe content to the caption band."""
        f = self.frame
        return f.content[1], f.band[0] - self.layout["band_gap_px"]

    def occupied(self, sc: Scene, elements: list[Element] | None = None, at: float | None = None
                 ) -> list[tuple[float, float]]:
        """Vertical spans (top, bottom) that hold something at time `at` seconds into the scene
        (None: everything the scene ever shows): card text, a photo or card, the headline cutout."""
        spans = []
        for el in (sc.elements if elements is None else elements):
            if el.name.startswith(("divider", "spacer", "source", "credit")):
                continue
            if at is not None and (el.appear > at or (el.until is not None and at >= el.until)):
                continue
            spans.append((el.box[1], el.box[3]))
        if sc.overlay_box and (at is None or (sc.overlay_window and sc.overlay_window[0] <= at <= sc.overlay_window[1])):
            spans.append((sc.overlay_box[1], sc.overlay_box[3]))
        return spans

    def _band_at(self, spans: list[tuple[float, float]]) -> tuple[float, float]:
        top, bottom = self.content_area()
        bands, y = [], top
        for a, b in sorted(spans):
            if a > y:
                bands.append(min(a, bottom) - y)
            y = max(y, b)
        if y < bottom:
            bands.append(bottom - y)
        bands = [b for b in bands if b > 0]
        return (max(bands, default=0.0), float(sum(bands)))

    def empty_band(self, sc: Scene, elements: list[Element] | None = None) -> tuple[float, float]:
        """(tallest empty band, total empty height) in px inside the content area, worst moment of
        the scene (when its lines are in, and just before the cut). A chart or a full-screen clip fills its scene; the
        photo or clip dimmed behind a card does not count."""
        if sc.kind == "chart" or sc.media_role == "main":
            return 0.0, 0.0
        els = sc.elements if elements is None else elements
        last_in = max((e.appear for e in els if not e.name.startswith(("divider", "spacer", "source", "credit"))),
                      default=0.0)
        # once the lines are in (lines pop in on their spoken words), or at 60 percent of the scene if
        # they come later, and again just before the cut (the headline cutout has joined by then)
        times = sorted({min(last_in + self.layout["pop_s"], sc.length * 0.6), max(0.0, sc.length - 0.2)})
        worst = (0.0, 0.0)
        for t in times:
            r = self._band_at(self.occupied(sc, elements, t))
            if r[0] > worst[0]:
                worst = r
        return worst

    def grow_text(self, sc: Scene, make) -> None:
        """Scale the card's text up (never past composition.max_text_scale, never into
        another element or the caption band) while the tallest empty band is over the limit."""
        top, bottom = self.content_area()
        limit = self.comp_limit_px()
        cap = float((self.brand.get("composition") or {}).get("max_text_scale", 1.5))
        band, _ = self.empty_band(sc)
        if band <= limit or any(el.name == "spotlight photo" or (isinstance(el, AnimElement) and el.until is None) for el in sc.elements):
            return
        best, best_band, best_scale = sc.elements, band, 1.0
        k = 1.0
        while k < cap - 1e-9:
            k = min(cap, round(k + 0.1, 3))
            try:
                els = make(k)
            except EditError:
                break  # no longer fits its area
            sc.elements = els
            if self.clashes(sc):
                break
            nb, _ = self.empty_band(sc, els)
            if nb < best_band - 1:
                best, best_band, best_scale = els, nb, k
            if nb <= limit:
                break
        sc.elements = best
        sc.text_scale = best_scale

    def comp_limit_px(self) -> float:
        top, bottom = self.content_area()
        pct = float((self.brand.get("composition") or {}).get("max_empty_band_percent", 20))
        return (bottom - top) * pct / 100

    def clashes(self, sc: Scene) -> list[str]:
        """Elements that leave the safe zone, enter the caption band or overlap each other (at max pop scale)."""
        f = self.frame
        band = (f.safe[0], f.band[0], f.safe[2], f.band[1])
        out, boxes = [], []
        for el in sc.elements:
            b = el.max_box()
            if not inside(b, f.safe) or boxes_overlap(b, band):
                out.append(el.name)
            boxes.append((el, b))
        for i, (a, ba) in enumerate(boxes):
            for b, bb in boxes[i + 1:]:
                if a.name.startswith(("divider", "spacer")) or b.name.startswith(("divider", "spacer")):
                    continue
                if boxes_overlap(ba, bb):
                    out.append(f"{a.name}/{b.name}")
        if sc.overlay_box:
            for el, b in boxes:
                if boxes_overlap(b, sc.overlay_box) and not (el.until is not None and el.until <= sc.overlay_window[0] + 0.2):
                    out.append(f"{el.name}/overlay")
        return out

    MEDIA_EXT = (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov", ".webm", ".m4v")

    def spotlight(self, scene: Scene, top: float, media: dict | None = None,
                  bottom: float | None = None, alone: bool = False) -> Element | None:
        """A photo (the scene's backdrop, or a "spotlight" entry) shown sharp,
        framed, in the tallest empty stretch between the card's elements and the
        caption band. None if there is no stretch tall enough or it is a video."""
        m, f = self.style["media"], self.frame
        if media is not None and media.get("auto") == "pulse":
            self._last_anim = "price_line"
            self.anim_kinds.append("price_line")
            return self.pulse_element(scene, top, media, bottom, alone)
        if media is not None and anim_library.is_lib_kind(media.get("auto")):
            return self.library_element(scene, top, media, bottom, alone)
        path = resolve_path(self.p.root, (media or scene.media)["file"])
        if path.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
            return None
        pad = float(m.get("spotlight_pad_px", 28))
        lo, hi = top + pad, (f.band[0] if bottom is None else bottom) - pad
        taken = [] if alone else sorted((b[1] - pad, b[3] + pad) for b in (el.max_box() for el in scene.elements))
        gaps, y = [], lo
        for a, b in taken:
            if a > y:
                gaps.append((y, min(a, hi)))
            y = max(y, b)
        if y < hi:
            gaps.append((y, hi))
        gaps = [g for g in gaps if g[1] - g[0] > 0]
        if not gaps:
            return None
        g0, g1 = max(gaps, key=lambda g: g[1] - g[0])
        s = Element.MAX_SCALE  # it pops in: size it so it still fits at full overshoot
        h = min((g1 - g0) / s, float(m.get("spotlight_max_px", 620)))
        if h < float(m.get("spotlight_min_px", 300)):
            return None
        left, right = f.col[0] + 6, f.col[1] - 6
        w = min((right - left) / s, h * 1.8)   # wide cards may use the whole column width (Mitch, 2026-12-19)
        im = Image.open(path).convert("RGB")
        # Safety check: never cut text or parts off a card; shrink the box to the picture's own shape instead.
        cut = crop_fraction(im.width, im.height, w, h)
        w, h = fit_without_clipping(im.width, im.height, w, h)
        spec = self.analyst_spec(media or scene.media)
        if spec is not None and int(w) >= 300 and not self.analyst_used():
            try:
                el = self.analyst_element(scene, spec, int(w), int(h), g0, g1, float(m.get("spotlight_appear_s", 0.12)))
                kind_ = getattr(el, "anim_kind", "analyst_say")
                self._last_anim = kind_
                self.anim_kinds.append(kind_)
                return el
            except Exception as e:  # the animation is a bonus: fall back to the still scale card
                self.warnings.append(f"scene {scene.index}: analyst animation failed ({type(e).__name__}: {e}); used the still card")
        if cut > MAX_CARD_CROP:
            self.warnings.append(f"{Path(path).name}: a cover-crop would have cut {cut * 100:.0f}% off the picture; "
                                 f"shown whole instead ({int(w)}x{int(h)} px)")
            if h < float(m.get("spotlight_min_px", 300)) * 0.6:
                return None
        k = max(w / im.width, h / im.height)
        im = im.resize((math.ceil(im.width * k), math.ceil(im.height * k)), Image.LANCZOS)
        x0, y0 = (im.width - int(w)) // 2, (im.height - int(h)) // 2
        im = im.crop((x0, y0, x0 + int(w), y0 + int(h))).convert("RGBA")
        if m.get("spotlight_style") == "collage":
            sprite = collage_sprite(im, self.colors["highlight"], 1 if scene.index % 2 else -1,
                                    int(w), int(h))
            x = f.cx - sprite.width / 2
            y = g0 + ((g1 - g0) - sprite.height * s) / 2 + sprite.height * (s - 1) / 2
            return Element("spotlight photo", "", sprite, x, y, appear=float(m.get("spotlight_appear_s", 0.12)))
        r = int(m.get("spotlight_radius_px", 30))
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r, fill=255)
        im.putalpha(mask)
        ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r,
                                             outline=(255, 255, 255, 70), width=3)
        x = f.cx - im.width / 2
        y = g0 + ((g1 - g0) - im.height * s) / 2 + im.height * (s - 1) / 2
        return Element("spotlight photo", "", im, x, y, appear=float(m.get("spotlight_appear_s", 0.12)))

    def auto_spotlight(self, sc: dict, scene: Scene) -> dict | None:
        """No spotlight was logged for this card scene (Mitch, 2026-12-18: big empty gaps, and no analyst scene
        in recent videos because the asset step never made the card). The editor fills it itself: the analyst
        scene when the voice talks about analysts and topic.json has Yahoo's numbers, else the animated price
        line made from the real closes. Both are our own work, nothing to credit."""
        if self.no_anim:
            return None
        vo = sc.get("voiceover", "")
        closes = self.price_closes()
        if sc.get("_second_chart") and closes and self.chart_room():
            # The script asked for a chart here, but the same chart picture never shows twice (job-0012, 2026-12-26: the
            # card left 35 percent of the last scene empty and the scene sat still for 3.9 s). The scripted chart comes back
            # as a DIFFERENT chart animation (flat vector, glow sketch or glowing line), never the one already shown.
            k = anim_library.chart_pick(f"{self.p.job_id}-{scene.index}", self.last_anim(), list(self.anim_kinds))
            if k == "price_line" and self.anim_kinds.count("price_line") < MAX_PRICE_LINES:
                return {"file": "", "auto": "pulse", "role": "spotlight", "source": "generated", "license": "own work"}
            if k and k != "price_line" and anim_library.is_lib_kind(k):
                self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {scene.index}: {k} animation for the scripted second chart"]
                return {"file": "", "auto": k, "role": "spotlight", "source": "generated", "license": "own work"}
        # Mitch, 2026-12-25: the script leads, the visuals follow it. Chart pictures are capped per video (real chart scenes
        # of the script count too), so a chart is never added just to use an animation.
        room = self.chart_room()
        kind = anim_library.choose(vo, self.topic, closes[-1] if closes else None, closes is not None and room,
                                   self.last_anim(), salt=f"{self.p.job_id}-{scene.index}", analyst_used=self.analyst_used(),
                                   used=list(self.anim_kinds))
        if kind in anim_library.HF_KINDS and self.card_already_shows(sc, kind, vo, closes[-1] if closes else None):
            # Nike job-0012 (2026-12-28): the hook card said -6.65% and the HyperFrames panel under it said -6.65% again.
            # A number the card already shows is never repeated by a second picture; the next best scene runs instead.
            kind = anim_library.choose(vo, self.topic, closes[-1] if closes else None, closes is not None and room,
                                       self.last_anim(), salt=f"{self.p.job_id}-{scene.index}", analyst_used=self.analyst_used(),
                                       used=list(self.anim_kinds) + [kind])
        if kind == "price_line" and self.anim_kinds.count("price_line") >= MAX_PRICE_LINES:
            return None  # Mitch, 2026-12-19: no repetition in visuals; the other scenes get cards, photos or other scenes
        if kind == "price_line" and self.anim_kinds.count("price_line") >= MAX_PRICE_LINES:
            return None  # no repetition in visuals: the other scenes get cards, photos or other scenes
        if anim_library.is_lib_kind(kind):
            self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {scene.index}: {kind} animation picked by the editor"]
            return {"file": "", "auto": kind, "role": "spotlight", "source": "generated", "license": "own work"}
        if kind == "analyst_say":
            an = ((self.topic or {}).get("helpful_data") or {}).get("analysts") or {}
            out = self.p.root / "assets" / self.p.job_id / "card-analyst-scale.png"
            try:
                if not out.exists():
                    import analyst_card
                    analyst_card.render(an["now"], (self.topic or {}).get("company") or self.topic.get("ticker", ""),
                                        out, an["source"], {"head": self.fonts.get("head", 56),
                                                           "body": self.fonts.get("body", 36), "big": self.fonts.get("head", 72)})
                self.notes_auto = getattr(self, "notes_auto", []) + [f"scene {scene.index}: analyst scene made by the editor"]
                return {"file": str(out.relative_to(self.p.root)), "role": "spotlight", "source": "generated", "license": "own work"}
            except Exception as e:
                self.warnings.append(f"scene {scene.index}: automatic analyst card failed ({type(e).__name__}: {e})")
        if closes is None or not room or "price_line" in self.anim_kinds or not anim_library.voice_is_about_price(vo, self.topic):
            return None   # the glowing price line never runs twice in a video (Mitch, 2026-12-24); no chart over the cap or while the voice is not about the price
        return {"file": "", "auto": "pulse", "role": "spotlight", "source": "generated", "license": "own work"}

    def card_already_shows(self, sc: dict, kind: str, vo: str, price: float | None) -> bool:
        """True when this scene's own card or on-screen words already show the number a HyperFrames scene would show."""
        try:
            _, shown = anim_library.scene_data(kind, 1.0, self.topic, vo, price)
        except Exception:
            return False
        card = sc.get("card") or {}
        have = set(re.findall(r"\d+(?:\.\d+)?", " ".join([str(sc.get("on_screen_text") or "")] + [str(v) for v in card.values()])))
        return any(n in have for t in shown for n in re.findall(r"\d+(?:\.\d+)?", t))

    def chart_room(self) -> bool:
        """False once the video already holds anim_library.MAX_CHART_VISUALS chart pictures: the script's own chart scenes plus
        the chart animations (flat vector chart, glow sketch chart, glowing price line) the editor added."""
        scripted = sum(1 for sc in getattr(self, "scenes_in", []) if visual_kind(sc.get("visual", "")) == "chart")
        scripted -= getattr(self, "converted_charts", 0)   # a second scripted chart became a card; it counts once it gets its animation
        added = sum(1 for k in self.anim_kinds if k == "price_line" or k in anim_library.CHAR_CHART)
        return scripted + added < anim_library.MAX_CHART_VISUALS

    def photo_scene_can_animate(self, sc: dict, idx: int) -> bool:
        """True when the library has a data-backed animation (not just the price line) for this photo scene's voice."""
        if self.no_anim:
            return False
        closes = self.price_closes()
        try:
            kind = anim_library.choose(sc.get("voiceover", ""), self.topic, closes[-1] if closes else None, closes is not None and self.chart_room(),
                                       self.last_anim(), salt=f"{self.p.job_id}-{idx}", analyst_used=self.analyst_used())
        except Exception:
            return False
        return kind in anim_library.SCENES and kind != "price_line"

    def last_anim(self) -> str | None:
        """The animation scene shown last (this video's previous scene, else the previous video's last)."""
        if getattr(self, "_last_anim", None):
            return self._last_anim
        if not hasattr(self, "_prev_video_anim"):
            try:
                self._prev_video_anim = anim_library.previous_video_kind(self.p.root, self.p.job_id)
            except Exception:
                self._prev_video_anim = None
        return self._prev_video_anim

    def free_stretch(self, scene: Scene, top: float, bottom: float | None, alone: bool) -> tuple[float, float] | None:
        """The tallest empty vertical stretch between the card's elements and the caption band."""
        m, f = self.style["media"], self.frame
        pad = float(m.get("spotlight_pad_px", 28))
        lo, hi = top + pad, (f.band[0] if bottom is None else bottom) - pad
        taken = [] if alone else sorted((b[1] - pad, b[3] + pad) for b in (el.max_box() for el in scene.elements))
        gaps, y = [], lo
        for a, b in taken:
            if a > y:
                gaps.append((y, min(a, hi)))
            y = max(y, b)
        if y < hi:
            gaps.append((y, hi))
        gaps = [g for g in gaps if g[1] > g[0]]
        return max(gaps, key=lambda g: g[1] - g[0]) if gaps else None

    def library_element(self, scene: Scene, top: float, media: dict, bottom: float | None, alone: bool) -> Element | None:
        """A scene from pipeline/anim_library.py (consensus gauge, rating shift, price-target gauge). Its number
        lands on screen at the moment the voice says it (the sync rule), so it starts about 1.5 s earlier."""
        m, f = self.style["media"], self.frame
        kind = media["auto"]
        g = self.free_stretch(scene, top, bottom, alone)
        if g is None:
            return None
        g0, g1 = g
        # The page's own source strip (bottom 7 percent) is cropped away: the source is on screen in its own line,
        # and the space goes to a bigger picture (Mitch, 2026-12-19).
        keep = 1.0 if kind in anim_library.HF_KINDS else LIB_KEEP_H   # HyperFrames pages have no source strip: never crop their panel
        aspect = 1.5 / keep
        h = min(g1 - g0, float(m.get("spotlight_max_px", 620)))
        w = min(f.col[1] - f.col[0] - 12, h * aspect)
        h = min(h, w / aspect)
        w = h * aspect
        if int(w) < 300:
            return None
        vo = " ".join(t.text for t in scene.tokens)
        closes = self.price_closes()
        price = closes[-1] if closes else None
        say = self.library_say_time(kind, scene, vo, price)
        appear = float(m.get("spotlight_appear_s", 0.12))
        reach = 1.4 if say is None else min(3.0, max(0.7, say - appear))
        if say is not None and say - 1.5 > appear:
            appear, reach = say - 1.5, 1.5
        hold = kind in anim_library.HF_KINDS and scene.start < 0.3   # the hook: exact number from frame 1, no count-up
        if hold:
            appear, reach = 0.0, 0.0
        try:
            data, shown = anim_library.scene_data(kind, reach, self.topic, vo, price, closes=closes,
                                                  look=anim_library.hf_look(f"{self.p.job_id}-{scene.index}", self.anim_kinds), hold=hold)
            source = {"target_gauge": "Finnhub price target", "past_moves": "Yahoo Finance price history"}.get(kind, "Yahoo Finance price history" if kind in anim_library.CHAR_CHART or kind in anim_library.HF_KINDS else "Yahoo Finance analyst ratings")
            total = min(reach + 1.2, max(1.0, scene.length - appear))
            if kind in anim_library.CHAR_CHART:   # the character walks up, points, the chart draws: it needs the scene's time
                total = max(2.4, min(5.0, scene.length - appear))
            key = (kind, json.dumps(data, sort_keys=True, default=str), source, round(total, 3))
            memo = self.__dict__.setdefault("_frame_memo", {})
            if key not in memo:  # the text-size search builds the scene several times; render the pages once
                memo[key] = anim_library.render_frames(kind, data, source, total, self.fonts.paths)
            frames = memo[key]
        except Exception as e:  # a bonus: the editor falls back to the price line
            self.warnings.append(f"scene {scene.index}: {kind} animation failed ({type(e).__name__}: {e}); used the price line")
            if "price_line" in self.anim_kinds or not self.chart_room():
                return None   # no chart animation twice in a video, and none over the cap
            self._last_anim = "price_line"
            return self.pulse_element(scene, top, {"auto": "pulse"}, bottom, alone) if closes else None
        frames = [fr.crop((0, 0, fr.width, int(fr.height * keep))).resize((int(w), int(h)), Image.LANCZOS) for fr in frames]
        self._last_anim = kind
        self.anim_kinds.append(kind)
        return AnimElement(f"{kind} animation", "", frames[0], f.cx - w / 2, g0 + ((g1 - g0) - h) / 2,
                           appear=appear, pop=False, frames=frames, fps=anim_library.FPS,
                           shown_numbers=[(t, 0.0 if kind in anim_library.CHAR_CHART else reach) for t in shown])

    def library_say_time(self, kind: str, scene: Scene, vo: str, price: float | None) -> float | None:
        """Seconds into the scene at which the voice says the number the animation lands on."""
        want = None
        if kind == "consensus_gauge":
            an = anim_library.analysts_block(self.topic)
            want = ("pct", analyst_anim.final_percent(an["now"])) if an else None
        elif kind == "rating_shift":
            sb = anim_library.shift_block(self.topic, vo)
            want = ("plain", sb["now"]) if sb else None
        elif kind == "past_moves":
            pb = anim_library.past_block(self.topic, vo)
            want = ("plain", pb["up"]) if pb else None
        elif kind == "target_gauge":
            tb = anim_library.target_block(self.topic, price)
            want = ("usd", tb["mean"]) if tb else None
        elif kind == "hf_stat":
            sb = anim_library.stat_block(self.topic, vo)
            want = ("pct", sb["spoken"]) if sb else None
        elif kind == "hf_price":
            pb = anim_library.price_block(self.topic, vo, price)
            want = ("usd", pb["spoken"]) if pb else None
        if want is None or want[1] is None:
            return None
        for t in scene.tokens:
            if want[0] == "plain":
                if re.sub(r"\D", "", t.text) == str(want[1]) and re.search(r"\d", t.text):
                    return t.start - scene.start
                continue
            for n in sync_check.parse(t.text):
                if n.kind == want[0] and abs(n.value - want[1]) <= max(0.5, 0.005 * want[1]):
                    return t.start - scene.start
        return None

    def price_closes(self) -> list[float] | None:
        """The real closes behind the glowing price-line scene. Mitch, 2026-12-19 (job-0013): this failed once for a
        topic with no "chart" section (the hook is planned before the first chart scene builds the chart), the failure
        was remembered for the whole video, and the hook had no visual at all. Now: the built chart, else the chart's
        own price file from sources.json, else a fresh fetch; a failure is never remembered."""
        if self.chart_series is not None:
            return [float(c) for c in self.chart_series.closes]
        if getattr(self, "_pulse_closes", None):
            return self._pulse_closes
        closes = None
        try:
            for e in self.sources:
                if e.get("type") == "price chart" and e.get("data_file"):
                    f = resolve_path(self.p.root, f"assets/{self.p.job_id}/{e['data_file']}")
                    if f.exists():
                        series = pc.load_prices_csv(f, (self.topic or {}).get("ticker", ""), e.get("data_source", "Yahoo Finance"))
                        closes = [float(c) for c in series.closes]
                        break
            if closes is None:
                # the same chart the chart scene builds: its own "chart" settings from the script (job-0013 preview:
                # the topic alone has no event or window, so the hook lookup failed and the hook had no visual)
                scene_chart = next((x.get("chart") for x in self.scenes_in
                                    if visual_kind(x.get("visual", "")) == "chart" and x.get("chart")), None)
                closes = [float(c) for c in (self.chart_series or chart_series(self.topic, scene_chart, self.demo, self.today)[0]).closes]
        except Exception as ex:
            closes = None
            if not getattr(self, "_closes_warned", False):
                self._closes_warned = True
                self.warnings.append(f"no price line animation: the closes could not be loaded ({type(ex).__name__}: {str(ex)[:120]})")
        if closes:
            self._pulse_closes = closes
        return closes

    def pulse_element(self, scene: Scene, top: float, media: dict, bottom: float | None, alone: bool) -> Element | None:
        m, f = self.style["media"], self.frame
        closes = self.price_closes()
        if not closes:
            return None
        pad = float(m.get("spotlight_pad_px", 28))
        lo, hi = top + pad, (f.band[0] if bottom is None else bottom) - pad
        taken = [] if alone else sorted((b[1] - pad, b[3] + pad) for b in (el.max_box() for el in scene.elements))
        gaps, y = [], lo
        for a, b in taken:
            if a > y:
                gaps.append((y, min(a, hi)))
            y = max(y, b)
        if y < hi:
            gaps.append((y, hi))
        gaps = [g for g in gaps if g[1] > g[0]]
        if not gaps:
            return None
        g0, g1 = max(gaps, key=lambda g: g[1] - g[0])
        h = min(g1 - g0, float(m.get("spotlight_max_px", 620)))
        if h < float(m.get("spotlight_min_px", 300)) * 0.7:
            return None
        w = min(f.col[1] - f.col[0] - 12, h * 1.6)
        move = closes[-1] - closes[0]
        tone = getattr(scene, "tone", "highlight")
        up = True if tone == "up" else False if tone == "down" else (move > 0)
        secs = max(1.5, min(3.0, scene.length - 0.3))
        frames = pulse_anim.render_frames(closes, int(w), int(h), secs, up=up, big=abs(move) / (closes[0] or 1) > 0.08)
        return AnimElement("price line animation", "", frames[0], f.cx - int(w) / 2, g0 + ((g1 - g0) - int(h)) / 2,
                           appear=float(m.get("spotlight_appear_s", 0.12)), pop=False, frames=frames, fps=pulse_anim.FPS)

    def analyst_spec(self, media: dict | None) -> dict | None:
        """The analyst counts when this spotlight is the analyst scale card and topic.json has Yahoo's numbers."""
        if not media or Path(media.get("file", "")).name != "card-analyst-scale.png" or self.no_anim:
            return None
        an = ((self.topic or {}).get("helpful_data") or {}).get("analysts") or {}
        if not an.get("now") or "Yahoo" not in an.get("source", ""):
            return None
        pct = analyst_anim.final_percent(an["now"])
        if pct is None:
            return None
        return {"now": an["now"], "pct": pct, "company": (self.topic or {}).get("company") or (self.topic or {}).get("ticker", ""),
                "source": an["source"]}

    def analyst_element(self, scene: Scene, spec: dict, w: int, h: int, g0: float, g1: float, appear: float) -> AnimElement:
        """The animated analyst, sized to the free stretch. Its counter lands on the percent at the moment the
        voice says it (the sync rule), so it starts about 1.5 s earlier."""
        f = self.frame
        look = anim_library.analyst_variant(f"{self.p.job_id}-{scene.index}")   # flat vector or glow sketch (equals, Mitch 2026-12-20)
        say = next((t.start - scene.start for t in scene.tokens for n in sync_check.parse(t.text)
                    if n.kind == "pct" and abs(n.value - spec["pct"]) <= 0.5), None)
        reach = 1.4 if say is None else min(3.0, max(0.7, say - appear))
        if say is not None and say - 1.5 > appear:
            appear = say - 1.5
            reach = 1.5
        total = min(reach + 1.2, max(1.0, scene.length - appear))
        if look != "classic":
            import analyst_card
            import char_scene
            kind = f"char_analyst_{look}"
            rows = analyst_card.shares(spec["now"])
            m = self.style["media"]
            aspect = 1.5 / LIB_KEEP_H
            hh = min(g1 - g0, float(m.get("spotlight_max_px", 620)))
            ww = min(f.col[1] - f.col[0] - 12, hh * aspect); hh = ww / aspect
            total = max(2.4, min(5.0, scene.length - appear))
            key = (kind, json.dumps(spec["now"], sort_keys=True), spec["company"], round(reach, 3), round(total, 3))
            memo = self.__dict__.setdefault("_frame_memo", {})
            if key not in memo:
                data = char_scene.analyst_data([(l, p, h) for l, p, c, h in rows], spec["pct"], spec["company"], reach, spec["source"])
                memo[key] = char_scene.render_frames(kind, data, total, self.fonts.paths)
            frames = [fr.crop((0, 0, fr.width, int(fr.height * LIB_KEEP_H))).resize((int(ww), int(hh)), Image.LANCZOS) for fr in memo[key]]
            el = AnimElement(f"{kind} animation", "", frames[0], f.cx - ww / 2, g0 + ((g1 - g0) - hh) / 2, appear=appear, pop=False,
                             frames=frames, fps=char_scene.FPS, shown_numbers=[(f"{spec['pct']}%", reach)])
            el.anim_kind = kind
            return el
        key = ("analyst", json.dumps(spec["now"], sort_keys=True), spec["company"], round(reach, 3), round(total, 3), spec["source"])
        memo = self.__dict__.setdefault("_frame_memo", {})
        if key not in memo:
            memo[key] = analyst_anim.render_frames(spec["now"], spec["company"], reach, total, self.fonts.paths,
                                                   spec["source"], fps=analyst_anim.FPS)
        frames = [fr.resize((w, h), Image.LANCZOS) for fr in memo[key]]
        x = f.cx - w / 2
        y = g0 + ((g1 - g0) - h) / 2
        return AnimElement("analyst animation", "", frames[0], x, y, appear=appear, pop=False,
                           frames=frames, fps=analyst_anim.FPS, shown_numbers=[(f"{spec['pct']}%", reach)])

    def pick_media(self, entries: list[dict], roles: tuple) -> dict | None:
        """The scene's first licensed photo or clip in sources.json with one of
        these roles (None = no role given). Files that are missing are skipped."""
        for e in entries:
            if e.get("type") in ("article screenshot", "voiceover", "music") or not e.get("file"):
                continue
            if Path(e["file"]).suffix.lower() not in self.MEDIA_EXT or e.get("role") not in roles:
                continue
            if not e.get("license"):
                self.warnings.append(f"{e['file']}: no license in sources.json; not used")
                continue
            if resolve_path(self.p.root, e["file"]).exists():
                return e
            self.warnings.append(f"{e['file']} is logged in sources.json but missing; not used")
        return None

    def _hook_text_sprite(self, sc: dict):
        """The hook line for a hook that is a chart scene: the script's on_screen_text on one line,
        words in the highlight color and the number in its up/down color. None if the scene has no text."""
        text = (sc.get("on_screen_text") or "").strip().upper()
        if not text:
            return None
        L, f = self.layout, self.frame
        room = (f.col[1] - f.col[0]) / L["hook_slam_scale"] - 4
        size = fit_size(text, self.fonts, "head", L["hook_big_px"], 40, room)
        while True:  # the word gaps and per-word padding count too, so shrink until the whole line fits
            font = self.fonts.get("head", size)
            parts = []
            for w in text.split():
                tone = tone_of(w) if re.search(r"\d", w) else "highlight"
                parts.append(text_sprite(w, font, rgb(self.colors.get(tone, self.colors["highlight"]))))
            space = int(size * 0.28)
            width = sum(p.width for p in parts) + space * (len(parts) - 1)
            if width <= room or size <= 40:
                break
            size -= 2
        img = Image.new("RGBA", (width, max(p.height for p in parts)), (0, 0, 0, 0))
        x = 0
        for p in parts:
            img.alpha_composite(p, (x, 0))
            x += p.width + space
        return img

    def _build_chart(self, scene_chart: dict | None, hook_band: float = 0.0):
        L, f = self.layout, self.frame
        series, story, event = chart_series(self.topic, scene_chart, self.demo, self.today)
        # Give the chart the frame minus the caption band, so its line, labels
        # and numbers all end above the captions.
        chart_brand = copy.deepcopy(self.brand)
        sz = chart_brand["safe_zone"]
        if f.boxes:  # header in hook_text, chart and its labels in main_visual,
            # its price/news source line in source_line (chart scenes draw no
            # other source there), compact header so the line keeps its height
            ht, mv, sl = f.boxes["hook_text"], f.boxes["main_visual"], f.boxes["source_line"]
            sz["top_percent"] = 100 * (ht[1] + hook_band) / f.H
            sz["bottom_percent"] = 100 * (f.H - max(mv[3], sl[3])) / f.H
        else:
            clear_from = f.band[0] - L["band_gap_px"]
            sz["bottom_percent"] = 100 * (f.H - clear_from) / f.H
            sz["top_percent"] = sz["top_percent"] + 100 * hook_band / f.H
        # the chart sits in the centered column like every other element
        sz["left_percent"] = 100 * f.col[0] / f.W
        sz["right_percent"] = 100 * (f.W - f.col[1]) / f.W
        try:
            self.chart = pc.ChartRenderer(series, chart_brand, demo=self.demo, story=story, event=event,
                                            compact=bool(f.boxes), header_scale=L.get('chart_header_scale', 1.0) if f.boxes else 1.0)
        except ValueError as e:
            raise EditError(f"the layout leaves no room for the chart under its header ({e})") from e
        self.chart_series = series
        self.chart_story = story
        self.chart_event = event
        pc.check_layout(self.chart)  # safe zone and no text on the chart

    # --------------------------------------------------------------- checks
    def fill_visual_gaps(self) -> list[float]:
        """A visual change at least every 3 s, made true instead of only measured (Mitch's rule; Nike job-0012, 2026-12-26: a 3.5 s
        still stretch at the end). While the longest gap is over 3 s, a text element of the scene holding the middle of the gap
        gets a quick punch (the same bump the hook number uses) there. Returns the times it added."""
        added: list[float] = []
        for _ in range(14):
            gap = self.max_visual_gap()
            if gap <= 3.0:
                break
            mid = self.worst_gap_at + gap / 2
            sc = next((s for s in self.scenes if s.start <= mid < s.end), None)
            el = next((e for e in (sc.elements if sc else []) if e.text and e.name not in ("source", "credit")
                       and not isinstance(e, AnimElement) and sc.start + e.appear + 0.4 < mid), None)
            if el is None:
                break
            if el.punch is None:
                el.punch = mid - sc.start
            else:
                el.extra_punches.append(mid - sc.start)
            added.append(round(mid, 2))
        return added

    def check(self) -> None:
        f = self.frame
        problems: list[str] = []
        safe = f.safe
        self.fill_visual_gaps()
        band = (safe[0], f.band[0], safe[2], f.band[1])
        for sc in self.scenes:
            boxes = []
            for el in sc.elements:
                box = el.max_box()
                if not inside(box, safe) or boxes_overlap(box, band):
                    problems.append(f"scene {sc.index}: {el.name} {el.text!r} leaves the safe zone or enters the caption band")
                boxes.append((el, box))
            for i, (a, ba) in enumerate(boxes):
                for b, bb in boxes[i + 1:]:
                    if a.name.startswith(("divider", "spacer")) or b.name.startswith(("divider", "spacer")):
                        continue
                    if boxes_overlap(ba, bb):
                        problems.append(f"scene {sc.index}: {a.name} {a.text!r} overlaps {b.name} {b.text!r}")
            if sc.overlay_box:
                if not inside(sc.overlay_box, safe) and not inside(self._panel_box(sc), safe):
                    problems.append(f"scene {sc.index}: the headline overlay leaves the safe zone")
                if boxes_overlap(sc.overlay_box, band):
                    problems.append(f"scene {sc.index}: the headline overlay reaches the caption band")
                for el, box in boxes:
                    gone = el.until is not None and el.until <= sc.overlay_window[0] + self.layout["transition_s"] + 1e-6
                    if boxes_overlap(box, sc.overlay_box) and not gone:
                        problems.append(f"scene {sc.index}: {el.name} {el.text!r} is under the headline overlay")
            if sc.kind == "chart":
                cb = (sc.chart_r or self.chart).chart_box
                if boxes_overlap(cb, band):
                    problems.append(f"scene {sc.index}: the chart reaches the caption band")
                if cb[3] - cb[1] < self.layout["chart_min_px"]:
                    problems.append(f"scene {sc.index}: the chart line area is only {cb[3] - cb[1]:.0f} px tall "
                                    f"(min {self.layout['chart_min_px']}); the layout leaves too little room under "
                                    "the chart header")
        problems += self.captions.check()
        if problems:
            self._check("layout: safe zone, caption band, no overlaps", "fail", "; ".join(problems))
            raise EditError("layout check failed:\n  " + "\n  ".join(problems))
        self._check("layout: safe zone, caption band, no overlaps", "pass",
                    f"{len(self.scenes)} scenes, {len(self.captions.groups)} captions; captions in their own band "
                    f"y {f.band[0]:.0f}-{f.band[1]:.0f}, clear of charts, cards and overlays")
        self.check_hook()
        self.check_composition()
        self.check_sync()
        # every number on screen comes from the job's data
        known: list[float] = []
        data_numbers(self.topic, known)
        if self.chart_series is not None:
            s = self.chart_series
            known += s.closes
            known.append(abs(self.chart.change_pct))
            if self.chart_event:
                known.append(abs(self.chart_event.move_pct))
        texts = [el.text for sc in self.scenes for el in sc.elements if el.name not in ("source", "credit")]
        texts += [sc.get("voiceover", "") for sc in self.scenes_in]
        bad = untraced_numbers(texts, known)
        self._check("numbers traced to job data", "warn" if bad else "pass",
                    ("not found in data/<id>/topic.json or the chart prices: " + ", ".join(bad)) if bad
                    else "every number on screen and in the voiceover matches the job data")
        mism = price_mismatches(texts, list(self.chart_series.closes)) if self.chart_series is not None else []
        self._check("prices match the chart", "warn" if mism else "pass",
                    ("the same price shown two ways: " + "; ".join(mism)) if mism
                    else "every price with cents matches a chart close")
        gap = self.max_visual_gap()
        self._check("visual change at least every 3 s", "warn" if gap > 3.0 else "pass",
                    f"longest gap {gap:.1f} s, from {self.worst_gap_at:.1f} s")
        st = self.style
        target = float(st["pacing"].get("max_gap_s", 3.0))
        real = [s for s in self.scenes if s.media is not None]
        want = int(st["media"].get("min_real_visuals", 0) or 0)
        notes = []
        if gap > target + 0.05:
            notes.append(f"longest still stretch {gap:.1f} s is over the style's {target:.1f} s; "
                         "add a photo or clip behind a card, or split the scene")
        if len(real) < want:
            notes.append(f"{len(real)} scenes with a real photo or clip (style wants {want}); log more in "
                         "sources.json with role backdrop or chart_intro")
        roles = ", ".join(f"scene {s.index} {s.media_role}" for s in real) or "none"
        self._check(f"edit style {st.get('id') or 'built-in'} ({st.get('name', 'default')})",
                    "warn" if notes else "pass",
                    "; ".join(notes) if notes else
                    f"captions {st['captions'].get('style')}, cuts {st['transition'].get('type')}, "
                    f"longest still stretch {gap:.1f} s (target {target:.1f} s), real visuals: {roles}")
        n_shots = sum(1 for s in self.scenes if s.overlay is not None)
        self._check("article screenshots", "pass", f"{n_shots} (max {MAX_SCREENSHOTS}, {MAX_SCREENSHOT_SECONDS:.0f} s each)")
        self._check("length", "pass", f"{self.duration:.1f} s")
        fe = self.format_entry
        if fe:
            ln = fe.get("length") or {}
            lo, hi = ln.get("min_s"), ln.get("max_s")
            off = (lo is not None and self.duration < lo) or (hi is not None and self.duration > hi)
            note = []
            if off:
                note.append(f"{self.duration:.1f} s is outside format {fe.get('id')}'s {lo}-{hi} s; "
                            "the script should be cut to fit")
            style = json.dumps(fe.get("hook", {})).lower()
            if re.search(r"(?<!never )(?<!not )(?<!no )\bcount(s|ing)?[- ](up|in|from)", style):
                note.append("the format asks for a count-up; the editor shows the exact number from frame 1 "
                            "instead (numbers on screen must always be exact)")
            self._check(f"format {fe.get('id')} ({fe.get('name')})", "warn" if note else "pass",
                        "; ".join(note) if note else "layout boxes, length and hook rules applied")

    def check_composition(self) -> None:
        """Mitch, 2026-12-15: (1) everything stacked vertically is centered on one axis, shifted
        left by at most a few percent; (2) no big empty band: text is scaled up or a themed
        visual fills it. Centering is a hard fail; empty space is a warning."""
        f = self.frame
        shift = composition.shift_percent(self.brand)
        off = []
        for sc in self.scenes:
            for el in sc.elements:
                if el.name.startswith(("divider", "item")) or el.name == "sample label":
                    continue  # items sit in columns around the axis
                c = el.x + el.img.width / 2
                if abs(c - f.cx) > 2.0:
                    off.append(f"scene {sc.index} {el.name} {el.text!r} is {c - f.cx:+.0f} px off the axis")
            if sc.overlay_box:
                pb = self._panel_box(sc)  # the white panel; the scrim behind it spans the full width
                c = (pb[0] + pb[2]) / 2
                if abs(c - f.cx) > 6.0:
                    off.append(f"scene {sc.index} headline cutout is {c - f.cx:+.0f} px off the axis")
        true_shift = 100 * (f.W / 2 - f.cx) / f.W
        if not 0 <= shift <= composition.MAX_SHIFT_PERCENT:
            off.append(f"center shift {shift} percent is outside 0-{composition.MAX_SHIFT_PERCENT}")
        if off:
            self._check("centering", "fail", "; ".join(off))
            raise EditError("centering check failed:\n  " + "\n  ".join(off))
        self._check("centering", "pass",
                    f"everything centered on x={f.cx:.0f} px ({true_shift:.1f} percent left of true center, "
                    f"column {f.col[0]:.0f}-{f.col[1]:.0f} px)")
        top, bottom = self.content_area()
        limit = self.comp_limit_px()
        over, notes = [], []
        for sc in self.scenes:
            band, total = self.empty_band(sc)
            if sc.text_scale > 1:
                notes.append(f"scene {sc.index} text x{sc.text_scale:.1f}")
            if band > limit + 0.5:
                over.append(f"scene {sc.index}: {band:.0f} px empty band ({100 * band / (bottom - top):.0f} percent of the "
                            f"{bottom - top:.0f} px content area, limit {limit:.0f} px)")
        small = []
        colw = self.frame.col[1] - self.frame.col[0]
        for sc in self.scenes:
            for el in sc.elements:
                if isinstance(el, AnimElement) and el.until is None and el.img.width < ANIM_MIN_COLUMN * colw - 2:
                    small.append(f"scene {sc.index}: {el.name} is {el.img.width} px wide, under {ANIM_MIN_COLUMN:.0%} of the {colw:.0f} px column")
        self._check("animations fill the column", "fail" if small else "pass",
                    "; ".join(small) if small else f"every animation spans at least {ANIM_MIN_COLUMN:.0%} of the safe column")
        # Even spacing (Mitch, 2026-12-19): between two stacked elements of a scene (text, main visual, article cutout),
        # no gap may be wider than MAX_GAP_PX, and the gap above and below the main visual must be about the same.
        gaps = []
        for sc in self.scenes:
            if sc.kind == "chart" or sc.media_role == "main" or not sc.elements:
                continue
            spans = sorted(self.occupied(sc, None, max(0.0, sc.length - 0.2)))
            for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
                if b0 - a1 > MAX_GAP_PX:
                    gaps.append(f"scene {sc.index}: {b0 - a1:.0f} px gap between stacked elements (limit {MAX_GAP_PX} px)")
            sizes = [b0 - a1 for (a0, a1), (b0, b1) in zip(spans, spans[1:]) if b0 >= a1]
            if len(sizes) >= 2 and max(sizes) - min(sizes) > UNEVEN_GAP_PX * 2:
                gaps.append(f"scene {sc.index}: uneven gaps ({min(sizes):.0f} to {max(sizes):.0f} px) between stacked elements")
        self._check("even gaps between elements", "warn" if gaps else "pass",
                    "; ".join(gaps) if gaps else f"no gap between stacked elements over {MAX_GAP_PX} px")
        self._check("empty space (max empty band)", "warn" if over else "pass",
                    ("; ".join(over) + "; log a themed card, logo or photo for these scenes in sources.json with role "
                     "spotlight (see asset-finder.md)") if over else
                    f"no empty band over {limit:.0f} px" + (f"; {', '.join(notes)}" if notes else ""))

    def check_hook(self) -> None:
        """The first 3 seconds: text on frame 1, voice at 0.0 s, the on-screen
        hook short enough to read at a glance and the same words as the voice."""
        L = self.layout
        hook = self.scenes[0]
        first = self.narration["scenes"][0]["words"]
        bad = []
        hard = []   # a FAIL, not a warn: the CLAUDE.md hook rule (same words on screen and spoken, short enough to read at a glance)
        if hook.kind == "chart" and not hook.elements:
            bad.append("the hook is a chart with no hook text over it; give the scene on_screen_text (F02: WHY -3.56%?)")
        elif not hook.elements or not any(el.appear == 0 for el in hook.elements):
            bad.append("no hook text on frame 1")
        if first and first[0]["start"] > 0.15:
            bad.append(f"the voice starts at {first[0]['start']:.2f} s, not 0.0 s")
        shown = " ".join(el.text for el in hook.elements if el.name not in ("source", "credit"))
        n_words = len(shown.split())
        if n_words > L["hook_max_words"]:
            hard.append(f"{n_words} words on the hook card (max {L['hook_max_words']})")
        said = re.sub(r"[^a-z0-9.%$ ]", " ", (hook.data.get("voiceover") or "").lower())
        missing = [w for w in re.sub(r"[^a-z0-9.%$ ]", " ", shown.lower()).split()
                   if len(w) > 3 and w.strip(".") not in said and not re.search(r"\d", w)]
        if missing:
            hard.append("hook card words not spoken in the hook: " + ", ".join(missing[:5]))
        big = next((el for el in hook.elements if el.name == "big number"), None)
        if big and not any(abs(a - b) < 1e-9 for a, _ in number_values(big.text)
                           for b, _ in number_values(hook.data.get("voiceover") or "")):
            bad.append(f"the hook number {big.text!r} is not said in the hook line")
        end1 = next((w["end"] for w in first if re.search(r"[.!?]$", w["word"])), first[-1]["end"] if first else 0)
        if end1 > L["hook_max_s"] + 0.05:
            bad.append(f"the hook's first sentence ends at {end1:.2f} s (aim for {L['hook_max_s']:.1f} s or less)")
        # Nike job-0012 (2026-12-25): an 11-word hook card with "after" and "ground" never spoken only warned, so it shipped.
        self._check("hook (first 3 s)", "fail" if hard else ("warn" if bad else "pass"),
                    "; ".join(hard + bad) if (hard or bad) else "text and number on frame 1 (number lands exact, no count-up), "
                    "voice at 0.0 s, same words on screen and spoken")

    def _panel_box(self, sc):
        """The white headline panel inside an overlay. article_shot.py puts a
        full-width scrim in the background color behind the panel; the scrim
        only hides what is under it and carries no text, so it may reach past
        the safe zone's sides. The panel (and its text) must stay inside."""
        if sc.overlay is None:
            return sc.overlay_box
        arr = np.asarray(sc.overlay)
        mask = (arr[..., 3] > 200) & (arr[..., :3].min(axis=2) > 235)
        rows, cols = np.where(mask.any(axis=1))[0], np.where(mask.any(axis=0))[0]
        if rows.size == 0:
            return sc.overlay_box
        return (float(cols.min()), float(rows.min()), float(cols.max() + 1), float(rows.max() + 1))

    # ------------------------------------------------------- voice / screen sync
    @staticmethod
    def chart_final(chart) -> tuple[float, float]:
        """The chart readout when it shows its final exact numbers: (price, change since the first day, %)."""
        closes = chart.s.closes
        e = chart.event.index if chart.event else None
        k = len(closes) - 1 if e is None else min(e, len(closes) - 1)
        return closes[k], (closes[k] - closes[0]) / closes[0] * 100

    def says_final_readout(self, scene: Scene, chart) -> bool:
        """True when the voice says the chart's final price or change in this scene, so the readout must show
        that number from frame 1 instead of counting up through other prices (job-0007: it said $802 while the
        readout still showed $337, $931, $743)."""
        if chart is None or not scene.tokens:
            return False
        price, chg = self.chart_final(chart)
        # Word by word, so "31.75" + "dollars" is read as a price (a lone token has no unit: job-0012, 2026-12-25).
        for _, n in sync_check.parse_words([t.text for t in scene.tokens]):
            if (n.kind == "usd" and sync_check.same(n, sync_check.Num(price, "usd", 2, ""))) or \
                    (n.kind == "pct" and sync_check.same(n, sync_check.Num(abs(chg), "pct", 1, ""))):
                return True
        return False

    def says_other_percent(self, scene: Scene, chart) -> bool:
        """The voice says a percent that is not the chart's own change ("slipped 1.2%" over a chart reading +42.3% for the
        whole window): the change readout would contradict the voice, so the chart shows the price only (Mitch, 2026-12-18
        rule: the number said is the number on screen)."""
        if chart is None:
            return False
        _, chg = self.chart_final(chart)
        # Mitch, 2026-12-19 (job-0013): the story says -4.28% (one day) but the chart's window ended +2.5%. The readout
        # may never show a change that contradicts the story's own move, whatever the voice says in this scene.
        mv = (self.topic or {}).get("move_percent")
        try:
            if mv is not None and abs(float(mv) - chg) > 0.3:
                return True
        except (TypeError, ValueError):
            pass
        if not scene.tokens:
            return False
        pcts = [n for _, n in sync_check.parse_words([t.text for t in scene.tokens]) if n.kind == "pct"]
        return bool(pcts) and not any(sync_check.same(n, sync_check.Num(abs(chg), "pct", 1, "")) for n in pcts) \
            and not (chart.event is not None and any(sync_check.same(n, sync_check.Num(abs(chart.event.move_pct), "pct", 1, "")) for n in pcts))

    def change_contradicts_story(self, scene: Scene, chart) -> bool:
        """The chart's change readout may never show a percent other than the story's (job-0012: the header counted
        +1.9%, +17.4%, +0.1% while the story is -6.65%). A readout that counts up through other values is hidden whenever the
        story's own move_percent is known; one that shows its final value is hidden when that differs from the story's."""
        if chart is None:
            return False
        try:
            mv = float((self.topic or {}).get("move_percent"))
        except (TypeError, ValueError):
            return False
        if not (scene.header_final or scene.start < 3.0):
            return True
        return abs(mv - self.chart_final(chart)[1]) > 0.05

    def says_other_price(self, scene: Scene, chart) -> bool:
        """The voice says a price that is not the readout's final price ("near 32, down from 34" over a readout that
        counts through $35.36): a running price would contradict the voice, so the header shows no price in this scene
        (job-0012 review, 2026-12-19). A scene whose voice says only the final price keeps `header_final`."""
        if chart is None or not scene.tokens:
            return False
        price, _ = self.chart_final(chart)
        usd = [n for _, n in sync_check.parse_words([t.text for t in scene.tokens]) if n.kind == "usd" and n.value >= 1]
        return bool(usd) and not all(sync_check.same(n, sync_check.Num(price, "usd", 2, "")) for n in usd)

    def chart_readout_at(self, sc: Scene, chart, rel: float) -> tuple[float, float]:
        closes = chart.s.closes
        if sc.header_final or sc.start < 3.0:
            return self.chart_final(chart)
        a, b = sc.chart_range
        fill = self.layout["chart_first_fill"] if a == 0 else 1.0
        p = min(1.0, max(0.0, rel - sc.intro_s) / max((sc.length - sc.intro_s) * fill, 0.1))
        k = int(math.floor(chart.timeline.head(min(1.0, max(0.0, a + (b - a) * p))) + 1e-9))
        e = chart.event.index if chart.event else None
        if e is not None:
            k = min(k, e)
        k = max(0, min(k, len(closes) - 1))
        return closes[k], (closes[k] - closes[0]) / closes[0] * 100

    def cutout_intro(self, scene: "Scene", idx: int) -> list | None:
        """HyperFrames entrance for the headline cutout (flip, wipe or drop, rotating by job and scene), or None for the
        plain fade: SHORTS_NO_HF=1, HyperFrames missing, or any frame leaving the cutout's box (never shipped)."""
        if os.environ.get("SHORTS_NO_HF") == "1" or getattr(self, "no_anim", False):
            return None
        try:
            import hyperframes_scene as hf
            names = hf.CUTOUT_LOOK_NAMES
            look = names[(anim_library.job_number(f"{self.p.job_id}-{idx}") + idx) % len(names)]
            key = ("cutout", look, scene.overlay_box, hashlib.sha256(scene.overlay.tobytes()).hexdigest()[:16])
            memo = self.__dict__.setdefault("_frame_memo", {})
            if key not in memo:
                memo[key] = hf.cutout_intro(scene.overlay, scene.overlay_box, look)
            return memo[key]
        except Exception as e:   # a bonus: the cutout simply fades in
            self.warnings.append(f"scene {idx}: HyperFrames cutout entrance failed ({type(e).__name__}: {e}); used the fade")
            return None

    def count_windows(self) -> list[list[float]]:
        """[start, end] on the FINISHED clock of every stretch where an animation's number is still counting up (a count-up
        scene such as hf_stat). The cover picker never takes a frame inside one: Nike job-0012 (2026-12-26) got a cover that
        showed -6.40% under a -6.65% headline."""
        out = []
        for sc in self.scenes:
            for el in sc.elements:
                if isinstance(el, AnimElement):
                    after = max([a for _, a in el.shown_numbers] or [0.0])
                    if after > 0.05:
                        t0 = sc.start + el.appear
                        out.append([round(t0 / self.speed, 3), round((t0 + after) / self.speed, 3)])
        return out

    def shown_numbers(self) -> list:
        """Every price, percent and unit number on screen with the time span it is visible (captions left out)."""
        out = []
        for sc in self.scenes:
            for el in sc.elements:
                if el.name in ("source", "credit"):
                    continue
                if isinstance(el, AnimElement):
                    for text, after in el.shown_numbers:
                        for n in sync_check.parse(text):
                            out.append(sync_check.Shown(n, sc.start + el.appear + after, sc.end, "analyst", sc.index))
                    continue
                a = sc.start + el.appear
                b = sc.start + (el.until if el.until is not None else sc.length)
                for n in sync_check.parse(el.text):
                    out.append(sync_check.Shown(n, a, b, "card", sc.index))
            chart = (sc.chart_r or self.chart) if sc.kind == "chart" else None
            if chart is not None:
                step, last = 0.1, None
                rows = []
                t = 0.0
                while t < sc.length + 1e-9:
                    rows.append((t, self.chart_readout_at(sc, chart, t)))
                    t += step
                for idx, kind in ((0, "usd"), (1, "pct")):
                    if (idx == 1 and sc.hide_change) or (idx == 0 and sc.hide_price):
                        continue
                    start, cur = 0.0, None
                    for t, vals in rows + [(sc.length + step, (None, None))]:
                        v = vals[idx]
                        if cur is not None and v != cur:
                            txt = f"${cur:,.2f}" if kind == "usd" else f"{abs(cur):.1f}%"
                            out.append(sync_check.Shown(sync_check.Num(abs(cur), kind, 2 if kind == "usd" else 1, txt),
                                                        sc.start + start, sc.start + t, "chart", sc.index))
                            start = t
                        cur = v if v is not None else cur
                if chart.event is not None and not sc.hide_change:
                    mv = abs(chart.event.move_pct)
                    out.append(sync_check.Shown(sync_check.Num(mv, "pct", 1, f"{mv:.1f}%"), sc.start, sc.end, "chart", sc.index))
        return out

    def check_sync(self) -> None:
        """Mitch (2026-12-18, permanent): the number the voice says is the number on screen at that moment."""
        spoken = []
        for sc in self.scenes:
            for i, n in sync_check.parse_words([t.text for t in sc.tokens]):
                spoken.append((n, sc.tokens[i].start, sc.tokens[i].end, sc.index))
        issues = sync_check.compare(spoken, self.shown_numbers())
        bad = [i for i in issues if i.level == "fail"]
        self._check("voice and screen show the same number", "fail" if bad else ("warn" if issues else "pass"),
                    "; ".join(i.text for i in issues) if issues else
                    f"{len(spoken)} spoken price/percent/amount numbers checked against the screen (±{sync_check.TOL_S} s)")

    def _check(self, name, result, detail):
        self.checks.append({"name": name, "stage": "edit", "result": result, "detail": detail})

    def max_visual_gap(self) -> float:
        """Longest stretch with no scene cut, element pop-in, overlay change or
        moving chart/clip."""
        events = [0.0, self.duration]
        moving: list[tuple[float, float]] = []
        for sc in self.scenes:
            events.append(sc.start)
            events += [sc.start + el.appear for el in sc.elements]
            events += [sc.start + el.until for el in sc.elements if el.until is not None]
            events += [sc.start + el.punch for el in sc.elements if el.punch is not None]
            events += [sc.start + t for el in sc.elements for t in el.extra_punches]
            if sc.overlay_window:
                events += [sc.start + sc.overlay_window[0], sc.start + sc.overlay_window[1]]
            if sc.kind == "chart":
                a, b = sc.chart_range
                still_from = (0.84 - a) / (b - a) if b > a else 0
                fill = self.layout["chart_first_fill"] if a == 0 else 1.0
                c0 = sc.start + sc.intro_s
                moving.append((c0, c0 + (sc.length - sc.intro_s) * fill * min(1.0, max(0.0, still_from))))
            if sc.media:
                moving.append((sc.start, sc.start + sc.intro_s if sc.media_role == "chart_intro" else sc.end))
                if sc.media_role != "chart_intro":
                    events += [sc.start + p for p in self.media_source(sc).punch_times()]
            if sc.intro_s:
                events.append(sc.start + sc.intro_s)
        for a, b in moving:
            t = a
            while t < b:
                events.append(t)
                t += 0.5
        events = sorted(events)
        gaps = [(b - a, a) for a, b in zip(events, events[1:])]
        worst = max(gaps, default=(0.0, 0.0))
        self.worst_gap_at = worst[1]
        return worst[0]

    # -------------------------------------------------------------- drawing
    def background(self, tone: str, t: float) -> Image.Image:
        """Brand background with a soft glow that drifts, so cards are never frozen."""
        W, H = self.frame.W, self.frame.H
        if tone not in self._bg_cache:
            m = 220
            bw, bh = W + 2 * m, H + 2 * m
            yy, xx = np.mgrid[0:bh, 0:bw].astype(np.float32)
            base = np.array(rgb(self.colors["background"]), np.float32)
            glow_c = np.array(rgb(self.colors.get(tone, self.colors["highlight"])), np.float32)
            g1 = np.exp(-(((xx - bw * 0.25) / (bw * 0.45)) ** 2 + ((yy - bh * 0.28) / (bh * 0.30)) ** 2))
            g2 = np.exp(-(((xx - bw * 0.8) / (bw * 0.40)) ** 2 + ((yy - bh * 0.75) / (bh * 0.28)) ** 2))
            img = base + (glow_c - base) * (0.07 * g1 + 0.05 * g2)[..., None]
            img += np.array([16, 20, 44], np.float32) * (0.5 * g2)[..., None]
            self._bg_cache[tone] = (Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB"), m)
        img, m = self._bg_cache[tone]
        ox = m + m * 0.7 * math.sin(2 * math.pi * t / 7.0)
        oy = m + m * 0.7 * math.cos(2 * math.pi * t / 9.0)
        return img.crop((int(ox), int(oy), int(ox) + W, int(oy) + H))

    def chart_frame(self, sc: Scene, rel: float) -> Image.Image:
        a, b = sc.chart_range
        fill = self.layout["chart_first_fill"] if a == 0 else 1.0
        p = min(1.0, rel / max((sc.length - sc.intro_s) * fill, 0.1))
        # A chart in the first 3 s is the hook: its price and change read out their final, exact values from
        # frame 1 while the line draws (Mitch: every hook number is exact on frame 1, no running numbers).
        hook_chart = sc.start < 3.0 or sc.header_final
        key = (sc.index, round(a + (b - a) * p, 4), hook_chart, sc.hide_change, sc.hide_price)
        chart = sc.chart_r or self.chart
        chart.header_final = hook_chart
        chart.hide_change = sc.hide_change
        chart.hide_price = sc.hide_price
        if getattr(self, "_chart_key", None) != key:
            chart.draw_frame(key[1])
            buf = np.frombuffer(chart.render_rgba(), np.uint8).reshape(self.frame.H, self.frame.W, 4)
            self._chart_img = Image.fromarray(buf[..., :3].copy(), "RGB")
            self._chart_key = key
        return self._chart_img

    def media_source(self, sc: Scene) -> MediaSource:
        if not hasattr(sc, "_src"):
            seconds = sc.intro_s if sc.media_role == "chart_intro" else sc.length
            backdrop = None
            if sc.media_role == "backdrop":
                backdrop = dict(self.style["media"], _bg=rgb(self.colors["background"]))
            sc._src = MediaSource(resolve_path(self.p.root, sc.media["file"]), self.frame.W, self.frame.H,
                                  self.fps, seconds, self.style["camera"], backdrop,
                                  direction=1 if sc.index % 2 else -1)
        return sc._src

    def scene_frame(self, sc: Scene, t: float, text: bool = True) -> Image.Image:
        """The scene at time t; text=False gives its background only (photo,
        clip or brand glow), used for the loop ending."""
        rel = max(0.0, t - sc.start)
        if sc.kind == "chart":
            if sc.media_role == "chart_intro" and rel < sc.intro_s:
                img = self.media_source(sc).frame(rel).convert("RGBA")
                credit = sc.media.get("credit_line") if sc.media.get("credit_required") else None
                if credit:
                    img.alpha_composite(self._media_shade())
                    img.alpha_composite(*self._intro_credit(credit))
                return img
            img = self.chart_frame(sc, min(max(0.0, rel - sc.intro_s), sc.length)).convert("RGBA")
            if text:
                for el in sc.elements:
                    el.draw(img, rel, self.layout["pop_s"])
            return img
        if sc.media:
            img = self.media_source(sc).frame(min(rel, sc.length)).convert("RGBA")
            if sc.media_role == "main":
                img.alpha_composite(self._media_shade())
        else:
            img = self.background(sc.tone, t).convert("RGBA")
        L = self.layout
        if text:
            # Pictures and animations first, then nothing light behind any text (Nike job-0012, 2026-12-26: the source line
            # sat on light ghost words that came from a spotlight picture, which was drawn after the old clamp), then text.
            for el in sc.elements:
                if not el.text:
                    el.draw(img, rel, L["pop_s"])
            self.clear_behind_text(img, sc, rel)
            for el in sc.elements:
                if el.text:
                    el.draw(img, rel, L["pop_s"])
        return img

    def clear_behind_text(self, img: Image.Image, sc: Scene, rel: float) -> None:
        """Nothing light behind any visible text (logo wordmark, ghost word, bright patch): see darken_behind_text."""
        boxes = [el.max_box() for el in sc.elements
                 if el.text and not el.name.startswith(("spotlight", "divider", "spacer"))
                 and rel >= el.appear and (el.until is None or rel < el.until)]
        darken_behind_text(img, boxes, float(self.style["media"].get("text_behind_max_luma", TEXT_BEHIND_MAX_LUMA)))
        darken_behind_text(img, [(self.frame.safe[0], self.frame.band[0], self.frame.safe[2], self.frame.band[1])],   # captions
                           float(self.style["media"].get("caption_behind_max_luma", CAPTION_BEHIND_MAX_LUMA)))

    def _intro_credit(self, credit: str):
        """Credit line for a chart-intro clip, in the source_line box (nothing else is there then)."""
        f = self.frame
        box = (f.boxes or {}).get("source_line") or (f.safe[0], f.band[0] - 50, f.safe[2], f.band[0] - 8)
        size = fit_size(credit, self.fonts, "body", self.layout["source_px"], 16, box[2] - box[0])
        img = text_sprite(credit.splitlines()[0], self.fonts.get("body", size), rgb(self.colors["text"]), 0.85)
        return img, (int(box[0]), int(box[1]))

    def _media_shade(self) -> Image.Image:
        if not hasattr(self, "_shade"):
            W, H = self.frame.W, self.frame.H
            y = np.linspace(0, 1, H, dtype=np.float32)
            a = np.clip((y - 0.35) / 0.4, 0, 1) * 0.82 + 0.18
            arr = np.zeros((H, W, 4), np.uint8)
            arr[..., :3] = rgb(self.colors["background"])
            arr[..., 3] = (np.repeat(a[:, None], W, axis=1) * 255).astype(np.uint8)
            self._shade = Image.fromarray(arr, "RGBA")
        return self._shade

    def sample_label(self) -> Image.Image:
        if not hasattr(self, "_sample"):
            self._sample = text_sprite(pc.SAMPLE_LABEL, self.fonts.get("head", 44), rgb(self.colors["down"]))
        return self._sample

    def render_frame(self, t: float) -> Image.Image:
        L = self.layout
        si = max(i for i, s in enumerate(self.scenes) if s.start <= t or i == 0)
        sc = self.scenes[si]
        img = self.scene_frame(sc, t)
        if t == 0.0 or not hasattr(self, "_first_bg"):
            # The first frame's background (no text), kept for the loop ending.
            self._first_bg = self.scene_frame(self.scenes[0], 0.0, text=False)
        rel = t - sc.start
        tr = self.style["transition"]
        cuts = [s.start for s in self.scenes[1:]] + [s.start + s.intro_s for s in self.scenes if s.intro_s]
        if tr.get("type") == "cut_flash":
            since = min((t - c for c in cuts if 0 <= t - c), default=None)
            fl = float(tr.get("flash_s", 0.08))
            if since is not None and since < fl:
                k = float(tr.get("flash_alpha", 0.3)) * (1 - since / fl)
                img = Image.blend(img, Image.new("RGBA", img.size, (255, 255, 255, 255)), k)
        elif si > 0 and rel < L["transition_s"]:
            prev = self.scene_frame(self.scenes[si - 1], t)
            img = Image.blend(prev, img, max(0.0, min(1.0, rel / L["transition_s"])))
        loop_s = float(self.style["loop"].get("end_blend_s", 0) or 0)
        if loop_s > 0 and t > self.duration - loop_s and len(self.scenes) > 1:
            # Dissolve into the first frame's background, so the replay starts with
            # no jump. Only the ending scene's text fades out; no two texts ever mix.
            k = (t - (self.duration - loop_s)) / max(0.01, loop_s - 1.0 / self.fps)  # 1.0 on the last frame
            img = Image.blend(img, self._first_bg, max(0.0, min(1.0, k)))
        if sc.overlay is not None:
            a, b = sc.overlay_window
            intro = sc.overlay_intro
            t_in = rel - a - L["transition_s"]   # the card text under the cutout leaves first, then the cutout moves in
            if intro and a <= rel < b and t_in < len(intro) / self.fps:
                if t_in >= 0 and not (b < sc.length - 1e-6 and (b - rel) < L["transition_s"]):
                    img.alpha_composite(intro[min(len(intro) - 1, int(t_in * self.fps))])
            elif a <= rel < b:
                k = min(1.0, (rel - a) / L["transition_s"])
                if b < sc.length - 1e-6:  # a cutout that ends with the scene leaves with the cut
                    k = min(k, (b - rel) / L["transition_s"])
                ov = sc.overlay
                if k < 1:
                    arr = np.asarray(ov).copy()
                    arr[..., 3] = (arr[..., 3] * k).astype(np.uint8)
                    ov = Image.fromarray(arr, "RGBA")
                img.alpha_composite(ov)
        if self.caption_mode != "libass":
            self.captions.draw(img, t)
        if self.demo and sc.kind != "chart":
            lab = self.sample_label()
            if self.frame.boxes and "sample_label" in self.frame.boxes:
                b = self.frame.boxes["sample_label"]
                img.alpha_composite(lab, (int(b[2] - lab.width), int(b[1] + (b[3] - b[1] - lab.height) / 2)))
            else:
                img.alpha_composite(lab, (int(self.frame.safe[2] - 6 - lab.width), int(self.frame.safe[1] + 16)))
        return img

    # ------------------------------------------------------------ encoding
    def render(self, out: Path, music_entry: dict | None = None) -> None:
        f, L = self.frame, self.layout
        frames = int(math.ceil(self.duration * self.fps))
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.stem + ".partial" + out.suffix)
        with tempfile.TemporaryDirectory() as td:
            hit = Path(td) / "sfx.wav"
            self.sfx_events = make_sfx(hit, self.duration, self.sound_events(), self.style["sfx"])
            cmd = [pc.require_ffmpeg(), "-y", "-loglevel", "error",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{f.W}x{f.H}", "-r", str(self.fps), "-i", "-",
                   "-i", str(self.narration_wav()), "-i", str(hit)]
            if self.music:
                cmd += ["-stream_loop", "-1", "-i", str(self.music)]
            vmap, vgraph = "0:v", ""
            if self.caption_mode == "libass":
                import ass_captions
                ass = ass_captions.write_ass(self.captions, self.fonts, Path(td) / "captions.ass", self.duration)
                vgraph = f"[0:v]{ass_captions.ffmpeg_filter(ass, Path(self.fonts.paths['Montserrat-ExtraBold.ttf']).parent)}[vcap];"
            else:
                vgraph = "[0:v]null[vcap];"
            vmap = "[vout]"
            sp = getattr(self, "speed", 1.0)
            # Mitch 2026-12-19/20 hard rule: the finished video plays final_speed (1.13) times faster (picture, voice, music and sounds together;
            # atempo keeps the pitch). Everything is timed on the normal clock first, so sync checks still hold.
            vgraph += f"[vcap]setpts=PTS/{sp:.4f}[vout];" if sp != 1.0 else "[vcap]null[vout];"
            amix = audio_filter(self.duration, bool(self.music), L["music_lufs"], L["target_lufs"], L["voice_lufs"])
            if sp != 1.0:
                amix = amix[: -len("[aout]")] + f"[apre];[apre]atempo={sp:.4f}[aout]"
            cmd += ["-filter_complex", vgraph + amix,
                    "-map", vmap, "-map", "[aout]",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "18",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                    "-r", str(self.fps), "-t", f"{self.duration / getattr(self, 'speed', 1.0):.3f}", "-movflags", "+faststart", str(tmp)]
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            ok = False
            try:
                try:
                    for i in range(frames):
                        proc.stdin.write(self.render_frame(i / self.fps).convert("RGB").tobytes())
                finally:
                    proc.stdin.close()
                    code = proc.wait()
                    for sc in self.scenes:
                        if hasattr(sc, "_src"):
                            sc._src.close()
                if code != 0:
                    raise EditError(f"FFmpeg exited with code {code}")
                tmp.replace(out)
                ok = True
            finally:
                if not ok:
                    tmp.unlink(missing_ok=True)

    def sound_events(self) -> list[tuple[float, str]]:
        """Where the generated sounds go: a hit at 0.0 s, a whoosh on every cut
        (scene changes and chart-intro to chart), a hit when a number lands."""
        sfx = self.style["sfx"]
        ev: list[tuple[float, str]] = []
        if sfx.get("hit_at_start", True):
            ev.append((0.0, "hit"))
        if sfx.get("whoosh_on_cuts"):
            ev += [(s.start, "whoosh") for s in self.scenes[1:]]
            ev += [(s.start + s.intro_s, "whoosh") for s in self.scenes if s.intro_s]
        if sfx.get("hit_on_numbers"):
            for s in self.scenes:
                for el in s.elements:
                    if el.name not in ("big number",) and not el.name.startswith("item value"):
                        continue
                    if el.punch is not None:
                        ev.append((s.start + el.punch, "hit"))
                    elif el.appear > 0.05:
                        ev.append((s.start + el.appear, "hit"))
        return [(t, k) for t, k in ev if t < self.duration - 0.3]

    def narration_wav(self) -> Path:
        wav = (self.narration.get("files") or {}).get("wav")
        p = Path(wav) if wav else self.p.assets / "narration.wav"
        if not p.exists():
            p = self.p.assets / "narration.wav"
        if not p.exists():
            raise EditError(f"narration audio not found: {p}")
        return p

    def contact_sheet(self, path: Path, cols: int = 5) -> None:
        """One frame from the middle of each scene, plus frame 1, for a quick look."""
        times = [0.0] + [min(s.end - 0.05, s.start + max(0.6, s.length * 0.6)) for s in self.scenes]
        thumbs = [self.render_frame(t).convert("RGB").resize((270, 480)) for t in times]
        rows = math.ceil(len(thumbs) / cols)
        sheet = Image.new("RGB", (cols * 270, rows * 480), (0, 0, 0))
        for i, th in enumerate(thumbs):
            sheet.paste(th, ((i % cols) * 270, (i // cols) * 480))
        sheet.save(path)

    def log_sources(self) -> None:
        """Log what the editor generated: cards, the cut sound."""
        data = load_sources(self.p.sources)
        data = [d for d in data if d.get("asset") not in ("editor-cards", "editor-hit", "editor-sfx")]
        cards = [{"scene": s.index, "visual": s.kind, "data_source": s.data.get("source")}
                 for s in self.scenes if s.kind != "chart"]
        data.append({"asset": "editor-cards", "file": str(self.p.out.relative_to(self.p.root)),
                     "source": "generated", "license": "own work", "credit_required": False,
                     "scenes": cards})
        data.append({"asset": "editor-sfx", "file": None, "source": "generated",
                     "type": "sound effects", "license": "own work (synthesized: sine-sweep hits, filtered-noise whooshes)",
                     "credit_required": False, "events": getattr(self, "sfx_events", [])})
        self.p.sources.parent.mkdir(parents=True, exist_ok=True)
        self.p.sources.write_text(json.dumps(data, indent=2) + "\n")


# ------------------------------------------------------------------ job record

def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def update_job(path: Path, **kw) -> None:
    if not path.exists():
        return
    job = json.loads(path.read_text())
    log = kw.pop("log", None)
    checks = kw.pop("checks", None)
    outputs = kw.pop("outputs", None)
    job.update(kw)
    if log:
        job.setdefault("logs", []).append({"time": now_iso(), "stage": "edit", "message": log})
    if checks is not None:
        job["checks"] = [c for c in job.get("checks", []) if c.get("stage") != "edit"] + checks
    if outputs:
        job.setdefault("outputs", {}).update(outputs)
    job.setdefault("timestamps", {})[f"edit_{job.get('status')}"] = now_iso()
    path.write_text(json.dumps(job, indent=2) + "\n")


# ------------------------------------------------------------------------- cli

def ensure_music(paths: "JobPaths", format_id: str | None) -> Path:
    """Music is part of every production video (Mitch, 2026-12-16). Use the track already logged for
    this job (assets/<id>/music.wav plus its sources.json entry); otherwise pick one with
    pipeline/music.py (incompetech CC BY, then Openverse CC0/CC BY, then our own generated bed,
    so it never fails for lack of a host). The format's music_mood chooses the style."""
    wav = paths.assets / "music.wav"
    if wav.exists() and find_music_entry(load_sources(paths.sources), wav, paths.root):
        return wav
    import music
    print("No music logged for this job: running pipeline/music.py")
    plan = music.job_music_plan(paths.job_id, format_id)
    seconds = float(json.loads(paths.narration.read_text())["duration"])
    mood = plan["mood"] or "neutral"
    music.pick_and_save(mood, seconds, paths.assets, "auto", salt=paths.job_id, exclude_job=paths.job_id,
                        bpm=plan["bpm"], tech=plan["tech"], kind=plan.get("kind"))
    return wav


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--job", required=True, help="job id, for example job-0001")
    p.add_argument("--music", type=Path, help="optional music file, already logged in assets/<id>/sources.json; "
                                              "ducked under the voice")
    p.add_argument("--no-music", action="store_true",
                   help="render without a music bed (tests only; production always has music)")
    p.add_argument("--format", dest="format_id", help="format id/number/name from templates/formats.json "
                                                      "(default: the script's or topic.json's \"format\")")
    p.add_argument("--edit-style", dest="edit_style", help="edit style id from templates/edit-styles.json "
                                                          "(default: the format's \"edit_style\")")
    p.add_argument("--captions", choices=["pil", "libass"], default="libass",
                   help="libass (default): the same captions as an ASS file burned in by FFmpeg "
                        "(smoother outline, soft shadow, eased pop). pil: captions drawn by the editor (fallback)")
    p.add_argument("--demo", action="store_true", help="made-up chart prices and a SAMPLE DATA label on every frame")
    p.add_argument("--out", type=Path, help="default: output/<id>.mp4")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--sheet", action="store_true", help="also save output/<id>.frames.png (one frame per scene)")
    p.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    return p.parse_args(argv)


def main(argv=None, today: dt.date | None = None) -> int:
    a = parse_args(argv)
    paths = JobPaths(a.root, a.job)
    out = a.out or paths.out
    if paths.job.exists():
        status = json.loads(paths.job.read_text()).get("status")
        if status == "approved":
            print("Error: this job is approved; the editor never changes an approved video.", file=sys.stderr)
            return 2
    update_job(paths.job, stage="edit", status="running", log="editor started")
    try:
        if not paths.script.exists():
            raise EditError(f"no script at {paths.script}")
        if not paths.narration.exists():
            import narrate
            print("No narration yet: running pipeline/narrate.py")
            narrate.narrate(paths.script, paths.assets, narrate.Settings())
        music_entry = None
        if not a.music and not a.no_music:
            a.music = ensure_music(paths, a.format_id)
        if a.music:
            if not a.music.exists():
                raise EditError(f"music file not found: {a.music}")
            music_entry = find_music_entry(load_sources(paths.sources), a.music, paths.root)
            if not music_entry or not music_entry.get("license"):
                raise EditError("log the music file (source, license) in assets/<id>/sources.json before using it")
        brand = json.loads(BRAND_PATH.read_text())
        ed = Editor(paths, brand, demo=a.demo, music=a.music, fps=a.fps, today=today, format_id=a.format_id,
                    edit_style=a.edit_style, caption_mode=a.captions)
        ed.plan()
        ed.check()
        ed.render(out, music_entry)
        if a.sheet:
            ed.contact_sheet(out.with_suffix(".frames.png"))
        ed.log_sources()
        record = {"video": str(out), "duration": round(ed.duration, 3), "format": ed.format, "format_found": ed.format_entry is not None,
                  "edit_style": ed.style.get("id"), "sound_effects": getattr(ed, "sfx_events", []),
                  "demo": a.demo, "music": str(a.music) if a.music else None,
                  "count_windows": ed.count_windows(),
                  "scenes": [{"scene": s.index, "visual": s.kind, "start": round(s.start, 3), "end": round(s.end, 3),
                              "overlay": s.overlay is not None, "media": (s.media or {}).get("file"),
                              "media_role": s.media_role} for s in ed.scenes],
                  "captions": [{"text": " ".join(display(t.text) for t in g.tokens), "start": round(g.start, 3),
                                "end": round(g.end, 3)} for g in ed.captions.groups],
                  "checks": ed.checks, "warnings": ed.warnings}
        out.with_suffix(".edit.json").write_text(json.dumps(record, indent=2) + "\n")
    except (EditError, pc.DataFetchError, pc.StoryError, RuntimeError, OSError, ValueError) as e:
        update_job(paths.job, stage="edit", status="failed", log=f"editor failed: {e}")
        print(f"Error: {e}\nNo video was created.", file=sys.stderr)
        return 1
    rel = out.relative_to(paths.root) if out.is_relative_to(paths.root) else out
    update_job(paths.job, stage="edit", status="done", checks=ed.checks, outputs={"video": str(rel), "animations": getattr(ed, "anim_kinds", [])},
               log=f"rendered {rel} ({ed.duration:.1f} s)" + (f"; warnings: {'; '.join(ed.warnings)}" if ed.warnings else ""))
    for c in ed.checks:
        print(f"[{c['result']}] {c['name']}: {c['detail']}")
    for w in ed.warnings:
        print(f"[warn] {w}")
    print(f"Wrote {out} ({ed.duration:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
