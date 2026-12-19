"""Tests for pipeline/script_rules.py (Mitch's 2026-12-16 content rules)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import script_rules as sr  # noqa: E402


def errs(*lines, ticker="ORCL", company="Oracle"):
    return sr.check(list(lines), ticker, company)[0]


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
    assert errs("Take-Two just fell 9.4%.", "It expects $3.5 billion in net bookings, basically player spending.", ticker="TTWO", company="Take-Two") == []


def test_hook_without_punch_is_error():
    assert sr.check(["Oracle moved on Monday."], "ORCL")[0]


def test_last_name_only_person_rejected():
    e = errs("Strategy fell 6%.", "Saylor's bitcoin company holds 640,000 coins.", ticker="MSTR", company="Strategy")
    assert any("Saylor" in x for x in e)
    assert errs("Strategy fell 6%.", "Michael Saylor's company holds 640,000 coins.", ticker="MSTR", company="Strategy") == []
    assert errs("Tesla fell 6%.", "Musk's company missed deliveries.", ticker="TSLA", company="Tesla") == []


def test_shorthand_and_advice_rejected():
    assert errs("Nvidia fell 4%.", "The Street still loves it.")
    assert errs("Nvidia fell 4%.", "You should buy the dip.")
    assert errs("Nvidia fell 4%.", "Now is a great time to buy.")


def test_analyst_facts_pass_and_missing_helpful_warns():
    lines = ["Nvidia fell 4% in one day.", "Now 38 analysts rate it a strong buy, up from 29 last month."]
    errors, warns = sr.check(lines, "NVDA", "Nvidia")
    assert errors == [] and not any("useful" in w for w in warns)
    _, warns = sr.check(["Nvidia fell 4% in one day.", "It closed at $180."], "NVDA", "Nvidia")
    assert any("useful" in w for w in warns)


def test_weak_hook_small_move_rejected():
    errs, _ = sr.check(["Why did Tesla only go up 1%?", "Analysts expect more."])
    assert any("small move" in e for e in errs)


def test_bare_why_teaser_rejected():
    errs, _ = sr.check(["Why did Tesla just move?", "Analysts expect more."])
    assert any("teaser" in e for e in errs)


def test_strong_hook_ok():
    errs, _ = sr.check(["Tesla added $60 billion in one day, but why?", "Analysts expect more."])
    assert not any("hook" in e for e in errs)


def test_eu_full_first_then_short():
    ok = ["The European Union approved it, but the stock barely moved.", "Then the EU said more."]
    e, w = sr.check(ok)
    assert not any("EU" in m for m in e) and not any("first mention" in m for m in w)
    e, w = sr.check(["The EU approved it, but the stock barely moved.", "More."])
    assert not any("EU" in m for m in e) and any("first mention" in m for m in w)
    e, _ = sr.check(["The European Union approved it, but the stock barely moved.", "The European Union said more."])
    assert any("again" in m for m in e)


def test_buy_tip_after_a_jump_is_an_error():
    lines = ["Tesla jumped 5% today.", "Now 60% of analysts on Yahoo Finance say it is a strong buy."]
    assert any("contradicts" in e for e in sr.check(lines, move_pct=5.0)[0])
    assert not any("contradicts" in e for e in sr.check(lines, move_pct=-5.0)[0])
    assert not any("contradicts" in e for e in sr.check(lines)[0])


def test_analyst_line_with_several_percentages_rejected():
    bad = ["Tesla fell 4%.", "49% of analysts say hold, 45% say buy and 6% say sell."]
    assert any("biggest step" in e for e in sr.check(bad)[0])
    good = ["Tesla fell 4%.", "49% of analysts say hold."]
    assert not any("biggest step" in e for e in sr.check(good)[0])


def test_european_union_needs_the():
    bad = sr.check(["European Union approved Tesla, but stock stalled.", "The EU said yes."])[0]
    assert any("without" in e for e in bad)
    assert any("without" in e for e in sr.check(["The European Union approved it, but the stock stalled.", "EU said yes."])[0])
    ok = sr.check(["The European Union approved Tesla, but the stock stalled.", "Then the EU's vote mattered."])[0]
    assert not any("without" in e for e in ok)


def test_every_term_in_terms_follows_the_rule():
    for full, short in [("Securities and Exchange Commission", "SEC"), ("Federal Reserve", "Fed")]:
        bad = sr.check([f"{full} just acted, and the stock fell.", f"Then the {short} spoke."])[0]
        assert any("without" in e for e in bad), full
        again = sr.check([f"The {full} acted, and the stock fell.", f"The {full} said more."])[0]
        assert any("again" in e for e in again), full
        ok = sr.check([f"The {full} acted, and the stock fell.", f"Then the {short} spoke."])[0]
        assert not any("again" in e or "without" in e for e in ok), full


def test_one_analyst_percent_next_to_a_price_move_is_fine_but_two_analyst_percents_are_not():
    import script_rules as sr
    ok = sr.check(["Tesla fell 19% this year, but 49% of analysts still rate it a buy."])
    bad = sr.check(["45% of analysts say buy and 30% say hold on Tesla."])
    flat = lambda r: " ".join(str(x) for x in (r if not isinstance(r, tuple) else r[0]))
    assert "several analyst" not in flat(ok)
    assert "several analyst" in flat(bad)


def test_hook_makes_sense_on_first_listen():
    """Mitch 2026-12-17: "A dinner moved..." needed the rest of the video to make sense. The hook need not name the
    stock, but it must stand alone."""
    bad = sr.check(["A dinner moved a chip giant's stock 9.3%.", "AMD jumped after the deal."], "AMD", "Advanced Micro Devices")[0]
    assert any("vague opening subject" in e for e in bad)
    assert any("pronoun" in e for e in sr.check(["It just jumped 9.3% in one day."], "AMD", "Advanced Micro Devices")[0])
    ok = sr.check(["Advanced Micro Devices jumped 9.3% in one day after a dinner."], "AMD", "Advanced Micro Devices")[0]
    assert not any("hook" in e and "scene 1" in e and ("vague" in e or "pronoun" in e) for e in ok)
    # not naming the stock is fine when the hook is clear on its own
    fine = sr.check(["Why did the Fed just spook every chip stock?"], "AMD", "Advanced Micro Devices")[0]
    assert not any("vague" in e or "pronoun" in e for e in fine)


def test_market_jargon_rejected():
    assert errs("Oracle just gained 9.86%.", "Chip stocks all rallied that day.")
    assert errs("Oracle just gained 9.86%.", "Investors are bullish on it.")
    assert not errs("Oracle just gained 9.86%.", "Chip stocks all jumped together that day.")


def test_hook_must_name_the_company_or_stock():
    """Mitch 2026-12-18: "Trump's dinner lifted..." passed because it had a name and no pronoun."""
    bad = sr.check(["Trump's dinner lifted a chip giant 9.3% in a day.", "AMD jumped after the deal."], "AMD",
                   "Advanced Micro Devices")[0]
    assert any("names no company" in e or "no named other side" in e for e in bad)
    ok = sr.check(["Advanced Micro Devices stock jumped 9.3% after a dinner with Trump.", "More."], "AMD",
                  "Advanced Micro Devices")[0]
    assert not any("names no company" in e for e in ok)


def test_event_in_hook_needs_a_named_party():
    bad = sr.check(["Advanced Micro Devices stock jumped 9.3% after a dinner.", "More."], "AMD", "Advanced Micro Devices")[0]
    assert any("no named other side" in e for e in bad)
    ok = sr.check(["Advanced Micro Devices stock jumped 9.3% after a dinner with Trump.", "More."], "AMD", "Advanced Micro Devices")[0]
    assert not any("no named other side" in e for e in ok)


def test_natural_flow_open_close_and_pairs():
    e, w = sr.natural_flow(["The stock opened at $120 and closed at $98.", "It fell."])
    assert e
    e, w = sr.natural_flow(["Shares fell from $120 to $98.", "That gap is $22."])
    assert not e
    e, w = sr.natural_flow(["Hook here.", "It closed at $98.", "From $5 to $6.", "From $7 to $9."])
    assert any("closed" in x for x in w) and any("same template" in x for x in w)
    e, w = sr.natural_flow(["Hook.", "Then it fell.", "Then it rose.", "Then it dipped."])
    assert any("all start" in x for x in w)


def test_hook_first_sentence_must_be_short():
    long_hook = "Oracle stock jumped 9.86% in one single day after the company told investors about its brand new giant cloud deal."
    assert any("first sentence" in e for e in errs(long_hook, "It matters."))
    assert not any("first sentence" in e for e in errs("Oracle stock jumped 9.86% in one day.", "It matters."))


def test_repeated_key_word_and_insider_phrasing_are_errors():
    lines = ["Novo Nordisk fell 17 percent in one day.", "Its weight-loss drug lost ground to Eli Lilly's lead.",
             "Another drug failed, and a third drug is late.", "What do you think?"]
    errs, _ = sr.check(lines, None, "Novo Nordisk", None)
    assert any('"drug"' in e and "times" in e for e in errs)
    assert any("lead" in e and "insider" in e for e in errs)
    ok = ["Novo Nordisk fell 17 percent in one day.", "Its weight-loss shot lost ground to a rival, Eli Lilly.",
          "A new medicine failed, and a third treatment is late.", "What do you think?"]
    errs, _ = sr.check(ok, None, "Novo Nordisk", None)
    assert not any("times" in e or "insider" in e for e in errs)
