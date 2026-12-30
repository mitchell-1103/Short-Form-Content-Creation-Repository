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
    ("It closed at $210.15 today", "It closed at 210 dollars today"),
    ("down from $231.96", "down from 232 dollars"),
    ("at $39.50", "at 39 dollars and 50 cents"),
    ("at $12.05", "at 12 dollars and 5 cents"),
    ("at $1.25", "at 1 dollar and 25 cents"),
    ("at $40.49", "at 40 dollars"),
    ("at $999.60", "at 1000 dollars"),
    ("at $1,234.56", "at 1230 dollars"),
    ("at $12,345.67", "at 12300 dollars"),
    ("-$4", "minus 4 dollars"),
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
    ("It fell — hard.", "It fell— hard."),
    ("Wait—what?", "Wait— what?"),
    ("a - b", "a— b"),
    ("It fell ... hard", "It fell... hard"),
    ("So… yeah", "So… yeah"),
    ("— no", "no"),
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


# --- human pauses at punctuation --------------------------------------------

def speech_and_timings(spec, sr=nr.SAMPLE_RATE):
    """spec: list of (phoneme, seconds, loud). Returns audio and phoneme timings."""
    audio, timings, t = [], [], 0.0
    for ph, secs, loud in spec:
        n = int(round(secs * sr))
        audio.append((np.sin(np.arange(n) * 0.3) * 0.5).astype(np.float32) if loud else np.zeros(n, np.float32))
        timings.append(T(ph, t, t + secs))
        t += secs
    return np.concatenate(audio), timings


def gaps(audio, sr=nr.SAMPLE_RATE, min_s=0.03):
    """Silent runs as (start, length) in seconds."""
    silent = np.abs(audio) < 1e-6
    out, run = [], 0
    for i, v in enumerate(np.append(silent, False)):
        if v:
            run += 1
        elif run:
            if run / sr >= min_s:
                out.append((round((i - run) / sr, 2), round(run / sr, 2)))
            run = 0
    return out


def test_pause_marks_kinds_and_last_mark_skipped():
    tl = [T(p, i * .05, (i + 1) * .05) for i, p in enumerate(["a", ",", " ", "b", ".", ".", ".", " ", "c", "—", " ", "d", "?", " ", "e", "."])]
    assert nr.pause_marks(tl) == [(1, "clause"), (6, "beat"), (9, "beat"), (12, "sentence")]


def test_add_pauses_cuts_a_soft_beat_at_a_dash_but_never_chops_a_comma():
    s = nr.Settings(clause_pause=0.14, beat_pause=0.38, sentence_pause=0.24)
    # "a, b— c": the model ran straight through both marks (no silence at all)
    audio, tl = speech_and_timings([("a", .2, 1), (",", .02, 1), (" ", .03, 1), ("b", .2, 1),
                                    ("—", .02, 1), (" ", .03, 1), ("c", .2, 1)])
    out, moved = nr.add_pauses(audio, tl, s)
    # only the dash gets a pause: silence cut into running sound at a comma sounded choppy
    assert len(out) / nr.SAMPLE_RATE == pytest.approx(len(audio) / nr.SAMPLE_RATE + 0.38, abs=0.002)
    assert [g[1] for g in gaps(out)] == pytest.approx([0.38], abs=0.011)
    assert moved[3].start == pytest.approx(tl[3].start, abs=0.002)
    assert moved[6].start == pytest.approx(tl[6].start + 0.38, abs=0.002)
    # the beat fades out and back in over 25 ms instead of stopping dead
    g0 = int(gaps(out)[0][0] * nr.SAMPLE_RATE)
    before = out[g0 - int(0.012 * nr.SAMPLE_RATE): g0]
    assert np.max(np.abs(before)) < 0.6 * np.max(np.abs(out[: int(0.15 * nr.SAMPLE_RATE)]))


def test_split_pieces_at_sentence_ends_ellipses_and_dashes():
    assert nr.split_pieces("Why? One article points to it... but that's not confirmed.") == [
        ("Why?", "sentence"), ("One article points to it...", "beat"), ("but that's not confirmed.", None)]
    assert nr.split_pieces("It fell 9.4 percent, and yeah,") == [("It fell 9.4 percent, and yeah,", None)]
    assert nr.split_pieces("Big—then gone!") == [("Big—", "beat"), ("then gone!", None)]


