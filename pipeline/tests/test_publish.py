"""Offline tests for publish.py with a fake YouTube client (no credentials, no network)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish  # noqa: E402
import jobrecord  # noqa: E402

pytest.importorskip("googleapiclient")
from googleapiclient.errors import HttpError  # noqa: E402


def setup_job(root, status="approved", stage="review", sources=None, script=None):
    (root / "jobs").mkdir()
    (root / "jobs/job-0001.json").write_text(json.dumps(
        {"id": "job-0001", "topic": "t", "stage": stage, "status": status, "inputs": {}, "outputs": {},
         "logs": [], "checks": []}))
    (root / "scripts").mkdir()
    (root / "scripts/job-0001.json").write_text(json.dumps(script or {
        "title": "Why did GTA 6's maker just drop?", "description": "GTA 6 maker Take-Two fell 9.4% on Dec 14.",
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


class FakeChannels:
    def __init__(self, handle="@stocksimple-n7h", cid="UCmine", title="Stock Simple"):
        self.item = {"id": cid, "snippet": {"title": title, "customUrl": handle}}

    def list(self, part, mine):
        return Exec({"items": [self.item]})


class FakeYouTube:
    channel = FakeChannels()

    def __init__(self, outcomes):
        self.outcomes, self.bodies = outcomes, []

    def channels(self):
        return self.channel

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
    for k in ("YOUTUBE_PRIVACY", "YOUTUBE_CATEGORY_ID", "YOUTUBE_CLIENT_SECRETS_FILE", "YOUTUBE_TOKEN_FILE", "YOUTUBE_CHANNEL_HANDLE",
              "YOUTUBE_SCHEDULE"):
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
    assert d.startswith("GTA 6 maker Take-Two fell 9.4% on Dec 14.")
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


# ---- title/description rules (templates/publish-rules.json) ----

REPO = Path(__file__).resolve().parents[2]


def real_cfg(tmp_path):
    """Settings with the repo's real rules and schedule files."""
    (tmp_path / "templates").mkdir(exist_ok=True)
    for name in ("publish-rules.json", "schedule.json", "youtube-channel.json"):
        (tmp_path / "templates" / name).write_text((REPO / "templates" / name).read_text())
    return publish.settings(tmp_path)


def test_title_numbers_must_be_in_the_script():
    script = {"title": "Take-Two fell 12%?", "description": "Take-Two fell 9.4%.", "hashtags": ["#a", "#b"]}
    errors, _ = publish.check_metadata(script, {})
    assert any("12" in e for e in errors)
    script["title"] = "Take-Two fell 9.4%. Why?"
    assert publish.check_metadata(script, {})[0] == []


def test_sample_script_is_blocked_unless_demo():
    script = {"title": "Why?", "description": "SAMPLE RENDER, not for publishing."}
    assert publish.check_metadata(script, {})[0]
    assert publish.check_metadata(script, {}, demo=True)[0] == []


def test_soft_rules_are_warnings(tmp_path):
    rules = json.loads((REPO / "templates/publish-rules.json").read_text())
    script = {"title": "THIS STOCK IS CRASHING RIGHT NOW AND NOBODY IS TALKING ABOUT IT #stocks", "description": "x",
              "hashtags": ["#a"]}
    errors, warnings = publish.check_metadata(script, rules)
    assert errors == []
    text = " ".join(warnings)
    assert "characters" in text and "hashtag" in text and "capitals" in text


def test_hashtags_trimmed_to_max_and_sources_listed(tmp_path):
    setup_job(tmp_path, script={
        "title": "GTA 6 won. Why did Take-Two fall 9.4%?", "description": "GTA 6 maker Take-Two fell 9.4%.",
        "hashtags": ["#GTA6", "#TakeTwo", "#TTWO", "#stocks", "#gaming", "#money", "#shorts"],
        "scenes": [{"voiceover": "v", "source": "Yahoo Finance daily closes"},
                   {"voiceover": "w", "source": "Yahoo Finance daily closes"},
                   {"voiceover": "x", "source": "Yahoo Finance, Dec 11, 2026"}]})
    cfg = real_cfg(tmp_path)
    cfg["schedule"]["enabled"] = False
    body = publish.build_metadata(tmp_path, "job-0001", cfg)
    d = body["snippet"]["description"]
    assert "#GTA6 #TakeTwo #TTWO #stocks #shorts" in d
    assert "Sources:\nYahoo Finance daily closes\nYahoo Finance, Dec 11, 2026" in d
    assert d.index("Sources:") < d.index(publish.DISCLAIMER)


