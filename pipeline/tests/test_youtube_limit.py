"""YouTube's daily upload limit, shown the same on every dashboard (Mitch, 2026-12-19)."""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
import youtube_limit as yl  # noqa: E402

NOW = datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc)   # 12 PM Pacific: the quota day started 08:00 UTC


def job(ups=(), logs=()):
    return {"id": "job-0001", "outputs": {"youtube_uploads": list(ups)}, "logs": list(logs)}


def test_day_starts_at_midnight_pacific_and_resets_at_3am_toronto():
    assert yl.day_start(NOW).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M") == "2026-12-19T08:00"
    assert yl.resets_at(NOW).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M") == "2026-12-20T08:00"
    assert yl.combine(yl.report("A", [], 6, now=NOW), now=NOW)["resets_et"] == "3 AM"


def test_only_todays_uploads_count_and_the_other_channel_adds_to_ours():
    own = yl.report("Shorts", [job(["2026-12-19T07:59:00Z", "2026-12-19T09:00:00Z", "2026-12-19T15:00:00Z"])], 6, ["job-0002"], NOW)
    assert len(own["uploads"]) == 2 and own["pending"] == ["job-0002"]
    sister = yl.report("AI voice", [job(["2026-12-19T10:00:00Z", "2026-12-19T11:00:00Z"])], 6, now=NOW)
    c = yl.combine(own, sister, NOW)
    assert (c["used"], c["here"], c["pending"], c["left"], c["full"]) == (4, 2, 1, 1, False)
    assert "2 here, 2 on AI voice" in c["reason"]
    sister["uploads"].append("2026-12-19T12:00:00Z")
    c = yl.combine(own, sister, NOW)
    assert c["full"] and not c["hard"] and yl.refusal(own, sister, NOW).startswith("YouTube's daily upload limit is reached")


def test_youtube_saying_quota_exceeded_blocks_even_under_the_count():
    logs = [{"time": "2026-12-19T16:00:00Z", "message": "Preview upload failed: <HttpError 403 quotaExceeded>"}]
    c = yl.combine(yl.report("Shorts", [job(logs=logs)], 6, now=NOW), now=NOW)
    assert c["full"] and c["hard"] and c["quota_hit"]
    old = [{"time": "2026-12-19T07:00:00Z", "message": "quotaExceeded"}]    # yesterday's quota day: forgotten
    assert not yl.combine(yl.report("Shorts", [job(logs=old)], 6, now=NOW), now=NOW)["full"]
    # the other channel's quota error counts (same Google project); affiliate logs use at/msg
    sis = yl.report("AI voice", [{"id": "aff-0001", "logs": [{"at": "2026-12-19T17:00:00Z", "msg": "Upload failed: quotaExceeded"}]}], 6, now=NOW)
    assert yl.combine(yl.report("Shorts", [], 6, now=NOW), sis, NOW)["quota_hit"]
    # a channel upload limit only blocks that channel
    ch = yl.report("AI voice", [{"id": "aff-0001", "logs": [{"at": "2026-12-19T17:00:00Z", "msg": "uploadLimitExceeded"}]}], 6, now=NOW)
    assert not yl.combine(yl.report("Shorts", [], 6, now=NOW), ch, NOW)["full"]
    assert yl.combine(ch, now=NOW)["channel_hit"]


def test_a_missing_sister_page_never_blocks():
    def boom(*a, **k):
        raise OSError("offline")
    assert yl.fetch_sister("https://example.invalid/status.json", opener=boom) is None
    assert yl.fetch_sister(None) is None


def test_the_shared_files_are_the_same_in_both_repos():
    """pipeline/youtube_limit.py and dashboard/status/yt-limit.js are copied unchanged into the affiliate repo.
    This pins their hashes; update both repos together."""
    got = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()[:16] for p in ("pipeline/youtube_limit.py", "dashboard/status/yt-limit.js")}
    pinned = json.loads((ROOT / "templates" / "youtube-limit.lock.json").read_text())["sha256_16"]
    assert got == pinned


def test_status_page_greys_upload_buttons_and_shows_the_chip():
    page = (ROOT / "dashboard/status/index.html").read_text()
    assert '<script src="yt-limit.js"></script>' in page and 'id="ytchip"' in page
    for a in ("pick", "retry", "restart_topic", "new_workflow", "new_daily", "start_run"):
        assert f'"{a}"' in page.split("const YT_UP = ")[1].split(";")[0]
    assert "&& !ytWhy(a)" in page                         # every bar button goes through the limit
    assert "yt-limit.js" in (ROOT / ".github/workflows/status.yml").read_text()


def test_status_json_carries_the_limit(tmp_path):
    import status_check
    (tmp_path / "jobs").mkdir()
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "automation.json").write_text(json.dumps({"daily_upload_budget": 6, "youtube_quota_shared_with": {"name": "AI voice channel", "status_url": "https://x/status.json"}}))
    (tmp_path / "jobs" / "job-0001.json").write_text(json.dumps({"id": "job-0001", "stage": "script", "status": "running", "outputs": {"youtube_uploads": ["2026-12-19T15:00:00Z"]}, "logs": []}))
    part = status_check.youtube_limit_part(tmp_path, NOW, [{"id": "token", "detail": "API quota used up"}])
    assert part["uploads"] == ["2026-12-19T15:00:00Z"] and part["pending"] == ["job-0001"] and part["quota_hit_at"]
    assert part["shared_with"]["name"] == "AI voice channel"
