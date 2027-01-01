"""Voice #1 (Mitch, 2026-12-30): Gemini text-to-speech, newest Flash TTS model the key can see (gemini-3.8-flash-tts when listed),
prebuilt voice Charon. Free tier; key = the repository secret GEMINI_API_KEY (never printed, never in a URL).

One request speaks the whole script (so the delivery flows like one narrator, and a video costs 1 request, at most MAX_REQUESTS
with re-rolls). The audio is then cut into the script's lines with Whisper's word times:
  * everything before the first script word and after the last one is dropped: Gemini sometimes reads the director's notes aloud
    first, and always ends its audio with a loud burst (a "sandpaper" scrape, peak 1.0, 0.2 s after the last word; Mitch,
    2026-12-30), which is cut off together with the silence around it;
  * every line must contain the script's words and numbers (narrate_chatterbox.words_match), no clipping, no loud tail
    (`noisy_tail`), no clipped first or last sound, else the whole script is requested again (up to MAX_REQUESTS);
  * a quota limit (429), an outage, a rejected key or a failed check raises GeminiFailed, and narrate.py moves on to the next
    voice in Mitch's order (Chatterbox directed, Aiden, bm_george, am_michael) and writes "VOICE BACKUP USED" into narration.json.
Returns the same shape as the other engines: [(audio, words, word times, info)] per line at 24 kHz."""
from __future__ import annotations

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

SAMPLE_RATE = 24000
API = "https://generativelanguage.googleapis.com/v1beta"
VOICE = "Charon"
# small.en hears names and short words right where base.en wrote "teen" as "team", "Will" as "well", "Wednesday" as "when state"
# (Mitch, 2027-01-01: two takes thrown away for Whisper's mistakes, and a request is all the free tier gives); 7 s for a 40 s take.
WHISPER_MODEL = "small.en"
MAX_REQUESTS = 3          # per video, re-rolls included (the free tier's daily request limit is small and not published)
LEAD_KEEP = 0.12          # s of lead kept before a line's first word
TAIL_KEEP = 0.16          # s kept after a line's last word (the end-of-audio burst starts about 0.2 s later)
FADE_IN, FADE_OUT = 0.012, 0.09
TAIL_LOUD_DB = 4.0        # a line's last 100 ms may not be louder than its median speech by this much
CLIP_PEAK = 0.985
TIGHT_GAP = 0.10          # s between two lines' words under which the cut is inside continuous speech
TIGHT_FADE = 0.03
BURST_GUARD = 0.02        # s kept clear before the end burst
MAX_WAIT_S = 60           # a 429 that names a wait this short is a per-minute limit: wait once, ask again

STYLES = {
    "stocks": ("a confident, natural social-media news narrator talking to friends: punchy and energetic on the first sentence, "
               "a touch slower and weightier on the key number, quick and clear on the rest, a fast but human pace",
               "Warm, confident, quick. Weight on the key number. Natural pauses at commas and full stops."),
    "horror": ("a hushed, tense storyteller: slow, low and close to the microphone, long pauses after short sentences, "
               "quieter and more frightened toward the end, the very last line barely above a whisper",
               "Hushed, slow, close to the microphone. Long pauses. Getting quieter and more afraid."),
}


class GeminiFailed(RuntimeError):
    """The Gemini voice could not make a clean take (no key, quota, outage, rejected key, failed check).
    `daily` is True for the free tier's per-day, per-model request limit: another model has its own allowance."""
    daily = False


def _call(url: str, body: dict | None, key: str):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=240) as r:
        return json.load(r)


def newest(tts: list[str]) -> str | None:
    """The newest full Flash TTS model (3.8 if listed, then 3.1, then 2.5); Lite and Pro come last."""
    def key(n):
        v = tuple(int(x) for x in re.findall(r"\d+", n.split("tts")[0])[:3])
        return ("flash" in n and "lite" not in n, v)
    return max(tts, key=key) if tts else None


