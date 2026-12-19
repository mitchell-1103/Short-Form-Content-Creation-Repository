import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import status_check as sc  # noqa: E402

T = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
NOW = T("2026-12-16T13:00:00Z")


def run(event, started, status="completed", conclusion="success"):
    return {"trigger": event, "who": event, "status": status, "conclusion": conclusion, "started": started, "url": "u"}


def test_timer_not_due_yet_is_green():
    st, _ = sc.judge_timer([], T("2026-12-16T11:00:00Z"))
    assert st == "ok"


def test_timer_missed_is_red():
    st, d = sc.judge_timer([run("schedule", "2026-12-15T12:01:00Z")], NOW)
    assert st == "fail" and "did not start" in d


def test_manual_run_does_not_count_as_the_timer():
    st, _ = sc.judge_timer([run("workflow_dispatch", "2026-12-16T12:30:00Z")], NOW)
    assert st == "warn"  # skipped timer, covered by hand: not a clean pass


def test_timer_fired_and_passed():
    st, _ = sc.judge_timer([run("schedule", "2026-12-16T12:20:00Z")], NOW)
    assert st == "ok"
    st, _ = sc.judge_timer([run("schedule", "2026-12-16T12:20:00Z", conclusion="failure")], NOW)
    assert st == "fail"


def job(**o):
    return {"id": "job-1", "outputs": o}


def item(privacy="private", channel="C1", publish_at=None, published="2026-12-16T12:50:00Z"):
    return {"snippet": {"channelId": channel, "publishedAt": published},
            "status": {"privacyStatus": privacy, "uploadStatus": "processed", **({"publishAt": publish_at} if publish_at else {})}}


def states(res):
    return {k: s for k, s, _ in res}


def test_private_preview_ok_and_public_page_agrees():
    r = sc.judge_video(job(youtube_video_id="v", youtube_preview=True), item(), False, "C1", NOW)
    assert states(r) == {"onchannel": "ok", "visibility": "ok", "publicpage": "ok"}


def test_scheduled_future_private_ok():
    j = job(youtube_video_id="v", youtube_publish_at="2026-12-16T21:00:00Z")
    r = sc.judge_video(j, item(publish_at="2026-12-16T21:00:00Z"), False, "C1", NOW)
    assert states(r)["visibility"] == "ok"


def test_should_be_public_but_private_is_red():
    j = job(youtube_video_id="v", youtube_publish_at="2026-12-16T12:00:00Z")
    r = sc.judge_video(j, item("private"), False, "C1", NOW)
    assert states(r)["visibility"] == "fail"


def test_went_public_on_time_is_green():
    j = job(youtube_video_id="v", youtube_publish_at="2026-12-16T12:00:00Z")
    r = sc.judge_video(j, item("public"), True, "C1", NOW)
    assert states(r) == {"onchannel": "ok", "visibility": "ok", "publicpage": "ok"}


def test_public_page_disagreeing_with_api_is_red():
    r = sc.judge_video(job(youtube_video_id="v", youtube_preview=True), item("private"), True, "C1", NOW)
    assert states(r)["publicpage"] == "fail"


def test_wrong_channel_is_red():
    r = sc.judge_video(job(youtube_video_id="v", youtube_preview=True), item(channel="OTHER"), False, "C1", NOW)
    assert states(r)["onchannel"] == "fail"


def test_missing_video_within_window_is_amber_then_red():
    soon = job(youtube_video_id="v", youtube_uploaded_at="2026-12-16T12:55:00Z")
    late = job(youtube_video_id="v", youtube_uploaded_at="2026-12-16T12:00:00Z")
    assert states(sc.judge_video(soon, None, None, "C1", NOW))["onchannel"] == "warn"
    assert states(sc.judge_video(late, None, None, "C1", NOW))["onchannel"] == "fail"


def test_github_unreachable_is_unknown_not_green():
    def boom(*a, **k):
        raise OSError("down")
    out, runs = sc.github_checks("o/r", None, NOW, fetch=boom)
    assert {c["state"] for c in out} == {"unknown"} and runs == []


def test_no_youtube_sign_in_is_unknown():
    out = sc.youtube_checks([], NOW, None)
    assert out[0]["state"] == "unknown"


def test_overall_worst_wins_and_unknown_is_not_green():
    assert sc.overall([{"state": "ok"}, {"state": "unknown"}]) == "unknown"
    assert sc.overall([{"state": "ok"}, {"state": "fail"}, {"state": "warn"}]) == "fail"


