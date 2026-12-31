"""Chatterbox voice engine for narrate.py (Mitch picked it 2026-12-16 over Kokoro).

Chatterbox (Resemble AI, MIT license, free for commercial use, runs on a CPU runner at about 4-6x
slower than real time) speaks questions and exclamations with real feeling, so none of Kokoro's
pitch-bend post-processing is needed. It clones a short reference voice. Our references are made
with Kokoro (Apache 2.0) at run time, so no recording of a real person is used or committed.

A/B test (Mitch, 2026-12-16): two voices alternate by day, "af_heart" (warm female) and
"bm_george" (British male). narrate.py writes the voice into narration.json and publish.py copies
it into the job's packaging record, so `packaging_loop.py report` compares them once each has 5
videos. Never claim one is better before that.

Every sentence is checked after it is spoken (a transcript must match the script words and numbers,
no stray words, a "?" must rise, no shouting) and is spoken again with another seed when it fails.
If Chatterbox cannot run at all (missing packages, no model), narrate.py falls back to Kokoro.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

SAMPLE_RATE = 24000
VOICES = {"af_heart": "warm female", "bm_george": "British male",
          "af_heart_uk": "warm female, slightly British",
          "default": "Chatterbox's own built-in voice, no reference clip (the Shorts' #1 voice since Mitch, 2026-12-28)"}
# Reference voices made by blending Kokoro style vectors: name -> (base, accent, share of accent).
# "af_heart_uk" is sample 11 (Mitch picked it 2026-12-16): 70% af_heart + 30% bf_emma.
BLENDS = {"af_heart_uk": ("af_heart", "bf_emma", 0.3)}
# Mitch, 2026-12-20 (permanent): the main voice is the British male (bm_george). ElevenLabs George was his other
# main choice but its ELEVENLABS_API_KEY is not given to any workflow, so only bm_george works today: it is the one
# main voice. If ElevenLabs is wired and checked with a preview build, rotate the two evenly. Backups (af_heart, then
# af_heart_uk) are never picked by the day: only by an explicit --voice.
ROTATION = ["bm_george"]
BACKUP_VOICES = ["af_heart", "af_heart_uk"]
EXAGGERATION = 0.7   # sample 6 settings (Mitch: "6 is pretty great")
CFG_WEIGHT = 0.3
# The "default" voice (Mitch, 2026-12-28: liked in the bedtime shorts, now #1 here): Chatterbox's own voice without a
# reference clip, exaggeration 0.5 and cfg_weight 0.5 (the stock settings above sound different, so they are separate).
DEFAULT_VOICE_EXAGGERATION = 0.5
DEFAULT_VOICE_CFG_WEIGHT = 0.5
MAX_TRIES = 6
SEED_BASE = 100
MAX_PEAK_TO_MEAN = 2.2  # sample 6 measured ~1.5; the shouting Dia sample was far higher
RISE_SEMITONES = 0.5
REF_TEXT = ("Why did the stock only go up one percent? The company just announced its results, "
            "and the price barely moved. It closed at four hundred forty one dollars, "
            "up from four hundred thirty seven the day before.")
REF_VERSION = "v1"


def voice_for_day(day: date | None = None) -> str:
    """The A/B voice for a calendar day (UTC date of the run): the voices take turns day by day."""
    return ROTATION[(day or date.today()).toordinal() % len(ROTATION)]


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

_NUM = re.compile(r"\d[\d.,]*")
_SMALL = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
          "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12"}


def tokens(text: str) -> list[str]:
    """Lower-case words with units and punctuation dropped, numbers as plain digits:
    "$441,000" -> "441000", "1.2%" -> "1.2", "dollars" and "percent" are dropped."""
    t = text.lower().replace("$", " ").replace("%", " ")
    # how narrate.spoken() says a price or decimal ("34 dollars and 1 cent", "1 point oh 5") is how Whisper writes it
    # ("$34.01", "1.05"): compare them as one number
    t = re.sub(r"(\d+) dollars? and (\d+) cents?", lambda m: f"{m.group(1)}.{int(m.group(2)):02d}", t)
    t = re.sub(r"(\d+) point oh (\d)", r"\1.0\2", t)
    t = re.sub(r"(\d+) point (\d+)", r"\1.\2", t)
    t = re.sub(r"(?<=\d),(?=\d{3})", "", t)
    t = t.replace("'", "").replace("\u2019", "")  # "Nike's" stays one word
    t = re.sub(r"[^a-z0-9. ]", " ", t)
    t = re.sub(r"(?<![0-9])\.|\.(?![0-9])", " ", t)
    # Whisper writes small numbers as digits ("1%"), the script says "one percent": compare as digits
    return [_SMALL.get(w, w) for w in t.split() if w not in ("dollars", "dollar", "percent", "cents", "cent")]


def numbers(toks: list[str]) -> list[str]:
    return [w for w in toks if _NUM.fullmatch(w)]


# Capitalised words that are ordinary words, not names: a sentence that starts "Stock fell" must still fail when the voice says
# "Rock fell" (Mitch, 2026-12-20, Nike), so these are never forgiven.
_COMMON_CAPS = frozenset("""a an the this that these those it its he she they we you i my our your his her their there here
why how what when where who which did do does is are was were will would can could should may might has have had be been
and or but so if then than as at by for from in into of on over to up down under with without about after before
not no yes all any every each more most some one two three four five six seven eight nine ten first last next new old big
now today tonight tomorrow yesterday stock stocks share shares price prices market markets company companies shareholders
investors traders analysts rate rates money billion million thousand percent
because even whether nothing something anything everything headlines headline wall street while although though despite
meanwhile instead still just only maybe once twice since until ever never always often sometimes
monday tuesday wednesday thursday friday saturday sunday january february march april june july august september october
november december""".split())


def _name_tokens(expected: str) -> set[str]:
    """Tokens of the script's capitalised words that are not ordinary words: company, brand and person names, the words
    Whisper writes in many ways ("Freeport-McMoRan", "Snap", "OpenAI")."""
    out: set[str] = set()
    for w in re.findall(r"[A-Za-z][A-Za-z'\u2019\-]*", expected):
        if w[0].isupper() and w.lower().replace("'", "").replace("\u2019", "") not in _COMMON_CAPS:
            out.update(tokens(w))
    return out - set(_SMALL) - set(_SMALL.values())


def words_match(expected: str, heard: str) -> tuple[bool, str]:
    """True when the transcript has the script's words and numbers: every number identical (so
    "441" read as "4.41" or a stray "3" fails), few extra or missing words.
    A NAME is forgiven when Whisper spells it some other way (Mitch, 2026-12-31: "Freeport-McMoRan" heard as "McMorran",
    "Snap" as "Synops", failed every voice, so no video was made), and so is a word joined or split ("Open AI", "SnapSettle"):
    Whisper's guess at an unusual name says nothing about the audio. Every ordinary word and every number stays strict."""
    from difflib import SequenceMatcher
    a, b = tokens(expected), tokens(heard)
    if numbers(a) != numbers(b):
        return False, f"numbers differ: {numbers(a)} vs {numbers(b)}"
    names = _name_tokens(expected)
    sm = SequenceMatcher(None, a, b, autojunk=False)
    a2: list[str] = []
    b2: list[str] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        exp, got = a[i1:i2], b[j1:j2]
        if op == "replace" and not numbers(exp) and not numbers(got):
            joined = ("".join(exp), "".join(got))
            is_name = all(w in names for w in exp) and 1 <= len(got) <= len(exp) + 3 and \
                SequenceMatcher(None, joined[0], joined[1]).ratio() >= 0.3  # sounds a little alike: "Nike" is not "Rock"
            is_joined = min(len(joined[0]), len(joined[1])) >= 6 and \
                SequenceMatcher(None, joined[0], joined[1]).ratio() >= 0.8
            if is_name or is_joined:
                a2.append("\x00name")
                b2.append("\x00name")
                continue
        a2.extend(exp)
        b2.extend(got)
    a, b = a2, b2
    sm = SequenceMatcher(None, a, b, autojunk=False)
    stems = lambda ws: [w if _NUM.fullmatch(w) else re.sub(r"s$", "", w) for w in ws]  # noqa: E731
    ratio = SequenceMatcher(None, stems(a), stems(b), autojunk=False).ratio()
    if ratio < 0.85 or abs(len(a) - len(b)) > 2:
        return False, f"words differ ({ratio:.2f}): {heard!r}"
    # Word by word (Mitch, 2026-12-20, Nike: the voice said "rock fell", the script "stock fell": one wrong word in a
    # ten-word sentence still scores 0.9). A changed or missing word fails unless it is the same word in another
    # spelling (plural, possessive, a long name Whisper spells differently).
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        exp, got = a[i1:i2], b[j1:j2]
        if op == "replace" and len(exp) == len(got) and all(_same_word(x, y) for x, y in zip(exp, got)):
            continue
        if op == "insert":  # an extra small word the model added: harmless unless it is a number (checked above)
            continue
        return False, f"word differs: script {' '.join(exp) or '-'!r}, heard {' '.join(got) or '-'!r}"
    return True, "ok"


