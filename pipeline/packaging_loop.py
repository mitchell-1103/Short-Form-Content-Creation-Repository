"""Packaging learning loop: compare title patterns, hook types, hashtag sets and so on across published videos.

    python pipeline/packaging_loop.py report [--root DIR]

It joins two things we already keep:
- jobs/<id>.json outputs.packaging, saved by publish.py at upload (title_pattern, hook_type, format,
  hashtag_set, cta_type, comment_type, series, ...);
- this channel's own YouTube Studio numbers that Mitch adds to templates/formats.json
  (any format's performance.videos: job id, viewed_pct, avg_pct_viewed, avg_view_duration_s, views_7d,
  optional likes, comments, shares, subs_gained).

Honesty rule: until a group holds templates/publish-rules.json learning_loop.min_videos_per_group videos
(5), the report says "not enough data" and shows no averages and no winner. Even after that it only lists
averages, because a handful of videos cannot prove a cause. Free, offline, no APIs.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobrecord  # noqa: E402

METRICS = ["views_7d", "viewed_pct", "avg_pct_viewed", "avg_view_duration_s", "likes", "comments", "shares", "subs_gained"]


def studio_numbers(root: Path) -> dict:
    """job id -> metrics dict, from every format's performance.videos."""
    path = root / "templates" / "formats.json"
    out = {}
    if not path.exists():
        return out
    data = jobrecord.read_json(path)
    for f in data.get("formats", []):
        for v in (f.get("performance") or {}).get("videos") or []:
            if isinstance(v, dict) and v.get("job"):
                out[v["job"]] = v
            elif isinstance(v, dict) and v.get("job_id"):
                out[v["job_id"]] = v
    return out


def collect(root: Path) -> list[dict]:
    nums = studio_numbers(root)
    rows = []
    for job in jobrecord.list_jobs(root):
        pk = (job.get("outputs") or {}).get("packaging")
        if not pk or job["id"] not in nums:
            continue
        rows.append({"id": job["id"], **pk, **{m: nums[job["id"]].get(m) for m in METRICS}})
    return rows


def report(root: Path) -> list[str]:
    rules = jobrecord.read_json(root / "templates" / "publish-rules.json")
    loop = rules.get("learning_loop", {})
    need = loop.get("min_videos_per_group", 5)
    rows = collect(root)
    lines = [f"{len(rows)} published video(s) with both a packaging record and YouTube Studio numbers."]
    if not rows:
        lines.append("Not enough data: no results to compare yet. Nothing is claimed about what works.")
        return lines
    for key in loop.get("group_by", []):
        groups: dict = {}
        for r in rows:
            if r.get(key):
                groups.setdefault(r[key], []).append(r)
        lines.append(f"\nBy {key}:")
        if not groups:
            lines.append("  no videos have this field set")
        for val, rs in sorted(groups.items(), key=lambda kv: str(kv[0])):
            if len(rs) < need:
                lines.append(f"  {val}: {len(rs)} video(s), not enough data (need {need})")
                continue
            avgs = []
            for m in METRICS:
                vals = [r[m] for r in rs if isinstance(r.get(m), (int, float))]
                if vals:
                    avgs.append(f"{m} {sum(vals) / len(vals):.1f} (n={len(vals)})")
            lines.append(f"  {val}: {len(rs)} videos; " + ", ".join(avgs))
    lines.append("\nAverages are not proof of cause: pattern, topic and day all differ. Mitch decides any rule change.")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["report"])
    ap.add_argument("--root", default=str(jobrecord.REPO))
    a = ap.parse_args(argv)
    print("\n".join(report(Path(a.root))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