def test_build_report_end_to_end(tmp_path: Path):
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "job-0001.json").write_text(json.dumps(
        {"id": "job-0001", "topic": "T", "stage": "review", "status": "awaiting", "created_at": "2026-12-16T12:30:00Z",
         "outputs": {"github_issue": 7}}))
    fetch = lambda repo, path, *a, **k: [] if "/issues" in path else {"workflow_runs": [{"id": 1, "event": "schedule", "status": "completed", "conclusion": "success",
                                                "run_started_at": "2026-12-16T12:20:00Z", "html_url": "u"}]}
    rep = sc.build_report(tmp_path, "o/r", NOW, fetch=fetch)
    assert rep["jobs"][0]["needs_you"].startswith("Watch") and rep["jobs"][0]["issue_url"].endswith("/issues/7")
    assert rep["overall"] != "ok"  # no YouTube sign-in and no preview: honest grey/amber, never green


def test_api_public_but_page_unconfirmed_is_amber_not_red():
    j = job(youtube_video_id="v", youtube_publish_at="2026-12-16T12:00:00Z")
    assert states(sc.judge_video(j, item("public"), False, "C1", NOW))["publicpage"] == "guess"


def test_oembed_tries_watch_url_then_shorts_and_unknown_on_odd_errors():
    import io
    import urllib.error
    seen = []

    class Ok:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(req, timeout=0):
        seen.append(req.full_url)
        if "watch" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 404, "nf", {}, io.BytesIO())
        return Ok()
    assert sc.oembed_public("v", opener) is True and "watch" in seen[0] and "shorts" in seen[1]

    def limited(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 429, "slow", {}, io.BytesIO())
    assert sc.oembed_public("v", limited) is None


def test_only_direct_checks_can_be_red():
    c = sc.check("x", "g", "l", "fail", "bad", "s", NOW, confidence="indirect")
    assert c["state"] == "warn" and "not proven" in c["detail"] and c["confidence"] == "indirect"
    assert sc.check("x", "g", "l", "fail", "bad", "s", NOW)["state"] == "fail"


def test_public_page_check_is_never_red():
    j = job(youtube_video_id="v", youtube_preview=True)
    yt = FakeYT()
    out = sc.youtube_checks([dict(j, id="job-1")], NOW, yt, None, oembed=lambda v: True)
    page = [c for c in out if c["id"].endswith(":publicpage")][0]
    assert page["state"] == "warn" and page["confidence"] == "indirect"


class FakeYT:
    def channels(self):
        return self
    def videos(self):
        return self
    def list(self, **k):
        self.k = k
        return self
    def execute(self):
        if "mine" in self.k:
            return {"items": [{"id": "C1", "snippet": {"title": "T", "customUrl": "@h"}}]}
        return {"items": [dict(item("private"), id="v")]}


def test_pick_issue_checks():
    due_ok = T("2026-12-16T13:00:00Z")
    runs = [run("schedule", "2026-12-16T12:20:00Z")]
    mk = lambda issues: (lambda *a, **k: {"x": 1} if False else issues)
    ok = sc.issue_check("o/r", None, due_ok, runs, mk([{"number": 5, "created_at": "2026-12-16T12:25:00Z", "html_url": "u"}]))
    assert ok["state"] == "ok"
    bad = sc.issue_check("o/r", None, due_ok, runs, mk([{"number": 4, "created_at": "2026-12-15T12:25:00Z"}]))
    assert bad["state"] == "fail"
    nocron = sc.issue_check("o/r", None, due_ok, [], mk([]))
    assert nocron["state"] == "warn"


def test_job_stage_and_review_lights_are_indirect():
    j = {"id": "job-1", "stage": "edit", "status": "failed", "outputs": {}, "logs": [{"level": "error", "message": "boom"}],
         "checks": [{"check": "safe zone", "result": "fail"}, {"check": "len", "ok": True}]}
    out = sc.job_checks([j], NOW)
    assert [c["id"] for c in out] == ["jobstage", "review"]
    assert all(c["state"] == "warn" and c["confidence"] == "indirect" for c in out)
    stuck = {"id": "j", "stage": "assets", "status": "running", "outputs": {}, "timestamps": {"assets_running": "2026-12-16T09:00:00Z"}}
    assert "stuck" in sc.job_checks([stuck], NOW)[0]["detail"]


def test_cron_skipped_but_run_by_hand_is_amber_not_red():
    st, d = sc.judge_timer([run("workflow_dispatch", "2026-12-16T22:25:00Z")], T("2026-12-16T23:00:00Z"))
    assert st == "warn" and "skipped" in d and sc.timer_word(st, d) == "SKIPPED"


def test_api_public_page_unconfirmed_is_a_pink_guess_without_fix():
    j = job(youtube_video_id="v", youtube_publish_at="2026-12-16T12:00:00Z")
    r = sc.judge_video(j, item("public"), False, "C1", NOW)
    assert states(r)["publicpage"] == "guess"
    c = sc.check("p", "g", "l", "guess", "d", "s", NOW, fix="x", confidence="estimate")
    assert "fix" not in c and sc.overall([{"state": "ok"}, {"state": "guess"}]) == "guess"


