"""One-off: how Qwen3 Aiden says a decimal, and what Whisper hears. Writes vt/line-*.wav and prints the transcripts."""
import sys; sys.path.insert(0, "pipeline")
import numpy as np, soundfile as sf, torch
from qwen_tts import Qwen3TTSModel
from faster_whisper import WhisperModel
import narrate_qwen3 as q3
m = Qwen3TTSModel.from_pretrained(q3.MODEL, device_map="cpu", dtype=torch.float32)
wm = WhisperModel("base.en", device="cpu", compute_type="int8")
variants = ["On Friday, it rose 12.78 percent to near 155 dollars, its best close yet.",
            "On Friday, it rose twelve point seven eight percent to near 155 dollars, its best close yet.",
            "On Friday, it rose 12 point 78 percent to near 155 dollars, its best close yet.",
            "On Friday, it rose twelve point seven-eight percent to near one hundred fifty-five dollars, its best close yet."]
for i, t in enumerate(variants):
    for seed in (1, 2):
        torch.manual_seed(seed)
        w, sr = m.generate_custom_voice(text=t, language="English", speaker="Aiden", instruct=q3.INSTRUCT)
        p = f"vt/line-{i}-{seed}.wav"; sf.write(p, np.asarray(w[0], dtype=np.float32), sr)
        segs, _ = wm.transcribe(p, language="en")
        heard = " ".join(s.text.strip() for s in segs)
        print(f"[{i}.{seed}] sent: {t}\n       heard: {heard}\n       check: {q3.check_words(variants[0], heard)}", flush=True)
