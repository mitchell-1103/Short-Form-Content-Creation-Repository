"""Tests for pipeline/narrate.py. Most run without the voice model; the last one
speaks a short line and is skipped when models/kokoro/ is empty.
Run: python -m pytest pipeline/tests"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import narrate as nr  # noqa: E402


# --- spoken text -----------------------------------------------------------

@pytest.mark.parametrize("text, said", [
    ("It closed at $210.15 today", "It closed at 210 dollars and 15 cents today"),
    ("up to $3.5B in bookings", "up to 3.5 billion dollars in bookings"),
    ("up to $3.5 billion", "up to 3.5 billion dollars"),
    ("a $4 fee", "a 4 dollars fee"),
    ("$1,200.00", "1200 dollars"),
    ("fell 9.4%", "fell 9.4 percent"),
    ("-9.4% today", "minus 9.4 percent today"),
    ("+3.2% this year", "plus 3.2 percent this year"),
    ("On Nov 19, it", "On November 19th, it"),
    ("on December 10.", "on December 10th."),
    ("on December 22nd", "on December 22nd"),
    ("Oct 1, 2026", "Oct 1, 2026"),
    ("AT&T", "AT and T"),
])
def test_spoken(text, said):
    assert nr.spoken(text) == said


def test_ordinal():
    assert [nr.ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 31)] == \
        ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "23rd", "31st"]


# --- script reading --------------------------------------------------------

def test_scene_lines_formats():
    assert nr.scene_lines({"scenes": [{"voiceover": " Hi  there. "}, {"vo": "Two."}]}) == ["Hi there.", "Two."]
    assert nr.scene_lines({"script": {"scenes": [{"voiceover_line": "A."}]}}) == ["A."]
    assert nr.scene_lines({"script": ["A.", "B."]}) == ["A.", "B."]


def test_scene_lines_errors():
    with pytest.raises(ValueError):
        nr.scene_lines({"title": "no scenes"})
    with pytest.raises(ValueError):
        nr.scene_lines({"scenes": [{"on_screen_text": "no voiceover"}]})


def test_example_script_reads():
    path = Path(__file__).resolve().parent.parent / "examples" / "script.json"
    lines = nr.scene_lines(json.loads(path.read_text()))
    assert len(lines) == 7 and lines[0].startswith("GTA 6")


# --- timing ----------------------------------------------------------------

def test_estimate_word_times_cover_scene_in_order():
    words = nr.estimate_word_times("Take-Two fell 9.4 percent today.", 2.0, 5.0)
    assert [w["word"] for w in words] == ["Take-Two", "fell", "9.4", "percent", "today."]
    assert words[0]["start"] == 2.0 and words[-1]["end"] == 5.0
    for a, b in zip(words, words[1:]):
        assert a["end"] == pytest.approx(b["start"], abs=0.002)
        assert a["start"] < a["end"]


@dataclass
class T:
    phoneme: str
    start: float
    end: float


def fake_timings(phonemes: str, step: float = 0.05):
    return [T(p, i * step, (i + 1) * step) for i, p in enumerate(phonemes)]


def test_timed_word_times_handles_joined_words():
    # espeak joins "of the" into one group in context; each word alone differs a little
    line = "ɡˈeɪm ʌvðə jˈɪɹ."
    words = ["Game", "of", "the", "Year."]
    alone = ["ɡˈeɪm", "ʌv", "ðə", "jˈɪɹ."]
    out = nr.timed_word_times(words, alone, fake_timings(line), offset=10.0)
    assert [w["word"] for w in out] == words
    # "of" is phonemes 6-7, "the" 8-9 (0.05 s each), shifted by the offset
    assert out[1]["start"] == pytest.approx(10.30) and out[1]["end"] == pytest.approx(10.40)
    assert out[2]["start"] == pytest.approx(10.40) and out[2]["end"] == pytest.approx(10.50)
    for a, b in zip(out, out[1:]):
        assert a["end"] <= b["start"]


def test_timed_word_times_multi_group_number():
    line = "nˈaɪn pɔɪnt fˈɔːɹ pɚsˈɛnt"
    out = nr.timed_word_times(["9.4", "percent"], ["nˈaɪn pɔɪnt fˈɔːɹ", "pɚsˈɛnt"], fake_timings(line), 0.0)
    assert out[0]["start"] == pytest.approx(0.0)
    assert out[1]["start"] > out[0]["end"] - 1e-9


def test_timed_word_times_rejects_mismatch():
    assert nr.timed_word_times(["hello"], ["həlˈoʊ"], fake_timings("ɡʊdbˈaɪ wˈɜːld"), 0.0) is None
    assert nr.timed_word_times([], [], [], 0.0) is None


# --- track assembly --------------------------------------------------------

def test_build_track_pauses_and_spans():
    sr = nr.SAMPLE_RATE
    clips = [np.ones(sr, dtype=np.float32) * 0.5, np.ones(sr // 2, dtype=np.float32), np.ones(sr, dtype=np.float32)]
    s = nr.Settings(scene_pause=0.2, hook_pause=0.3)
    track, spans = nr.build_track(clips, s)
    assert spans == [(0.0, 1.0), (1.3, 1.8), (2.0, 3.0)]
    assert len(track) == int(3.0 * sr)
    assert track[0] == 0.0                              # fade in: no click at 0.0 s
    assert np.max(np.abs(track)) == pytest.approx(0.89, abs=1e-4)
    assert np.all(track[int(1.05 * sr):int(1.25 * sr)] == 0)  # the hook pause is silent


def test_merge_sources_replaces_old_narration(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps([{"asset": "chart", "license": "own"}, {"asset": "narration", "voice": "old"}]))
    nr.merge_sources(path, {**nr.LICENSE_NOTE, "voice": "af_heart"})
    data = json.loads(path.read_text())
    assert [d["asset"] for d in data] == ["chart", "narration"]
    assert data[1]["voice"] == "af_heart" and data[1]["commercial_use"] is True


def test_missing_model_message(tmp_path, monkeypatch):
    monkeypatch.setattr(nr, "MODEL_DIR", tmp_path / "none")
    with pytest.raises(SystemExit, match="--download-models"):
        nr.ensure_models(download=False)


# --- end to end (needs the model files) -------------------------------------

HAVE_MODEL = all((nr.MODEL_DIR / f).exists() for f in nr.MODEL_FILES)


@pytest.mark.skipif(not HAVE_MODEL, reason="Kokoro model not downloaded (run narrate.py --download-models)")
def test_narrate_end_to_end(tmp_path):
    script = tmp_path / "job-test.json"
    script.write_text(json.dumps({"scenes": [
        {"voiceover": "Take-Two fell 9.4% today."},
        {"voiceover": "It closed at $210.15."},
    ]}))
    out = tmp_path / "assets"
    result = nr.narrate(script, out, nr.Settings())
    assert (out / "narration.wav").exists()
    data = json.loads((out / "narration.json").read_text())
    assert data["word_timing"] == "model"
    assert data["scenes"][0]["start"] == 0.0
    assert data["scenes"][1]["start"] > data["scenes"][0]["end"]
    words = [w for s in data["scenes"] for w in s["words"]]
    assert [w["word"] for w in words][:2] == ["Take-Two", "fell"]
    assert all(a["start"] <= b["start"] for a, b in zip(words, words[1:]))
    assert words[-1]["end"] <= result["duration"] + 0.01
    assert data["warnings"]  # a 2-line test is far under 25 s
    assert json.loads((out / "sources.json").read_text())[0]["license"].startswith("Apache-2.0")
