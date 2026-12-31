"""The automatic daily video (Mitch, 2026-12-30): one at a time, 4:30 PM New York start (after the market close), picks and approves by itself,
public at 9 PM, purple on the dashboard, nothing to press."""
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


def test_target_is_the_next_9_pm_that_leaves_time_to_build():
    cfg = issuebot.AUTO_DEFAULTS
    assert issuebot.auto_target(at(16, 30), cfg) == at(21, 0)            # 4:30 PM: tonight's 9 PM, 4.5 hours away
    assert issuebot.auto_target(at(20, 0), cfg) == at(21, 0, day=31)     # under 1.5 hours left: tomorrow's 9 PM
    assert issuebot.auto_target(at(10, 0), cfg) == at(21, 0)


def test_it_starts_at_4_30_pm_for_the_same_days_9_pm(tmp_path):
    root = fresh(tmp_path)
    assert "too early" in issuebot.auto_start(root, now=at(16, 29))["why"]
    r = issuebot.auto_start(root, now=at(16, 30))
    assert r["result"] == "reserved"
    job = jobrecord.load(root, r["job"])
    assert jobrecord.mode(job) == "auto" and job["stage"] == "research"
    assert job["inputs"]["publish_target"] == "2026-12-31T02:00:00Z" and job["inputs"]["publish_day"] == "2026-12-30"
    again = issuebot.auto_start(root, now=at(16, 52))
    assert again["result"] == "skip" and "only one" in again["why"]
    assert issuebot.auto_start(root, force=True, now=at(17, 0))["result"] == "skip"   # even forced: never two at once


def test_late_start_still_builds_tonight_but_not_after_7_30_pm(tmp_path):
    root = fresh(tmp_path)
    assert issuebot.auto_start(root, now=at(19, 30))["result"] == "skip"
    r = issuebot.auto_start(root, now=at(19, 0))
    assert r["result"] == "reserved" and jobrecord.load(root, r["job"])["inputs"]["publish_day"] == "2026-12-30"


def test_a_finished_video_for_today_stops_a_second_one_and_tomorrow_starts_fresh(tmp_path):
    root = fresh(tmp_path)
    r = issuebot.auto_start(root, now=at(16, 32))
    j = jobrecord.load(root, r["job"])
    jobrecord.set_state(j, "publish", "done")
    j["outputs"]["youtube_publish_at"] = "2026-12-31T02:00:00Z"
    jobrecord.save(root, j)
    assert "already exists" in issuebot.auto_start(root, now=at(18, 5))["why"]
    assert issuebot.auto_start(root, now=at(16, 32, day=31))["result"] == "reserved"


def test_two_failed_attempts_for_a_day_stop_it_until_forced(tmp_path):
    root = fresh(tmp_path)
    for n in range(2):
        r = issuebot.auto_start(root, now=at(16 + n, 40))
        assert r["result"] == "reserved"
        j = jobrecord.load(root, r["job"])
        jobrecord.set_state(j, "research", "failed", "x", "error")
        jobrecord.save(root, j)
    assert "attempts" in issuebot.auto_start(root, now=at(18, 40))["why"]
    assert issuebot.auto_start(root, force=True, now=at(18, 40))["result"] == "reserved"


def test_weekends_and_holidays_are_not_trading_days_and_the_note_says_so(tmp_path):
    assert issuebot.market_open_on(dt.date(2026, 12, 31)) and not issuebot.market_open_on(dt.date(2027, 1, 1))
    assert not issuebot.market_open_on(dt.date(2027, 1, 2)) and not issuebot.market_open_on(dt.date(2027, 1, 3))
    root = fresh(tmp_path)
    r = issuebot.auto_start(root, now=at(16, 32))                               # Wednesday Dec 30: open
    assert "CLOSED" not in issuebot.auto_note(root, r["job"]) and "recency first" in issuebot.auto_note(root, r["job"])
    j = jobrecord.load(root, r["job"]); j["inputs"]["publish_day"] = "2027-01-01"; j["inputs"]["publish_weekday"] = "Friday January 1"
    jobrecord.save(root, j)
    note = issuebot.auto_note(root, r["job"])
    assert "CLOSED" in note and "never call an older close today's" in note


def test_time_bound_words_are_caught():
    script = {"title": "Oracle fell on Wednesday", "description": "tomorrow in markets", "scenes": [
        {"text": "Oracle is down today, right now at 113 dollars.", "narration": "Oracle closed lower on Wednesday."}]}
    assert issuebot.stale_words(script) == ["right now"]            # "today" is fine: made and public the same trading day
    assert issuebot.stale_words({"scenes": [{"text": "At the last close Oracle was down 1.2 percent."}]}) == []


