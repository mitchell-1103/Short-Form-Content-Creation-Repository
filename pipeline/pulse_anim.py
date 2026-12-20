"""Animated price-line spotlight (Mitch, 2026-12-18): fills the empty stretch of a card scene with the real
price line drawing itself, a glowing head, a soft glow under big moves (red on a drop, green on a rise), a
slow zoom into the last stretch and a pulsing ring on the final point. No text and no numbers (so the
voice-and-screen number check has nothing to compare), only the shape of the real closes. Drawn with PIL, so
it is fast (about 60 small frames) and needs no browser.

    from pulse_anim import render_frames
    frames = render_frames(closes, w, h, seconds, up=True, big=True)   # list of RGBA frames
"""
from __future__ import annotations

import math

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

FPS = 20
UP, DOWN, NEUTRAL = (95, 224, 180), (255, 123, 123), (255, 216, 77)


FILL_TOP, FILL_BOTTOM = 70, 38  # alpha of the area under the line: soft, never 0 (always coloured to the bottom)


def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def _points(closes: list[float], w: int, h: int, pad: int) -> list[tuple[float, float]]:
    lo, hi = min(closes), max(closes)
    span = (hi - lo) or 1.0
    n = len(closes) - 1 or 1
    return [(pad + (w - 2 * pad) * i / n, pad + (h - 2 * pad) * (1 - (c - lo) / span)) for i, c in enumerate(closes)]


def render_frames(closes: list[float], w: int, h: int, seconds: float, up: bool | None = None,
                  big: bool = False, fps: int = FPS) -> list[Image.Image]:
    closes = [float(c) for c in closes][-90:]
    if len(closes) < 3:
        raise ValueError("not enough closes for the price line")
    col = NEUTRAL if up is None else (UP if up else DOWN)
    pad = 40
    pts = _points(closes, w, h, pad)
    n = max(8, int(seconds * fps))
    frames = []
    for k in range(n):
        t = k / max(1, n - 1)
        ts = k / fps
        # Fast (Mitch, 2026-12-19: the first version was too slow): the line is drawn in about a second whatever the
        # scene length, then the camera pushes in on the head while it glows and pulses.
        draw_t = _ease(ts / min(1.0, 0.5 * seconds))
        head = draw_t * (len(pts) - 1)
        i = int(head)
        seg = pts[: i + 1]
        if i < len(pts) - 1:
            f = head - i
            seg = seg + [(pts[i][0] + (pts[i + 1][0] - pts[i][0]) * f, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * f)]
        if len(seg) < 2:
            seg = [pts[0], pts[1]]
        # slow zoom toward the head as the line finishes: crop a window that tightens around the last stretch
        z = _ease((ts - 0.3) / max(0.6, seconds - 0.3)) * (0.55 if big else 0.4)
        base = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(base)
        d.rounded_rectangle((0, 0, w - 1, h - 1), 34, fill=(15, 19, 40, 255), outline=(255, 255, 255, 40), width=3)
        for gy in range(1, 5):
            d.line((pad, h * gy / 5, w - pad, h * gy / 5), fill=(255, 255, 255, 18), width=2)
        # area under the line
        # Mitch, 2026-12-20 (permanent): the colour under the line runs ALL the way to the bottom of the panel and
        # out to its sides, softening but never stopping (the old polygon ended `pad` above the bottom: a dark band).
        edge = [(0, seg[0][1])] + seg + ([(w, seg[-1][1])] if draw_t >= 1 else [])
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon(edge + [(edge[-1][0], h), (0, h)], fill=255)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), 34, outline=0, width=1)
        grad = Image.new("RGBA", (w, h), col + (0,))
        grad.putalpha(Image.linear_gradient("L").rotate(180).resize((w, h)).point(lambda v: FILL_BOTTOM + (FILL_TOP - FILL_BOTTOM) * v // 255))
        area = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        area.paste(grad, (0, 0), mask)
        corner = Image.new("L", (w, h), 0)
        ImageDraw.Draw(corner).rounded_rectangle((0, 0, w - 1, h - 1), 34, fill=255)
        area.putalpha(Image.composite(area.getchannel("A"), Image.new("L", (w, h), 0), corner))
        base.alpha_composite(area)
        glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.line(seg, fill=col + ((255 if big else 190),), width=26 if big else 16, joint="curve")
        glow = glow.filter(ImageFilter.GaussianBlur(14 if big else 9))
        base.alpha_composite(glow)
        d = ImageDraw.Draw(base)
        d.line(seg, fill=col + (255,), width=9, joint="curve")
        hx, hy = seg[-1]
        pulse = 0.5 + 0.5 * math.sin(2 * math.pi * 1.6 * t * seconds)
        r = 13
        ring = r + 10 + 22 * pulse if draw_t >= 1 else r + 8
        d.ellipse((hx - ring, hy - ring, hx + ring, hy + ring), outline=col + (150,), width=4)
        d.ellipse((hx - r, hy - r, hx + r, hy + r), fill=(255, 255, 255, 255), outline=col + (255,), width=5)
        if z > 0.001:
            cw, ch = w * (1 - z), h * (1 - z)
            x0 = min(max(0, hx - cw * 0.65), w - cw)
            y0 = min(max(0, hy - ch * 0.5), h - ch)
            base = base.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((w, h), Image.BILINEAR)
        # soft fade-in of the whole panel at the start
        a = _ease(t / 0.08)
        if a < 1:
            alpha = base.getchannel("A").point(lambda v, a=a: int(v * a))
            base.putalpha(alpha)
        frames.append(base)
    return frames