def test_pick_candidates_and_actions(tmp_path: Path):
    d = tmp_path / "data" / "research" / "2026-12-16"
    d.mkdir(parents=True)
    (d / "candidates.json").write_text(json.dumps({"candidates": [
        {"rank": 2, "company": "B", "ticker": "B", "total_score": 5, "hook_idea": "h"},
        {"rank": 1, "company": "A", "ticker": "A", "total_score": 9, "cause_confirmed": True},
        {"rank": 3, "company": "X", "ticker": "X", "rejected": True}]}))
    j = {"id": "job-9", "stage": "research", "status": "awaiting", "inputs": {"research_date": "2026-12-16"}, "outputs": {"github_issue": 8}}
    row = sc.job_rows([j], "o/r", tmp_path)[0]
    assert row["actions"] == ["pick"] and row["issue"] == 8
    assert [c["rank"] for c in row["candidates"]] == [1, 2] and row["candidates"][0]["recommended"]
    assert sc.job_actions({"stage": "review", "status": "awaiting"}) == ["approve", "reject"]
    assert sc.job_actions({"stage": "edit", "status": "failed"}) == ["retry"]
    assert sc.job_actions({"stage": "publish", "status": "done"}) == []


def test_current_job_step_and_title(tmp_path: Path):
    (tmp_path / "jobs").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "job-0002.json").write_text(json.dumps({"title": "Why did Nvidia just drop?"}))
    (tmp_path / "jobs" / "job-0002.json").write_text(json.dumps(
        {"id": "job-0002", "topic": "Nvidia", "stage": "review", "status": "awaiting", "created_at": "2026-12-16T00:00:00Z",
         "timestamps": {"script_queued": "2026-12-15T23:53:36Z", "review_awaiting": "2026-12-16T00:00:18Z"},
         "outputs": {"github_issue": 59}}))
    rep = sc.build_report(tmp_path, "o/r", NOW, fetch=lambda repo, path, *a, **k: [] if "/issues" in path else {"workflow_runs": []})
    cur = rep["current"]
    assert cur["job"] == "job-0002" and cur["step"] == 4 and cur["who"] == "you" and cur["title"].startswith("Why did Nvidia")
    assert cur["allowed"] == ["approve", "reject", "cancel", "restart_topic", "restart_all"] and cur["typical_build_min"] == 7 and cur["issue"] == 59


def test_publish_time_follows_what_youtube_says(tmp_path: Path):
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "job-0002.json").write_text(json.dumps(
        {"id": "job-0002", "topic": "Nvidia", "stage": "publish", "status": "done", "created_at": "2026-12-16T00:00:00Z",
         "outputs": {"github_issue": 59, "youtube_video_id": "v", "youtube_privacy": "private",
                     "youtube_publish_at": "2026-12-16T21:00:00Z", "youtube_uploaded_at": "2026-12-16T00:00:34Z"}}))

    class YT(FakeYT):
        def execute(self):
            if "mine" in self.k:
                return super().execute()
            return {"items": [dict(item("private"), id="v", status={"privacyStatus": "private", "uploadStatus": "processed",
                                                                    "publishAt": "2026-12-17T01:30:00Z"})]}
    rep = sc.build_report(tmp_path, "o/r", NOW, yt=YT(), oembed=lambda v: True, fetch=lambda repo, path, *a, **k: [] if "/issues" in path else {"workflow_runs": []})
    cur = rep["current"]
    assert cur["publish_at"] == "2026-12-17T01:30:00Z" and cur["publish_at_source"] == "youtube" and cur["step"] == 6
    # the record disagrees with YouTube, so the visibility light says so
    assert any("publish time" in c["detail"] for c in rep["checks"] if c["id"].endswith(":visibility"))


def _jobs_dir(tmp_path: Path, **by_id):
    (tmp_path / "jobs").mkdir()
    for i, kw in by_id.items():
        (tmp_path / "jobs" / f"job-000{i[1:]}.json").write_text(json.dumps(dict(
            {"id": f"job-000{i[1:]}", "topic": f"T{i[1:]}", "created_at": f"2026-12-1{i[1:]}T00:00:00Z"}, **kw)))


PUBLIC = dict(stage="publish", status="done", outputs={"youtube_video_id": "g", "youtube_publish_at": "2026-12-15T20:00:00Z", "youtube_privacy": "private"})
CANCELLED = dict(stage="publish", status="rejected", outputs={"cancelled_at": "2026-12-16T01:02:01Z"},
                 checks=[{"check": "hook visible", "result": "fail"}])
REJECTED = dict(stage="review", status="rejected", outputs={}, checks=[{"check": "hook visible", "result": "fail"}])
NO_RUN = lambda repo, path, *a, **k: [] if "/issues" in path else {"workflow_runs": []}
RUN = lambda repo, path, *a, **k: [] if "/issues" in path else {"workflow_runs": [
    {"id": 9, "event": "workflow_dispatch", "status": "in_progress", "run_started_at": "2026-12-16T01:02:08Z"}]}


def _report(tmp_path, fetch):
    return sc.build_report(tmp_path, "o/r", NOW, fetch=fetch, oembed=lambda v: True)


