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


def test_example_matches_measured_narration(monkeypatch):
    monkeypatch.setattr(sl, "VOICE_PACE", 1.0)  # the Kokoro calibration below; George is VOICE_PACE slower
    # pipeline/examples/script.json (spoken-word version, 2026-12-15) was narrated with
    # am_michael at speed 1.2 measured 38.6 s (am_fenrir 36.4 s); the estimate is deliberately a bit long (43.1 s).
    est = sl.estimate(json.loads(EXAMPLE.read_text()))
    assert est["seconds"] == pytest.approx(43.1, abs=1.0)
    assert est["ok"]


def scenes(*lines):
    return {"scenes": [{"voiceover": ln} for ln in lines]}


def test_long_draft_is_rejected_with_a_cut_hint(tmp_path, capsys):
    script = json.loads(EXAMPLE.read_text())
    script["scenes"].append({"voiceover": "Analysts had expected record bookings for the "
                             "holiday quarter, and the game sold millions of copies in its "
                             "first week, which made the drop even more surprising to fans."})
    script["scenes"].append({"voiceover": "Some fans now wonder whether the next update can win back the "
                             "players who left, and what that could mean for the company's spring."})
    path = tmp_path / "s.json"
    path.write_text(json.dumps(script))
    assert sl.main([str(path)]) == 1
    out = capsys.readouterr().out
    assert "too long" in out and "Cut about" in out


def test_short_draft_is_rejected():
    est = sl.estimate(scenes("Nvidia fell 5%.", "Here is why.", "Chips are hot."))
    assert not est["ok"] and est["message"].startswith("too short")


def test_slower_voice_takes_longer():
    s = json.loads(EXAMPLE.read_text())
    assert sl.estimate(s, speed=1.0)["seconds"] > sl.estimate(s, speed=1.2)["seconds"]


def test_missing_file_exits_2(tmp_path):
    assert sl.main([str(tmp_path / "nope.json")]) == 2


def test_pauses_add_time():
    plain = sl.scene_seconds("Take-Two fell today and nobody knows why yet")[0]
    commas = sl.scene_seconds("Take-Two fell today, and nobody knows why, yet")[0]
    beat = sl.scene_seconds("Take-Two fell today... and nobody knows why yet")[0]
    assert commas - plain == pytest.approx(2 * 0.14, abs=0.01)
    assert beat - plain == pytest.approx(0.38, abs=0.01)
    # the mark that ends a line adds nothing: the scene pause follows it
    assert sl.scene_seconds("It fell.")[0] == pytest.approx(sl.scene_seconds("It fell")[0])


def test_style_errors_reject_and_warnings_print(tmp_path, capsys):
    script = json.loads(EXAMPLE.read_text())
    assert sl.estimate(script)["style_errors"] == []
    script["scenes"][2]["voiceover"] = "[excited] " + script["scenes"][2]["voiceover"]
    est = sl.estimate(script)
    assert not est["ok"] and est["message"].startswith("style:")
    errs, warns = sl.style_check([
        "Oracle stock jumped 9% in one day.",
        "Oracle jumped today and it is a big day because the company reported revenue that beat every single estimate analysts made",
        "Wait... what... really — yes."])
    assert errs == []
    assert any("without a pause" in w for w in warns)
    assert any("contraction" in w for w in warns)
    assert any("ellipses/dashes" in w for w in warns)


def test_outside_28_to_38_target_warns_but_still_passes(monkeypatch):
    monkeypatch.setattr(sl, "VOICE_PACE", 1.0)
    est = sl.estimate(json.loads(EXAMPLE.read_text()))  # about 43 s: legal (25-45) but past the soft target
    assert est["ok"] and any("28-38 s target" in w for w in est["style_warnings"])


def test_estimate_allows_for_georges_slower_pace(monkeypatch):
    script = json.loads(EXAMPLE.read_text())
    monkeypatch.setattr(sl, "VOICE_PACE", 1.0)
    kokoro = sl.estimate(script)["seconds"]
    monkeypatch.setattr(sl, "VOICE_PACE", 1.15)
    assert sl.estimate(script)["seconds"] == pytest.approx(kokoro * 1.15, abs=0.2)


def test_hook_over_three_seconds_or_card_words_never_said_are_style_errors():
    """Nike job-0012 (2026-12-26): hook ran 4.84 s and its card said 'after' and 'admission' that the voice never said;
    both reached a finished video and failed the editor's hook check."""
    errs, _ = sl.style_check(["Nike's finance chief admitted it's slipping, and the stock fell 6.65%.", "Next."])
    assert any("takes about" in e for e in errs)
    errs, _ = sl.style_check(["Nike fell 6.65% today.", "Next."])
    assert not any("takes about" in e for e in errs)
    script = {"scenes": [{"voiceover": "Nike fell 6.65% today.", "card": {"kicker": "NIKE (NKE)", "big": "-6.65%",
                                                                          "sub": "after its finance chief's admission"}},
                         {"voiceover": "Then it kept going down for weeks and weeks and weeks and weeks."}]}
    assert any("never says" in e for e in sl.estimate(script)["style_errors"])


def test_a_title_that_leans_on_it_is_a_style_error():
    scenes = [{"voiceover": "Nike fell 6.65% today."}, {"voiceover": "Then it kept going down for weeks and weeks and weeks and weeks."}]
    bad = sl.estimate({"title": "Nike's CFO admitted it, stock fell 6.65%", "scenes": scenes})["style_errors"]
    good = sl.estimate({"title": "Nike's CFO admits it's losing ground", "scenes": scenes})["style_errors"]
    assert any("leans on" in e for e in bad) and not any("leans on" in e for e in good)
