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
        assert any("tools/state.sh save" in s.get("run", "") for s in job["steps"]), name


def test_every_claude_call_uses_the_model_from_the_workflow_env():
    wf = yaml.safe_load(WF.read_text())
    assert wf["env"]["ANTHROPIC_MODEL"] == "claude-sonnet-5-5"
    calls = [(n, s["run"]) for n, j in wf["jobs"].items() for s in j["steps"] if "claude -p" in s.get("run", "")]
    assert len(calls) == 2
    for name, run in calls:
        assert '--model "$ANTHROPIC_MODEL"' in run, name
