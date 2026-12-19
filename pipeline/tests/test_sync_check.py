"""The spoken number must be the number on screen at that moment (sync_check.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import sync_check as sc  # noqa: E402


def spoken(text, a=6.5, b=7.0, scene=2):
    return [(n, a, b, scene) for n in sc.parse(text)]


def shown(text, a, b, source="card", scene=2):
    return [sc.Shown(n, a, b, source, scene) for n in sc.parse(text)]


def test_parse_prices_percents_units_and_skips_dates():
    got = [(n.kind, n.value) for n in sc.parse("closed at $802, up 256% on Dec 10, worth $1.2 billion in 2026")]
    assert got == [("usd", 802.0), ("pct", 256.0), ("usd", 1.2e9)]


def test_rounding_is_fine_but_other_numbers_are_not():
    assert sc.same(sc.parse("$860")[0], sc.parse("$859.62")[0])
    assert not sc.same(sc.parse("$802")[0], sc.parse("$931.24")[0])
    assert not sc.same(sc.parse("45%")[0], sc.parse("$45")[0])


def test_number_on_screen_at_the_right_time_passes():
    assert sc.compare(spoken("$860"), shown("$859.62", 6.0, 9.0)) == []


def test_number_shown_only_at_another_time_fails():
    issues = sc.compare(spoken("$860", 6.5, 7.0), shown("$860", 9.0, 12.0))
    assert [i.level for i in issues] == ["fail"]
    assert "on screen only at 9.0-12.0 s" in issues[0].text


def test_chart_readout_counting_through_other_prices_warns_not_fails():
    """job-0007: the voice said $802 while the chart readout still counted $337..$931 (and showed $802 later)."""
    screen = shown("$337.84", 5.9, 6.4, "chart") + shown("$931.24", 6.4, 7.5, "chart") + shown("$802", 8.0, 9.0, "chart")
    issues = sc.compare(spoken("$802", 6.58, 7.0), screen)
    assert [i.level for i in issues] == ["warn"]
    assert "$931.24" in issues[0].text


def test_number_never_shown_is_not_a_problem():
    assert sc.compare(spoken("$802"), shown("+7.87%", 6.0, 9.0)) == []


def test_conflicting_number_of_same_kind_warns():
    issues = sc.compare(spoken("49%"), shown("21%", 6.0, 9.0))
    assert [i.level for i in issues] == ["warn"]


def test_editor_pins_the_chart_readout_when_the_voice_says_the_final_price():
    """The fix for job-0007: a chart scene whose voice says the final close shows that close from frame 1."""
    from types import SimpleNamespace

    import editor
    chart = SimpleNamespace(s=SimpleNamespace(closes=[337.84, 931.24, 743.26, 802.0]), event=None)
    me = SimpleNamespace(chart_final=editor.Editor.chart_final)
    scene = lambda text: SimpleNamespace(tokens=[SimpleNamespace(text=text)])  # noqa: E731
    assert editor.Editor.says_final_readout(me, scene("$802"), chart) is True
    assert editor.Editor.says_final_readout(me, scene("$931"), chart) is False
    assert editor.Editor.says_final_readout(me, scene("138%"), chart) is True   # 802 / 337.84 - 1


def test_unit_in_the_next_word_counts_and_other_sized_prices_are_no_clash():
    n = sync_check.parse_words(["it", "added", "$300", "billion", "today"])
    assert [(i, x.value) for i, x in n] == [(2, 300e9)]
    spoken = [(sync_check.Num(17e9, "usd", 0, "$17 billion"), 1.0, 1.4, 1)]
    shown = [sync_check.Shown(sync_check.Num(125.57, "usd", 2, "$125.57"), 0.0, 3.0, "chart", 1)]
    assert sync_check.compare(spoken, shown) == []