def test_idle_after_reject_is_step_zero_and_no_tiles_for_the_rejected_job(tmp_path: Path):
    _jobs_dir(tmp_path, j1=PUBLIC, j2=CANCELLED, j3=REJECTED)
    rep = _report(tmp_path, NO_RUN)
    assert rep["current"] is None and rep["last_video"] is None
    assert not [c for c in rep["checks"] if c["state"] in ("warn", "fail") and c["id"] in ("jobstage", "review")]
    assert not any("job-0002" in c["label"] or "job-0003" in c["label"] for c in rep["checks"])


def test_idle_after_cancel_is_step_zero(tmp_path: Path):
    _jobs_dir(tmp_path, j1=PUBLIC, j2=CANCELLED)
    rep = _report(tmp_path, NO_RUN)
    assert rep["current"] is None and not any("job-0002" in c["label"] for c in rep["checks"])


def test_step_8_owns_the_bar_only_when_that_job_is_the_newest(tmp_path: Path):
    _jobs_dir(tmp_path, j1=PUBLIC)
    rep = _report(tmp_path, NO_RUN)
    assert rep["current"]["job"] == "job-0001" and rep["current"]["step"] == 8
    assert not [c for c in rep["checks"] if c["id"] in ("jobstage", "review")]    # nothing about a finished job


def test_new_run_active_beats_the_step_8_job(tmp_path: Path):
    _jobs_dir(tmp_path, j1=PUBLIC)
    rep = _report(tmp_path, RUN)
    assert rep["current"] is None and rep["last_video"]["job"] == "job-0001"


def test_newer_job_in_progress_wins_and_hides_the_old_pin_reminder(tmp_path: Path):
    _jobs_dir(tmp_path, j1=PUBLIC, j2=dict(stage="research", status="awaiting", inputs={"research_date": "2026-12-16"}, outputs={}))
    rep = _report(tmp_path, RUN)
    assert rep["current"]["job"] == "job-0002" and rep["last_video"] is None


def test_preview_step_carries_the_upload_time(tmp_path: Path):
    _jobs_dir(tmp_path, j1=dict(stage="review", status="awaiting", outputs={"youtube_video_id": "g", "youtube_preview": True,
                                                                        "youtube_uploaded_at": "2026-12-16T12:33:00Z"}))
    cur = _report(tmp_path, NO_RUN)["current"]
    assert cur["step"] == 4 and cur["uploaded_at"] == "2026-12-16T12:33:00Z"


def test_step_8_carries_the_exact_comment_to_copy(tmp_path: Path):
    _jobs_dir(tmp_path, j1=dict(PUBLIC, logs=[{"message": "First comment to pin in YouTube Studio: Will Nvidia answer this week?"}]))
    cur = _report(tmp_path, NO_RUN)["current"]
    assert cur["step"] == 8 and cur["first_comment"] == "Will Nvidia answer this week?"
    assert cur["studio_comments_url"] == "https://studio.youtube.com/video/g/comments"
    (tmp_path / "x").mkdir()
    _jobs_dir(tmp_path / "x", j1=dict(PUBLIC, outputs=dict(PUBLIC["outputs"], packaging={"first_comment": "From the record"})))
    assert _report(tmp_path / "x", NO_RUN)["current"]["first_comment"] == "From the record"


def test_chat_block_idle_pick_and_preview(tmp_path: Path):
    _jobs_dir(tmp_path, j1=PUBLIC)
    c = _report(tmp_path, NO_RUN)["chat"]          # only the pin-comment is left: a new run may start
    assert c["idle"] and c["step"] == 8 and c["active_runs"] == 0
    (tmp_path / "x").mkdir()
    _jobs_dir(tmp_path / "x", j1=dict(stage="research", status="awaiting", inputs={"research_date": "2026-12-16"}, outputs={}))
    c = _report(tmp_path / "x", NO_RUN)["chat"]
    assert not c["idle"] and c["step"] == 2 and c["commands"][0] == "pick N"
    (tmp_path / "y").mkdir()
    _jobs_dir(tmp_path / "y", j1=dict(stage="review", status="awaiting", outputs={"youtube_preview": True, "youtube_url": "https://youtu.be/p"}))
    c = _report(tmp_path / "y", NO_RUN)["chat"]
    assert c["step"] == 4 and c["preview_link"] == "https://youtu.be/p" and "approve 6pm" in c["commands"]
    assert _report(tmp_path / "y", RUN)["chat"]["active_runs"] >= 0


def test_chat_upcoming_and_eta(tmp_path: Path):
    j = dict(PUBLIC, outputs=dict(PUBLIC["outputs"], youtube_publish_at="2026-12-17T21:00:00Z", youtube_preview=False))
    _jobs_dir(tmp_path, j1=dict(j, status="done", stage="publish"))
    c = _report(tmp_path, NO_RUN)["chat"]
    kinds = [e["kind"] for e in c["upcoming"]]
    assert "run" in kinds and "go_public" in kinds
    gp = next(e for e in c["upcoming"] if e["kind"] == "go_public")
    assert gp["et"].endswith("ET") and gp["in"]
    assert [e["at"] for e in c["upcoming"]] == sorted(e["at"] for e in c["upcoming"])


