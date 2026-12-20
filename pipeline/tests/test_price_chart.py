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
    assert (round(sb.left), round(sb.top), round(sb.right), round(sb.bottom)) == (65, 250, 929, 1382)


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
    r.draw_progress(1.0)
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


# ------------------------------------------------------ story-driven charts


def weekday_series(n=80, ticker="TEST", jump_at=None, jump=0.0):
    """Made-up weekday closes; optional one-day jump (in percent) at index jump_at."""
    d, dates, closes, price = dt.date(2025, 3, 3), [], [], 100.0
    while len(dates) < n:
        if d.weekday() < 5:
            i = len(dates)
            price = price * (1 + jump / 100) if i == jump_at else price + (0.3 if i % 3 else -0.5)
            dates.append(d)
            closes.append(round(price, 2))
        d += dt.timedelta(days=1)
    return pc.PriceSeries(ticker, dates, closes, "Test data, not real prices")


def test_event_date_on_weekend_moves_to_next_trading_day():
    s = weekday_series()
    sat = next(d for d in (s.dates[10] + dt.timedelta(days=k) for k in range(7)) if d.weekday() == 5)
    ev = pc.find_event(s, pc.Story(kind="news", event_date=sat))
    assert ev.date.weekday() == 0 and ev.date > sat
    assert ev.prev_close == s.closes[ev.index - 1] and ev.close == s.closes[ev.index]
    assert ev.move_pct == pytest.approx((ev.close - ev.prev_close) / ev.prev_close * 100)


@pytest.mark.parametrize("kind,jump", [("drop", -12.0), ("climb", 15.0), ("news", -20.0)])
def test_auto_event_finds_biggest_move(kind, jump):
    s = weekday_series(jump_at=40, jump=jump)
    ev = pc.find_event(s, pc.Story(kind=kind))
    assert ev.index == 40 and ev.auto


def test_event_on_first_day_is_refused():
    s = weekday_series()
    with pytest.raises(pc.StoryError):
        pc.find_event(s, pc.Story(kind="drop", event_date=s.dates[0]))


def test_auto_event_never_picks_live_intraday_row():
    s = weekday_series(jump_at=79, jump=-30.0)
    s.last_is_intraday = True
    assert pc.find_event(s, pc.Story(kind="drop")).index != 79


def test_headline_needs_a_source():
    with pytest.raises(pc.StoryError):
        pc.validate_story(pc.Story(kind="news", headline="Something happened"))


def test_story_file_fields(tmp_path):
    p = tmp_path / "topic.json"
    p.write_text(json.dumps({"topic": "x", "chart": {"ticker": "AMD", "kind": "drop",
                                                      "event_date": "2025-04-03"}}))
    fields, story = pc.load_story(p)
    assert fields["ticker"] == "AMD" and story.kind == "drop"
    assert story.event_date == dt.date(2025, 4, 3)


@pytest.mark.parametrize("days", [12, 30, 65, 130, 260, 520, 1300])
def test_date_ticks_are_few_inside_and_exact(days):
    s = weekday_series(n=days)
    ticks = pc.pick_date_ticks(s.dates, 0, days - 1)
    assert len(ticks) <= 4
    idx = [i for i, _ in ticks]
    assert idx == sorted(set(idx)) and all(0 < i < days - 1 for i in idx)
    for i, text in ticks:  # each label names its own trading day's date or month/year
        d = s.dates[i]
        assert text in (f"{d:%b %-d}", f"{d:%b}", f"{d:%b '%y}", f"{d:%Y}")


def all_text_ok(r, t):
    r.draw_frame(t)
    return r.out_of_safe_zone() + r.overlapping_texts()


@pytest.mark.parametrize("n,jump_at", [(80, 40), (80, 1), (80, 79), (25, 12), (300, 200), (3, 1)])
def test_event_renders_stay_clean_on_every_sampled_frame(n, jump_at):
    s = weekday_series(n=n, jump_at=jump_at, jump=-18.0)
    story = pc.Story(kind="drop")
    ev = pc.find_event(s, story)
    r = pc.ChartRenderer(s, BRAND, story=story, event=ev)
    for i in range(0, 41):
        assert all_text_ok(r, i / 40) == [], i / 40