# ---- scheduling (templates/schedule.json) ----

import datetime as dt  # noqa: E402

UTC = dt.timezone.utc
SCHED = {"enabled": True, "timezone": "America/New_York", "slots": ["16:00"], "days": publish.DAYS,
         "min_lead_minutes": 45, "max_days_ahead": 14}


def test_next_slot_today_tomorrow_and_taken():
    morning = dt.datetime(2026, 12, 15, 14, 0, tzinfo=UTC)          # 9:00 New York
    assert publish.next_slot(SCHED, morning, set()) == dt.datetime(2026, 12, 15, 21, 0, tzinfo=UTC)
    late = dt.datetime(2026, 12, 15, 20, 30, tzinfo=UTC)            # 15:30, inside the 45 min lead
    assert publish.next_slot(SCHED, late, set()) == dt.datetime(2026, 12, 16, 21, 0, tzinfo=UTC)
    taken = {dt.datetime(2026, 12, 15, 21, 0, tzinfo=UTC)}
    assert publish.next_slot(SCHED, morning, taken) == dt.datetime(2026, 12, 16, 21, 0, tzinfo=UTC)


STACK = dict(SCHED, slot_minutes=15, max_per_anchor=4)


def test_slots_stack_15_minutes_apart_and_never_double_book():
    morning = dt.datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    four = dt.datetime(2026, 12, 15, 21, 0, tzinfo=UTC)
    taken = set()
    got = []
    for _ in range(5):
        t = publish.next_slot(STACK, morning, taken)
        got.append(t)
        taken.add(t)
    assert got[:4] == [four + dt.timedelta(minutes=15 * i) for i in range(4)]
    assert got[4] == dt.datetime(2026, 12, 16, 21, 0, tzinfo=UTC)      # the fifth rolls to tomorrow's 4:00


def test_a_studio_time_within_15_minutes_blocks_the_slot():
    morning = dt.datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    taken = {dt.datetime(2026, 12, 15, 21, 7, tzinfo=UTC)}              # set by hand in YouTube Studio
    assert publish.next_slot(STACK, morning, taken) == dt.datetime(2026, 12, 15, 21, 30, tzinfo=UTC)


def test_snap_to_grid_rounds_up():
    assert publish.snap_to_grid("15:30", 15) == "15:30"
    assert publish.snap_to_grid("15:31", 15) == "15:45"
    assert publish.snap_to_grid("23:59", 15) == "23:45"


def test_taken_slots_ignore_rejected_cancelled_and_past(tmp_path):
    now = dt.datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    for jid, status, extra, at in [("job-0001", "approved", {}, "2026-12-15T21:00:00Z"),
                                   ("job-0002", "rejected", {}, "2026-12-15T21:15:00Z"),
                                   ("job-0003", "done", {"cancelled_at": "x"}, "2026-12-15T21:30:00Z"),
                                   ("job-0004", "done", {}, "2026-12-14T21:00:00Z")]:
        (tmp_path / "jobs").mkdir(exist_ok=True)
        (tmp_path / "jobs" / f"{jid}.json").write_text(json.dumps(
            {"id": jid, "status": status, "outputs": {"youtube_publish_at": at, **extra}}))
    assert publish.taken_slots(tmp_path, "job-0099", now) == {dt.datetime(2026, 12, 15, 21, 0, tzinfo=UTC)}


def test_next_slot_daylight_saving_and_weekdays_only():
    summer = dt.datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
    assert publish.next_slot(SCHED, summer, set()).hour == 20       # 16:00 EDT
    weekdays = dict(SCHED, days=["mon", "tue", "wed", "thu", "fri"])
    saturday = dt.datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    assert publish.next_slot(weekdays, saturday, set()).date() == dt.date(2026, 12, 21)


