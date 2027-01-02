"""Animation library: what each scene needs, no back-to-back repeats, numbers land when the voice says them."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import anim_library as lib  # noqa: E402
import article_shot  # noqa: E402

T = lib.SAMPLE_TOPIC
PCT = "45 percent of analysts rate Micron a buy"
SHIFT = "14 analysts say strong buy, up from 9"
TARGET = "Analysts' average price target is $860"


def test_analyst_scene_only_where_the_voice_says_it():
    assert "analyst_say" not in lib.eligible("Nvidia rose a lot today.", T, None, False)  # only where the voice says it


def test_big_move_alternates_analyst_and_fast_price_line():
    big = {**T, "move_percent": 11.7}
    # Mitch 2026-12-20: a price line is the character chart (flat vector / glow sketch) unless one just ran
    assert lib.choose("It rose.", big, None, True, "analyst_say", "x") in lib.CHAR_CHART
    assert lib.choose("It rose.", big, None, True, "char_chart_flat", "x", used=["char_chart_flat"]) == "price_line"   # a different chart, never the same one twice


def test_scene_needs_its_data_and_its_words():
    assert set(lib.eligible(PCT, T, 720.0, True)) == {"analyst_say", "consensus_gauge", "price_line", "char_analyst_flat", "char_analyst_glow"}

    assert "rating_shift" not in lib.eligible("Analysts like it, 45 percent say buy", T, None, False)  # voice never says the count
    assert "target_gauge" in lib.eligible(TARGET, T, 720.0, True)
    assert "target_gauge" not in lib.eligible(TARGET, T, None, True)              # no current price: no gauge
    no_target = {"helpful_data": {"analysts": T["helpful_data"]["analysts"]}}
    assert "target_gauge" not in lib.eligible(TARGET, no_target, 720.0, True)     # unverified target is never shown
    assert lib.eligible(PCT, {}, None, False) == []                               # no data, nothing invented


def test_never_the_same_scene_twice_in_a_row():
    kinds = ("analyst_say", "consensus_gauge", "price_line", "char_analyst_flat", "char_analyst_glow", "char_chart_flat", "char_chart_glow")
    for salt in range(40):
        prev = None
        for i in range(6):
            k = lib.choose(PCT, T, 720.0, True, prev, salt=f"job-{salt}-{i}", used=[prev] if prev else [])
            assert k in kinds and k != prev
            prev = k
    # flat vector first; glow sketch once flat ran in this video; the previous video does not count
    assert lib.choose(PCT, T, None, False, "char_analyst_flat", "job-0003-1") == "char_analyst_flat"
    assert lib.choose(PCT, T, None, False, "char_chart_flat", "job-0003-1", used=["char_chart_flat"]) == "char_analyst_glow"


PAST = "After a drop like this it went up 5 times out of 8 within 5 days"


def test_past_moves_needs_the_data_and_the_count_in_the_voice():
    assert "past_moves" in lib.eligible(PAST, T, None, False)
    assert "past_moves" not in lib.eligible("After a drop like this it went up 6 times out of 8", T, None, False)
    assert "past_moves" not in lib.eligible(PAST, {"helpful_data": {}}, None, False)
    d, _ = lib.scene_data("past_moves", 1.5, T, PAST, None)
    assert (d["up"], d["of"], len(d["vals"])) == (5, 8, 8) and d["horizon"] == "after 5 days"
    assert lib.choose(PAST, T, 720.0, True, None, "a") == "past_moves"


def test_voice_decides_for_targets_and_shifts():
    assert lib.choose(TARGET, T, 720.0, True, None, "a") == "target_gauge"
    assert lib.choose(SHIFT, T, 720.0, True, None, "a") == "rating_shift"


def test_videos_in_a_row_differ(tmp_path):
    import json
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "job-0001.json").write_text(json.dumps({"outputs": {"animations": ["price_line", "analyst_say"]}}))
    (tmp_path / "jobs" / "job-0002.json").write_text(json.dumps({"outputs": {"animations": ["consensus_gauge"]}}))
    assert lib.previous_video_kind(tmp_path, "job-0003") == "consensus_gauge"
    assert lib.previous_video_kind(tmp_path, "job-0002") == "analyst_say"
    assert lib.previous_video_kind(tmp_path, "job-0001") is None


def test_numbers_registered_for_the_sync_check():
    d, shown = lib.scene_data("consensus_gauge", 1.5, T, PCT, None)
    assert d["pct"] == 45 and d["reach"] == 1.5 and shown == ["45%"]
    d, shown = lib.scene_data("target_gauge", 2.0, T, TARGET, 720.0)
    assert shown[0] == "$860" and d["mean"] == 860.0
    d, _ = lib.scene_data("rating_shift", 1.0, T, SHIFT, None)
    assert (d["before"], d["now"]) == (9, 14)


@pytest.mark.skipif(not article_shot.chromium_path() and not Path("/opt/pw-browsers").exists(), reason="no Chromium")
@pytest.mark.parametrize("kind,voice,price", [("consensus_gauge", PCT, None), ("rating_shift", SHIFT, None),
                                              ("target_gauge", TARGET, 720.0),
                                              ("past_moves", PAST, None)])
def test_frames_render(kind, voice, price):
    import editor
    data, _ = lib.scene_data(kind, 0.6, T, voice, price)
    fr = lib.render_frames(kind, data, "sample", 0.8, editor.pc.ensure_fonts(), fps=5)
    assert len(fr) == 4 and fr[0].size == lib.SIZE and fr[-1].getbbox() is not None


def test_price_line_colour_runs_to_the_panel_bottom():
    """Mitch 2026-12-20 (Nike preview): the area under the animated price line stopped 40 px above the panel bottom,
    leaving a plain dark band. It must be coloured all the way down, with no gap under the line, in every frame."""
    import pulse_anim
    closes = [34.0, 33.0, 35.0, 33.5, 32.0, 33.0, 31.0, 31.75, 31.2, 30.5]
    for big in (False, True):
        frames = pulse_anim.render_frames(closes, 900, 700, 3.0, up=False, big=big)
        for fr in (frames[len(frames) // 2], frames[-1]):
            px = fr.convert("RGB").load()
            bg = (15, 19, 40)
            for x in range(120, 780, 60):
                got = px[x, 700 - 12]
                assert max(abs(got[i] - bg[i]) for i in range(3)) >= 8, (big, x, got)


# ---- Mitch, 2026-12-25: words never touch; charts are capped so the script leads --------------------------------------
def test_html_scenes_fail_when_two_texts_touch():
    far = [[0, 0, 100, 30, "a"], [0, 60, 100, 90, "b"]]
    lib.check_text_no_touch(far, "x")
    lib.check_text_no_touch([[0, 0, 200, 100, "pill"], [20, 20, 150, 60, "its words"]], "x")     # a label inside its pill is fine
    with pytest.raises(lib.OverlapError):
        lib.check_text_no_touch([[0, 0, 100, 30, "a"], [0, 29, 100, 60, "b"]], "x")


def test_chart_pictures_are_capped_and_counted_with_the_scripts_own_chart_scenes():
    import types
    import editor
    ed = types.SimpleNamespace(scenes_in=[{"visual": "chart"}, {"visual": "card"}], anim_kinds=[])
    room = lambda: editor.Editor.chart_room(ed)
    assert room()                                   # 1 scripted chart + 0 animations
    ed.anim_kinds = ["char_chart_flat"]
    assert room()                                   # 2
    ed.anim_kinds = ["char_chart_flat", "price_line"]
    assert not room()                               # 3 = the cap: no further chart is added just to fill a scene
    ed.scenes_in = [{"visual": "card"}]
    assert room()                                   # a script without chart scenes has room for two animations
    ed.anim_kinds = ["analyst_say", "consensus_gauge"]
    assert room()                                   # other animations do not count


# ---- HyperFrames text animation (Mitch, 2026-12-26)
HF_TOPIC = {"company": "Nike", "ticker": "NKE", "move_percent": -6.65}


def test_hf_stat_needs_the_move_in_data_and_in_the_voice():
    assert "hf_stat" in lib.eligible("Nike fell 6.65 percent today.", HF_TOPIC, None, False)
    assert "hf_stat" in lib.eligible("Nike fell about 7 percent today.", HF_TOPIC, None, False)   # rounding is fine
    assert "hf_stat" not in lib.eligible("Nike fell hard today.", HF_TOPIC, None, False)          # voice never says it
    assert "hf_stat" not in lib.eligible("Nike fell 12 percent today.", HF_TOPIC, None, False)    # a different number
    assert "hf_stat" not in lib.eligible("Nike fell 6.65 percent today.", {"company": "Nike"}, None, False)   # no data, nothing invented


def test_hf_stat_shows_the_number_the_voice_says_and_yields_to_analysts():
    d, shown = lib.scene_data("hf_stat", 1.2, HF_TOPIC, "Nike fell about 7 percent today.", None)
    assert shown == ["-7%"] and d["target"] == 7 and d["pre"] == "-" and d["company"] == "Nike"
    both = {**T, **HF_TOPIC}
    assert "hf_stat" not in lib.eligible("Nike fell 6.65 percent and 45 percent of analysts rate it a buy", both, None, False)


def test_hf_stat_is_a_library_scene_and_never_twice():
    assert lib.is_lib_kind("hf_stat")
    voice = "Nike fell 6.65 percent today."
    assert lib.choose(voice, HF_TOPIC, None, False, None, "x") == "hf_stat"
    assert lib.choose(voice, HF_TOPIC, None, False, None, "x", used=["hf_stat"]) is None


def test_hf_stat_renders_with_hyperframes():
    import shutil
    if not (shutil.which("ffmpeg") and (Path(__file__).resolve().parents[2] / "tools/hyperframes/node_modules/.bin/hyperframes").exists()):
        pytest.skip("HyperFrames is not installed (cd tools/hyperframes && npm ci)")
    import hyperframes_scene as hf
    import price_chart as pc
    d, _ = lib.scene_data("hf_stat", 1.2, HF_TOPIC, "Nike fell 6.65 percent today.", None)
    fr = lib.render_frames("hf_stat", d, "Yahoo Finance price history", 2.0, pc.ensure_fonts())
    assert len(fr) >= 55 and fr[0].size == hf.SIZE and fr[0].getpixel((0, 0))[3] == 0   # rounded corners are transparent


# ---- HyperFrames: share price card and three looks
def test_hf_price_needs_the_real_price_in_the_voice():
    t = {"company": "Micron"}
    assert "hf_price" in lib.eligible("Micron closed at 860 dollars.", t, 859.62, False)
    assert "hf_price" not in lib.eligible("Micron closed at 900 dollars.", t, 859.62, False)   # another number
    assert "hf_price" not in lib.eligible("Micron closed at 860 dollars.", t, None, False)     # no real price known
    d, shown = lib.scene_data("hf_price", 1.2, t, "Micron closed at $860.", 859.62)
    assert shown == ["$860"] and d["target"] == 860 and d["pre"] == "$"


def test_hf_looks_rotate_and_never_repeat_inside_a_video():
    looks = [lib.hf_look("job-0012-3", ["hf_stat"] * i) for i in range(3)]
    assert len(set(looks)) == 3
    assert {lib.hf_look(f"job-{n:04d}-1") for n in range(3)} == set(looks)


def test_every_hf_look_renders_a_page_without_leftover_placeholders():
    import hyperframes_scene as hf
    for look in hf.LOOK_NAMES:
        d = {**hf.stat_data("Nike", -6.65, 6.65, 2, 1.4, "price move", look), "total": 3.0}
        page = hf.stat_page(d)
        assert "__" not in page.replace("__timelines", "")

def test_a_chart_only_runs_while_the_voice_is_about_the_price():
    """Nike job-0012 (2026-12-26): "Sales dropped 11% last quarter..." showed the stock's price chart (script leads)."""
    t = {"move_percent": -6.65}
    sales = "Sales dropped 11% last quarter, and he told staff Nike is losing ground to rivals."
    assert not lib.voice_is_about_price(sales, t)
    assert lib.choose(sales, t, 31.75, True, None, "x") is None
    assert lib.voice_is_about_price("In a single day, it slid from 34 to 32 dollars.", t)
    assert lib.voice_is_about_price("Nike fell 6.65% today.", t)
    assert lib.voice_is_about_price("Sales jumped, and the stock fell 6.65% anyway.", t)
    # job-0026 (2027-01-01): a voice with no price talk and no move gets no chart, whatever else is said
    for line in ("Anthropic is the company behind the Claude chatbot.",
                 "Claude's desktop app sent private chat titles to an outside tracker. Anthropic confirmed it late Thursday.",
                 "The company makes the Claude chatbot."):
        assert not lib.voice_is_about_price(line, t), line
        assert lib.choose(line, t, 145.0, True, None, "x") in (None, *lib.SCENES) and \
            lib.choose(line, t, 145.0, True, None, "x") not in ("price_line", *lib.CHAR_CHART)
    assert lib.voice_is_about_price("It slid from 153 to 145 dollars, 7.9% off its high.", t)
    assert lib.voice_is_about_price("Then it dropped hard.", t)


