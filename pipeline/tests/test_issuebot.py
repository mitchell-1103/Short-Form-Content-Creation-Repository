"""issuebot.py with a fake GitHub (no network)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import issuebot  # noqa: E402
import jobrecord  # noqa: E402

DATE = "2026-12-15"


class FakeGH:
    def __init__(self):
        self.issues, self.comments, self.closed = [], [], []

    def create_issue(self, title, body, labels):
        self.issues.append((title, body, labels))
        return {"number": 7}

    def comment(self, number, body):
        self.comments.append((number, body))

    def close(self, number):
        self.closed.append(number)

    def ensure_label(self, name):
        self.labels = getattr(self, "labels", []) + [name]


def setup(root, stage="research", status="awaiting"):
    (root / "jobs").mkdir()
    jobrecord.write_json(root / "jobs/job-0005.json", {
        "id": "job-0005", "topic": f"Research {DATE}", "stage": stage, "status": status,
        "inputs": {"research_date": DATE}, "outputs": {"github_issue": 7}, "logs": [], "checks": []})
    cands = {"candidates": [
        {"rank": 1, "company": "Take-Two", "ticker": "TTWO", "move_percent": -9.4, "price": 210.15,
         "total_score": 88, "cause": "c", "cause_confirmed": False, "rejected": False},
        {"rank": 2, "company": "Chipotle", "ticker": "CMG", "move_percent": -5.8, "price": 37.69,
         "total_score": 80, "cause": "c", "cause_confirmed": True, "rejected": False},
        {"rank": 3, "company": "X", "ticker": "X", "rejected": True, "rejected_reason": "no data"}]}
    jobrecord.write_json(root / "data/research" / DATE / "candidates.json", cands)


def event(body, login="mitchell-1103", assoc="OWNER", labels=("shorts-job",)):
    return {"comment": {"body": body, "user": {"login": login}, "author_association": assoc},
            "issue": {"number": 7, "labels": [{"name": l} for l in labels],
                      "body": "<!-- shorts-job: job-0005 -->\nPick today's story"}}


def test_parse_command():
    assert issuebot.parse_command("Pick 3") == ("pick", 3)
    assert issuebot.parse_command("pick #10 please") == ("pick", 10)
    assert issuebot.parse_command("APPROVE\nlooks great") == ("approve", None)
    assert issuebot.parse_command("reject") == ("reject", None)
    assert issuebot.parse_command("I approve") is None
    assert issuebot.parse_command("") is None


def test_pick_by_owner_builds(tmp_path):
    setup(tmp_path)
    res = issuebot.handle_comment(tmp_path, event("pick 2"), FakeGH(), "mitchell-1103")
    assert res["action"] == "build"
    job = jobrecord.load(tmp_path, "job-0005")
    assert (job["stage"], job["status"]) == ("script", "queued")
    assert "GitHub issue #7" in job["logs"][-2]["message"]
    assert json.loads((tmp_path / "data/job-0005/topic.json").read_text())["ticker"] == "CMG"
    assert json.loads((tmp_path / "data/automation-streaks.json").read_text())["pick"]["in_a_row"] == 0


@pytest.mark.parametrize("login,assoc", [("someone-else", "NONE"), ("mitchell-1103", "COLLABORATOR"),
                                         ("someone-else", "OWNER")])
def test_other_people_are_ignored(tmp_path, login, assoc):
    setup(tmp_path)
    res = issuebot.handle_comment(tmp_path, event("pick 1", login, assoc), FakeGH(), "mitchell-1103")
    assert res == {"action": "none", "job": "job-0005", "reply": None}
    assert jobrecord.load(tmp_path, "job-0005")["status"] == "awaiting"


def test_issue_without_label_is_ignored(tmp_path):
    setup(tmp_path)
    assert issuebot.handle_comment(tmp_path, event("approve", labels=()), FakeGH(), "mitchell-1103")["action"] == "none"


def test_approve_and_reject_only_after_review(tmp_path):
    setup(tmp_path)
    res = issuebot.handle_comment(tmp_path, event("approve"), FakeGH(), "mitchell-1103")
    assert res["action"] == "none" and res["reply"].startswith("Can't")
    job = jobrecord.load(tmp_path, "job-0005")
    jobrecord.set_state(job, "review", "awaiting")
    jobrecord.save(tmp_path, job)
    res = issuebot.handle_comment(tmp_path, event("approve"), FakeGH(), "mitchell-1103")
    assert res["action"] == "publish" and jobrecord.load(tmp_path, "job-0005")["status"] == "approved"


def test_reject_closes(tmp_path):
    setup(tmp_path, stage="review", status="awaiting")
    res = issuebot.handle_comment(tmp_path, event("reject"), FakeGH(), "mitchell-1103")
    assert res["close"] and jobrecord.load(tmp_path, "job-0005")["status"] == "rejected"


def test_research_issue_lists_candidates(tmp_path):
    setup(tmp_path)
    job = jobrecord.load(tmp_path, "job-0005")
    job["outputs"] = {}
    jobrecord.save(tmp_path, job)
    gh = FakeGH()
    assert issuebot.open_research_issue(tmp_path, "auto", gh) == 7
    assert gh.labels == ["shorts-job"]
    title, body, labels = gh.issues[0]
    assert labels == ["shorts-job"] and "<!-- shorts-job: job-0005 -->" in body
    assert "Recommended: #1 Take-Two (TTWO)" in body and "#2 Chipotle (CMG) -5.8%" in body
    assert "Rejected by the researcher" in body and "no data" in body
    assert jobrecord.load(tmp_path, "job-0005")["outputs"]["github_issue"] == 7


def test_sample_candidates_never_get_an_issue(tmp_path):
    setup(tmp_path)
    p = tmp_path / "data/research" / DATE / "candidates.json"
    d = json.loads(p.read_text())
    d["sample"] = True
    p.write_text(json.dumps(d))
    with pytest.raises(issuebot.BotError):
        issuebot.open_research_issue(tmp_path, "job-0005", FakeGH())


def test_retry_only_after_a_failed_build(tmp_path):
    setup(tmp_path, stage="edit", status="failed")
    res = issuebot.handle_comment(tmp_path, event("retry"), FakeGH(), "mitchell-1103")
    assert res["action"] == "build"
    assert (jobrecord.load(tmp_path, "job-0005")["stage"], jobrecord.load(tmp_path, "job-0005")["status"]) == ("script", "queued")
    res = issuebot.handle_comment(tmp_path, event("retry"), FakeGH(), "mitchell-1103")
    assert res["action"] == "none" and res["reply"].startswith("Can't")


def test_preview_comment_text(tmp_path):
    setup(tmp_path, stage="review", status="awaiting")
    (tmp_path / "scripts").mkdir()
    jobrecord.write_json(tmp_path / "scripts/job-0005.json", {
        "title": "GTA 6 won. Why did Take-Two fall 9.4%?", "description": "GTA 6 maker Take-Two fell 9.4%.",
        "hashtags": ["#GTA6", "#TTWO", "#stocks"]})
    job = jobrecord.load(tmp_path, "job-0005")
    job["outputs"].update({"youtube_preview": True, "youtube_url": "https://www.youtube.com/shorts/x",
                           "youtube_studio_url": "https://studio.youtube.com/video/x/edit"})
    job["checks"] = [{"name": "hook", "result": "pass"}]
    text = issuebot.preview_body(tmp_path, job)
    assert "https://www.youtube.com/shorts/x" in text and "Reply `approve` or `reject`." in text
    assert "pass: hook" in text and "This is information, not financial advice." in text


def test_second_run_same_day_points_to_the_open_issue(tmp_path):
    setup(tmp_path)          # job-0005 waits for a pick and already has issue #7
    with pytest.raises(issuebot.AlreadyOpen, match="#7"):
        issuebot.open_research_issue(tmp_path, "auto", FakeGH())


def test_no_job_at_all_is_still_an_error(tmp_path):
    (tmp_path / "jobs").mkdir()
    with pytest.raises(issuebot.BotError):
        issuebot.open_research_issue(tmp_path, "auto", FakeGH())


def test_preview_shows_the_pattern_but_no_comment_to_pin(tmp_path):
    import json
    import issuebot
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/job-0001.json").write_text(json.dumps({
        "title": "Why did Take-Two fall 9.4%?", "description": "Take-Two fell 9.4%.", "hashtags": ["#shorts"],
        "packaging": {"first_comment": "Will the hype last?", "title_pattern": "direct_question"}}))
    job = {"id": "job-0001", "outputs": {}, "checks": []}
    text = issuebot.preview_body(tmp_path, job)
    assert "First comment to pin" not in text and "title_pattern: direct_question" in text


def test_preview_warns_loudly_when_the_reviewer_failed_a_check(tmp_path):
    # job-0002 (2026-12-15) was uploaded as a private preview with a reviewer FAIL; Mitch must see it first
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/job-0001.json").write_text(json.dumps({"title": "t", "description": "d", "hashtags": []}))
    job = {"id": "job-0001", "outputs": {}, "checks": [{"name": "hook visible within 1.5 s", "result": "fail"}]}
    text = issuebot.preview_body(tmp_path, job)
    assert "WARNING: the reviewer FAILED 1 check(s)" in text
    job["checks"] = [{"name": "hook", "result": "pass"}]
    assert "WARNING" not in issuebot.preview_body(tmp_path, job)

def _job(tmp_path, jid, stage, status, **kw):
    import json
    (tmp_path / "jobs").mkdir(exist_ok=True)
    (tmp_path / "jobs" / f"{jid}.json").write_text(json.dumps(
        {"id": jid, "stage": stage, "status": status, "outputs": {}, "logs": [], "checks": [], **kw}))


def test_guard_refuses_out_of_step_commands(tmp_path):
    _job(tmp_path, "job-0002", "script", "queued")
    assert "Step 3 of 8" in issuebot.guard(tmp_path, "job-0002", "pick")     # already building
    assert "Step 3 of 8" in issuebot.guard(tmp_path, "job-0002", "approve")  # no preview yet
    assert issuebot.guard(tmp_path, "job-0002", "retry")                     # nothing failed


def test_guard_lets_a_second_video_run_next_to_one_waiting_for_approval(tmp_path):
    """Multi-workflow (Mitch, 2026-12-17): a pick no longer waits for the other video, and never touches it."""
    _job(tmp_path, "job-0003", "research", "awaiting")
    assert issuebot.guard(tmp_path, "job-0003", "pick") is None
    _job(tmp_path, "job-0002", "review", "awaiting")   # another job still waits for approval
    assert issuebot.guard(tmp_path, "job-0003", "pick") is None
    assert issuebot.guard(tmp_path, "job-0002", "approve") is None


# ---- cancel ----
class FakeVideos:
    def __init__(self, yt, items):
        self.yt, self.items = yt, items

    def list(self, part, id):
        return type("R", (), {"execute": lambda s, items=self.items: {"items": items}})()

    def update(self, part, body):
        self.yt.updates.append(body)
        return type("R", (), {"execute": lambda s: {}})()


class FakeYT:
    def __init__(self, status):
        self.updates, self._items = [], ([{"status": status}] if status is not None else [])

    def videos(self):
        return FakeVideos(self, self._items)


@pytest.fixture
def no_channel_check(monkeypatch):
    import publish
    monkeypatch.setattr(publish, "check_channel", lambda yt, cfg: {"id": "c"})
    monkeypatch.setattr(publish, "settings", lambda root: {})


def _cjob(tmp_path, stage, status, outputs=None):
    setup(tmp_path, stage, status)
    p = tmp_path / "jobs/job-0005.json"
    j = json.loads(p.read_text())
    j["outputs"].update(outputs or {})
    p.write_text(json.dumps(j))


def test_cancel_check_refuses_when_public(tmp_path):
    _cjob(tmp_path, "publish", "done", {"youtube_publish_at": "2020-01-01T00:00:00Z", "youtube_video_id": "v"})
    gh = FakeGH()
    assert issuebot.cancel_check(tmp_path, event("cancel"), gh, "mitchell-1103")["ok"] is False
    assert "never delete or hide a public video" in gh.comments[0][1]


def test_cancel_check_ignores_strangers_and_other_words(tmp_path):
    _cjob(tmp_path, "review", "awaiting")
    gh = FakeGH()
    assert issuebot.cancel_check(tmp_path, event("cancel", login="x", assoc="NONE"), gh, "mitchell-1103")["ok"] is False
    assert issuebot.cancel_check(tmp_path, event("cancelled my plans"), gh, "mitchell-1103")["ok"] is False
    assert gh.comments == []
    assert issuebot.cancel_check(tmp_path, event("Cancel"), gh, "mitchell-1103")["ok"] is True


def test_cancel_private_preview_stays_private(tmp_path, no_channel_check):
    _cjob(tmp_path, "review", "awaiting", {"youtube_video_id": "v", "youtube_preview": True})
    gh, yt = FakeGH(), FakeYT({"privacyStatus": "private"})
    issuebot.cancel_job(tmp_path, event("cancel"), gh, "mitchell-1103", youtube=yt)
    j = jobrecord.load(tmp_path, "job-0005")
    assert j["status"] == "rejected" and j["outputs"]["cancelled_at"]
    # always sent: the API can hide publishAt for a video Studio shows as Scheduled (job-0002), so a missing value proves nothing
    assert yt.updates == [{"id": "v", "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}] and gh.closed == [7]
    import flowstep
    assert flowstep.daily_step(j)["label"].startswith("Cancelled")


def test_cancel_scheduled_clears_publish_time_keeps_private(tmp_path, no_channel_check):
    _cjob(tmp_path, "publish", "done", {"youtube_video_id": "v", "youtube_publish_at": "2999-01-01T00:00:00Z"})
    gh, yt = FakeGH(), FakeYT({"privacyStatus": "private", "publishAt": "2999-01-01T00:00:00Z"})
    issuebot.cancel_job(tmp_path, event("cancel"), gh, "mitchell-1103", youtube=yt)
    assert yt.updates == [{"id": "v", "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}]
    j = jobrecord.load(tmp_path, "job-0005")
    assert j["status"] == "rejected" and "youtube_publish_at" not in j["outputs"]
    assert "publish time is cleared" in gh.comments[-1][1]


def test_cancel_never_touches_a_public_video(tmp_path, no_channel_check):
    _cjob(tmp_path, "publish", "done", {"youtube_video_id": "v", "youtube_publish_at": "2999-01-01T00:00:00Z"})
    gh, yt = FakeGH(), FakeYT({"privacyStatus": "public"})   # went public while the page was stale
    issuebot.cancel_job(tmp_path, event("cancel"), gh, "mitchell-1103", youtube=yt)
    assert yt.updates == []
    assert jobrecord.load(tmp_path, "job-0005")["status"] == "done"
    assert "left it alone" in gh.comments[-1][1] and gh.closed == []


def test_cancel_youtube_unreachable_changes_nothing(tmp_path, monkeypatch):
    import publish
    _cjob(tmp_path, "publish", "done", {"youtube_video_id": "v", "youtube_publish_at": "2999-01-01T00:00:00Z"})
    def boom(*a, **k):
        raise publish.PublishError("network down")
    monkeypatch.setattr(publish, "settings", boom)
    gh = FakeGH()
    issuebot.cancel_job(tmp_path, event("cancel"), gh, "mitchell-1103", youtube=object())
    assert jobrecord.load(tmp_path, "job-0005")["status"] == "done"
    assert "not changed" in gh.comments[-1][1] and gh.closed == []


def test_cancel_before_any_upload(tmp_path):
    _cjob(tmp_path, "research", "awaiting")
    gh = FakeGH()
    issuebot.cancel_job(tmp_path, event("cancel"), gh, "mitchell-1103")
    assert jobrecord.load(tmp_path, "job-0005")["status"] == "rejected"
    assert "Nothing had been uploaded" in gh.comments[-1][1]


def test_daily_shorts_ignores_cancel_comments():
    assert issuebot.parse_command("cancel") is None


def test_parse_stop():
    p = issuebot.parse_stop
    assert p({"body": "cancel"}) == "cancel"
    assert p({"body": "Restart topic"}) == "restart_topic"
    assert p({"body": "restart all"}) == "restart_all"
    assert p({"body": "restart"}) is None          # ambiguous: never guess
    assert p({"body": "cancelled my plans"}) is None
    assert issuebot.parse_command("restart all") is None   # Daily Shorts' own parser ignores it


def test_restart_topic_rebuilds_same_story_and_keeps_old_video_private(tmp_path, no_channel_check):
    _cjob(tmp_path, "review", "awaiting", {"youtube_video_id": "v", "youtube_preview": True, "build_run_id": "9"})
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/job-0005.json").write_text("{}")
    gh, yt = FakeGH(), FakeYT({"privacyStatus": "private", "publishAt": "2999-01-01T00:00:00Z"})
    res = issuebot.cancel_job(tmp_path, event("restart topic"), gh, "mitchell-1103", youtube=yt)
    j = jobrecord.load(tmp_path, "job-0005")
    assert res["follow"] == "build" and (j["stage"], j["status"]) == ("script", "queued")
    assert j["outputs"].get("github_issue") == 7 and "youtube_video_id" not in j["outputs"] and j["outputs"]["previous_youtube_video_id"] == "v"
    assert not (tmp_path / "scripts/job-0005.json").exists() and gh.closed == []
    assert yt.updates and "Restarting from the chosen topic" in gh.comments[-1][1]


def test_restart_all_cancels_and_asks_for_a_fresh_research_run(tmp_path):
    _cjob(tmp_path, "research", "awaiting")
    gh = FakeGH()
    res = issuebot.cancel_job(tmp_path, event("restart all"), gh, "mitchell-1103")
    assert res["follow"] == "research" and jobrecord.load(tmp_path, "job-0005")["status"] == "rejected"
    assert gh.comments[-1][1].startswith("Cancelled.") and gh.closed == [7]


def test_restart_topic_is_refused_before_a_topic_is_picked_and_after_going_public(tmp_path):
    _cjob(tmp_path, "research", "awaiting")
    gh = FakeGH()
    assert issuebot.cancel_check(tmp_path, event("restart topic"), gh, "mitchell-1103")["ok"] is False
    assert issuebot.cancel_check(tmp_path, event("restart all"), gh, "mitchell-1103")["ok"] is True


def test_parse_approve_with_time():
    pc = issuebot.parse_command
    assert pc("approve 6pm") == ("approve", "18:00")
    assert pc("Approve at 9:30 am") == ("approve", "09:30")
    assert pc("approve 18:00") == ("approve", "18:00")
    assert pc("approve 12am") == ("approve", "00:00") and pc("approve 12pm") == ("approve", "12:00")
    assert pc("approve 6") == ("approve", "bad") and pc("approve 25:00") == ("approve", "bad") and pc("approve 13pm") == ("approve", "bad")
    assert pc("approve") == ("approve", None) and pc("approve thanks") == ("approve", None)


def test_approve_with_time_saves_it_and_bad_time_approves_nothing(tmp_path):
    setup(tmp_path)
    job = jobrecord.load(tmp_path, "job-0005")
    jobrecord.set_state(job, "review", "awaiting")
    jobrecord.save(tmp_path, job)
    res = issuebot.handle_comment(tmp_path, event("approve 99:99"), FakeGH(), "mitchell-1103")
    assert res["action"] == "none" and "Can't read that time" in res["reply"]
    assert jobrecord.load(tmp_path, "job-0005")["status"] == "awaiting"
    res = issuebot.handle_comment(tmp_path, event("approve 6pm"), FakeGH(), "mitchell-1103")
    j = jobrecord.load(tmp_path, "job-0005")
    assert res["action"] == "publish" and j["status"] == "approved" and j["inputs"]["publish_time"] == "18:00"


def test_plain_approve_clears_an_older_chosen_time(tmp_path):
    """`approve 6pm`, then a retry with plain `approve`: the old 6 PM must not stick (it would hold an Instant video back)."""
    setup(tmp_path)
    job = jobrecord.load(tmp_path, "job-0005")
    jobrecord.set_state(job, "review", "awaiting")
    jobrecord.save(tmp_path, job)
    issuebot.handle_comment(tmp_path, event("approve 6pm"), FakeGH(), "mitchell-1103")
    assert jobrecord.load(tmp_path, "job-0005")["inputs"]["publish_time"] == "18:00"
    job = jobrecord.load(tmp_path, "job-0005")
    jobrecord.set_state(job, "publish", "failed", "x")
    jobrecord.save(tmp_path, job)
    res = issuebot.handle_comment(tmp_path, event("approve"), FakeGH(), "mitchell-1103")
    assert res["action"] == "publish"
    assert "publish_time" not in jobrecord.load(tmp_path, "job-0005")["inputs"]


def test_late_cron_after_todays_pick_is_not_an_error(tmp_path, monkeypatch):
    """A research run that comes after today's job was already picked and built opens no issue and does not fail."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    setup(tmp_path, stage="review", status="awaiting")
    job = jobrecord.load(tmp_path, "job-0005")
    job["inputs"]["research_date"] = today
    jobrecord.write_json(tmp_path / "jobs/job-0005.json", job)
    with pytest.raises(issuebot.AlreadyOpen, match="already ran"):
        issuebot.waiting_for_pick(tmp_path)


