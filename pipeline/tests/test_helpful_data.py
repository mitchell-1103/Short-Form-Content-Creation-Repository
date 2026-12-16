import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import helpful_data as hd  # noqa: E402


def test_analyst_block_now_vs_before():
    rows = [{"period": "2026-11-01", "strongBuy": 29, "buy": 30, "hold": 2, "sell": 1, "strongSell": 0},
            {"period": "2026-12-01", "strongBuy": 38, "buy": 20, "hold": 2, "sell": 1, "strongSell": 0}]
    b = hd.analyst_block(rows)
    assert b["now"]["strong_buy"] == 38 and b["before"]["strong_buy"] == 29 and b["strong_buy_change"] == 9
    assert hd.analyst_block([]) is None


def test_similar_moves_counts_outcomes():
    closes = [(f"d{i}", 100.0) for i in range(60)]
    closes[10] = ("d10", 95.0)   # -5% day
    for i in range(11, 60):
        closes[i] = (f"d{i}", 100.0)
    s = hd.similar_moves(closes, -5.0)
    assert s["count"] == 1 and s["events"][0]["after_1d_pct"] > 0 and s["up_after_20d"] == 1


def test_unfetched_items_are_unverified(monkeypatch):
    monkeypatch.setattr(hd, "fetch_closes", lambda t: (_ for _ in ()).throw(RuntimeError("x")))
    d = hd.build("NVDA", -4.0, None)
    assert "analysts" not in d and any("analyst" in u for u in d["unverified"])
    assert any("similar" in u for u in d["unverified"])
