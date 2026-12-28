"""Tests for pipeline/narrate_chatterbox.py (no model needed) and the engine switch in narrate.py."""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import narrate as nr  # noqa: E402
import narrate_chatterbox as cb  # noqa: E402
import publish  # noqa: E402


def test_main_voice_is_the_british_male_every_day():
    """Mitch, 2026-12-20: the main voice is bm_george (ElevenLabs has no key in any workflow); backups are never
    picked by the day, only by an explicit --voice."""
    d = date(2026, 12, 16)
    days = {cb.voice_for_day(d + timedelta(days=i)) for i in range(9)}
    assert days == {"bm_george"} == set(cb.ROTATION)
    assert set(cb.BACKUP_VOICES) <= set(cb.VOICES) and "bm_george" not in cb.BACKUP_VOICES


def test_check_accepts_the_same_words_and_numbers():
    assert cb.words_match("Why did Tesla only go up one percent?", "Why did Tesla only go up 1%?")[0]
    assert cb.words_match("Tesla closed at 441 dollars, up from 437 dollars.",
                          "Tesla closed at $441, up from $437.")[0]
    assert cb.words_match("It rose 1.2 percent.", "It rose 1.2%.")[0]


@pytest.mark.parametrize("heard", ["Tesla closed at $4.41.", "Tesla closed at $31.", "Tesla closed at $441. 3"])
def test_check_rejects_wrong_numbers_and_stray_words(heard):
    assert not cb.words_match("Tesla closed at 441 dollars.", heard)[0]


def test_check_rejects_missing_or_extra_words():
    assert not cb.words_match("The European Union just approved it.", "The just approved it")[0]
    assert not cb.words_match("Why did it fall?", "Why did it fall so far and so fast today")[0]


def test_peak_to_mean_flags_shouting():
    sr = cb.SAMPLE_RATE
    t = np.arange(sr * 4) / sr
    calm = 0.2 * np.sin(2 * np.pi * 150 * t)
    loud = calm.copy()
    loud[sr:int(1.6 * sr)] *= 6
    assert cb.peak_to_mean(calm) < cb.MAX_PEAK_TO_MEAN < cb.peak_to_mean(loud)


def _glide(f0, f1, secs=1.0, sr=cb.SAMPLE_RATE):
    f = np.linspace(f0, f1, int(secs * sr))
    return (0.3 * np.sin(2 * np.pi * np.cumsum(f) / sr)).astype(np.float32)


def test_question_rise_detects_a_rising_ending():
    sr = cb.SAMPLE_RATE
    rising = np.concatenate([_glide(120, 120, 1.5), _glide(120, 190, 0.5)])
    falling = np.concatenate([_glide(120, 120, 1.5), _glide(120, 90, 0.5)])
    assert cb.question_rises(rising, sr)
    assert not cb.question_rises(falling, sr)