def test_no_job_for_today_is_still_an_error(tmp_path):
    setup(tmp_path, stage="review", status="awaiting")   # job is from 2026-12-15, not today
    with pytest.raises(issuebot.BotError, match="no job is waiting"):
        issuebot.waiting_for_pick(tmp_path)


def test_cancel_stops_only_runs_of_its_own_video():
    runs = [{"id": 1, "display_title": "job-0005 · Pick today's story (2026-12-16)"},
            {"id": 2, "display_title": "job-0005 · Build again"},
            {"id": 3, "display_title": "job-0006 · Pick today's story (2026-12-17)"},   # another video's build
            {"id": 4, "display_title": "Daily Shorts"},                                 # a research run
            {"id": 5, "display_title": "job-00055 · Build again"},                      # a look-alike id
            {"id": 6, "display_title": None}]
    assert issuebot.runs_to_stop(runs, "job-0005") == [1, 2]
    assert issuebot.runs_to_stop(runs, "") == []


def test_runs_to_stop_command_reads_stdin(monkeypatch, capsys):
    import io, json
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps([{"id": 7, "display_title": "job-0002 · Build again"},
                                                              {"id": 8, "display_title": "job-0003 · Build again"}])))
    assert issuebot.main(["runs-to-stop", "--job", "job-0002"]) == 0
    assert capsys.readouterr().out.split() == ["7"]