def test_scheduled_upload_is_private_with_publish_at(tmp_path):
    setup_job(tmp_path)
    cfg = real_cfg(tmp_path)
    now = dt.datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    body = publish.build_metadata(tmp_path, "job-0001", cfg, now=now)
    assert body["status"]["privacyStatus"] == "private"
    assert body["status"]["publishAt"] == "2026-12-15T21:00:00Z"


def test_chosen_publish_time_replaces_the_default_slot(tmp_path):
    setup_job(tmp_path)
    cfg = real_cfg(tmp_path)
    job = jobrecord.load(tmp_path, "job-0001")
    job.setdefault("inputs", {})["publish_time"] = "18:00"
    jobrecord.save(tmp_path, job)
    now = dt.datetime(2026, 12, 15, 14, 0, tzinfo=UTC)
    assert publish.build_metadata(tmp_path, "job-0001", cfg, now=now)["status"]["publishAt"] == "2026-12-15T23:00:00Z"
    late = dt.datetime(2026, 12, 15, 23, 30, tzinfo=UTC)   # 6 PM already passed: next day
    assert publish.build_metadata(tmp_path, "job-0001", cfg, now=late)["status"]["publishAt"] == "2026-12-16T23:00:00Z"


def test_bad_schedule_file_is_an_error(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/schedule.json").write_text(json.dumps(dict(SCHED, slots=["4pm"])))
    with pytest.raises(publish.PublishError, match="16:00"):
        publish.settings(tmp_path)


def test_schedule_off_switch(tmp_path, monkeypatch):
    real_cfg(tmp_path)
    monkeypatch.setenv("YOUTUBE_SCHEDULE", "off")
    assert publish.settings(tmp_path)["schedule"]["enabled"] is False


# ---- cover ----

class Exec:
    def __init__(self, value):
        self.value = value

    def execute(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class FakeYouTubeWithCover(FakeYouTube):
    def __init__(self, outcomes, states, thumb=None):
        super().__init__(outcomes)
        self.states, self.thumb, self.thumbs = list(states), thumb, []

    def list(self, part, id):
        return Exec({"items": [{"processingDetails": {"processingStatus": self.states.pop(0)}}]})

    def thumbnails(self):
        return self

    def set(self, videoId, media_body):
        self.thumbs.append(videoId)
        return Exec(self.thumb or {})


def test_scheduled_upload_records_time_and_sets_cover(tmp_path):
    setup_job(tmp_path)
    real_cfg(tmp_path)
    (tmp_path / "assets/job-0001").mkdir(parents=True)
    (tmp_path / "assets/job-0001/cover.jpg").write_bytes(b"\xff\xd8\xff")
    yt = FakeYouTubeWithCover([{"id": "vid1"}], ["processing", "succeeded"])
    job = publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert (job["stage"], job["status"]) == ("publish", "done")
    assert job["outputs"]["youtube_publish_at"].endswith(":00Z")
    assert job["outputs"]["youtube_cover_set"] is True and yt.thumbs == ["vid1"]


def test_cover_failure_is_only_a_warning(tmp_path):
    setup_job(tmp_path)
    (tmp_path / "assets/job-0001").mkdir(parents=True)
    (tmp_path / "assets/job-0001/cover.jpg").write_bytes(b"\xff\xd8\xff")
    yt = FakeYouTubeWithCover([{"id": "vid2"}], ["succeeded"], thumb=http_error(403))
    job = publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert job["status"] == "done" and job["outputs"]["youtube_cover_set"] is False
    assert job["logs"][-1]["level"] == "warning" and "verified" in job["logs"][-1]["message"]


# ---- private preview before approval, then schedule the same video ----

class FakeYouTubeFull(FakeYouTubeWithCover):
    def __init__(self, outcomes, states):
        super().__init__(outcomes, states)
        self.updates = []

    def update(self, part, body):
        self.updates.append(body)
        return Exec({})


def test_preview_uploads_private_without_publish_time_and_keeps_status(tmp_path):
    setup_job(tmp_path, status="awaiting")
    real_cfg(tmp_path)
    yt = FakeYouTubeFull([{"id": "pv1"}], ["succeeded"])
    job = publish.preview_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert (job["stage"], job["status"]) == ("review", "awaiting")
    assert yt.bodies[0]["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False}
    assert job["outputs"]["youtube_preview"] is True and job["outputs"]["youtube_video_id"] == "pv1"


def test_preview_refused_unless_reviewed(tmp_path):
    setup_job(tmp_path, status="approved")
    with pytest.raises(publish.PublishError, match="review/awaiting"):
        publish.preview_job(tmp_path, "job-0001", youtube=FakeYouTubeFull([], []))


def test_approved_preview_is_scheduled_not_uploaded_again(tmp_path):
    setup_job(tmp_path, status="awaiting")
    real_cfg(tmp_path)
    yt = FakeYouTubeFull([{"id": "pv2"}], ["succeeded"])
    publish.preview_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    r = rec(tmp_path)
    r["status"] = "approved"
    (tmp_path / "jobs/job-0001.json").write_text(json.dumps(r))
    (tmp_path / "output/job-0001.mp4").unlink()          # not needed any more: the video is on YouTube
    job = publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert len(yt.bodies) == 1 and yt.updates[0]["id"] == "pv2"
    assert yt.updates[0]["status"]["publishAt"] == job["outputs"]["youtube_publish_at"]
    assert (job["stage"], job["status"]) == ("publish", "done") and job["outputs"]["youtube_preview"] is False
    assert len(job["outputs"]["youtube_uploads"]) == 1    # the schedule update is not a new upload: budget counts 1


# ---- channel guard (templates/youtube-channel.json) ----

def wrong_channel_yt(outcomes):
    yt = FakeYouTubeFull(outcomes, ["succeeded"])
    yt.channel = FakeChannels(handle="@someone-else", cid="UCother", title="Other Channel")
    return yt


def test_upload_refused_on_the_wrong_channel(tmp_path):
    setup_job(tmp_path)
    real_cfg(tmp_path)
    yt = wrong_channel_yt([{"id": "nope"}])
    with pytest.raises(publish.PublishError, match="wrong YouTube channel.*Other Channel.*@stocksimple-n7h"):
        publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert yt.bodies == []                                   # nothing was uploaded
    assert (rec(tmp_path)["stage"], rec(tmp_path)["status"]) == ("publish", "failed")


def test_preview_refused_on_the_wrong_channel(tmp_path):
    setup_job(tmp_path, status="awaiting")
    real_cfg(tmp_path)
    yt = wrong_channel_yt([{"id": "nope"}])
    with pytest.raises(publish.PublishError, match="wrong YouTube channel"):
        publish.preview_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    assert yt.bodies == []


def test_handle_match_ignores_case_and_at_sign(tmp_path):
    setup_job(tmp_path)
    cfg = real_cfg(tmp_path)
    yt = FakeYouTubeFull([], [])
    yt.channel = FakeChannels(handle="StockSimple-N7H")
    assert publish.check_channel(yt, cfg)["id"] == "UCmine"


def test_env_overrides_the_handle(tmp_path, monkeypatch):
    real_cfg(tmp_path)
    monkeypatch.setenv("YOUTUBE_CHANNEL_HANDLE", "@other")
    assert publish.settings(tmp_path)["channel_handle"] == "@other"


def test_channel_is_saved_and_a_preview_on_another_channel_is_refused(tmp_path):
    setup_job(tmp_path, status="awaiting")
    real_cfg(tmp_path)
    good = FakeYouTubeFull([{"id": "pv1"}], ["succeeded"])
    job = publish.preview_job(tmp_path, "job-0001", youtube=good, say=lambda m: None)
    assert job["outputs"]["youtube_channel_id"] == "UCmine"
    r = rec(tmp_path)
    r["status"] = "approved"
    (tmp_path / "jobs/job-0001.json").write_text(json.dumps(r))
    other = FakeYouTubeFull([], [])
    other.channel = FakeChannels(handle="@stocksimple-n7h", cid="UCnew")   # a different account, same handle text
    with pytest.raises(publish.PublishError, match="different YouTube channel"):
        publish.publish_job(tmp_path, "job-0001", youtube=other, say=lambda m: None)
    assert other.updates == []


def test_preview_again_uploads_a_new_one(tmp_path):
    setup_job(tmp_path, status="awaiting")
    real_cfg(tmp_path)
    yt = FakeYouTubeFull([{"id": "old"}], ["succeeded"])
    publish.preview_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)
    publish.preview_job(tmp_path, "job-0001", youtube=yt, say=lambda m: None)          # no change
    assert len(yt.bodies) == 1
    yt2 = FakeYouTubeFull([{"id": "new"}], ["succeeded"])
    job = publish.preview_job(tmp_path, "job-0001", youtube=yt2, say=lambda m: None, again=True)
    assert len(yt2.bodies) == 1 and job["outputs"]["youtube_video_id"] == "new"


def test_whoami_prints_the_channel(tmp_path, monkeypatch, capsys):
    real_cfg(tmp_path)
    monkeypatch.setattr(publish, "youtube_client", lambda cfg: FakeYouTubeFull([], []))
    assert publish.main(["--whoami", "--root", str(tmp_path)]) == 0
    assert "Stock Simple (@stocksimple-n7h)" in capsys.readouterr().out
    monkeypatch.setattr(publish, "youtube_client", lambda cfg: wrong_channel_yt([]))
    assert publish.main(["--whoami", "--root", str(tmp_path)]) == 1
    assert "WRONG CHANNEL" in capsys.readouterr().err


def test_description_never_lists_definition_sources(tmp_path):
    setup_job(tmp_path, script={
        "title": "t", "description": "d", "hashtags": ["#shorts"],
        "scenes": [{"source": "Yahoo Finance daily closes, Dec 14, 2026"},
                   {"source": "Plain-language definition"}, {"source": "General knowledge"}]})
    d = publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))["snippet"]["description"]
    assert "Yahoo Finance daily closes" in d
    assert "definition" not in d.lower() and "general knowledge" not in d.lower()