def test_clean_end_keeps_the_release_then_fades():
    sr = nr.SAMPLE_RATE
    t = np.arange(int(1.2 * sr)) / sr   # a word, its release dying away, then 0.6 s of silence
    audio = (np.sin(2 * np.pi * 150 * t) * np.exp(-np.clip(t - 0.3, 0, None) * 30)).astype(np.float32)
    audio[int(0.6 * sr):] = 0
    tl = [T("a", 0.0, 0.3), T(".", 0.3, 0.32), T(" ", 0.32, 1.2)]
    out, moved = nr.clean_end(audio, tl)
    assert 0.3 + 0.1 < len(out) / sr < 0.56  # the decay is kept, not cut at the word end, but the silence after is not
    assert abs(out[-1]) < 1e-3                                       # and it fades to nothing
    assert all(m.end <= len(out) / sr + 1e-9 for m in moved)


def test_add_pauses_tops_up_existing_gap_and_never_shortens():
    s = nr.Settings(clause_pause=0.14, sentence_pause=0.24, beat_pause=0.38)
    audio, tl = speech_and_timings([("a", .2, 1), (".", .02, 1), (" ", .10, 0), ("b", .2, 1),
                                    (",", .02, 1), (" ", .30, 0), ("c", .2, 1)])
    out, moved = nr.add_pauses(audio, tl, s)
    g = [x[1] for x in gaps(out)]
    assert g[0] == pytest.approx(0.24, abs=0.011)     # 0.10 s gap topped up to 0.24 s
    assert g[1] == pytest.approx(0.30, abs=0.011)     # 0.30 s gap already longer than 0.14 s: left alone
    assert moved[-1].start == pytest.approx(tl[-1].start + 0.14, abs=0.011)


def test_add_pauses_off():
    s = nr.Settings(clause_pause=0, sentence_pause=0, beat_pause=0)
    audio, tl = speech_and_timings([("a", .2, 1), (",", .02, 1), ("b", .2, 1)])
    out, moved = nr.add_pauses(audio, tl, s)
    assert len(out) == len(audio) and [m.start for m in moved] == [t.start for t in tl]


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
    assert data["pauses"] == {"sentence": 0.24, "clause": 0.14, "beat": 0.38}
    assert json.loads((out / "sources.json").read_text())[0]["license"].startswith("Apache-2.0")


# --- intonation ------------------------------------------------------------

def tone(freqs, sr=nr.SAMPLE_RATE, secs=0.6):
    """A voiced-like buzz whose pitch glides through `freqs`."""
    n = int(secs * sr)
    f = np.interp(np.arange(n), np.linspace(0, n, len(freqs)), freqs)
    ph = 2 * np.pi * np.cumsum(f) / sr
    return (0.4 * np.sin(ph) + 0.2 * np.sin(2 * ph) + 0.1 * np.sin(3 * ph)).astype(np.float32)