# ---- several videos at once ----
def _uploads(n, hours_ago=1):
    import datetime as dt
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago)
    return [t.isoformat() for _ in range(n)]


def test_upload_budget_refuses_pick_retry_restart_but_not_approve(tmp_path):
    _job(tmp_path, "job-0003", "research", "awaiting")
    _job(tmp_path, "job-0002", "review", "awaiting", outputs={"youtube_uploads": _uploads(6)})
    msg = issuebot.guard(tmp_path, "job-0003", "pick")
    assert "6 of 6 uploads" in msg and "New York time" in msg
    assert issuebot.guard(tmp_path, "job-0002", "approve") is None      # approving only sets publishAt
    _job(tmp_path, "job-0002", "review", "awaiting", outputs={"youtube_uploads": _uploads(6, hours_ago=25)})
    assert issuebot.guard(tmp_path, "job-0003", "pick") is None         # older than 24 h: free again


def test_same_story_twice_is_refused(tmp_path):
    setup(tmp_path)
    _job(tmp_path, "job-0004", "review", "awaiting", inputs={"research_date": DATE, "ticker": "CMG"})
    res = issuebot.handle_comment(tmp_path, event("pick 2"), FakeGH(), "mitchell-1103")
    assert res["action"] == "none" and "CMG is already being made by job-0004" in res["reply"]
    assert issuebot.handle_comment(tmp_path, event("pick 1"), FakeGH(), "mitchell-1103")["action"] == "build"