def test_not_a_source_matches_the_editor():
    import editor
    assert publish.NOT_A_SOURCE.pattern == editor.NOT_A_SOURCE.pattern


def test_hashtags_in_script_description_are_not_repeated(tmp_path):
    setup_job(tmp_path, script={"title": "T", "hashtags": ["#GME", "#shorts"],
                                "description": "GameStop fell.\n\n#GME #shorts"})
    d = publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))["snippet"]["description"]
    assert d.count("#GME") == 1 and d.startswith("GameStop fell.")


# ---- packaging rules (title, hashtags, first comment, call to action, learning loop) ----
GOOD_PK = {"keyword": "GTA 6", "title_pattern": "hype_contradiction", "hook_type": "contradiction",
           "hashtag_set": "hype_story", "cta_type": "end_question", "comment_type": "opinion_question",
           "first_comment": "Will the GTA 6 hype last? Tell us in a few words.", "voice": "af_heart"}


def _script(**kw):
    s = {"title": "GTA 6 won big. So why did Take-Two fall 9.4%?",
         "description": "GTA 6 maker Take-Two fell 9.4% on Dec 14.", "hashtags": ["#GTA6", "#stocks", "#shorts"],
         "packaging": dict(GOOD_PK)}
    s.update(kw)
    return s