def pick_models(key: str) -> list[str]:
    """Full Flash TTS models the key can see, newest first (3.8, then 3.1, ...). The free tier's daily request limit is per
    model, so when the newest is used up the next one still has its own allowance (the answer says which model was used)."""
    forced = os.environ.get("GEMINI_TTS_MODEL")
    if forced:
        return [forced]
    try:
        names = [m["name"].split("/")[-1] for m in _call(f"{API}/models?pageSize=200", None, key).get("models", [])]
    except urllib.error.HTTPError as e:
        raise GeminiFailed(f"Gemini model list refused (HTTP {e.code}): {_why(e)}")
    except OSError as e:
        raise GeminiFailed(f"Gemini unreachable ({type(e).__name__})")
    tts = [n for n in names if "tts" in n and "flash" in n and "lite" not in n]
    if not tts:
        m = newest([n for n in names if "tts" in n])
        if not m:
            raise GeminiFailed("no Gemini TTS model is listed for this key")
        return [m]
    return sorted(tts, key=lambda n: tuple(int(x) for x in re.findall(r"\d+", n.split("tts")[0])[:3]), reverse=True)[:2]


def pick_model(key: str) -> str:
    return pick_models(key)[0]


def _why(e: urllib.error.HTTPError) -> str:
    """Google's own words for a refusal, with the quota name and retry delay when it says them (no key is ever in it)."""
    return _parse(e)[0]


def _parse(e: urllib.error.HTTPError) -> tuple[str, float | None]:
    """(text, retry delay in seconds when Google names one)."""
    try:
        err = json.load(e).get("error", {})
    except Exception:
        return "", None
    delay = None
    extra = []
    for d in err.get("details", []):
        for v in d.get("violations", []) or []:
            extra.append(f"{v.get('quotaMetric', '')} {v.get('quotaId', '')} {v.get('quotaDimensions', '')}".strip())
        if d.get("retryDelay"):
            extra.append(f"retry in {d['retryDelay']}")
            m = re.match(r"([\d.]+)s", str(d["retryDelay"]))
            delay = float(m.group(1)) if m else delay
    return (err.get("message", "").split(" For more information")[0][:160] + " [" + "; ".join(extra) + "]")[:420], delay


def build_prompt(lines: list[str], style: str, variant: int) -> str:
    long_style, notes = STYLES.get(style, STYLES["stocks"])
    text = "\n".join(lines)
    if variant % 2 == 0:
        return (f"### DIRECTOR'S NOTES (do not read these aloud)\nStyle: {notes}\n\n### TRANSCRIPT (speak exactly this and nothing else)\n{text}")
    return f"Say in the voice of {long_style}, and speak only the words after the colon:\n{text}"


def request_audio(model: str, prompt: str, key: str):
    """One Gemini request; returns float32 mono 24 kHz audio."""
    import numpy as np
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}
    last = None
    for attempt in range(2):  # one retry for a server hiccup (5xx / network); quota and key errors never retry
        try:
            res = _call(f"{API}/models/{model}:generateContent", body, key)
            part = res["candidates"][0]["content"]["parts"][0]["inlineData"]
            pcm = np.frombuffer(base64.b64decode(part["data"]), dtype=np.int16).astype(np.float32) / 32768.0
            if len(pcm) < SAMPLE_RATE:
                raise GeminiFailed("Gemini returned under one second of audio")
            return pcm
        except urllib.error.HTTPError as e:
            text, delay = _parse(e)
            if e.code == 429:
                # a per-minute limit names a short wait: wait once and ask again; a daily limit (long or no wait) moves on
                if attempt == 0 and delay is not None and delay <= MAX_WAIT_S:
                    time.sleep(delay + 1)
                    last = "HTTP 429, waited"
                    continue
                err = GeminiFailed(f"Gemini quota or rate limit reached (HTTP 429): {text}")
                err.daily = "PerDay" in text or (delay is not None and delay > MAX_WAIT_S)
                raise err
            if e.code in (400, 401, 403):
                raise GeminiFailed(f"Gemini refused the request or the key (HTTP {e.code}): {text}")
            last = f"HTTP {e.code}"
        except (KeyError, IndexError):
            last = "no audio in the answer"  # the model sometimes answers with text only
        except OSError as e:
            last = type(e).__name__
    raise GeminiFailed(f"Gemini failed twice ({last})")


