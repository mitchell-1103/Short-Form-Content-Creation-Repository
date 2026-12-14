"""Render a 5-second vertical animated stock price chart.

Usage:
    python pipeline/price_chart.py AAPL --start 2025-01-01 --end 2025-06-30

Fetches daily closing prices with yfinance (no API key), draws them in the
brand style from templates/brand.json, keeps every element inside the safe
zone, and writes an MP4 (1080x1920) to output/. The prices used are saved
next to the video as a CSV so every number on screen can be traced.

Needs: Python packages in pipeline/requirements.txt, and FFmpeg on PATH.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.transforms import blended_transform_factory  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
BRAND_PATH = REPO_ROOT / "templates" / "brand.json"
FONTS_DIR = REPO_ROOT / "assets" / "fonts"
OUTPUT_DIR = REPO_ROOT / "output"

# Static font files from the Google Fonts CSS API, saved under these names.
GOOGLE_FONTS = {
    "Montserrat-ExtraBold.ttf": ("Montserrat", 800),
    "Inter-Medium.ttf": ("Inter", 500),
    "Inter-Bold.ttf": ("Inter", 700),
}

DATA_SOURCE_LABEL = "Yahoo Finance via yfinance"


@dataclass
class PriceSeries:
    ticker: str
    dates: list[dt.date]
    closes: list[float]
    source: str  # shown on screen


# ---------------------------------------------------------------- fonts


def ensure_fonts(fonts_dir: Path = FONTS_DIR) -> dict[str, Path]:
    """Make sure Montserrat and Inter are in assets/fonts/, downloading any
    missing file from Google Fonts, and register them with matplotlib."""
    fonts_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for filename, (family, weight) in GOOGLE_FONTS.items():
        path = fonts_dir / filename
        if not path.exists():
            css_url = (
                "https://fonts.googleapis.com/css2?family="
                f"{family.replace(' ', '+')}:wght@{weight}"
            )
            # A plain user agent makes the API return .ttf links.
            req = urllib.request.Request(css_url, headers={"User-Agent": "python-urllib"})
            css = urllib.request.urlopen(req, timeout=30).read().decode()
            match = re.search(r"url\((https://[^)]+\.ttf)\)", css)
            if not match:
                raise RuntimeError(f"Could not find a .ttf link for {family} {weight}")
            path.write_bytes(urllib.request.urlopen(match.group(1), timeout=30).read())
            print(f"Downloaded {family} {weight} from Google Fonts -> {path}")
        font_manager.fontManager.addfont(str(path))
        paths[filename] = path
    return paths


# ----------------------------------------------------------------- data


def fetch_prices(ticker: str, start: dt.date, end: dt.date) -> PriceSeries:
    """Daily closes from yfinance. `end` is inclusive."""
    import yfinance as yf

    hist = yf.Ticker(ticker).history(
        start=start.isoformat(),
        end=(end + dt.timedelta(days=1)).isoformat(),  # yfinance's end is exclusive
        interval="1d",
        auto_adjust=False,
    )
    if hist.empty or "Close" not in hist:
        raise RuntimeError(
            f"No prices returned for {ticker} between {start} and {end}. "
            "Check the ticker, the dates, and that finance.yahoo.com is reachable."
        )
    hist = hist.dropna(subset=["Close"])
    return PriceSeries(
        ticker=ticker.upper(),
        dates=[ts.date() for ts in hist.index],
        closes=[float(v) for v in hist["Close"]],
        source=DATA_SOURCE_LABEL,
    )


def load_prices_csv(path: Path, ticker: str, source: str) -> PriceSeries:
    """Read a Date,Close CSV (for offline runs and tests)."""
    dates, closes = [], []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            dates.append(dt.date.fromisoformat(row["Date"][:10]))
            closes.append(float(row["Close"]))
    if len(dates) < 2:
        raise RuntimeError(f"{path} needs at least two rows of Date,Close")
    return PriceSeries(ticker=ticker.upper(), dates=dates, closes=closes, source=source)


def save_prices_csv(series: PriceSeries, path: Path) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["Date", "Close"])
        for d, c in zip(series.dates, series.closes):
            writer.writerow([d.isoformat(), f"{c:.4f}"])


# --------------------------------------------------------------- layout


@dataclass
class SafeBox:
    """Safe zone in pixels, origin at the top-left of the frame."""

    left: float
    top: float
    right: float
    bottom: float

    @classmethod
    def from_brand(cls, brand: dict) -> "SafeBox":
        w, h = brand["frame"]["width"], brand["frame"]["height"]
        sz = brand["safe_zone"]
        return cls(
            left=w * sz["left_percent"] / 100,
            top=h * sz["top_percent"] / 100,
            right=w * (1 - sz["right_percent"] / 100),
            bottom=h * (1 - sz["bottom_percent"] / 100),
        )


def fmt_price(v: float) -> str:
    return f"${v:,.2f}" if v < 1000 else f"${v:,.0f}"


def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3


class ChartRenderer:
    def __init__(self, series: PriceSeries, brand: dict):
        self.s = series
        self.brand = brand
        self.W = brand["frame"]["width"]
        self.H = brand["frame"]["height"]
        self.safe = SafeBox.from_brand(brand)
        c = brand["colors"]
        self.bg, self.fg, self.hl = c["background"], c["text"], c["highlight"]
        first, last = series.closes[0], series.closes[-1]
        self.change_pct = (last - first) / first * 100
        self.trend_color = c["up"] if last >= first else c["down"]
        self.head_font = brand["fonts"]["headline"]
        self.body_font = brand["fonts"]["body"]

        self.fig = Figure(figsize=(self.W / 100, self.H / 100), dpi=100, facecolor=self.bg)
        FigureCanvasAgg(self.fig)
        self._build_static()

    # Pixel helpers (top-left origin) -> figure fractions (bottom-left origin).
    def fx(self, px: float) -> float:
        return px / self.W

    def fy(self, py: float) -> float:
        return 1 - py / self.H

    def _text(self, x_px, y_px, s, size, font, weight, color, **kw):
        return self.fig.text(
            self.fx(x_px), self.fy(y_px), s, fontsize=size, family=font,
            weight=weight, color=color, **kw,
        )

    def _build_static(self):
        sb = self.safe
        pad = 6  # small inner margin so anti-aliasing never touches the edge
        left = sb.left + pad
        right = sb.right - pad
        s = self.s

        # Headline: ticker, then the move over the period.
        self._text(left, sb.top + pad, s.ticker, 86, self.head_font, 800, self.fg, va="top")
        arrow = "▲" if self.change_pct >= 0 else "▼"
        self.change_text = self._text(
            left, sb.top + 150, f"{arrow} {self.change_pct:+.1f}%", 64, self.head_font, 800,
            self.trend_color, va="top",
        )
        period = f"{s.dates[0]:%b %-d, %Y} – {s.dates[-1]:%b %-d, %Y}"
        self._text(left, sb.top + 255, period, 30, self.body_font, 500, self.fg, va="top", alpha=0.8)

        # Price readout that follows the animation.
        self.price_text = self._text(
            left, sb.top + 320, fmt_price(s.closes[0]), 54, self.body_font, 700, self.hl, va="top",
        )

        # Price labels sit in their own column left of the chart, so the line
        # can never cross them. Labels are the exact low, middle and high closes.
        n = len(s.closes)
        lo, hi = min(s.closes), max(s.closes)
        span = (hi - lo) or max(hi * 0.01, 0.01)
        levels = [lo] if hi == lo else [lo, lo + span / 2, hi]
        self.price_labels = [
            self._text(left, 0, fmt_price(v), 24, self.body_font, 500, self.fg,
                       va="center", ha="left", alpha=0.6)
            for v in levels
        ]
        renderer = self.fig.canvas.get_renderer()
        label_w = max(t.get_window_extent(renderer).width for t in self.price_labels)

        # Chart area, to the right of the label column.
        chart_top = sb.top + 440
        chart_bottom = sb.bottom - 150
        chart_left = left + label_w + 18
        self.ax = self.fig.add_axes([
            self.fx(chart_left), self.fy(chart_bottom),
            self.fx(right) - self.fx(chart_left), self.fy(chart_top) - self.fy(chart_bottom),
        ])
        ax = self.ax
        ax.set_facecolor(self.bg)
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.set_xticks([])
        ax.set_yticks([])
        # Side padding so the end dot and round line caps stay inside the box.
        xpad = (n - 1) * 0.03
        ax.set_xlim(-xpad, n - 1 + xpad)
        # Headroom above and below so the end dot stays in the box.
        ax.set_ylim(lo - span * 0.12, hi + span * 0.12)

        # Gridlines, with each label pinned to its gridline's height.
        label_tf = blended_transform_factory(self.fig.transFigure, ax.transData)
        for v, label in zip(levels, self.price_labels):
            ax.axhline(v, color=self.fg, alpha=0.12, lw=2)
            label.set_transform(label_tf)
            label.set_position((self.fx(left), v))

        (self.line,) = ax.plot([], [], color=self.trend_color, lw=7, solid_capstyle="round")
        self.fill = None
        (self.dot,) = ax.plot([], [], "o", ms=22, color=self.hl, mec=self.bg, mew=4)

        # Start and end dates under the chart.
        self._text(chart_left, chart_bottom + 20, f"{s.dates[0]:%b %-d}", 28, self.body_font, 500,
                   self.fg, va="top", alpha=0.7)
        self._text(right, chart_bottom + 20, f"{s.dates[-1]:%b %-d}", 28, self.body_font, 500,
                   self.fg, va="top", ha="right", alpha=0.7)

        # Source line, always on screen. Shrink it until it fits the safe width.
        src = self._text(left, sb.bottom - pad, f"Source: {s.source} · daily close", 24,
                         self.body_font, 500, self.fg, va="bottom", alpha=0.75)
        self._fit_width(src, right - left, min_size=14)

    def _fit_width(self, text, max_px: float, min_size: float):
        renderer = self.fig.canvas.get_renderer()
        while text.get_fontsize() > min_size and text.get_window_extent(renderer).width > max_px:
            text.set_fontsize(text.get_fontsize() - 1)

    def draw_progress(self, progress: float):
        """Draw the chart with the line revealed up to `progress` (0..1)."""
        n = len(self.s.closes)
        # Always show at least the first two points so frame 0 has a visible line.
        upto = max(2, int(round(1 + progress * (n - 1))))
        xs = list(range(upto))
        ys = self.s.closes[:upto]
        self.line.set_data(xs, ys)
        self.dot.set_data([xs[-1]], [ys[-1]])
        if self.fill is not None:
            self.fill.remove()
        floor = self.ax.get_ylim()[0]
        self.fill = self.ax.fill_between(xs, ys, floor, color=self.trend_color, alpha=0.12, lw=0)
        self.price_text.set_text(fmt_price(ys[-1]))

    def render_rgba(self) -> bytes:
        self.fig.canvas.draw()
        return bytes(self.fig.canvas.buffer_rgba())

    def out_of_safe_zone(self) -> list[str]:
        """Names of drawn elements whose pixel box leaves the safe zone."""
        self.fig.canvas.draw()
        renderer = self.fig.canvas.get_renderer()
        sb = self.safe
        problems = []
        artists = list(self.fig.texts) + [self.ax] + list(self.ax.texts) + [self.line, self.dot]
        for a in artists:
            if not a.get_visible():
                continue
            bb = a.get_window_extent(renderer)
            # Matplotlib boxes use a bottom-left origin; convert to top-left.
            x0, x1 = bb.x0, bb.x1
            y0, y1 = self.H - bb.y1, self.H - bb.y0
            if x0 < sb.left - 0.5 or x1 > sb.right + 0.5 or y0 < sb.top - 0.5 or y1 > sb.bottom + 0.5:
                label = a.get_text() if hasattr(a, "get_text") else type(a).__name__
                problems.append(f"{label!r} at x {x0:.0f}-{x1:.0f}, y {y0:.0f}-{y1:.0f}")
        return problems


# ---------------------------------------------------------------- video


def require_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError(
            "FFmpeg was not found on PATH. Install it (macOS: `brew install ffmpeg`, "
            "Ubuntu: `sudo apt install ffmpeg`, Windows: `winget install ffmpeg`) and retry."
        )
    return path


def render_video(renderer: ChartRenderer, out_path: Path, seconds: float = 5.0, fps: int = 30):
    ffmpeg = require_ffmpeg()
    frames = int(round(seconds * fps))
    reveal_frames = int(frames * 0.8)  # line draws for 4 s, then holds on the final value

    # Check the first and last frame layout before spending time on the encode.
    for p in (0.0, 1.0):
        renderer.draw_progress(p)
        bad = renderer.out_of_safe_zone()
        if bad:
            raise RuntimeError("Elements outside the safe zone:\n  " + "\n  ".join(bad))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{renderer.W}x{renderer.H}",
        "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "18",
        "-movflags", "+faststart", str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(frames):
            t = min(1.0, i / max(1, reveal_frames - 1))
            renderer.draw_progress(ease_out_cubic(t))
            proc.stdin.write(renderer.render_rgba())
    finally:
        proc.stdin.close()
        code = proc.wait()
    if code != 0:
        raise RuntimeError(f"FFmpeg exited with code {code}")


# ------------------------------------------------------------------ cli


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ticker", help="Stock ticker, for example AAPL")
    p.add_argument("--start", required=True, type=dt.date.fromisoformat, help="YYYY-MM-DD")
    p.add_argument("--end", required=True, type=dt.date.fromisoformat, help="YYYY-MM-DD (inclusive)")
    p.add_argument("--out", type=Path, help="Output .mp4 (default: output/<TICKER>_<start>_<end>.mp4)")
    p.add_argument("--seconds", type=float, default=5.0)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--prices-csv", type=Path,
                   help="Use a Date,Close CSV instead of fetching (offline runs and tests)")
    p.add_argument("--source-label", default=None,
                   help="On-screen source text when using --prices-csv")
    return p.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.end <= args.start:
        print("--end must be after --start", file=sys.stderr)
        return 2
    brand = json.loads(BRAND_PATH.read_text())
    try:
        require_ffmpeg()
        ensure_fonts()
        if args.prices_csv:
            series = load_prices_csv(args.prices_csv, args.ticker,
                                     args.source_label or args.prices_csv.name)
        else:
            series = fetch_prices(args.ticker, args.start, args.end)
        out = args.out or OUTPUT_DIR / f"{series.ticker}_{args.start}_{args.end}.mp4"
        renderer = ChartRenderer(series, brand)
        render_video(renderer, out, args.seconds, args.fps)
        save_prices_csv(series, out.with_suffix(".prices.csv"))
    except Exception as e:  # noqa: BLE001 - report any failure plainly
        print(f"Error: {e}", file=sys.stderr)
        return 1
    plt.close("all")
    print(f"Wrote {out} ({len(series.closes)} trading days, "
          f"{series.closes[0]:.2f} -> {series.closes[-1]:.2f}, {renderer.change_pct:+.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