def _same_word(x: str, y: str) -> bool:
    """The same word spelled differently: a plural or possessive, or a long word with one letter off."""
    from difflib import SequenceMatcher
    if x == y or _NUM.fullmatch(x) or _NUM.fullmatch(y):
        return x == y
    stem = lambda w: re.sub(r"(?:'s|s)$", "", w)  # noqa: E731
    if stem(x) == stem(y):
        return True
    return min(len(x), len(y)) >= 7 and SequenceMatcher(None, x, y).ratio() >= 0.85


def question_rises(audio, sr: int = SAMPLE_RATE) -> bool:
    """The last eighth of the voiced sound sits at least RISE_SEMITONES above the rest."""
    import numpy as np
    import parselmouth
    f = parselmouth.Sound(np.asarray(audio, dtype=np.float64), sr).to_pitch(
        pitch_floor=70, pitch_ceiling=400).selected_array["frequency"]
    f = f[f > 0]
    if len(f) < 20:
        return False
    n = max(8, len(f) // 8)
    return bool(12 * np.log2(np.median(f[-n:]) / np.median(f[:-n])) > RISE_SEMITONES)


def peak_to_mean(audio, sr: int = SAMPLE_RATE) -> float:
    """Loudest half second over the average half second (no shouting when low)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float64)
    k = max(1, sr // 2)
    r = np.array([np.sqrt((a[i:i + k] ** 2).mean()) for i in range(0, max(len(a) - k, 1), k)] or [0.0])
    r = r[r > 1e-4]
    return float(r.max() / r.mean()) if len(r) else 1.0


def check_piece(text: str, audio, heard: str, sr: int = SAMPLE_RATE) -> tuple[bool, str]:
    ok, why = words_match(text, heard)
    if not ok:
        return False, why
    if text.rstrip().endswith("?") and not question_rises(audio, sr):
        return False, "the question does not rise"
    if peak_to_mean(audio, sr) > MAX_PEAK_TO_MEAN:
        return False, "too loud in places (shouting)"
    return True, "ok"


def check_edges(raw_audio, heard_words: list[dict], sr: int = SAMPLE_RATE) -> tuple[bool, str]:
    """Clipped-word gate on the model's own audio (Mitch, 2026-12-19): the sentence must not begin or end mid-sound,
    and Whisper's first word must start (and last word end) clear of the audio edges, so nothing was cut by the model."""
    import numpy as np
    n = len(raw_audio)
    if n == 0:
        return False, "empty audio"
    if heard_words:
        if heard_words[0]["start"] < 0.0 or heard_words[-1]["end"] > n / sr + 0.05:
            return False, "first or last word runs past the audio edge"
    lead, tail = edge_levels(raw_audio, sr)
    # the model sometimes ends on a hard stop: only the front is a hard failure on raw audio, the end is padded later
    if lead > EDGE_FLOOR_DB and (not heard_words or heard_words[0]["start"] < 0.03):
        return False, f"starts mid-sound ({lead:.0f} dB): the first word is clipped"
    return True, "ok"


_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _int_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" " + _int_words(n % 100) if n % 100 else "")
    return _int_words(n // 1000) + " thousand" + (" " + _int_words(n % 1000) if n % 1000 else "")


_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})?|\d{1,6})(?:\.(\d+))?(?![\d.,]?\d)")


