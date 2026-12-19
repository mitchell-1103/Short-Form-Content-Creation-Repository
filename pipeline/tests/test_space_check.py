"""pipeline/space_check.py: empty space inside the safe zone, measured on the finished pixels."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
import space_check  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def _video(tmp_path, boxes):
    out = tmp_path / "v.mp4"
    vf = ",".join(f"drawbox=x=200:y={y}:w=600:h={h}:color=white:t=fill" for y, h in boxes) or "null"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x101020:s=1080x1920:d=4", "-vf", vf,
                    "-y", str(out)], check=True)
    return out


def test_empty_screen_fails(tmp_path):
    res = space_check.check(_video(tmp_path, []))
    assert not res["ok"] and res["worst"]["empty_percent"] == 100.0


def test_filled_screen_passes(tmp_path):
    # headline, visual and captions spread over the safe zone (250 to 1382 px)
    res = space_check.check(_video(tmp_path, [(300, 120), (520, 420), (1050, 120), (1250, 100)]))
    assert res["ok"] and res["worst"]["empty_percent"] <= 20


def test_one_small_line_is_flagged(tmp_path):
    res = space_check.check(_video(tmp_path, [(800, 80)]))
    assert res["worst"]["level"] == "fail"


def test_blank_top_strip_and_wide_hole_between_elements_fail(tmp_path):
    """Mitch 2026-12-19 (Novo): text spread far apart and a blank strip at the top fail even when no band is huge."""
    res = space_check.check(_video(tmp_path, [(420, 120), (560, 300), (900, 150), (1100, 120), (1250, 100)]))
    assert res["scenes"][0]["top_margin_percent"] > space_check.TOP_FAIL and res["scenes"][0]["level"] == "fail"
    res = space_check.check(_video(tmp_path, [(256, 100), (400, 100), (800, 150), (1000, 100), (1250, 100)]))
    s = res["scenes"][0]
    assert s["max_gap_percent"] > space_check.GAP_FAIL and s["level"] == "fail"


def test_evenly_spaced_elements_pass(tmp_path):
    res = space_check.check(_video(tmp_path, [(256, 120), (400, 100), (520, 420), (960, 90), (1060, 120), (1200, 150)]))
    s = res["scenes"][0]
    assert res["ok"] and s["top_margin_percent"] <= space_check.TOP_WARN and s["max_gap_percent"] <= space_check.GAP_WARN, s