def test_good_packaging_has_no_errors_or_warnings():
    rules = publish.load_rules(publish.REPO)
    assert publish.check_metadata(_script(), rules) == ([], [])


def test_packaging_missing_is_only_a_warning():
    rules = publish.load_rules(publish.REPO)
    s = _script()
    del s["packaging"]
    errors, warnings = publish.check_metadata(s, rules)
    assert errors == [] and any("no packaging block" in w for w in warnings)


@pytest.mark.parametrize("bad", ["You won't believe this stock", "Should you buy Take-Two now?", "sub for sub"])
def test_banned_wording_in_title_blocks(bad):
    errors, _ = publish.check_metadata(_script(title=bad), publish.load_rules(publish.REPO))
    assert any("banned" in e for e in errors)


def test_banned_wording_in_first_comment_blocks_but_disclaimer_is_fine():
    rules = publish.load_rules(publish.REPO)
    pk = dict(GOOD_PK, first_comment="Smash the like button!")
    assert publish.check_metadata(_script(packaging=pk), rules)[0]
    assert publish.check_metadata(_script(description="GTA 6 maker Take-Two fell 9.4%. Not financial advice."), rules)[0] == []


def test_more_than_15_hashtags_blocks():
    errors, _ = publish.check_metadata(_script(hashtags=[f"#t{i}" for i in range(16)]), publish.load_rules(publish.REPO))
    assert any("15" in e for e in errors)