def test_headline_render_is_clean_and_credited():
    s = weekday_series(jump_at=40, jump=10.0)
    story = pc.Story(kind="news", event_date=s.dates[40],
                     headline="A long made-up test headline about a company that wraps onto two lines",
                     headline_source="Test Wire")
    r = pc.ChartRenderer(s, BRAND, story=story, event=pc.find_event(s, story))
    for t in (0.0, 0.6, 1.0):
        assert all_text_ok(r, t) == []
    texts = [t.get_text() for t in r.fig.texts]
    assert "News: Test Wire" in texts


def test_plain_render_is_clean_on_every_sampled_frame():
    r = pc.ChartRenderer(weekday_series(n=130), BRAND)
    for i in range(0, 21):
        assert all_text_ok(r, i / 20) == []


def test_header_numbers_are_exact_closes():
    s = weekday_series(jump_at=40, jump=-15.0)
    story = pc.Story(kind="drop")
    r = pc.ChartRenderer(s, BRAND, story=story, event=pc.find_event(s, story))
    closes = {pc.fmt_price(c) for c in s.closes}
    for i in range(0, 21):
        r.draw_frame(i / 20)
        assert r.price_text.get_text() in closes
        for label in r.price_labels:
            if label.get_visible():
                assert label.get_text().startswith("$")


def test_unfinished_day_detection():
    ny = pc.MARKET_TZ
    mid = dt.datetime(2026, 12, 14, 15, 0, tzinfo=ny)
    after = dt.datetime(2026, 12, 14, 16, 5, tzinfo=ny)
    assert pc.market_day_unfinished(dt.date(2026, 12, 14), mid)
    assert not pc.market_day_unfinished(dt.date(2026, 12, 14), after)
    assert not pc.market_day_unfinished(dt.date(2026, 12, 11), mid)


def test_fetch_drops_live_row_unless_kept(monkeypatch):
    import pandas as pd
    import yfinance as yf

    idx = pd.to_datetime(["2026-12-10", "2026-12-11", "2026-12-14"]).tz_localize(pc.MARKET_TZ)

    class Fake:
        def __init__(self, *a, **k):
            pass

        def history(self, *a, **k):
            return pd.DataFrame({"Close": [10.0, 11.0, 12.0]}, index=idx)

    monkeypatch.setattr(yf, "Ticker", Fake)
    now = dt.datetime(2026, 12, 14, 15, 0, tzinfo=pc.MARKET_TZ)
    s = pc.fetch_prices("X", dt.date(2026, 12, 1), dt.date(2026, 12, 14), now=now)
    assert s.dates[-1] == dt.date(2026, 12, 11) and not s.last_is_intraday
    s = pc.fetch_prices("X", dt.date(2026, 12, 1), dt.date(2026, 12, 14), keep_today=True, now=now)
    assert s.dates[-1] == dt.date(2026, 12, 14) and s.last_is_intraday


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_demo_story_run_writes_story_record(tmp_path):
    out = tmp_path / "story.mp4"
    code = pc.main(["AAPL", "--demo", "--kind", "drop", "--seconds", "1", "--out", str(out)],
                   today=dt.date(2025, 6, 30))
    assert code == 0 and out.exists()
    rec = json.loads(out.with_suffix(".story.json").read_text())
    assert rec["demo"] is True and rec["event"]["auto"] is True


def test_no_dates_and_no_event_is_refused(capsys):
    assert pc.main(["AAPL"]) == 2


# ------------------------------------------- event focus and timed news hooks


def test_news_after_close_moves_to_next_trading_day():
    s = weekday_series()
    day = s.dates[20]
    before = pc.find_event(s, pc.Story(kind="news", event_date=day, event_time="15:59"))
    after = pc.find_event(s, pc.Story(kind="news", event_date=day, event_time="16:05"))
    assert before.date == day
    assert after.date == s.dates[21]


def test_bad_event_time_is_refused():
    with pytest.raises(pc.StoryError):
        pc.validate_story(pc.Story(kind="news", event_date=dt.date(2025, 3, 3), event_time="4pm"))
    with pytest.raises(pc.StoryError):
        pc.validate_story(pc.Story(kind="news", event_time="10:00"))


