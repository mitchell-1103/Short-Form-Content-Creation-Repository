"""Local review dashboard: jobs, videos, the day's candidates, Approve and Reject.

    python dashboard/server.py            # then open http://127.0.0.1:8765

Runs only on your own computer (127.0.0.1). Python standard library only; the
publisher it starts after Approve needs pipeline/requirements-publish.txt.

Status rules (CLAUDE.md):
- Research ends "awaiting" until you pick a candidate here. Picking sets research done
  and queues the script stage.
- Review ends "awaiting". Approve sets "approved" (only this button may), Reject sets "rejected".
- A failed upload (stage publish, status failed) can be approved again to retry.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import subprocess
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pipeline"))
import jobrecord  # noqa: E402
import youtube_limit  # noqa: E402

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LOCK = threading.Lock()


class ActionError(Exception):
    def __init__(self, message: str, code: int = HTTPStatus.CONFLICT):
        super().__init__(message)
        self.code = code


# --------------------------------------------------------------------------
# What a job's state means for the buttons
# --------------------------------------------------------------------------

def view_of(job: dict) -> dict:
    stage, status = job.get("stage"), job.get("status")
    publish_failed = stage == "publish" and status == "failed"
    if stage == "research" and status == "awaiting":
        label = "Pick a story"
    elif stage == "review" and status == "awaiting":
        label = "Ready for your review"
    elif publish_failed:
        label = "Upload failed: Approve again to retry"
    elif status == "failed":
        label = f"Failed at {stage}"
    elif status == "approved":
        label = "Approved: waiting for upload"
    elif stage == "publish" and status == "done":
        label = "Published"
    elif status == "rejected":
        label = "Rejected"
    else:
        label = f"{stage}: {status}"
    errors = [l for l in job.get("logs", []) if isinstance(l, dict) and l.get("level") == "error"]
    return {
        "label": label,
        "can_pick": stage == "research" and status == "awaiting",
        "can_approve": (stage == "review" and status == "awaiting") or publish_failed,
        "can_reject": (stage == "review" and status == "awaiting") or publish_failed,
        "publish_failed": publish_failed,
        "failed_earlier": status == "failed" and not publish_failed,
        "last_error": errors[-1]["message"] if errors else None,
    }


# --------------------------------------------------------------------------
# Candidates
# --------------------------------------------------------------------------

def research_dates(root: Path) -> list[str]:
    base = root / "data" / "research"
    if not base.is_dir():
        return []
    return sorted((p.name for p in base.iterdir()
                   if DATE_RE.match(p.name) and (p / "candidates.json").exists()), reverse=True)


def candidates_path(root: Path, date: str) -> Path:
    if not DATE_RE.match(date or ""):
        raise ActionError("bad date", HTTPStatus.BAD_REQUEST)
    return root / "data" / "research" / date / "candidates.json"


def load_candidates(root: Path, date: str, file: str | None = None) -> dict:
    """The day's list, or a job's own list (file: a path under data/research/, see jobrecord.candidates_file)."""
    path = candidates_path(root, date)
    if file and file != f"data/research/{date}/candidates.json":
        if not re.fullmatch(r"data/research/\d{4}-\d{2}-\d{2}/job-\d{4,}\.json", file):
            raise ActionError("bad candidates file", HTTPStatus.BAD_REQUEST)
        path = root / file
    if not path.exists():
        raise ActionError(f"no candidates for {date}", HTTPStatus.NOT_FOUND)
    data = jobrecord.read_json(path)
    if isinstance(data, list):
        data = {"candidates": data}
    data["date"] = date
    return data


def find_candidate(data: dict, rank=None, ticker=None) -> dict:
    for c in data.get("candidates", []):
        if (rank is not None and c.get("rank") == rank) or \
           (rank is None and ticker and str(c.get("ticker", "")).upper() == str(ticker).upper()):
            return c
    raise ActionError("candidate not found", HTTPStatus.NOT_FOUND)


# --------------------------------------------------------------------------
# Actions (each one reads the record fresh, checks the state, then writes)
# --------------------------------------------------------------------------

_SISTER = {"at": 0.0, "part": None}


def upload_limit(root: Path, sister=False) -> dict:
    """YouTube's daily upload limit, the same numbers the status page shows (pipeline/youtube_limit.py): our uploads
    today plus the affiliate channel's (same Google project), and whether YouTube itself said no today."""
    import time
    try:
        cfg = jobrecord.read_json(root / "templates" / "automation.json")
    except (OSError, ValueError):
        cfg = {}
    shared = cfg.get("youtube_quota_shared_with")
    own = youtube_limit.report("Stock Shorts channel", jobrecord.list_jobs(root), int(cfg.get("daily_upload_budget") or 6),
                               shared_with=shared)
    if sister is False:   # read the other channel's count at most once a minute
        if time.time() - _SISTER["at"] > 60:
            _SISTER.update(at=time.time(), part=youtube_limit.fetch_sister((shared or {}).get("status_url"), timeout=4))
        sister = _SISTER["part"]
    return youtube_limit.combine(own, sister)


