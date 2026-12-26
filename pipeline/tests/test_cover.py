"""cover.py on a small generated video (needs ffmpeg)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cover  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")


def make_video(path: Path):
    # 0-2.5 s: black (too dark, skipped); 2.5-6 s: colour test pattern
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=270x480:d=2.5:r=25",
           "-f", "lavfi", "-i", "testsrc2=s=270x480:d=3.5:r=25",
           "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)


def test_picks_a_usable_frame_and_writes_json(tmp_path):
    video = tmp_path / "v.mp4"
    make_video(video)
    info = cover.pick_cover(video, tmp_path / "cover.jpg")
    assert (tmp_path / "cover.jpg").stat().st_size > 0
    assert info["time_s"] >= 2.5            # the black hook frames are skipped
    assert json.loads((tmp_path / "cover.json").read_text())["time_s"] == info["time_s"]


def test_prefers_the_hook():
    rows = [{"t": t / 4, "sharp": 1.0 if t < 12 else 9.0, "colorful": 1.0, "contrast": 1.0, "change": 1.0,
             "brightness": 100.0} for t in range(40)]
    pool, keep = cover.candidates(rows, 10.0)
    assert pool == "hook" and max(r["t"] for r in keep) <= cover.HOOK_END


def test_job_mode_logs_to_record(tmp_path):
    (tmp_path / "output").mkdir()
    make_video(tmp_path / "output/job-0001.mp4")
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs/job-0001.json").write_text(json.dumps({"id": "job-0001", "stage": "edit", "status": "done"}))
    cover.cover_for_job(tmp_path, "job-0001")
    rec = json.loads((tmp_path / "jobs/job-0001.json").read_text())
    assert rec["outputs"]["cover"] == "assets/job-0001/cover.jpg" and rec["status"] == "done"
    assert (tmp_path / "assets/job-0001/cover.jpg").exists()


def test_wide_copy_is_16x9_and_keeps_the_text_band(tmp_path):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (1080, 1920), (15, 19, 40))
    d = ImageDraw.Draw(img)
    for y in range(700, 1000, 20):          # busy "text" band in the middle
        d.rectangle((200, y, 880, y + 8), fill=(255, 255, 255))
    top = cover.wide_top(img)
    assert 250 <= top <= 1382 - 608
    assert top <= 700 and top + 608 >= 1000, top
    src = tmp_path / "c.jpg"
    img.save(src)
    cover.save_wide(src, tmp_path / "w.jpg")
    assert Image.open(tmp_path / "w.jpg").size == (1280, 720)


def test_dark_navy_hook_frames_are_not_thrown_out():
    # brand background #0f1328 plus text averages about 30 luma: still a usable hook frame
    rows = [{"t": t / 4, "sharp": 1.0, "colorful": 1.0, "contrast": 1.0, "change": 1.0, "brightness": 30.8}
            for t in range(40)]
    pool, keep = cover.candidates(rows, 10.0)
    assert pool == "hook"


def test_cover_never_lands_inside_a_count_up_window():
    """Nike job-0012 (2026-12-26): the cover showed -6.40% mid-count under a -6.65% headline."""
    rows = [{"t": t / 4, "brightness": 100.0, "sharp": 1.0, "colorful": 1.0, "contrast": 1.0, "change": 0.0}
            for t in range(2, 16)]
    kept = cover.usable(rows, 10.0, counting=[[0.0, 2.4]])
    assert kept and min(r["t"] for r in kept) > 2.4
    assert len(cover.usable(rows, 10.0)) > len(kept)
    pool, keep = cover.candidates(rows, 10.0, counting=[[0.0, 2.4]])
    assert all(r["t"] > 2.4 for r in keep)