def spell_numbers(text: str) -> str:
    """Text for the built-in voice only: digits as words ("155" -> "one hundred fifty-five", "12.78" -> "twelve point
    seven eight"). In its first test on a real story (job-0014, 2026-12-28) it read "155 dollars" as "55" in all six
    takes; words are read reliably. The Whisper check still compares the script's text, so a correct take passes."""
    def f(m):
        n = int(m.group(1).replace(",", ""))
        out = _int_words(n) if n < 1_000_000 else m.group(1)
        if m.group(2):
            out += " point " + " ".join(_ONES[int(d)] for d in m.group(2))
        return out
    return _NUMBER.sub(f, text)


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

def make_reference(voice: str, model_dir: Path, kokoro_files: tuple[Path, Path]) -> Path | None:
    """The reference clip for a voice, made once with Kokoro and cached next to the models.
    The "default" voice has none (Chatterbox's own voice)."""
    import soundfile as sf
    if voice == "default":
        return None
    out = model_dir / f"ref_{voice}_{REF_VERSION}.wav"
    if out.exists():
        return out
    from kokoro_onnx import Kokoro
    model_dir.mkdir(parents=True, exist_ok=True)
    k = Kokoro(str(kokoro_files[0]), str(kokoro_files[1]))
    lang = "en-gb" if voice.startswith("b") else "en-us"
    if voice in BLENDS:
        base, accent, share = BLENDS[voice]
        voice = (1 - share) * k.get_voice_style(base) + share * k.get_voice_style(accent)
    audio, sr = k.create(REF_TEXT, voice=voice, speed=1.1, lang=lang)
    sf.write(out, audio, sr)
    return out


