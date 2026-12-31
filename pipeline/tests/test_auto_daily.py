"""The automatic daily video (Mitch, 2026-12-30): one at a time, 10 AM New York start, picks and approves by itself,
public at noon, purple on the dashboard, nothing to press."""
import datetime as dt
import json
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "dashboard"))
import flowstep  # noqa: E402
import issuebot  # noqa: E402
import jobrecord  # noqa: E402
import publish  # noqa: E402
import status_check  # noqa: E402

NY = ZoneInfo("America/New_York")


def at(h, m=0, day=30):
    return dt.datetime(2026, 12, day, h, m, tzinfo=NY)


def fresh(tmp_path):
    (tmp_path / "jobs").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "templates").mkdir()
    return tmp_path


def test_target_is_the_next_noon_that_leaves_time_to_build():
    cfg = issuebot.AUTO_DEFAULTS
    assert issuebot.auto_target(at(10, 2), cfg) == at(12, 0)            # 10:02 AM: today's noon, 2 hours away
    assert issuebot.auto_target(at(10, 45), cfg) == at(12, 0, day=31)   # under 1.5 hours left: tomorrow's noon
    assert issuebot.auto_target(at(19, 11), cfg) == at(12, 0, day=31)   # the evening start: tomorrow noon


def test_it_starts_at_8_am_for_the_same_days_noon(tmp_path):
    root = fresh(tmp_path)
    assert "too early" in issuebot.auto_start(root, now=at(7, 59))["why"]
    r = issuebot.auto_start(root, now=at(8, 0))
    assert r["result"] == "reserved"
    job = jobrecord.load(root, r["job"])
    assert jobrecord.mode(job) == "auto" and job["stage"] == "research"
    assert job["inputs"]["publish_target"] == "2026-12-30T17:00:00Z" and job["inputs"]["publish_day"] == "2026-12-30"
    again = issuebot.auto_start(root, now=at(8, 20))
    assert again["result"] == "skip" and "only one" in again["why"]
    assert issuebot.auto_start(root, force=True, now=at(8, 25))["result"] == "skip"   # even forced: never two at once


def test_late_start_still_builds_today_but_not_after_3_pm(tmp_path):
    root = fresh(tmp_path)
    assert issuebot.auto_start(root, now=at(15, 0))["result"] == "skip"
    r = issuebot.auto_start(root, now=at(11, 0))
    assert r["result"] == "reserved" and jobrecord.load(root, r["job"])["inputs"]["publish_day"] == "2026-12-30"


def test_a_finished_video_for_today_stops_a_second_one_and_tomorrow_starts_fresh(tmp_path):
    root = fresh(tmp_path)
    r = issuebot.auto_start(root, now=at(8, 2))
    j = jobrecord.load(root, r["job"])
    jobrecord.set_state(j, "publish", "done")
    j["outputs"]["youtube_publish_at"] = "2026-12-30T17:00:00Z"
    jobrecord.save(root, j)
    assert "already exists" in issuebot.auto_start(root, now=at(9, 8))["why"]
    assert issuebot.auto_start(root, now=at(8, 2, day=31))["result"] == "reserved"


def test_two_failed_attempts_for_a_day_stop_it_until_forced(tmp_path):
    root = fresh(tmp_path)
    for n in range(2):
        r = issuebot.auto_start(root, now=at(8 + n, 8))
        assert r["result"] == "reserved"
        j = jobrecord.load(root, r["job"])
        jobrecord.set_state(j, "research", "failed", "x", "error")
        jobrecord.save(root, j)
    assert "attempts" in issuebot.auto_start(root, now=at(10, 30))["why"]
    assert issuebot.auto_start(root, force=True, now=at(10, 30))["result"] == "reserved"


def test_time_bound_words_are_caught():
    script = {"title": "Oracle fell on Wednesday", "description": "today in markets", "scenes": [
        {"text": "Oracle is down today, right now at 113 dollars.", "narration": "Oracle closed lower on Wednesday."}]}
    assert issuebot.stale_words(script) == ["right now", "today"]
    assert issuebot.stale_words({"scenes": [{"text": "At the last close Oracle was down 1.2 percent."}]}) == []