def test_new_workflow_reserves_a_job_with_its_own_list_and_research(tmp_path):
    """Create new workflow = the whole process: own research into its OWN list file, so the day's list stays intact."""
    setup(tmp_path, stage="review", status="awaiting")
    job = jobrecord.load(tmp_path, "job-0005")
    job["inputs"]["ticker"] = "TTWO"
    jobrecord.save(tmp_path, job)
    res = issuebot.new_workflow(tmp_path, today=DATE)
    assert res == {"result": "reserved", "job": "job-0006", "file": f"data/research/{DATE}/job-0006.json", "avoid": "TTWO"}
    new = jobrecord.load(tmp_path, "job-0006")
    assert (new["stage"], new["status"]) == ("research", "running")
    assert jobrecord.candidates_file(new) == f"data/research/{DATE}/job-0006.json"
    assert jobrecord.candidates_file(job) == f"data/research/{DATE}/candidates.json"
    old = jobrecord.load(tmp_path, "job-0005")                           # the other video is left exactly as it was
    assert (old["stage"], old["status"]) == ("review", "awaiting")


def test_new_workflow_opens_its_issue_from_its_own_list_and_picks_from_it(tmp_path):
    setup(tmp_path, stage="review", status="awaiting")
    res = issuebot.new_workflow(tmp_path, today=DATE)
    jobrecord.write_json(tmp_path / res["file"], {"candidates": [
        {"rank": 1, "company": "Nvidia", "ticker": "NVDA", "move_percent": -3.5, "total_score": 90, "rejected": False}]})
    j = jobrecord.load(tmp_path, res["job"]); jobrecord.set_state(j, "research", "awaiting"); jobrecord.save(tmp_path, j)
    gh = FakeGH()
    issuebot.open_research_issue(tmp_path, res["job"], gh)
    title, body, _ = gh.issues[0]
    assert title.startswith("job-0006 · ") and "Nvidia" in body and "Take-Two" not in body
    ev = event("pick 1"); ev["issue"]["body"] = "<!-- shorts-job: job-0006 -->"
    assert issuebot.handle_comment(tmp_path, ev, gh, "mitchell-1103")["action"] == "build"
    assert json.loads((tmp_path / "data/job-0006/topic.json").read_text())["ticker"] == "NVDA"
    assert jobrecord.load(tmp_path, "job-0006")["inputs"]["candidates_file"] == res["file"]


