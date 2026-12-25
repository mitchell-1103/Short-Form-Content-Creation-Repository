"""Narration / on-screen number sync (Mitch, 2026-12-18, permanent, every video).

The number the voice says must be the number on screen at that moment (rounding is fine: the voice says
"$860", the card shows $859.62). The editor builds a timeline of every number shown (cards, the analyst
animation, the chart's price and change readout) and this module compares it with the numbers the narrator
says, using the word times in narration.json. Captions are left out: they repeat the voice by definition.

    result: "fail"  a number is shown, but at another time than it is said (the Micron job-0007 case:
                    the voice said $802 while the chart readout still counted $337 ... $931)
            "warn"  the chart readout shows another price/percent while one is said
            "pass"  every said price, percent and big number is on screen when it is said, or not shown at all

Used by pipeline/editor.py (check "voice and screen show the same number") and testable on its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

TOL_S = 0.3  # how far the number may be off the spoken word, in seconds
UNIT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}
# The voice says a price as "31.75 dollars" or "5 billion dollars" (no "$": narrate.spoken puts "dollars" after it), so a
# number followed by "dollar(s)" or "bucks" is a price too. Before this a spoken price was invisible to the check and to the
# chart's header_final, and job-0012 (Nike) showed $36.27 while the voice said 31.75 dollars (2026-12-25).
NUM = re.compile(r"(?P<usd>\$)?\s?(?P<num>\d[\d,]*(?:\.\d+)?)\s?(?P<unit>%|percent|thousand|million|billion|trillion|[KMBT]\b)?"
                 r"(?:\s?(?P<cur>dollars?|bucks)\b)?", re.I)
MONTH = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s*$", re.I)


@dataclass(frozen=True)
class Num:
    value: float      # absolute value, unit applied (1.2 billion -> 1.2e9)
    kind: str         # "usd", "pct" or "plain"
    decimals: int
    text: str


@dataclass(frozen=True)
class Shown:
    num: Num
    start: float
    end: float
    source: str       # "card", "analyst", "chart"
    scene: int = 0


def parse(text: str, limit: int | None = None) -> list[Num]:
    """Prices, percents and unit numbers in a piece of text. Day numbers in dates ("Dec 10") and years are skipped."""
    out = []
    for m in NUM.finditer(text or ""):
        if limit is not None and m.start() >= limit:
            continue
        if MONTH.search(text[:m.start()]):
            continue
        raw = m.group("num").replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        unit = (m.group("unit") or "").lower()
        kind = "usd" if (m.group("usd") or m.group("cur")) else ("pct" if unit in ("%", "percent") else "plain")
        if unit in UNIT:
            v *= UNIT[unit]
        dec = len(raw.split(".")[1]) if "." in raw else 0
        if kind == "plain" and unit not in UNIT:
            continue  # a bare number ("2 beats", "2026") is not a price or a percent
        out.append(Num(abs(v), kind, dec, m.group(0).strip(" ,.")))
    return out


def parse_words(texts: list[str]) -> list[tuple[int, Num]]:
    """Numbers per spoken word, where the unit may be the next word ("$300" + "billion" is $300 billion, not $300)."""
    out = []
    for i, t in enumerate(texts):
        joined = t + (" " + texts[i + 1] if i + 1 < len(texts) else "")
        out += [(i, n) for n in parse(joined, limit=len(t))]
    return out


def same(spoken: Num, shown: Num) -> bool:
    """Same number, rounding allowed: equal at the spoken precision, or within 0.5 %."""
    if spoken.kind != shown.kind and "plain" not in (spoken.kind, shown.kind):
        return False
    a, b = spoken.value, shown.value
    return abs(a - b) <= max(0.5 * 10 ** (-spoken.decimals), 0.005 * abs(b))


@dataclass
class Issue:
    level: str   # "fail" or "warn"
    text: str


def compare(spoken: list[tuple[Num, float, float, int]], shown: list[Shown]) -> list[Issue]:
    """spoken: (number, word start, word end, scene). Returns the problems found."""
    issues: list[Issue] = []
    for n, a, b, sc in spoken:
        at = [s for s in shown if s.start <= b + TOL_S and s.end >= a - TOL_S]
        if any(same(n, s.num) for s in at):
            continue
        elsewhere = [s for s in shown if s.scene == sc and same(n, s.num)]
        if elsewhere:
            e = elsewhere[0]
            now = ", ".join(sorted({s.num.text for s in at if s.num.kind == n.kind})) or "nothing like it"
            lvl = "warn" if e.source == "chart" else "fail"
            issues.append(Issue(lvl, f"scene {sc}: the voice says {n.text} at {a:.1f} s, but it is on screen only at "
                                     f"{e.start:.1f}-{e.end:.1f} s; at that moment the screen shows {now}"))
        else:
            # a price of another size ("$17 billion" while the chart reads $125) is another quantity, not a clash
            conflict = sorted({s.num.text for s in at if s.num.kind == n.kind and s.scene == sc
                               and (n.kind != "usd" or 0.05 <= (s.num.value or 1) / (n.value or 1) <= 20)})
            if conflict:
                issues.append(Issue("warn", f"scene {sc}: the voice says {n.text} at {a:.1f} s while the screen shows "
                                            f"{', '.join(conflict)}"))
    return issues
