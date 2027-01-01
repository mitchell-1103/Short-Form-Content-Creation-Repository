"""Gemini voice #1 (Mitch, 2026-12-30): cutting the one long take into lines, dropping the end-of-audio burst, failing loudly."""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import narrate  # noqa: E402
import narrate_gemini as gm  # noqa: E402

SR = gm.SAMPLE_RATE


def tone(sec, amp=0.3):
    t = np.arange(int(sec * SR)) / SR
    return (amp * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def silence(sec):
    return np.zeros(int(sec * SR), dtype=np.float32)


def take_with_burst():
    """notes read aloud (2 s), line 1 (2 s), gap, line 2 (2 s), 0.2 s silence, then a loud 0.3 s burst (peak 1.0)."""
    burst = np.clip(np.random.default_rng(1).normal(0, 0.8, int(0.3 * SR)), -1, 1).astype(np.float32)
    burst[0] = 1.0
    audio = np.concatenate([tone(2), silence(0.8), tone(2), silence(0.8), tone(2), silence(0.2), burst])
    heard = [{"word": "Read", "start": 0.1, "end": 0.5}, {"word": "this", "start": 0.6, "end": 1.0},
             {"word": "Stock", "start": 2.9, "end": 3.4}, {"word": "fell", "start": 3.5, "end": 3.9}, {"word": "hard.", "start": 4.0, "end": 4.6},
             {"word": "Then", "start": 5.5, "end": 5.9}, {"word": "it", "start": 6.0, "end": 6.2}, {"word": "recovered.", "start": 6.3, "end": 7.0}]
    return audio, heard


def test_the_burst_after_the_last_word_and_the_read_aloud_notes_are_cut_off():
    raw, heard = take_with_burst()
    out = gm.cut_lines(["Stock fell hard.", "Then it recovered."], raw, heard, narrate.estimate_word_times, lambda t: t)
    assert len(out) == 2
    last = out[1][0]
    assert float(np.abs(last).max()) < 0.6  # the burst (peak 1.0) is gone
    assert len(last) / SR < 1.7 + 0.5       # the line ends shortly after its last word
    assert len(out[0][0]) / SR < 2.6        # the first line does not start with the read-aloud notes
    assert out[1][3].get("cut_off_burst")   # and it was reported
    assert abs(out[0][2][0]["start"] - 0.12) < 0.1  # word times are relative to the cut line


def test_a_line_the_voice_did_not_say_fails_the_take():
    raw, heard = take_with_burst()
    with pytest.raises(gm.GeminiFailed):
        gm.cut_lines(["Stock fell hard.", "Then it recovered.", "A third line nobody said."], raw, heard,
                     narrate.estimate_word_times, lambda t: t)


def test_a_wrong_number_fails_the_take():
    raw, heard = take_with_burst()
    heard[3] = {"word": "6", "start": 3.5, "end": 3.9}
    with pytest.raises(gm.GeminiFailed):
        gm.cut_lines(["Stock fell 7 hard.", "Then it recovered."], raw, heard, narrate.estimate_word_times, lambda t: t)


def test_a_loud_tail_inside_a_line_is_caught():
    a = np.concatenate([tone(2, 0.2), tone(0.3, 0.9)])
    assert gm.finished_tail_ok(a)
    assert gm.finished_tail_ok(np.concatenate([tone(2, 0.2), silence(0.2)])) is None


def test_no_key_or_a_quota_error_raises_geminifailed(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with pytest.raises(gm.GeminiFailed, match="not set"):
        gm.synthesize(["Hello there."], lambda t: t, narrate.estimate_word_times)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gm, "pick_models", lambda k: ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"])

    def quota(model, prompt, key):
        raise gm.GeminiFailed("Gemini quota or rate limit reached (HTTP 429)")
    monkeypatch.setattr(gm, "request_audio", quota)
    with pytest.raises(gm.GeminiFailed, match="429"):
        gm.synthesize(["Hello there."], lambda t: t, narrate.estimate_word_times, transcribe=lambda a: ("", []))


def test_a_bad_take_is_requested_again_at_most_three_times(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gm, "pick_models", lambda k: ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"])
    calls = []
    raw, heard = take_with_burst()
    monkeypatch.setattr(gm, "request_audio", lambda m, p, k: calls.append(p) or raw)
    with pytest.raises(gm.GeminiFailed, match="3 requests"):
        gm.synthesize(["Something else entirely.", "Not said."], lambda t: t, narrate.estimate_word_times, transcribe=lambda a: ("", heard))
    assert len(calls) == gm.MAX_REQUESTS
    assert "DIRECTOR" in calls[0] and "DIRECTOR" not in calls[1]  # the second request words the direction differently


def test_good_take_passes_on_the_first_request(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gm, "pick_models", lambda k: ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"])
    raw, heard = take_with_burst()
    n = []
    monkeypatch.setattr(gm, "request_audio", lambda m, p, k: n.append(1) or raw)
    out = gm.synthesize(["Stock fell hard.", "Then it recovered."], lambda t: t, narrate.estimate_word_times, transcribe=lambda a: ("", heard))
    assert len(n) == 1 and out[0][3]["model"] == "gemini-3.8-flash-tts" and out[0][3]["requests"] == 1


def test_newest_prefers_the_highest_flash_tts_and_skips_lite():
    assert gm.newest(["gemini-2.5-flash-preview-tts", "gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview",
                      "gemini-3.9-flash-lite-tts"]) == "gemini-3.8-flash-tts"


def test_a_short_rate_limit_waits_once_then_asks_again(monkeypatch):
    import io
    import json
    import urllib.error
    body = json.dumps({"error": {"message": "slow down", "details": [{"retryDelay": "12s", "violations": [{"quotaId": "PerMinute"}]}]}}).encode()
    calls, slept = [], []

    def fake(url, b, key):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 429, "x", {}, io.BytesIO(body))
        import base64
        pcm = (np.zeros(SR * 2, dtype=np.int16)).tobytes()
        return {"candidates": [{"content": {"parts": [{"inlineData": {"data": base64.b64encode(pcm).decode()}}]}}]}
    monkeypatch.setattr(gm, "_call", fake)
    monkeypatch.setattr(gm.time, "sleep", lambda s: slept.append(s))
    assert len(gm.request_audio("m", "p", "k")) == SR * 2
    assert slept == [13.0] and len(calls) == 2


def test_a_daily_limit_does_not_wait(monkeypatch):
    import io
    import json
    import urllib.error
    body = json.dumps({"error": {"message": "quota", "details": [{"retryDelay": "40000s"}]}}).encode()
    monkeypatch.setattr(gm, "_call", lambda u, b, k: (_ for _ in ()).throw(urllib.error.HTTPError(u, 429, "x", {}, io.BytesIO(body))))
    monkeypatch.setattr(gm.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("must not wait")))
    with pytest.raises(gm.GeminiFailed, match="429"):
        gm.request_audio("m", "p", "k")


def test_a_used_up_daily_limit_moves_to_the_next_model_and_says_so(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gm, "pick_models", lambda k: ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"])
    raw, heard = take_with_burst()
    used = []

    def req(model, prompt, key):
        used.append(model)
        if model.startswith("gemini-3.8"):
            e = gm.GeminiFailed("429 GenerateRequestsPerDayPerProjectPerModel-FreeTier")
            e.daily = True
            raise e
        return raw
    monkeypatch.setattr(gm, "request_audio", req)
    out = gm.synthesize(["Stock fell hard.", "Then it recovered."], lambda t: t, narrate.estimate_word_times, transcribe=lambda a: ("", heard))
    assert used == ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"]
    assert out[0][3]["model"] == "gemini-3.1-flash-tts-preview" and "used up" in out[0][3]["fallback_model"]


def test_when_every_model_is_used_up_the_old_order_takes_over(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(gm, "pick_models", lambda k: ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"])

    def req(model, prompt, key):
        e = gm.GeminiFailed(f"429 {model} PerDay")
        e.daily = True
        raise e
    monkeypatch.setattr(gm, "request_audio", req)
    with pytest.raises(gm.GeminiFailed, match="3.1"):
        gm.synthesize(["Hi there."], lambda t: t, narrate.estimate_word_times, transcribe=lambda a: ("", []))


def test_numbers_whisper_splits_stay_whole_and_stay_with_their_line():
    assert gm.join_words(["Stock", "fell", "6", ".65%."]) == "Stock fell 6.65%."
    assert gm.join_words(["from", "$34", ".01", "to", "$31", ".75."]) == "from $34.01 to $31.75."
    raw = np.concatenate([silence(0.3), tone(3), silence(0.5), tone(2), silence(0.2)])
    heard = [{"word": "Stock", "start": 0.4, "end": 0.9}, {"word": "fell", "start": 1.0, "end": 1.3}, {"word": "6", "start": 1.4, "end": 1.8},
             {"word": ".65%.", "start": 1.8, "end": 2.7}, {"word": "Then", "start": 3.9, "end": 4.3}, {"word": "recovered.", "start": 4.4, "end": 5.3}]
    out = gm.cut_lines(["Stock fell 6.65 percent.", "Then recovered."], raw, heard, narrate.estimate_word_times, lambda t: t)
    assert len(out) == 2


def test_the_cut_between_lines_is_the_quietest_point_not_the_middle():
    raw = np.concatenate([tone(1), silence(0.1), tone(1)])
    t = gm.quiet_point(raw, 0.9, 1.3)
    assert 1.0 <= t <= 1.1


def test_two_lines_spoken_with_no_gap_are_cut_without_a_clipped_start_error():
    raw = np.concatenate([silence(0.3), tone(4), silence(0.3)])
    heard = [{"word": "Stock", "start": 0.4, "end": 1.0}, {"word": "fell.", "start": 1.1, "end": 2.0},
             {"word": "Then", "start": 2.05, "end": 2.5}, {"word": "recovered.", "start": 2.6, "end": 4.2}]
    out = gm.cut_lines(["Stock fell.", "Then recovered."], raw, heard, narrate.estimate_word_times, lambda t: t)
    assert len(out) == 2


def test_burst_onset_finds_the_full_scale_end_burst_and_ignores_speech():
    import numpy as np
    import narrate_gemini as gm
    a = np.zeros(gm.SAMPLE_RATE * 4, dtype=np.float32)
    a[gm.SAMPLE_RATE:gm.SAMPLE_RATE * 2] = 0.8 * np.sin(np.linspace(0, 400, gm.SAMPLE_RATE))  # loud speech, never full scale
    a[int(3.5 * gm.SAMPLE_RATE):] = 1.0  # the end-of-audio burst
    assert abs(gm.burst_onset(a, 0.5) - 3.5) < 0.001
    assert gm.burst_onset(a[:int(3.4 * gm.SAMPLE_RATE)], 0.5) is None


def test_whisper_model_for_the_word_check_is_small():
    import narrate_gemini as gm
    assert gm.WHISPER_MODEL == "small.en"