def limit_blocks(job: dict, lim: dict, action: str) -> str | None:
    """Approve here uploads the video unless it already has its private preview (then it only sets the publish time)."""
    if action == "approve" and (job.get("outputs") or {}).get("youtube_preview") and not lim["hard"]:
        return None
    return f"YouTube's daily upload limit is reached: {lim['reason']}" if lim["full"] else None


def approve(root: Path, job_id: str, via: str = "in the dashboard", sister=False) -> dict:
    with LOCK:
        job = jobrecord.load(root, job_id)
        v = view_of(job)
        if not v["can_approve"]:
            raise ActionError(f"{job_id} is {job.get('stage')}/{job.get('status')}; it can't be approved now")
        why = limit_blocks(job, upload_limit(root, sister), "approve")
        if why:
            raise ActionError(why)
        msg = f"Approved again {via} (retry upload)" if v["publish_failed"] else f"Approved {via}"
        jobrecord.set_state(job, job["stage"], "approved", msg)
        jobrecord.save(root, job)
        return job


def reject(root: Path, job_id: str, via: str = "in the dashboard") -> dict:
    with LOCK:
        job = jobrecord.load(root, job_id)
        if not view_of(job)["can_reject"]:
            raise ActionError(f"{job_id} is {job.get('stage')}/{job.get('status')}; it can't be rejected now")
        jobrecord.set_state(job, job["stage"], "rejected", f"Rejected {via}")
        jobrecord.save(root, job)
        return job


def topic_from_candidate(c: dict, date: str, job_id: str) -> dict:
    """data/<id>/topic.json from the picked candidate: research fields only, nothing added."""
    topic = {k: v for k, v in c.items() if k not in ("rank", "rejected", "rejected_reason")}
    topic.update({"job": job_id, "research_date": date,
                  "picked_from": f"data/research/{date}/candidates.json"})   # pick() overwrites it for a job's own list
    return topic