class Engine:
    """Loads Chatterbox and Whisper once. Raises ImportError / OSError when unavailable."""

    def __init__(self, voice: str, reference: Path):
        import torch
        from chatterbox.tts import ChatterboxTTS
        from faster_whisper import WhisperModel
        torch.set_num_threads(max(1, torch.get_num_threads()))
        self.torch = torch
        self.model = ChatterboxTTS.from_pretrained(device="cpu")
        if self.model.sr != SAMPLE_RATE:
            raise RuntimeError(f"Chatterbox sample rate {self.model.sr}, expected {SAMPLE_RATE}")
        self.whisper = WhisperModel("base.en", device="cpu", compute_type="int8")
        self.voice, self.reference = voice, (str(reference) if reference else None)
        self.params = None  # (exaggeration, cfg_weight) for voice "default"; tools/voice_directed_sample.py sets it per sentence

    def transcribe(self, audio) -> tuple[str, list[dict]]:
        import numpy as np
        from scipy.signal import resample_poly
        # faster-whisper reads arrays as 16 kHz; ours is 24 kHz (fed raw it hears "441" as "031")
        a16 = resample_poly(np.asarray(audio, dtype=np.float32), 2, 3).astype(np.float32)
        segs, _ = self.whisper.transcribe(a16, word_timestamps=True)
        heard, words = [], []
        for s in segs:
            heard.append(s.text.strip())
            words += [{"word": w.word.strip(), "start": w.start, "end": w.end} for w in (s.words or [])]
        return " ".join(heard), words

    def say(self, text: str, seed: int):
        import numpy as np
        self.torch.manual_seed(seed)
        if self.voice == "default":  # numbers as words (spell_numbers); the check still compares the script's text
            exag, cfg = self.params or (DEFAULT_VOICE_EXAGGERATION, DEFAULT_VOICE_CFG_WEIGHT)
            w = self.model.generate(spell_numbers(text), exaggeration=exag, cfg_weight=cfg)
        else:
            w = self.model.generate(text, audio_prompt_path=self.reference,
                                    exaggeration=EXAGGERATION, cfg_weight=CFG_WEIGHT)
        return w.squeeze(0).numpy().astype(np.float32)

    def speak_checked(self, text: str, tries: int = MAX_TRIES, first_seed: int = SEED_BASE) -> dict:
        """Speak one sentence until it passes check_piece (or tries run out: best last try is kept
        and marked unverified, so the run still finishes and the reviewer sees the warning)."""
        last = None
        for t in range(tries):
            audio = self.say(text, first_seed + t)
            heard, words = self.transcribe(audio)
            ok, why = check_piece(text, audio, heard)
            if ok:
                ok, why = check_edges(audio, words)
            last = {"audio": audio, "heard_words": words, "ok": ok, "why": why, "tries": t + 1}
            if ok:
                break
        return last


def pitch_shift(audio, semitones: float, sr: int = SAMPLE_RATE):
    """Lower or raise a sentence by some semitones, keeping its length (ffmpeg asetrate + atempo). Mitch, 2026-12-30."""
    import subprocess, tempfile
    import numpy as np
    import soundfile as sf
    if not semitones:
        return audio
    f = 2 ** (semitones / 12)
    with tempfile.TemporaryDirectory() as d:
        a, b = f"{d}/in.wav", f"{d}/out.wav"
        sf.write(a, audio, sr)
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a, "-af",
                            f"asetrate={int(sr * f)},aresample={sr},atempo={1 / f:.5f}", b])
        if r.returncode != 0:
            return audio
        return sf.read(b, dtype="float32")[0].astype(np.float32)


