"""Qwen3-TTS voice engine for narrate.py: the channel's MAIN voice, Aiden (Mitch, 2026-12-20, "lock it in": George best
but paid, Aiden second best and free; he wants "a good voice we could always use for free ... real and human ... never
choppy"). The default of narrate.py; never a fallback for another engine, and no other engine falls back to it. Apache-2.0 code and weights (https://github.com/QwenLM/Qwen3-TTS), runs on GitHub's free CPU runner
(about 20-40 s a line). Voices are Qwen's built-in speakers (not clones of anyone).

Never choppy: every line is made whole in one pass (no splicing inside a sentence), only silence beyond a grace is trimmed
(narrate_chatterbox.trim keeps 0.10 s before the first sound and 0.14 s after the last and never cuts within 0.08 s of
Whisper's first/last word), and a line is spoken again (new seed, up to MAX_TRIES) when Whisper hears a different, missing
OR extra word ("Heh" in the test), or its first or last 10 ms is not near silence. A line still wrong stops the step.
"""
from __future__ import annotations

import re

MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice"
VOICES = {"aiden": "Qwen3-TTS Aiden (built-in speaker, free, Apache-2.0)",
          "ryan": "Qwen3-TTS Ryan (built-in speaker, free, Apache-2.0)"}
# Mitch, 2026-12-25 (Nike preview): Aiden sounded a bit bored. Slightly more enthusiastic and expressive, most of all in the
# hook, as a permanent setting for every workflow. Enthusiasm yes, screaming no (Mitch, 2026-12-16): never shouting.
INSTRUCT = ("Confident, warm male narrator for a short news video. Natural, conversational and upbeat, with lively "
            "expression and a little smile in the voice, clear words. Never bored or flat, never shouting.")
INSTRUCT_HOOK = ("Excited, energetic male narrator opening a short news video with a surprising fact. Punchy and engaged, "
                 "strong lively emphasis on the key number and company, a hint of urgency and curiosity. Enthusiastic but "
                 "controlled, never shouting, clear words.")
INSTRUCT_QUESTION = INSTRUCT + " This line is a question: curious, rising tone."


def instruct_for(i: int, say: str) -> str:
    """The delivery note for line i: the first line (the hook) is the most enthusiastic, questions rise, the rest stay lively."""
    if i == 0:
        return INSTRUCT_HOOK
    return INSTRUCT_QUESTION if say.rstrip().endswith("?") else INSTRUCT
SPEED = 1.08        # same as George's line speed; the editor's final_speed then speeds the whole video once
SCENE_PAUSE = 0.2
MAX_TRIES = 4


class VoiceCheckFailed(RuntimeError):
    pass


_DEC = re.compile(r"(?<![\d.,])(\d{1,3})\.(\d+)(?![\d.])")
_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen " \
        "eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _int_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    return _ONES[n // 100] + " hundred" + (" " + _int_words(n % 100) if n % 100 else "")


def read_decimals(s: str) -> str:
    """Text for the voice only: '12.78' -> 'twelve point seven eight'. Qwen3 read the bare decimal as 'twelve
    seventy-eight' in the first test (a wrong number never ships; Mitch's rule: numbers read like a person says them).
    The Whisper check still compares the script's own text, so '12.78' heard as '12.78' passes."""
    return _DEC.sub(lambda m: f"{_int_words(int(m.group(1)))} point {' '.join(_ONES[int(d)] for d in m.group(2))}", s)


def _tok(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", s.lower().replace("%", " percent"))


def check_words(say: str, heard: str) -> tuple[bool, str]:
    """Whisper must hear the script's words: none changed or missing (numbers identical) and, stricter than the George
    check, no extra word either (Qwen3 Ryan once added "Heh"); one extra token is allowed only where a number can be
    split differently."""
    import narrate_chatterbox as cb
    a, b = say, heard
    ok, why = cb.words_match(a, b)
    if ok and len(_tok(b)) > len(_tok(a)) + (1 if re.search(r"\d", say) else 0):
        return False, f"extra words: {heard!r}"
    return ok, why


def synthesize(spoken_lines: list[str], sample_rate: int, voice: str = "aiden") -> list[tuple]:
    """[(audio float32 at sample_rate, words, word times relative to the line, info)] per line, like narrate_elevenlabs."""
    import subprocess
    import tempfile
    from pathlib import Path

    import numpy as np
    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel
    from faster_whisper import WhisperModel
    import narrate_chatterbox as cb

    model = Qwen3TTSModel.from_pretrained(MODEL, device_map="cpu", dtype=torch.float32)
    wm = WhisperModel("base.en", device="cpu", compute_type="int8")
    speaker = voice.capitalize()
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, say in enumerate(spoken_lines):
            why, words_t = "not tried", None
            for attempt in range(MAX_TRIES):
                torch.manual_seed(1234 + 97 * attempt + i)
                wavs, sr = model.generate_custom_voice(text=read_decimals(say), language="English", speaker=speaker, instruct=instruct_for(i, say))
                raw, wav = Path(tmp) / f"{i}r.wav", Path(tmp) / f"{i}.wav"
                sf.write(raw, np.asarray(wavs[0], dtype=np.float32), sr)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(raw), "-af", f"atempo={SPEED}",
                                "-ar", str(sample_rate), "-ac", "1", str(wav)], check=True)
                x, _ = sf.read(wav, dtype="float32")
                segs, _ = wm.transcribe(str(wav), word_timestamps=True, language="en")
                ww = [w for s in segs for w in (s.words or [])]
                heard = "".join(w.word for w in ww).strip()  # words carry their own spaces: "12." + "78" stays "12.78"
                ok, why = check_words(say, heard)
                if ok and ww:
                    x, cut = cb.trim(x, sample_rate, first_start=ww[0].start, last_end=ww[-1].end)
                    clipped = cb.edge_clipped(x, sample_rate)
                    if clipped:
                        ok, why = False, clipped
                    words_t = [(w.start - cut, w.end - cut) for w in ww]
                if ok:
                    break
            else:
                raise VoiceCheckFailed(f"Qwen3 {voice} still wrong after {MAX_TRIES} tries: {say!r}: {why} (last take heard: {heard!r})")
            want, dur = say.split(), len(x) / sample_rate
            if words_t and len(words_t) == len(want):
                times = [{"word": w, "start": round(max(0, s), 3), "end": round(min(dur, e), 3)} for w, (s, e) in zip(want, words_t)]
            else:  # Whisper split numbers differently: spread over the spoken span by word length
                s0 = max(0.0, words_t[0][0]) if words_t else 0.0
                e0 = min(dur, words_t[-1][1]) if words_t else dur
                wt = [max(1, len(w)) for w in want]; tot, acc, times = sum(wt), 0, []
                for w, k in zip(want, wt):
                    a = s0 + (e0 - s0) * acc / tot; acc += k
                    times.append({"word": w, "start": round(a, 3), "end": round(s0 + (e0 - s0) * acc / tot - 0.02, 3)})
            out.append((np.asarray(x, dtype=np.float32), want, times, {"model": MODEL, "tries": attempt + 1, "unverified": []}))
            print(f"  line {i + 1}: {dur:.2f}s, {attempt + 1} tries", flush=True)
    return out
