"""Format library tools: load templates/formats.json, check it, and check a script
against its format.

    python pipeline/formats.py check                 # validate the whole library
    python pipeline/formats.py show F03              # print one format
    python pipeline/formats.py script scripts/job-0002.json   # check a script

Checks (library): lengths inside 25-45 s, beats back to back from 0.0 to target_s,
no visual held over 3 s, no same visual type twice in a row, layout boxes inside
the brand.json safe zone and never overlapping, hook spec complete.
Checks (script): format_id exists, one scene per beat in order, same visual types,
voiceover time per beat (script_length.py estimate) fits each beat, scaled to the target length.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORMATS = ROOT / "templates" / "formats.json"
BRAND = ROOT / "templates" / "brand.json"
VISUALS = {"price chart", "stat card", "headline card", "stock clip", "comparison split"}
VISUAL_LAYOUT = {"price chart": "chart", "stat card": "card", "headline card": "card",
                 "stock clip": "clip", "comparison split": "split"}
EPS = 1e-6


def load(path: Path = FORMATS) -> dict:
    return json.loads(Path(path).read_text())


def get_format(lib: dict, format_id: str) -> dict:
    """Find a format by id ('F03') or full name ('F03-good-news-bad-stock')."""
    key = format_id.split("-")[0].upper()
    for f in lib["formats"]:
        if f["id"] == key:
            return f
    raise KeyError(f"unknown format_id {format_id!r}")


def full_id(f: dict) -> str:
    return f"{f['id']}-{f['slug']}"


def safe_box(brand: dict) -> tuple[float, float, float, float]:
    w, h = brand["frame"]["width"], brand["frame"]["height"]
    sz = brand["safe_zone"]
    return (w * sz["left_percent"] / 100, h * sz["top_percent"] / 100,
            w * (1 - sz["right_percent"] / 100), h * (1 - sz["bottom_percent"] / 100))


def _overlap(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def check_layouts(lib: dict, brand: dict) -> list[str]:
    errs = []
    sx0, sy0, sx1, sy1 = safe_box(brand)
    boxes = lib["layouts"]["boxes"]
    for name, (x0, y0, x1, y1) in boxes.items():
        if x0 < sx0 - EPS or y0 < sy0 - EPS or x1 > sx1 + EPS or y1 > sy1 + EPS:
            errs.append(f"layout box {name} {boxes[name]} leaves the safe zone "
                        f"({sx0:.0f},{sy0:.0f},{sx1:.0f},{sy1:.0f})")
        if x1 <= x0 or y1 <= y0:
            errs.append(f"layout box {name} is empty")
    for kind, spec in lib["layouts"]["kinds"].items():
        used = spec["uses"]
        for n in used:
            if n not in boxes:
                errs.append(f"layout {kind} uses unknown box {n}")
        used = [n for n in used if n in boxes] + ["sample_label"]
        for i, a in enumerate(used):
            for b in used[i + 1:]:
                if _overlap(boxes[a], boxes[b]):
                    errs.append(f"layout {kind}: boxes {a} and {b} overlap")
    return errs


def check_format(f: dict, lib: dict) -> list[str]:
    errs = []
    fid = f.get("id", "?")
    lo, hi = lib["rules"]["length_bounds_s"]
    L = f["length"]
    if not (lo <= L["min_s"] <= L["target_s"] <= L["max_s"] <= hi):
        errs.append(f"{fid}: length {L} must satisfy {lo} <= min <= target <= max <= {hi}")
    for k in ("template", "on_screen", "on_screen_style", "first_frame", "max_words", "sample"):
        if not f.get("hook", {}).get(k):
            errs.append(f"{fid}: hook.{k} missing")
    if len(f["hook"]["sample"].split()) > f["hook"]["max_words"]:
        errs.append(f"{fid}: hook sample longer than max_words")
    for k in ("use_when", "beats", "script_pattern", "music_mood", "evidence", "confidence"):
        if not f.get(k):
            errs.append(f"{fid}: {k} missing")
    src_ids = {s["id"] for s in lib["sources"]}
    for e in f.get("evidence", []):
        if e not in src_ids:
            errs.append(f"{fid}: evidence {e!r} not in sources")
    beats = f["beats"]
    if beats[0]["role"] != "hook" or beats[-1]["role"] != "payoff":
        errs.append(f"{fid}: first beat must be the hook and last the payoff")
    if beats[0]["end"] > 3.0 + EPS:
        errs.append(f"{fid}: hook beat must end by 3.0 s")
    t = 0.0
    prev_visual = None
    max_vis = lib["rules"]["max_seconds_per_visual"]
    for b in beats:
        name = f"{fid}/{b['id']}"
        if abs(b["start"] - t) > EPS:
            errs.append(f"{name}: starts at {b['start']}, expected {t} (beats must be back to back)")
        d = b["end"] - b["start"]
        if d <= 0:
            errs.append(f"{name}: non-positive duration")
        if b["visual"] not in VISUALS:
            errs.append(f"{name}: unknown visual {b['visual']!r}")
        elif VISUAL_LAYOUT[b["visual"]] != b["layout"]:
            errs.append(f"{name}: visual {b['visual']} needs layout {VISUAL_LAYOUT[b['visual']]}")
        if d / (b["visual_changes_inside"] + 1) > max_vis + EPS:
            errs.append(f"{name}: {d:.1f} s with {b['visual_changes_inside']} changes holds a visual "
                        f"over {max_vis} s")
        if b["visual"] == prev_visual:
            errs.append(f"{name}: same visual as the beat before ({b['visual']})")
        prev_visual = b["visual"]
        t = b["end"]
    if abs(t - L["target_s"]) > EPS:
        errs.append(f"{fid}: beats end at {t}, target_s is {L['target_s']}")
    return errs


def check_library(lib: dict, brand: dict) -> list[str]:
    errs = check_layouts(lib, brand)
    ids = [f["id"] for f in lib["formats"]]
    if len(ids) != len(set(ids)):
        errs.append("duplicate format ids")
    for i, fid in enumerate(ids, 1):
        if fid != f"F{i:02d}":
            errs.append(f"format ids must be F01, F02, ... in order; got {fid} at position {i}")
    for f in lib["formats"]:
        errs += check_format(f, lib)
    return errs


def words(text: str) -> int:
    return len(re.findall(r"[\w$%.,'-]+", text or ""))


def scene_seconds(text: str, lib: dict) -> float:
    """Spoken seconds for one line: script_length.py's syllable estimate (the same
    one the script stage must pass), or words / words_per_second if it can't load."""
    try:
        import script_length
        return script_length.scene_seconds(text)[0]
    except Exception:  # noqa: BLE001 - optional dependency (narrate imports)
        return words(text) / lib["words_per_second"]


