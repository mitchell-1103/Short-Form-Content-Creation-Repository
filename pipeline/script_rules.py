"""Content rules for spoken lines (Mitch, 2026-12-16, permanent).

The first seconds are the most valuable, so a script is rejected when its
voiceover wastes them or says things the screen already shows:

1. Spoken source attributions ("says ChartMill", "according to Yahoo"): sources go on
   screen and in the description only.
2. The ticker symbol read or spelled out ("ORCL"), or explained ("the ticker is").
3. Definitions of basics most viewers know (what a stock, share or ticker is).
4. Filler in the first ~3 seconds: greetings, "so", "look", "did you know",
   "today", "breaking", anything before the hook's number, question or claim.
5. A hook with no number, question or contrast (a warning, not an error).
6. Personal buy/sell advice in the voiceover ("you should buy", "buy the dip", "good time to buy").
   Facts about what analysts rate or what a dip has done before are fine and wanted.
7. Plain everyday language (Mitch, 2026-12-16): a person known only by last name ("Saylor's company") or
   insider shorthand ("the Street", "sell-side") is an error; say "Michael Saylor's company" or
   "Strategy, the company that buys Bitcoin". Only very famous names may stand alone (WELL_KNOWN).
8. Strong hook (Mitch, 2026-12-16, permanent): the hook itself carries the surprising reason or stakes. A hook
   whose only numbers are small moves (under 3 percent) with no big stake, a question that only teases an answer
   given later ("Why did Tesla only go up 1%?"), or a hook with no number, question or contrast is an error.
9. Say what a human would say (Mitch, 2026-12-16, universal): "the Fed", not "FOMC" (an error). For every organisation
   in TERMS (European Union/EU, Federal Reserve/Fed, SEC, DOJ, FTC, FDA...): the full name the first time, the short
   form after, always with "the" (first-mention short form is a warning, a repeated full name or a bare name without
   "the" is an error). Extends rule 7 (SHORTHAND_RES).
10. Analyst tip must fit the story (Mitch, 2026-12-16): after a big jump (+3% or more) a "strong buy / buy" tip
    contradicts the story and is an error; use it on drops, flat days or when the ratings genuinely support the story.
11. Analyst tip says only the biggest step's share aloud; the card shows the rest (Mitch, 2026-12-16).
12. (rule 9 covers the article: a bare "European Union approved..." or "SEC approved..." is an error.)
13. Helpful purpose (a warning): when the story is a move, at least one scene should tie it to something useful
   with concrete data (analyst ratings now vs before, valuation vs history, what similar dips did). See
   .claude/agents/script-writer.md "Be helpful with a purpose".

Used by script_length.py (so every draft and the reviewer run it). Standalone:

    python pipeline/script_rules.py --job job-0003      # exit 1 on any error
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIRST_SECONDS_WORDS = 8  # about 3 s of narration; also the formats' hook word limit

# Outlets and data providers; the approved screenshot outlets are added at run time.
SOURCE_NAMES = ["Yahoo", "Finnhub", "ChartMill", "Bloomberg", "CNBC", "MarketWatch", "Barron's",
                "Reuters", "Motley Fool", "Seeking Alpha", "Benzinga", "TipRanks", "TIKR",
                "Investopedia", "Google Finance", "Wall Street Journal", "WSJ", "Financial Times",
                "Forbes", "Fortune", "Business Insider", "Investor's Business Daily", "Zacks",
                "Morningstar", "TheStreet", "Associated Press", "StockTwits"]
# Words that are also ordinary names or words are matched only after an attribution verb.
ATTRIBUTION_VERBS = r"(?:says?|said|according to|reports?|reported|writes?|wrote|via|per|from|data from|numbers from)"

ALLOWED_CAPS = {"AI", "CEO", "CFO", "ETF", "IPO", "GDP", "EPS", "USA", "US", "UK", "EU", "FDA", "SEC",
                "FED", "GTA", "NBA", "NFL", "OK", "TV", "PC", "GPU", "CPU", "IT", "EV", "AM", "PM",
                "ET", "FOMC", "CPI", "TSMC", "SP", "II", "III"}
CAPS_RE = re.compile(r"\b[A-Z]{2,5}\b(?!['’]s\b)")

DEFINITION_RES = [
    (re.compile(r"\b(ticker|ticker symbol|stock symbol|symbol)\b", re.I),
     "mentions the ticker/symbol; viewers know what it is and the card shows it"),
    (re.compile(r"\b(a |the |that's a |it's a )?(stock|share|shares|stock market|ticker|dividend|investor|index)\b[^.?!,]{0,12}\b(is|are|means|just means)\b[^.?!]{0,12}\b(a |an |when |basically|simply|short for|your|the way)", re.I),
     "defines a basic term (stock, share, market...)"),
    (re.compile(r"\b(for (those|anyone|people) (who )?(don't|do not) know|in case you (don't|do not) know|as you (may )?know|if you're new)\b", re.I),
     "explains something most viewers already know"),
    (re.compile(r"\bwhat is a\b|\bwhat's a (stock|share|ticker)\b", re.I), "defines a basic term"),
    (re.compile(r"\b(stands? for|short for)\b", re.I), "spells out an abbreviation; skip it unless it is the story"),
]

FILLER_OPENERS = [
    r"hey", r"hi", r"hello", r"welcome", r"what's up", r"yo", r"okay", r"ok", r"alright", r"so", r"well", r"now",
    r"look", r"listen", r"guys", r"today", r"right now", r"breaking", r"big news", r"stock market (news|update)",
    r"did you know", r"have you heard", r"guess what", r"you won't believe", r"you wouldn't believe",
    r"let's (talk|dive|look|get)", r"in this (video|short)", r"here's the (thing|deal|story)", r"let me tell you",
    r"quick (update|news)", r"fun fact", r"check this out", r"get this", r"buckle up", r"stay tuned",
]
FILLER_RE = re.compile(r"^\W*(?:" + "|".join(FILLER_OPENERS) + r")\b", re.I)
HOOK_HAS_PUNCH = re.compile(r"\d|\?|\bnever\b|\bnot\b|\bbut\b|\byet\b|\bwhy\b|\bhow\b|\bmost\b|\bevery\b|\bbiggest\b|\bworst\b|\bonly\b|\bfirst\b", re.I)


# Very famous people who can be named by last name alone; everyone else needs a first name.
WELL_KNOWN = {"Musk", "Trump", "Biden", "Obama", "Bezos", "Zuckerberg", "Buffett", "Gates", "Jobs", "Putin"}
ORG_WORDS = r"(?:company|firm|business|fund|empire|startup|bank|group|brand)"
SURNAME_POSSESSIVE = re.compile(rf"\b([A-Z][a-z]{{2,}})['\u2019]s\s+(?:[\w-]+\s+){{0,2}}{ORG_WORDS}\b")
SHORTHAND_RES = [
    (re.compile(r"\b[Tt]he Street\b"), "say Wall Street or analysts, not \"the Street\""),
    (re.compile(r"\b(sell|buy)-side\b", re.I), "insider jargon; say what the analysts do in plain words"),
    # Say what a human would say (Mitch, 2026-12-16): spoken words and hook text use the everyday word.
    (re.compile(r"\bFOMC\b"), "say \"the Fed\", not \"FOMC\""),
    (re.compile(r"\b(YoY|QoQ)\b", re.I), "say \"from a year ago\" or \"from last quarter\""),
    # Market jargon a 15-30 year old may not know (Mitch, 2026-12-17, universal): say the plain thing.
    (re.compile(r"\b(rall(?:y|ies|ied|ying)|sell-?offs?|bullish|bearish|headwinds?|tailwinds?|capitulat\w+|"
                r"drawdowns?|pullbacks?|risk-(?:on|off)|bellwethers?|outperform\w*|underperform\w*|pared|"
                r"basis points?|bps|catalysts?|sentiment|volatil\w+)\b", re.I),
     "market jargon viewers may not know; say it plainly (\"jumped\", \"went up together\", \"fell\", \"optimistic\")"),
]
# Insider phrasing nobody says out loud (Mitch, 2026-12-19, permanent, universal): "Lilly's lead", "weight-loss drugs race".
# Say what happened in the words a popular news page for 15-30 year olds would use.
INSIDER_RES = [
    (re.compile(r"\b[A-Z][\w&.-]*['\u2019]s\s+(?:big |huge |early |growing |commanding )?lead\b|\b(?:the )?lead (?:in|over) the\b", re.I),
     "\"X's lead\" is insider talk; say who is ahead of whom, in what, in plain words"),
    (re.compile(r"\b(pipeline|market share|run-?rate|top line|bottom line|de-?risk\w*|moat|guidance|consensus|"
                r"fundamentals|multiple expansion|price action|first-mover|blockbuster)\b", re.I),
     "insider phrasing most viewers don't use; say the plain thing"),
]
# Repeating a key word (Mitch, 2026-12-19: "drug" over and over): a word may appear at most twice in a script.
REPEAT_MAX = 2
REPEAT_STOP = set("""about after again also analysts analyst been before being because between billion but could did does doing down
each even ever every from further have having here into just like made make many more most much never only other over
percent really rate rated same shares share should since some still stock stocks such than that their them then there
these they this those through today under until very want was were what when where which while will with would year
years your you and are for its not one out the two three four five six seven eight nine ten million trillion dollars
company price move moved moves jumped fell now new first last next back week month day days time""".split())
ADVICE_RES = [
    re.compile(r"\byou (should|need to|ought to|must|better) (buy|sell|hold|invest|get in|load up)\b", re.I),
    re.compile(r"\b(good|great|perfect|best|right) time to (buy|sell|invest|get in)\b", re.I),
    re.compile(r"\bbuy the dip\b|\bload up\b|\bfree money\b|\bcan't lose\b|\bguaranteed\b", re.I),
    re.compile(r"\b(i|we)('d| would| recommend| suggest)\b.*\b(buy|sell)\b", re.I),
]
HELPFUL_RE = re.compile(r"\banalysts?\b|\brat(e|es|ed|ing|ings)\b|\bprice target|\bforecast|\bexpect(s|ed)?\b|"
                        r"\bvaluation|\bcheaper|\bcompared (to|with)|\blast (month|year|quarter|time)|"
                        r"\bhistor|\busually|\btypically|\bsimilar|\bafter (a|an|similar)|\bearnings\b|\bwatch\b|\bcheck\b", re.I)


BIG_STAKE_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\s?(billion|million|trillion|bn|B|M)\b|\b(billion|million|trillion)\b", re.I)
CONTRAST_RE = re.compile(r"\b(but|yet|despite|even though|although|while|still|instead|so why|then why)\b", re.I)
TEASER_RE = re.compile(r"\b(why|what happened|what's going on|what is going on)\b", re.I)
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|percent)", re.I)


ANALYST_PCT_RE = re.compile(r"\d+(?:\.\d+)?\s*%\s*(?:of\s+(?:the\s+)?)?(?:\w+\s+)?analysts?\b", re.I)


def _one_analyst_pct_plus_a_move(line: str) -> bool:
    """True for "fell 19% this year, but 49% of analysts rate it a buy": exactly one percent is an analyst
    share and every other percent is a plain move (not followed by say/rate/buy/hold/sell)."""
    if len(ANALYST_PCT_RE.findall(line)) != 1:
        return False
    for m in PCT_RE.finditer(line):
        if ANALYST_PCT_RE.match(line, m.start()):
            continue
        if re.match(r"\s*(?:say|rate|buy|hold|sell|of\b)", line[m.end():], re.I):
            return False
    return True


def weak_hook(hook: str) -> list[str]:
    """Hook must carry the surprising reason or stakes itself, not tease a small move."""
    out: list[str] = []
    pcts = [float(x) for x in PCT_RE.findall(hook)]
    big = bool(BIG_STAKE_RE.search(hook)) or any(p >= 3 for p in pcts)
    if pcts and not big:
        out.append(f"scene 1 (hook): the only number is a small move ({', '.join(f'{p:g}%' for p in pcts)}); a small "
                   f"move is not a hook. Lead with the surprising reason or stakes (the big number, the contradiction, "
                   f"what it means for the viewer)")
    elif TEASER_RE.search(hook) and not big and not CONTRAST_RE.search(hook):
        out.append("scene 1 (hook): a bare \"why\" teaser; the reason or stakes only appear later. Put the surprising "
                   "fact in the hook itself (number + contradiction) so it stands on its own")
    return out


PRONOUN_OPENER = re.compile(r"^\W*(?:it|this|that|these|those|they|he|she|its|their)\b", re.I)
INDEFINITE_OPENER = re.compile(r"^\W*(?:a|an|one|some)\s", re.I)


def hook_standalone(hook: str, company: str | None = None) -> list[str]:
    """First-listen test (Mitch, 2026-12-17, universal): a stranger who hears only the hook, with no context from later
    in the video (they may never get there), must understand what it is about. The hook need not name the stock,
    but it must not lean on something the viewer has not met yet: no pronoun with no referent ("It moved 9%"), and no
    vague indefinite subject with nothing concrete to hold on to ("A dinner moved..."). Concrete anchor = a proper
    name (company, person, product, "the Fed"), or the company from topic.json. Judgement still decides the rest:
    the script-writer and reviewer run the cold-read test in their agent files."""
    out: list[str] = []
    words = hook.split()
    anchored = any(re.match(r"[A-Z][\w&'-]*", w.strip("\"'(")) for w in words[1:]) or \
        bool(re.match(r"\W*The\s+[A-Z]", hook))
    if company:
        anchored = anchored or any(len(w) > 2 and re.search(rf"\b{re.escape(w)}", hook, re.I)
                                   for w in re.findall(r"[A-Za-z0-9&'-]+", company))
    if PRONOUN_OPENER.search(hook):
        out.append("scene 1 (hook): opens with a pronoun (\"" + " ".join(words[:2]) + "...\") that refers to something "
                   "the viewer has not met; a hook must make sense on first listen with no context (Mitch, 2026-12-17)")
    elif INDEFINITE_OPENER.search(hook) and not anchored:
        out.append("scene 1 (hook): vague opening subject (\"" + " ".join(words[:3]) + "...\") with nothing concrete "
                   "to hold on to; viewers would have to watch on to understand it. Say the real thing in plain words "
                   "so it makes sense on first listen (Mitch, 2026-12-17)")
    out += hook_names_the_stock(hook, company)
    return out


MARKET_WORD_RE = re.compile(r"\b(stock|stocks|shares?|market|markets|price|prices|Nasdaq|Dow|S&P|chipmaker|"
                            r"carmaker|company|companies|investors?|billion|trillion|\$\d)", re.I)
VAGUE_VERB_RE = re.compile(r"\b(lifted|moved|hit|shook|changed|sent|boosted|rocked|helped|drove|did)\b", re.I)


# UNIVERSAL HOOK RULE (Mitch, 2026-12-18, permanent): hooks must be strong AND understandable universally.
# Understandable = hook_standalone + hook_names_the_stock (code); strong = weak_hook + HOOK_HAS_PUNCH; the
# cold-read judgement stays with the script-writer and reviewer.
EVENT_WORD_RE = re.compile(r"\b(dinner|lunch|meeting|call|talks?|visit|summit|deal|announcement|handshake)\b", re.I)
EVENT_PARTY_RE = re.compile(r"\b(with|between|and|from|by|at)\s+(?:the\s+|a\s+)?[A-Z]")


def hook_names_the_stock(hook: str, company: str | None = None) -> list[str]:
    """Hook must say WHAT happened to WHICH company or stock in plain words (Mitch, 2026-12-18, job preview "Trump's
    dinner lifted..."). A person or event plus a vague verb ("lifted", "moved") with no company, stock or market word
    makes no sense to a stranger, even though it opens with a name. The company name or a market word must be in
    the hook itself."""
    if EVENT_WORD_RE.search(hook) and not EVENT_PARTY_RE.search(hook):
        return ["scene 1 (hook): an event (\"" + EVENT_WORD_RE.search(hook).group(1) + "\") with no named other side; "
                "a stranger would ask who or what. Name who was involved, e.g. \"a dinner with Xi Jinping\" "
                "(stranger test, Mitch, 2026-12-18)"]
    named = bool(MARKET_WORD_RE.search(hook))
    if company:
        named = named or any(len(w) > 2 and re.search(rf"\b{re.escape(w)}", hook, re.I)
                             for w in re.findall(r"[A-Za-z0-9&'-]+", company))
    if not company and not named:
        # company unknown (no topic.json): accept a named entity after the first word, e.g. "Take-Two"
        named = any(re.match(r"[A-Z][\w&'-]*", w.strip("\"'(")) for w in hook.split()[1:]) or \
            bool(re.match(r"[A-Z][\w&-]*\b(?!['\u2019]s)", hook.strip("\"'( ")))
    if named:
        return []
    why = "a vague verb (\"" + VAGUE_VERB_RE.search(hook).group(1) + "\")" if VAGUE_VERB_RE.search(hook) else "no stock"
    return ["scene 1 (hook): names no company, stock or market word (" + why + "); say WHAT happened to WHICH company "
            "in plain words so it makes sense on first listen, e.g. \"Advanced Micro Devices stock jumped 9.3% after "
            "a dinner with Trump\" (Mitch, 2026-12-18)"]


# Organisations that get "the" and a full-then-short rule in speech (Mitch, 2026-12-16, universal). Add more here.
TERMS = {"European Union": "EU", "Federal Reserve": "Fed", "Securities and Exchange Commission": "SEC",
         "Department of Justice": "DOJ", "Federal Trade Commission": "FTC", "Food and Drug Administration": "FDA",
         "Federal Communications Commission": "FCC", "Department of Defense": "DoD", "United Nations": "UN",
         "World Health Organization": "WHO", "International Monetary Fund": "IMF"}
JUMP_PCT = 3.0
BUY_TIP_RE = re.compile(r"\b(strong buy|rate[sd]? (it|the stock|\w+) (a |as )?(strong )?buy|\d+ ?% of analysts[^.?!]{0,40}\bbuy)\b", re.I)


def _source_names() -> list[str]:
    names = list(SOURCE_NAMES)
    try:
        data = json.loads((REPO / "templates" / "screenshot-sources.json").read_text())
        names += [o["outlet"] for o in data.get("allowed", []) if o.get("outlet")]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return sorted({n for n in names if n}, key=len, reverse=True)


# Natural flow (Mitch, 2026-12-18, permanent, every video): scripts must not sound like a data readout.
OPEN_CLOSE_RE = re.compile(r"\b(opened|closed|open|close|opening|closing)\s+(?:the day\s+)?(?:at|near|around|just)\b", re.I)
DOLLAR_AMT_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\s+dollars?\b", re.I)
PRICE_PAIR_RE = re.compile(r"(?:\$\s?\d[\d,.]*|\b\d[\d,.]*\s+dollars?\b)[^.?!$]{0,25}?(?:\$\s?\d|\b\d[\d,.]*\s+dollars?\b)", re.I)


def natural_flow(lines: list[str]) -> tuple[list[str], list[str]]:
    """Catch the robotic readout ("opened at 120 dollars, closed at 98 dollars") and repeated sentence templates.
    The unit is said once ("from 120 to 98 dollars"; narrate.spoken merges "X dollars to Y dollars"),
    open/close wording is replaced by what the price DID, and no two scenes share one template."""
    errs: list[str] = []
    warns: list[str] = []
    pair_scenes = []
    for i, line in enumerate(lines, 1):
        n_open_close = len(OPEN_CLOSE_RE.findall(line))
        if n_open_close >= 2:
            errs.append(f"scene {i}: reads like a data table (\"opened at ..., closed at ...\"); say what the price "
                        f"did in one human phrase (\"fell from 120 to 98 dollars\", \"ended the day at 98\")")
        elif n_open_close == 1:
            warns.append(f"scene {i}: \"opened/closed at\" is readout wording; prefer what the price did "
                         f"(\"jumped from 120 to 132\", \"ended the day near 98\")")
        if PRICE_PAIR_RE.search(line):
            pair_scenes.append(i)
            if re.search(r"\b(?:from|between)\b[^.?!]*\$\s?\d[\d,.]*[^.?!$]*\b(?:to|and)\b[^.?!]*\$\s?\d", line, re.I) is None \
                    and len(DOLLAR_AMT_RE.findall(line)) >= 3:
                warns.append(f"scene {i}: three or more dollar amounts in one scene sounds like a readout; "
                             f"keep the one or two that carry the story")
    if len(pair_scenes) >= 2:
        warns.append(f"scenes {', '.join(map(str, pair_scenes))} each pair two prices in the same template; "
                     f"give only one scene a price pair and say the others a different way (a percent, a gap, a comparison)")
    # same opening words in several scenes = repeated template
    starts: dict[str, list[int]] = {}
    for i, line in enumerate(lines[1:], 2):
        toks = re.sub(r"[\d$,.%]+", "N", line.lower()).split()[:2]
        if len(toks) == 2:
            starts.setdefault(" ".join(toks), []).append(i)
    for key, idx in starts.items():
        if len(idx) >= 3 or (len(idx) == 2 and "N" in key):
            warns.append(f"scenes {', '.join(map(str, idx))} all start \"{key}\"; vary how each sentence begins "
                         f"so it sounds like a person talking, not a template")
    return errs, warns


HOOK_MAX_WORDS = 12   # Mitch, 2026-12-19: the hook's first sentence lands in about 3 s


def _stem(w: str) -> str:
    w = w.lower().replace("\u2019", "'")
    w = re.sub(r"'s$", "", w)
    for suf in ("ies", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def repeated_words(lines: list[str], company: str | None = None) -> list[str]:
    """Errors for a content word (4+ letters, not the company's own name) said more than REPEAT_MAX times in the
    whole voiceover (Mitch, 2026-12-19, universal: "drug" was said again and again)."""
    own = {_stem(w) for w in re.findall(r"[A-Za-z]+", company or "")}
    counts: dict[str, int] = {}
    for line in lines:
        for w in re.findall(r"[A-Za-z][A-Za-z'\u2019-]{3,}", line):
            st = _stem(w)
            if w.lower() in REPEAT_STOP or st in REPEAT_STOP or st in own:
                continue
            counts[st] = counts.get(st, 0) + 1
    return [f"the word \"{w}\" is said {n} times; a person varies the words (at most {REPEAT_MAX} per video). Use a "
            f"different plain word or drop the line (Mitch, 2026-12-19)" for w, n in counts.items() if n > REPEAT_MAX]


def check(lines: list[str], ticker: str | None = None, company: str | None = None,
          move_pct: float | None = None) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for the voiceover lines (scene 1 is the hook)."""
    errors: list[str] = []
    warnings: list[str] = []
    names = _source_names()
    name_alt = "|".join(re.escape(n) for n in names)
    attrib = re.compile(rf"\b{ATTRIBUTION_VERBS}\s+(?:the\s+)?(?:{name_alt})\b|\b(?:{name_alt})\s+(?:says?|said|reports?|reported|writes?|wrote|lists?|listed|calls?|called|notes?|noted|shows?|showed)\b", re.I)
    bare_source = re.compile(rf"\b(?:{name_alt})\b")  # case-sensitive: "Yahoo", "ChartMill"
    tick = (ticker or "").strip()
    for i, line in enumerate(lines, 1):
        if attrib.search(line) or bare_source.search(line):
            m = attrib.search(line) or bare_source.search(line)
            errors.append(f"scene {i}: says a source aloud (\"{m.group(0)}\"); sources go on screen and in the "
                          f"description only, never in the voiceover")
        if tick and re.search(rf"\b{re.escape(tick)}\b", line):
            errors.append(f"scene {i}: reads the ticker \"{tick}\" aloud; say the company name only")
        else:
            for m in CAPS_RE.finditer(line):
                w = m.group(0)
                if w not in ALLOWED_CAPS and w != w[0] + w[1:].lower() and not re.fullmatch(r"[IVX]+", w):
                    if not tick:  # without topic data, flag a likely ticker only as a warning
                        warnings.append(f"scene {i}: \"{w}\" looks like a ticker or unexplained abbreviation; "
                                        f"say the company name instead")
                    break
        for m in SURNAME_POSSESSIVE.finditer(line):
            who = m.group(1)
            if re.search(r"[A-Z][a-z]+\s+$", line[:m.start()]):
                continue  # a first name stands before it ("Michael Saylor's company")
            if who not in WELL_KNOWN and who.lower() not in (company or "").lower():
                errors.append(f"scene {i}: \"{m.group(0)}\" names a person by last name only; viewers don't know "
                              f"who {who} is. Use the full name (first and last) or the company's own name "
                              f"(\"Strategy, the company that buys Bitcoin\")")
        for rx, why in SHORTHAND_RES:
            m = rx.search(line)
            if m:
                errors.append(f"scene {i}: \"{m.group(0)}\" is insider shorthand; {why}")
        for rx, why in INSIDER_RES:
            m = rx.search(line)
            if m:
                errors.append(f"scene {i}: \"{m.group(0)}\" {why} (Mitch, 2026-12-19)")
        for rx in ADVICE_RES:
            m = rx.search(line)
            if m:
                errors.append(f"scene {i}: \"{m.group(0)}\" reads as personal buy/sell advice; state what "
                              f"analysts rate or what happened before, never tell the viewer what to do")
        for rx, why in DEFINITION_RES:
            m = rx.search(line)
            if m:
                errors.append(f"scene {i}: \"{m.group(0).strip()}\" {why}; use the seconds for something "
                              f"viewers don't already know")
    if move_pct is not None and move_pct >= JUMP_PCT:
        for i, line in enumerate(lines, 1):
            m = BUY_TIP_RE.search(line)
            if m:
                errors.append(f"scene {i}: \"{m.group(0)}\" is a buy-side analyst tip right after a {move_pct:+.1f}% "
                              f"jump; it contradicts the story. Use the analyst tip on a drop or a flat day, or skip it")
    for i, line in enumerate(lines, 1):
        if re.search(r"\banalysts?\b|\brat(e|ed|ing|ings)\b", line, re.I) and len(PCT_RE.findall(line)) >= 2 \
                and not re.search(r"\b(up|down|from|vs|versus|than)\b", line, re.I) \
                and not _one_analyst_pct_plus_a_move(line):   # one "49% of analysts" next to a price move is fine
            errors.append(f"scene {i}: gives several analyst percentages; say only the biggest step "
                          f"(Mitch, 2026-12-16), the scale card shows the rest")
    # Say-it-like-a-human for every organisation/term in TERMS (Mitch, 2026-12-16, universal, not just the EU):
    # full name with "the" the first time, the short form with "the" after, never the full name twice.
    for full_name, short_name in TERMS.items():
        full_re = re.compile(rf"\b{re.escape(full_name)}\b")
        short_re = re.compile(rf"\b{re.escape(short_name)}\b")
        seen_full = False
        for i, line in enumerate(lines, 1):
            for rx, label in ((full_re, full_name), (short_re, short_name)):
                for m in rx.finditer(line):
                    if not re.search(r"\b[Tt]he $", line[:m.start()]):
                        errors.append(f"scene {i}: \"{m.group(0)}\" without \"the\"; a real person says \"the {label}\", "
                                      f"never starts with the bare name (Mitch, 2026-12-16)")
                        break
            full, short = full_re.search(line), short_re.search(line)
            if short and not seen_full and not full:
                warnings.append(f"scene {i}: first mention says \"{short_name}\"; the first time say "
                                f"\"the {full_name}\", then \"the {short_name}\" (Mitch, 2026-12-16)")
            if full and seen_full:
                errors.append(f"scene {i}: says \"{full_name}\" again; after the first time say \"the {short_name}\" "
                              f"so it isn't repetitive (Mitch, 2026-12-16)")
            if full:
                seen_full = True
    if lines:
        hook = lines[0]
        words = hook.split()
        if FILLER_RE.search(hook):
            errors.append(f"scene 1 (hook): opens with filler (\"{' '.join(words[:3])}...\"); the first seconds "
                          f"must start on the number, question or claim itself")
        if len(words) > 0 and not HOOK_HAS_PUNCH.search(hook):
            errors.append("scene 1 (hook): no number, question or contrast; use a proven hook type "
                          "(shocking number, contradiction, direct question, bold claim)")
        first = re.split(r"(?<=[.!?])\s", hook.strip(), maxsplit=1)[0]
        if len(first.split()) > HOOK_MAX_WORDS:
            errors.append(f"scene 1 (hook): the first sentence is {len(first.split())} words; the hook's first sentence must "
                          f"land in about 3 s, so {HOOK_MAX_WORDS} words at most (job-0012's ran to 5.9 s). Cut it to the number "
                          f"and what happened.")
        errors += weak_hook(hook)
        errors += hook_standalone(hook, company)
        # filler right after the hook but still inside ~3 s of narration
        spoken_so_far = len(words)
        if spoken_so_far < FIRST_SECONDS_WORDS and len(lines) > 1 and FILLER_RE.search(lines[1]):
            warnings.append(f"scene 2 starts inside the first ~3 s with a filler opener "
                            f"(\"{' '.join(lines[1].split()[:3])}...\"); start on the fact")
    errors += repeated_words(lines, company)
    errors_w = natural_flow(lines)
    warnings += errors_w[1]
    errors += errors_w[0]
    if len(lines) > 1 and not any(HELPFUL_RE.search(l) for l in lines[1:]):
        warnings.append("no scene ties the story to something useful (analyst ratings now vs before, valuation "
                        "vs history, what similar moves did next); add one with data from topic.json "
                        "\"helpful_data\" when it fits")
    return errors, warnings


def _load(job: str | None, path: str | None):
    if job:
        sp = REPO / "scripts" / f"{job}.json"
        tp = REPO / "data" / job / "topic.json"
    else:
        sp, tp = Path(path), Path(path).parent / "topic.json"
    script = json.loads(sp.read_text())
    topic = {}
    try:
        topic = json.loads(tp.read_text())
    except (OSError, ValueError):
        pass
    return script, topic


def _topic_move(topic: dict) -> float | None:
    import helpful_data
    return helpful_data._move_from_topic(topic)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("script", nargs="?")
    p.add_argument("--job")
    a = p.parse_args(argv)
    if not (a.job or a.script):
        p.error("give a script path or --job")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import narrate
    script, topic = _load(a.job, a.script)
    lines = [l for l in narrate.scene_lines(script) if l.strip()]
    errs, warns = check(lines, topic.get("ticker"), topic.get("company"), _topic_move(topic))
    for w in warns:
        print(f"warning: {w}")
    for e in errs:
        print(f"ERROR: {e}")
    print("content rules: " + ("REJECTED" if errs else "ok"))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