# ---- the "Last workflow run" light must never be red for a run that did nothing (Mitch, 2026-12-16) ----
def _gh(runs, jobs=None):
    def fetch(repo, path, token=None):
        if "/jobs" in path:
            return {"jobs": jobs or []}
        if "/issues" in path:
            return []
        return {"workflow_runs": runs}
    return fetch


def _api_run(id_, event, status="completed", conclusion="success", at="2026-12-16T12:00:00Z"):
    return {"id": id_, "event": event, "status": status, "conclusion": conclusion, "run_started_at": at, "created_at": at,
            "html_url": f"https://x/{id_}"}


def _last(runs, jobs=None):
    out, _ = sc.github_checks("o/r", None, NOW, fetch=_gh(runs, jobs))
    return next(c for c in out if c["id"] == "lastrun")


def test_a_fully_skipped_comment_run_is_not_a_failure():   # a comment on a pull request is reported as issue_comment
    c = _last([_api_run(3, "issue_comment", conclusion="skipped", at="2026-12-16T15:47:00Z")])
    assert c["state"] == "ok" and "skipped" in c["detail"]


def test_skipped_runs_are_passed_over_to_the_last_real_run():
    runs = [_api_run(3, "issue_comment", conclusion="skipped", at="2026-12-16T15:47:00Z"), _api_run(2, "schedule", at="2026-12-16T12:00:00Z")]
    c = _last(runs)
    assert c["state"] == "ok" and c["run_id"] == 2


def test_a_cancelled_run_is_not_a_failure():
    assert _last([_api_run(4, "workflow_dispatch", conclusion="cancelled")])["state"] == "ok"


def test_a_real_failure_is_still_red_and_says_what_to_do():
    jobs = [{"name": "build", "steps": [{"name": "Private preview on YouTube", "conclusion": "failure"}]}]
    c = _last([_api_run(5, "workflow_dispatch", conclusion="failure")], jobs)
    assert c["state"] == "fail" and "Private preview on YouTube" in c["detail"] and c["run_id"] == 5
    assert "retry" in c["fix"] and "red step" not in c["fix"]


def test_a_running_run_is_amber_and_says_wait():
    c = _last([_api_run(6, "workflow_dispatch", status="in_progress", conclusion=None)])
    assert c["state"] == "warn" and "Wait" in c["fix"]


def test_a_cancelled_auto_run_is_amber_not_red():
    st, d = sc.judge_timer([{"trigger": "schedule", "started": "2026-12-16T12:20:00Z", "status": "completed", "conclusion": "cancelled"}], NOW)
    assert st == "warn" and sc.timer_word(st, d) == "CANCELLED"


def test_no_light_says_open_the_run_read_the_red_step():
    for w in ("MISSED", "SKIPPED", "RUNNING", "CANCELLED", "FAILED"):
        assert "red step" not in sc.TIMER_FIX[w]
    assert "retry" in sc.run_fix(None) and "Start research" in sc.run_fix("research > Research (researcher agent)")


def test_backup_starter_dispatch_right_after_7am_is_todays_run():
    now = T("2026-12-16T13:00:00Z")
    st, d = sc.judge_timer([run("workflow_dispatch", "2026-12-16T12:07:30Z")], now)
    assert st == "ok" and "backup" in d and sc.timer_word(st, d) == "BACKUP OK"
    st, d = sc.judge_timer([run("workflow_dispatch", "2026-12-16T12:07:30Z", conclusion="failure")], now)
    assert st == "fail" and "backup start" in d      # a real failure is still red
    st, d = sc.judge_timer([run("workflow_dispatch", "2026-12-16T12:07:30Z", status="in_progress", conclusion=None)], now)
    assert st == "warn" and sc.timer_word(st, d) == "RUNNING"
    st, d = sc.judge_timer([run("workflow_dispatch", "2026-12-16T12:45:00Z")], now)
    assert st == "warn"      # too late to be the backup starter: still "covered by hand"


def test_cron_run_wins_over_backup_and_pick_issue_accepts_backup_run():
    st, d = sc.judge_timer([run("schedule", "2026-12-16T12:03:00Z"), run("workflow_dispatch", "2026-12-16T12:07:00Z")], T("2026-12-16T13:00:00Z"))
    assert st == "ok" and "auto-run" in d
    mk = lambda issues: (lambda *a, **k: issues)
    r = sc.issue_check("o/r", None, T("2026-12-16T13:00:00Z"), [run("workflow_dispatch", "2026-12-16T12:07:30Z")], mk([]))
    assert r["state"] == "fail"      # backup run passed but opened no pick issue: same rule as the cron run


