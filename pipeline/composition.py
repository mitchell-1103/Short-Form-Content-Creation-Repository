"""Where the vertical stack of visuals sits on the screen (Mitch, 2026-12-15).

Everything that lines up vertically (title, number, card text, chart, photo,
headline cutout, captions) is centered on one vertical axis. The axis is shifted
left of the true center by templates/brand.json composition.center_shift_left_percent
(0.5 percent of the width since 2026-12-16, was 3) because viewers' thumbs and YouTube's like,
comment and share buttons sit on the right. The real safe zone in brand.json
is not changed; the column is always inside it.
"""
from __future__ import annotations

import copy
import math

DEFAULT_SHIFT_PERCENT = 0.5
MAX_SHIFT_PERCENT = 4.0  # more than this stops looking centered


def shift_percent(brand: dict) -> float:
    v = float((brand.get("composition") or {}).get("center_shift_left_percent", DEFAULT_SHIFT_PERCENT))
    return min(max(v, 0.0), MAX_SHIFT_PERCENT)


def column(brand: dict) -> tuple[float, float, float]:
    """(center x, left, right) in px of the centered column, inside the safe zone."""
    W = brand["frame"]["width"]
    sz = brand["safe_zone"]
    safe_l = math.ceil(W * sz["left_percent"] / 100)
    safe_r = math.floor(W * (1 - sz["right_percent"] / 100))
    cx = W / 2 - W * shift_percent(brand) / 100
    half = math.floor(min(cx - safe_l, safe_r - cx))
    return cx, cx - half, cx + half


def centered_brand(brand: dict) -> dict:
    """A copy of the brand whose safe zone is the centered column, for tools
    (chart, headline cutout) that draw inside brand["safe_zone"]."""
    W = brand["frame"]["width"]
    _, left, right = column(brand)
    out = copy.deepcopy(brand)
    out["safe_zone"]["left_percent"] = 100 * left / W
    out["safe_zone"]["right_percent"] = 100 * (W - right) / W
    return out
