"""Small helpers for reading and writing job records (jobs/<id>.json).

Used by the dashboard and the publisher. The status rules live in CLAUDE.md:
only the dashboard's Approve button sets "approved".
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

STAGES = ["research", "script", "assets", "edit", "review", "publish"]
STATUSES = ["queued", "running", "done", "failed", "awaiting", "approved", "rejected"]
JOB_ID_RE = re.compile(r"^job-\d{4,}$")
SAMPLE_FILE = "sample-job.json"


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def valid_id(job_id: str) -> bool:
    return bool(JOB_ID_RE.match(job_id or ""))


def job_path(root: Path, job_id: str) -> Path:
    if not valid_id(job_id):
        raise ValueError(f"bad job id: {job_id!r}")
    return root / "jobs" / f"{job_id}.json"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    """Write atomically, so a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load(root: Path, job_id: str) -> dict:
    return read_json(job_path(root, job_id))


def save(root: Path, job: dict) -> None:
    job["updated_at"] = now()
    write_json(job_path(root, job["id"]), job)


def log(job: dict, message: str, level: str = "info") -> None:
    job.setdefault("logs", []).append({"time": now(), "level": level, "message": message})


def set_state(job: dict, stage: str, status: str, message: str | None = None, level: str = "info") -> None:
    if stage not in STAGES or status not in STATUSES:
        raise ValueError(f"bad stage/status: {stage}/{status}")
    job["stage"], job["status"] = stage, status
    job.setdefault("timestamps", {})[f"{stage}_{status}"] = now()
    if message:
        log(job, message, level)


def list_jobs(root: Path) -> list[dict]:
    """Every real job record (the sample record is skipped), newest id first."""
    jobs = []
    for p in sorted((root / "jobs").glob("job-*.json"), reverse=True):
        if p.name == SAMPLE_FILE or not valid_id(p.stem):
            continue
        try:
            job = read_json(p)
        except (OSError, json.JSONDecodeError) as e:
            job = {"id": p.stem, "stage": None, "status": None, "error": f"unreadable record: {e}"}
        job.setdefault("id", p.stem)
        jobs.append(job)
    return jobs


def parse_time(text):
    """An ISO time as an aware UTC datetime, or None."""
    from datetime import datetime, timezone
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def mode(job: dict) -> str:
    """"daily": the main workflow (7 AM research, 4 PM publish slot). "instant": one made with Create new workflow
    (starts on its own research right away; see templates/automation.json instant_public_on_approve). "auto": the
    fully automatic daily video (Mitch, 2026-12-30): builds from 4:30 PM New York, picks and approves itself, public at 9 PM."""
    m = (job.get("inputs") or {}).get("mode")
    return m if m in ("instant", "auto") else "daily"


def candidates_file(job: dict) -> str | None:
    """The story list this job picks from (relative path). A workflow started with "Create new workflow" does its own
    research into its own file (inputs.candidates_file); otherwise it is the day's list."""
    inp = job.get("inputs") or {}
    if inp.get("candidates_file"):
        return str(inp["candidates_file"])
    return f"data/research/{inp['research_date']}/candidates.json" if inp.get("research_date") else None


def next_id(root: Path) -> str:
    nums = [int(p.stem.split("-")[1]) for p in (root / "jobs").glob("job-*.json") if valid_id(p.stem)]
    nums += [int(p.name.split("-")[1]) for p in (root / "data").glob("job-*") if valid_id(p.name)]
    return f"job-{(max(nums) if nums else 0) + 1:04d}"


def mark_failed(root: Path, job_id: str, why: str) -> bool:
    """Set the job's current stage to failed when a run died while it was queued or running.
    Returns True when the record changed; a finished, awaiting or already failed stage is left as it is."""
    job = load(root, job_id)
    if job.get("status") not in ("queued", "running") or job.get("stage") not in STAGES:
        return False
    set_state(job, job["stage"], "failed", f"{job['stage'].capitalize()} stage failed: {why}", "error")
    save(root, job)
    return True


def mark_claude_limit(root: Path, job_id: str, why: str = "") -> bool:
    """Claude's usage limit stopped this job's Claude step. Not an error: the stage is set to failed (so `retry` and
    the dashboard's Restart work) with a warn log and outputs.claude_limit, and nothing is uploaded. job_id "auto" =
    the newest job still at research queued/running (the daily research, whose id the researcher chose)."""
    if job_id == "auto":
        cand = [j for j in list_jobs(root) if j.get("stage") == "research" and j.get("status") in ("queued", "running")]
        if not cand:
            return False
        job_id = cand[0]["id"]
    job = load(root, job_id)
    if job.get("status") not in ("queued", "running") or job.get("stage") not in STAGES:
        return False
    set_state(job, job["stage"], "failed",
              "Paused: Claude usage limit reached. Nothing is broken; retry once your Claude usage resets." + (f" {why}" if why else ""), "warn")
    msg = ""
    try:
        msg = json.loads((root / "data" / "usage" / "last_run.txt").read_text()).get("tail") or ""
    except (OSError, ValueError):
        pass
    import failure_reason
    job.setdefault("outputs", {})["claude_limit"] = {"at": now(), "stage": job["stage"], "says": failure_reason.limit_sentence(msg)}
    save(root, job)
    return True


def retire_failed_research(root: Path, job_id: str) -> bool:
    """Dashboard Cancel / Restart for a research that failed or paused (Claude limit): it has no pick issue, so the
    dashboard dispatches the workflow with retire_job. Only a failed research job is ever retired; anything else is
    left as it is. The job ends as cancelled (step 0) and the dashboard falls back to "Start research"."""
    job = load(root, job_id)
    if job.get("stage") != "research" or job.get("status") != "failed":
        return False
    job.setdefault("outputs", {})["cancelled_at"] = now()
    set_state(job, "research", "rejected", "Cancelled from the dashboard after research failed or paused")
    save(root, job)
    return True


def stamp(root: Path, job_id: str, key: str) -> None:
    """Write timestamps[key] = now (for example build_started, which the dashboard uses for the build time)."""
    job = load(root, job_id)
    job.setdefault("timestamps", {})[key] = now()
    save(root, job)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Job record helpers for the workflows.")
    sub = ap.add_subparsers(dest="command", required=True)
    mf = sub.add_parser("mark-failed", help="mark a stage that was left queued/running as failed")
    mf.add_argument("--job", required=True)
    mf.add_argument("--why", required=True)
    cl = sub.add_parser("claude-limit", help="pause a job because Claude's usage limit is used up (not an error)")
    cl.add_argument("--job", required=True)
    rt = sub.add_parser("retire", help="end a failed/paused research job (dashboard Cancel / Restart research)")
    rt.add_argument("--job", required=True)
    st = sub.add_parser("stamp", help="write timestamps.<key> = now")
    st.add_argument("--job", required=True)
    st.add_argument("--key", required=True, choices=["build_started"])
    for sp in (mf, cl, rt, st):
        sp.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    a = ap.parse_args()
    if a.command == "claude-limit":
        print("paused (Claude limit)" if mark_claude_limit(Path(a.root), a.job) else "left as it is")
        raise SystemExit(0)
    if not valid_id(a.job):
        ap.error(f"bad job id: {a.job}")
    if a.command == "retire":
        print("retired" if retire_failed_research(Path(a.root), a.job) else "left as it is")
    elif a.command == "stamp":
        stamp(Path(a.root), a.job, a.key)
        print(f"{a.key} set")
    else:
        print("marked failed" if mark_failed(Path(a.root), a.job, a.why) else "left as it is")
