"""Run a Claude Code step and record what it cost in tokens, so savings can be measured (Efficiency).

    python pipeline/claude_usage.py run --label build --job job-0005 -- claude -p "..." --model ...
        Runs the claude command with --output-format json, prints the agent's final message exactly as the
        plain run did, then one usage line. Saves data/usage/<date>-<run id>-<label>.json (kept on the
        pipeline-state branch) and, with --job, adds the numbers to the job record's outputs.claude_usage.
        Exits with claude's own exit code (1 if claude reported an error).
    python pipeline/claude_usage.py report [--days 14]
        Totals per label (research, build) from data/usage/: runs, turns, input, cache, output tokens.

The run itself is unchanged: same prompt, model, tools and permissions. Only the output format differs.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMIT_EXIT = 75   # EX_TEMPFAIL: Claude's usage limit is used up. Not a pipeline bug; the workflow keeps going without Claude.
LIMIT_RE = re.compile(r"usage limit|limit reached|hit your [\w-]+(?: \w+)? limit|resets \d{1,2}(?::\d\d)?\s*[ap]m|out of (?:extra )?usage|rate.?limit|"
                      r"credit balance is too low|quota (?:exceeded|exhausted)|too many requests|\b429\b", re.I)
USAGE_DIR = ROOT / "data" / "usage"
TOKEN_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")


def summarize(result: dict) -> dict:
    """The numbers worth keeping from claude's --output-format json result."""
    usage = result.get("usage") or {}
    out = {k: int(usage.get(k) or 0) for k in TOKEN_KEYS}
    out["total_tokens"] = sum(out.values())
    out["num_turns"] = int(result.get("num_turns") or 0)
    out["duration_s"] = round((result.get("duration_ms") or 0) / 1000)
    if result.get("total_cost_usd") is not None:   # API-price equivalent; a subscription token is not billed per call
        out["cost_usd_equiv"] = round(float(result["total_cost_usd"]), 4)
    models = result.get("modelUsage") or {}
    if models:
        out["models"] = sorted(models)
    out["is_error"] = bool(result.get("is_error"))
    return out


def usage_line(label: str, s: dict) -> str:
    return (f"[claude usage] {label}: {s['num_turns']} turns, {s['duration_s']} s, "
            f"input {s['input_tokens']:,}, cache write {s['cache_creation_input_tokens']:,}, "
            f"cache read {s['cache_read_input_tokens']:,}, output {s['output_tokens']:,}"
            + (f", about ${s['cost_usd_equiv']} at API prices" if "cost_usd_equiv" in s else ""))


def with_json_output(cmd: list[str]) -> list[str]:
    cmd = list(cmd)
    if "--output-format" in cmd:
        i = cmd.index("--output-format")
        del cmd[i:i + 2]
    return cmd + ["--output-format", "json"]


def save(label: str, job: str | None, s: dict) -> Path:
    now = datetime.now(timezone.utc)
    rec = {"label": label, "job": job, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
           "run_id": os.environ.get("GITHUB_RUN_ID", "local"), **s}
    USAGE_DIR.mkdir(parents=True, exist_ok=True)
    path = USAGE_DIR / f"{now:%Y-%m-%d}-{rec['run_id']}-{label}.json"
    path.write_text(json.dumps(rec, indent=2) + "\n")
    if job:
        jp = ROOT / "jobs" / f"{job}.json"
        if jp.exists():
            try:
                j = json.loads(jp.read_text())
                j.setdefault("outputs", {}).setdefault("claude_usage", []).append(rec)
                jp.write_text(json.dumps(j, indent=2) + "\n")
            except (OSError, ValueError) as e:      # never fail the build over a usage note
                print(f"[claude usage] could not add to {jp.name}: {e}", file=sys.stderr)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as f:
            f.write(usage_line(label, s).replace("[claude usage] ", "**Claude usage** ") + "\n")
    return path


def is_limit(text: str) -> bool:
    """True when claude's message says the plan's usage limit (daily, weekly, session) is used up."""
    return bool(LIMIT_RE.search(text or ""))


