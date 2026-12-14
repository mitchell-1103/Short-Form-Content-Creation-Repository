"""Offline tests for publish.py with a fake YouTube client (no credentials, no network)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish  # noqa: E402

pytest.importorskip("googleapiclient")
from googleapiclient.errors import HttpError  # noqa: E402


def setup_job(root, status="approved", stage="review", sources=None, script=None):
    (root / "jobs").mkdir()
    (root / "jobs/job-0001.json").write_text(json.dumps(
        {"id": "job-0001", "topic": "t", "stage": stage, "status": status, "inputs": {}, "outputs": {},
         "logs": [], "checks": []}))
    (root / "scripts").mkdir()
    (root / "scripts/job-0001.json").write_text(json.dumps(script or {
        "title": "Why did GTA 6's maker just drop?", "description": "Take-Two fell 9.4% on Dec 14.",
        "hashtags": ["#stocks", "GTA6", "#shorts"]}))
    (root / "output").mkdir()
    (root / "output/job-0001.mp4").write_bytes(b"\0" * 2048)
    if sources is not None:
        (root / "assets/job-0001").mkdir(parents=True)
        (root / "assets/job-0001/sources.json").write_text(json.dumps(sources))


def rec(root):
    return json.loads((root / "jobs/job-0001.json").read_text())


class FakeRequest:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    def next_chunk(self):
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        return None, o


class FakeYouTube:
    def __init__(self, outcomes):
        self.outcomes, self.bodies = outcomes, []

    def videos(self):
        return self

    def insert(self, part, body, media_body):
        assert part == "snippet,status"
        self.bodies.append(body)
        return FakeRequest(self.outcomes)


def http_error(code):
    class Resp(dict):
        status = code
        reason = "x"
    return HttpError(Resp(), json.dumps({"error": {"message": "boom", "errors": [{"reason": "quotaExceeded"}]}}).encode())


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("YOUTUBE_PRIVACY", "YOUTUBE_CATEGORY_ID", "YOUTUBE_CLIENT_SECRETS_FILE", "YOUTUBE_TOKEN_FILE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(publish.time, "sleep", lambda s: None)


SOURCES = [
    {"file": "a.jpg", "credit_required": True, "credit_line": "Photo: Jane / Wikimedia Commons, CC BY 4.0",
     "license_url": "https://creativecommons.org/licenses/by/4.0/"},
    {"file": "b.mp4", "credit_required": False, "credit_line": None},
    {"file": "shot.png", "credit_required": True, "credit_line": "Source: CNBC, Dec 11, 2026",
     "license_url": None, "source_url": "https://www.cnbc.com/x"},
]


def test_metadata_private_by_default_with_credits(tmp_path):
    setup_job(tmp_path, sources=SOURCES)
    body = publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))
    assert body["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    d = body["snippet"]["description"]
    assert d.startswith("Take-Two fell 9.4% on Dec 14.")
    assert "#stocks #GTA6 #shorts" in d and publish.DISCLAIMER in d
    assert "Photo: Jane / Wikimedia Commons, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)" in d
    assert "Source: CNBC, Dec 11, 2026 (https://www.cnbc.com/x)" in d
    assert "b.mp4" not in d
    assert body["snippet"]["tags"] == ["stocks", "GTA6", "shorts"]


def test_privacy_setting_and_bad_value(tmp_path, monkeypatch):
    setup_job(tmp_path)
    monkeypatch.setenv("YOUTUBE_PRIVACY", "unlisted")
    assert publish.settings(tmp_path)["privacy"] == "unlisted"
    monkeypatch.setenv("YOUTUBE_PRIVACY", "everyone")
    with pytest.raises(publish.PublishError):
        publish.settings(tmp_path)


def test_upload_success_sets_done(tmp_path):
    setup_job(tmp_path, sources=SOURCES)
    yt = FakeYouTube([{"id": "abc123"}])
    job = publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert (job["stage"], job["status"]) == ("publish", "done")
    assert job["outputs"]["youtube_video_id"] == "abc123"
    assert job["outputs"]["youtube_privacy"] == "private"
    assert rec(tmp_path)["status"] == "done"


def test_retries_server_errors_then_succeeds(tmp_path):
    setup_job(tmp_path)
    yt = FakeYouTube([http_error(503), ConnectionError("reset"), {"id": "zz"}])
    assert publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)["status"] == "done"


def test_api_error_sets_failed_with_log(tmp_path):
    setup_job(tmp_path)
    with pytest.raises(publish.PublishError):
        publish.publish_job(tmp_path, "job-0001", youtube=FakeYouTube([http_error(403)]), say=lambda m: None)
    r = rec(tmp_path)
    assert (r["stage"], r["status"]) == ("publish", "failed")
    assert "quotaExceeded" in r["logs"][-1]["message"] and r["logs"][-1]["level"] == "error"


def test_only_approved_jobs(tmp_path):
    setup_job(tmp_path, status="awaiting")
    with pytest.raises(publish.PublishError):
        publish.publish_job(tmp_path, "job-0001", youtube=FakeYouTube([{"id": "x"}]))
    assert rec(tmp_path)["status"] == "awaiting"   # untouched


def test_missing_token_fails_the_upload_not_earlier_stages(tmp_path):
    setup_job(tmp_path, stage="publish")
    with pytest.raises(publish.PublishError):
        publish.publish_job(tmp_path, "job-0001")
    r = rec(tmp_path)
    assert (r["stage"], r["status"]) == ("publish", "failed") and "--auth" in r["logs"][-1]["message"]


def test_missing_title_or_credit_line_fails(tmp_path):
    setup_job(tmp_path, script={"description": "d"})
    with pytest.raises(publish.PublishError, match="no title"):
        publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))
    with pytest.raises(publish.PublishError, match="credit_line"):
        publish.credit_lines([{"file": "x", "credit_required": True}])


def test_dry_run_changes_nothing(tmp_path, capsys):
    setup_job(tmp_path)
    before = (tmp_path / "jobs/job-0001.json").read_text()
    assert publish.main(["--job", "job-0001", "--dry-run", "--root", str(tmp_path)]) == 0
    assert '"privacyStatus": "private"' in capsys.readouterr().out
    assert (tmp_path / "jobs/job-0001.json").read_text() == before
