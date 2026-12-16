"""Packaging learning loop: compare title patterns, hook types, hashtag sets and so on across published videos.

    python pipeline/packaging_loop.py report [--root DIR]
    python pipeline/packaging_loop.py rotation [--root DIR]

It joins two things we already keep:
- jobs/<id>.json outputs.packaging, saved by publish.py at upload (title_pattern, hook_type, format,
  hashtag_set, cta_type, comment_type, series, ...);
- this channel's own YouTube Studio numbers that Mitch adds to templates/formats.json
  (any format's performance.videos: job id, viewed_pct, avg_pct_viewed, avg_view_duration_s, views_7d,
  optional engaged_views_7d, likes, comments, shares, subs_gained).

How to read the numbers (Mitch, 2026-12-16): since 2025-03-31 YouTube counts a Shorts view on every play or
replay, even a one-second swipe, so raw views (views_7d) say little. The headline metric is viewed_pct
("Viewed vs swiped away", Studio > Content > Shorts), then avg_pct_viewed, then likes per 100 views (engaged
views when entered, else raw views). Raw views are listed last, labelled as plays.

`rotation` lists the last hook types and formats and suggests which to use next, so every daily slot is a
test (hook types and formats rotate on purpose). Fit to the story still comes first; rotation breaks ties.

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

# Order matters: the headline metric first, raw plays (inflated since 2025-03-31) near the end.
METRICS = ["viewed_pct", "avg_pct_viewed", "likes_per_100", "avg_view_duration_s", "engaged_views_7d",
           "views_7d", "comments", "shares", "subs_gained", "likes"]
LABELS = {"views_7d": "views_7d (raw plays)"}
HEADLINE = "viewed_pct"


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
        n = nums[job["id"]]
        row = {"id": job["id"], **pk, **{m: n.get(m) for m in METRICS if m != "likes_per_100"}}
        denom = n.get("engaged_views_7d") or n.get("views_7d")
        if isinstance(n.get("likes"), (int, float)) and isinstance(denom, (int, float)) and denom > 0:
            row["likes_per_100"] = round(100 * n["likes"] / denom, 2)
        rows.append(row)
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
    base = [r[HEADLINE] for r in rows if isinstance(r.get(HEADLINE), (int, float))]
    channel = sum(base) / len(base) if len(base) >= need else None
    if channel is None:
        lines.append(f"Channel {HEADLINE} (viewed vs swiped away): not enough data yet "
                     f"({len(base)} of {need} videos with the number).")
    else:
        lines.append(f"Channel {HEADLINE} (viewed vs swiped away) average: {channel:.1f}% over {len(base)} videos.")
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
                    avg = sum(vals) / len(vals)
                    extra = f" ({avg - channel:+.1f} vs channel)" if m == HEADLINE and channel is not None else ""
                    avgs.append(f"{LABELS.get(m, m)} {avg:.1f}{extra} (n={len(vals)})")
            lines.append(f"  {val}: {len(rs)} videos; " + ", ".join(avgs))
    lines.append("\nAverages are not proof of cause: pattern, topic and day all differ. Mitch decides any rule change.")
    return lines


def rotation(root: Path, recent: int = 4) -> list[str]:
    """Which hook type and format to use next, from the last uploads' packaging records (newest first)."""
    jobs = [j for j in jobrecord.list_jobs(root) if (j.get("outputs") or {}).get("packaging")][:recent]
    fmts = {}
    path = root / "templates" / "formats.json"
    if path.exists():
        for f in jobrecord.read_json(path).get("formats", []):
            fmts[f.get("id")] = f.get("hook_type")
    hooks = sorted({h for h in fmts.values() if h} | set(HOOK_TYPES))
    used_h = [(j["outputs"]["packaging"].get("hook_type") or "?") for j in jobs]
    used_f = [(j["outputs"]["packaging"].get("format") or "?") for j in jobs]
    lines = [f"Last {len(jobs)} upload(s), newest first:"]
    for j, h, f in zip(jobs, used_h, used_f):
        lines.append(f"  {j['id']}: hook {h}, format {f}")
    if not jobs:
        lines.append("  none yet: any hook type and format is fine, pick by story fit.")
    if len(used_h) >= 2 and used_h[0] == used_h[1] != "?":
        lines.append(f"WARNING: the last two videos both used the '{used_h[0]}' hook; use a different one.")
    if len(used_f) >= 2 and used_f[0] == used_f[1] != "?":
        lines.append(f"WARNING: the last two videos both used format {used_f[0]}; use a different one if the story fits.")
    def age(seq, x):
        return seq.index(x) if x in seq else len(seq) + 1  # never used = oldest
    next_h = sorted(hooks, key=lambda h: -age(used_h, h))
    next_f = sorted(fmts, key=lambda f: -age(used_f, f))
    lines.append("Next hook type, least recently used first: " + ", ".join(next_h))
    lines.append("Next format, least recently used first: " + ", ".join(next_f))
    lines.append("Story fit comes first; use this order only to break ties, so each daily video is a clean test.")
    return lines


HOOK_TYPES = ["shocking number", "contradiction", "direct question", "bold claim"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["report", "rotation"])
    ap.add_argument("--root", default=str(jobrecord.REPO))
    a = ap.parse_args(argv)
    fn = report if a.command == "report" else rotation
    print("\n".join(fn(Path(a.root))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