def test_a_scheduled_video_is_taken_back_when_its_stock_moved(tmp_path):
    root = fresh(tmp_path)
    (root / "data" / "job-0030").mkdir()
    jobrecord.write_json(root / "data/job-0030/topic.json", {"ticker": "ORCL", "price": 100.0})
    jobrecord.write_json(root / "jobs/job-0030.json", {
        "id": "job-0030", "stage": "publish", "status": "done", "inputs": {"mode": "auto", "publish_day": "2026-12-30"},
        "outputs": {"youtube_publish_at": "2026-12-31T02:00:00Z", "youtube_video_id": "abc"}, "logs": [], "checks": [],
        "created_at": "2026-12-30T21:30:00Z", "timestamps": {"review_awaiting": "2026-12-30T22:45:00Z"}})
    now = dt.datetime(2026, 12, 31, 1, 35, tzinfo=dt.timezone.utc)       # 8:35 PM New York
    gone = []
    assert issuebot.auto_fresh(root, now, price_of=lambda t: 100.5, unschedule=lambda r, j: gone.append(j)) == []
    assert gone == []                                                     # +0.5%: kept
    out = issuebot.auto_fresh(root, now, price_of=lambda t: 94.0, unschedule=lambda r, j: gone.append(j))
    assert out and out[0][0] == "job-0030" and "-6.0%" in out[0][1] and gone == ["job-0030"]
    j = jobrecord.load(root, "job-0030")
    assert j["status"] == "rejected" and j["outputs"]["stale_reason"]
    # the slot is free again: a start before 7:30 PM builds a fresh one for the same 9 PM
    assert issuebot.auto_start(root, now=at(17, 0))["result"] == "reserved"


def test_freshness_never_takes_back_what_it_cannot_judge(tmp_path):
    root = fresh(tmp_path)
    jobrecord.write_json(root / "jobs/job-0031.json", {
        "id": "job-0031", "stage": "publish", "status": "done", "inputs": {"mode": "auto"},
        "outputs": {"youtube_publish_at": "2026-12-31T02:00:00Z"}, "logs": [], "checks": [], "created_at": "2026-12-30T21:30:00Z"})
    now = dt.datetime(2026, 12, 31, 1, 35, tzinfo=dt.timezone.utc)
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
    r = issuebot.auto_start(root, now=at(16, 33))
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


def test_9_pm_when_on_time_a_few_minutes_out_when_late():
    now = dt.datetime(2026, 12, 30, 20, 40, tzinfo=NY).astimezone(dt.timezone.utc)
    nine = dt.datetime(2026, 12, 30, 21, 0, tzinfo=NY).astimezone(dt.timezone.utc)
    assert publish.auto_publish_time(SCHED, now, set()) == nine
    late = dt.datetime(2026, 12, 30, 22, 10, tzinfo=NY).astimezone(dt.timezone.utc)
    t = publish.auto_publish_time(SCHED, late, set())
    assert dt.timedelta(minutes=3) <= t - late <= dt.timedelta(minutes=5)          # tonight, never tomorrow
    assert publish.auto_publish_time(SCHED, now, {nine}) == nine + dt.timedelta(minutes=15)   # never within 15 minutes of another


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


def test_the_button_never_starts_a_second_video(tmp_path):
    root = fresh(tmp_path)
    now = lambda h, m=0: at(h, m).astimezone(dt.timezone.utc)
    assert status_check.auto_button(root, now(16, 0))["why"] == "Starts by itself at 4:30 PM"        # too early: greyed
    ok = status_check.auto_button(root, now(16, 45))
    assert ok["ok"] and ok["public_at"] == "2026-12-31T02:00:00Z" and "9" in ok["public_et"]
    r = issuebot.auto_start(root, now=at(16, 45))
    j = jobrecord.load(root, r["job"]); jobrecord.set_state(j, "publish", "done"); jobrecord.save(root, j)
    assert status_check.auto_button(root, now(18, 0))["why"] == "Today's Auto video is already made"
    assert status_check.auto_button(root, now(20, 1))["ok"] is False                               # 8:01 PM: nothing, never tomorrow's
    assert issuebot.auto_start(root, force=True, now=at(20, 1))["result"] == "skip"