# ---- No false alarms: today's research is judged by its outcome (2026-12-16, after the 3:34 PM late-run red tiles) ----
JOB_TODAY = {"id": "job-0005", "created_at": "2026-12-16T13:05:00Z", "stage": "review", "status": "awaiting",
             "outputs": {"github_issue": 83}}
LATE = T("2026-12-16T23:40:00Z")


def test_todays_job_makes_the_7am_tile_green_even_after_a_failed_late_run():
    runs = [run("schedule", "2026-12-16T20:34:00Z", conclusion="failure")]
    st, d = sc.judge_timer(runs, LATE, sc.todays_job([JOB_TODAY], LATE))
    assert st == "ok" and "job-0005" in d and sc.timer_word(st, d) == "DONE"
    st, d = sc.judge_timer(runs, LATE, None)   # no job: the same failed run is still red
    assert st == "fail"


def test_todays_job_needs_research_finished_and_to_be_from_today():
    running = dict(JOB_TODAY, stage="research", status="running")
    assert sc.todays_job([running], LATE) is None
    assert sc.todays_job([dict(JOB_TODAY, created_at="2026-12-15T13:05:00Z")], LATE) is None
    assert sc.todays_job([dict(JOB_TODAY, stage="research", status="awaiting")], LATE)["id"] == "job-0005"


def test_late_duplicate_research_failure_is_not_red_and_never_says_start_research():
    fetch = lambda repo, path, token: ({"workflow_runs": [{"id": 9, "event": "schedule", "status": "completed", "conclusion": "failure",
                                                           "run_started_at": "2026-12-16T20:34:00Z", "html_url": "u"}]} if "/runs?" in path else
                                      {"jobs": [{"name": "research", "steps": [{"name": "Open the pick issue", "conclusion": "failure"}]}]} if "/jobs" in path else [])
    out, _ = sc.github_checks("o/r", None, LATE, fetch, jobs=[JOB_TODAY])
    by = {c["id"]: c for c in out}
    assert by["lastrun"]["state"] == "ok" and "duplicate" in by["lastrun"]["detail"] and not by["lastrun"].get("fix")
    assert by["timer"]["state"] == "ok"
    assert by["issue"]["state"] == "ok" and "#83" in by["issue"]["detail"]


def test_real_build_failure_stays_red_and_fix_is_step_aware():
    assert "Start research now" not in sc.run_fix("research > Open the pick issue", JOB_TODAY)
    assert "Start research now" in sc.run_fix("research > Open the pick issue", None)
    assert "retry" in sc.run_fix("build > Build the video", JOB_TODAY)
    fetch = lambda repo, path, token: ({"workflow_runs": [{"id": 9, "event": "workflow_dispatch", "status": "completed", "conclusion": "failure",
                                                           "run_started_at": "2026-12-16T20:34:00Z", "html_url": "u"}]} if "/runs?" in path else
                                      {"jobs": [{"name": "build", "steps": [{"name": "Build the video", "conclusion": "failure"}]}]} if "/jobs" in path else [])
    out, _ = sc.github_checks("o/r", None, LATE, fetch, jobs=[JOB_TODAY])
    assert {c["id"]: c for c in out}["lastrun"]["state"] == "fail"


def test_no_fix_ever_says_start_research_while_todays_job_is_in_flight():
    cur = {"job": "job-0005", "step": 4, "who": "you", "label": "Preview ready", "title": "Tesla"}
    bad = "Tap 'Start research now' (top bar) to run research again"
    g = sc.guard_fix(bad, cur, JOB_TODAY)
    assert "Start research now" not in g.replace("Starting research now", "") and g.startswith("Nothing")
    assert sc.guard_fix(bad, None, None) == bad                                   # idle: the advice is right
    assert sc.guard_fix(bad, dict(cur, job="job-0001"), JOB_TODAY) == bad        # a different (old) job is in review: still right
    for step in (2, 3, 4, 5, 6, 7):
        assert sc.guard_fix(bad, dict(cur, step=step), JOB_TODAY).startswith("Nothing")
    assert sc.guard_fix(bad, dict(cur, step=8), JOB_TODAY) == bad                 # only the pin-comment is left: new research is fine


# ---- To-do items that close themselves (done_when rules) ----
def _todo_root(tmp_path, items):
    d = tmp_path / "dashboard" / "status"
    d.mkdir(parents=True)
    (d / "todo.json").write_text(json.dumps({"items": items}))
    return tmp_path