def test_aftermath_is_faded_and_header_stays_on_event():
    s = weekday_series(n=60, jump_at=45, jump=-20.0)
    story = pc.Story(kind="drop")
    ev = pc.find_event(s, story)
    r = pc.ChartRenderer(s, BRAND, story=story, event=ev)
    r.draw_frame(1.0)
    # The bright line and fill stop at the event day; the rest is the gray line.
    assert max(r.line.get_xdata()) == ev.index
    assert min(r.after_line.get_xdata()) == ev.index
    assert max(r.after_line.get_xdata()) == len(s.closes) - 1
    assert r.after_line.get_color() != r.line.get_color()
    assert not len(r.dot.get_xdata())
    assert r.price_text.get_text() == pc.fmt_price(ev.close)
    chg = (ev.close - s.closes[0]) / s.closes[0] * 100
    assert r.change_text.get_text() == pc.fmt_pct(chg)
    assert f"{ev.date:%b %-d, %Y}" in [t.get_text() for t in r.fig.texts if "–" in t.get_text()][0]


# ------------------------------------------- second date marker (launch day)


def test_mark_date_resolves_to_trading_day_and_is_checked():
    s = weekday_series(jump_at=60, jump=-15.0)
    story = pc.Story(kind="drop", event_date=s.dates[60], mark_date=s.dates[30], mark_label="Launch")
    pc.validate_story(story)
    ev = pc.find_event(s, story)
    mk = pc.find_mark(s, story, ev)
    assert (mk.index, mk.close, mk.label) == (30, s.closes[30], "Launch")
    with pytest.raises(pc.StoryError):  # the event day is already the highlight
        pc.find_mark(s, pc.Story(mark_date=s.dates[60]), ev)
    with pytest.raises(pc.StoryError):  # outside the timeframe
        pc.find_mark(s, pc.Story(mark_date=s.dates[0] - dt.timedelta(days=30)), ev)
    with pytest.raises(pc.StoryError):
        pc.validate_story(pc.Story(mark_label="Launch"))  # label without a date
    with pytest.raises(pc.StoryError):
        pc.validate_story(pc.Story(mark_date=s.dates[30], mark_label="x" * 40))


@pytest.mark.parametrize("mark_at", [5, 30, 55, 59, 61, 75])
def test_mark_render_stays_clean_and_quieter_than_event(mark_at):
    s = weekday_series(jump_at=60, jump=-15.0)
    story = pc.Story(kind="drop", event_date=s.dates[60], mark_date=s.dates[mark_at],
                     mark_label="Launch")
    ev = pc.find_event(s, story)
    r = pc.ChartRenderer(s, BRAND, story=story, event=ev, mark=pc.find_mark(s, story, ev))
    for i in range(0, 41):
        assert all_text_ok(r, i / 40) == [], i / 40
    r.draw_frame(1.0)
    # Subtle: thinner and smaller than the event marks, never in the highlight color.
    assert r.mark_vline.get_linewidth() < r.ev_vline.get_linewidth()
    assert r.mark_dot.get_markersize() < r.ev_dot.get_markersize()
    assert r.mark_dot.get_markeredgecolor() != r.hl
    mark_label = next(lb for lb in r.date_labels if lb.role == "mark")
    event_label = next(lb for lb in r.date_labels if lb.role == "event")
    assert mark_label.priority < event_label.priority


def test_story_file_reads_mark_fields(tmp_path):
    p = tmp_path / "topic.json"
    p.write_text(json.dumps({"chart": {"ticker": "TTWO", "kind": "drop", "event_date": "2026-12-14",
                                       "mark_date": "2026-11-19", "mark_label": "Launch"}}))
    _, story = pc.load_story(p)
    assert story.mark_date == dt.date(2026, 11, 19) and story.mark_label == "Launch"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_job_run_writes_to_job_assets_and_logs_source(tmp_path, monkeypatch):
    monkeypatch.setattr(pc, "ASSETS_DIR", tmp_path / "assets")
    code = pc.main(["AAPL", "--demo", "--start", "2025-01-01", "--end", "2025-03-31",
                    "--mark-date", "2025-02-10", "--mark-label", "Launch",
                    "--seconds", "1", "--job", "job-0042"])
    assert code == 0
    job_dir = tmp_path / "assets" / "job-0042"
    videos = list(job_dir.glob("chart_AAPL_*_SAMPLE.mp4"))
    assert len(videos) == 1
    rec = json.loads(videos[0].with_suffix(".story.json").read_text())
    assert rec["mark"]["date"] == "2025-02-10" and rec["mark"]["label"] == "Launch"
    sources = json.loads((job_dir / "sources.json").read_text())
    assert len(sources) == 1 and sources[0]["source"] == "generated"
    assert sources[0]["sample_data"] is True and sources[0]["data_source"]


def test_bad_job_id_is_refused():
    assert pc.main(["AAPL", "--demo", "--start", "2025-01-01", "--end", "2025-03-31",
                    "--job", "../etc"]) == 2


