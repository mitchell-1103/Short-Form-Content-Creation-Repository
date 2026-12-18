"""The daily workflow's shell lines survive YAML parsing intact (a plain ' #' starts a YAML comment)."""
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")
WF = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "daily-shorts.yml"


def test_run_lines_have_balanced_quotes():
    wf = yaml.safe_load(WF.read_text())
    for name, job in wf["jobs"].items():
        for step in job["steps"]:
            run = step.get("run", "")
            assert run.count('"') % 2 == 0, f"{name}: {run!r} lost its end (a ' #' in a plain YAML value?)"


def test_every_job_saves_state():
    wf = yaml.safe_load(WF.read_text())
    for name, job in wf["jobs"].items():
        if name == "guard":      # only reads the run history to skip the backup cron; it never touches the state branch
            continue
        assert any("tools/state.sh save" in s.get("run", "") for s in job["steps"]), name


def test_every_claude_call_uses_the_model_from_the_workflow_env():
    wf = yaml.safe_load(WF.read_text())
    assert wf["env"]["ANTHROPIC_MODEL"] == "claude-sonnet-5-5"
    calls = [(n, s["run"]) for n, j in wf["jobs"].items() for s in j["steps"] if "claude -p" in s.get("run", "")]
    assert len(calls) == 2
    for name, run in calls:
        assert '--model "$ANTHROPIC_MODEL"' in run, name
        assert "pipeline/claude_usage.py run" in run, name     # every Claude step logs its tokens


def test_progress_bars_are_off_for_the_agents():
    wf = yaml.safe_load(WF.read_text())
    assert wf["env"]["TQDM_DISABLE"] == "1"


def test_cancel_workflow_is_outside_the_state_queue_for_its_stop_job():
    wf = yaml.safe_load((WF.parent / "cancel-workflow.yml").read_text())
    assert "concurrency" not in wf["jobs"]["stop"]          # a running build holds its video's group
    assert wf["jobs"]["mark"]["concurrency"]["group"] == "shorts-job-${{ needs.stop.outputs.job }}"
    assert wf["jobs"]["mark"]["needs"] == "stop"
    daily = yaml.safe_load(WF.read_text())
    assert "startsWith(github.event.comment.body, 'cancel')" in daily["jobs"]["command"]["if"]


def test_build_can_be_started_by_dispatch_for_restart_from_topic():
    daily = yaml.safe_load(WF.read_text())
    assert "build_job" in daily[True]["workflow_dispatch"]["inputs"]
    assert "!cancelled()" in daily["jobs"]["build"]["if"] and "build_job" in daily["jobs"]["build"]["if"]
    assert "build_job" in daily["jobs"]["research"]["if"]
    assert "startsWith(github.event.comment.body, 'restart')" in daily["jobs"]["command"]["if"]


def test_build_uploads_a_new_preview_on_every_build():
    """A rebuild renders a new video, so the build must upload it (--again), not keep the stale preview."""
    from pathlib import Path
    wf = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "daily-shorts.yml").read_text()
    assert 'publish.py --preview "$JOB" --again' in wf


def test_cancel_stops_only_this_videos_runs():
    """Cancel/restart on one video must never stop another video's build, a research run or a schedule."""
    text = (WF.parent / "cancel-workflow.yml").read_text()
    assert "issuebot.py runs-to-stop --job" in text
    wf = yaml.safe_load(text)
    assert wf["jobs"]["stop"]["outputs"]["job"] == "${{ steps.check.outputs.job }}"


def test_runs_are_named_after_their_video_and_queue_per_video():
    """GitHub keeps only ONE waiting run per concurrency group (a third silently cancels the second), so no
    shared group for all videos: each video has its own, research and scheduling have one each."""
    daily = yaml.safe_load(WF.read_text())
    assert "github.event.issue.title" in daily["run-name"] and "Build again" in daily["run-name"]
    groups = {n: j.get("concurrency", {}).get("group") for n, j in daily["jobs"].items()}
    # the daily research shares one group; every New video gets its own (run id), so none waits behind or pushes out another
    assert groups["research"].startswith("shorts-research-") and "github.run_id" in groups["research"]
    assert groups["command"] == "shorts-issue-${{ github.event.issue.number }}"
    assert groups["build"].startswith("shorts-job-")
    assert groups["publish"] == "shorts-schedule"
    for f in WF.parent.glob("*.yml"):
        assert "group: shorts-state" not in f.read_text(), f.name


def test_new_workflow_dispatch_runs_its_own_research_into_its_own_list():
    daily = yaml.safe_load(WF.read_text())
    assert "new_workflow" in daily[True]["workflow_dispatch"]["inputs"]
    steps = daily["jobs"]["research"]["steps"]
    names = [s.get("name", "") for s in steps]
    reserve = names.index("New workflow, reserve its own job and story list")
    research = names.index("Research (researcher agent)")
    assert reserve < research and "issuebot.py new-workflow" in steps[reserve]["run"]
    assert "Save the 10 candidates to $NEW_FILE" in steps[research]["run"]
    assert "steps.reuse.outputs.job || 'auto'" in steps[names.index("Open the pick issue")]["run"]
    assert "failure()" in steps[names.index("Mark the new workflow's research failed")]["if"]


def test_agents_never_leave_helpers_running_in_the_background():
    """W6_Live (2026-12-17): the build's Claude backgrounded the asset-finder and ended; claude -p killed it after 10 min."""
    import yaml
    wf = yaml.safe_load(WF.read_text())
    assert wf["env"]["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] == "1"
    assert wf["env"]["CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"] == "0"
    steps = wf["jobs"]["build"]["steps"]
    build = next(s for s in steps if s.get("name", "").startswith("Build the video"))
    assert "in the foreground" in build["run"] and "jobrecord.py stamp" in build["run"]
    told = next(s for s in steps if s.get("name") == "Tell Mitch it failed")
    assert "jobrecord.py mark-failed" in told["run"]


def test_publish_run_catches_up_approved_videos_a_dropped_run_left_behind():
    daily = yaml.safe_load(WF.read_text())
    names = [st.get("name", "") for st in daily["jobs"]["publish"]["steps"]]
    assert any(n.startswith("Catch up approved") for n in names)


def test_daily_start_has_many_off_peak_cron_chances_and_a_guard():
    """GitHub drops most timer runs: eight chances 12:03-13:48 UTC, none on a :00/:15/:30 mark, guarded to one start a day."""
    daily = yaml.safe_load(WF.read_text())
    crons = [c["cron"] for c in daily[True]["schedule"]]
    assert len(crons) >= 6
    for c in crons:
        minute, hour = c.split()[:2]
        assert hour in ("12", "13") and int(minute) % 15 != 0, c
    guard = daily["jobs"]["guard"]
    assert guard["if"] == "github.event_name == 'schedule'"
    run = guard["steps"][0]["run"]
    assert "shorts-job" in run and "T11:00:00Z" in run and "$GITHUB_RUN_ID" in run
    assert "needs.guard.outputs.skip != 'true'" in daily["jobs"]["research"]["if"]
