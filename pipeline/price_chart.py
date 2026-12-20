"""Render a vertical animated stock price chart, optionally driven by a story.

Usage:
    # Any ticker, any timeframe:
    python pipeline/price_chart.py AAPL --start 2025-01-01 --end 2025-06-30

    # Story-driven: the event day picks the timeframe, the camera move and the
    # highlight. Without --event-date, the biggest one-day move is found in the data.
    python pipeline/price_chart.py NVDA --kind climb
    python pipeline/price_chart.py INTC --event-date 2026-10-30 --kind drop
    python pipeline/price_chart.py --story data/job-0001/topic.json --job job-0001

    # A second, quieter date (for example a launch day) next to the main event:
    python pipeline/price_chart.py TTWO --event-date 2026-12-14 --kind drop \
        --mark-date 2026-11-19 --mark-label Launch

    # Sample output with made-up prices and a SAMPLE DATA label:
    python pipeline/price_chart.py AAPL --start 2025-01-01 --end 2025-06-30 --demo

Fetches daily closing prices with yfinance (no API key), draws them in the
brand style from templates/brand.json, keeps every element inside the safe
zone, and writes an MP4 (1080x1920) to assets/<id>/ when given --job (and
logs it in that job's sources.json), otherwise to output/. The prices used are saved
next to the video as a CSV, and the resolved story (event day, one-day move,
timeframe) as a .story.json, so every number on screen can be traced.

Real data only: without --demo the tool uses nothing but prices fetched from
Yahoo Finance. If the fetch fails for any reason it stops with an error and
writes no video. Made-up or CSV prices need --demo, and every --demo video
carries a visible SAMPLE DATA label inside the safe zone.

Unfinished trading day: if the run happens while the US market is open, Yahoo's
row for today is a live intraday price, not a daily close. That row is dropped
unless --keep-today is given, in which case it is labelled "intraday" on screen.

Needs: Python packages in pipeline/requirements.txt, and FFmpeg on PATH.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
import re
import shutil
import subprocess
import sys
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.transforms import blended_transform_factory  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
BRAND_PATH = REPO_ROOT / "templates" / "brand.json"
FONTS_DIR = REPO_ROOT / "assets" / "fonts"
OUTPUT_DIR = REPO_ROOT / "output"
ASSETS_DIR = REPO_ROOT / "assets"
JOB_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

# Static font files from the Google Fonts CSS API, saved under these names.
GOOGLE_FONTS = {
    "Montserrat-ExtraBold.ttf": ("Montserrat", 800),
    "Inter-Medium.ttf": ("Inter", 500),
    "Inter-Bold.ttf": ("Inter", 700),
}

DATA_SOURCE_LABEL = "Yahoo Finance via yfinance"
MARK_COLOR = "#9aa0b4"  # muted gray, the same as the faded aftermath line
SAMPLE_LABEL = "SAMPLE DATA"
DEMO_SOURCE_LABEL = "Sample data, not real prices"
MARKET_TZ = ZoneInfo("America/New_York")

STORY_KINDS = ("drop", "climb", "news", "general")
# Default timeframe around an event day, in calendar days (a first guess; tune freely).
DAYS_BEFORE_EVENT = 75
DAYS_AFTER_EVENT = 10  # a short, faded aftermath keeps the focus on the event
# How far back to look for the biggest move when no event date is given.
AUTO_LOOKBACK_DAYS = 180


class DataFetchError(RuntimeError):
    """Real prices could not be fetched. The run must stop with no video."""


class StoryError(ValueError):
    """The story input is invalid or does not fit the price data."""


@dataclass
class PriceSeries:
    ticker: str
    dates: list[dt.date]
    closes: list[float]
    source: str  # shown on screen
    last_is_intraday: bool = False  # last row is a live price, not a daily close


@dataclass
class Story:
    """What the chart is about. Everything here is optional.

    kind: drop | climb | news | general.
    event_date: the day of the story. A weekend or holiday date moves to the
        next trading day.
    event_time: optional "HH:MM" New York time of the news. News at or after
        the 4 PM close moves the reaction to the next trading day.
    headline / headline_source: a real headline from research, shown as text
        with its source credited on screen. A headline needs a source.
    mark_date / mark_label: optional second date to point out (for example a
        product launch day). It gets a subtle marker and a small label in the
        date row; the event stays the highlight.
    """

    kind: str = "general"
    event_date: dt.date | None = None
    headline: str | None = None
    headline_source: str | None = None
    event_time: str | None = None  # "HH:MM" New York time, for a timed news hook
    mark_date: dt.date | None = None
    mark_label: str | None = None

    def wants_auto_event(self) -> bool:
        return self.event_date is None and self.kind in ("drop", "climb", "news")


@dataclass
class Event:
    index: int  # index into PriceSeries
    date: dt.date
    prev_close: float
    close: float
    move_pct: float  # close vs previous close
    auto: bool  # found in the data rather than given
    how_found: str = ""  # on-screen note for auto events


@dataclass
class Mark:
    """A second, quieter date on the chart (for example a launch day)."""
    index: int
    date: dt.date
    close: float
    label: str | None = None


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


def market_day_unfinished(last: dt.date, now: dt.datetime | None = None) -> bool:
    """True if `last` is today in New York and the 4 PM ET close hasn't happened."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(MARKET_TZ)
    return last == now.date() and now.time() < dt.time(16, 0)


def fill_missing_close(hist, meta, ticker: str, now: dt.datetime | None = None):
    """Yahoo sometimes leaves the newest daily bar's close empty for hours after
    the 4 PM ET close, while its quote already has the final price. Fill that one
    close from the quote (same source, Yahoo Finance) only when the quote is from
    after 4 PM ET on that same, finished trading day. Anything else stays empty
    and is dropped as before."""
    if hist is None or hist.empty or "Close" not in hist or not hasattr(meta, "get"):  # yfinance: a dict-like HistoryMetadata
        return hist
    last = hist.index[-1]
    if not math.isnan(float(hist["Close"].iloc[-1])):
        return hist
    price, when = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if not isinstance(price, (int, float)) or not math.isfinite(price) or price <= 0 or not when:
        return hist
    # yfinance gives a pandas Timestamp; the raw chart API gives epoch seconds
    t = (when.to_pydatetime() if hasattr(when, "to_pydatetime") else dt.datetime.fromtimestamp(float(when), dt.timezone.utc))
    t = t.astimezone(MARKET_TZ)
    if t.date() != last.date() or t.time() < dt.time(16, 0) or market_day_unfinished(last.date(), now):
        return hist
    hist = hist.copy()
    hist.iloc[-1, hist.columns.get_loc("Close")] = float(price)
    print(f"Note: Yahoo's {last.date()} daily bar for {ticker} had no close yet; "
          f"used Yahoo's quote at the close ({price}, {t:%H:%M} ET).")
    return hist