def pick(root: Path, date: str, rank=None, ticker=None, job_id: str | None = None,
         via: str = "in the dashboard") -> dict:
    with LOCK:
        own = jobrecord.candidates_file(jobrecord.load(root, job_id)) if job_id else None
        data = load_candidates(root, date, own)
        if data.get("sample"):
            raise ActionError("these are made-up sample candidates; they can't be picked")
        c = find_candidate(data, rank, ticker)
        if c.get("rejected"):
            raise ActionError(f"{c.get('ticker')} was rejected by the researcher: {c.get('rejected_reason')}")

        if job_id:
            job = jobrecord.load(root, job_id)
            if not view_of(job)["can_pick"]:
                raise ActionError(f"{job_id} is {job.get('stage')}/{job.get('status')}; no pick is pending")
        else:
            waiting = [j for j in jobrecord.list_jobs(root)
                       if view_of(j)["can_pick"] and (j.get("inputs") or {}).get("research_date") in (None, date)]
            if len(waiting) > 1:
                raise ActionError("more than one job is waiting for a pick; pick from that job's card")
            if waiting:
                job = waiting[0]
            else:  # the researcher made no job record yet: create it now
                job_id = jobrecord.next_id(root)
                job = {"id": job_id, "topic": "", "stage": "research", "status": "awaiting",
                       "inputs": {}, "outputs": {}, "logs": [], "checks": [], "created_at": jobrecord.now()}
                jobrecord.log(job, f"Job record created at the pick ({via})")
        job_id = job["id"]

        title = f"{c.get('company', '')} ({c.get('ticker', '')})"
        if c.get("move_percent") is not None:
            title += f" {c['move_percent']:+g}%"
        job["topic"] = title.strip()
        inputs = job.setdefault("inputs", {})
        inputs.update({"research_date": date, "candidates_file": own or f"data/research/{date}/candidates.json",
                       "picked_rank": c.get("rank"), "ticker": c.get("ticker"),
                       "move_percent": c.get("move_percent")})

        topic_path = root / "data" / job_id / "topic.json"
        outputs = job.setdefault("outputs", {})
        outputs["topic"] = f"data/{job_id}/topic.json"
        if topic_path.exists():
            jobrecord.log(job, f"{outputs['topic']} already exists; left as it is")
        else:
            jobrecord.write_json(topic_path, topic_from_candidate(c, date, job_id))

        jobrecord.set_state(job, "research", "done",
                            f"Picked #{c.get('rank')} {c.get('ticker')} {via}")
        jobrecord.set_state(job, "script", "queued", "Script stage queued")
        jobrecord.save(root, job)
        return job


# --------------------------------------------------------------------------
# Publishing after Approve
# --------------------------------------------------------------------------

class Publisher:
    """Starts pipeline/publish.py for an approved job, one upload per job at a time."""

    def __init__(self, root: Path, enabled: bool):
        self.root, self.enabled = root, enabled
        self.running: set[str] = set()
        self.lock = threading.Lock()

    def start(self, job_id: str) -> str:
        if not self.enabled:
            return "Approved. Auto-upload is off: run python pipeline/publish.py --job " + job_id
        with self.lock:
            if job_id in self.running:
                return "Upload already running"
            self.running.add(job_id)
        threading.Thread(target=self._run, args=(job_id,), daemon=True).start()
        return "Approved. Upload started"

    def _run(self, job_id: str) -> None:
        try:
            cmd = [sys.executable, str(self.root / "pipeline" / "publish.py"), "--job", job_id,
                   "--root", str(self.root)]
            subprocess.run(cmd, cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=3 * 3600)
        except Exception as e:  # publish.py records its own failures; this covers it not starting
            with LOCK:
                job = jobrecord.load(self.root, job_id)
                if job.get("status") == "approved":
                    jobrecord.set_state(job, "publish", "failed",
                                        f"Upload failed: publisher did not run ({type(e).__name__}: {e})", "error")
                    jobrecord.save(self.root, job)
        finally:
            with self.lock:
                self.running.discard(job_id)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def summarize(root: Path, job: dict, publisher: Publisher, lim: dict | None = None) -> dict:
    jid = job.get("id", "")
    video = root / "output" / f"{jid}.mp4"
    out = {**job, "view": view_of(job), "has_video": video.exists(), "uploading": jid in publisher.running}
    if lim is not None:
        out["view"]["limit_blocks_approve"] = limit_blocks(job, lim, "approve")
    return out


def script_info(root: Path, job_id: str) -> dict | None:
    path = root / "scripts" / f"{job_id}.json"
    if not path.exists():
        return None
    s = jobrecord.read_json(path)
    return {k: s.get(k) for k in ("title", "description", "hashtags", "unverified")}


