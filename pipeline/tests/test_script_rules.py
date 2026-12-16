"""Tests for pipeline/script_rules.py (Mitch's 2026-12-16 content rules)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import script_rules as sr  # noqa: E402


def errs(*lines, ticker="ORCL"):
    return sr.check(list(lines), ticker, "Oracle")[0]


def test_spoken_source_rejected():
    assert errs("Oracle just gained 9.86% in one day.", "ChartMill says it led the S&P 500.")
    assert errs("Oracle just gained 9.86%.", "According to Yahoo, results beat estimates.")
    assert errs("Oracle just gained 9.86%.", "Yahoo Finance says AI worries eased.")


def test_ticker_read_or_explained_rejected():
    assert errs("Oracle, ticker O R C L, just gained 9.86%.")
    assert errs("Oracle, ORCL, just gained 9.86%.")
    assert errs("Oracle just gained 9.86%.", "A ticker is the short code a stock trades under.")


def test_basic_definition_rejected():
    assert errs("Oracle just gained 9.86%.", "A stock is a tiny piece of a company.")
    assert errs("Oracle just gained 9.86%.", "For those who don't know, shares move daily.")


def test_filler_hook_rejected_and_good_hook_passes():
    assert errs("Hey guys, today we look at Oracle.")
    assert errs("So, Oracle gained 9.86% today.")
    assert errs("Did you know Oracle gained 9.86%?")
    assert errs("Oracle just gained 9.86% in one day.", "Better-than-expected results lifted it.") == []


def test_jargon_explainer_still_allowed():
    assert errs("Take-Two just fell 9.4%.", "It expects $3.5 billion in net bookings, basically player spending.", ticker="TTWO") == []


def test_hook_without_punch_warns():
    assert sr.check(["Oracle moved on Monday."], "ORCL")[1]
