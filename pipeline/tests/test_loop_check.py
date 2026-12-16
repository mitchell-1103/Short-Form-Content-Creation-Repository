"""Tests for pipeline/loop_check.py: the last line must run into the hook."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import loop_check as lc  # noqa: E402

HOOK = "Why did Nvidia just drop 3.56%?"


def test_repeated_opening_is_rejected():
    # job-0002 (2026-12-15): ended "Will Nvidia answer it? Why did" and opened "Why did Nvidia..."
    errs, seam = lc.check([HOOK, "Nvidia makes AI chips.", "Will Nvidia answer it? Why did"])
    assert errs and "same words" in errs[0]
    assert "Why did" in seam


@pytest.mark.parametrize("ending", [
    "Nvidia hasn't confirmed it. So the real question is",
    "Nvidia hasn't confirmed it. And here's the thing,",
    "Still no word from Nvidia, because",
    "Nvidia hasn't answered yet… so",
])
def test_lead_in_endings_pass(ending):
    errs, _ = lc.check([HOOK, "Nvidia makes AI chips.", ending])
    assert errs == []


@pytest.mark.parametrize("ending", [
    "Nvidia hasn't confirmed it.",           # hard stop
    "Will Nvidia answer?",                   # hard stop
    "Nvidia hasn't confirmed the report",    # no lead-in
])
def test_hard_stops_and_dead_ends_are_rejected(ending):
    errs, _ = lc.check([HOOK, "Nvidia makes AI chips.", ending])
    assert errs and errs[0].startswith("loop:")


def test_single_repeated_word_is_rejected():
    errs, _ = lc.check(["Because Nvidia fell 3.56%, what now?", "Body.", "That's it, because"])
    assert errs and "same words" in errs[0]


def test_one_line_script_cannot_loop():
    assert lc.check([HOOK])[0]


def test_script_length_rejects_a_bad_loop():
    import script_length as sl
    script = {"scenes": [{"voiceover": HOOK}, {"voiceover": "Nvidia makes the chips behind AI, and it fell on a report, "
              "though Nvidia hasn't confirmed it, so check the company's own word before you trust the story."},
              {"voiceover": "Will Nvidia answer? Why did"}]}
    est = sl.estimate(script)
    assert not est["ok"] and est["loop_errors"]