def test_trim_reports_the_front_cut_and_keeps_the_voice():
    sr = cb.SAMPLE_RATE
    a = np.concatenate([np.zeros(sr // 2), _glide(150, 150, 0.5), np.zeros(sr // 2)]).astype(np.float32)
    out, lead = cb.trim(a)
    assert 0.35 < lead < 0.45 and 0.7 < len(out) / sr < 0.85  # grace kept: 0.10 s front, 0.14 s tail


def test_word_times_use_whisper_only_when_the_words_match():
    est = lambda text, s, e: [{"word": "est", "start": s, "end": e}]  # noqa: E731
    heard = [{"word": "a", "start": 0.3, "end": 0.5}, {"word": "b", "start": 0.5, "end": 0.9}]
    got = cb.piece_word_times(["a", "b"], heard, 0.25, 0.7, 10.0, est)
    assert [w["word"] for w in got] == ["a", "b"] and got[0]["start"] == 10.05 and got[1]["end"] == 10.65
    assert cb.piece_word_times(["a", "b", "c"], heard, 0.25, 0.7, 10.0, est)[0]["word"] == "est"


def test_packaging_record_keeps_the_voice(tmp_path):
    (tmp_path / "assets" / "job-1").mkdir(parents=True)
    (tmp_path / "assets" / "job-1" / "narration.json").write_text(
        json.dumps({"engine": "chatterbox", "voice": "bm_george"}))
    assert publish.narration_voice(tmp_path, "job-1") == "chatterbox:bm_george"
    assert publish.narration_voice(tmp_path, "job-2") is None
    rec = publish.packaging_record({}, {"snippet": {}}, voice="chatterbox:af_heart")
    assert rec["voice"] == "chatterbox:af_heart"


def test_no_silent_kokoro_fallback_when_chatterbox_cannot_run(tmp_path, monkeypatch):
    """Mitch, 2026-12-20 (permanent): only his chosen voices; a broken Chatterbox fails the step, loudly."""
    def boom(*a, **k):
        raise ImportError("no chatterbox here")
    monkeypatch.setattr(nr, "synthesize_chatterbox", boom)
    monkeypatch.setattr(nr, "ensure_models", lambda *a, **k: (tmp_path / "m", tmp_path / "v"))
    monkeypatch.delenv("SHORTS_ALLOW_KOKORO_FALLBACK", raising=False)
    script = tmp_path / "s.json"
    script.write_text(json.dumps({"scenes": [{"voiceover": "Take-Two fell 9.4% today."}]}))
    with pytest.raises(SystemExit) as e:
        nr.narrate(script, tmp_path / "out", nr.Settings(engine="chatterbox", voice="af_heart"))
    assert "no fallback voice" in str(e.value)


def _fake_engine(monkeypatch, clock):
    """A Chatterbox stand-in: each try costs 60 s on the fake clock and always fails the check."""
    calls = []

    class FakeEngine:
        def __init__(self, voice, ref):
            pass

        def speak_checked(self, text, tries=cb.MAX_TRIES):
            calls.append(tries)
            clock[0] += 60 * tries
            return {"audio": np.zeros(2400, dtype=np.float32), "heard_words": [], "ok": False, "why": "x", "tries": tries}

    import time
    monkeypatch.setattr(cb, "Engine", FakeEngine)
    monkeypatch.setattr(cb, "make_reference", lambda *a: "ref.wav")
    monkeypatch.setattr(nr, "ensure_models", lambda download=False: ("m", "v"))
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    return calls


def test_chatterbox_gets_one_try_per_sentence_after_the_soft_limit(monkeypatch):
    clock = [0.0]
    calls = _fake_engine(monkeypatch, clock)
    monkeypatch.setattr(nr, "CHATTERBOX_SOFT_S", 500)
    monkeypatch.setattr(nr, "CHATTERBOX_BUDGET_S", 10_000)
    nr.synthesize_chatterbox(["One two.", "Three four.", "Five six."], nr.Settings(engine="chatterbox", voice="af_heart"))
    assert calls == [cb.MAX_TRIES, cb.MAX_TRIES, 1]     # 360 s, 720 s: past 500 s only one try


def test_chatterbox_over_budget_raises_so_narrate_falls_back_to_kokoro(monkeypatch):
    clock = [0.0]
    _fake_engine(monkeypatch, clock)
    monkeypatch.setattr(nr, "CHATTERBOX_SOFT_S", 100)
    monkeypatch.setattr(nr, "CHATTERBOX_BUDGET_S", 400)
    with pytest.raises(TimeoutError):
        nr.synthesize_chatterbox(["One.", "Two.", "Three."], nr.Settings(engine="chatterbox", voice="af_heart"))


def test_soft_onset_is_not_shaved_and_edges_are_checked():
    """Mitch 2026-12-19: "still" lost its s near 0:20. A quiet fricative (-52 dB under the vowel) must survive the trim."""
    sr = cb.SAMPLE_RATE
    rng = np.random.default_rng(1)
    s_sound = (rng.standard_normal(int(sr * 0.12)) * 0.0004).astype(np.float32)   # about -52 dB under the vowel
    vowel = _glide(150, 150, 0.4) * 0.5
    a = np.concatenate([np.zeros(sr // 2), s_sound, vowel, np.zeros(sr // 2)]).astype(np.float32)
    out, lead = cb.trim(a, first_start=0.5)
    assert lead <= 0.42 and len(out) / sr > 0.12 + 0.4  # the soft s is inside the kept audio
    assert cb.edge_clipped(out) is None                  # good audio is not flagged
    cut_mid = a[int(sr * 0.62):int(sr * 0.9)]            # starts and ends inside the vowel
    assert "starts mid-sound" in (cb.edge_clipped(cut_mid) or "")
    ok, _ = cb.check_edges(cut_mid, [{"word": "x", "start": 0.0, "end": 0.2}])
    assert not ok


def test_a_single_changed_word_fails_the_check():
    """Mitch, 2026-12-20 (Nike): the voice said "rock fell" for "stock fell"; one wrong word in a short sentence."""
    assert not cb.words_match("Stock fell 6.65%.", "Rock fell 6.65%.")[0]
    assert not cb.words_match("The stock fell sharply on Tuesday after the news.",
                              "The rock fell sharply on Tuesday after the news.")[0]
    assert not cb.words_match("The stock fell sharply on Tuesday after the news.",
                              "The fell sharply on Tuesday after the news.")[0]  # first word lost


def test_spelling_variants_still_pass():
    assert cb.words_match("The stock fell on Nike's news.", "The stock fell on Nike news.")[0]
    assert cb.words_match("Sales fell 11% last quarter.", "sales fell 11% last quarter")[0]
    assert cb.words_match("Competitors gained 5 billion dollars.", "Competitor gained 5 billion dollars.")[0]


def test_built_in_voice_reads_numbers_as_words():
    """job-0014 (2026-12-28): the built-in voice read "155 dollars" as "55" six times; it gets the number as words."""
    assert cb.spell_numbers("it rose 12.78 percent to near 155 dollars") == \
        "it rose twelve point seven eight percent to near one hundred fifty-five dollars"
    assert cb.spell_numbers("from 1,234 to 98, in 2026") == \
        "from one thousand two hundred thirty-four to ninety-eight, in two thousand twenty-six"
    assert cb.spell_numbers("No numbers here.") == "No numbers here."