# ---- HyperFrames headline cutout entrances
def _fake_cutout():
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ImageDraw.Draw(im).rounded_rectangle((90, 520, 990, 860), 24, fill=(255, 255, 255, 255))
    return im, (90.0, 520.0, 990.0, 860.0)


def test_cutout_entrance_frames_that_leave_the_box_are_refused():
    import hyperframes_scene as hf
    from PIL import Image, ImageDraw
    big = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ImageDraw.Draw(big).rectangle((40, 480, 1040, 900), fill=(255, 255, 255, 255))
    with pytest.raises(hf.CutoutError):
        hf.check_inside([big], (90.0, 520.0, 990.0, 860.0))


@pytest.mark.parametrize("look", ["flip", "wipe", "drop"])
def test_cutout_entrance_stays_inside_the_cutout_and_lands_on_it(look):
    import shutil
    import numpy as np
    if not (shutil.which("ffmpeg") and (Path(__file__).resolve().parents[2] / "tools/hyperframes/node_modules/.bin/hyperframes").exists()):
        pytest.skip("HyperFrames is not installed (cd tools/hyperframes && npm ci)")
    import hyperframes_scene as hf
    im, box = _fake_cutout()
    fr = hf.cutout_intro(im, box, look)
    assert len(fr) >= 8 and np.array_equal(np.asarray(fr[-1]), np.asarray(im))   # ends exactly on the real cutout
    assert np.asarray(fr[0])[..., 3].max() < 255                                   # starts not fully shown