def test_new_workflow_respects_the_max(tmp_path):
    setup(tmp_path)                                                       # job-0005 waits for its pick (step 2)
    _job(tmp_path, "job-0003", "script", "running")
    _job(tmp_path, "job-0004", "review", "awaiting")
    _job(tmp_path, "job-0002", "publish", "done", outputs={"youtube_publish_at": "2099-01-01T21:00:00Z"})  # scheduled: free
    res = issuebot.new_workflow(tmp_path, today=DATE)
    assert res["result"] == "refused" and "3 of 3 workflows" in res["why"]
    assert not (tmp_path / "jobs/job-0006.json").exists()


def test_rebuild_keeps_the_upload_history(tmp_path):
    _job(tmp_path, "job-0002", "review", "awaiting", outputs={"github_issue": 3, "youtube_uploads": _uploads(2)})
    issuebot.reset_for_rebuild(tmp_path, "job-0002", "by test")
    assert len(jobrecord.load(tmp_path, "job-0002")["outputs"]["youtube_uploads"]) == 2


def test_upload_budget_counts_other_videos_still_building(tmp_path):
    """Two or three videos at once share one YouTube budget: a build in progress will upload soon, so it counts."""
    _job(tmp_path, "job-0005", "research", "awaiting")
    _job(tmp_path, "job-0004", "script", "running")
    _job(tmp_path, "job-0003", "review", "awaiting", outputs={"youtube_uploads": _uploads(5)})
    msg = issuebot.guard(tmp_path, "job-0005", "pick")
    assert "budget" in msg and "job-0004" in msg
    _job(tmp_path, "job-0004", "review", "awaiting")                     # its preview upload failed: no longer building
    assert issuebot.guard(tmp_path, "job-0005", "pick") is None


