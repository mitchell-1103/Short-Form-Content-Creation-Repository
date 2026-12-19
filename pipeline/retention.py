"""Where viewers stop watching each posted Short, and the fix for the next script.

Built on the yt-retention skill (.claude/skills/yt-retention, pedrambuilds/youtube-agent-skill, pinned in
.claude/skills/yt-skills.lock.json). The skill reads the curve by hand in YouTube Studio through Chrome; this
wrapper also gets the same curve from the YouTube Analytics API, so the weekly run needs nobody. The drop finder
itself is the skill's own retention.py, run unchanged, with its "intro" window set for Shorts (3 s, not 30 s).

  python pipeline/retention.py due                         posted videos whose curve is due (2+ days live, read < 3 times)
  python pipeline/retention.py keep-words --job ID         at build time: save the word times into data/ID/
  python pipeline/retention.py fetch --job ID              YouTube Analytics -> .retention/ID/curve.txt
  python pipeline/retention.py curve --job ID --file F     save a curve read by hand or through Chrome ("0:07 82%")
  python pipeline/retention.py drops --job ID              the skill's drop finder on the curve + our word times
  python pipeline/retention.py note --job ID --at 0:07 --why "..." --fix "..."
  python pipeline/retention.py notes [--last 15]           what the script-writer reads before every script

Privacy: the raw curve and transcript stay in .retention/ (gitignored, never saved). Only the short notes
(second, why, fix) and the dates read go into data/retention/. Numbers are only ever read, never invented:
no curve means no note.

fetch needs the YouTube sign-in to include the read-only analytics permission (yt-analytics.readonly). Sign in
again with `python pipeline/publish.py --auth` once, then update the YOUTUBE_TOKEN_JSON secret. Until then fetch
says so and exits 3; nothing else breaks.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / ".claude" / "skills" / "yt-retention" / "retention.py"
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
SHORTS_INTRO_S = 3          # the swipe-away window of a Short; the skill's default (30 s) is for long videos
DUE_AFTER_DAYS = 2          # YouTube needs a day or two of views before the curve means anything
REREAD_DAYS = 7
MAX_READS = 3


class NeedsSignIn(RuntimeError):
    pass


def work_dir(job: str, root: Path = ROOT) -> Path:
    d = root / ".retention" / job
    d.mkdir(parents=True, exist_ok=True)
    return d


def state_path(root: Path = ROOT) -> Path:
    return root / "data" / "retention" / "read.json"


def notes_path(root: Path = ROOT) -> Path:
    return root / "data" / "retention" / "notes.md"


def load_state(root: Path = ROOT) -> dict:
    p = state_path(root)
    return json.loads(p.read_text()) if p.exists() else {}


def save_state(state: dict, root: Path = ROOT) -> None:
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")


def job_record(job: str, root: Path = ROOT) -> dict:
    return json.loads((root / "jobs" / f"{job}.json").read_text())


def _parse(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    try:
        t = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def live_since(job: dict) -> dt.datetime | None:
    """When the video went public, or None if it is not a public post (private previews never count)."""
    o = job.get("outputs") or {}
    if not o.get("youtube_video_id") or o.get("youtube_preview"):
        return None
    if job.get("stage") not in ("publish", "track"):
        return None
    if job.get("stage") == "publish" and job.get("status") != "done":
        return None
    t = _parse(o.get("youtube_publish_at")) or _parse(o.get("youtube_uploaded_at"))
    if t is None:  # the affiliate publisher logs the post time only in the job log
        for entry in reversed(job.get("logs") or []):
            if entry.get("stage") == "publish" and entry.get("status") == "done":
                t = _parse(entry.get("at"))
                break
    return t


def due(root: Path = ROOT, now: dt.datetime | None = None) -> list[str]:
    now = now or dt.datetime.now(dt.timezone.utc)
    state, out = load_state(root), []
    for p in sorted((root / "jobs").glob("*.json")):
        if p.stem in ("sample-job",):
            continue
        try:
            job = json.loads(p.read_text())
        except ValueError:
            continue
        since = live_since(job)
        if not since or now - since < dt.timedelta(days=DUE_AFTER_DAYS):
            continue
        s = state.get(p.stem) or {}
        last = _parse(s.get("last_read"))
        if s.get("reads", 0) >= MAX_READS or (last and now - last < dt.timedelta(days=REREAD_DAYS)):
            continue
        out.append(p.stem)
    return out


# ---------------------------------------------------------------- word times -> transcript

def final_speed(root: Path = ROOT) -> float:
    """Playback speed applied after narration (Shorts: templates/brand.json final_speed; affiliate: none)."""
    try:
        brand = json.loads((root / "templates" / "brand.json").read_text())
        return float((brand.get("final_speed") or {}).get("factor", 1.0)) or 1.0
    except (OSError, ValueError, TypeError):
        return 1.0


def word_times(job: str, root: Path = ROOT) -> tuple[list[tuple[float, float, str]], str]:
    """(start, end, word) on the finished video's clock, and how they were found."""
    a = root / "assets" / job
    words: list[tuple[float, float, str]] = []
    kept = root / "data" / job / "word-times.json"
    if kept.exists():                                    # saved by keep-words at build time (finished-video clock)
        return [(float(s), float(e), str(w)) for s, e, w in json.loads(kept.read_text())["words"]], "word-times.json"
    if (a / "words.json").exists():                      # affiliate: ElevenLabs word times, already sped up
        for w in json.loads((a / "words.json").read_text()).get("words", []):
            words.append((float(w["start"]), float(w["end"]), str(w.get("w") or w.get("word") or "")))
        return words, "words.json"
    if (a / "narration.json").exists():                  # Shorts: narration times, before the final speed-up
        k = final_speed(root)
        for sc in json.loads((a / "narration.json").read_text()).get("scenes", []):
            for w in sc.get("words") or []:
                words.append((float(w["start"]) / k, float(w["end"]) / k, str(w.get("word") or w.get("w") or "")))
        return words, "narration.json"
    return [], "none"