def test_hf_hook_page_starts_on_the_exact_number_with_nothing_blank():
    """Nike job-0012 (2026-12-28): the hook's HyperFrames panel was blank at 0.0 s and showed -3.62% at 0.5 s before landing on
    -6.65%. In the hook the page starts in its final state (no count-up, nothing hidden)."""
    import hyperframes_scene as hf
    d, shown = lib.scene_data("hf_stat", 0.0, HF_TOPIC, "Nike fell 6.65 percent today.", None, hold=True)
    page = hf.stat_page({**d, "total": 2.0})
    assert d["hold"] is True and "o.v=target; show();" in page and "count(" not in page.split("const count")[1].split("\n", 1)[1]
    tail = page.split("o.v=target; show();")[1]
    assert 'tl.set(["#co","#val","#lab","#bar"],{opacity:1' in tail and 'fromTo("#co"' not in tail and 'fromTo("#lab"' not in tail   # nothing of the text starts hidden
    d2, _ = lib.scene_data("hf_stat", 1.2, HF_TOPIC, "Nike fell 6.65 percent today.", None)
    assert "o.v=target; show();" not in hf.stat_page({**d2, "total": 2.0})   # later scenes still count up to the spoken number


def test_hook_panel_keeps_the_number_still_with_quiet_decoration():
    import hyperframes_scene as hf
    d = {**hf.stat_data("Nike", -6.65, 6.65, 2, 1.4, "price move"), "hold": True, "total": 3.0}
    page = hf.stat_page(d)
    assert "__" not in page.replace("__timelines", "")
    assert "o.v=target; show();" in page          # exact number from the first frame (hook rule)
    assert "border:5px solid #5a67d8" in page     # rings are blue, never the number's colour (no same-colour overlap)