def test_packaging_soft_warnings():
    rules = publish.load_rules(publish.REPO)
    pk = dict(GOOD_PK, keyword="Take-Two Interactive Software", title_pattern="nope",
              first_comment="One? Two? " + "x" * 150, part=2)
    _, w = publish.check_metadata(_script(packaging=pk), rules)
    text = " | ".join(w)
    for needle in ("first 40 characters", "title_pattern", "first comment is", "more than one question", "without a series"):
        assert needle in text


def test_rules_file_labels_evidence_and_has_the_loop():
    r = publish.load_rules(publish.REPO)
    assert set(r["evidence"]["levels"]) >= {"official", "observed", "folk", "unvalidated"}
    assert r["learning_loop"]["min_videos_per_group"] >= 5 and r["hashtags"]["max"] <= r["hashtags"]["hard_cap_official"]
    assert set(r["packaging_block"]["required"]) <= {"keyword", "title_pattern", "hook_type", "hashtag_set",
                                                     "cta_type", "first_comment", "comment_type", "voice"}


def test_upload_saves_the_packaging_pattern_and_first_comment(tmp_path):
    setup_job(tmp_path, sources=SOURCES, script=_script(format="F04"))
    yt = FakeYouTube([{"id": "vid123"}])
    publish.publish_job(tmp_path, "job-0001", youtube=yt, say=lambda *_: None)
    pk = rec(tmp_path)["outputs"]["packaging"]
    assert pk["title_pattern"] == "hype_contradiction" and pk["format"] == "F04" and pk["hook_type"] == "contradiction"
    assert pk["hashtag_set"] == "hype_story" and pk["title_chars"] == len(pk["title"])
    assert any("First comment to pin" in l["message"] for l in rec(tmp_path)["logs"])


def test_packaging_report_never_claims_a_result_early(tmp_path):
    import packaging_loop as packaging
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/publish-rules.json").write_text(json.dumps(publish.load_rules(publish.REPO)))
    (tmp_path / "jobs").mkdir()
    vids = []
    for i in range(1, 7):
        jid = f"job-{i:04d}"
        pat = "number_first" if i <= 5 else "direct_question"
        (tmp_path / "jobs" / f"{jid}.json").write_text(json.dumps(
            {"id": jid, "stage": "publish", "status": "done", "outputs": {"packaging": {"title_pattern": pat}}}))
        vids.append({"job": jid, "views_7d": 100 * i, "viewed_pct": 50})
    (tmp_path / "templates/formats.json").write_text(json.dumps({"formats": [{"performance": {"videos": vids}}]}))
    out = "\n".join(packaging.report(tmp_path))
    assert "number_first: 5 videos" in out and "views_7d (raw plays) 300.0" in out
    assert "direct_question: 1 video(s), not enough data" in out
    empty = tmp_path / "e"
    (empty / "templates").mkdir(parents=True)
    (empty / "jobs").mkdir()
    (empty / "templates/publish-rules.json").write_text(json.dumps(publish.load_rules(publish.REPO)))
    assert "Not enough data" in "\n".join(packaging.report(empty))