def check_script(script: dict, lib: dict) -> list[str]:
    """Check scripts/<id>.json against its format. The script needs a top-level
    format_id and a 'scenes' list; each scene may carry 'beat' (the beat id)."""
    errs = []
    fid = script.get("format") or script.get("format_id")
    if not fid:
        return ["script has no format"]
    try:
        f = get_format(lib, fid)
    except KeyError as e:
        return [str(e)]
    scenes = script.get("scenes", [])
    beats = f["beats"]
    if len(scenes) != len(beats):
        errs.append(f"{len(scenes)} scenes, format {full_id(f)} has {len(beats)} beats")
    secs = [scene_seconds(s.get("voiceover", ""), lib) for s in scenes]
    est = sum(secs)
    L = f["length"]
    if not (L["min_s"] - EPS <= est <= L["max_s"] + EPS):
        errs.append(f"voiceover ~{est:.1f} s, format wants {L['min_s']}-{L['max_s']} s")
    scale = max(est, L["min_s"]) / L["target_s"]
    for i, (s, b) in enumerate(zip(scenes, beats), 1):
        if s.get("beat") and s["beat"] != b["id"]:
            errs.append(f"scene {i}: beat {s['beat']!r}, expected {b['id']!r}")
        if s.get("visual") != b["visual"]:
            errs.append(f"scene {i}: visual {s.get('visual')!r}, format wants {b['visual']!r}")
        room = (b["end"] - b["start"]) * scale + 0.75
        if secs[i - 1] > room:
            errs.append(f"scene {i} ({b['id']}): ~{secs[i - 1]:.1f} s of voice, beat has ~{room:.1f} s")
    if scenes and words(scenes[0].get("voiceover", "")) > f["hook"]["max_words"] + 4:
        errs.append("hook voiceover too long to finish by 3 s")
    return errs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p = sub.add_parser("show"); p.add_argument("format_id")
    p = sub.add_parser("script"); p.add_argument("path")
    p = sub.add_parser("list")
    a = ap.parse_args(argv)
    lib = load()
    if a.cmd == "check":
        errs = check_library(lib, json.loads(BRAND.read_text()))
    elif a.cmd == "show":
        print(json.dumps(get_format(lib, a.format_id), indent=2, ensure_ascii=False))
        return 0
    elif a.cmd == "list":
        for f in lib["formats"]:
            print(f"{full_id(f):28} {f['hook_type']:16} {f['length']['target_s']:>3} s  "
                  f"confidence {f['confidence']:6}  {f['status']}")
        return 0
    else:
        errs = check_script(json.loads(Path(a.path).read_text()), lib)
    for e in errs:
        print("FAIL", e)
    print("OK" if not errs else f"{len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