def test_a_video_built_a_day_early_is_taken_back_when_its_stock_moved(tmp_path):
    root = fresh(tmp_path)
    (root / "data" / "job-0030").mkdir()
    jobrecord.write_json(root / "data/job-0030/topic.json", {"ticker": "ORCL", "price": 100.0})
    jobrecord.write_json(root / "jobs/job-0030.json", {
        "id": "job-0030", "stage": "publish", "status": "done", "inputs": {"mode": "auto", "publish_day": "2026-12-31"},
        "outputs": {"youtube_publish_at": "2026-12-31T17:00:00Z", "youtube_video_id": "abc"}, "logs": [], "checks": [],
        "created_at": "2026-12-30T23:00:00Z", "timestamps": {"review_awaiting": "2026-12-30T23:30:00Z"}})
    now = dt.datetime(2026, 12, 31, 15, 2, tzinfo=dt.timezone.utc)       # 10:02 AM New York
    gone = []
    assert issuebot.auto_fresh(root, now, price_of=lambda t: 100.5, unschedule=lambda r, j: gone.append(j)) == []
    assert gone == []                                                     # +0.5%: kept
    out = issuebot.auto_fresh(root, now, price_of=lambda t: 94.0, unschedule=lambda r, j: gone.append(j))
    assert out and out[0][0] == "job-0030" and "-6.0%" in out[0][1] and gone == ["job-0030"]
    j = jobrecord.load(root, "job-0030")
    assert j["status"] == "rejected" and j["outputs"]["stale_reason"]
    # the slot is free again: the next start builds a fresh one for the same noon (10:02 is early enough for today's noon)
    assert issuebot.auto_start(root, now=at(11, 35, day=31))["result"] == "reserved"


def test_freshness_never_takes_back_what_it_cannot_judge(tmp_path):
    root = fresh(tmp_path)
    jobrecord.write_json(root / "jobs/job-0031.json", {
        "id": "job-0031", "stage": "publish", "status": "done", "inputs": {"mode": "auto"},
        "outputs": {"youtube_publish_at": "2026-12-31T17:00:00Z"}, "logs": [], "checks": [], "created_at": "2026-12-30T23:00:00Z"})
    now = dt.datetime(2026, 12, 31, 15, 2, tzinfo=dt.timezone.utc)
    assert issuebot.auto_fresh(root, now, price_of=lambda t: 1 / 0, unschedule=lambda r, j: 1 / 0) == []


def test_the_auto_video_has_nothing_to_press():
    job = {"id": "job-0100", "stage": "research", "status": "awaiting", "inputs": {"mode": "auto"}, "outputs": {}}
    d = flowstep.daily_step(job)
    assert d["step"] == 2 and d["who"] == "pipeline" and d["allowed"] == []
    job.update(stage="review", status="awaiting")
    d = flowstep.daily_step(job)
    assert d["step"] == 4 and d["who"] == "pipeline" and d["allowed"] == []
    job.update(stage="review", status="failed")
    assert flowstep.daily_step(job)["allowed"] == []
    assert flowstep.refusal(job, "approve") and "automatic" in flowstep.refusal(job, "approve")
    assert status_check.job_actions(job) == [] and status_check.needs_you(job, "x/y") is None
    assert jobrecord.mode(job) == "auto"


def test_auto_approves_only_without_a_reviewer_fail(tmp_path, monkeypatch):
    root = fresh(tmp_path)
    r = issuebot.auto_start(root, now=at(10, 3))
    j = jobrecord.load(root, r["job"])
    jobrecord.set_state(j, "review", "awaiting")
    jobrecord.save(root, j)
    monkeypatch.setattr(issuebot, "review_fail_names", lambda job: ["overlap on scene 2"])
    res = issuebot.auto_approve(root, r["job"])
    assert res["result"] == "blocked"
    assert jobrecord.load(root, r["job"])["status"] == "failed"
    j = jobrecord.load(root, r["job"])
    jobrecord.set_state(j, "review", "awaiting")
    jobrecord.save(root, j)
    monkeypatch.setattr(issuebot, "review_fail_names", lambda job: [])
    assert issuebot.auto_approve(root, r["job"])["result"] == "approved"
    assert jobrecord.load(root, r["job"])["status"] == "approved"


