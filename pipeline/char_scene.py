"""Character scenes (Mitch, 2026-12-20, permanent): a code-drawn analyst walks up to a board and explains it.
Two looks, FLAT VECTOR (goes first) and GLOW SKETCH (when flat already ran in the video) (templates/char_styles/styles/*.json), and two
props, a price CHART and the ANALYST board (% of analysts and the five-step scale). Free: PIL only, no GPU, no new site.

Kinds: char_chart_flat, char_chart_glow, char_analyst_flat, char_analyst_glow (anim_library uses them as scenes).
Niche words and numbers live in templates/char_styles/niches/<niche>.json, so another channel copies that one file.

Rules built in (Mitch, 2026-12-20):
- Natural movement: feet planted (no sliding), two-bone leg/arm IK, eased start and stop, settle, breathing, blinking.
- The camera push-in on the board NEVER cuts text: the zoom window is fitted to the board first, then every text box is
  checked against it (`check_text_inside`, raises ClippedTextError); all text sits inside the board.
- The number on screen is the number the voice says: the analyst counter lands on the percent at `reach`, the chart shows
  its final price from frame 1.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

REPO = Path(__file__).resolve().parent.parent
CFG = REPO / "templates" / "char_styles"
FPS = 30
OUT = (1200, 800)            # same page size as anim_library (the editor crops the bottom 7 percent source strip)
SCALE = 0.9                  # design units -> output pixels
DW, DH = OUT[0] / SCALE, OUT[1] / SCALE
KINDS = ("char_chart_flat", "char_chart_glow", "char_analyst_flat", "char_analyst_glow")
STYLE_OF = {"flat": "flat_vector", "glow": "glow_sketch"}
ZOOM_MAX = 1.45
ZOOM_MARGIN = 26             # design px kept free around the board inside the zoom window
FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

GY = 800.0                   # ground line (design units)
X0, X1, G_END = 250.0, 376.0, 1.5
STEP = (X1 - X0) / G_END
BOARD = (560.0, 115.0, 1170.0, 690.0)


MIN_GAP = 8.0                # design px: elements may sit close, never touch (Mitch, 2026-12-25, permanent)


class OverlapError(RuntimeError):
    """Two elements of a scene touch or overlap (Mitch, 2026-12-25): the render fails instead of shipping it."""


class FigureCutError(RuntimeError):
    """The walking character would be cut off by the camera window."""


class ClippedTextError(RuntimeError):
    pass


def parse_kind(kind: str) -> tuple[str, str]:
    """('chart'|'analyst', 'flat_vector'|'glow_sketch')"""
    _, prop, look = kind.split("_")
    return prop, STYLE_OF[look]


def load_json(p: Path) -> dict:
    return json.loads(p.read_text())


# --------------------------------------------------------------------------- motion
def ease(t: float) -> float:
    t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)


def smoother(t: float) -> float:
    t = max(0.0, min(1.0, t)); return t * t * t * (t * (6 * t - 15) + 10)


def spring(u: float, w: float = 14.0, z: float = 0.55) -> float:
    if u <= 0: return 0.0
    wd = w * math.sqrt(1 - z * z)
    return 1 - math.exp(-z * w * u) * (math.cos(wd * u) + z * w / wd * math.sin(wd * u))


def ik(a, b, l1, l2, pick):
    dx, dy = b[0] - a[0], b[1] - a[1]
    dist = max(1e-6, math.hypot(dx, dy)); d = min(dist, l1 + l2 - 1e-3); base = math.atan2(dy, dx)
    A = math.acos(max(-1, min(1, (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d))))
    c = [(a[0] + l1 * math.cos(base + sg * A), a[1] + l1 * math.sin(base + sg * A)) for sg in (-1, 1)]
    return max(c, key=pick)


class Timeline:
    """When things happen in the scene (seconds). Built from the scene length and the second the voice says the number."""
    def __init__(self, total: float, reach: float, prop: str):
        self.total = total
        self.walk = 1.1
        self.point = self.walk + 0.1
        self.draw_at = self.point + 0.35
        self.draw_len = max(0.8, total - self.draw_at - 0.2)
        self.reach = reach
        self.zoom_at = self.point + 0.15
        self.zoom_in = 0.7
        self.walk_end = self.walk


def pose(t: float, tl: Timeline, target: tuple[float, float]) -> dict:
    L1, L2 = 178.0, 172.0
    u = t / tl.walk
    g = G_END * smoother(u); hx = X0 + (X1 - X0) * smoother(u)
    dt = 1 / 60
    sp = (smoother((t + dt) / tl.walk) - smoother((t - dt) / tl.walk)) / (2 * dt) * (X1 - X0) / tl.walk
    spn = min(1.0, abs(sp) / ((X1 - X0) / tl.walk * 1.875))
    tw = max(0.0, t - tl.walk_end)
    breathe = math.sin(2 * math.pi * t / 3.4)
    sway = math.sin(math.pi * g)
    hip_y = GY - 343 - 9 * spn * math.cos(2 * math.pi * (g - 0.5)) - 1.5 * breathe * (1 - spn)
    hip = (hx + 7 * sway * spn, hip_y)

    def settle(lag, amp):
        v = max(0.0, tw - lag); return amp * math.exp(-3.6 * v) * math.sin(10 * v)

    def foot_at(gv, off):
        gf = gv + off; k = math.floor(gf / 2); c = gf / 2 - k
        Pk = X0 + STEP * (0.5 - off + 2 * k)
        if c < 0.5: return (Pk, GY), False
        sw = (c - 0.5) / 0.5; e = (1 - math.cos(math.pi * sw)) / 2
        return (Pk + 2 * STEP * e, GY - 40 * math.sin(math.pi * sw)), True

    feet = []
    for off in (0, 1):
        (x, y), swinging_at_end = foot_at(G_END, off)
        if t < tl.walk_end:
            (x, y), _ = foot_at(g, off)
        elif swinging_at_end:                      # the foot still in the air finishes by planting beside the other one
            q = smoother(tw / 0.45)
            x = x + ((X1 - 48) - x) * q; y = y + (GY - y) * q
        feet.append((x, y))
    legs = [(ik(hip, f, L1, L2, lambda p: p[0] - hip[0]), f) for f in feet]
    lean = 7 * spn + settle(0, 8)
    sh = (hip[0] + lean, hip_y - 232 - 2.2 * breathe)
    pt = ease((t - tl.point + 0.5) / 0.6)
    head = (sh[0] + 10 + settle(0.09, 9) + 6 * pt, sh[1] - 78 + 1.2 * breathe + 0.8 * math.sin(1.3 * t))
    head = (head[0], head[1] + 2.5 * math.sin(2 * math.pi * (t - tl.point) / 2.2) * ease((t - tl.point - 0.8) / 0.4))
    blink = (t % 3.1) < 0.14 or (t % 4.7) < 0.13
    arm_len = (112.0, 116.0)
    pick_arm = lambda p: p[1] + 0.55 * (p[0] - sh[0])

    def hand_walk(foot, extra):
        a = -(foot[0] - hip[0]) / 335.0 * 0.95 + 0.06 * math.sin(1.1 * t + extra) * (1 - spn)
        r = arm_len[0] + arm_len[1] - 8
        return (sh[0] + math.sin(a + 0.12) * r, sh[1] + math.cos(a + 0.12) * r)

    far = hand_walk(feet[0], 1.7)
    arm_far = (ik(sh, far, *arm_len, pick_arm), far)
    rest = hand_walk(feet[1], 0.3)
    tt = t - tl.point
    ant = -0.20 * math.sin(math.pi * max(0.0, min(1.0, (tt + 0.28) / 0.28))) if -0.28 < tt < 0 else 0.0
    k = spring(tt) if tt > 0 else 0.0
    tgt = (target[0] + 4 * math.sin(2 * math.pi * tt / 1.9) * ease(tt - 0.5), target[1] - 9 * math.sin(2 * math.pi * tt / 2.3) * ease(tt - 0.7))
    arc = -55 * math.sin(math.pi * min(1, max(0, k)))
    hand = (rest[0] + (tgt[0] - rest[0]) * k + ant * 60, rest[1] + (tgt[1] - rest[1]) * k + arc - ant * 40)
    arm_near = (ik(sh, hand, *arm_len, pick_arm), hand)
    return dict(hip=hip, sh=sh, head=head, legs=legs, arms=[arm_far, arm_near], blink=blink)


# --------------------------------------------------------------------------- drawing helpers
class Canvas:
    def __init__(self, style: dict, fonts: dict | None):
        self.st = style; self.pal = style["palette"]
        self.ss = float(style.get("supersample", 2.0)); self.S = self.ss * SCALE
        self.px = (round(OUT[0] * self.ss), round(OUT[1] * self.ss))
        self.fonts = fonts or {}
        self.texts: list[tuple[float, float, float, float, str]] = []   # design-unit boxes of every text drawn this frame
        self.boxes: list[tuple[tuple[float, float, float, float], str, str]] = []   # (box, label, group) of every element, for the touch check
        self._fc: dict = {}
        self.text_to = None

    def font(self, size: float):
        key = round(size * self.S)
        if key not in self._fc:
            p = self.fonts.get("head") or FALLBACK_FONT
            try: self._fc[key] = ImageFont.truetype(str(p), key)
            except Exception: self._fc[key] = ImageFont.truetype(FALLBACK_FONT, key)
        return self._fc[key]

    def pts(self, ps): return [(x * self.S, y * self.S) for x, y in ps]

    def measure(self, txt: str, size: float) -> float:
        f = self.font(size); b = ImageDraw.Draw(Image.new("RGB", (4, 4))).textbbox((0, 0), txt, font=f)
        return (b[2] - b[0]) / self.S

    def rect(self, box, label, group):
        self.boxes.append((tuple(box), label, group))

    def text(self, d, txt, cx, cy, size, fill, max_w=None, group=None):
        """Centered text; shrinks to max_w (design units) so it never leaves its board. Records the box."""
        d = self.text_to or d
        lines = txt.split("\n"); f = self.font(size)
        while max_w and size > 10 and max(d.textbbox((0, 0), ln, font=f)[2] - d.textbbox((0, 0), ln, font=f)[0] for ln in lines) / self.S > max_w:
            size -= 2; f = self.font(size)
        lh = size * 1.12; y = cy - lh * (len(lines) - 1) / 2
        group = group or f"t{len(self.boxes)}"
        for ln in lines:
            b = d.textbbox((0, 0), ln, font=f)
            w, h = (b[2] - b[0]) / self.S, (b[3] - b[1]) / self.S
            d.text((cx * self.S - (b[0] + b[2]) / 2, y * self.S - (b[1] + b[3]) / 2), ln, font=f, fill=fill)
            self.texts.append((cx - w / 2, y - h / 2, cx + w / 2, y + h / 2, ln))
            self.boxes.append(((cx - w / 2, y - h / 2, cx + w / 2, y + h / 2), ln, group))
            y += lh


def hexrgb(c):
    return tuple(c) if isinstance(c, (list, tuple)) else tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def sample_series(closes: list[float], n: int) -> list[float]:
    if len(closes) <= n: return [float(c) for c in closes]
    return [float(closes[round(i * (len(closes) - 1) / (n - 1))]) for i in range(n)]


def plot_points(series, box, progress):
    x0, y0, x1, y1 = box; n = len(series); mn, mx = min(series), max(series); rng = (mx - mn) or 1.0
    pts = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * (series[i] - mn) / rng) for i in range(n)]
    tot = progress * (n - 1); out = []
    for i in range(n):
        if i <= tot: out.append(pts[i])
        elif i - 1 < tot:
            f = tot - (i - 1); a, b = pts[i - 1], pts[i]; out.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
    return out


# --------------------------------------------------------------------------- props (drawn the same way in both looks)
class Board:
    """What the board shows at time t: a list of primitives the two looks paint in their own way."""
    def __init__(self, prop: str, data: dict, niche: dict, tl: Timeline, mirror: bool = False):
        self.prop, self.data, self.tl, self.mirror = prop, data, tl, mirror
        bx0, by0, bx1, by1 = BOARD
        if mirror: bx0, bx1 = DW - BOARD[2], DW - BOARD[0]     # the board moves to the other side; what is on it is never flipped
        self.box = (bx0, by0, bx1, by1); self.cx = (bx0 + bx1) / 2
        if prop == "chart":
            self.series = sample_series(data["closes"], int(niche["props"]["chart"].get("max_points", 24)))
            self.up = self.series[-1] >= self.series[0]
            self.plot = (bx0 + 36, by0 + 190, bx1 - 36, by1 - 60)
        else:
            self.rows = data["rows"]

    def target(self) -> tuple[float, float]:
        bx0, by0, bx1, by1 = BOARD            # the pose is computed unmirrored; a mirrored scene flips the figure layer afterwards
        return (bx0 + 8, by0 + 0.40 * (by1 - by0))


def draw_board(cv: Canvas, d, board: Board, t: float, glow_line=None):
    """Paint the board contents with the canvas look. glow_line(points,color,width) is used by the glow look."""
    bx0, by0, bx1, by1 = board.box; pal = cv.pal; tl = board.tl
    glow = glow_line is not None
    ink = hexrgb(pal["ink"]); muted = hexrgb(pal["muted"])
    line = (lambda ps, col, w: glow_line(ps, col, w)) if glow else (lambda ps, col, w: d.line(cv.pts(ps), fill=col, width=round(w * cv.S), joint="curve"))
    if board.prop == "chart":
        up = board.up; col = hexrgb(pal["up"] if up else pal["down"])
        chip = board.data.get("chip"); inner = bx1 - bx0 - 72; gap = 30.0
        size = 78.0; cw = 0.0
        if chip:
            cw = max(150.0, cv.measure(chip, 40) + 56)
        while size > 40 and cv.measure(board.data["price_text"], size) + (gap + cw if chip else 0) > inner: size -= 2
        pw = cv.measure(board.data["price_text"], size); total = pw + (gap + cw if chip else 0); left = board.cx - total / 2
        cv.text(d, board.data["price_text"], left + pw / 2, by0 + 72, size, ink, group="price")
        if chip:
            ccx = left + pw + gap + cw / 2
            box = (ccx - cw / 2, by0 + 38, ccx + cw / 2, by0 + 106)
            cv.rect(box, "chip", "chip")
            if not glow:
                d.rounded_rectangle([box[0] * cv.S, box[1] * cv.S, box[2] * cv.S, box[3] * cv.S], 34 * cv.S,
                                    fill=hexrgb(pal["chip_up_bg" if up else "chip_down_bg"]))
            cv.text(d, chip, ccx, by0 + 72, 40, col, max_w=cw - 24, group="chip")
        px0, py0, px1, py1 = board.plot
        cv.rect((px0 - 12, py0 - 12, px1 + 12, py1 + 12), "chart", "plot")
        for k in (0.25, 0.55, 0.85):
            gy_ = py0 + (py1 - py0) * k
            line([(px0, gy_), (px1, gy_)], hexrgb(pal["grid"]), 3)
        prog = ease((t - tl.draw_at) / tl.draw_len)
        pts = plot_points(board.series, board.plot, prog)
        if len(pts) > 1:
            line(pts, col, 11)
            if not glow:
                for q in (pts[0], pts[-1]):
                    d.ellipse([(q[0] - 9) * cv.S, (q[1] - 9) * cv.S, (q[0] + 9) * cv.S, (q[1] + 9) * cv.S], fill=col)
    else:
        data = board.data; pct = data["pct"]
        shown = round(pct * ease(t / max(0.2, data["reach"])))
        cv.text(d, f"{shown}%", board.cx - 100, by0 + 92, 140, ink, max_w=260)
        cv.text(d, data["line1"], board.cx, by0 + 190, 34, muted, max_w=bx1 - bx0 - 50)
        pill = data["step"]
        cv.rect((bx1 - 36 - 150, by0 + 52, bx1 - 36, by0 + 122), "pill", "pill")
        if not glow:
            pw = 150
            d.rounded_rectangle([(bx1 - 36 - pw) * cv.S, (by0 + 52) * cv.S, (bx1 - 36) * cv.S, (by0 + 122) * cv.S], 35 * cv.S, fill=hexrgb(pal["pill_bg"]))
        cv.text(d, f"a {pill}", bx1 - 36 - 75, by0 + 87, 38, hexrgb(pal["pill_fg"]) if not glow else hexrgb(pal["pill"]), max_w=130, group="pill")
        labels = data["labels"]; n = len(board.rows)
        left, right, base = bx0 + 40, bx1 - 40, by1 - 88; slot = (right - left) / n; maxh = 190.0
        grow = ease((t - 0.1) / max(0.3, data["reach"]))
        for i, (lab, p_, hi) in enumerate(board.rows):
            cx = left + slot * (i + 0.5); h = max(6.0, maxh * (p_ / 100.0) * 2.0 * grow) if p_ else 6.0
            h = min(h, maxh)
            col = hexrgb(pal["bar_hi"] if hi else pal["bar"])
            cv.rect((cx - 30, base - h, cx + 30, base), "bar", f"bar{i}")
            if glow:
                line([(cx - 28, base - h / 2), (cx - 28, base - h / 2)], col, 1)
                line([(cx, base), (cx, base - h)], col, 46)
            else:
                d.rounded_rectangle([(cx - 30) * cv.S, (base - h) * cv.S, (cx + 30) * cv.S, base * cv.S], 10 * cv.S, fill=col)
            cv.text(d, f"{round(p_ * grow)}%" if grow < 1 else f"{p_}%", cx, base - h - 22, 28, ink if hi else muted, max_w=slot - 8)
            cv.text(d, labels[i], cx, base + 36, 22, ink if hi else muted, max_w=slot - 6)


def draw_figure(cv: Canvas, d, p: dict, glow_line=None):
    pal = cv.pal; S = cv.S
    if glow_line is not None:
        white = hexrgb(pal["figure"])
        for (k, f) in p["legs"]: glow_line([p["hip"], k, f, (f[0] + 55, f[1] + 4)], white, 8)
        glow_line([p["hip"], p["sh"]], white, 8)
        for (e, h) in p["arms"]: glow_line([p["sh"], e, h], white, 8)
        hx, hy = p["head"]
        d.ellipse([(hx - 58) * S, (hy - 58) * S, (hx + 58) * S, (hy + 58) * S], outline=white, width=round(8 * S))
        if p["blink"]: d.line([(hx + 22) * S, hy * S, (hx + 38) * S, hy * S], fill=white, width=round(4 * S))
        else: d.ellipse([(hx + 24) * S, (hy - 10) * S, (hx + 36) * S, (hy + 2) * S], fill=white)
        return
    skin, shirt, pants, shoe, hair, sleeve = (hexrgb(pal[k]) for k in ("skin", "shirt", "pants", "shoe", "hair", "sleeve"))

    def limb(a, b, w, col):
        d.line(cv.pts([a, b]), fill=col, width=round(w * S))
        for q in (a, b): d.ellipse([(q[0] - w / 2) * S, (q[1] - w / 2) * S, (q[0] + w / 2) * S, (q[1] + w / 2) * S], fill=col)
    for (k, f) in (p["legs"][1], p["legs"][0]):
        limb(p["hip"], k, 56, pants); limb(k, f, 50, pants)
        d.ellipse([(f[0] - 34) * S, (f[1] - 16) * S, (f[0] + 50) * S, (f[1] + 24) * S], fill=shoe)
    far = p["arms"][0]; limb(p["sh"], far[0], 38, sleeve); limb(far[0], far[1], 34, sleeve)
    d.ellipse([(far[1][0] - 20) * S, (far[1][1] - 20) * S, (far[1][0] + 20) * S, (far[1][1] + 20) * S], fill=skin)
    sx, sy = p["sh"]; hy_ = p["hip"][1]
    d.rounded_rectangle([(min(sx, p["hip"][0]) - 62) * S, (sy - 30) * S, (max(sx, p["hip"][0]) + 70) * S, (hy_ + 50) * S], 48 * S, fill=shirt)
    d.polygon(cv.pts([(sx + 8, sy - 24), (sx + 32, sy - 24), (sx + 40, sy + 120), (sx + 20, sy + 150), (sx + 2, sy + 120)]), fill=hexrgb(pal["tie"]))
    e, h = p["arms"][1]
    limb(p["sh"], e, 38, shirt); limb(e, h, 34, shirt)
    d.ellipse([(h[0] - 21) * S, (h[1] - 21) * S, (h[0] + 21) * S, (h[1] + 21) * S], fill=skin)
    hx, hy = p["head"]
    d.rectangle([(hx - 16) * S, (hy + 40) * S, (hx + 16) * S, (hy + 72) * S], fill=skin)
    d.ellipse([(hx - 62) * S, (hy - 62) * S, (hx + 62) * S, (hy + 62) * S], fill=skin)
    d.pieslice([(hx - 66) * S, (hy - 70) * S, (hx + 62) * S, (hy + 50) * S], 170, 360, fill=hair)
    ink = hexrgb(pal["ink"])
    if p["blink"]: d.line([(hx + 20) * S, hy * S, (hx + 38) * S, hy * S], fill=ink, width=round(4 * S))
    else: d.ellipse([(hx + 22) * S, (hy - 8) * S, (hx + 36) * S, (hy + 6) * S], fill=ink)
    d.arc([(hx + 14) * S, (hy + 10) * S, (hx + 52) * S, (hy + 38) * S], 20, 150, fill=(139, 74, 58), width=round(4 * S))


VISIBLE_H = 0.93             # the editor crops the bottom 7 percent source strip off every library scene


def zoom_window(board: tuple, k_max: float = ZOOM_MAX, extra: tuple | None = None) -> tuple[float, float, float, float, float]:
    """(left, top, right, bottom, k): the largest push-in (up to k_max) whose window still holds the whole board AND the
    character (`extra`, Mitch 2026-12-25: his feet and back were cut off) with a margin. k is 1.0 when nothing zooms."""
    m = ZOOM_MARGIN
    ub = list(board)
    if extra: ub = [min(ub[0], extra[0]), min(ub[1], extra[1]), max(ub[2], extra[2]), max(ub[3], extra[3])]
    l, t, r, b = ub[0] - m, max(0.0, ub[1] - m), ub[2] + m, min(ub[3] + m, DH * VISIBLE_H)
    k = min(k_max, DW / (r - l), DH / (b - t))
    if k < DH / (DH * VISIBLE_H) + 1e-6:          # a zoomed window must also stay above the cropped strip
        return 0.0, 0.0, DW, DH, 1.0
    ww, wh = DW / k, DH / k
    cx = min(max((l + r) / 2, ww / 2), DW - ww / 2); cy = min(max((t + b) / 2, wh / 2), DH * VISIBLE_H - wh / 2)
    return cx - ww / 2, cy - wh / 2, cx + ww / 2, cy + wh / 2, k


def figure_box(p: dict) -> tuple[float, float, float, float]:
    """Design-unit box around everything the character draws in pose p (unmirrored)."""
    xs, ys = [], []
    def add(x0, y0, x1, y1): xs.extend((x0, x1)); ys.extend((y0, y1))
    hx, hy = p["head"]; add(hx - 70, hy - 72, hx + 70, hy + 74)
    sx, sy = p["sh"]; ph = p["hip"]; add(min(sx, ph[0]) - 66, sy - 32, max(sx, ph[0]) + 74, ph[1] + 52)
    for k, f in p["legs"]:
        add(k[0] - 30, k[1] - 30, k[0] + 30, k[1] + 30); add(f[0] - 36, f[1] - 18, f[0] + 60, f[1] + 26)
    for e, h in p["arms"]:
        add(e[0] - 22, e[1] - 22, e[0] + 22, e[1] + 22); add(h[0] - 24, h[1] - 24, h[0] + 24, h[1] + 24)
    return min(xs), min(ys), max(xs), max(ys)


def mirror_box(b: tuple, on: bool) -> tuple:
    return (DW - b[2], b[1], DW - b[0], b[3]) if on else tuple(b)


def inside(box, win, tol=0.5) -> bool:
    return box[0] >= win[0] - tol and box[1] >= win[1] - tol and box[2] <= win[2] + tol and box[3] <= win[3] + tol


def check_no_touch(boxes, what="scene", gap: float = MIN_GAP):
    """Mitch, 2026-12-25, permanent: elements may sit close, but never touch or overlap (a red -6.7% pill touched the price).
    `boxes` is [(box, label, group)]; boxes of one group (a pill and its own words) belong together."""
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, la, ga = boxes[i]; b, lb, gb = boxes[j]
            if ga == gb: continue
            dx = max(a[0] - b[2], b[0] - a[2]); dy = max(a[1] - b[3], b[1] - a[3])
            if max(dx, dy) < gap:
                raise OverlapError(f"{what}: '{la}' and '{lb}' touch or overlap (gap {max(dx, dy):.1f}px, needs {gap:.0f})")


def check_text_inside(texts, window, what="scene"):
    """Mitch, 2026-12-20, permanent: a zoom must never cut text. Every text box has to lie inside the zoom window."""
    l, t, r, b, _ = window
    bad = [s for (x0, y0, x1, y1, s) in texts if x0 < l - 0.5 or y0 < t - 0.5 or x1 > r + 0.5 or y1 > b + 0.5]
    if bad:
        raise ClippedTextError(f"{what}: the zoom would cut off text: {', '.join(bad[:4])}")


# --------------------------------------------------------------------------- scene
def camera(win, tl: Timeline, t: float) -> tuple[float, float, float, float, float]:
    """The crop window (left, top, right, bottom, k) the camera shows at time t: full frame, then eased push-in to `win`."""
    k = 1 + (win[4] - 1) * smoother((t - tl.zoom_at) / tl.zoom_in)
    if k <= 1.0001: return 0.0, 0.0, DW, DH, 1.0
    ww, wh = DW / k, DH / k; f = (k - 1) / max(1e-6, win[4] - 1)
    cx = (1 - f) * (DW / 2) + f * ((win[0] + win[2]) / 2); cy = (1 - f) * (DH / 2) + f * ((win[1] + win[3]) / 2)
    cx = min(max(cx, ww / 2), DW - ww / 2); cy = min(max(cy, wh / 2), DH - wh / 2)
    return cx - ww / 2, cy - wh / 2, cx + ww / 2, cy + wh / 2, k


def render_frames(kind: str, data: dict, total_s: float, fonts: dict | None = None, fps: int = FPS, niche: str = "stocks") -> list[Image.Image]:
    prop, style_id = parse_kind(kind)
    st = load_json(CFG / "styles" / f"{style_id}.json"); nc = load_json(CFG / "niches" / f"{niche}.json")
    mirror = bool(st.get("mirror", False))
    reach = float(data.get("reach", 1.4))
    tl = Timeline(total_s, reach, prop)
    board = Board(prop, data, nc, tl, mirror)
    n = max(2, int(round(total_s * fps)))
    tgt = board.target()
    # the camera window holds the board and the character wherever he stands after the walk
    stand = [figure_box(pose(max(tl.zoom_at, i / fps), tl, tgt)) for i in range(0, n, 2)] + [figure_box(pose(total_s, tl, tgt))]
    fb = (min(b[0] for b in stand), min(b[1] for b in stand), max(b[2] for b in stand), max(b[3] for b in stand))
    win = zoom_window(board.box, extra=mirror_box(fb, mirror))
    frames: list[Image.Image] = []
    for i in range(n):
        t = i / fps
        cv = Canvas(st, fonts)
        im = draw_frame(cv, board, t, tl)
        cam = camera(win, tl, t)
        check_text_inside(cv.texts, cam, kind)         # no text is cut by the camera, at any moment
        check_no_touch(cv.boxes, f"{kind} at {t:.2f}s")      # no two elements touch or overlap
        fig = mirror_box(figure_box(pose(t, tl, tgt)), mirror)
        if not inside(fig, (cam[0], cam[1], cam[2], min(cam[3], DH * VISIBLE_H))):
            raise FigureCutError(f"{kind} at {t:.2f}s: the character would be cut off by the camera")
        if cam[4] > 1.0001:
            s = cv.S
            im = im.crop((round(cam[0] * s), round(cam[1] * s), round(cam[2] * s), round(cam[3] * s)))
        im = im.resize(OUT, Image.LANCZOS).convert("RGBA")
        mask = Image.new("L", OUT, 0); ImageDraw.Draw(mask).rounded_rectangle([0, 0, OUT[0] - 1, OUT[1] - 1], 36, fill=255)
        im.putalpha(mask)
        frames.append(im)
    return frames


def draw_frame(cv: Canvas, board: Board, t: float, tl: Timeline) -> Image.Image:
    pal, S = cv.pal, cv.S
    tgt = board.target()
    p = pose(t, tl, tgt)
    size = (cv.px[0], cv.px[1])
    glow = cv.st["kind"] == "glow"; mir = board.mirror
    fx = (lambda x: DW - x) if mir else (lambda x: x)            # figure x (unmirrored pose) -> scene x
    bx0, by0, bx1, by1 = board.box
    hipx = fx(p["hip"][0])
    if not glow:
        im = Image.new("RGB", size, hexrgb(pal["bg"])); d = ImageDraw.Draw(im)
        d.rectangle([0, GY * S, size[0], size[1]], fill=hexrgb(pal["floor"]))
        d.ellipse([(DW * 0.70 * S if not mir else 0), 40 * S, (DW * 1.12 * S if not mir else DW * 0.30 * S), 330 * S], fill=hexrgb(pal["blob"]))
        d.ellipse([(hipx - 150) * S, (GY - 12) * S, (hipx + 160) * S, (GY + 24) * S], fill=hexrgb(pal["shadow"]))
        d.rounded_rectangle([(bx0 + 8) * S, (by0 + 10) * S, (bx1 + 8) * S, (by1 + 10) * S], 26 * S, fill=hexrgb(pal["board_edge"]))
        d.rounded_rectangle([bx0 * S, by0 * S, bx1 * S, by1 * S], 26 * S, fill=hexrgb(pal["board"]))
        for lx in (bx0 + 70, bx1 - 82): d.rectangle([lx * S, by1 * S, (lx + 12) * S, GY * S], fill=hexrgb(pal["board_leg"]))
        draw_board(cv, d, board, t)
        if mir:
            layer = Image.new("RGBA", size, (0, 0, 0, 0)); draw_figure(cv, ImageDraw.Draw(layer), p)
            im.paste(ImageOps.mirror(layer), (0, 0), ImageOps.mirror(layer))
        else:
            draw_figure(cv, d, p)
        cv.text(d, board.data.get("source", ""), DW / 2, DH - 30, 22, hexrgb(pal["muted"]))
        cv.texts = [x for x in cv.texts if x[4] != board.data.get("source", "")]   # the source strip is cropped away by the editor
        cv.boxes = [x for x in cv.boxes if x[1] != board.data.get("source", "")]
        return im
    base = Image.new("RGB", size, hexrgb(pal["bg"]))
    cx = hipx
    spot = Image.new("L", size, 0); sd = ImageDraw.Draw(spot)
    sd.polygon(cv.pts([(cx - 40, 60), (cx + 40, 60), (cx + 300, GY), (cx - 300, GY)]), fill=60)
    sd.ellipse([(cx - 300) * S, (GY - 25) * S, (cx + 300) * S, (GY + 30) * S], fill=90)
    spot = spot.filter(ImageFilter.GaussianBlur(40 * S))
    base = Image.composite(Image.new("RGB", size, hexrgb(pal["spot"])), base, spot)
    line_layer = Image.new("RGB", size, (0, 0, 0)); ld = ImageDraw.Draw(line_layer)

    def jmaker(dr):
        def J(pts, col, w):
            dr.line(cv.pts(pts), fill=col, width=max(1, round(w * S)), joint="curve")
            for q in (pts[0], pts[-1]): dr.ellipse([(q[0] - w / 2) * S, (q[1] - w / 2) * S, (q[0] + w / 2) * S, (q[1] + w / 2) * S], fill=col)
        return J
    J = jmaker(ld)
    frame_c = hexrgb(pal["frame"])
    J([(bx0, by0), (bx1, by0 + 3), (bx1 + 2, by1), (bx0 + 3, by1 - 2), (bx0, by0)], frame_c, 5)
    J([(bx0 + 70, by1), (bx0 + 70, GY)], frame_c, 5); J([(bx1 - 70, by1), (bx1 - 70, GY)], frame_c, 5)
    J([(cx - 260, GY), (cx + 260, GY)], hexrgb(pal["floor"]), 4); J([(bx0 - 30, GY), (bx1 + 30, GY)], hexrgb(pal["floor"]), 4)
    draw_board(cv, ld, board, t, glow_line=J)
    if mir:
        fl = Image.new("RGB", size, (0, 0, 0)); draw_figure(cv, ImageDraw.Draw(fl), p, glow_line=jmaker(ImageDraw.Draw(fl)))
        line_layer = ImageChops.lighter(line_layer, ImageOps.mirror(fl))
    else:
        draw_figure(cv, ld, p, glow_line=J)
    g1 = line_layer.filter(ImageFilter.GaussianBlur(cv.st["glow"]["blur_small"] * S))
    g2 = line_layer.filter(ImageFilter.GaussianBlur(cv.st["glow"]["blur_big"] * S))
    out = ImageChops.add(base, ImageChops.add(g2, ImageChops.add(g1, line_layer)))
    # the words are drawn again on top of the glow, crisp, in their own colour (same boxes, so the clip check sees them once)
    d2 = ImageDraw.Draw(out); cv.texts = []; cv.boxes = []; cv.text_to = d2
    draw_board(cv, ImageDraw.Draw(Image.new("RGB", (4, 4))), board, t, glow_line=lambda ps, col, w: None)
    cv.text_to = None
    return out


# --------------------------------------------------------------------------- data for the editor
def chart_data(closes: list[float], move_percent: float | None, niche: str = "stocks", source: str = "") -> dict:
    nc = load_json(CFG / "niches" / f"{niche}.json")["props"]["chart"]
    last = float(closes[-1])
    txt = f"{nc['value_prefix']}{last:,.0f}{nc['value_suffix']}" if last >= 100 else f"{nc['value_prefix']}{last:,.2f}{nc['value_suffix']}"
    chip = None
    if move_percent is not None and abs(float(move_percent)) > 0:      # only the verified move from topic.json, never a made-up one
        mv = round(float(move_percent), 2)       # same digits as the story and the voice (-6.65%), never rounded to -6.7%
        chip = f"{mv:+.2f}%" if abs(mv * 10 - round(mv * 10)) > 1e-6 else f"{mv:+.1f}%"
    return {"closes": [float(c) for c in closes], "price_text": txt, "chip": chip, "source": source}


def analyst_data(rows, pct: int, company: str, reach: float, source: str = "", niche: str = "stocks") -> dict:
    """rows: [(label, percent, highlighted)] like analyst_card.shares(); pct: the number the voice says."""
    nc = load_json(CFG / "niches" / f"{niche}.json")["props"]["analyst"]
    top = next((r for r in rows if r[2]), rows[0])
    step = top[0].lower()
    return {"rows": [(r[0], int(r[1]), bool(r[2])) for r in rows], "pct": int(pct), "company": company, "reach": float(reach),
            "labels": nc["bar_labels"], "line1": f"of analysts rate {company}",
            "step": step.title() if step.startswith("strong") else step.capitalize(), "source": source}


# --------------------------------------------------------------------------- preview
def main(argv=None) -> int:
    import argparse, subprocess, tempfile
    ap = argparse.ArgumentParser(description="Preview every character scene with sample data (mp4 + contact sheet).")
    ap.add_argument("--out", required=True); ap.add_argument("--seconds", type=float, default=5.0)
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    nc = load_json(CFG / "niches" / "stocks.json")["sample"]
    rows = [tuple(r) for r in nc["analyst_rows"]]
    sheet_rows = []
    for kind in KINDS:
        prop, _ = parse_kind(kind)
        data = chart_data(nc["series"], -16.3, source="SAMPLE DATA") if prop == "chart" else analyst_data(rows, 45, nc["company"], 1.6, "SAMPLE DATA")
        fr = render_frames(kind, data, a.seconds)
        sheet_rows.append(fr)
        with tempfile.TemporaryDirectory() as td:
            for i, im in enumerate(fr):
                bg = Image.new("RGB", (1080, 1920), (10, 12, 24)); r = im.resize((1080, 720)); bg.paste(r, (0, 600), r.split()[3]); bg.save(Path(td) / f"{i:05d}.png")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(Path(td) / "%05d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out / f"{kind}.mp4")], check=True)
    w, h = 400, 267; sheet = Image.new("RGB", (5 * w, len(sheet_rows) * h), (10, 12, 24))
    for r, fr in enumerate(sheet_rows):
        for c, t in enumerate((0.3, 1.0, 1.6, 2.6, 4.6)):
            im = fr[min(len(fr) - 1, int(t * FPS))].resize((w, h)); sheet.paste(im.convert("RGB"), (c * w, r * h), im.split()[3])
    sheet.save(out / "char_scenes_sheet.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
