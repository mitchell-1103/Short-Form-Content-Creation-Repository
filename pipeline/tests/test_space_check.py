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