def test_hook_about_the_price_opens_with_the_animated_chart_not_a_number_card():
    """Mitch, 2026-12-30: text-only openers get skipped. The hook gets the chart (a character chart) over a plain number card."""
    v = "Nike stock fell 6.65 percent today."
    assert "hf_stat" in lib.eligible(v, HF_TOPIC, 31.75, True)
    assert lib.choose(v, HF_TOPIC, 31.75, True, None, "job-0012-0", hook=True) in lib.CHAR_CHART
    assert lib.choose(v, HF_TOPIC, 31.75, True, None, "job-0012-3", hook=False) == "hf_stat"   # later scenes keep the variety
    assert lib.choose(v, HF_TOPIC, 31.75, False, None, "job-0012-0", hook=True) == "hf_stat"   # no closes: the number panel is the fallback
    both = {**T, **HF_TOPIC}
    a = "Nike fell 6.65 percent and 45 percent of analysts rate it a buy."
    assert lib.choose(a, both, 31.75, True, None, "job-0012-0", hook=True) in lib.ANALYST_KINDS   # the analyst scene still leads
    sales = "Nike's sales dropped last quarter, the boss said."
    assert lib.choose(sales, HF_TOPIC, 31.75, True, None, "job-0012-0", hook=True) is None       # script leads: no chart off-topic
