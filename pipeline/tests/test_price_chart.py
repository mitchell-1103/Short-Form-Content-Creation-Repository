"""Offline tests for pipeline/price_chart.py. They use made-up prices, so they
check layout and encoding only, never market numbers. Run: python -m pytest pipeline/tests"""

import datetime as dt
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import price_chart as pc  # noqa: E402

BRAND = json.loads(pc.BRAND_PATH.read_text())


def fake_series(n=120, start=100.0, step=0.5, ticker="TEST"):
    d0 = dt.date(2025, 1, 1)
    dates = [d0 + dt.timedelta(days=i) for i in range(n)]
    closes = [start + step * i + (5 if i % 7 == 0 else 0) for i in range(n)]
    return pc.PriceSeries(ticker, dates, closes, "Test data, not real prices, with a long source label")


@pytest.fixture(scope="module", autouse=True)
def fonts():
    pc.ensure_fonts()


def test_safe_box_matches_brand():
    sb = pc.SafeBox.from_brand(BRAND)
    assert (round(sb.left), round(sb.top), round(sb.right), round(sb.bottom)) == (54, 154, 950, 1536)


@pytest.mark.parametrize("series", [
    fake_series(),
    fake_series(step=-0.5, ticker="BRK-B"),
    fake_series(n=2),
    fake_series(start=4000, step=30),
    fake_series(step=0),  # flat line
])
@pytest.mark.parametrize("progress", [0.0, 0.5, 1.0])
def test_everything_inside_safe_zone(series, progress):
    r = pc.ChartRenderer(series, BRAND)
    r.draw_progress(progress)
    assert r.out_of_safe_zone() == []


@pytest.mark.skipif(not shutil.which("ffprobe"), reason="FFmpeg not installed")
def test_video_is_vertical_and_five_seconds(tmp_path):
    out = tmp_path / "t.mp4"
    pc.render_video(pc.ChartRenderer(fake_series(), BRAND), out, seconds=5, fps=30)
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,nb_frames:format=duration", "-of", "json", str(out),
    ]))
    s = info["streams"][0]
    assert (s["width"], s["height"]) == (1080, 1920)
    assert int(s["nb_frames"]) == 150
    assert abs(float(info["format"]["duration"]) - 5.0) < 0.05


@pytest.mark.parametrize("series", [fake_series(), fake_series(step=-0.5), fake_series(step=0)])
def test_price_labels_never_touch_the_chart_line(series):
    r = pc.ChartRenderer(series, BRAND)
    r.draw_progress(1.0)
    r.fig.canvas.draw()
    rend = r.fig.canvas.get_renderer()
    chart_x0 = r.ax.get_window_extent(rend).x0
    for label in r.price_labels:
        assert label.get_window_extent(rend).x1 < chart_x0


def test_price_labels_are_exact_low_mid_high():
    s = fake_series()
    r = pc.ChartRenderer(s, BRAND)
    lo, hi = min(s.closes), max(s.closes)
    assert [t.get_text() for t in r.price_labels] == [pc.fmt_price(v) for v in (lo, (lo + hi) / 2, hi)]