def test_auto_approve_refuses_anyone_elses_video(tmp_path):
    root = fresh(tmp_path)
    jobrecord.write_json(root / "jobs/job-0007.json", {"id": "job-0007", "stage": "review", "status": "awaiting",
                                                        "inputs": {}, "outputs": {}, "logs": [], "checks": []})
    assert issuebot.auto_approve(root, "job-0007")["result"] == "refused"


SCHED = {"timezone": "America/New_York", "slot_minutes": 15, "max_per_anchor": 4}


def test_noon_when_on_time_a_few_minutes_out_when_late():
    now = dt.datetime(2026, 12, 30, 11, 40, tzinfo=NY).astimezone(dt.timezone.utc)
    assert publish.auto_publish_time(SCHED, now, set()) == dt.datetime(2026, 12, 30, 12, 0, tzinfo=NY).astimezone(dt.timezone.utc)
    late = dt.datetime(2026, 12, 30, 13, 10, tzinfo=NY).astimezone(dt.timezone.utc)
    t = publish.auto_publish_time(SCHED, late, set())
    assert dt.timedelta(minutes=3) <= t - late <= dt.timedelta(minutes=5)          # today, never tomorrow
    # another video already holds noon: this one takes 12:15, never within 15 minutes of it
    noon = dt.datetime(2026, 12, 30, 12, 0, tzinfo=NY).astimezone(dt.timezone.utc)
    assert publish.auto_publish_time(SCHED, now, {noon}) == noon + dt.timedelta(minutes=15)


def test_the_workflow_has_no_manual_step_and_is_wired_right():
    wf = yaml.safe_load((ROOT / ".github/workflows/auto-daily.yml").read_text())
    assert set(wf["jobs"]) == {"start", "research", "build", "publish"}
    text = (ROOT / ".github/workflows/auto-daily.yml").read_text()
    assert "issue_comment" not in text and "issuebot.py auto-pick" in text and "issuebot.py auto-approve" in text
    assert wf["jobs"]["publish"]["concurrency"]["group"] == "shorts-schedule"        # serial with every other publish
    assert wf["concurrency"]["group"] == "shorts-auto-daily"
    assert wf["env"]["ANTHROPIC_MODEL"] == "claude-sonnet-5-5"
    for name, job in wf["jobs"].items():
        assert any("tools/state.sh save" in s.get("run", "") for s in job["steps"]) or name == "start", name
    for name, job in wf["jobs"].items():
        for s in job["steps"]:
            assert s.get("run", "").count('"') % 2 == 0, f"{name}: {s.get('run')!r}"
    for job in wf["jobs"].values():
        for s in job["steps"]:
            if "claude -p" in s.get("run", ""):
                assert '--model "$ANTHROPIC_MODEL"' in s["run"] and "pipeline/claude_usage.py run" in s["run"]
    # the build prompt is the Daily build prompt (never drifts): same agents, same gates
    daily = (ROOT / ".github/workflows/daily-shorts.yml").read_text()
    for must in ("script-writer", "asset-finder", "never pass --no-music", "never pass --engine or --voice", "cover.py --job $JOB"):
        assert must in text and must in daily


def test_dashboard_knows_the_purple_type():
    html = (ROOT / "dashboard/status/index.html").read_text()
    for must in ('pg-auto', 'm-auto', '#b57bff', 'auto-daily.yml/dispatches', 'mode === "auto"'):
        assert must in html
    assert 'w.mode !== "instant"' not in html     # an auto video must never count as the Daily one