def test_report_headlines_viewed_pct_and_rotation_suggests_unused(tmp_path):
    import packaging_loop as packaging
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/publish-rules.json").write_text(json.dumps(publish.load_rules(publish.REPO)))
    (tmp_path / "jobs").mkdir()
    vids = []
    for i in range(1, 7):
        jid = f"job-{i:04d}"
        (tmp_path / "jobs" / f"{jid}.json").write_text(json.dumps(
            {"id": jid, "stage": "publish", "status": "done",
             "outputs": {"packaging": {"hook_type": "direct question", "format": "F02", "title_pattern": "p"}}}))
        vids.append({"job": jid, "views_7d": 1000, "viewed_pct": 60 + i, "likes": 50})
    (tmp_path / "templates/formats.json").write_text(json.dumps(
        {"formats": [{"id": "F01", "hook_type": "shocking number", "performance": {"videos": vids}},
                     {"id": "F02", "hook_type": "direct question"}]}))
    out = "\n".join(packaging.report(tmp_path))
    assert "viewed_pct (viewed vs swiped away) average: 63.5%" in out
    assert out.index("viewed_pct") < out.index("views_7d (raw plays)") and "likes_per_100 5.0" in out
    rot = "\n".join(packaging.rotation(tmp_path))
    assert "last two videos both used the 'direct question' hook" in rot
    assert "Next hook type, least recently used first: bold claim" in rot
    assert "Next format, least recently used first: F01" in rot


def test_title_hook_must_be_inside_first_40_characters():
    import publish
    rules = {"title": {"hook_within_chars": 40}}
    bad = "The European Union gave Tesla self-driving approval, but stock barely moved"
    assert any("cut off" in w for w in publish.title_cutoff_warnings(bad, rules))
    assert not publish.title_cutoff_warnings("Tesla +1% on Europe's self-driving OK", rules)
    assert any("EU" in w for w in publish.title_cutoff_warnings("EU approved Tesla, but stock barely moved", rules))


def test_failed_new_preview_does_not_leave_the_old_link(tmp_path):
    setup_job(tmp_path, status="awaiting")
    real_cfg(tmp_path)
    publish.preview_job(tmp_path, "job-0001", youtube=FakeYouTubeFull([{"id": "old1"}], ["succeeded"]), say=lambda m: None)

    class Boom(FakeYouTubeFull):
        def videos(self):
            raise RuntimeError("uploadLimitExceeded")

    with pytest.raises(Exception):
        publish.preview_job(tmp_path, "job-0001", youtube=Boom([], []), say=lambda m: None, again=True)
    o = rec(tmp_path)["outputs"]
    assert o["youtube_preview"] is False and "youtube_url" not in o and o["previous_youtube_video_id"] == "old1"


class FakeVideosForCancel(FakeYouTube):
    """videos().list answers a chosen status; videos().update records what a real cancel would send."""
    def __init__(self, status):
        super().__init__([])
        self.status, self.updates = status, []

    def list(self, part, id):
        return Exec({"items": [{"id": id, "status": self.status}]})

    def update(self, part, body):
        self.updates.append(body)
        return Exec({})


def uploaded(tmp_path, **out):
    setup_job(tmp_path)
    j = rec(tmp_path)
    j["outputs"] = {"youtube_video_id": "VID1", **out}
    (tmp_path / "jobs/job-0001.json").write_text(json.dumps(j))


def test_cancel_dry_run_reads_but_never_updates_or_saves(tmp_path):
    uploaded(tmp_path, youtube_publish_at="2026-12-17T21:00:00Z")
    yt = FakeVideosForCancel({"privacyStatus": "private", "publishAt": "2026-12-17T21:00:00Z"})
    assert publish.unschedule(tmp_path, "job-0001", youtube=yt, dry_run=True) == "would clear"
    assert yt.updates == [] and rec(tmp_path)["outputs"]["youtube_publish_at"] == "2026-12-17T21:00:00Z"
    yt2 = FakeVideosForCancel({"privacyStatus": "private"})
    assert publish.unschedule(tmp_path, "job-0001", youtube=yt2, dry_run=True) == "would clear"   # record still has a time
    assert yt2.updates == []


def test_cancel_never_touches_a_public_video_even_in_a_real_run(tmp_path):
    uploaded(tmp_path)
    yt = FakeVideosForCancel({"privacyStatus": "public"})
    assert publish.unschedule(tmp_path, "job-0001", youtube=yt) == "public"
    assert yt.updates == []