def fetch_prices(ticker: str, start: dt.date, end: dt.date, keep_today: bool = False,
                 now: dt.datetime | None = None) -> PriceSeries:
    """Daily closes from yfinance. `end` is inclusive.

    If the last row is today and the market hasn't closed, it is a live price:
    it is dropped, or kept and flagged when keep_today is True.

    Raises DataFetchError on any failure. There is no fallback: callers must
    stop rather than render something else."""
    try:
        import yfinance as yf

        tk = yf.Ticker(ticker)
        hist = tk.history(
            start=start.isoformat(),
            end=(end + dt.timedelta(days=1)).isoformat(),  # yfinance's end is exclusive
            interval="1d",
            auto_adjust=False,
            raise_errors=True,
        )
    except Exception as e:  # noqa: BLE001 - any fetch problem stops the run
        raise DataFetchError(
            f"Fetching {ticker} prices from Yahoo Finance failed: {type(e).__name__}: {e}"
        ) from e
    if hist is None or hist.empty or "Close" not in hist:
        raise DataFetchError(
            f"No prices returned for {ticker} between {start} and {end}. "
            "Check the ticker, the dates, and that finance.yahoo.com is reachable."
        )
    hist = fill_missing_close(hist, getattr(tk, "history_metadata", None), ticker, now)
    hist = hist.dropna(subset=["Close"])
    dates = [ts.date() for ts in hist.index]
    closes = [float(v) for v in hist["Close"]]
    intraday = False
    if dates and market_day_unfinished(dates[-1], now):
        if keep_today:
            intraday = True
        else:
            print(f"Note: dropped {dates[-1]} because the market is still open "
                  "(that row is a live price, not a daily close). Use --keep-today to keep it.")
            dates, closes = dates[:-1], closes[:-1]
    if len(dates) < 2:
        raise DataFetchError(
            f"Only {len(dates)} daily close(s) returned for {ticker} between {start} and {end}; "
            "need at least 2 to draw a chart."
        )
    bad = [v for v in closes if not math.isfinite(v) or v <= 0]
    if bad:
        raise DataFetchError(f"Yahoo Finance returned invalid closes for {ticker}: {bad[:5]}")
    return PriceSeries(ticker=ticker.upper(), dates=dates, closes=closes,
                       source=DATA_SOURCE_LABEL, last_is_intraday=intraday)


def demo_prices(ticker: str, start: dt.date, end: dt.date) -> PriceSeries:
    """Made-up weekday prices for --demo runs only. Never real market data."""
    dates, closes = [], []
    d, price, i = start, 100.0, 0
    while d <= end:
        if d.weekday() < 5:
            price = 100.0 + 0.15 * i + 4.0 * math.sin(i / 6)
            dates.append(d)
            closes.append(round(price, 2))
            i += 1
        d += dt.timedelta(days=1)
    if len(dates) < 2:
        raise RuntimeError("--demo needs a date range with at least two weekdays")
    return PriceSeries(ticker=ticker.upper(), dates=dates, closes=closes, source=DEMO_SOURCE_LABEL)


def load_prices_csv(path: Path, ticker: str, source: str) -> PriceSeries:
    """Read a Date,Close CSV (only allowed with --demo)."""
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


# ---------------------------------------------------------------- story


def load_story(path: Path) -> tuple[dict, Story]:
    """Read a story JSON (for example data/<id>/topic.json). Chart fields may sit
    at the top level or under a "chart" key. Returns (raw fields, Story)."""
    raw = json.loads(Path(path).read_text())
    fields = dict(raw.get("chart", {}))
    for k in ("ticker", "kind", "event_date", "event_time", "headline", "headline_source",
              "start", "end", "mark_date", "mark_label"):
        if k not in fields and k in raw:
            fields[k] = raw[k]
    story = Story(
        kind=fields.get("kind", "general"),
        event_date=dt.date.fromisoformat(fields["event_date"]) if fields.get("event_date") else None,
        headline=fields.get("headline"),
        headline_source=fields.get("headline_source"),
        event_time=fields.get("event_time"),
        mark_date=dt.date.fromisoformat(fields["mark_date"]) if fields.get("mark_date") else None,
        mark_label=fields.get("mark_label"),
    )
    return fields, story


def validate_story(story: Story) -> None:
    if story.kind not in STORY_KINDS:
        raise StoryError(f"kind must be one of {', '.join(STORY_KINDS)}, not {story.kind!r}")
    if story.headline and not story.headline_source:
        raise StoryError("A headline needs headline_source so the source can be shown on screen.")
    if story.event_time is not None:
        if story.event_date is None:
            raise StoryError("event_time needs event_date.")
        parse_event_time(story.event_time)
    if story.headline_source and not story.headline:
        raise StoryError("headline_source was given without a headline.")
    if story.mark_label is not None:
        if story.mark_date is None:
            raise StoryError("mark_label needs mark_date.")
        if not story.mark_label.strip() or len(story.mark_label) > MARK_LABEL_MAX:
            raise StoryError(f"mark_label must be 1-{MARK_LABEL_MAX} characters, "
                             f"for example 'Launch'; got {story.mark_label!r}")


MARK_LABEL_MAX = 16  # it shares the small date row with the other labels


def find_mark(series: PriceSeries, story: Story, event: Event | None) -> Mark | None:
    """Resolve the optional second date to the first trading day on or after it."""
    if story.mark_date is None:
        return None
    idx = next((i for i, d in enumerate(series.dates) if d >= story.mark_date), None)
    if idx is None or (idx == 0 and series.dates[0] != story.mark_date):
        raise StoryError(f"mark_date {story.mark_date} is outside the timeframe "
                         f"{series.dates[0]} to {series.dates[-1]}; widen --start/--end.")
    if event is not None and idx == event.index:
        raise StoryError(f"mark_date {story.mark_date} falls on the event day; "
                         "the event is already highlighted, so drop the mark.")
    return Mark(idx, series.dates[idx], series.closes[idx],
                story.mark_label.strip() if story.mark_label else None)


def default_window(event_date: dt.date, today: dt.date) -> tuple[dt.date, dt.date]:
    """Timeframe around an event: mostly the run-up, then the aftermath so far."""
    return (event_date - dt.timedelta(days=DAYS_BEFORE_EVENT),
            min(today, event_date + dt.timedelta(days=DAYS_AFTER_EVENT)))


MARKET_CLOSE = dt.time(16, 0)


def parse_event_time(text: str) -> dt.time:
    """'HH:MM' (24-hour, New York time)."""
    try:
        return dt.time.fromisoformat(text.strip())
    except ValueError as e:
        raise StoryError(f"event_time must be HH:MM in New York time, not {text!r}") from e


def daily_moves(closes: list[float]) -> list[float | None]:
    """Percent change of each close vs the previous close (None for the first)."""
    return [None] + [(b - a) / a * 100 for a, b in zip(closes, closes[1:])]


