"""Offline tests for the dashboard: state rules, picks, HTTP guard, video ranges."""
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


def write(root, rel, data):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data))
    return p


def job(root, jid, stage, status, **kw):
    rec = {"id": jid, "topic": "t", "stage": stage, "status": status, "inputs": {}, "outputs": {},
           "logs": [], "checks": [], "created_at": "2026-12-14T00:00:00Z", **kw}
    write(root, f"jobs/{jid}.json", rec)
    return rec


def read(root, jid):
    return json.loads((root / "jobs" / f"{jid}.json").read_text())


CANDS = {"generated_as_of_et": "2026-12-14T16:00:00-05:00", "candidates": [
    {"rank": 1, "company": "Take-Two", "ticker": "TTWO", "move_percent": -9.4, "price": 210.15,
     "cause": "x", "cause_confirmed": True, "sources": [], "total_score": 80, "rejected": False},
    {"rank": 2, "company": "Rumor Co", "ticker": "RMR", "move_percent": 5, "rejected": True,
     "rejected_reason": "rumor"}]}


def test_approve_and_reject_rules(tmp_path):
    job(tmp_path, "job-0001", "review", "awaiting")
    job(tmp_path, "job-0002", "edit", "running")
    job(tmp_path, "job-0003", "review", "awaiting")
    assert server.approve(tmp_path, "job-0001")["status"] == "approved"
    assert read(tmp_path, "job-0001")["stage"] == "review"
    with pytest.raises(server.ActionError):
        server.approve(tmp_path, "job-0001")        # already approved
    with pytest.raises(server.ActionError):
        server.approve(tmp_path, "job-0002")        # not reviewed yet
    assert server.reject(tmp_path, "job-0003")["status"] == "rejected"
    with pytest.raises(server.ActionError):
        server.approve(tmp_path, "job-0003")        # rejected stays rejected


def test_failed_upload_vs_failed_stage(tmp_path):
    pub = job(tmp_path, "job-0001", "publish", "failed",
              logs=[{"time": "t", "level": "error", "message": "Upload failed: quota"}])
    early = job(tmp_path, "job-0002", "edit", "failed")
    v1, v2 = server.view_of(pub), server.view_of(early)
    assert v1["publish_failed"] and v1["can_approve"] and not v1["failed_earlier"]
    assert v1["last_error"] == "Upload failed: quota"
    assert v2["failed_earlier"] and not v2["can_approve"] and not v2["publish_failed"]
    rec = server.approve(tmp_path, "job-0001")       # retry
    assert (rec["stage"], rec["status"]) == ("publish", "approved")
    assert "retry" in rec["logs"][-1]["message"]
    with pytest.raises(server.ActionError):
        server.approve(tmp_path, "job-0002")


def test_pick_into_waiting_job(tmp_path):
    write(tmp_path, "data/research/2026-12-14/candidates.json", CANDS)
    job(tmp_path, "job-0004", "research", "awaiting")
    rec = server.pick(tmp_path, "2026-12-14", rank=1)
    assert rec["id"] == "job-0004"
    assert (rec["stage"], rec["status"]) == ("script", "queued")
    assert "research_done" in rec["timestamps"]
    topic = json.loads((tmp_path / "data/job-0004/topic.json").read_text())
    assert topic["ticker"] == "TTWO" and topic["move_percent"] == -9.4 and "rank" not in topic
    with pytest.raises(server.ActionError):
        server.pick(tmp_path, "2026-12-14", rank=1, job_id="job-0004")   # already picked


def test_pick_creates_job_and_refuses_bad_picks(tmp_path):
    write(tmp_path, "data/research/2026-12-14/candidates.json", CANDS)
    write(tmp_path, "data/research/2026-12-13/candidates.json", {**CANDS, "sample": True})
    job(tmp_path, "job-0002", "publish", "done")
    with pytest.raises(server.ActionError):
        server.pick(tmp_path, "2026-12-14", rank=2)   # rejected by researcher
    with pytest.raises(server.ActionError):
        server.pick(tmp_path, "2026-12-13", rank=1)   # sample data
    rec = server.pick(tmp_path, "2026-12-14", ticker="ttwo")
    assert rec["id"] == "job-0003" and rec["stage"] == "script"
    assert server.research_dates(tmp_path) == ["2026-12-14", "2026-12-13"]


@pytest.fixture
def live(tmp_path):
    srv = server.make_server(tmp_path, 0, auto_publish=False)
    port = srv.server_address[1]
    srv.RequestHandlerClass.port = port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield tmp_path, f"http://127.0.0.1:{port}"
    srv.shutdown()


def call(url, body=None, headers=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers=headers or {}, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


GOOD = {"Content-Type": "application/json", "X-Dashboard": "1"}


def test_http_guard_and_actions(live):
    root, base = live
    job(root, "job-0001", "review", "awaiting")
    code, body, _ = call(base + "/api/jobs")
    assert code == 200 and json.loads(body)["jobs"][0]["view"]["can_approve"]
    # a POST without the dashboard's header (as a form on another site would send) is refused
    assert call(base + "/api/jobs/job-0001/approve", {}, {"Content-Type": "application/json"})[0] == 403
    assert call(base + "/api/jobs/job-0001/approve", {}, {**GOOD, "Origin": "https://evil.example"})[0] == 403
    assert read(root, "job-0001")["status"] == "awaiting"
    code, body, _ = call(base + "/api/jobs/job-0001/approve", {}, GOOD)
    assert code == 200 and "publish.py" in json.loads(body)["message"]
    assert read(root, "job-0001")["status"] == "approved"
    assert call(base + "/api/jobs/job-0001/approve", {}, GOOD)[0] == 409
    assert call(base + "/api/jobs/..%2Fx/approve", {}, GOOD)[0] == 400   # bad id
    code, body, _ = call(base + "/")
    assert code == 200 and b"Shorts dashboard" in body


def test_video_range(live):
    root, base = live
    (root / "output").mkdir()
    (root / "output" / "job-0001.mp4").write_bytes(bytes(range(100)))
    code, body, h = call(base + "/video/job-0001.mp4", headers={"Range": "bytes=10-19"})
    assert code == 206 and body == bytes(range(10, 20)) and h["Content-Range"] == "bytes 10-19/100"
    code, body, _ = call(base + "/video/job-0001.mp4")
    assert code == 200 and len(body) == 100
    assert call(base + "/video/../../etc/passwd")[0] == 404


def test_local_approve_greys_out_at_the_youtube_upload_limit(tmp_path):
    """Mitch, 2026-12-19: every dashboard that uploads shows the limit and greys what would upload."""
    import datetime as dt
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rec = job(tmp_path, "job-0001", "review", "awaiting", outputs={"youtube_uploads": [now] * 6})
    lim = server.upload_limit(tmp_path, sister=None)
    assert lim["full"] and "6 of 6" in lim["reason"]
    with pytest.raises(server.ActionError, match="upload limit"):
        server.approve(tmp_path, "job-0001", sister=None)
    rec["outputs"]["youtube_preview"] = True                # approving a preview only sets the publish time: allowed
    write(tmp_path, "jobs/job-0001.json", rec)
    assert server.approve(tmp_path, "job-0001", sister=None)["status"] == "approved"
