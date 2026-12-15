"""Format library tools: load templates/formats.json, check it, and check a script
against its format.

    python pipeline/formats.py check                 # validate the whole library
    python pipeline/formats.py show F03              # print one format
    python pipeline/formats.py script scripts/job-0002.json   # check a script
    python pipeline/formats.py proposals             # list proposed formats (F08+)
    python pipeline/formats.py approve F08           # Mitch approved: move into the library
    python pipeline/formats.py reject F08            # Mitch rejected: keep on record, reset streak
    python pipeline/formats.py fit data/research/<date>/candidates.json [--write]
                                                     # pick and check a format per candidate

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
PROPOSALS = ROOT / "templates" / "format-proposals.json"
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
    for k in ("use_when", "beats", "script_pattern", "music_mood", "evidence", "confidence", "story_types"):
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


# ---------------------------------------------------------------- proposals

CONF_RANK = {"proven": 3, "high": 3, "medium": 2, "low": 1}
AUTO_APPLY_AFTER = 3  # Mitch's approval-confidence rule: 3 approvals in a row


def load_proposals(path: Path = PROPOSALS) -> dict:
    return json.loads(Path(path).read_text())


def check_proposals(props: dict, lib: dict, brand: dict) -> list[str]:
    """Proposals use the library's schema and checks. Ids continue the library's
    (F08, F09, ...), status is 'proposed', and every evidence id is a known source."""
    errs = []
    merged = {**lib, "sources": lib["sources"] + props.get("sources", [])}
    nxt = len(lib["formats"]) + 1
    seen = set()
    for f in props.get("proposals", []):
        fid = f.get("id", "?")
        if f.get("status") == "rejected":
            continue
        if fid in seen or fid in {x["id"] for x in lib["formats"]}:
            errs.append(f"{fid}: id already used")
        seen.add(fid)
        if f.get("status") not in ("proposed", "approved"):
            errs.append(f"{fid}: status must be proposed (got {f.get('status')!r})")
        if f.get("confidence") not in ("low", "medium"):
            errs.append(f"{fid}: a proposal cannot claim confidence above medium")
        if not f.get("observed_on"):
            errs.append(f"{fid}: observed_on (where the format was seen) missing")
        errs += check_format(f, merged)
    ids = sorted(seen)
    for off, fid in enumerate(ids):
        if fid < f"F{nxt:02d}":
            errs.append(f"{fid}: proposal ids must start at F{nxt:02d}")
    for s in props.get("sources", []):
        if not s.get("url", "").startswith("http") or not s.get("quality"):
            errs.append(f"source {s.get('id')}: needs a url and a quality note")
    return errs


def approval_streak(props: dict) -> int:
    n = 0
    for e in reversed(props["approvals"]["log"]):
        if e["decision"] != "approved":
            break
        n += 1
    return n


def decide(format_id: str, decision: str, props_path: Path = PROPOSALS, lib_path: Path = FORMATS,
           today: str | None = None) -> str:
    """Record Mitch's decision. 'approved' moves the proposal into formats.json as
    F-next with status 'unvalidated'; 'rejected' keeps it on record. Only call this
    after Mitch's own approval, or once approval_streak() has reached
    AUTO_APPLY_AFTER (his approval-confidence rule)."""
    import datetime as dt
    props = load_proposals(props_path)
    key = format_id.split("-")[0].upper()
    prop = next((f for f in props["proposals"] if f["id"] == key and f.get("status") == "proposed"), None)
    if prop is None:
        raise KeyError(f"no proposed format {format_id!r}")
    props["approvals"]["log"].append({"id": key, "decision": decision,
                                      "date": today or dt.date.today().isoformat()})
    if decision == "approved":
        lib = load(lib_path)
        entry = {k: v for k, v in prop.items() if k != "observed_on"}
        entry["status"] = "unvalidated"
        entry["observed_on"] = prop["observed_on"]
        lib["formats"].append(entry)
        used = {e for f in [entry] for e in f["evidence"]}
        have = {s["id"] for s in lib["sources"]}
        lib["sources"] += [s for s in props.get("sources", []) if s["id"] in used and s["id"] not in have]
        Path(lib_path).write_text(json.dumps(lib, indent=2, ensure_ascii=False) + "\n")
        props["proposals"] = [f for f in props["proposals"] if f["id"] != key]
    else:
        prop["status"] = "rejected"
    Path(props_path).write_text(json.dumps(props, indent=2, ensure_ascii=False) + "\n")
    return key


# ---------------------------------------------------------------- fit check

def candidate_inventory(c: dict) -> dict:
    """What a candidate can show, from fields the researcher already records.
    Optional 'inventory' on the candidate overrides: price_data (bool), headlines,
    stats (sourced numbers), photos, comparison (bool)."""
    inv = c.get("inventory") or {}
    return {
        "price_data": inv.get("price_data", c.get("move_percent") is not None),
        "headlines": inv.get("headlines", len(c.get("sources") or [])),
        "stats": inv.get("stats", 2 + len(c.get("facts") or [])),  # move % and price, plus extra sourced facts
        "photos": inv.get("photos", 0),
        "comparison": inv.get("comparison", False),
    }


def fit_format(c: dict, f: dict, lib: dict, previous_hook_type: str | None = None) -> dict:
    """Does format f fit candidate c? Returns {ok, issues, warnings, est_length_s}.
    issues block the pick; warnings (for example a repeated hook type) do not.
    Checks: 25-45 s window (and the candidate's estimated spoken time, if known),
    price data for each chart beat, enough distinct headlines and sourced numbers
    for the headline and stat beats, a comparison pair for split beats, a confirmed
    cause when the format's beats lean on one."""
    lo, hi = lib["rules"]["length_bounds_s"]
    L = f["length"]
    issues, warns = [], []
    if not (lo <= L["min_s"] and L["max_s"] <= hi):
        issues.append(f"format length {L['min_s']}-{L['max_s']} s is outside {lo}-{hi} s")
    est = c.get("est_spoken_s")
    if est is not None and not (L["min_s"] - 1 <= est <= L["max_s"] + 1):
        issues.append(f"story needs about {est:.0f} s, format wants {L['min_s']}-{L['max_s']} s")
    inv = candidate_inventory(c)
    beats = f["beats"]
    n = lambda v: sum(1 for b in beats if b["visual"] == v)
    if n("price chart") and not inv["price_data"]:
        issues.append("no price data for the chart beats")
    heads = n("headline card")
    if heads and inv["headlines"] < -(-heads // 2):
        issues.append(f"{heads} headline beats need at least {-(-heads // 2)} sourced headline(s), have {inv['headlines']}")
    stats = n("stat card")
    if stats and inv["stats"] < stats:
        issues.append(f"{stats} number cards need {stats} sourced numbers, have {inv['stats']}")
    if n("comparison split") and not inv["comparison"]:
        issues.append("comparison split beats need a second company or period with its own sourced numbers")
    if heads and c.get("cause_confirmed") is False and f["id"] == "F10":
        issues.append("rapid-response format needs a confirmed cause")
    media = sum(1 for b in beats if b.get("media"))
    if media > inv["photos"]:
        warns.append(f"{media} beats can show a photo or card, {inv['photos']} found so far "
                     "(the asset finder fills the rest with themed cards, never generic stock)")
    if previous_hook_type and f["hook_type"] == previous_hook_type:
        warns.append(f"same hook type as the previous video ({previous_hook_type})")
    return {"ok": not issues, "issues": issues, "warnings": warns, "est_length_s": L["target_s"]}


def choose_format(c: dict, lib: dict, previous_hook_type: str | None = None) -> dict:
    """Best fitting format for a candidate. Order: format fits (no issues), then
    story_type match, then a different hook type than last time, then Mitch's
    preference_rank (F08 > F09 > F10; fit always wins), then higher confidence, then fewer warnings. Returns {format_id, format_reason, format_fit,
    alternatives}. If nothing fits, format_id is None and the reasons say why."""
    st = c.get("story_type")
    rows = []
    for f in lib["formats"]:
        r = fit_format(c, f, lib, previous_hook_type)
        key = (r["ok"], bool(st and st in f.get("story_types", [])),
               f["hook_type"] != previous_hook_type, -f.get("preference_rank", 99), CONF_RANK.get(f["confidence"], 0), -len(r["warnings"]))
        rows.append((key, f, r))
    rows.sort(key=lambda x: x[0], reverse=True)
    best_key, best, fit = rows[0]
    alts = [{"format_id": full_id(f), "ok": r["ok"], "issues": r["issues"]} for _, f, r in rows[1:4]]
    if not fit["ok"]:
        return {"format_id": None, "format_reason": "no format fits: " + "; ".join(fit["issues"]),
                "format_fit": fit, "alternatives": alts}
    why = f"{best['name']} fits: {best['length']['min_s']}-{best['length']['max_s']} s window"
    if best_key[1]:
        why += f", story type {st}"
    why += f", {len(best['beats'])} beats covered by the candidate's data"
    return {"format_id": full_id(best), "format_reason": why, "format_fit": fit, "alternatives": alts}


def previous_hook_type(lib: dict, jobs_dir: Path | None = None) -> str | None:
    """Hook type of the most recent job that has a format in data/<id>/topic.json."""
    base = ROOT / "data"
    topics = sorted(base.glob("job-*/topic.json"), reverse=True) if base.exists() else []
    for t in topics:
        try:
            fid = json.loads(t.read_text()).get("format")
            if fid:
                return get_format(lib, fid["id"] if isinstance(fid, dict) else fid)["hook_type"]
        except (KeyError, ValueError):
            continue
    return None


def fit_candidates(path: Path, lib: dict, write: bool = False, prev: str | None = None) -> list[str]:
    data = json.loads(Path(path).read_text())
    lines = []
    for c in data["candidates"]:
        if c.get("rejected"):
            continue
        r = choose_format(c, lib, prev)
        lines.append(f"{c.get('ticker', '?'):6} {r['format_id'] or 'NONE':28} {r['format_reason']}")
        if write:
            c.update(r)
    if write:
        Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    p = sub.add_parser("show"); p.add_argument("format_id")
    p = sub.add_parser("script"); p.add_argument("path")
    p = sub.add_parser("list")
    sub.add_parser("proposals")
    for name in ("approve", "reject"):
        p = sub.add_parser(name); p.add_argument("format_id")
    p = sub.add_parser("fit"); p.add_argument("path"); p.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    lib = load()
    if a.cmd == "check":
        brand = json.loads(BRAND.read_text())
        errs = check_library(lib, brand)
        if PROPOSALS.exists():
            errs += check_proposals(load_proposals(), lib, brand)
    elif a.cmd == "show":
        print(json.dumps(get_format(lib, a.format_id), indent=2, ensure_ascii=False))
        return 0
    elif a.cmd == "list":
        for f in lib["formats"]:
            print(f"{full_id(f):28} {f['hook_type']:16} {f['length']['target_s']:>3} s  "
                  f"confidence {f['confidence']:6}  {f['status']}")
        return 0
    elif a.cmd == "proposals":
        props = load_proposals()
        for f in props["proposals"]:
            print(f"{full_id(f):28} {f['hook_type']:16} {f['length']['target_s']:>3} s  "
                  f"confidence {f['confidence']:6}  {f['status']}")
        print(f"approval streak: {approval_streak(props)} (auto-apply at {AUTO_APPLY_AFTER})")
        return 0
    elif a.cmd in ("approve", "reject"):
        key = decide(a.format_id, "approved" if a.cmd == "approve" else "rejected")
        print(f"{key} {a.cmd}d")
        errs = check_library(load(), json.loads(BRAND.read_text()))
    elif a.cmd == "fit":
        for line in fit_candidates(Path(a.path), lib, a.write, previous_hook_type(lib)):
            print(line)
        return 0
    else:
        errs = check_script(json.loads(Path(a.path).read_text()), lib)
    for e in errs:
        print("FAIL", e)
    print("OK" if not errs else f"{len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
