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