def find_event(series: PriceSeries, story: Story) -> Event | None:
    """Resolve the story's event day in the price data.

    Given an event_date: the first trading day on or after it.
    Without one (drop/climb/news): the biggest one-day move in the data, by
    direction for drop/climb. The live intraday row is never picked.
    """
    moves = daily_moves(series.closes)
    if story.event_date is not None:
        after_close = story.event_time is not None and parse_event_time(story.event_time) >= MARKET_CLOSE
        if after_close:  # the market can only react on the next trading day
            idx = next((i for i, d in enumerate(series.dates) if d > story.event_date), None)
        else:
            idx = next((i for i, d in enumerate(series.dates) if d >= story.event_date), None)
        if idx is None:
            raise StoryError(f"No trading day on or after {story.event_date} in the price data.")
        if idx == 0:
            raise StoryError(f"The event day {series.dates[0]} is the first day in the data; "
                             "start the timeframe earlier so its one-day move can be measured.")
        auto, how = False, ""
    elif story.wants_auto_event():
        last = len(series.closes) - (1 if series.last_is_intraday else 0)
        candidates = [(i, moves[i]) for i in range(1, last)]
        if story.kind == "drop":
            candidates = [c for c in candidates if c[1] < 0]
            pick = min(candidates, key=lambda c: c[1], default=None)
            how = "Biggest one-day drop in this period"
        elif story.kind == "climb":
            candidates = [c for c in candidates if c[1] > 0]
            pick = max(candidates, key=lambda c: c[1], default=None)
            how = "Biggest one-day climb in this period"
        else:
            pick = max(candidates, key=lambda c: abs(c[1]), default=None)
            how = "Biggest one-day move in this period"
        if pick is None:
            raise StoryError(f"No one-day {story.kind} found in the price data.")
        idx, auto = pick[0], True
    else:
        return None
    return Event(index=idx, date=series.dates[idx], prev_close=series.closes[idx - 1],
                 close=series.closes[idx], move_pct=moves[idx], auto=auto, how_found=how)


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


def fmt_pct(v: float) -> str:
    return f"{'▲' if v >= 0 else '▼'} {v:+.1f}%"


def clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def smoothstep(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def ease_in_out(t: float) -> float:
    t = clamp(t)
    return 0.5 - 0.5 * math.cos(math.pi * t)


def ease_out_cubic(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def phase(t: float, a: float, b: float) -> float:
    """0 before a, 1 after b, linear in between."""
    return clamp((t - a) / (b - a)) if b > a else float(t >= b)


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


@dataclass
class Timeline:
    """Where the animation is at time t (0..1): how much of the line is drawn,
    how far the camera has zoomed to the event, and the event effects."""

    n: int
    event: int | None = None

    def head(self, t: float) -> float:
        """Drawn up to this (fractional) trading-day index."""
        last = self.n - 1
        h0 = min(1.0, last)
        if self.event is None:
            return lerp(h0, last, ease_in_out(t / 0.80))
        e = self.event
        pre = max(h0, e - 1)
        if t < 0.40:  # run-up to the day before the event
            return lerp(h0, pre, ease_in_out(t / 0.40))
        if t < 0.54:  # the event day itself, drawn slowly with a fast finish
            return lerp(pre, max(pre, e), ease_out_cubic(phase(t, 0.42, 0.54)))
        return lerp(e, last, ease_in_out(phase(t, 0.62, 0.80)))  # short faded aftermath

    def zoom(self, t: float) -> float:
        """0 = whole timeframe in view, 1 = close-up on the event."""
        if self.event is None:
            return 0.0
        # Pull back only part way at the end, so the event stays big on screen
        # with some of the run-up for context.
        return smoothstep(phase(t, 0.28, 0.46)) * (1 - 0.6 * smoothstep(phase(t, 0.64, 0.84)))

    def event_age(self, t: float) -> float | None:
        """Seconds-agnostic time since the event day was drawn, or None."""
        if self.event is None or t < 0.54:
            return None
        return t - 0.54


# How many plain date labels to aim for between the two ends of the axis.
DATE_STEPS = [  # (name, approx days) from fine to coarse
    ("week", 7), ("2weeks", 14), ("month", 30), ("2months", 61), ("quarter", 91),
    ("6months", 182), ("year", 365), ("2years", 730), ("5years", 1826),
]


def _boundaries(step: str, d0: dt.date, d1: dt.date) -> list[dt.date]:
    out = []
    if step in ("week", "2weeks"):
        d = d0 + dt.timedelta(days=(7 - d0.weekday()) % 7 or 7)  # next Monday
        k = 0
        while d < d1:
            if step == "week" or k % 2 == 0:
                out.append(d)
            d += dt.timedelta(days=7)
            k += 1
        return out
    months = {"month": 1, "2months": 2, "quarter": 3, "6months": 6,
              "year": 12, "2years": 24, "5years": 60}[step]
    y, m = d0.year, d0.month
    while True:
        m += 1
        if m > 12:
            y, m = y + 1, 1
        d = dt.date(y, m, 1)
        if d >= d1:
            return out
        if ((y * 12 + m - 1) % months) == 0:
            out.append(d)


def pick_date_ticks(dates: list[dt.date], i0: int, i1: int, target: int = 3) -> list[tuple[int, str]]:
    """A few evenly meaningful date labels strictly between trading-day indices
    i0 and i1: weekly, monthly, quarterly... chosen by the span so that about
    `target` (at most target+1) fit. Each label sits on the first trading day
    on or after its boundary and shows that day's real date (or month)."""
    if i1 - i0 < 3:
        return []
    d0, d1 = dates[i0], dates[i1]
    span = (d1 - d0).days
    multi_year = d0.year != d1.year
    for step, days in DATE_STEPS:
        if span / days <= target + 1:
            break
    ticks = []
    for b in _boundaries(step, d0, d1):
        idx = next((i for i in range(i0 + 1, i1) if dates[i] >= b), None)
        if idx is None or (ticks and ticks[-1][0] == idx):
            continue
        if step in ("week", "2weeks"):
            text = f"{dates[idx]:%b %-d}"
        elif step in ("year", "2years", "5years"):
            text = f"{b:%Y}"
        else:
            text = f"{b:%b '%y}" if multi_year else f"{b:%b}"
        ticks.append((idx, text))
    # Keep a margin from the two ends, where the start/end labels live.
    margin = max(1, (i1 - i0) // 12)
    return [(i, s) for i, s in ticks if i0 + margin <= i <= i1 - margin]


@dataclass
class DateLabel:
    index: int
    text: str
    role: str  # "edge" | "event" | "full" | "zoom"
    artist: object = None
    tick: object = None
    align: str = "center"
    priority: int = 0
    base_alpha: float = 0.6


FILL_TOP_ALPHA = 0.42
FILL_BOTTOM_ALPHA = 0.20  # never 0: the area under the line stays coloured down to the chart bottom


class ChartRenderer:
    def __init__(self, series: PriceSeries, brand: dict, demo: bool = False,
                 story: Story | None = None, event: Event | None = None,
                 mark: Mark | None = None, compact: bool = False,
                 header_scale: float = 1.0):
        self.s = series
        # compact: for the editor's format layouts, where the chart shares the
        # frame with a title box and a caption band. The period sits on the
        # change line and the source lines join into one, so the line itself
        # keeps its height when a news headline takes two lines.
        self.compact = compact
        # header_scale shrinks the header's type and gaps (the union safe zone leaves little height)
        self.k = header_scale
        self.demo = demo
        self.story = story or Story()
        self.event = event
        self.mark = mark
        self.sample_label = None
        self.brand = brand
        self.W = brand["frame"]["width"]
        self.H = brand["frame"]["height"]
        self.safe = SafeBox.from_brand(brand)
        c = brand["colors"]
        self.colors = c
        self.bg, self.fg, self.hl = c["background"], c["text"], c["highlight"]
        # With an event, the story ends on the event day: color and headline
        # numbers come from it, not from the faded aftermath.
        first = series.closes[0]
        last = series.closes[event.index] if event else series.closes[-1]
        self.change_pct = (last - first) / first * 100
        self.trend_color = c["up"] if last >= first else c["down"]
        self.head_font = brand["fonts"]["headline"]
        self.body_font = brand["fonts"]["body"]
        self.timeline = Timeline(len(series.closes), event.index if event else None)
        self.full_span = max(series.closes) - min(series.closes)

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

    def _renderer(self):
        return self.fig.canvas.get_renderer()

    def _wrap(self, text: str, size: float, font: str, weight, max_px: float) -> list[str]:
        """Greedy word wrap by measured pixel width."""
        probe = self._text(0, 0, "", size, font, weight, self.fg)
        lines, cur = [], ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            probe.set_text(trial)
            if cur and probe.get_window_extent(self._renderer()).width > max_px:
                lines.append(cur)
                cur = word
            else:
                cur = trial
        if cur:
            lines.append(cur)
        probe.remove()
        return lines

    def _build_static(self):
        sb = self.safe
        pad = 6  # small inner margin so anti-aliasing never touches the edge
        left = sb.left + pad
        right = sb.right - pad
        self.left, self.right = left, right
        s = self.s

        # Headline: ticker, then the live move from the first day to the drawn day.
        ticker_text = self._text(left, sb.top + pad, s.ticker, 86 * self.k, self.head_font, 800, self.fg,
                                 va="top")
        if self.demo:
            # SAMPLE DATA label, top-right of the safe zone on every frame.
            # Shrink it if a long ticker would collide with it.
            self.sample_label = self._text(
                right, sb.top + pad + 10, SAMPLE_LABEL, 44, self.head_font, 800,
                self.colors["down"], va="top", ha="right",
            )
            gap = 24
            while (self.sample_label.get_fontsize() > 20
                   and self.sample_label.get_window_extent(self._renderer()).x0
                   < ticker_text.get_window_extent(self._renderer()).x1 + gap):
                self.sample_label.set_fontsize(self.sample_label.get_fontsize() - 1)
        def below(text, gap):
            """Pixel y just under a text's box (top-left origin), plus a gap."""
            return self.H - text.get_window_extent(self._renderer()).y0 + gap

        self.change_text = self._text(
            left, below(ticker_text, 4 * self.k), fmt_pct(self.change_pct), 64 * self.k, self.head_font, 800,
            self.trend_color, va="top",
        )
        # The header change runs from the first day to the event day (or the
        # last day without an event), and the period shown matches it.
        period_end = s.dates[self.event.index] if self.event else s.dates[-1]
        period = f"{s.dates[0]:%b %-d, %Y} – {period_end:%b %-d, %Y}"
        period_text = None
        if self.compact:
            # Right of the widest change the animation can show, so they never touch.
            rend = self._renderer()
            widest = 0.0
            for c in s.closes:
                self.change_text.set_text(fmt_pct((c - s.closes[0]) / s.closes[0] * 100))
                widest = max(widest, self.change_text.get_window_extent(rend).width)
            self.change_text.set_text(fmt_pct(self.change_pct))
            cb = self.change_text.get_window_extent(rend)
            x = left + widest + 32 * self.k
            short = period
            if s.dates[0].year == period_end.year:
                short = f"{s.dates[0]:%b %-d} – {period_end:%b %-d, %Y}"
            trial = self._text(x, self.H - cb.y0 - 8, short, 30 * self.k, self.body_font, 500, self.fg,
                               va="bottom", alpha=0.8)
            self._fit_width(trial, right - x, min_size=18)
            if trial.get_window_extent(rend).x1 <= right:
                period_text = trial
                self.period_inline = True
            else:
                trial.remove()
        if period_text is None:
            period_text = self._text(left, below(self.change_text, 14 * self.k), period, 30 * self.k, self.body_font,
                                     500, self.fg, va="top", alpha=0.8)
            self.period_inline = False
        under = self.change_text if self.period_inline else period_text

        # Price readout that follows the animation: the exact close of the last
        # fully drawn day, with that day's date on the same baseline.
        self.price_text = self._text(
            left, below(under, 18 * self.k), fmt_price(s.closes[0]), 54 * self.k, self.body_font, 700,
            self.hl, va="top",
        )
        # Switch the readout to baseline alignment without moving it, so the
        # date can share its baseline.
        rend = self._renderer()
        top_box = self.price_text.get_window_extent(rend)
        self.price_text.set_verticalalignment("baseline")
        base_box = self.price_text.get_window_extent(rend)
        shift = base_box.y1 - top_box.y1  # px it moved up
        self.price_baseline = (1 - self.price_text.get_position()[1]) * self.H + shift
        self.price_text.set_y(self.fy(self.price_baseline))
        self.price_date_text = self._text(
            left, self.price_baseline, "", 28 * self.k, self.body_font, 500, self.fg, va="baseline",
            alpha=0.7,
        )

        # Event callout band, between the header and the chart.
        y = below(self.price_text, 26 * self.k)
        self.callout = []
        if self.event:
            e = self.event
            color = self.colors["up"] if e.move_pct >= 0 else self.colors["down"]
            line1 = f"{e.date:%b %-d}: {fmt_pct(e.move_pct)} in one day"
            t1 = self._text(left, y, line1, 40 * self.k, self.head_font, 800, color, va="top")
            self._fit_width(t1, right - left, min_size=20)
            self.callout.append((t1, 1.0))
            y = below(t1, 12 * self.k)
            note = self.story.headline or (e.how_found if e.auto else None)
            if note:
                size = 30 * self.k
                lines = self._wrap(note, size, self.body_font, 500, right - left)
                while len(lines) > 2 and size > 20:
                    size -= 1
                    lines = self._wrap(note, size, self.body_font, 500, right - left)
                if len(lines) > 2:
                    raise StoryError("The headline is too long for two lines on screen; "
                                     "shorten it (about 90 characters at most).")
                for ln in lines:
                    t = self._text(left, y, ln, size, self.body_font, 500, self.fg, va="top")
                    self.callout.append((t, 0.9))
                    y = below(t, 6)
            y += 20 * self.k

        # Price labels sit in their own column left of the chart, so the line
        # can never cross them. Labels are exact closes: the low, the high and
        # their midpoint of what is drawn and in view.
        self.price_labels = [
            self._text(left, 0, "", 24, self.body_font, 500, self.fg,
                       va="center", ha="left", alpha=0.6)
            for _ in range(3)
        ]
        widest = max((fmt_price(v) for v in (min(s.closes), max(s.closes))), key=len) + "0"
        probe = self._text(0, 0, widest, 24, self.body_font, 500, self.fg)
        label_w = probe.get_window_extent(self._renderer()).width
        probe.remove()

        # Chart area, to the right of the label column.
        chart_top = y + 20 * self.k
        source_lines = 2 if self.story.headline and not self.compact else 1
        self.date_y = sb.bottom - 105 - 46 * (source_lines - 1)
        chart_bottom = self.date_y - 22
        chart_left = left + label_w + 18
        self.chart_box = (chart_left, chart_top, right, chart_bottom)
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

        label_tf = blended_transform_factory(self.fig.transFigure, ax.transData)
        self.gridlines = []
        for label in self.price_labels:
            label.set_transform(label_tf)
            self.gridlines.append(ax.axhline(0, color=self.fg, alpha=0.10, lw=2))

        # Gradient fill under the line: an image clipped to the area below it.
        rgb = to_rgb(self.trend_color)
        grad = np.zeros((256, 2, 4))
        grad[..., :3] = rgb
        # Mitch, 2026-12-20 (permanent): the colour under the line runs ALL the way down to the bottom of the
        # chart, never fading out into a dark band above the axis. It only softens (FILL_TOP -> FILL_BOTTOM).
        grad[..., 3] = np.linspace(FILL_TOP_ALPHA, FILL_BOTTOM_ALPHA, 256)[:, None]
        self.fill_img = ax.imshow(grad, aspect="auto", origin="upper", interpolation="bicubic",
                                  extent=(0, 1, 0, 1), zorder=1)
        self.fill_poly = None

        # The event day's segment is drawn in the highlight color so it stands
        # out whichever way the rest of the line is going.
        ev_color = self.hl
        (self.ev_vline,) = ax.plot([], [], color=self.hl, lw=2.5, ls=(0, (4, 4)), alpha=0, zorder=2)
        (self.glow,) = ax.plot([], [], color=self.trend_color, lw=22, alpha=0.12,
                               solid_capstyle="round", zorder=3)
        (self.line,) = ax.plot([], [], color=self.trend_color, lw=7, solid_capstyle="round",
                               solid_joinstyle="round", zorder=4)
        # After the event the price keeps going only as a faint gray line, so
        # the event stays the focus.
        (self.after_line,) = ax.plot([], [], color="#9aa0b4", lw=5, alpha=0.45,
                                     solid_capstyle="round", solid_joinstyle="round", zorder=3)
        (self.ev_glow,) = ax.plot([], [], color=ev_color, lw=24, alpha=0.25,
                                  solid_capstyle="round", zorder=4)
        (self.ev_seg,) = ax.plot([], [], color=ev_color, lw=9, solid_capstyle="round", zorder=5)
        (self.ev_ring,) = ax.plot([], [], "o", mfc="none", mec=self.hl, mew=4, zorder=6)
        (self.ev_dot,) = ax.plot([], [], "o", ms=16, color=self.hl, mec=self.bg, mew=3, zorder=6)
        (self.dot,) = ax.plot([], [], "o", ms=22, color=self.hl, mec=self.bg, mew=4, zorder=7)
        # Second date (for example launch day): a thin dotted drop line and a
        # small hollow ring in muted gray, under the main line, so it never
        # competes with the event.
        (self.mark_vline,) = ax.plot([], [], color=MARK_COLOR, lw=2, ls=(0, (1.5, 4)), alpha=0,
                                     zorder=2)
        (self.mark_dot,) = ax.plot([], [], "o", ms=12, mfc=self.bg, mec=MARK_COLOR, mew=3,
                                   alpha=0, zorder=3.5)

        self._build_date_labels()

        # Source lines, always on screen. Shrink each until it fits the safe width.
        day_kind = "daily close"
        if s.last_is_intraday:
            day_kind += f"; {s.dates[-1]:%b %-d} is intraday"
        lines = [f"Prices: {s.source} · {day_kind}"]
        if self.story.headline:
            news = f"News: {self.story.headline_source}"
            if self.compact:
                lines[0] += f" · {news}"
            else:
                lines.append(news)
        yb = sb.bottom - pad
        for ln in reversed(lines):
            t = self._text(left, yb, ln, 24, self.body_font, 500, self.fg, va="bottom", alpha=0.75)
            self._fit_width(t, right - left, min_size=14)
            yb = self.H - t.get_window_extent(self._renderer()).y1 - 6

    def _build_date_labels(self):
        s, n = self.s, len(self.s.dates)
        labels: list[DateLabel] = [
            DateLabel(0, f"{s.dates[0]:%b %-d}", "edge", align="left", priority=3, base_alpha=0.85),
            DateLabel(n - 1, f"{s.dates[-1]:%b %-d}", "edge", align="right", priority=3,
                      base_alpha=0.85),
        ]
        if self.event:
            labels.append(DateLabel(self.event.index, f"{self.event.date:%b %-d}", "event",
                                    priority=4, base_alpha=1.0))
        if self.mark:
            m = self.mark
            text = f"{m.label} {m.date:%b %-d}" if m.label else f"{m.date:%b %-d}"
            labels.append(DateLabel(m.index, text, "mark", priority=2.5, base_alpha=0.8))
        for i, txt in pick_date_ticks(s.dates, 0, n - 1):
            labels.append(DateLabel(i, txt, "full", priority=1))
        if self.event:
            z0, z1 = self.zoom_window()
            for i, txt in pick_date_ticks(s.dates, max(0, math.ceil(z0)), min(n - 1, int(z1))):
                labels.append(DateLabel(i, txt, "zoom", priority=2))
        for lb in labels:
            is_event = lb.role == "event"
            color = self.hl if is_event else MARK_COLOR if lb.role == "mark" else self.fg
            lb.artist = self._text(
                0, self.date_y, lb.text, {"edge": 22, "event": 24}.get(lb.role, 20),
                self.body_font, 700 if is_event else 500, color,
                va="top", ha=lb.align, alpha=0,
            )
            lb.tick = Line2D([0, 0], [0, 0], transform=self.fig.transFigure, lw=2,
                             color=color, alpha=0)
            self.fig.add_artist(lb.tick)
        self.date_labels = labels

    def _fit_width(self, text, max_px: float, min_size: float):
        while (text.get_fontsize() > min_size
               and text.get_window_extent(self._renderer()).width > max_px):
            text.set_fontsize(text.get_fontsize() - 1)

    # ------------------------------------------------------------ camera

    def full_window(self) -> tuple[float, float]:
        n = len(self.s.closes)
        pad = max(0.5, (n - 1) * 0.03)  # room for the end dot and round caps
        return -pad, n - 1 + pad

    def zoom_window(self) -> tuple[float, float]:
        n = len(self.s.closes)
        f0, f1 = self.full_window()
        if not self.event:
            return f0, f1
        e = self.event.index
        w = min(f1 - f0, max(14.0, 0.32 * (n - 1)))
        x0 = e - 0.62 * w
        x0 = clamp(x0, f0, f1 - w)
        return x0, x0 + w

    def view(self, t: float, head: float) -> tuple[float, float]:
        z = self.timeline.zoom(t)
        (f0, f1), (z0, z1) = self.full_window(), self.zoom_window()
        # Wide shot that grows with the line, so the drawing always fills the
        # chart: it starts as a close-up on the first days and ends on the whole range.
        min_w = max(8.0, 0.18 * (f1 - f0))
        reach = head + 0.06 * min_w + (f1 - (len(self.s.closes) - 1))
        w0, w1 = f0, clamp(reach, f0 + min_w, f1)
        x0, x1 = lerp(w0, z0, z), lerp(w1, z1, z)
        # The camera always keeps the drawing head in view.
        margin = min(0.06 * (x1 - x0), f1 - head)
        if head + margin > x1:
            x0, x1 = x0 + head + margin - x1, head + margin
        return x0, x1

    def value_at(self, x: float) -> float:
        c = self.s.closes
        k = int(math.floor(clamp(x, 0, len(c) - 1)))
        if k >= len(c) - 1:
            return c[-1]
        return lerp(c[k], c[k + 1], x - k)

    def y_limits(self, x0: float, head: float) -> tuple[float, float]:
        """Fit the drawn, in-view part of the line. Uses the line's value at the
        view edge too, so the limits move smoothly as points scroll out."""
        a = max(0.0, x0)
        vals = [self.value_at(a), self.value_at(head)]
        vals += self.s.closes[math.ceil(a): int(math.floor(head)) + 1]
        lo, hi = min(vals), max(vals)
        mid = (lo + hi) / 2
        span = max(hi - lo, abs(mid) * 0.03, self.full_span * 0.4, 0.01)
        if hi - lo < span:
            lo, hi = mid - span / 2, mid + span / 2
        return lo - span * 0.10, hi + span * 0.16

    def x_to_px(self, x: float, view: tuple[float, float]) -> float:
        cl, _, cr, _ = self.chart_box
        return cl + (x - view[0]) / (view[1] - view[0]) * (cr - cl)

    # ------------------------------------------------------------- frame

    def draw_progress(self, progress: float):
        """Draw the frame at animation time `progress` (0 = start, 1 = end)."""
        self.draw_frame(progress)

    def draw_frame(self, t: float):
        s, n = self.s, len(self.s.closes)
        t = clamp(t)
        head = self.timeline.head(t)
        k = int(math.floor(head + 1e-9))
        xs = list(range(k + 1))
        ys = s.closes[: k + 1]
        if head > k + 1e-9:
            xs.append(head)
            ys.append(self.value_at(head))
        x0, x1 = self.view(t, head)
        ylo, yhi = self.y_limits(x0, head)
        ax = self.ax
        ax.set_xlim(x0, x1)
        ax.set_ylim(ylo, yhi)

        # Split the line at the event: everything after it is the faded aftermath.
        e = self.event.index if self.event else None
        if e is not None and head > e:
            cut = e + 1
            main_xs, main_ys = xs[:cut], ys[:cut]
            self.after_line.set_data(xs[e:], ys[e:])
            self.dot.set_data([], [])
        else:
            main_xs, main_ys = xs, ys
            self.after_line.set_data([], [])
            self.dot.set_data([xs[-1]], [ys[-1]])
        self.line.set_data(main_xs, main_ys)
        self.glow.set_data(main_xs, main_ys)
        if self.fill_poly is not None:
            self.fill_poly.remove()
        self.fill_poly = ax.fill_between(main_xs, main_ys, ylo, color="none", lw=0)
        self.fill_img.set_extent((x0, x1, ylo, yhi))
        self.fill_img.set_clip_path(self.fill_poly.get_paths()[0], transform=ax.transData)

        # Header readouts: exact close of the last fully drawn day, stopping at
        # the event day so the aftermath never takes the focus.
        if e is not None:
            k = min(k, e)
        hk = k
        if getattr(self, "header_final", False):
            # hook scene: the header shows the final exact readout from frame 1 (no running numbers)
            hk = n - 1 if e is None else min(e, n - 1)
        cur = s.closes[hk]
        chg = (cur - s.closes[0]) / s.closes[0] * 100
        self.change_text.set_text("" if getattr(self, "hide_change", False) else fmt_pct(chg))
        self.change_text.set_color(self.colors["up"] if chg >= 0 else self.colors["down"])
        self.price_text.set_text("" if getattr(self, "hide_price", False) else fmt_price(cur))
        rend = self._renderer()
        pb = self.price_text.get_window_extent(rend)
        intraday = " (intraday)" if s.last_is_intraday and hk == n - 1 else ""
        self.price_date_text.set_text(f"{s.dates[hk]:%b %-d, %Y}{intraday}")
        self.price_date_text.set_position((self.fx(pb.x1 + 16), self.fy(self.price_baseline)))

        # Price labels: exact closes of the drawn days in view.
        in_view = [s.closes[i] for i in range(max(0, math.ceil(x0)), k + 1)] or [s.closes[k]]
        lo, hi = min(in_view), max(in_view)
        levels = [lo, (lo + hi) / 2, hi]
        px_per_unit = (self.chart_box[3] - self.chart_box[1]) / (yhi - ylo)
        min_gap = 50 / px_per_unit  # label boxes are about 40 px tall
        shown = [True, hi - lo >= 2 * min_gap, hi - lo >= min_gap]
        for label, grid, v, on in zip(self.price_labels, self.gridlines, levels, shown):
            label.set_visible(on)
            grid.set_visible(on)
            label.set_text(fmt_price(v))
            label.set_position((self.fx(self.left), v))
            grid.set_ydata([v, v])

        self._draw_mark(head, ylo)
        self._draw_event(t, head, ylo)
        self._draw_date_labels(t, head, (x0, x1))

    def _draw_mark(self, head: float, ylo: float):
        m = self.mark
        if not m:
            return
        a = clamp((head - m.index) / 1.5)  # fades in as the line passes it
        if a <= 0:
            self.mark_vline.set_data([], [])
            self.mark_dot.set_data([], [])
            return
        self.mark_vline.set_data([m.index, m.index], [ylo, m.close])
        self.mark_vline.set_alpha(0.45 * a)
        self.mark_dot.set_data([m.index], [m.close])
        self.mark_dot.set_alpha(0.9 * a)

    def _draw_event(self, t: float, head: float, ylo: float):
        ev = self.event
        if not ev:
            return
        e = ev.index
        # Event segment: the day-before close to the event close, drawn as the head passes.
        if head > e - 1:
            hx = min(head, e)
            seg = ([e - 1, hx], [ev.prev_close, self.value_at(hx)])
        else:
            seg = ([], [])
        self.ev_seg.set_data(*seg)
        self.ev_glow.set_data(*seg)
        age = self.timeline.event_age(t)
        if age is None:
            for a in (self.ev_vline, self.ev_ring, self.ev_dot):
                a.set_data([], [])
            for txt, _ in self.callout:
                txt.set_alpha(0)
            return
        self.ev_dot.set_data([e], [ev.close])
        self.ev_vline.set_data([e, e], [ylo, ev.close])
        self.ev_vline.set_alpha(0.55 * smoothstep(age / 0.05))
        # Two expanding rings, then rest.
        # Two quick rings, then a slow gentle pulse that keeps the eye on the event.
        if age < 0.18:
            ring_t = (age % 0.09) / 0.09
        else:
            ring_t = ((age - 0.18) % 0.16) / 0.16
        if ring_t is None:
            self.ev_ring.set_data([], [])
        else:
            self.ev_ring.set_data([e], [ev.close])
            self.ev_ring.set_markersize(20 + 70 * ease_out_cubic(ring_t))
            self.ev_ring.set_alpha((0.9 if age < 0.18 else 0.45) * (1 - ring_t))
        # Callout: fade in and rise a little.
        a = smoothstep(age / 0.06)
        for txt, base in self.callout:
            txt.set_alpha(base * a)
            if not hasattr(txt, "_home"):
                txt._home = txt.get_position()
            hx, hy = txt._home
            txt.set_position((hx, hy - (1 - a) * 0.008))

    def _draw_date_labels(self, t: float, head: float, view: tuple[float, float]):
        z = self.timeline.zoom(t)
        rend = self._renderer()
        cl, _, cr, cb = self.chart_box
        age = self.timeline.event_age(t)
        cands = []
        for lb in self.date_labels:
            x = lb.index
            if not (view[0] - 1e-6 <= x <= view[1] + 1e-6):
                alpha = 0.0
            elif lb.role == "edge":
                alpha = 1.0
            elif lb.role == "event":
                alpha = 0.0 if age is None else smoothstep(age / 0.05)
            elif lb.role == "mark":
                alpha = clamp((head - x) / 1.5)
            else:
                # Crossfade the wide-shot and close-up label sets around z=0.25,
                # so the two sets are never shown mixed for long.
                w_full = smoothstep((0.25 - z) / 0.15 + 0.5)
                weight = w_full if lb.role == "full" else 1 - w_full
                reveal = clamp((head - x) / 1.5)  # fade in as the line passes it
                alpha = weight * reveal
            px = self.x_to_px(x, view)
            if lb.align == "left":
                px = max(px, cl)
            elif lb.align == "right":
                px = min(px, cr)
            lb.artist.set_x(self.fx(px))
            lb.tick.set_data([self.fx(self.x_to_px(x, view))] * 2,
                             [self.fy(cb + 4), self.fy(cb + 14)])
            if alpha > 0.02:
                cands.append((lb, alpha))
            else:
                lb.artist.set_visible(False)
                lb.tick.set_visible(False)
        # Higher-priority labels claim space first; anything that would touch a
        # kept label or leave the chart's width is hidden.
        cands.sort(key=lambda c: (-c[0].priority, -c[1]))
        kept = []
        for lb, alpha in cands:
            lb.artist.set_visible(True)
            bb = lb.artist.get_window_extent(rend)
            fits = bb.x0 >= cl - 0.5 and bb.x1 <= cr + 0.5
            clash = any(bb.x0 < k.x1 + 12 and bb.x1 > k.x0 - 12 for k in kept)
            if fits and not clash:
                kept.append(bb)
                lb.artist.set_alpha(lb.base_alpha * alpha)
                lb.tick.set_visible(True)
                lb.tick.set_alpha({"event": 0.9, "mark": 0.6}.get(lb.role, 0.35) * alpha)
            else:
                lb.artist.set_visible(False)
                lb.tick.set_visible(False)

    def render_rgba(self) -> bytes:
        self.fig.canvas.draw()
        return bytes(self.fig.canvas.buffer_rgba())

    def visible_texts(self):
        return [tx for tx in self.fig.texts if tx.get_visible() and tx.get_text()
                and tx.get_alpha() != 0]

    def out_of_safe_zone(self) -> list[str]:
        """Names of drawn elements whose pixel box leaves the safe zone. Lines and
        markers are clipped to the chart axes, so the axes box covers them."""
        self.fig.canvas.draw()
        renderer = self._renderer()
        sb = self.safe
        problems = []
        artists = self.visible_texts() + [self.ax]
        artists += [lb.tick for lb in self.date_labels if lb.tick.get_visible()]
        for a in artists:
            bb = a.get_window_extent(renderer)
            # Matplotlib boxes use a bottom-left origin; convert to top-left.
            x0, x1 = bb.x0, bb.x1
            y0, y1 = self.H - bb.y1, self.H - bb.y0
            if x0 < sb.left - 0.5 or x1 > sb.right + 0.5 or y0 < sb.top - 0.5 or y1 > sb.bottom + 0.5:
                label = a.get_text() if hasattr(a, "get_text") else type(a).__name__
                problems.append(f"{label!r} at x {x0:.0f}-{x1:.0f}, y {y0:.0f}-{y1:.0f}")
        return problems

    def overlapping_texts(self) -> list[str]:
        """Pairs of visible texts whose boxes touch, plus texts inside the chart."""
        self.fig.canvas.draw()
        rend = self._renderer()
        texts = self.visible_texts()
        boxes = [(tx, tx.get_window_extent(rend)) for tx in texts]
        chart = self.ax.get_window_extent(rend)
        out = []
        for i, (a, ba) in enumerate(boxes):
            if ba.overlaps(chart):
                out.append(f"{a.get_text()!r} overlaps the chart")
            for b, bb in boxes[i + 1:]:
                if ba.overlaps(bb):
                    out.append(f"{a.get_text()!r} overlaps {b.get_text()!r}")
        return out


# ------------------------------------------------------------ sources


def log_chart_source(out: Path, job: str, series: PriceSeries, demo: bool) -> None:
    """Add (or replace) this chart's entry in assets/<id>/sources.json."""
    path = ASSETS_DIR / job / "sources.json"
    try:
        rel = out.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        rel = str(out)
    entry = {
        "file": rel,
        "asset": f"chart:{out.name}",
        "type": "price chart",
        "source": "generated",
        "data_source": series.source,
        "data_file": out.with_suffix(".prices.csv").name,
        "sample_data": demo,
        "license": "own work",
        "credit_required": False,
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    data = []
    if path.exists():
        data = json.loads(path.read_text())
        if isinstance(data, dict):
            data = data.get("assets", [])
    data = [d for d in data if d.get("file") != rel]
    data.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


# ---------------------------------------------------------------- video


def require_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError(
            "FFmpeg was not found on PATH. Install it (macOS: `brew install ffmpeg`, "
            "Ubuntu: `sudo apt install ffmpeg`, Windows: `winget install ffmpeg`) and retry."
        )
    return path


def check_layout(renderer: ChartRenderer, times=(0.0, 0.35, 0.5, 0.6, 0.75, 1.0)):
    """Check sample frames before spending time on the encode: everything inside
    the safe zone and no text touching other text or the chart."""
    for t in times:
        renderer.draw_frame(t)
        bad = renderer.out_of_safe_zone()
        if bad:
            raise RuntimeError(f"Elements outside the safe zone at t={t}:\n  " + "\n  ".join(bad))
        clash = renderer.overlapping_texts()
        if clash:
            raise RuntimeError(f"Overlapping text at t={t}:\n  " + "\n  ".join(clash))


def render_video(renderer: ChartRenderer, out_path: Path, seconds: float = 5.0, fps: int = 30):
    """Encode to a temporary file and move it into place only on success, so a
    failed run never leaves a video behind."""
    ffmpeg = require_ffmpeg()
    frames = int(round(seconds * fps))
    check_layout(renderer)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_name(out_path.stem + ".partial" + out_path.suffix)
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{renderer.W}x{renderer.H}",
        "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "18",
        "-movflags", "+faststart", str(tmp_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    ok = False
    try:
        try:
            for i in range(frames):
                renderer.draw_frame(i / max(1, frames - 1))
                proc.stdin.write(renderer.render_rgba())
        finally:
            proc.stdin.close()
            code = proc.wait()
        if code != 0:
            raise RuntimeError(f"FFmpeg exited with code {code}")
        tmp_path.replace(out_path)
        ok = True
    finally:
        if not ok:
            tmp_path.unlink(missing_ok=True)


# ------------------------------------------------------------------ cli


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ticker", nargs="?", help="Stock ticker, for example AAPL (or set it in --story)")
    p.add_argument("--start", type=dt.date.fromisoformat,
                   help="YYYY-MM-DD. Default: picked around the event day")
    p.add_argument("--end", type=dt.date.fromisoformat,
                   help="YYYY-MM-DD (inclusive). Default: picked around the event day")
    p.add_argument("--story", type=Path,
                   help="Story JSON, for example data/<id>/topic.json (see pipeline/README.md)")
    p.add_argument("--kind", choices=STORY_KINDS,
                   help="drop, climb, news or general. Without --event-date, drop/climb/news "
                        "find the biggest one-day move in the data")
    p.add_argument("--event-date", type=dt.date.fromisoformat,
                   help="YYYY-MM-DD: the trading day the price reacted to the story")
    p.add_argument("--event-time",
                   help="HH:MM New York time of the news; at or after 16:00 the reaction "
                        "day is the next trading day")
    p.add_argument("--headline", help="Real headline from research, shown on screen")
    p.add_argument("--headline-source", help="Who published the headline (shown on screen)")
    p.add_argument("--mark-date", type=dt.date.fromisoformat,
                   help="YYYY-MM-DD: a second date to point out quietly, for example a launch day")
    p.add_argument("--mark-label",
                   help=f"Short label for --mark-date (at most {MARK_LABEL_MAX} characters), "
                        "for example Launch")
    p.add_argument("--job",
                   help="Job id, for example job-0001: write to assets/<id>/ and log the chart "
                        "in assets/<id>/sources.json")
    p.add_argument("--keep-today", action="store_true",
                   help="Keep today's row while the market is open, labelled intraday")
    p.add_argument("--out", type=Path,
                   help="Output .mp4 (default: assets/<id>/chart_<TICKER>_<start>_<end>.mp4 with "
                        "--job, else output/<TICKER>_<start>_<end>.mp4)")
    p.add_argument("--seconds", type=float,
                   help="Length in seconds. Default: 5, or 8 when there is an event")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--demo", action="store_true",
                   help="Use made-up sample prices (or --prices-csv) and show a SAMPLE DATA label. "
                        "Without it, only real prices fetched from Yahoo Finance are used.")
    p.add_argument("--prices-csv", type=Path,
                   help="With --demo only: use a Date,Close CSV instead of generated sample prices")
    p.add_argument("--source-label", default=None,
                   help="With --demo only: on-screen source text for --prices-csv")
    return p.parse_args(argv)


def resolve_inputs(args) -> tuple[str, Story, dt.date | None, dt.date | None]:
    """Merge --story with CLI flags (flags win)."""
    fields, story = ({}, Story())
    if args.story:
        fields, story = load_story(args.story)
    ticker = args.ticker or fields.get("ticker")
    if not ticker:
        raise StoryError("Give a ticker, either as the first argument or in the story file.")
    if args.kind:
        story.kind = args.kind
    if args.event_date:
        story.event_date = args.event_date
    if args.event_time:
        story.event_time = args.event_time
    if args.headline:
        story.headline = args.headline
    if args.headline_source:
        story.headline_source = args.headline_source
    if args.mark_date:
        story.mark_date = args.mark_date
    if args.mark_label:
        story.mark_label = args.mark_label
    start = args.start or (dt.date.fromisoformat(fields["start"]) if fields.get("start") else None)
    end = args.end or (dt.date.fromisoformat(fields["end"]) if fields.get("end") else None)
    validate_story(story)
    return ticker, story, start, end


def main(argv=None, today: dt.date | None = None) -> int:
    args = parse_args(argv)
    today = today or dt.datetime.now(MARKET_TZ).date()
    try:
        ticker, story, start, end = resolve_inputs(args)
    except (StoryError, ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if not args.demo and (args.prices_csv or args.source_label):
        print("Error: --prices-csv and --source-label are only allowed with --demo. "
              "Without --demo the tool uses real prices from Yahoo Finance only.", file=sys.stderr)
        return 2
    if story.event_date is None and not story.wants_auto_event() and not (start and end):
        print("Error: give --start and --end, or a story event (--event-date, or --kind "
              "drop/climb/news to find the biggest move).", file=sys.stderr)
        return 2
    if args.job and not JOB_ID_RE.match(args.job):
        print(f"Error: --job {args.job!r} is not a valid job id (for example job-0001).",
              file=sys.stderr)
        return 2
    if start and end and end <= start:
        print("--end must be after --start", file=sys.stderr)
        return 2
    brand = json.loads(BRAND_PATH.read_text())

    def get_prices(a: dt.date, b: dt.date) -> PriceSeries:
        if args.demo:
            if args.prices_csv:
                return load_prices_csv(args.prices_csv, ticker,
                                       args.source_label or args.prices_csv.name)
            return demo_prices(ticker, a, b)
        return fetch_prices(ticker, a, b, keep_today=args.keep_today)

    try:
        require_ffmpeg()
        ensure_fonts()
        # 1. Find the event day if the story didn't give one.
        if story.event_date is None and story.wants_auto_event():
            a = start or today - dt.timedelta(days=AUTO_LOOKBACK_DAYS)
            b = end or today
            ev = find_event(get_prices(a, b), story)
            story.event_date = ev.date
            auto_how = ev.how_found
            if not (start and end):
                print(f"Biggest one-day {story.kind if story.kind != 'news' else 'move'}: "
                      f"{ev.date} ({ev.move_pct:+.2f}%)")
        else:
            auto_how = None
        # 2. Timeframe: given, or framed around the event day.
        if story.event_date is not None and not (start and end):
            ds, de = default_window(story.event_date, today)
            start, end = start or ds, end or de
        series = get_prices(start, end)
        event = find_event(series, story)
        if event and auto_how:
            event.auto, event.how_found = True, auto_how
        if event and event.auto and (start and end) and auto_how and not args.start:
            # The window was re-framed, so the "biggest in this period" note
            # must still hold for the frame shown. Check it against this data.
            again = find_event(series, Story(kind=story.kind))
            if again.index != event.index:
                event.how_found = ""
        mark = find_mark(series, story, event)
        tag = "_SAMPLE" if args.demo else ""
        default_name = f"{series.ticker}_{series.dates[0]}_{series.dates[-1]}{tag}.mp4"
        out = args.out or (ASSETS_DIR / args.job / f"chart_{default_name}" if args.job
                           else OUTPUT_DIR / default_name)
        seconds = args.seconds or (8.0 if event else 5.0)
        renderer = ChartRenderer(series, brand, demo=args.demo, story=story, event=event,
                                 mark=mark)
        render_video(renderer, out, seconds, args.fps)
        save_prices_csv(series, out.with_suffix(".prices.csv"))
        record = {
            "ticker": series.ticker,
            "start": series.dates[0].isoformat(),
            "end": series.dates[-1].isoformat(),
            "price_source": series.source,
            "last_day_intraday": series.last_is_intraday,
            "demo": args.demo,
            "story": {k: (v.isoformat() if isinstance(v, dt.date) else v)
                      for k, v in asdict(story).items()},
            "event": None if not event else {
                **{k: (v.isoformat() if isinstance(v, dt.date) else v)
                   for k, v in asdict(event).items()},
            },
            "mark": None if not mark else {
                k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in asdict(mark).items()},
        }
        out.with_suffix(".story.json").write_text(json.dumps(record, indent=2) + "\n")
        if args.job:
            log_chart_source(out, args.job, series, args.demo)
    except DataFetchError as e:
        print(f"Error: {e}\nNo video was created. Real prices are required; "
              "use --demo only for sample output.", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001 - report any failure plainly
        print(f"Error: {e}\nNo video was created.", file=sys.stderr)
        return 1
    plt.close("all")
    kind = "SAMPLE DATA" if args.demo else series.source
    ev_txt = f", event {event.date} {event.move_pct:+.2f}%" if event else ""
    print(f"Wrote {out} [{kind}] ({len(series.closes)} trading days, "
          f"{series.closes[0]:.2f} -> {series.closes[-1]:.2f}, {renderer.change_pct:+.1f}%{ev_txt})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