def test_new_workflow_is_instant_and_an_instant_public_video_reaches_step_8(tmp_path):
    import flowstep
    setup(tmp_path)
    res = issuebot.new_workflow(tmp_path, today=DATE)
    assert jobrecord.mode(jobrecord.load(tmp_path, res["job"])) == "instant"
    assert jobrecord.mode(jobrecord.load(tmp_path, "job-0005")) == "daily"
    pub = {"id": "job-0009", "stage": "publish", "status": "done", "outputs": {"youtube_privacy": "public"}}
    assert flowstep.daily_step(pub)["step"] == 8


def test_upload_budget_counts_since_the_pacific_midnight_quota_reset(tmp_path):
    """Mitch's restarts on 2026-12-19 were refused because yesterday evening's uploads still counted in a rolling 24 h."""
    import issuebot, json
    from datetime import datetime, timezone
    (tmp_path / "jobs").mkdir()
    ups = ["2026-12-18T20:54:10Z", "2026-12-19T03:44:13Z", "2026-12-19T06:12:11Z", "2026-12-19T15:19:32Z"]
    (tmp_path / "jobs" / "job-0001.json").write_text(json.dumps({"id": "job-0001", "outputs": {"youtube_uploads": ups}}))
    now = datetime(2026, 12, 19, 20, 0, tzinfo=timezone.utc)
    got = issuebot.uploads_last_24h(tmp_path, now)
    assert [g.strftime("%H:%M") for g in got] == ["15:19"]   # only the one after 08:00 UTC (midnight Pacific)