def script_lines(job: str, root: Path = ROOT) -> list[str]:
    p = root / "scripts" / f"{job}.json"
    if not p.exists():
        return []
    s = json.loads(p.read_text())
    return [str(sc.get("say") or sc.get("voiceover") or sc.get("text") or "") for sc in s.get("scenes", [])]


def estimated_words(job: str, seconds: float, root: Path = ROOT) -> list[tuple[float, float, str]]:
    """No saved word times (older videos): spread the script's words evenly. Marked as estimated."""
    ws = " ".join(script_lines(job, root)).split()
    if not ws or seconds <= 0:
        return []
    step = seconds / len(ws)
    return [(i * step, (i + 1) * step, w) for i, w in enumerate(ws)]


def srt_clock(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def write_srt(words: list[tuple[float, float, str]], path: Path, per_cue: int = 5) -> None:
    blocks = []
    for n, i in enumerate(range(0, len(words), per_cue), 1):
        chunk = words[i:i + per_cue]
        blocks.append(f"{n}\n{srt_clock(chunk[0][0])} --> {srt_clock(chunk[-1][1])}\n{' '.join(w for _, _, w in chunk)}\n")
    path.write_text("\n".join(blocks))


def video_seconds(job: str, root: Path = ROOT) -> float:
    ws, _ = word_times(job, root)
    if ws:
        return round(max(e for _, e, _ in ws) + 0.3, 2)
    o = job_record(job, root).get("outputs") or {}
    for k in ("duration_s", "video_seconds", "duration"):
        if isinstance(o.get(k), (int, float)):
            return float(o[k])
    return 0.0


def keep_words(job: str, root: Path = ROOT) -> Path | None:
    """Save the word times on the finished video's clock into data/<job>/ (kept between runs; audio is not)."""
    words, how = word_times(job, root)
    if not words or how == "word-times.json":
        return None
    p = root / "data" / job / "word-times.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"from": how, "words": [[round(s, 3), round(e, 3), w] for s, e, w in words]}) + "\n")
    return p


# ---------------------------------------------------------------- the curve

def clock(t: float) -> str:
    t = int(round(t))
    return f"{t // 60}:{t % 60:02d}"


def fetch(job: str, root: Path = ROOT, token: Path | None = None) -> Path:
    """Audience retention from the YouTube Analytics API (read only) into .retention/<job>/curve.txt."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    rec = job_record(job, root)
    vid = (rec.get("outputs") or {}).get("youtube_video_id")
    if not vid:
        raise RuntimeError(f"{job} has no YouTube video id")
    token = token or root / os.environ.get("YOUTUBE_TOKEN_FILE", os.environ.get("YOUTUBE_TOKEN", "token-youtube.json"))
    if not token.exists():
        raise NeedsSignIn("not signed in to YouTube (no token file)")
    creds = Credentials.from_authorized_user_file(str(token), [ANALYTICS_SCOPE])
    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError:
            raise NeedsSignIn("the YouTube sign-in has no analytics permission yet: run "
                              "`python pipeline/publish.py --auth` once and update YOUTUBE_TOKEN_JSON") from None
    seconds = video_seconds(job, root)
    if seconds <= 0:
        raise RuntimeError(f"{job}: video length unknown (no word times)")
    since = live_since(rec) or dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc)
    api = build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)
    try:
        resp = api.reports().query(ids="channel==MINE", startDate=since.date().isoformat(),
                                   endDate=dt.date.today().isoformat(),
                                   metrics="audienceWatchRatio", dimensions="elapsedVideoTimeRatio",
                                   filters=f"video=={vid}").execute()
    except HttpError as e:
        if getattr(e, "status_code", None) in (401, 403) or getattr(getattr(e, "resp", None), "status", 0) in (401, 403):
            raise NeedsSignIn("YouTube refused the analytics read (sign in again with the analytics permission)") from None
        raise
    rows = resp.get("rows") or []
    if len(rows) < 3:
        raise RuntimeError(f"{job}: YouTube has no retention curve yet (too few views)")
    out = work_dir(job, root) / "curve.txt"
    # a Shorts curve can sit above 100% (replays); the skill reads the drops the same way
    out.write_text("".join(f"{clock(float(r[0]) * seconds)} {float(r[1]) * 100:.1f}%\n" for r in rows))
    return out


def save_curve(job: str, src: Path, root: Path = ROOT) -> Path:
    out = work_dir(job, root) / "curve.txt"
    out.write_text(src.read_text())
    return out


def _skill():
    spec = importlib.util.spec_from_file_location("yt_retention_skill", SKILL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.INTRO = SHORTS_INTRO_S
    return mod


def drops(job: str, root: Path = ROOT, top: int = 3) -> str:
    """The skill's drop finder on our curve and a transcript made from our own word times."""
    wd = work_dir(job, root)
    curve = wd / "curve.txt"
    if not curve.exists():
        raise RuntimeError(f"{job}: no curve yet (run fetch, or save one with curve --file)")
    words, how = word_times(job, root)
    if not words:
        words, how = estimated_words(job, video_seconds(job, root), root), "estimated from the script"
    srt = wd / "transcript.srt"
    write_srt(words, srt)
    mod, buf = _skill(), io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            mod.drops(mod.read_curve(str(curve)), mod.read_srt(str(srt)) if words else [], top)
        except SystemExit as e:
            print(f"could not read the curve: {e}")
    rec = job_record(job, root)
    head = f"{job}: {rec.get('topic', '')}\nword times: {how}\n\n"
    text = head + buf.getvalue()
    (wd / "drops.txt").write_text(text)
    state = load_state(root)
    s = state.setdefault(job, {})
    s["reads"] = s.get("reads", 0) + 1
    s["last_read"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    save_state(state, root)
    return text


# ---------------------------------------------------------------- notes the script-writer reads

HEADER = ("# Retention notes\n\nWhere viewers left our Shorts, why, and the fix (pipeline/retention.py, yt-retention skill).\n"
          "The script-writer reads the newest ones before every script and does not repeat them.\n")


def note(job: str, at: str, why: str, fix: str, root: Path = ROOT) -> str:
    if not re.fullmatch(r"\d{1,2}:\d{2}", at.strip()):
        raise ValueError("--at is m:ss, like 0:07")
    p = notes_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    title = job_record(job, root).get("topic", "")
    line = (f"- **{dt.date.today().isoformat()}, {job} ({title}), {at.strip()}:** {why.strip().rstrip('.')}. "
            f"Fix: {fix.strip().rstrip('.')}.\n")
    with p.open("a", encoding="utf-8") as f:
        if p.stat().st_size == 0:
            f.write(HEADER)
        f.write(line)
    return line


def notes(last: int = 15, root: Path = ROOT) -> str:
    p = notes_path(root)
    if not p.exists():
        return "No retention notes yet (no posted video has a curve)."
    items = [l for l in p.read_text().splitlines() if l.startswith("- ")]
    return "\n".join(items[-last:]) if items else "No retention notes yet."


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("due")
    k = sub.add_parser("keep-words"); k.add_argument("--job", required=True)
    f = sub.add_parser("fetch"); f.add_argument("--job", required=True)
    c = sub.add_parser("curve"); c.add_argument("--job", required=True); c.add_argument("--file", required=True)
    d = sub.add_parser("drops"); d.add_argument("--job", required=True); d.add_argument("--top", type=int, default=3)
    n = sub.add_parser("note")
    for k in ("--job", "--at", "--why", "--fix"):
        n.add_argument(k, required=True)
    ns = sub.add_parser("notes"); ns.add_argument("--last", type=int, default=15)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "due":
            print("\n".join(due()))
        elif a.cmd == "keep-words":
            print(keep_words(a.job) or "no word times to keep")
        elif a.cmd == "fetch":
            print(fetch(a.job))
        elif a.cmd == "curve":
            print(save_curve(a.job, Path(a.file)))
        elif a.cmd == "drops":
            print(drops(a.job, top=a.top))
        elif a.cmd == "note":
            print(note(a.job, a.at, a.why, a.fix), end="")
        elif a.cmd == "notes":
            print(notes(a.last))
    except NeedsSignIn as e:
        print(f"needs sign-in: {e}")
        return 3
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        print(f"skipped: {e}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
