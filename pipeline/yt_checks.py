"""The YouTube agent skills' own checks on a script, in one short report for the script-writer and reviewer.

    python pipeline/yt_checks.py --job ID

- yt-human (humanizer.py score): AI tells in the spoken lines and the description (stock AI words, em dashes,
  hidden characters). Only the score is used; the script is never auto-"cleaned", because a word swap could
  change a number, a price or the disclosure line. Fix flagged words by hand.
- yt-title (titlecheck.py check): the title and title alternatives as YouTube and a phone show them (100-char limit,
  cut near 60, no < >, no shouting caps, no repeats).
- yt-seo (seocheck.py tags): all tags together within YouTube's 500 characters.

Warnings only: this repo's own checks (CLAUDE.md, compliance / script_rules / publish --check) decide pass or fail,
and win where they differ. The skills are the pinned copies in .claude/skills (yt-skills.lock.json).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / ".claude" / "skills"


def run(script: str, *args: str) -> str:
    r = subprocess.run([sys.executable, "-I", str(SKILLS / script), *args], capture_output=True, text=True, timeout=60)
    return (r.stdout + r.stderr).strip()


def parts(script: dict) -> dict:
    pk = script.get("packaging") or {}
    alts = []
    for t in pk.get("title_alternatives") or []:
        alts.append(t.get("title") if isinstance(t, dict) else str(t))
    title = script.get("title") or pk.get("title") or ""
    tags = [str(t).lstrip("#") for t in (script.get("hashtags") or []) + (script.get("tags") or [])]
    return {
        "spoken": [str(s.get("say") or s.get("voiceover") or "") for s in script.get("scenes", [])],
        "description": str(script.get("description") or ""),
        "titles": [t for t in [title, *alts] if t],
        "tags": tags,
    }


def report(job: str, root: Path = ROOT) -> str:
    script = json.loads((root / "scripts" / f"{job}.json").read_text())
    p = parts(script)
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        spoken = Path(tmp) / "spoken.txt"
        spoken.write_text("\n".join(p["spoken"]) + "\n")
        out.append("== yt-human: spoken lines")
        out.append(_human(run("yt-human/humanizer.py", "score", str(spoken))))
        if p["description"]:
            desc = Path(tmp) / "description.txt"
            desc.write_text(p["description"] + "\n")
            out.append("== yt-human: description")
            out.append(_human(run("yt-human/humanizer.py", "score", str(desc))))
        if p["titles"]:
            titles = Path(tmp) / "titles.txt"
            titles.write_text("\n".join(p["titles"]) + "\n")
            out.append("== yt-title: titles")
            out.append(run("yt-title/titlecheck.py", "check", str(titles)))
        if p["tags"]:
            out.append("== yt-seo: tags")
            out.append(run("yt-seo/seocheck.py", "tags", ", ".join(p["tags"])))
    return "\n".join(out)


def _human(text: str) -> str:
    """Keep only what to act on: the AI words and fingerprints, and the verdict."""
    keep = [l for l in text.splitlines() if l.strip().startswith(("SLOP DENSITY", "FINGERPRINT", "OVERALL"))]
    return "\n".join(keep) or text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", required=True)
    a = ap.parse_args(argv)
    print(report(a.job))
    return 0


if __name__ == "__main__":
    sys.exit(main())
