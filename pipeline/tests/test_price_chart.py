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


# ------------------------------------------------- real data only / --demo


def test_demo_video_shows_sample_label_inside_safe_zone():
    for ticker in ("AAPL", "GOOGL", "BRK-B"):
        r = pc.ChartRenderer(fake_series(ticker=ticker), BRAND, demo=True)
        for p in (0.0, 1.0):
            r.draw_progress(p)
            assert r.out_of_safe_zone() == []
        assert r.sample_label is not None and r.sample_label.get_visible()
        assert r.sample_label.get_text() == "SAMPLE DATA"
        r.fig.canvas.draw()
        rend = r.fig.canvas.get_renderer()
        label_box = r.sample_label.get_window_extent(rend)
        for t in r.fig.texts:
            if t is not r.sample_label:
                assert not label_box.overlaps(t.get_window_extent(rend)), t.get_text()


def test_real_render_has_no_sample_label():
    r = pc.ChartRenderer(fake_series(), BRAND)
    assert r.sample_label is None
    assert "SAMPLE DATA" not in [t.get_text() for t in r.fig.texts]


def test_fetch_failure_stops_without_video(tmp_path, monkeypatch, capsys):
    def boom(*a, **k):
        raise pc.DataFetchError("simulated network failure")

    monkeypatch.setattr(pc, "fetch_prices", boom)
    out = tmp_path / "real.mp4"
    code = pc.main(["AAPL", "--start", "2025-01-01", "--end", "2025-03-31", "--out", str(out)])
    assert code == 1
    assert list(tmp_path.iterdir()) == []
    assert "simulated network failure" in capsys.readouterr().err


def test_yfinance_errors_become_fetch_errors(monkeypatch):
    import yfinance as yf

    class Broken:
        def __init__(self, *a, **k):
            pass

        def history(self, *a, **k):
            raise ConnectionError("proxy said no")

    monkeypatch.setattr(yf, "Ticker", Broken)
    with pytest.raises(pc.DataFetchError, match="proxy said no"):
        pc.fetch_prices("AAPL", dt.date(2025, 1, 1), dt.date(2025, 3, 31))


def test_csv_prices_need_demo_flag(tmp_path):
    csv_path = tmp_path / "p.csv"
    csv_path.write_text("Date,Close\n2025-01-02,100\n2025-01-03,101\n")
    out = tmp_path / "x.mp4"
    code = pc.main(["AAPL", "--start", "2025-01-01", "--end", "2025-01-31",
                    "--prices-csv", str(csv_path), "--out", str(out)])
    assert code == 2
    assert not out.exists()


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_demo_run_makes_labelled_video(tmp_path):
    out = tmp_path / "demo.mp4"
    code = pc.main(["AAPL", "--start", "2025-01-01", "--end", "2025-03-31", "--demo",
                    "--seconds", "1", "--out", str(out)])
    assert code == 0 and out.exists()
    assert not list(tmp_path.glob("*.partial*"))