# ---- cutting the one long take into the script's lines -------------------------------------------------------------

def _flat(words: list[str], tok):
    flat, owner = [], []
    for i, w in enumerate(words):
        for t in tok(w):
            flat.append(t)
            owner.append(i)
    return flat, owner


def split_lines(lines: list[str], heard: list[dict]) -> list[tuple[int, int]]:
    """(first, last) heard-word index of every script line, by matching the script's words to Whisper's in order.
    Raises GeminiFailed when a line is not found at all."""
    import narrate_chatterbox as cb
    script, s_line = [], []
    for li, line in enumerate(lines):
        for t in cb.tokens(line):
            script.append(t)
            s_line.append(li)
    heard_t, h_owner = _flat([h["word"] for h in heard], cb.tokens)
    sm = SequenceMatcher(None, script, heard_t, autojunk=False)
    first, last, matched = {}, {}, set()
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            li, hi = s_line[blk.a + k], h_owner[blk.b + k]
            first.setdefault(li, hi)
            last[li] = hi
            matched.add(blk.a + k)
    missing = [i + 1 for i in range(len(lines)) if i not in first]
    if missing:
        raise GeminiFailed(f"Gemini did not say line(s) {missing}")
    spans = []
    for i in range(len(lines)):
        end = last[i]
        if i + 1 < len(lines):
            end = max(end, first[i + 1] - 1)  # words of a line the matcher could not pair (a number Whisper splits) stay with it
        else:
            last_tok = max(k for k, li in enumerate(s_line) if li == i)
            if last_tok not in matched:  # the line ends on a word Whisper wrote differently (a number): keep those words
                end = len(heard) - 1
        spans.append((first[i], end))
    return spans


def join_words(words: list[str]) -> str:
    """Whisper's word list as text: "$34" ".01" becomes "$34.01" and "6" ".65%." becomes "6.65%." (numbers stay whole)."""
    out = ""
    for w in words:
        out += w if (not out or re.match(r"^[.,%]\d|^%", w)) else " " + w
    return out


