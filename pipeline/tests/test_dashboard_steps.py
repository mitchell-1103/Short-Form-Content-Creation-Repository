"""Every part of the status page must show the same step (Mitch, 2026-12-16: never a mismatch).
Runs dashboard/tests/steps_agree.js (real page, fake GitHub data, headless browser). Skipped where node/playwright is missing."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_every_part_of_the_page_shows_the_same_step():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    probe = subprocess.run([node, "-e", "require('playwright')"], capture_output=True, text=True)
    if probe.returncode:
        pytest.skip("playwright (node) is not installed")
    r = subprocess.run([node, str(ROOT / "dashboard/tests/steps_agree.js")], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stdout + r.stderr


def test_a_401_never_erases_the_saved_token():
    """Mitch 2026-12-28: buttons turned off by themselves. Only Disconnect may remove the token."""
    from pathlib import Path
    html = (Path(__file__).resolve().parents[2] / "dashboard/status/index.html").read_text()
    erasers = [l for l in html.splitlines() if "localStorage.removeItem(KEY)" in l]
    assert len(erasers) == 1 and "kdis" in erasers[0], erasers
    assert "restoreToken" in html and "storage.persist" in html
