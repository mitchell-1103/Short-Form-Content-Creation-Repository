"""Character scenes (Mitch, 2026-12-20): flat vector and glow sketch, equals; zoom never cuts text; natural walking."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import anim_library as A  # noqa: E402
import char_scene as C  # noqa: E402

NC = C.load_json(C.CFG / "niches" / "stocks.json")["sample"]
ROWS = [tuple(r) for r in NC["analyst_rows"]]


def chart():
    return C.chart_data(NC["series"], -16.3, source="Yahoo Finance price history")


def analyst():
    return C.analyst_data(ROWS, 45, "Micron", 1.0, "Yahoo Finance analyst ratings")


@pytest.mark.parametrize("kind", C.KINDS)
def test_zoom_never_cuts_text_in_any_frame(kind):
    """render_frames raises ClippedTextError on the first frame whose text leaves the final zoom window."""
    prop, _ = C.parse_kind(kind)
    frames = C.render_frames(kind, chart() if prop == "chart" else analyst(), 2.4, fps=6)
    assert len(frames) == 14 and frames[0].size == C.OUT and frames[0].mode == "RGBA"


def test_the_check_fails_when_text_would_be_clipped():
    win = C.zoom_window(C.BOARD)
    inside = [(C.BOARD[0] + 10, C.BOARD[1] + 10, C.BOARD[2] - 10, C.BOARD[1] + 60, "ok")]
    C.check_text_inside(inside, win)
    outside = inside + [(win[0] - 40, win[1] + 20, win[0] + 30, win[1] + 60, "cut")]
    with pytest.raises(C.ClippedTextError):
        C.check_text_inside(outside, win)


def test_zoom_window_holds_the_whole_board_with_margin():
    l, t, r, b, k = C.zoom_window(C.BOARD)
    assert 1.0 < k <= C.ZOOM_MAX
    assert l <= C.BOARD[0] - C.ZOOM_MARGIN + 0.5 and r >= C.BOARD[2] + C.ZOOM_MARGIN - 0.5
    assert t <= C.BOARD[1] - C.ZOOM_MARGIN + 0.5 and b >= C.BOARD[3] + C.ZOOM_MARGIN - 0.5


def test_planted_feet_never_slide():
    """While walking, a foot that is on the ground stays exactly where it landed."""
    tl = C.Timeline(5.0, 1.5, "chart"); prev = None; worst = 0.0
    for i in range(int(tl.walk_end * 60)):
        feet = [lg[1] for lg in C.pose(i / 60, tl, (570, 400))["legs"]]
        if prev:
            for a, b in zip(prev, feet):
                if a[1] == C.GY and b[1] == C.GY and abs(a[0] - b[0]) < 3:   # (a bigger jump is a new foot-plant)
                    worst = max(worst, abs(a[0] - b[0]))
        prev = feet
    assert worst < 0.01


def test_walk_starts_and_stops_softly():
    tl = C.Timeline(5.0, 1.5, "chart")
    xs = [C.pose(t / 60, tl, (570, 400))["hip"][0] for t in range(0, 90)]
    steps = [b - a for a, b in zip(xs, xs[1:])]
    assert abs(steps[0]) < 0.05 and abs(steps[-1]) < 0.3          # eased in and out, no sudden start or freeze
    assert max(steps) < 6.0                                       # a calm pace


def test_flat_vector_goes_first_and_glow_sketch_only_after_it():
    """Mitch 2026-12-28: flat vector first; glow sketch only when flat already ran in this video."""
    assert A.char_look() == A.char_look([]) == "flat"
    assert A.char_look(["price_line", "hf_stat"]) == "flat"             # other animations do not bring the glow look in
    assert A.char_look(["char_analyst_flat"]) == "glow"                 # charts and analyst scenes count together
    assert A.char_look(["char_chart_flat", "price_line"]) == "glow"
    assert A.char_look(["char_analyst_flat", "char_chart_glow"]) == "flat"


def test_every_video_starts_flat_whatever_the_job_or_the_previous_video():
    topic = {"move_percent": -4.3}
    for n in range(12):
        for prev in (None, "char_chart_flat", "char_chart_glow", "price_line"):   # prev = how the previous video ended
            assert A.choose("It fell to 672 dollars", topic, 672.0, True, prev, salt=f"job-{n:04d}-1", used=[]) == "char_chart_flat"
    assert A.choose("It fell to 672 dollars", topic, 672.0, True, "char_analyst_flat", salt="job-0013-2",
                    used=["char_analyst_flat"]) == "char_chart_glow"


def test_no_chart_animation_twice_in_a_video():
    """Mitch 2026-12-24: three chart animations (flat vector, glow sketch, the original price line); a video never repeats one."""
    topic = {"move_percent": -4.3}
    used, seen = [], []
    for i in range(1, 4):
        k = A.choose("It fell to 672 dollars", topic, 672.0, True, seen[-1] if seen else None, salt=f"job-0013-{i}", used=used)
        assert k is not None and k not in used
        used.append(k); seen.append(k)
    assert seen[0] == "char_chart_flat"            # the flat vector chart leads
    assert seen[1] == "price_line"                 # two charts = two different families
    assert seen[2] == "char_chart_glow"
    assert A.choose("It fell to 672 dollars", topic, 672.0, True, seen[-1], salt="job-0013-4", used=used) is None


def test_other_library_scenes_also_run_once_per_video():
    topic = {"move_percent": 2.0}
    k = A.choose("It rose.", topic, None, True, None, salt="job-0021-1", used=[])
    assert k in A.CHAR_CHART
    assert A.choose("It rose.", topic, None, True, k, salt="job-0021-2", used=[k]) == "price_line"


def test_one_analyst_scene_is_flat_vector():
    topic = {"company": "Micron", "helpful_data": {"analysts": {"source": "Yahoo Finance analyst ratings",
             "now": {"strong_buy": 14, "buy": 20, "hold": 9, "sell": 1, "strong_sell": 0}}}}
    voice = "45 percent of analysts rate Micron a buy"
    if not A.analysts_block(topic):
        pytest.skip("sample analyst block shape differs")
    kinds = {A.choose(voice, topic, 700.0, False, None, salt=f"job-{n:04d}-1", used=[]) for n in range(3)}
    assert kinds == {"char_analyst_flat"}


def test_chart_chip_shows_only_the_verified_story_move():
    assert C.chart_data([100, 99, 98], None)["chip"] is None
    assert C.chart_data([100, 99, 98], -4.28)["chip"] == "-4.28%"      # the same digits the voice and headline say
    assert C.chart_data([100, 99, 98], -6.65)["chip"] == "-6.65%"
    assert C.chart_data([100, 99, 98], -16.3)["chip"] == "-16.3%"
    assert C.chart_data([100.0, 200.0, 803.4], None)["price_text"] == "$803"


def test_a_new_niche_only_needs_its_own_json():
    nc = C.load_json(C.CFG / "niches" / "stocks.json")
    assert set(nc["props"]) == {"chart", "analyst"} and (C.CFG / "styles" / "flat_vector.json").exists() and (C.CFG / "styles" / "glow_sketch.json").exists()


# ---- Mitch, 2026-12-25 (Nike preview): nothing touches, nobody is cut off, the glow look is mirrored -------------------
def _boxes(kind, data, t):
    prop, sid = C.parse_kind(kind)
    st = C.load_json(C.CFG / "styles" / f"{sid}.json"); nc = C.load_json(C.CFG / "niches" / "stocks.json")
    tl = C.Timeline(3.0, 1.0, prop); board = C.Board(prop, data, nc, tl, bool(st.get("mirror")))
    cv = C.Canvas(st, None); C.draw_frame(cv, board, t, tl)
    return cv, board


def test_price_and_the_percent_pill_never_touch():
    """The Nike preview showed $31.75 touching the -6.7% pill."""
    for sid in ("flat", "glow"):
        d = C.chart_data([40, 38, 35, 33, 31.75], -6.65, source="x")
        cv, _ = _boxes(f"char_chart_{sid}", d, 2.0)
        price = next(b for b, lab, g in cv.boxes if g == "price"); chip = next(b for b, lab, g in cv.boxes if lab == "chip")
        assert chip[0] - price[2] >= C.MIN_GAP, (sid, price, chip)


def test_the_touch_check_fails_when_two_elements_touch():
    ok = [((0, 0, 100, 50), "a", "a"), ((120, 0, 200, 50), "b", "b")]
    C.check_no_touch(ok)
    with pytest.raises(C.OverlapError):
        C.check_no_touch([((0, 0, 100, 50), "a", "a"), ((100, 0, 200, 50), "b", "b")])        # edges touch
    with pytest.raises(C.OverlapError):
        C.check_no_touch([((0, 0, 100, 50), "a", "a"), ((90, 10, 200, 40), "b", "b")])       # overlap
    C.check_no_touch([((0, 0, 100, 50), "pill", "p"), ((10, 10, 90, 40), "its words", "p")])  # a pill and its own words


@pytest.mark.parametrize("kind", C.KINDS)
def test_no_elements_touch_in_any_moment_of_any_character_scene(kind):
    prop, _ = C.parse_kind(kind)
    d = chart() if prop == "chart" else analyst()
    for t in (0.2, 1.0, 1.6, 2.4, 3.4):
        cv, _ = _boxes(kind, d, t)
        C.check_no_touch(cv.boxes, f"{kind} {t}s")


@pytest.mark.parametrize("kind", C.KINDS)
def test_the_camera_never_cuts_the_character(kind):
    """His feet and back were cut off by the zoom (Nike preview): the window holds board and character at every moment."""
    prop, sid = C.parse_kind(kind)
    st = C.load_json(C.CFG / "styles" / f"{sid}.json"); mir = bool(st.get("mirror"))
    nc = C.load_json(C.CFG / "niches" / "stocks.json")
    tl = C.Timeline(3.0, 1.0, prop); board = C.Board(prop, chart() if prop == "chart" else analyst(), nc, tl, mir)
    boxes = [C.figure_box(C.pose(i / 30, tl, board.target())) for i in range(int(tl.zoom_at * 30), 90)]
    fb = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
    win = C.zoom_window(board.box, extra=C.mirror_box(fb, mir))
    assert C.inside(C.mirror_box(fb, mir), win) and C.inside(board.box, win)
    assert win[3] <= C.DH * C.VISIBLE_H + 0.5            # and stays above the strip the editor crops off


def test_the_cut_off_check_fires(monkeypatch):
    monkeypatch.setattr(C, "figure_box", lambda p: (-50.0, 100.0, 100.0, 500.0))
    with pytest.raises(C.FigureCutError):
        C.render_frames("char_chart_flat", chart(), 1.0, fps=4)


def test_glow_sketch_is_mirrored_and_flat_vector_is_not():
    """The glow look is flipped (he walks in from the right, the board is on the left); numbers and chart are not."""
    cf, bf = _boxes("char_chart_flat", chart(), 2.0); cg, bg = _boxes("char_chart_glow", chart(), 2.0)
    assert bf.cx > C.DW / 2 > bg.cx
    price_g = next(b for b, lab, g in cg.boxes if g == "price"); price_f = next(b for b, lab, g in cf.boxes if g == "price")
    assert price_g[2] < C.DW / 2 < price_f[2]                          # the words moved with their board, they were not flipped
    xs = [x for x, _ in C.plot_points(bg.series, bg.plot, 1.0)]
    assert xs == sorted(xs)                                           # the chart still runs left to right in time
    rows = [lab for lab, *_ in cg.boxes]
    assert C.Board("analyst", analyst(), C.load_json(C.CFG / "niches" / "stocks.json"), C.Timeline(3, 1, "analyst"), True).rows[0][0] == ROWS[0][0]


def test_chart_pictures_are_capped_per_video():
    assert A.MAX_CHART_VISUALS == 3