# Grace around every spoken sentence (Mitch, 2026-12-19, permanent: "still" lost its s near 0:20). The old trim cut at
# -45 dB below the loudest vowel and kept 30 ms, which shaved soft starts (s, f, th, h) and soft endings off a sentence.
TRIM_FLOOR_DB = -60.0   # only silence this far below the loudest 10 ms is cut
KEEP_FRONT = 0.10       # seconds of lead kept before the first sound
KEEP_TAIL = 0.14        # seconds of release kept after the last sound
WORD_GRACE = 0.08       # never cut inside this distance of Whisper's first/last word edge
EDGE_FLOOR_DB = -30.0   # a finished sentence's first/last 10 ms must be this far below its peak, else it is clipped
TRIM_FADE = 0.012


def edge_levels(audio, sr: int = SAMPLE_RATE, ms: float = 10.0) -> tuple[float, float]:
    """(first, last) `ms` of the audio in dB below its loudest 10 ms (0 = as loud as the peak)."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float64)
    if len(a) < 4:
        return -120.0, -120.0
    n = max(1, int(sr * ms / 1000))
    k = min(n, len(a))
    peak = max(float(np.sqrt((a[i:i + k] ** 2).mean())) for i in range(0, max(len(a) - k, 1), k)) or 1.0
    db = lambda seg: 20 * np.log10(max(float(np.sqrt((seg ** 2).mean())), 1e-9) / peak)  # noqa: E731
    return db(a[:k]), db(a[-k:])


def edge_clipped(audio, sr: int = SAMPLE_RATE) -> str | None:
    """Why this sentence starts or ends mid-sound, or None. A clean sentence starts and ends in near silence."""
    first, last = edge_levels(audio, sr)
    if first > EDGE_FLOOR_DB:
        return f"starts mid-sound ({first:.0f} dB at its first 10 ms): the first word is clipped"
    if last > EDGE_FLOOR_DB:
        return f"ends mid-sound ({last:.0f} dB at its last 10 ms): the last word is clipped"
    return None


def trim(audio, sr: int = SAMPLE_RATE, floor_db: float = TRIM_FLOOR_DB, keep: float | None = None,
         first_start: float | None = None, last_end: float | None = None):
    """Cut silence at both ends but keep grace (KEEP_FRONT / KEEP_TAIL) so no soft consonant is shaved, never cutting
    inside WORD_GRACE of Whisper's first word start (`first_start`) or last word end (`last_end`, seconds on the
    untrimmed audio). Fades the edges 12 ms. Returns (audio, seconds cut from the front)."""
    import numpy as np
    from scipy.ndimage import uniform_filter1d
    a = np.asarray(audio, dtype=np.float32)
    if not len(a):
        return a, 0.0
    lv = np.sqrt(np.maximum(uniform_filter1d(a.astype(np.float64) ** 2, size=max(1, int(0.01 * sr))), 0))
    loud = np.nonzero(lv > lv.max() * 10 ** (floor_db / 20))[0]
    if not len(loud):
        return a, 0.0
    front, tail = (keep, keep) if keep is not None else (KEEP_FRONT, KEEP_TAIL)
    s = loud[0] - front * sr
    e = loud[-1] + tail * sr
    if first_start is not None:
        s = min(s, (first_start - WORD_GRACE) * sr)
    if last_end is not None:
        e = max(e, (last_end + WORD_GRACE) * sr)
    s, e = max(0, int(s)), min(len(a), int(e))
    out = a[s:e].copy()
    n = min(int(TRIM_FADE * sr), len(out) // 2)
    if n:
        out[:n] *= np.linspace(0, 1, n, dtype=np.float32)
        out[-n:] *= np.linspace(1, 0, n, dtype=np.float32)
    return out, s / sr


# ---------------------------------------------------------------------------
# One steady pace (Mitch, 2026-12-28, permanent: "At the beginning, speaker is so fast, and then it gets slow. It needs
# to be consistent."). Chatterbox picks its own speed for every sentence: on job-0013 (Novo Nordisk) the first two
# sentences ran at 6.8 and 6.3 syllables a second and the rest at 4.4-5.3, about 40 percent apart. Each sentence's
# speaking rate is measured (syllables over voiced seconds, pauses inside it left out), a sentence far off the video's
# own pace is spoken again, and every sentence is then time-stretched (pitch kept) onto that pace.
PACE_MIN_SYLLABLES = 6      # shorter sentences are too short to measure; they keep the video's average stretch
PACE_TOLERANCE = 0.03       # within 3 percent is left untouched
PACE_REROLL = 0.15          # 15 percent or more off the pace: spoken again first (up to PACE_REROLLS more takes)
PACE_REROLLS = 2
PACE_STRETCH = (0.72, 1.30)  # the most a sentence is slowed down / sped up
PACE_WARN = 0.08            # after the fix, a measured sentence more than 8 percent off the pace is written down
PACE_SILENCE_DB = 35.0      # 10 ms frames this far under the sentence's loudest are silence...
PACE_SILENCE_S = 0.12       # ...when they last this long (a pause, not a stop consonant)


def syllables(text: str) -> int:
    """Rough spoken syllables of a sentence, numbers read as words (good enough to compare sentences)."""
    total = 0
    for w in re.findall(r"[a-z]+", spell_numbers(text).lower().replace("%", " percent")):
        n = len(re.findall(r"[aeiouy]+", w))
        if w.endswith("e") and not w.endswith(("le", "ee")) and n > 1:
            n -= 1
        total += max(1, n)
    return total


def speech_seconds(audio, sr: int = SAMPLE_RATE) -> float:
    """Seconds of the audio that are speech: pauses of PACE_SILENCE_S or longer are left out."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float64)
    f = max(1, int(sr * 0.01))
    n = len(a) // f
    if not n:
        return 0.0
    db = 20 * np.log10(np.sqrt((a[:n * f].reshape(n, f) ** 2).mean(1)) + 1e-9)
    quiet = db < db.max() - PACE_SILENCE_DB
    loud = np.nonzero(~quiet)[0]
    if not len(loud):
        return 0.0
    quiet = quiet[loud[0]:loud[-1] + 1]  # the kept lead-in and release (trim's grace) are not speech either
    n = len(quiet)
    silent, run = 0, 0
    for q in list(quiet) + [False]:
        if q:
            run += 1
        else:
            if run * 0.01 >= PACE_SILENCE_S:
                silent += run
            run = 0
    return (n - silent) * 0.01


