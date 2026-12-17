"""tools/state.sh: two runs for two different videos save at once, and neither overwrites the other's state."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

STATE = Path(__file__).resolve().parents[2] / "tools" / "state.sh"
pytestmark = pytest.mark.skipif(not shutil.which("git") or not shutil.which("bash"), reason="needs git and bash")


def sh(cmd, cwd, tmp=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    if tmp:
        Path(tmp).mkdir(exist_ok=True)
        env["RUNNER_TEMP"] = str(tmp)
    return subprocess.run(cmd, cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout


def test_parallel_saves_keep_both_videos(tmp_path):
    sh(["git", "init", "-q", "--bare", "remote.git"], tmp_path)
    for run in ("a", "b"):
        sh(["git", "clone", "-q", "remote.git", run], tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    sh(["git", "commit", "-q", "--allow-empty", "-m", "init"], a)
    (a / "jobs").mkdir()
    (a / "jobs" / "job-0001.json").write_text('{"v": 1}')
    (a / "jobs" / "job-0002.json").write_text('{"v": 1}')
    sh(["bash", str(STATE), "save", "seed"], a, tmp_path / "ta")

    sh(["bash", str(STATE), "restore"], a, tmp_path / "ta")      # both runs start from the same state
    sh(["bash", str(STATE), "restore"], b, tmp_path / "tb")
    (a / "jobs" / "job-0001.json").write_text('{"v": "a"}')       # run A works on video 1
    (b / "jobs" / "job-0002.json").write_text('{"v": "b"}')       # run B works on video 2
    (b / "jobs" / "job-0003.json").write_text('{"v": "new"}')
    sh(["bash", str(STATE), "save", "A"], a, tmp_path / "ta")
    out = sh(["bash", str(STATE), "save", "B"], b, tmp_path / "tb")
    assert "job-0001" not in out                                   # B never writes back the stale copy of video 1

    sh(["git", "clone", "-q", "-b", "pipeline-state", "remote.git", "check"], tmp_path)
    jobs = tmp_path / "check" / "jobs"
    assert (jobs / "job-0001.json").read_text() == '{"v": "a"}'
    assert (jobs / "job-0002.json").read_text() == '{"v": "b"}'
    assert (jobs / "job-0003.json").read_text() == '{"v": "new"}'
