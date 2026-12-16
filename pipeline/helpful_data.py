"""Fetch the "helpful_data" block for a job's topic.json (Mitch, 2026-12-16, permanent).

Scripts should tie a move to something useful with concrete numbers (see CLAUDE.md "Helpful with a
purpose"). This tool gathers them from real sources only and never guesses:

- analyst ratings now vs the month before: Finnhub /stock/recommendation (free tier).
- price target: Finnhub /stock/price-target is a paid endpoint; on 403 it is listed as unverified.
- past similar moves: the stock's own earlier one-day moves of about the same size (Yahoo, via
  yfinance) and the price change 1, 5 and 20 trading days later. Skipped as unverified if Yahoo fails.

Anything that could not be fetched goes in "unverified" (the script-writer must not use it).
Information only, never advice. Usage:

    python pipeline/helpful_data.py --job job-0004            # writes data/<id>/topic.json helpful_data
    python pipeline/helpful_data.py --ticker NVDA --move -4.2  # print only
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

FINNHUB = "https://finnhub.io/api/v1"


def rating_counts(row: dict) -> dict:
    buy = int(row.get("strongBuy", 0)) + int(row.get("buy", 0))
    sell = int(row.get("sell", 0)) + int(row.get("strongSell", 0))
    return {"period": row.get("period"), "strong_buy": int(row.get("strongBuy", 0)), "buy": int(row.get("buy", 0)),
            "hold": int(row.get("hold", 0)), "sell": int(row.get("sell", 0)),
            "strong_sell": int(row.get("strongSell", 0)), "buy_or_strong_buy": buy,
            "sell_or_strong_sell": sell, "total": buy + sell + int(row.get("hold", 0)),
            **_pcts(buy, int(row.get("strongBuy", 0)), int(row.get("hold", 0)), sell)}


def _pcts(buy: int, strong_buy: int, hold: int, sell: int) -> dict:
    total = buy + hold + sell
    if not total:
        return {}
    r = lambda n: round(100.0 * n / total)  # noqa: E731
    return {"pct_buy_or_strong_buy": r(buy), "pct_strong_buy": r(strong_buy), "pct_hold": r(hold),
            "pct_sell_or_strong_sell": r(sell)}


def analyst_block(rows: list[dict], source: str = "Finnhub analyst recommendations") -> dict | None:
    """Newest month vs the month before, from Finnhub recommendation rows (newest first or not)."""
    rows = sorted((r for r in rows if r.get("period")), key=lambda r: r["period"], reverse=True)
    if not rows:
        return None
    now = rating_counts(rows[0])
    out = {"now": now, "source": source, "as_of": now["period"]}
    if len(rows) > 1:
        out["before"] = rating_counts(rows[1])
        out["strong_buy_change"] = now["strong_buy"] - out["before"]["strong_buy"]
        out["buy_or_strong_buy_change"] = now["buy_or_strong_buy"] - out["before"]["buy_or_strong_buy"]
    return out


def similar_moves(closes: list[tuple[str, float]], move_pct: float, tol: float = 1.5, min_gap: int = 5) -> dict:
    """Earlier one-day moves of the same direction within +-tol points, and the change 1/5/20 days later."""
    events = []
    last = -10**9
    for i in range(1, len(closes) - 1):
        chg = (closes[i][1] / closes[i - 1][1] - 1) * 100
        same_way = (chg < 0) == (move_pct < 0)
        if same_way and abs(abs(chg) - abs(move_pct)) <= tol and i - last >= min_gap:
            ev = {"date": closes[i][0], "move_pct": round(chg, 2)}
            for n in (1, 5, 20):
                if i + n < len(closes):
                    ev[f"after_{n}d_pct"] = round((closes[i + n][1] / closes[i][1] - 1) * 100, 2)
            events.append(ev)
            last = i
    stats = {"count": len(events), "events": events[-8:]}
    for n in (1, 5, 20):
        vals = [e[f"after_{n}d_pct"] for e in events if f"after_{n}d_pct" in e]
        if vals:
            stats[f"up_after_{n}d"] = sum(v > 0 for v in vals)
            stats[f"of_{n}d"] = len(vals)
            stats[f"median_after_{n}d_pct"] = round(sorted(vals)[len(vals) // 2], 2)
    return stats


def fetch_analysts(ticker: str, key: str):
    import polite_fetch
    return polite_fetch.get_json(f"{FINNHUB}/stock/recommendation", params={"symbol": ticker, "token": key})


def fetch_yahoo_analysts(ticker: str) -> list[dict]:
    """Yahoo Finance's own analyst buckets (strong buy / buy / hold / sell / strong sell) via yfinance.
    Rows look like Finnhub's, with periods "0m" (this month), "-1m" ... turned into sortable dates."""
    import yfinance as yf
    df = yf.Ticker(ticker).recommendations_summary
    rows = []
    today = dt.date.today().replace(day=1)
    for _, r in df.iterrows():
        n = abs(int(str(r["period"]).replace("m", "") or 0))
        y, m = today.year, today.month - n
        while m <= 0:
            y, m = y - 1, m + 12
        rows.append({"period": f"{y}-{m:02d}-01", "strongBuy": int(r["strongBuy"]), "buy": int(r["buy"]),
                     "hold": int(r["hold"]), "sell": int(r["sell"]), "strongSell": int(r["strongSell"])})
    return rows


