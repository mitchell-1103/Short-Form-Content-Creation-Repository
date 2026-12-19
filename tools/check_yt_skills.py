"""Checks that the vendored YouTube agent skills are exactly the reviewed copies pinned in the lock file.

    python tools/check_yt_skills.py          exit 1 if any file was changed, added or removed

Third-party code (pedrambuilds/youtube-agent-skill, MIT). Every file was read before it was added; updating means
reading the new version again, then re-running tools/check_yt_skills.py --write with the new commit.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".claude" / "skills"
LOCK = SKILLS / "yt-skills.lock.json"


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def current(names) -> dict:
    out = {}
    for n in names:
        for p in sorted((SKILLS / n).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                out[str(p.relative_to(SKILLS))] = digest(p)
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    lock = json.loads(LOCK.read_text())
    have = current(lock["skills"])
    if argv[:1] == ["--write"]:
        lock["files"] = have
        LOCK.write_text(json.dumps(lock, indent=1) + "\n")
        print(f"wrote {len(have)} file hashes")
        return 0
    want = lock["files"]
    bad = sorted(k for k in set(want) | set(have) if want.get(k) != have.get(k))
    for k in bad:
        print(f"CHANGED {k}" if k in want and k in have else (f"MISSING {k}" if k in want else f"EXTRA {k}"))
    print(f"yt skills: {len(lock['skills'])} skills, {len(want)} files, commit {lock['commit'][:7]}: "
          + ("OK" if not bad else f"{len(bad)} differ"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