def test_todo_rules_close_items_and_manual_items_stay(tmp_path):
    root = _todo_root(tmp_path, [
        {"id": "a", "what": "x", "done_when": {"type": "workflow_success", "workflow": "verify-cancel.yml"}},
        {"id": "b", "what": "x", "done_when": {"type": "daily_run_since", "at": "2026-12-17T12:00:00Z"}},
        {"id": "c", "what": "x", "done_when": {"type": "chatterbox_build", "since": "2026-12-17T00:00:00Z"}},
        {"id": "d", "what": "x", "done_when": {"type": "job_public", "publish_between": ["2026-12-17T20:30:00Z", "2026-12-17T21:30:00Z"]}},
        {"id": "manual", "what": "no rule"}])
    fetch = lambda repo, path, token: {"workflow_runs": [{"run_started_at": "2026-12-17T01:00:00Z"}]}
    runs = [run("workflow_dispatch", "2026-12-17T12:07:00Z")]
    jobs = [{"id": "job-0007", "created_at": "2026-12-17T12:30:00Z", "outputs": {"packaging": {"voice": "bm_george"}, "youtube_publish_at": "2026-12-17T21:00:00Z"}}]
    done = sc.todo_done(root, "o/r", None, T("2026-12-17T22:00:00Z"), runs, jobs, {"job-0007": "public"}, fetch)
    assert set(done) == {"a", "b", "c", "d"} and "manual" not in done


def test_todo_rules_stay_open_when_the_check_is_not_met_or_fails(tmp_path):
    root = _todo_root(tmp_path, [
        {"id": "a", "what": "x", "done_when": {"type": "workflow_success", "workflow": "verify-cancel.yml"}},
        {"id": "b", "what": "x", "done_when": {"type": "daily_run_since", "at": "2026-12-17T12:00:00Z"}},
        {"id": "c", "what": "x", "done_when": {"type": "chatterbox_build", "since": "2026-12-17T00:00:00Z"}},
        {"id": "d", "what": "x", "done_when": {"type": "job_public", "publish_between": ["2026-12-17T20:30:00Z", "2026-12-17T21:30:00Z"]}},
        {"id": "e", "what": "x", "done_when": {"type": "nonsense"}}])
    def boom(repo, path, token):
        raise OSError("down")
    runs = [run("workflow_dispatch", "2026-12-16T12:07:00Z"), run("workflow_dispatch", "2026-12-17T12:07:00Z", conclusion="cancelled")]
    jobs = [{"id": "job-0007", "created_at": "2026-12-17T12:30:00Z", "outputs": {"packaging": {"voice": "am_michael"}, "youtube_publish_at": "2026-12-17T21:00:00Z"}}]
    assert sc.todo_done(root, "o/r", None, T("2026-12-17T22:00:00Z"), runs, jobs, {"job-0007": "private"}, boom) == {}
    assert sc.todo_done(tmp_path / "missing", "o/r", None, T("2026-12-17T22:00:00Z"), runs, jobs, {}, boom) == {}


def test_workflows_lists_every_video_on_its_way_for_the_menu(tmp_path):
    import status_check as sc
    jobs = [{"id": "job-0007", "stage": "research", "status": "awaiting", "outputs": {}},
            {"id": "job-0006", "stage": "review", "status": "awaiting", "outputs": {}},
            {"id": "job-0005", "stage": "publish", "status": "done", "outputs": {"youtube_publish_at": "2099-01-01T21:00:00Z"}},
            {"id": "job-0004", "stage": "review", "status": "rejected", "outputs": {"cancelled_at": "x"}}]
    rows = [{"title": j["id"]} for j in jobs]
    ws = sc.workflows(jobs, rows)
    assert [(w["job"], w["step"]) for w in ws] == [("job-0007", 2), ("job-0006", 4), ("job-0005", 6)]
    assert sc.pick_current(jobs, rows)[0]["job"] == "job-0007"         # the default stays the newest
    lim = sc._limits(tmp_path, jobs, {}, None)
    assert {k: v for k, v in lim.items() if k != "uploads"} == {"max_active": 3, "active": 2, "upload_budget": 6}
    assert lim["uploads"]["budget"] == 6 and lim["uploads"]["used"] == 0 and lim["uploads"]["blocked"] is False   # the scheduled video takes no slot


def test_scheduled_daily_always_listed_when_no_daily_video_is_on_its_way():
    """Mitch 2026-12-17: the menu showed only the Live videos, no Daily. Today's Daily was rejected, tomorrow's hadn't started."""
    import datetime as dt
    import status_check as sc
    now = dt.datetime(2026, 12, 18, 2, 55, tzinfo=dt.timezone.utc)
    live = [{"job": "job-0006", "mode": "instant"}]
    sd = sc.scheduled_daily(live, now)
    assert sd["mode"] == "daily" and sd["at"].startswith("2026-12-18T12:00")
    assert sc.scheduled_daily([], now)["at"].startswith("2026-12-18T12:00")
    assert sc.scheduled_daily(live + [{"job": "job-0008", "mode": "daily"}], now) is None   # a real Daily replaces it
    late = dt.datetime(2026, 12, 18, 13, 0, tzinfo=dt.timezone.utc)
    assert sc.scheduled_daily(live, late)["at"].startswith("2026-12-19T12:00")