def fetch_target(ticker: str, key: str):
    import polite_fetch
    try:
        d = polite_fetch.get_json(f"{FINNHUB}/stock/price-target", params={"symbol": ticker, "token": key})
    except Exception:  # paid endpoint: 403 on the free plan
        return None
    return d if d and d.get("targetMean") else None


def fetch_closes(ticker: str, years: int = 5) -> list[tuple[str, float]]:
    import yfinance as yf
    h = yf.Ticker(ticker).history(period=f"{years}y", auto_adjust=True)["Close"].dropna()
    return [(d.strftime("%Y-%m-%d"), float(v)) for d, v in h.items()]


def build(ticker: str, move_pct: float | None, key: str | None) -> dict:
    out: dict = {"ticker": ticker, "fetched": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                 "note": "information only, never buy or sell advice; say sources on screen, never aloud",
                 "unverified": []}
    # Mitch (2026-12-16): show the viewers Yahoo Finance's analyst split, so Yahoo first, Finnhub as the backup.
    block = None
    try:
        block = analyst_block(fetch_yahoo_analysts(ticker), "Yahoo Finance analyst ratings")
    except Exception as e:
        out["unverified"].append(f"analyst ratings from Yahoo: fetch failed ({type(e).__name__}); trying Finnhub")
    if not key:
        if not block:
            out["unverified"].append("analyst ratings: FINNHUB_KEY not set")
    else:
        if not block:
            try:
                block = analyst_block(fetch_analysts(ticker, key))
            except Exception as e:
                out["unverified"].append(f"analyst ratings: fetch failed ({type(e).__name__})")
        t = fetch_target(ticker, key)
        if t:
            out["price_target"] = {"mean": t.get("targetMean"), "high": t.get("targetHigh"),
                                   "low": t.get("targetLow"), "as_of": t.get("lastUpdated"),
                                   "source": "Finnhub price target"}
        else:
            out["unverified"].append("price target: not available on the Finnhub plan")
    if block:
        out["analysts"] = block
    elif not any("analyst ratings" in u for u in out["unverified"]):
        out["unverified"].append("analyst ratings: none returned")
    if move_pct is None:
        out["unverified"].append("past similar moves: the move size was not given")
    else:
        try:
            out["similar_moves"] = {**similar_moves(fetch_closes(ticker), move_pct),
                                    "source": "Yahoo Finance price history"}
        except Exception as e:
            out["unverified"].append(f"past similar moves: Yahoo fetch failed ({type(e).__name__})")
    out["unverified"].append("valuation vs history: not fetched; leave it out of the script")
    return out


def _move_from_topic(topic: dict) -> float | None:
    for k in ("change_pct", "percent_change", "move_pct", "pct_change", "percent"):
        v = topic.get(k)
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            try:
                return float(v.replace("%", "").replace("+", ""))
            except ValueError:
                pass
    return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--job")
    p.add_argument("--ticker")
    p.add_argument("--move", type=float, help="the one-day move in percent, e.g. -4.2")
    a = p.parse_args(argv)
    key = os.environ.get("FINNHUB_KEY")
    if a.job:
        path = REPO / "data" / a.job / "topic.json"
        topic = json.loads(path.read_text())
        ticker = a.ticker or topic.get("ticker")
        if not ticker:
            print("no ticker in topic.json", file=sys.stderr)
            return 1
        data = build(ticker, a.move if a.move is not None else _move_from_topic(topic), key)
        topic["helpful_data"] = data
        path.write_text(json.dumps(topic, indent=2))
        print(f"helpful_data saved to {path.relative_to(REPO)}; unverified: {len(data['unverified'])}")
        return 0
    if not a.ticker:
        p.error("give --job or --ticker")
    print(json.dumps(build(a.ticker, a.move, key), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
