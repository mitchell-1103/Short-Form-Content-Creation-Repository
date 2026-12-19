"""pipeline/retention.py, pipeline/yt_checks.py and the pinned YouTube agent skills."""
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
import retention  # noqa: E402
import yt_checks  # noqa: E402

NOW = dt.datetime(2026, 12, 20, 12, tzinfo=dt.timezone.utc)


def _job(root, jid, **outputs):
    (root / "jobs").mkdir(parents=True, exist_ok=True)
    rec = {"id": jid, "topic": "Test topic", "stage": "publish", "status": "done", "outputs": outputs, "logs": []}
    (root / "jobs" / f"{jid}.json").write_text(json.dumps(rec))
    return rec


def _words(root, jid, n=40, step=0.75):
    d = root / "assets" / jid
    d.mkdir(parents=True, exist_ok=True)
    words = [{"w": f"word{i}", "scene": 0, "start": i * step, "end": i * step + 0.6} for i in range(n)]
    (d / "words.json").write_text(json.dumps({"words": words}))


def test_due_only_public_posts_two_days_old(tmp_path):
    _job(tmp_path, "a-1", youtube_video_id="x1", youtube_uploaded_at="2026-12-17T12:00:00Z")
    _job(tmp_path, "a-2", youtube_video_id="x2", youtube_uploaded_at="2026-12-20T00:00:00Z")   # too new
    _job(tmp_path, "a-3", youtube_video_id="x3", youtube_uploaded_at="2026-12-01T00:00:00Z", youtube_preview=True)
    _job(tmp_path, "a-4")                                                                     # never posted
    assert retention.due(tmp_path, NOW) == ["a-1"]
    retention.save_state({"a-1": {"reads": 1, "last_read": "2026-12-19T00:00:00Z"}}, tmp_path)
    assert retention.due(tmp_path, NOW) == []
    retention.save_state({"a-1": {"reads": 3, "last_read": "2026-11-01T00:00:00Z"}}, tmp_path)
    assert retention.due(tmp_path, NOW) == []


def test_drops_finds_a_short_drop_with_the_words_said(tmp_path):
    _job(tmp_path, "a-1", youtube_video_id="x1")
    _words(tmp_path, "a-1")
    curve = tmp_path / "c.txt"
    pts = [(0, 100), (2, 80), (4, 74), (6, 72), (8, 70), (10, 69), (12, 52), (14, 50), (16, 49), (20, 47), (24, 45), (28, 44)]
    curve.write_text("".join(f"0:{t:02d} {p}%\n" for t, p in pts))
    retention.save_curve("a-1", curve, tmp_path)
    text = retention.drops("a-1", tmp_path)
    assert "0:10 to 0:12" in text and "word13" in text      # the skill's finder, with our Shorts intro window
    assert retention.load_state(tmp_path)["a-1"]["reads"] == 1


def test_notes_and_keep_words(tmp_path):
    _job(tmp_path, "a-1")
    _words(tmp_path, "a-1", n=3)
    retention.note("a-1", "0:12", "a slow list of features.", "show the result first", tmp_path)
    assert "0:12:** a slow list of features. Fix: show the result first." in retention.notes(root=tmp_path)
    p = retention.keep_words("a-1", tmp_path)
    assert json.loads(p.read_text())["words"][0] == [0.0, 0.6, "word0"]
    assert retention.word_times("a-1", tmp_path)[1] == "word-times.json"


def test_bad_time_is_refused(tmp_path):
    _job(tmp_path, "a-1")
    try:
        retention.note("a-1", "twelve", "x", "y", tmp_path)
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_yt_checks_flags_ai_words_and_long_titles(tmp_path):
    (tmp_path / "scripts").mkdir()
    script = {"title": "A title that is far too long for a phone screen to show without cutting it off at all",
              "description": "We delve into it.", "hashtags": ["#ai", "#shorts"],
              "scenes": [{"say": "It is crucial to note this \u2014 really."}]}
    (tmp_path / "scripts" / "a-1.json").write_text(json.dumps(script))
    out = yt_checks.report("a-1", tmp_path)
    assert "crucial" in out and "delve" in out and "phone cuts it" in out and "yt-seo" in out


def test_pinned_skills_are_unchanged():
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "check_yt_skills.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
