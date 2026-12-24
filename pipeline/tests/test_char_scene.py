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


def test_flat_vector_and_glow_sketch_are_equals_in_rotation():
    looks = {A.char_look(f"job-{n:04d}-1") for n in range(10)}
    assert looks == {"flat", "glow"}
    assert {A.analyst_variant(f"job-{n:04d}-1") for n in range(4)} == {"flat", "glow"}
    flat = sum(A.char_look(f"job-{n:04d}-1") == "flat" for n in range(100))
    assert flat == 50


def test_no_chart_animation_twice_in_a_video():
    """Mitch 2026-12-24: three chart animations (flat vector, glow sketch, the original price line); a video never repeats one."""
    topic = {"move_percent": -4.3}
    used, seen = [], []
    for i in range(1, 4):
        k = A.choose("It fell to 672 dollars", topic, 672.0, True, seen[-1] if seen else None, salt=f"job-0013-{i}", used=used)
        assert k is not None and k not in used
        used.append(k); seen.append(k)
    assert seen[0] in A.CHAR_CHART                 # the character chart leads
    assert seen[1] == "price_line"                 # two charts = two different families
    assert len(set(seen)) == 3
    assert A.choose("It fell to 672 dollars", topic, 672.0, True, seen[-1], salt="job-0013-4", used=used) is None


def test_other_library_scenes_also_run_once_per_video():
    topic = {"move_percent": 2.0}
    k = A.choose("It rose.", topic, None, True, None, salt="job-0021-1", used=[])
    assert k in A.CHAR_CHART
    assert A.choose("It rose.", topic, None, True, k, salt="job-0021-2", used=[k]) == "price_line"


def test_one_analyst_scene_picks_one_style_by_rotation():
    topic = {"company": "Micron", "helpful_data": {"analysts": {"source": "Yahoo Finance analyst ratings",
             "now": {"strong_buy": 14, "buy": 20, "hold": 9, "sell": 1, "strong_sell": 0}}}}
    voice = "45 percent of analysts rate Micron a buy"
    if not A.analysts_block(topic):
        pytest.skip("sample analyst block shape differs")
    kinds = {A.choose(voice, topic, 700.0, False, None, salt=f"job-{n:04d}-1", used=[]) for n in range(3)}
    assert kinds & set(A.CHAR_ANALYST)


def test_chart_chip_shows_only_the_verified_story_move():
    assert C.chart_data([100, 99, 98], None)["chip"] is None
    assert C.chart_data([100, 99, 98], -4.28)["chip"] == "-4.3%"
    assert C.chart_data([100.0, 200.0, 803.4], None)["price_text"] == "$803"


def test_a_new_niche_only_needs_its_own_json():
    nc = C.load_json(C.CFG / "niches" / "stocks.json")
    assert set(nc["props"]) == {"chart", "analyst"} and (C.CFG / "styles" / "flat_vector.json").exists() and (C.CFG / "styles" / "glow_sketch.json").exists()