def test_dashboard_never_shows_question_mark_workflow_number():
    from pathlib import Path
    html = (Path(__file__).resolve().parents[2] / "dashboard/status/index.html").read_text(encoding="utf-8")
    assert "W?" not in html and 'W${n > 0 ? n : "?"}' not in html
    assert "scheduled_daily" in html
    assert "__newd" in html and "window.newDaily" in html   # a Daily can always be started from the menu


def test_typical_build_ignores_a_rebuild_days_later():
    """Mitch saw 'the last build took about 112 min': one odd job (rebuilt later) must not set the estimate."""
    from pipeline.status_check import typical_build_minutes
    J = lambda a, b: {"timestamps": {"script_queued": a, "review_awaiting": b}}
    jobs = [J("2026-12-16T10:00:00Z", "2026-12-16T11:52:00Z"), J("2026-12-15T10:00:00Z", "2026-12-15T10:14:00Z"),
            J("2026-12-14T10:00:00Z", "2026-12-14T10:16:00Z"), J("2026-12-13T10:00:00Z", "2026-12-13T10:12:00Z")]
    assert typical_build_minutes(jobs) == 14
    assert typical_build_minutes([J("2026-12-16T10:00:00Z", "2026-12-16T11:52:00Z")]) is None


def test_build_time_uses_the_runs_own_start_when_it_has_one():
    """A retry: script queued 12:24, ready 13:10 (46 min incl. Mitch's wait). The run stamped build_started 13:01."""
    ts = {"script_queued": "2026-12-16T12:24:00Z", "edit_failed": "2026-12-16T12:40:00Z", "review_awaiting": "2026-12-16T13:10:00Z"}
    assert sc.typical_build_minutes([{"timestamps": ts}]) == 46
    assert sc.typical_build_minutes([{"timestamps": {**ts, "build_started": "2026-12-16T13:01:00Z"}}]) == 9


def test_public_early_is_a_calm_note_not_red():
    j = job(youtube_video_id="v", youtube_preview=True)
    r = sc.judge_video(j, item("public"), True, "C1", NOW)
    v = [x for x in r if x[0] == "visibility"][0]
    assert v[1] == "info"


def test_todo_window_finds_an_old_job_past_the_job_limit(tmp_path):
    root = _todo_root(tmp_path, [{"id": "d", "what": "x", "done_when": {"type": "job_public", "publish_between": ["2026-12-17T20:30:00Z", "2026-12-17T21:30:00Z"]}}])
    (root / "jobs").mkdir()
    for n in range(10):
        pub = "2026-12-17T21:00:00Z" if n == 0 else None
        (root / "jobs" / f"job-{n:04d}.json").write_text(json.dumps(
            {"id": f"job-{n:04d}", "created_at": f"2026-12-1{n}T00:00:00Z" if n < 10 else "", "status": "done", "outputs": {"youtube_publish_at": pub}}))
    shown = sc.load_jobs(root)
    assert "job-0000" not in [j["id"] for j in shown]
    assert [j["id"] for j in sc.todo_window_jobs(root, shown)] == ["job-0000"]


def test_preview_videos_reads_the_previews_release_and_rows_carry_the_url():
    rel = {"assets": [{"name": "preview-job-0013.mp4", "browser_download_url": "https://x/p13.mp4", "updated_at": "2026-12-19T17:00:00Z"},
                      {"name": "preview-job-0013.jpg", "browser_download_url": "https://x/p13.jpg"},
                      {"name": "notes.txt", "browser_download_url": "https://x/n"}]}
    pv = sc.preview_videos("o/r", None, lambda repo, path, token: rel)
    assert pv == {"job-0013": {"url": "https://x/p13.mp4", "at": "2026-12-19T17:00:00Z", "poster": "https://x/p13.jpg"}}
    rel["assets"][0]["label"] = "2026-12-19T16:20:00Z"   # the label is the real build time, not the upload time
    assert sc.preview_videos("o/r", None, lambda repo, path, token: rel)["job-0013"]["at"] == "2026-12-19T16:20:00Z"
    rows = sc.job_rows([{"id": "job-0013", "outputs": {}}], "o/r", None, pv)
    assert rows[0]["preview_video_url"] == "https://x/p13.mp4"
    def boom(repo, path, token):
        raise OSError("404")
    assert sc.preview_videos("o/r", None, boom) == {}


def test_upload_status_block_for_status_json():
    import upload_status
    from datetime import datetime, timezone
    jobs = [{"outputs": {"youtube_uploads": ["2026-12-19T15:19:32Z", "2026-12-19T16:40:24Z", "2026-12-18T20:54:10Z"]}}]
    st = upload_status.status(jobs, 6, datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc))
    assert (st["used"], st["remaining"], st["blocked"]) == (2, 4, False)
    assert st["resets_at"] == "2026-12-20T08:00:00Z" and st["resets_text"] == "3:00 AM New York"
    assert st["text"] == "YouTube uploads today: 2 of 6, resets 3:00 AM New York"
    full = upload_status.status(jobs * 3, 6, datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc))
    assert full["blocked"] is True