def quiet_point(raw, t0: float, t1: float) -> float:
    """The quietest 10 ms between two words: where one line ends and the next begins (never inside a sound)."""
    import numpy as np
    a, b = int(max(t0, 0) * SAMPLE_RATE), int(max(t1, t0) * SAMPLE_RATE)
    if b - a < 480:
        return (t0 + t1) / 2
    seg = np.asarray(raw[a:b], dtype=np.float32)
    n = (len(seg) // 240)
    rms = [float(np.sqrt(np.mean(seg[i * 240:(i + 1) * 240] ** 2))) for i in range(n)]
    return (a + (int(np.argmin(rms)) + 0.5) * 240) / SAMPLE_RATE


def fade(audio, fin: float = FADE_IN, fout: float = FADE_OUT):
    import numpy as np
    a = np.array(audio, dtype=np.float32)
    n_in, n_out = min(len(a), int(fin * SAMPLE_RATE)), min(len(a), int(fout * SAMPLE_RATE))
    if n_in:
        a[:n_in] *= np.linspace(0, 1, n_in, dtype=np.float32)
    if n_out:
        a[-n_out:] *= np.linspace(1, 0, n_out, dtype=np.float32)
    return a


def _rms_db(x) -> float:
    import numpy as np
    return float(20 * np.log10(np.sqrt(np.mean(np.square(x))) + 1e-9)) if len(x) else -99.0


def burst_onset(raw, after: float) -> float | None:
    """Seconds of the first full-scale sample (peak at or over CLIP_PEAK) at or after `after`, or None. Speech never gets there
    in Gemini's takes (peaks 0.5 to 0.85); the end-of-audio burst sits at 1.0."""
    import numpy as np
    a = np.abs(np.asarray(raw, dtype=np.float32))
    i0 = int(max(after, 0.0) * SAMPLE_RATE)
    hit = np.nonzero(a[i0:] >= CLIP_PEAK)[0]
    return float((i0 + hit[0]) / SAMPLE_RATE) if len(hit) else None


def noisy_tail(raw_segment, last_word_end: float) -> str | None:
    """The scrape at the end of Gemini's audio (Mitch, 2026-12-30): anything loud or clipped after the last word. `raw_segment`
    is the audio from the line's start to the end of the take's usable part, `last_word_end` is in seconds inside it.
    Returns a reason, or None when the stretch after the last word is quiet."""
    import numpy as np
    a = np.asarray(raw_segment, dtype=np.float32)
    after = a[int((last_word_end + TAIL_KEEP) * SAMPLE_RATE):]
    if len(after) < 0.05 * SAMPLE_RATE:
        return None
    body = a[:int(last_word_end * SAMPLE_RATE)]
    frames = [_rms_db(body[i:i + 2400]) for i in range(0, max(len(body) - 2400, 1), 2400)]
    voiced = [f for f in frames if f > -45]
    ref = float(np.median(voiced)) if voiced else -30.0
    if float(np.abs(after).max()) >= CLIP_PEAK or _rms_db(after) > ref + TAIL_LOUD_DB:
        return f"loud noise after the last word ({_rms_db(after):.0f} dB, speech {ref:.0f} dB)"
    return None


def finished_tail_ok(audio) -> str | None:
    """Last check on a finished line: its final 100 ms may not be louder than the line's speech, nothing may clip."""
    import numpy as np
    a = np.asarray(audio, dtype=np.float32)
    if len(a) < 0.5 * SAMPLE_RATE:
        return None
    if float(np.abs(a).max()) >= 0.999:
        return "the line clips (peak 1.0)"
    frames = [_rms_db(a[i:i + 2400]) for i in range(0, len(a) - 2400, 2400)]
    voiced = [f for f in frames if f > -45]
    ref = float(np.median(voiced)) if voiced else -30.0
    if _rms_db(a[-2400:]) > ref + TAIL_LOUD_DB:
        return f"the line ends loud ({_rms_db(a[-2400:]):.0f} dB against {ref:.0f} dB)"
    return None


def cut_lines(lines: list[str], raw, heard: list[dict], estimate, spoken_text) -> list[tuple]:
    """Cut the take into one (audio, words, word times, info) per script line; raises GeminiFailed when a line is wrong."""
    import numpy as np
    import narrate_chatterbox as cb
    spans = split_lines(lines, heard)
    out, problems = [], []
    total = len(raw) / SAMPLE_RATE
    for li, (line, (i0, i1)) in enumerate(zip(lines, spans)):
        w0, w1 = heard[i0], heard[i1]
        start, end = max(w0["start"] - LEAD_KEEP, 0.0), min(w1["end"] + TAIL_KEEP, total)
        if li:  # the cut between two lines goes where it is quietest, never inside a word
            start = max(start, quiet_point(raw, heard[spans[li - 1][1]]["end"], w0["start"]))
        if li + 1 < len(lines):
            end = min(end, quiet_point(raw, w1["end"], heard[spans[li + 1][0]]["start"]))
        else:
            # Gemini's end-of-audio burst (the "sandpaper", full-scale samples) can start while Whisper still says the last word
            # is running (job-0024, 2027-01-01: the last word "Because" ended at 38.30 s, the burst began at 38.26 s): the line
            # ends where the first full-scale sample after the last word's start is, never inside the burst.
            onset = burst_onset(raw, w1["start"])
            if onset is not None and onset - BURST_GUARD > w1["start"]:
                end = min(end, onset - BURST_GUARD)
        seg = raw[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)]
        burst = noisy_tail(raw[int(start * SAMPLE_RATE):], w1["end"] - start) if li + 1 == len(lines) else None
        words_in = heard[i0:i1 + 1]
        heard_text = join_words([h["word"] for h in words_in])
        ok, why = cb.words_match(line, heard_text)
        if not ok:
            problems.append(f"line {li + 1}: {why}")
        # two lines spoken with almost no gap are cut inside continuous speech: a longer fade, and the "starts mid-sound" test
        # (made for a model clipping a word) does not apply to that cut
        tight = (li > 0 and w0["start"] - heard[spans[li - 1][1]]["end"] < TIGHT_GAP) or \
                (li + 1 < len(lines) and heard[spans[li + 1][0]]["start"] - w1["end"] < TIGHT_GAP)
        audio = fade(seg, TIGHT_FADE, TIGHT_FADE) if tight else fade(seg)
        if float(np.abs(seg).max()) >= CLIP_PEAK:
            problems.append(f"line {li + 1}: the audio clips")
        tail = finished_tail_ok(audio)
        if tail:
            problems.append(f"line {li + 1}: {tail}")
        clipped = None if tight else cb.edge_clipped(audio)
        if clipped:
            problems.append(f"line {li + 1}: {clipped}")
        rel = [{**h, "start": h["start"] - start, "end": h["end"] - start} for h in words_in]
        words = re.findall(r"\S+", spoken_text(line))
        times = cb.piece_word_times(words, rel, 0.0, len(audio) / SAMPLE_RATE, 0.0, estimate)
        out.append((audio, words, times, {"tries": 1, "unverified": [], "clipped": [], "pace": None,
                                           **({"cut_off_burst": burst} if burst else {})}))
    if problems:
        raise GeminiFailed("; ".join(problems))
    return out


