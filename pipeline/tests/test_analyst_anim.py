"""The analyst animation: the counter lands on the final percent when the voice says it."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import analyst_anim  # noqa: E402
import article_shot  # noqa: E402

NOW = {"strong_buy": 14, "buy": 20, "hold": 9, "sell": 1, "strong_sell": 0}


def test_final_percent_and_label_follow_the_biggest_step():
    assert analyst_anim.final_percent(NOW) == 45
    assert analyst_anim.top_label(NOW) == "Buy"
    assert analyst_anim.final_percent({}) is None


def test_html_counts_to_the_percent_at_reach_time():
    import json
    import re
    rows = analyst_anim.analyst_card.shares(NOW)
    fonts = {k: "/x/" + k for k in ("Montserrat-ExtraBold.ttf", "Inter-Medium.ttf", "Inter-Bold.ttf")}
    html = analyst_anim.build_html(rows, "Micron", "Yahoo Finance analyst ratings", 1.6, fonts)
    data = json.loads(re.search(r"const D=(\{.*?\});\n", html, re.S).group(1))
    assert data["pct"] == 45 and data["reach"] == 1.6 and data["top"]["label"] == "Buy"


@pytest.mark.skipif(not article_shot.chromium_path() and not Path("/opt/pw-browsers").exists(), reason="no Chromium")
def test_frames_render_and_are_rgba():
    import editor
    frames = analyst_anim.render_frames(NOW, "Micron", 0.8, 1.0, editor.pc.ensure_fonts(), fps=6)
    assert len(frames) == 6 and frames[0].size == analyst_anim.SIZE and frames[0].mode == "RGBA"
    assert frames[-1].getbbox() is not None