def test_cancel_real_run_sends_private_and_clears_the_time(tmp_path):
    uploaded(tmp_path, youtube_publish_at="2026-12-17T21:00:00Z")
    yt = FakeVideosForCancel({"privacyStatus": "private", "publishAt": "2026-12-17T21:00:00Z"})
    assert publish.unschedule(tmp_path, "job-0001", youtube=yt) == "cleared"
    assert yt.updates == [{"id": "VID1", "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}]
    assert "youtube_publish_at" not in rec(tmp_path)["outputs"]

def test_title_word_count_warning():
    import publish
    rules = {"title": {"hook_within_chars": 40}}
    assert not publish.title_cutoff_warnings("GTA 6 won big. So why did Take-Two fall 9.4%?", rules)
    assert any("words" in w for w in publish.title_cutoff_warnings("Tesla", rules))
    long = "Tesla fell 9% today and nobody can really explain exactly why it happened at all"
    assert any("words" in w for w in publish.title_cutoff_warnings(long, rules))


def test_instant_workflow_goes_public_on_approve_and_takes_no_slot(tmp_path):
    """Mitch 2026-12-17: an INSTANT video (Create new workflow) is public the moment he approves; the DAILY slot stays free."""
    setup_job(tmp_path, status="approved")
    real_cfg(tmp_path)
    (tmp_path / "templates/automation.json").write_text(json.dumps({"instant_public_on_approve": True}))
    r = rec(tmp_path); r["inputs"]["mode"] = "instant"; (tmp_path / "jobs/job-0001.json").write_text(json.dumps(r))
    body = publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))
    assert body["status"]["privacyStatus"] == "public" and "publishAt" not in body["status"]
    r["inputs"]["publish_time"] = "18:00"; (tmp_path / "jobs/job-0001.json").write_text(json.dumps(r))   # "approve 6pm"
    assert "publishAt" in publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))["status"]
    r["inputs"].pop("publish_time"); r["inputs"]["mode"] = "daily"; (tmp_path / "jobs/job-0001.json").write_text(json.dumps(r))
    assert "publishAt" in publish.build_metadata(tmp_path, "job-0001", publish.settings(tmp_path))["status"]   # the DAILY one keeps its slot


def test_instant_preview_body_stays_private(tmp_path):
    """job-0006 AMD (Instant) went public unapproved: the preview upload must stay private."""
    setup_job(tmp_path, status="approved")
    real_cfg(tmp_path)
    (tmp_path / "templates/automation.json").write_text(json.dumps({"instant_public_on_approve": True}))
    r = rec(tmp_path); r["inputs"]["mode"] = "instant"; (tmp_path / "jobs/job-0001.json").write_text(json.dumps(r))
    cfg = publish.settings(tmp_path); cfg["schedule"] = {"enabled": False}; cfg["privacy"] = "private"; cfg["preview"] = True
    assert publish.build_metadata(tmp_path, "job-0001", cfg)["status"]["privacyStatus"] == "private"


def test_auto_daily_video_is_scheduled_for_noon_today_or_a_few_minutes_out(tmp_path):
    """Mitch, 2026-12-30: the automatic daily video goes public at noon New York, through publishAt (never a direct public upload)."""
    setup_job(tmp_path)
    j = json.loads((tmp_path / "jobs/job-0001.json").read_text())
    j["inputs"] = {"mode": "auto"}
    (tmp_path / "jobs/job-0001.json").write_text(json.dumps(j))
    cfg = real_cfg(tmp_path)
    early = dt.datetime(2026, 12, 30, 16, 40, tzinfo=UTC)          # 11:40 AM New York
    body = publish.build_metadata(tmp_path, "job-0001", cfg, now=early)
    assert body["status"]["privacyStatus"] == "private" and body["status"]["publishAt"] == "2026-12-30T17:00:00Z"
    late = dt.datetime(2026, 12, 30, 18, 10, tzinfo=UTC)           # 1:10 PM: noon has passed, still today
    body = publish.build_metadata(tmp_path, "job-0001", cfg, now=late)
    assert body["status"]["privacyStatus"] == "private" and body["status"]["publishAt"].startswith("2026-12-30T18:1")
    cfg["preview"], cfg["schedule"] = True, {"enabled": False}      # a preview (how preview_job calls it) is never scheduled
    assert "publishAt" not in publish.build_metadata(tmp_path, "job-0001", cfg, now=early)["status"]
