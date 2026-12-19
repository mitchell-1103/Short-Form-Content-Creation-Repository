"""claude_usage.py: same claude run, plus a token log."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claude_usage as cu  # noqa: E402

RESULT = {"type": "result", "is_error": False, "result": "job-0009 is at review/awaiting.", "num_turns": 42,
          "duration_ms": 300000, "total_cost_usd": 1.234,
          "usage": {"input_tokens": 100, "cache_creation_input_tokens": 2000, "cache_read_input_tokens": 300000,
                    "output_tokens": 5000}, "modelUsage": {"claude-sonnet-5-5": {}}}


def fake_claude(tmp_path, payload, code=0):
    f = tmp_path / "fake_claude.py"
    f.write_text(f"import sys\nprint({payload!r})\nsys.exit({code})\n")
    return [sys.executable, str(f)]


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(cu, "ROOT", tmp_path)
    monkeypatch.setattr(cu, "USAGE_DIR", tmp_path / "data" / "usage")
    monkeypatch.setenv("GITHUB_RUN_ID", "777")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "job-0009.json").write_text(json.dumps({"id": "job-0009", "outputs": {}}))
    return tmp_path


def test_run_prints_the_result_and_saves_usage(root, capsys):
    code = cu.main(["run", "--label", "build", "--job", "job-0009", "--", *fake_claude(root, json.dumps(RESULT))])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("job-0009 is at review/awaiting.")
    assert "42 turns" in out and "cache read 300,000" in out
    saved = list((root / "data" / "usage").glob("*-777-build.json"))
    assert len(saved) == 1 and json.loads(saved[0].read_text())["total_tokens"] == 307100
    job = json.loads((root / "jobs" / "job-0009.json").read_text())
    assert job["outputs"]["claude_usage"][0]["num_turns"] == 42


def test_error_result_fails_the_step(root):
    bad = dict(RESULT, is_error=True)
    assert cu.main(["run", "--label", "build", "--", *fake_claude(root, json.dumps(bad))]) == 1


def test_non_json_output_passes_through_with_claudes_exit_code(root, capsys):
    assert cu.main(["run", "--label", "research", "--", *fake_claude(root, "plain text", code=3)]) == 3
    assert "plain text" in capsys.readouterr().out


def test_output_format_is_forced_to_json():
    assert cu.with_json_output(["claude", "-p", "x", "--output-format", "text"])[-2:] == ["--output-format", "json"]
    assert cu.with_json_output(["claude", "-p", "x"]).count("--output-format") == 1


def test_report(root, capsys):
    cu.main(["run", "--label", "build", "--", *fake_claude(root, json.dumps(RESULT))])
    capsys.readouterr()
    cu.main(["report"])
    assert "build: 1 runs" in capsys.readouterr().out


def test_limit_message_is_recognised_and_exits_75(root, capsys, monkeypatch):
    out = root / "gh_out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    r = {"is_error": True, "result": "Claude AI usage limit reached|1766000000", "usage": {}}
    import subprocess as sp
    monkeypatch.setattr(cu.subprocess, "run", lambda *a, **k: sp.CompletedProcess(a, 1, json.dumps(r), ""))
    assert cu.main(["run", "--label", "build", "--", "claude", "-p", "x"]) == cu.LIMIT_EXIT
    assert "claude_limit=true" in out.read_text()
    assert cu.is_limit("You've hit your weekly limit") and not cu.is_limit("script failed: bad hook")


def test_mark_claude_limit_pauses_job_and_retry_clears_it(tmp_path):
    import jobrecord, flowstep
    (tmp_path / "jobs").mkdir()
    job = {"id": "job-0009", "topic": "t", "stage": "script", "status": "running", "outputs": {}, "logs": [], "checks": [], "timestamps": {}}
    jobrecord.save(tmp_path, job)
    assert jobrecord.mark_claude_limit(tmp_path, "job-0009")
    j = jobrecord.load(tmp_path, "job-0009")
    assert j["status"] == "failed" and j["outputs"]["claude_limit"] and j["logs"][-1]["level"] == "warn"
    st = flowstep.daily_step(j)
    assert st["label"].startswith("Paused") and "retry" in st["allowed"]


def test_failed_or_paused_research_always_has_an_action(tmp_path):
    """Mitch 2026-12-18: after the Claude limit the dashboard showed Paused with Restart and Cancel greyed out.
    A failed or paused state must never leave the viewer with nothing to press."""
    import flowstep, jobrecord
    (tmp_path / "jobs").mkdir()
    base = {"id": "job-0010", "topic": "t", "outputs": {}, "logs": [], "checks": [], "timestamps": {}}
    for stage, status, out in [("research", "failed", {"claude_limit": {"at": "x"}}), ("research", "failed", {}),
                               ("script", "failed", {"claude_limit": {"at": "x"}}), ("edit", "failed", {}), ("publish", "failed", {})]:
        st = flowstep.daily_step({**base, "stage": stage, "status": status, "outputs": out})
        assert st["who"] == "failed" and st["allowed"], (stage, out, st)
    st = flowstep.daily_step({**base, "stage": "research", "status": "failed", "outputs": {"claude_limit": {"at": "x"}}})
    assert st["label"].startswith("Paused") and "restart_all" in st["allowed"] and "cancel" in st["allowed"]
    # the dashboard's Cancel / Restart research (no issue exists): only a failed research is retired
    jobrecord.save(tmp_path, {**base, "stage": "research", "status": "failed", "outputs": {"claude_limit": {"at": "x"}}})
    assert jobrecord.retire_failed_research(tmp_path, "job-0010")
    j = jobrecord.load(tmp_path, "job-0010")
    assert j["status"] == "rejected" and j["outputs"]["cancelled_at"] and flowstep.daily_step(j)["label"] == "Cancelled"
    jobrecord.save(tmp_path, {**base, "id": "job-0011", "stage": "review", "status": "awaiting"})
    assert not jobrecord.retire_failed_research(tmp_path, "job-0011")


def test_five_hour_limit_message_is_a_limit_not_a_failure():
    """job-0012 Nike (2026-12-19): "You've hit your 5-hour limit · resets 10pm (UTC)" was not matched (hyphen), so the
    build was marked failed with a generic 'Tap Restart' instead of paused."""
    assert cu.is_limit("You've hit your 5-hour limit · resets 10pm (UTC)")
    assert not cu.is_limit("Traceback: script_rules failed on hook")


def test_failure_reason_names_why_and_fix():
    import failure_reason as fr
    r = fr.classify("You've hit your 5-hour limit · resets 10pm (UTC)")
    assert r["kind"] == "claude_limit" and "10pm" in r["fix"]
    assert fr.classify("quotaExceeded")["kind"] == "upload_quota"
    u = fr.classify("something odd happened\nValueError: bad thing")
    assert u["kind"] == "unknown" and "bad thing" in u["why"] and "run log" in u["fix"]


def test_limit_sentence_says_what_happened_and_when():
    import failure_reason as fr
    s = fr.limit_sentence("You've hit your 5-hour limit · resets 10pm (UTC)")
    assert "5-hour limit" in s and "5 PM Toronto" in s and "Restart" in s