def speech_rate(text: str, audio, sr: int = SAMPLE_RATE) -> float | None:
    """Syllables per voiced second, or None when the sentence is too short to measure."""
    syl, secs = syllables(text), speech_seconds(audio, sr)
    if syl < PACE_MIN_SYLLABLES or secs <= 0.2:
        return None
    return syl / secs


def pace_target(rates) -> float | None:
    """The video's own pace: the median of its measured sentences."""
    import numpy as np
    r = [x for x in rates if x]
    return float(np.median(r)) if r else None


def pace_factor(rate: float | None, target: float | None, fallback: float = 1.0) -> float:
    """atempo factor that brings `rate` to `target` (above 1 = faster), clamped to PACE_STRETCH."""
    if not rate or not target:
        return fallback
    f = target / rate
    if abs(f - 1) <= PACE_TOLERANCE:
        return 1.0
    return min(max(f, PACE_STRETCH[0]), PACE_STRETCH[1])


def stretch(audio, factor: float, sr: int = SAMPLE_RATE):
    """Time-stretch with the pitch kept (ffmpeg atempo, as for Aiden). factor > 1 is faster."""
    import subprocess
    import numpy as np
    a = np.asarray(audio, dtype=np.float32)
    if abs(factor - 1) < 1e-3 or not len(a):
        return a
    out = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", "pipe:0",
                          "-af", f"atempo={factor:.4f}", "-f", "f32le", "-ar", str(sr), "-ac", "1", "pipe:1"],
                         input=a.tobytes(), capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


def piece_word_times(words: list[str], heard_words: list[dict], trimmed_from: float, length: float,
                     offset: float, estimate) -> list[dict]:
    """Word times of one sentence. Whisper's when it found exactly the script's words,
    else spread by spoken length over the sentence (estimate). `offset` is the sentence start."""
    if len(heard_words) == len(words):
        out, last = [], 0.0
        for w, h in zip(words, heard_words):
            s = max(h["start"] - trimmed_from, last)
            e = max(min(h["end"] - trimmed_from, length), s)
            last = e
            out.append({"word": w, "start": round(offset + s, 3), "end": round(offset + e, 3)})
        return out
    return estimate(" ".join(words), offset, offset + length)