def _fake_ticker(closes, meta):
    import pandas as pd

    idx = pd.to_datetime(["2026-12-10", "2026-12-11", "2026-12-14"]).tz_localize(pc.MARKET_TZ)

    class Fake:
        history_metadata = meta

        def __init__(self, *a, **k):
            pass

        def history(self, *a, **k):
            return pd.DataFrame({"Close": closes}, index=idx)

    return Fake


def test_fetch_fills_missing_close_from_quote_after_the_close(monkeypatch):
    import yfinance as yf

    at_close = dt.datetime(2026, 12, 14, 16, 2, tzinfo=pc.MARKET_TZ).timestamp()
    meta = {"regularMarketPrice": 37.69, "regularMarketTime": at_close}
    monkeypatch.setattr(yf, "Ticker", _fake_ticker([39.40, 40.01, float("nan")], meta))
    now = dt.datetime(2026, 12, 14, 20, 0, tzinfo=pc.MARKET_TZ)
    s = pc.fetch_prices("CMG", dt.date(2026, 12, 1), dt.date(2026, 12, 14), now=now)
    assert s.dates[-1] == dt.date(2026, 12, 14) and s.closes[-1] == 37.69
    # yfinance's history_metadata holds a pandas Timestamp, not epoch seconds
    import pandas as pd
    meta = {"regularMarketPrice": 37.69, "regularMarketTime": pd.Timestamp("2026-12-14 16:02:32-0500")}
    monkeypatch.setattr(yf, "Ticker", _fake_ticker([39.40, 40.01, float("nan")], meta))
    s = pc.fetch_prices("CMG", dt.date(2026, 12, 1), dt.date(2026, 12, 14), now=now)
    assert s.dates[-1] == dt.date(2026, 12, 14) and s.closes[-1] == 37.69


def test_fetch_never_fills_from_a_quote_before_the_close_or_another_day(monkeypatch):
    import yfinance as yf

    now = dt.datetime(2026, 12, 14, 20, 0, tzinfo=pc.MARKET_TZ)
    for when in (dt.datetime(2026, 12, 14, 15, 30, tzinfo=pc.MARKET_TZ),
                 dt.datetime(2026, 12, 15, 16, 5, tzinfo=pc.MARKET_TZ)):
        meta = {"regularMarketPrice": 37.69, "regularMarketTime": when.timestamp()}
        monkeypatch.setattr(yf, "Ticker", _fake_ticker([39.40, 40.01, float("nan")], meta))
        s = pc.fetch_prices("CMG", dt.date(2026, 12, 1), dt.date(2026, 12, 14), now=now)
        assert s.dates[-1] == dt.date(2026, 12, 11)


def test_hook_chart_header_is_final_and_exact_from_the_first_frame():
    series = fake_series()
    ch = pc.ChartRenderer(series, BRAND)
    ch.header_final = True
    ch.draw_frame(0.05)
    early = (ch.price_text.get_text(), ch.change_text.get_text())
    ch.draw_frame(1.0)
    late = (ch.price_text.get_text(), ch.change_text.get_text())
    assert early == late
    ch.header_final = False
    ch.draw_frame(0.05)
    assert (ch.price_text.get_text(), ch.change_text.get_text()) != late   # normal charts still run


def test_fill_under_the_line_reaches_the_chart_bottom():
    """Mitch, 2026-12-20 (permanent): the colour under the line runs all the way to the bottom of the chart,
    never fading into a dark band above the axis."""
    import numpy as np
    for series in (fake_series(step=-0.5), fake_series(), fake_series(step=0)):
        r = pc.ChartRenderer(series, BRAND)
        r.draw_progress(1.0)
        a = np.frombuffer(r.render_rgba(), dtype=np.uint8).reshape(1920, 1080, 4)[..., :3].astype(int)
        cl, ct, cr, cb = r.chart_box
        bg = a[int(ct) - 40, int(cl) + 8]
        bottom = a[int(cb) - 3, int(cl) + 8:int(cr) - 8]  # last pixel rows above the chart bottom, along the line
        diff = np.abs(bottom - bg).max(axis=1)
        # most of the bottom row must still be coloured (the old gradient faded to nothing); the part under a
        # low point near the bottom may be thinner, so require a clear majority
        assert (diff >= 12).mean() > 0.6, (series.ticker, float((diff >= 12).mean()))
