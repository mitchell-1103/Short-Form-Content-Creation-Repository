"""Tests for pipeline/script_length.py (offline, no voice model needed)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import script_length as sl  # noqa: E402

EXAMPLE = Path(__file__).resolve().parent.parent / "examples" / "script.json"


@pytest.mark.parametrize("token,syl", [("6", 1), ("7", 2), ("19", 2), ("210", 4), ("9.4", 3),
                                       ("6.12", 4), ("3.5", 3), ("2026", 6), ("0", 2)])
def test_number_syllables(token, syl):
    assert sl.number_syllables(token) == syl


def test_example_matches_measured_narration():
    # pipeline/examples/script.json was narrated with am_fenrir at speed 1.2 in 44.8 s.
    est = sl.estimate(json.loads(EXAMPLE.read_text()))
    assert est["seconds"] == pytest.approx(44.8, abs=1.0)
    assert est["ok"]


def scenes(*lines):
    return {"scenes": [{"voiceover": ln} for ln in lines]}


def test_long_draft_is_rejected_with_a_cut_hint(tmp_path, capsys):
    script = json.loads(EXAMPLE.read_text())
    script["scenes"].append({"voiceover": "Analysts had expected record bookings for the "
                             "holiday quarter, and the game sold millions of copies in its "
                             "first week, which made the drop even more surprising to fans."})
    path = tmp_path / "s.json"
    path.write_text(json.dumps(script))
    assert sl.main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "REJECTED, too long" in out and "Cut about" in out


def test_short_draft_is_rejected():
    est = sl.estimate(scenes("Nvidia fell 5%.", "Here is why.", "Chips are hot."))
    assert not est["ok"] and est["message"].startswith("too short")


def test_slower_voice_takes_longer():
    s = json.loads(EXAMPLE.read_text())
    assert sl.estimate(s, speed=1.0)["seconds"] > sl.estimate(s, speed=1.2)["seconds"]


def test_missing_file_exits_2(tmp_path):
    assert sl.main([str(tmp_path / "nope.json")]) == 2