def report_limit(label: str, job: str | None) -> None:
    print(f"[claude usage] {label}: Claude usage limit reached. Nothing else here needs Claude; "
          "the job is paused and `retry` runs it again once the limit resets.", flush=True)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a") as f:
            f.write("claude_limit=true\n")
    try:
        USAGE_DIR.mkdir(parents=True, exist_ok=True)
        (USAGE_DIR / "claude_limit.json").write_text(json.dumps(
            {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "label": label, "job": job}) + "\n")
    except OSError:
        pass


def save_last(label: str, job: str | None, rc: int, text: str) -> None:
    """Keep the tail of claude's output so a failed step can say WHY (failure_reason.py reads it)."""
    try:
        USAGE_DIR.mkdir(parents=True, exist_ok=True)
        (USAGE_DIR / "last_run.txt").write_text(json.dumps({"label": label, "job": job, "rc": rc, "tail": text[-1500:]}) + "\n")
    except OSError:
        pass


def cmd_run(args) -> int:
    cmd = with_json_output(args.cmd[1:] if args.cmd[:1] == ["--"] else args.cmd)
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if proc.stderr:
        sys.stderr.write(proc.stderr)
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        sys.stdout.write(proc.stdout)
        save_last(args.label, args.job, proc.returncode, proc.stdout + (proc.stderr or ""))
        if proc.returncode and is_limit(proc.stdout + (proc.stderr or "")):
            report_limit(args.label, args.job)
            return LIMIT_EXIT                   # not JSON (old CLI, crash): show it as it came
        print(f"[claude usage] {args.label}: no usage data (claude output was not JSON)")
        return proc.returncode
    print(result.get("result") or "", flush=True)
    save_last(args.label, args.job, proc.returncode, str(result.get("result") or "") + (proc.stderr or ""))
    s = summarize(result)
    if (s["is_error"] or proc.returncode) and is_limit(str(result.get("result") or "") + (proc.stderr or "")):
        report_limit(args.label, args.job)
        return LIMIT_EXIT
    print(usage_line(args.label, s), flush=True)
    try:
        save(args.label, args.job, s)
    except OSError as e:
        print(f"[claude usage] not saved: {e}", file=sys.stderr)
    if proc.returncode:
        return proc.returncode
    return 1 if s["is_error"] else 0


def cmd_report(args) -> int:
    since = (datetime.now(timezone.utc) - timedelta(days=args.days)).strftime("%Y-%m-%d")
    rows: dict[str, list[dict]] = {}
    for p in sorted(USAGE_DIR.glob("*.json")) if USAGE_DIR.exists() else []:
        if p.name[:10] < since:
            continue
        try:
            r = json.loads(p.read_text())
        except ValueError:
            continue
        rows.setdefault(r.get("label", "?"), []).append(r)
    if not rows:
        print(f"no Claude usage recorded in data/usage/ in the last {args.days} days")
        return 0
    for label, rs in sorted(rows.items()):
        n = len(rs)
        avg = {k: sum(r.get(k, 0) for r in rs) // n for k in (*TOKEN_KEYS, "total_tokens", "num_turns")}
        print(f"{label}: {n} runs, per run on average {avg['num_turns']} turns, {avg['total_tokens']:,} tokens "
              f"(input {avg['input_tokens']:,}, cache write {avg['cache_creation_input_tokens']:,}, "
              f"cache read {avg['cache_read_input_tokens']:,}, output {avg['output_tokens']:,})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="sub", required=True)
    r = sub.add_parser("run")
    r.add_argument("--label", required=True)
    r.add_argument("--job")
    r.add_argument("cmd", nargs=argparse.REMAINDER)
    rp = sub.add_parser("report")
    rp.add_argument("--days", type=int, default=14)
    args = ap.parse_args(argv)
    return cmd_run(args) if args.sub == "run" else cmd_report(args)


if __name__ == "__main__":
    sys.exit(main())
