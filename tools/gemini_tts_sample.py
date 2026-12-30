"""Sample only (Mitch, 2026-12-30): Gemini text-to-speech on the free tier, one whole script per request, with the direction
written in plain words in front of the text. Key: the GEMINI_API_KEY environment variable (a repository Actions secret), never
printed. Usage: python tools/gemini_tts_sample.py OUT_DIR   -> OUT_DIR/<set>-gemini.wav (24 kHz mono)"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request
import wave
from pathlib import Path

KEY = os.environ.get("GEMINI_API_KEY", "")
API = "https://generativelanguage.googleapis.com/v1beta"
import re


def newest(tts):
    """The newest full Flash TTS model the key can see (3.8 Flash TTS if listed, then 3.1, then 2.5); Lite and Pro come last."""
    def key(n):
        v = tuple(int(x) for x in re.findall(r"\d+", n.split("tts")[0])[:3])
        return ("flash" in n and "lite" not in n, v)
    return max(tts, key=key) if tts else None
VOICE = "Charon"  # one prebuilt voice for every sample, so only the model and direction differ
SETS = {
    "nike": ("Read this like a confident, natural social-media news narrator talking to friends: punchy and energetic on the "
             "first two sentences, a touch slower and weightier on the price drop, quick and clear on the rest. "
             "Speak at a fast but human pace.\n\n",
             "Nike admitted it's losing customers. The stock fell 6.65%. It's the sneaker brand everyone knows, so this one "
             "stings. Nike's finance chief told staff, and rivals are winning. The shares slid from 34 dollars and 1 cent to "
             "31 dollars and 75 cents. Sales fell 11% last quarter, and rivals picked up 5 billion dollars of business."),
    "horror": ("Read this as a hushed, tense storyteller: slow, low and close to the microphone, with long pauses after the "
               "short sentences, getting quieter and more frightened toward the end. The very last line is barely above a "
               "whisper.\n\n",
               "The ringing in your ears stops. Now you can hear something breathing. It is inside the wall behind your head. "
               "You reach for your phone and the screen lights up on its own. There are three words on it, typed from your own "
               "number. Do not turn around."),
}


def call(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    with urllib.request.urlopen(req, timeout=180) as r:
        return json.load(r)


def main(out: Path) -> int:
    if not KEY:
        print("GEMINI_API_KEY is not set: skipping the Gemini samples")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    names = [m["name"].split("/")[-1] for m in call(f"{API}/models?pageSize=200").get("models", [])]
    tts = [n for n in names if "tts" in n]
    print("TTS models this key can see:", tts)
    model = newest(tts)
    if not model:
        print("no TTS model is listed for this key")
        return 3
    print("using", model, "voice", VOICE)
    for name, (direction, text) in SETS.items():
        body = {"contents": [{"parts": [{"text": direction + text}]}],
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}
        try:
            res = call(f"{API}/models/{model}:generateContent", body)
            part = res["candidates"][0]["content"]["parts"][0]["inlineData"]
        except (urllib.error.HTTPError, KeyError, IndexError) as e:
            print(f"{name}: failed ({type(e).__name__}: {getattr(e, 'code', '')} {str(e)[:200]})")
            return 4
        pcm = base64.b64decode(part["data"])
        with wave.open(str(out / f"{name}-gemini.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
        print(f"{name}: {len(pcm) / 48000:.1f} s")
    (out / "gemini-model.txt").write_text(model + "\nlisted: " + ", ".join(tts))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