class Handler(BaseHTTPRequestHandler):
    root: Path
    publisher: Publisher
    port: int

    def log_message(self, fmt, *args):  # quiet console
        pass

    # Only this page may change jobs: the browser must send our header with JSON,
    # which a page on another site can't do without a CORS preflight we never allow.
    def _trusted(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        ok_origin = origin is None or urlparse(origin).hostname in ("127.0.0.1", "localhost")
        return (host in ("127.0.0.1", "localhost") and ok_origin
                and self.headers.get("X-Dashboard") == "1"
                and (self.headers.get("Content-Type") or "").startswith("application/json"))

    def _send(self, code, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, code, data):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlparse(self.path)
        parts = [p for p in url.path.split("/") if p]
        try:
            if not parts:
                body = (HERE / "static" / "index.html").read_bytes()
                return self._send(200, body, "text/html; charset=utf-8")
            if parts == ["api", "jobs"]:
                lim = upload_limit(self.root)
                jobs = [summarize(self.root, j, self.publisher, lim) for j in jobrecord.list_jobs(self.root)]
                return self._json(200, {"jobs": jobs, "youtube_limit": lim})
            if len(parts) == 3 and parts[:2] == ["api", "jobs"]:
                job = jobrecord.load(self.root, parts[2])
                return self._json(200, {**summarize(self.root, job, self.publisher, upload_limit(self.root)),
                                        "script": script_info(self.root, parts[2])})
            if parts == ["api", "candidates"]:
                dates = research_dates(self.root)
                date = (parse_qs(url.query).get("date") or [dates[0] if dates else ""])[0]
                data = load_candidates(self.root, date) if date else {"candidates": []}
                return self._json(200, {"dates": dates, **data})
            if len(parts) == 2 and parts[0] == "video" and parts[1].endswith(".mp4"):
                return self._video(parts[1][:-4])
            return self._json(404, {"error": "not found"})
        except ActionError as e:
            return self._json(e.code, {"error": str(e)})
        except (FileNotFoundError, ValueError) as e:
            return self._json(404, {"error": str(e)})

    def _video(self, job_id: str):
        if not jobrecord.valid_id(job_id):
            return self._json(404, {"error": "not found"})
        path = self.root / "output" / f"{job_id}.mp4"
        if not path.exists():
            return self._json(404, {"error": "no video yet"})
        size = path.stat().st_size
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range") or "")
        if m and size:
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
            elif m.group(2):
                start = max(0, size - int(m.group(2)))
            if start > end or start >= size:
                return self._send(416, b"", "video/mp4", {"Content-Range": f"bytes */{size}"})
            code = 206
        with path.open("rb") as f:
            f.seek(start)
            body = f.read(end - start + 1)
        extra = {"Accept-Ranges": "bytes"}
        if code == 206:
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
        self._send(code, body, mimetypes.types_map.get(".mp4", "video/mp4"), extra)

    def do_POST(self):
        if not self._trusted():
            return self._json(403, {"error": "only the dashboard page can do that"})
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "approve":
                job = approve(self.root, parts[2])
                note = self.publisher.start(parts[2])
                return self._json(200, {"job": job, "message": note})
            if len(parts) == 4 and parts[:2] == ["api", "jobs"] and parts[3] == "reject":
                return self._json(200, {"job": reject(self.root, parts[2]), "message": "Rejected"})
            if parts == ["api", "pick"]:
                rank = body.get("rank")
                job = pick(self.root, body.get("date", ""), rank=int(rank) if rank is not None else None,
                           ticker=body.get("ticker"), job_id=body.get("job_id"))
                return self._json(200, {"job": job, "message": f"Picked. {job['id']} script stage queued"})
            return self._json(404, {"error": "not found"})
        except ActionError as e:
            return self._json(e.code, {"error": str(e)})
        except FileNotFoundError:
            return self._json(404, {"error": "job not found"})
        except (ValueError, json.JSONDecodeError) as e:
            return self._json(400, {"error": str(e)})


def make_server(root: Path, port: int, auto_publish: bool = True) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"root": root, "publisher": Publisher(root, auto_publish),
                                                 "port": port})
    return ThreadingHTTPServer(("127.0.0.1", port), handler)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Local review dashboard")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-auto-publish", action="store_true",
                    help="Approve only sets the status; run pipeline/publish.py yourself")
    ap.add_argument("--root", default=str(jobrecord.REPO), help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    server = make_server(Path(a.root), a.port, auto_publish=not a.no_auto_publish)
    print(f"Dashboard: http://127.0.0.1:{a.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
