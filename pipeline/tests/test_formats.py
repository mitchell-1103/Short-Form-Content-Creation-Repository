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


# ---- proposals and fit check (researcher format refresh)

SAMPLE = Path(__file__).parent / "fixtures" / "format-proposals-sample.json"


@pytest.fixture
def base_lib(lib):
    """The library as it was before F08+ were approved, so proposals can be tested."""
    out = copy.deepcopy(lib)
    out["formats"] = [f for f in out["formats"] if int(f["id"][1:]) <= 7]
    return out


def test_live_proposals_file_is_valid(lib, brand):
    assert fm.check_proposals(fm.load_proposals(), lib, brand) == []


def test_proposals_are_valid_and_not_in_the_library(base_lib, brand):
    lib = base_lib
    props = fm.load_proposals(SAMPLE)
    assert fm.check_proposals(props, lib, brand) == []
    assert {f["id"] for f in props["proposals"]}.isdisjoint({f["id"] for f in lib["formats"]})
    assert all(f["status"] == "proposed" and f["confidence"] != "proven" for f in props["proposals"])


def test_proposal_cannot_claim_proven_or_skip_source(base_lib, brand):
    lib = base_lib
    props = copy.deepcopy(fm.load_proposals(SAMPLE))
    props["proposals"][0]["confidence"] = "high"
    props["proposals"][1]["evidence"] = ["made-up"]
    errs = fm.check_proposals(props, lib, brand)
    assert any("above medium" in e for e in errs) and any("not in sources" in e for e in errs)


def test_approve_moves_proposal_into_library(tmp_path, base_lib, brand):
    pp, lp = tmp_path / "p.json", tmp_path / "l.json"
    pp.write_text(SAMPLE.read_text()); lp.write_text(json.dumps(base_lib))
    assert fm.decide("F08", "approved", pp, lp, today="2026-12-16") == "F08"
    new = fm.load(lp)
    assert [f["id"] for f in new["formats"]][-1] == "F08"
    assert new["formats"][-1]["status"] == "unvalidated"
    assert "myth-guide" in {s["id"] for s in new["sources"]}
    assert fm.check_library(new, brand) == []
    props = fm.load_proposals(pp)
    assert [f["id"] for f in props["proposals"]] == ["F09", "F10"]
    assert fm.approval_streak(props) == 1
    fm.decide("F09", "rejected", pp, lp)
    assert fm.approval_streak(fm.load_proposals(pp)) == 0


CAND = {"ticker": "XYZ", "move_percent": -9.4, "price": 211.0, "cause_confirmed": True,
        "sources": [{"headline": "h", "outlet": "o"}], "story_type": "big_move"}


def test_fit_picks_story_type_and_window(lib):
    r = fm.choose_format(CAND, lib)
    assert r["format_id"] == "F01-shock-number"
    f = fm.get_format(lib, r["format_id"])
    assert 25 <= f["length"]["min_s"] and f["length"]["max_s"] <= 45


def test_fit_rejects_missing_inputs(lib):
    f5 = fm.get_format(lib, "F05")
    assert not fm.fit_format(CAND, f5, lib)["ok"]  # no comparison pair
    no_price = {**CAND, "move_percent": None}
    assert not fm.fit_format(no_price, fm.get_format(lib, "F01"), lib)["ok"]
    long_story = {**CAND, "est_spoken_s": 52}
    assert any("52 s" in i for i in fm.fit_format(long_story, fm.get_format(lib, "F01"), lib)["issues"])


def test_fit_rotates_hook_type_and_reports_no_fit(lib):
    r = fm.choose_format({**CAND, "story_type": None}, lib, previous_hook_type="shocking number")
    assert fm.get_format(lib, r["format_id"])["hook_type"] != "shocking number"
    none = fm.choose_format({"ticker": "Q", "move_percent": None, "sources": []}, lib)
    assert none["format_id"] is None and "no format fits" in none["format_reason"]


def test_fit_candidates_writes_format_id(tmp_path, lib):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"candidates": [dict(CAND), {"ticker": "R", "rejected": True}]}))
    fm.fit_candidates(p, lib, write=True)
    out = json.loads(p.read_text())["candidates"]
    assert out[0]["format_id"] == "F01-shock-number" and "format_id" not in out[1]