def synthesize(lines: list[str], spoken_text, estimate, style: str = "stocks", transcribe=None):
    """Voice #1. `lines` are the script's voiceover lines, `spoken_text(line)` how each is said (prices, decimals), `estimate` the
    word-time fallback. `transcribe(audio) -> (text, words)` is injectable for tests; default is faster-whisper base.en."""
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise GeminiFailed("GEMINI_API_KEY is not set")
    models = pick_models(key)
    if transcribe is None:
        from faster_whisper import WhisperModel
        from scipy.signal import resample_poly
        import numpy as np
        wm = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")

        def transcribe(audio):  # noqa: F811
            segs, _ = wm.transcribe(resample_poly(np.asarray(audio, dtype=np.float32), 2, 3).astype(np.float32),
                                    word_timestamps=True)
            ws = [{"word": w.word.strip(), "start": w.start, "end": w.end} for s in segs for w in (s.words or [])]
            return " ".join(w["word"] for w in ws), ws
    texts = [spoken_text(line) for line in lines]
    why, requests = [], 0
    for mi, model in enumerate(models):
        while requests < MAX_REQUESTS:
            requests += 1
            try:
                raw = request_audio(model, build_prompt(texts, style, requests - 1), key)
            except GeminiFailed as e:
                why.append(f"{model}: {e}")
                if e.daily and mi + 1 < len(models):
                    break  # this model's free allowance for the day is used up: try the next model
                raise GeminiFailed(" | ".join(why)[:500]) if len(why) > 1 else e
            _t, heard = transcribe(raw)
            if os.environ.get("GEMINI_SAVE_RAW"):  # diagnosis only (the Gemini voice test workflow): keep every raw take and what Whisper heard
                try:
                    import soundfile as sf
                    d = Path(os.environ["GEMINI_SAVE_RAW"])
                    d.mkdir(parents=True, exist_ok=True)
                    sf.write(d / f"take{requests}.wav", raw, SAMPLE_RATE)
                    (d / f"take{requests}.json").write_text(json.dumps({"lines": texts, "heard": heard}))
                except Exception as e:  # never breaks a narration
                    print(f"warning: could not save the raw take: {e}", file=sys.stderr)
            try:
                cut = cut_lines(texts, raw, heard, estimate, lambda t: t)
            except GeminiFailed as e:
                why.append(f"{model}: {e}")
                continue
            for _a, _w, _t2, info in cut:
                info["tries"], info["model"], info["requests"] = requests, model, requests
                if mi:
                    info["fallback_model"] = f"{models[0]} was used up for today, so {model} spoke"
            return cut
    raise GeminiFailed(f"no clean take after {requests} requests: " + " | ".join(why)[:400])
