"""Tests for pipeline/formats.py and templates/formats.json.
Run: python -m pytest pipeline/tests/test_formats.py"""

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import formats as fm  # noqa: E402


@pytest.fixture(scope="module")
def lib():
    return fm.load()


@pytest.fixture(scope="module")
def brand():
    return json.loads(fm.BRAND.read_text())


def test_library_is_valid(lib, brand):
    assert fm.check_library(lib, brand) == []


def test_every_format_inside_channel_length(lib):
    for f in lib["formats"]:
        assert 25 <= f["length"]["min_s"] and f["length"]["max_s"] <= 45, f["id"]


def test_overlapping_boxes_are_caught(lib, brand):
    bad = copy.deepcopy(lib)
    bad["layouts"]["boxes"]["captions"] = [54, 900, 950, 1270]  # runs into main_visual
    assert any("overlap" in e for e in fm.check_layouts(bad, brand))


def test_box_outside_safe_zone_is_caught(lib, brand):
    bad = copy.deepcopy(lib)
    bad["layouts"]["boxes"]["source_line"] = [54, 1500, 1000, 1600]
    assert any("safe zone" in e for e in fm.check_layouts(bad, brand))


def test_long_static_visual_is_caught(lib):
    bad = copy.deepcopy(lib["formats"][0])
    bad["beats"][2]["visual_changes_inside"] = 0  # 6 s beat, no change
    assert any("over 3 s" in e for e in fm.check_format(bad, lib))


def test_get_format_by_short_or_full_id(lib):
    assert fm.get_format(lib, "F03")["slug"] == "good-news-bad-stock"
    assert fm.get_format(lib, "F03-good-news-bad-stock")["id"] == "F03"


def _script_for(f, lib, words_per_scene=None):
    scenes = []
    for b in f["beats"]:
        if words_per_scene:
            line = " ".join(["money"] * words_per_scene)
        else:  # grow the line until it fills ~97% of the beat
            line = "money"
            while fm.scene_seconds(line + " money", lib) < 0.97 * (b["end"] - b["start"]):
                line += " money"
        scenes.append({"beat": b["id"], "visual": b["visual"],
                       "voiceover": line, "on_screen_text": "X", "source": "s"})
    return {"format": fm.full_id(f), "scenes": scenes}


def test_matching_script_passes(lib):
    f = fm.get_format(lib, "F01")
    s = _script_for(f, lib)
    s["scenes"][0]["voiceover"] = "Company just lost 9.4% in one day."
    assert fm.check_script(s, lib) == []


def test_script_wrong_visual_and_length_fail(lib):
    f = fm.get_format(lib, "F02")
    s = _script_for(f, lib, words_per_scene=40)
    s["scenes"][1]["visual"] = "stock clip"
    errs = fm.check_script(s, lib)
    assert any("visual" in e for e in errs)
    assert any("format wants" in e for e in errs)


def test_script_without_format_fails(lib):
    assert fm.check_script({"scenes": []}, lib) == ["script has no format"]
