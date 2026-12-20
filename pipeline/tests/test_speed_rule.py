"""Hard rule (Mitch, 2026-12-20, every short-form video): everything plays 5-10 percent faster than before for low attention spans.

The finished video is sped up once, at the end of the render (picture, voice, music, cuts and animations together).
1.05 since 2026-12-19, x1.075 on 2026-12-20 = 1.13. Lower it, or speed the voice up a second time, only on Mitch's ask.
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "pipeline"))


def test_finished_video_speed_is_the_hard_rule():
    import editor
    factor = json.loads((REPO / "templates" / "brand.json").read_text())["final_speed"]["factor"]
    assert factor == 1.13
    assert editor.final_speed() == factor          # not clamped away


def test_voice_is_not_sped_up_twice():
    import narrate_elevenlabs
    assert narrate_elevenlabs.SPEED == 1.08        # the video speed-up carries the rest
    import narrate_qwen3
    assert narrate_qwen3.SPEED == 1.08             # the main voice (Qwen3 Aiden) too


def test_length_window_follows_the_speed():
    import narrate
    assert narrate.MIN_SECONDS == round(25 * 1.13, 2) and narrate.MAX_SECONDS == round(45 * 1.13, 2)