def test_psola_unchanged_at_ratio_one_and_shifts_pitch():
    x = tone([120, 120])
    assert np.allclose(nr.psola(x, lambda i: 1.0), x, atol=1e-5)
    y = nr.psola(x, lambda i: 2 ** (4 / 12))
    assert len(y) == len(x)
    fx, _ = nr.f0_track(x)
    fy, _ = nr.f0_track(y)
    mid = slice(len(fx) // 4, 3 * len(fx) // 4)
    shift = 12 * np.log2(np.nanmedian(fy[mid]) / np.nanmedian(fx[mid]))
    assert shift == pytest.approx(4, abs=0.6)


def test_psola_leaves_silence_silent():
    # Praat's resynthesis left a constant offset in silent stretches, which thumped where a clip ended
    x = np.concatenate([tone([120, 120], secs=0.6), np.zeros(int(0.4 * nr.SAMPLE_RATE), dtype=np.float32)])
    y = nr.psola(x, lambda i: 2 ** (1 / 12))
    tail = y[int(0.75 * nr.SAMPLE_RATE):]
    assert np.max(np.abs(tail)) < 1e-4


def test_intonation_marks_finds_questions_and_exclamations():
    text = "Why the drop? It fell 9.4 percent! Is it over? No."
    tl = [T(p, i * .05, (i + 1) * .05) for i, p in enumerate(
        "wˈaɪ ðə dɹˈɑːp? ɪt fˈɛl nˈaɪn pˈɔɪnt fˈɔːɹ pɚsˈɛnt! ɪz ɪt ˈoʊvɚ? nˈoʊ.")]
    spots = nr.intonation_marks(text, tl)
    assert [s["kind"] for s in spots] == ["wh_question", "exclaim", "question"]
    for s in spots:
        assert tl[s["mark"]].phoneme in "?!"
        assert s["sentence_start"] <= s["word_start"] < s["word_end"] <= tl[s["mark"]].start + 1e-9
    # the question's last word is "over": it starts after the last space before "?"
    q = spots[2]
    first_sound_of_over = next(t for t in tl if t.phoneme == "o")
    assert q["word_start"] == pytest.approx(first_sound_of_over.start)


def test_intonation_marks_skip_when_text_and_phonemes_disagree():
    tl = [T(p, i * .05, (i + 1) * .05) for i, p in enumerate("ɪz ɪt ˈoʊvɚ")]
    assert nr.intonation_marks("Is it over?", tl) == []


def test_add_intonation_raises_a_falling_question_and_keeps_length():
    sr = nr.SAMPLE_RATE
    # "is it over?": steady, then the last word falls from 120 to 85 Hz like the model does
    audio = np.concatenate([tone([120, 120], secs=0.5), tone([120, 85], secs=0.5)])
    tl = [T("ɪ", 0.0, 0.25), T(" ", 0.25, 0.5), T("ˈ", 0.5, 0.55), T("o", 0.55, 0.99), T("?", 0.99, 1.0)]
    out = nr.add_intonation(audio, "Is over?", tl, nr.Settings())
    assert len(out) == len(audio)
    assert np.allclose(out[:int(0.25 * sr)], audio[:int(0.25 * sr)], atol=1e-5)  # before the rise: untouched
    fo, _ = nr.f0_track(audio[int(0.85 * sr):int(0.97 * sr)])
    fn, _ = nr.f0_track(out[int(0.85 * sr):int(0.97 * sr)])
    assert np.nanmedian(fn) > np.nanmedian(fo) * 1.2   # the end now goes up instead of down
    off = nr.add_intonation(audio, "Is over?", tl, nr.Settings(question_rise=0, wh_question_rise=0))
    assert np.allclose(off, audio, atol=1e-5)


def test_clean_start_cuts_the_lead_in_and_moves_timings():
    sr = nr.SAMPLE_RATE
    audio = np.arange(sr, dtype=np.float32) / sr          # 1 s ramp, so the cut point is visible
    tl = [T(".", 0.0, 0.1), T(" ", 0.1, 0.3), T("ˈ", 0.3, 0.3), T("o", 0.3, 0.5), T("?", 0.5, 0.6)]
    out, moved = nr.clean_start(audio, tl)
    cut = int(round((0.3 - nr.START_MARGIN) * sr))
    assert len(out) == sr - cut and out[0] == 0.0         # short fade in, no click
    assert out[200] == pytest.approx(audio[cut + 200])
    assert [t.phoneme for t in moved] == ["ˈ", "o", "?"]  # lead-in gone, stress mark kept
    assert moved[1].start == pytest.approx(nr.START_MARGIN, abs=1e-4)


def test_limit_only_turns_down_peaks():
    sr = nr.SAMPLE_RATE
    x = tone([120, 120], secs=1.0) * 1.5   # peaks at 1.05
    x[: sr // 2] *= 0.3                    # a quiet first half
    y = nr.limit(x)
    assert np.max(np.abs(y)) <= 0.99
    assert np.allclose(y[: sr // 2 - 600], x[: sr // 2 - 600])  # quiet part untouched (no waveshaping)
    small = tone([120, 120]) * 0.5
    assert np.array_equal(nr.limit(small), small)


def test_presence_lifts_consonant_band_only():
    sr = nr.SAMPLE_RATE
    t = np.arange(sr) / sr
    low, high = np.sin(2 * np.pi * 300 * t), np.sin(2 * np.pi * 4000 * t)
    gain = lambda x: 20 * np.log10(np.std(nr.presence(x.astype(np.float32), 3.0)[2000:-2000]) / np.std(x[2000:-2000]))
    assert gain(high) == pytest.approx(3.0, abs=0.2)
    assert abs(gain(low)) < 0.3
    assert np.array_equal(nr.presence(high.astype(np.float32), 0), high.astype(np.float32))


# --- excited delivery ------------------------------------------------------

def test_scene_deliveries():
    script = {"scenes": [{"voiceover": "Hook."}, {"voiceover": "Calm line."}, {"voiceover": "Huge!"},
                         {"voiceover": "Marked.", "delivery": "excited"},
                         {"voiceover": "No hype!", "delivery": "normal"}]}
    lines = nr.scene_lines(script)
    # Mitch (2026-12-15): the hook's excited voice, ALWAYS
    assert nr.scene_deliveries(script, lines) == ["excited"] * 5


def test_key_word_span_takes_number_and_unit():
    words = [{"word": w, "start": i * 0.2, "end": i * 0.2 + 0.18} for i, w in
             enumerate(["Take-Two", "lost", "9.4", "percent", "today."])]
    assert nr.key_word_span(words) == (0.4, 0.6 + 0.18)
    assert nr.key_word_span(words[:2]) is None


def test_excite_keeps_length_lifts_pitch_and_widens_range():
    x = np.concatenate([tone([120, 140]), tone([140, 100])])
    y = nr.excite(x, None, nr.Settings())
    assert len(y) == len(x)
    fx, _ = nr.f0_track(x)
    fy, _ = nr.f0_track(y)
    semis = lambda f: 12 * np.log2(f[np.isfinite(f)])
    assert np.median(semis(fy)) > np.median(semis(fx)) + 0.5     # lifted
    assert np.ptp(semis(fy)) > np.ptp(semis(fx)) * 1.2           # livelier: wider pitch movement
    assert np.max(np.abs(y)) <= 0.99


def test_voice_tone_turns_down_vowel_buzz_but_keeps_consonants():
    sr = nr.SAMPLE_RATE
    t = np.arange(sr) / sr
    vowel = (0.5 * np.sin(2 * np.pi * 300 * t) + 0.02 * np.sin(2 * np.pi * 5600 * t)).astype(np.float32)
    rng = np.random.default_rng(0)
    from scipy.signal import butter, sosfilt
    hiss = sosfilt(butter(4, 4000, "high", fs=sr, output="sos"), rng.normal(0, 0.2, sr)).astype(np.float32)
    s = nr.Settings(warmth_db=0)
    def level(x, lo, hi):
        spec = np.abs(np.fft.rfft(x[4000:-4000]))
        f = np.fft.rfftfreq(len(x) - 8000, 1 / sr)
        return 20 * np.log10(spec[(f >= lo) & (f < hi)].sum())
    v = nr.voice_tone(vowel, s)
    assert level(v, 5500, 5700) - level(vowel, 5500, 5700) < -12      # the vowel's top harmonic: much quieter
    assert abs(level(v, 250, 350) - level(vowel, 250, 350)) < 0.5      # its body untouched
    h = nr.voice_tone(hiss, s)
    assert level(h, 4000, 6000) - level(hiss, 4000, 6000) > 0.5        # an s keeps its hiss (a small lift)
    off = nr.voice_tone(vowel, nr.Settings(debuzz_db=0, consonant_db=0, warmth_db=0))
    assert np.allclose(off, vowel, atol=1e-6)


def test_download_models_alone_needs_no_script(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(nr, "ensure_models", lambda download: calls.append(download) or (Path("m.onnx"), Path("v.bin")))
    assert nr.main(["--download-models"]) == 0
    assert calls == [True] and "models ready" in capsys.readouterr().out


def test_no_script_and_no_download_is_an_error():
    with pytest.raises(SystemExit) as e:
        nr.main([])
    assert e.value.code == 2


def test_unit_said_once():
    assert nr.spoken("from $120 to $98") == "from 120 to 98 dollars"
    assert nr.spoken("between $5 and $9") == "between 5 and 9 dollars"


def test_dollars_said_once_per_sentence_and_comma_kept():
    # Mitch (2026-12-19): "860 dollars now 803 dollars" said "dollars" twice and lost the comma's pause
    assert nr.spoken("It closed at $860, now $803.") == "It closed at 860 dollars, now 803."
    assert nr.spoken("At $40, then $50. Later $60.") == "At 40 dollars, then 50. Later 60 dollars."
    assert nr.spoken("up to $3.5B, from $2B") == "up to 3.5 billion dollars, from 2 billion dollars"
    assert nr.spoken("$1,200.00") == "1200 dollars"


def test_bare_decimal_prices_are_said_as_dollars_and_cents_never_a_bare_decimal():
    """Mitch 2026-12-20 (Nike): "from 34.01 to 31.75 dollars" was read "thirty four number O one"."""
    out = nr.spoken("The shares slid from 34.01 to 31.75 dollars in a single day.")
    assert out == "The shares slid from 34 dollars and 1 cent to 31 dollars and 75 cents in a single day."
    assert "34.01" not in out and "31.75" not in out
    assert nr.spoken("fell from 243.50 to 231.96 dollars") == "fell from 244 to 232 dollars"
    assert nr.spoken("EPS was 1.05 last year.") == "EPS was 1 point oh 5 last year."
    assert nr.spoken("Shares fell 6.65%.") == "Shares fell 6.65 percent."


def test_the_voice_check_reads_spoken_prices_like_whisper_writes_them():
    import narrate_chatterbox as cbx
    spoken = nr.spoken("The shares slid from 34.01 to 31.75 dollars in a single day.")
    assert cbx.words_match(spoken, "The shares slid from $34.01 to $31.75 in a single day.")[0]
    assert not cbx.words_match(spoken, "The shares slid from $34.10 to $31.75 in a single day.")[0]


def _fake_george(monkeypatch, heard_for):
    """George and Whisper stand-ins: tts returns silence-padded noise bytes via ffmpeg-free monkeypatching."""
    import numpy as np
    import narrate_elevenlabs as elv
    calls = {"n": 0}

    def tts(text, key, tries=3, seed=None):
        calls["n"] += 1
        return b"mp3", {}, "fake-model"

    monkeypatch.setattr(elv, "tts", tts)
    monkeypatch.setattr(elv, "api_key", lambda: "k")
    monkeypatch.setattr(elv.subprocess, "run", lambda *a, **k: None)

    def fake_read(path, dtype="float32"):
        t = np.linspace(0, 1, 24000)
        env = np.sin(np.pi * t) ** 2  # starts and ends in silence
        return (0.3 * env * np.sin(2 * np.pi * 180 * t)).astype(np.float32), 24000
    import soundfile as sf
    monkeypatch.setattr(sf, "read", fake_read)

    class Chk:
        def listen(self, audio, sr):
            return heard_for(calls["n"])
    return elv, calls, Chk()


def test_george_wrong_word_is_spoken_again_then_passes(monkeypatch):
    """Mitch 2026-12-20: "rock fell" for "stock fell" is spoken again, never shipped."""
    elv, calls, chk = _fake_george(monkeypatch, lambda n: "Rock fell 6.65 percent." if n == 1 else "Stock fell 6.65 percent.")
    out = elv.synthesize(["Stock fell 6.65 percent."], 24000, checker=chk)
    assert calls["n"] == 2 and out[0][3]["tries"] == 2 and out[0][3]["unverified"] == []


def test_george_word_still_wrong_stops_the_build(monkeypatch):
    elv, calls, chk = _fake_george(monkeypatch, lambda n: "Rock fell 6.65 percent.")
    with pytest.raises(elv.VoiceCheckFailed):
        elv.synthesize(["Stock fell 6.65 percent."], 24000, checker=chk)
    assert calls["n"] == elv.MAX_TRIES


def test_qwen3_aiden_is_the_default_engine_and_a_failed_line_stops_with_no_other_voice(monkeypatch, tmp_path):
    """Mitch, 2026-12-20: "lock it in": Qwen3 Aiden (free) is the main voice; a line that stays wrong stops the step."""
    import narrate_qwen3 as q3
    script = tmp_path / "s.json"
    script.write_text(json.dumps({"scenes": [{"voiceover": "Nike fell 6.65%."}]}))
    seen = {}

    def fail(lines, sr, voice):
        seen["voice"] = voice
        raise q3.VoiceCheckFailed("still wrong")
    monkeypatch.setattr(q3, "synthesize", fail)
    monkeypatch.setattr(nr, "ensure_models", lambda download: (None, None))
    monkeypatch.setenv("SHORTS_NO_VOICE_BACKUP", "1")
    with pytest.raises(SystemExit) as e:
        nr.main([str(script), "--out", str(tmp_path / "out")])
    assert seen["voice"] == "aiden"
    assert "Qwen3 voice failed" in str(e.value) and "No other voice" in str(e.value)


def test_qwen3_reads_decimals_out_and_rejects_changed_missing_or_extra_words():
    import narrate_qwen3 as q3
    assert q3.read_decimals("rose 12.78 percent, 0.5 and 155") == "rose twelve point seven eight percent, zero point five and 155"
    say = "On Friday, it rose 12.78 percent to near 155 dollars."
    assert q3.check_words(say, "On Friday, it rose 12.78 percent to near 155 dollars.")[0]
    assert q3.check_words(say, "On Friday, it rose 12 point 78 percent to near $155.")[0]
    assert not q3.check_words(say, "On Friday, it rose 12 78 percent to near 155 dollars.")[0]      # misread number
    assert not q3.check_words(say, "On Friday, it 12.78 percent to near 155 dollars.")[0]          # lost word
    assert not q3.check_words("Could you tell it was AI?", "Heh, could you tell it was AI? Heh.")[0]  # extra words


def _backup_setup(monkeypatch, tmp_path, heard_for):
    import narrate_qwen3 as q3
    import narrate_elevenlabs as elv
    import numpy as np
    script = tmp_path / "s.json"
    script.write_text(json.dumps({"scenes": [{"voiceover": "Nike fell 6.65%."}]}))

    def fail(lines, sr, voice):
        raise q3.VoiceCheckFailed("still wrong")
    monkeypatch.setattr(q3, "synthesize", fail)
    monkeypatch.setattr(nr, "ensure_models", lambda download: (None, None))
    tried = []

    def fake_synth(lines, st, mp, vp, deliveries):
        tried.append(st.voice)
        return [(np.zeros(2400, dtype="float32"), [], None, None) for _ in lines]
    monkeypatch.setattr(nr, "synthesize", fake_synth)

    class Chk:
        def listen(self, audio, sr):
            return heard_for(tried[-1])
    monkeypatch.setattr(elv, "Checker", Chk)
    return script, tried


def test_aiden_failure_uses_the_british_male_next_and_says_so(monkeypatch, tmp_path):
    monkeypatch.delenv("SHORTS_NO_VOICE_BACKUP", raising=False)
    script, tried = _backup_setup(monkeypatch, tmp_path, lambda v: "Nike fell 6.65%.")
    lines = ["Nike fell 6.65%."]
    notes = ["VOICE BACKUP USED: Aiden (Qwen3) failed"]
    st = nr.Settings() if hasattr(nr, "Settings") else None
    out, used = nr._backup_voices(lines, st, None, None, None, notes)
    assert tried == ["bm_george"] and used.voice == "bm_george" and used.engine == "kokoro"
    assert any("bm_george" in n and n.startswith("VOICE BACKUP USED") for n in notes)


def test_backup_goes_to_am_michael_then_stops_when_all_fail(monkeypatch, tmp_path):
    script, tried = _backup_setup(monkeypatch, tmp_path, lambda v: "Nike fell 6.65%." if v == "am_michael" else "Rock fell 6.65%.")
    st = nr.Settings()
    out, used = nr._backup_voices(["Nike fell 6.65%."], st, None, None, None, [])
    assert tried == ["bm_george", "am_michael"] and used.voice == "am_michael"
    script, tried = _backup_setup(monkeypatch, tmp_path, lambda v: "Rock fell 6.65%.")
    with pytest.raises(SystemExit) as e:
        nr._backup_voices(["Nike fell 6.65%."], st, None, None, None, [])
    assert "no voice could make a clean take" in str(e.value)


def test_aiden_hook_is_more_enthusiastic_but_never_shouting():
    """Mitch, 2026-12-25: Aiden sounded bored; the hook gets the most energy, every line stays lively, nobody shouts."""
    import narrate_qwen3 as q3
    assert q3.instruct_for(0, "Nike fell 6.65%.") == q3.INSTRUCT_HOOK
    assert q3.instruct_for(1, "Why did it fall?") == q3.INSTRUCT_QUESTION
    assert q3.instruct_for(2, "It closed lower.") == q3.INSTRUCT
    for text in (q3.INSTRUCT, q3.INSTRUCT_HOOK):
        assert "never shouting" in text and "bored" not in text.replace("Never bored", "")
    assert "xcited" in q3.INSTRUCT_HOOK and "lively" in q3.INSTRUCT


def test_auto_engine_tries_chatterbox_default_first_then_aiden_and_says_so(monkeypatch, tmp_path):
    """Mitch, 2026-12-28: Chatterbox's own voice is #1; every voice moves down one; a fall-back is never silent."""
    import narrate_chatterbox as cbx
    import narrate_qwen3 as q3
    assert "default" in cbx.VOICES and (cbx.DEFAULT_VOICE_EXAGGERATION, cbx.DEFAULT_VOICE_CFG_WEIGHT) == (0.5, 0.5)
    assert cbx.make_reference("default", tmp_path, (None, None)) is None
    script = tmp_path / "s.json"
    script.write_text(json.dumps({"scenes": [{"voiceover": "Nike fell 6.65%."}]}))
    monkeypatch.setattr(nr, "PRIOR_VOICE_FAILURE", "")
    monkeypatch.setenv("SHORTS_NO_VOICE_BACKUP", "1")
    monkeypatch.setattr(nr, "ensure_models", lambda download: (None, None))
    seen = {}

    def aiden(lines, sr, voice):
        seen["voice"] = voice
        raise q3.VoiceCheckFailed("stop here")
    monkeypatch.setattr(q3, "synthesize", aiden)
    calls = []
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda args, **k: (calls.append(args), type("R", (), {"returncode": 3})())[1])
    monkeypatch.setenv("SHORTS_CHATTERBOX_PYTHON", __file__)
    with pytest.raises(SystemExit):
        nr.main([str(script), "--out", str(tmp_path / "out")])
    assert calls and calls[0][-4:] == ["--engine", "chatterbox", "--voice", "default"]
    assert seen["voice"] == "aiden" and "Chatterbox (#1) failed" in nr.PRIOR_VOICE_FAILURE
    # chatterbox not installed at all: Aiden, with the reason written down
    monkeypatch.setattr(nr, "PRIOR_VOICE_FAILURE", "")
    monkeypatch.delenv("SHORTS_CHATTERBOX_PYTHON")
    with pytest.raises(SystemExit):
        nr.main([str(script), "--out", str(tmp_path / "out")])
    assert "not installed" in nr.PRIOR_VOICE_FAILURE


def test_directed_delivery_directs_each_sentence_from_its_own_words():
    """Mitch, 2026-12-30: nike sample 2 (directed) beat the flat setup; each sentence is directed from its words."""
    import narrate
    hook = narrate.direct_piece("Nike fell 6.65% today.", True, False)
    plain = narrate.direct_piece("It is the sneaker brand everyone knows.", False, False)
    last = narrate.direct_piece("Rivals are winning.", False, True)
    q = narrate.direct_piece("Is this a dip?", False, False)
    assert hook["exag"] > plain["exag"] and hook["cfg"] < plain["cfg"]
    assert last["pitch"] <= -1.0 and last["pause"] > plain["pause"]  # the closing sentence drops and slows
    assert q["exag"] >= 0.65
    parts = narrate.split_clauses("Nike's finance chief told staff last week, and rivals are winning in every single market.")
    assert len(parts) == 2 and parts[0].endswith(",")
    assert narrate.split_clauses("Short, then done.") == ["Short, then done."]


def test_directed_delivery_can_be_switched_off(monkeypatch):
    import narrate
    assert narrate.directed_enabled()
    monkeypatch.setenv("SHORTS_NO_DIRECTED", "1")
    assert not narrate.directed_enabled()
