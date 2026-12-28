"""Tests for pipeline/editor.py. Offline: made-up (--demo) prices, silent
narration with hand-made word timings. Run: python -m pytest pipeline/tests"""

import json
import re
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import editor as ed  # noqa: E402

TODAY = __import__("datetime").date(2026, 12, 14)


@pytest.fixture(autouse=True)
def no_network_music(monkeypatch, request):
    """Production always adds music (ensure_music); these tests stay offline unless they test it."""
    if "music_is_added_by_default" not in request.node.name:
        monkeypatch.setattr(ed, "ensure_music", lambda paths, fmt: None)


# --- text helpers ------------------------------------------------------------

def test_written_tokens_keep_script_numbers_with_spoken_timing():
    text = "It closed at $12.05 today."
    spoken = "It closed at 12 dollars and 5 cents today.".split()
    words = [{"word": w, "start": i * 0.2, "end": i * 0.2 + 0.15} for i, w in enumerate(spoken)]
    toks = ed.written_tokens(text, words)
    assert [t.text for t in toks] == ["It", "closed", "at", "$12.05", "today."]
    money = toks[3]
    assert money.start == words[3]["start"] and money.end == words[7]["end"]
    # a price over $40 is said in whole dollars: two spoken words, one caption token
    toks = ed.written_tokens("It closed at $210.15.", [{"word": w, "start": i, "end": i + .5} for i, w in
                                                      enumerate("It closed at 210 dollars.".split())])
    assert [t.text for t in toks][-1] == "$210.15." and ed.display(toks[-1].text) == "$210"


def test_written_tokens_fall_back_to_spoken_words():
    words = [{"word": "hello", "start": 0, "end": 0.2}]
    assert [t.text for t in ed.written_tokens("two words", words)] == ["hello"]


@pytest.mark.parametrize("raw, shown", [
    ("today,", "today"), ("9.4%.", "9.4%"), ("$231.96,", "$232"), ("$12.05", "$12.05"), ("$1,234.56", "$1,230"), ("model —", "model"), ("fell—", "fell"), ("So…", "So"), ("$210.15.", "$210"), ("why?", "why?"), ("10th.", "10th"),
])
def test_display(raw, shown):
    assert ed.display(raw) == shown


def test_number_values_skip_dates():
    assert ed.number_values("On Dec 10 it fell -6.12%") == [(6.12, 2)]
    assert ed.number_values("$1,200.50 and 3.5B") == [(1200.5, 2), (3.5, 1)]


def test_untraced_numbers():
    known = [210.15, 9.40249, 6.12]
    assert ed.untraced_numbers(["$210.15", "-9.4%", "-9.40%", "GTA 6", "since 2022"], known) == []
    assert ed.untraced_numbers(["-9.5%"], known) == ["9.5 in '-9.5%'"]


def test_card_spec_from_on_screen_text():
    spec = ed.card_spec({"on_screen_text": "TAKE-TWO / -9.4%"})
    assert spec["title"] == ["TAKE-TWO"] and spec["big"] == {"text": "-9.4%", "tone": "down"}
    spec = ed.card_spec({"on_screen_text": "TWO DROPS / Dec 10: -6.12% / Dec 14: -9.40%"})
    assert [i["label"] for i in spec["items"]] == ["Dec 10", "Dec 14"]


def test_visual_kind():
    assert ed.visual_kind("price chart") == "chart"
    assert ed.visual_kind("comparison split") == "comparison"
    assert ed.visual_kind("stock clip") == "media"
    assert ed.visual_kind("headline card") == "headline"
    assert ed.visual_kind("stat card") == "stat"


def test_format_layout_override(tmp_path):
    f = tmp_path / "formats.json"
    f.write_text(json.dumps({"formats": [{"id": "F01", "name": "Number shock",
                                          "editor": {"hook_big_px": 300, "unknown_key": 1}}]}))
    layout, entry = ed.load_layout(ed.format_name(None, "Number shock"), f)
    assert layout["hook_big_px"] == 300 and "unknown_key" not in layout and entry["id"] == "F01"
    layout, entry = ed.load_layout("nope", f)
    assert entry is None and layout == ed.DEFAULT_LAYOUT


def test_audio_filter_ducks_music_under_voice():
    assert "sidechaincompress" not in ed.audio_filter(30, False, -30)
    f = ed.audio_filter(30, True, -30)
    assert "[music][key]sidechaincompress" in f
    assert "loudnorm=I=-30" in f and "volume=2.0dB" in f and "alimiter" in f
    # No dynamic loudness on the full mix: it would lift the music in every pause.
    assert f.count("loudnorm") == 2


# --- a small job -------------------------------------------------------------

SCENES = [
    ("Take-Two just fell 9.4% in one day.", "stat card",
     {"title": "TAKE-TWO", "big": "-9.4%", "sub": "in one day"}),
    ("It closed at $210.15 today, down from $231.96 on Friday, and that is a lot.", "price chart", None),
    ("It was the second big drop in under a week, after a fall of 6.12% on December 10th.",
     "comparison split", {"title": "TWO BIG DROPS", "items": [{"label": "Dec 10", "value": "-6.12%"},
                                                              {"label": "Dec 14", "value": "-9.40%"}]}),
    ("Nobody has said why yet, so keep an eye on what the company says next.", "stat card",
     {"title": "WHY? / NOT CONFIRMED"}),
]


def make_job(root: Path, scenes=SCENES, seconds_per_word=0.48, topic_extra=None):  # 0.48: the 1.13x finished video stays over 25 s
    import narrate

    jid = "job-0099"
    (root / "jobs").mkdir()
    (root / "scripts").mkdir()
    (root / "data" / jid).mkdir(parents=True)
    assets = root / "assets" / jid
    assets.mkdir(parents=True)
    (root / "jobs" / f"{jid}.json").write_text(json.dumps(
        {"id": jid, "topic": "test", "stage": "assets", "status": "done", "logs": [], "checks": []}))
    script = {"id": jid, "scenes": [
        {"voiceover": vo, "visual": vis, "on_screen_text": "", "source": "Sample data", **({"card": c} if c else {})}
        for vo, vis, c in scenes]}
    (root / "scripts" / f"{jid}.json").write_text(json.dumps(script))
    topic = {"chart": {"ticker": "TTWO", "kind": "drop"},
             "facts": {"close": 210.15, "prev": 231.96, "move": -9.40, "move2": -6.12}, **(topic_extra or {})}
    (root / "data" / jid / "topic.json").write_text(json.dumps(topic))
    t, out = 0.0, []
    for i, (vo, _, _) in enumerate(scenes):
        words = narrate.spoken(vo).split()
        ws = []
        for w in words:
            ws.append({"word": w, "start": round(t, 3), "end": round(t + seconds_per_word * 0.9, 3)})
            t += seconds_per_word
        out.append({"scene": i + 1, "text": vo, "spoken": " ".join(words), "start": ws[0]["start"],
                    "end": ws[-1]["end"], "words": ws})
        t += 0.45
    dur = round(t, 3)
    with wave.open(str(assets / "narration.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(np.zeros(int(dur * 24000), np.int16).tobytes())
    (assets / "narration.json").write_text(json.dumps({"duration": dur, "scenes": out,
                                                        "files": {"wav": str(assets / "narration.wav")}}))
    return jid


def editor_for(root, jid, **kw):
    brand = json.loads(ed.BRAND_PATH.read_text())
    return ed.Editor(ed.JobPaths(root, jid), brand, demo=True, today=TODAY, **kw)


def test_plan_keeps_captions_clear_of_chart_and_cards(tmp_path):
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check()
    band_top = e.frame.band[0]
    assert e.chart.chart_box[3] < band_top  # the chart ends above the caption band
    for sc in e.scenes:
        for el in sc.elements:
            assert el.max_box()[3] < band_top, el.name
    for gi in range(len(e.captions.groups)):
        assert e.captions.box_of(e.captions.sprite(gi, 0))[1] >= band_top
    assert {c["name"]: c["result"] for c in e.checks}["layout: safe zone, caption band, no overlaps"] == "pass"


def test_hook_number_is_exact_on_frame_one(tmp_path):
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    hook = e.scenes[0]
    big = next(el for el in hook.elements if el.name == "big number")
    assert big.text == "-9.4%" and big.appear == 0.0 and big.slam > 1
    # The only text the number element can show is its final value; frame 1 draws it.
    frame = e.render_frame(0.0)
    arr = np.asarray(frame)[int(big.y):int(big.y + big.img.height), int(big.x):int(big.x + big.img.width), :3]
    red = np.array(ed.rgb(e.colors["down"]))
    assert (np.abs(arr.astype(int) - red).sum(axis=2) < 60).mean() > 0.05


def test_overlapping_layout_fails(tmp_path):
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    els = e.scenes[0].elements
    els[1].y = els[0].y  # put the number on top of the title
    with pytest.raises(ed.EditError, match="overlaps"):
        e.check()


def test_card_too_tall_fails(tmp_path):
    long = [(vo, vis, c) for vo, vis, c in SCENES]
    long[3] = (long[3][0], "stat card", {"title": "WHY? / " + "VERY LONG WORDS HERE " * 40,
                                         "sub": "x " * 40, "big": "-9.4%",
                                         "items": [{"label": "A", "value": "-6.12%"}, {"label": "B", "value": "-9.40%"}]})
    jid = make_job(tmp_path, long)
    e = editor_for(tmp_path, jid)
    with pytest.raises(ed.EditError):
        e.plan()
        e.check()


def test_too_short_fails_and_marks_job_failed(tmp_path):
    jid = make_job(tmp_path, seconds_per_word=0.1)
    code = ed.main(["--job", jid, "--root", str(tmp_path), "--demo"], today=TODAY)
    assert code == 1
    job = json.loads((tmp_path / "jobs" / f"{jid}.json").read_text())
    assert job["status"] == "failed" and "25-45" in job["logs"][-1]["message"]
    assert not (tmp_path / "output" / f"{jid}.mp4").exists()


def test_music_must_be_logged(tmp_path):
    jid = make_job(tmp_path)
    music = tmp_path / "assets" / jid / "music.wav"
    with wave.open(str(music), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(np.zeros(24000, np.int16).tobytes())
    code = ed.main(["--job", jid, "--root", str(tmp_path), "--demo", "--music", str(music)], today=TODAY)
    assert code == 1
    assert "sources.json" in json.loads((tmp_path / "jobs" / f"{jid}.json").read_text())["logs"][-1]["message"]


def test_approved_job_is_never_touched(tmp_path):
    jid = make_job(tmp_path)
    p = tmp_path / "jobs" / f"{jid}.json"
    p.write_text(json.dumps({"id": jid, "stage": "review", "status": "approved"}))
    assert ed.main(["--job", jid, "--root", str(tmp_path), "--demo"], today=TODAY) == 2
    assert json.loads(p.read_text())["status"] == "approved"


def test_render_end_to_end(tmp_path):
    jid = make_job(tmp_path)
    # an article overlay on scene 2 (over the chart) and a photo for a media scene
    from PIL import Image
    assets = tmp_path / "assets" / jid
    ov = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ov.paste((15, 19, 40, 255), (0, 0, 1080, 700))      # full-width scrim, as article_shot.py makes
    ov.paste((255, 255, 255, 255), (145, 256, 925, 620))   # centered on the axis (0.5 percent left of center, x 535)
    ov.save(assets / "article-test-overlay.png")
    Image.new("RGB", (64, 64)).save(assets / "article-test.png")
    (assets / "sources.json").write_text(json.dumps([
        {"file": f"assets/{jid}/article-test.png", "scene": 2, "type": "article screenshot"}]))
    code = ed.main(["--job", jid, "--root", str(tmp_path), "--demo", "--fps", "3"], today=TODAY)
    assert code == 0
    out = tmp_path / "output" / f"{jid}.mp4"
    assert out.exists() and out.stat().st_size > 10_000
    # Mitch hard rule (2026-12-20): the finished video plays final_speed times faster than the narration timeline
    import subprocess
    probe = subprocess.run([ed.pc.require_ffmpeg(), "-i", str(out)], capture_output=True, text=True).stderr
    h, m_, sec = re.search(r"Duration: (\d+):(\d+):([\d.]+)", probe).groups()
    narr = json.loads((tmp_path / "assets" / jid / "narration.json").read_text())["duration"] + ed.DEFAULT_LAYOUT["tail_s"]
    # within one frame: this test renders at 3 fps, so the length snaps to a 0.33 s grid
    assert abs(int(h) * 3600 + int(m_) * 60 + float(sec) - narr / ed.final_speed()) < 1 / 3 + 0.02
    job = json.loads((tmp_path / "jobs" / f"{jid}.json").read_text())
    assert job["stage"] == "edit" and job["status"] == "done"
    assert job["outputs"]["video"] == f"output/{jid}.mp4"
    rec = json.loads(out.with_suffix(".edit.json").read_text())
    assert rec["scenes"][1]["overlay"] is True and rec["demo"] is True
    assert any(c["name"].startswith("layout") and c["result"] == "pass" for c in rec["checks"])


def test_format_layout_boxes(tmp_path):
    boxes = {"sample_label": [65, 254, 928, 294], "hook_text": [65, 298, 928, 490],
             "main_visual": [65, 498, 928, 1182], "source_line": [65, 1190, 928, 1228],
             "captions": [65, 1232, 928, 1382]}
    fmt = tmp_path / "formats.json"
    fmt.write_text(json.dumps({"layouts": {"boxes": boxes},
                               "formats": [{"id": "F01", "name": "Shock number", "length": {"min_s": 20, "max_s": 45},
                                            "hook": {"on_screen_style": "giant number"}}]}))
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid, formats_path=fmt, format_id="F01")
    e.plan()
    e.check()
    assert e.frame.band == (1232, 1382)
    for sc in e.scenes:
        for el in sc.elements:
            b = el.max_box()
            if el.name == "source":
                assert ed.inside(b, boxes["source_line"])
            elif el.text:
                # A card's title and body are one stack over hook_text + main_visual (no hole
                # between them), so both are checked against that span.
                span = [boxes["hook_text"][0], boxes["hook_text"][1], boxes["main_visual"][2], boxes["main_visual"][3]]
                assert ed.inside(b, span), (sc.index, el.name)
    assert ed.inside(e.chart.chart_box, boxes["main_visual"])
    assert {c["name"]: c["result"] for c in e.checks}["format F01 (Shock number)"] == "pass"


def test_format_boxes_that_squash_the_chart_fail(tmp_path):
    boxes = {"hook_text": [65, 298, 928, 490], "main_visual": [65, 498, 928, 760],
             "source_line": [65, 1300, 928, 1370], "captions": [65, 1040, 928, 1270]}
    fmt = tmp_path / "formats.json"
    fmt.write_text(json.dumps({"layouts": {"boxes": boxes}, "formats": [{"id": "F09"}]}))
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid, formats_path=fmt, format_id="F09")
    with pytest.raises(ed.EditError, match="chart"):
        e.plan()
        e.check()


# --- every format in the library renders --------------------------------------

def _library_formats():
    data = json.loads(ed.FORMATS_PATH.read_text())
    return [f["id"] for f in data["formats"]]


NEWS_CHART = {"chart": {"ticker": "TTWO", "kind": "news", "event_date": "2026-12-11",
                        "headline": "Take-Two expects up to $3.5 billion in net bookings for the quarter",
                        "headline_source": "Yahoo Finance"}}


@pytest.mark.parametrize("news", [False, True], ids=["price-chart", "news-chart-with-headline"])
@pytest.mark.parametrize("fid", _library_formats())
def test_every_library_format_passes_the_editor_checks(tmp_path, fid, news):
    """Each format in templates/formats.json, with its real layout boxes, gets
    through the editor's layout checks, including a news chart whose headline
    takes two lines (the case that squashed F03's chart to 181 px)."""
    jid = make_job(tmp_path, topic_extra=NEWS_CHART if news else None)
    e = editor_for(tmp_path, jid, format_id=fid)
    assert e.format_entry is not None, f"{fid} not found in formats.json"
    e.plan()
    e.check()  # raises on any overlap, safe-zone break or a chart under chart_min_px
    boxes = e.frame.boxes
    cb = e.chart.chart_box
    assert cb[3] - cb[1] >= e.layout["chart_min_px"]
    assert ed.inside(cb, boxes["main_visual"])
    assert cb[3] < boxes["captions"][1]
    if news:
        assert e.chart.period_inline


# ------------------------------------------------------------- edit styles

def test_edit_style_library_loads_and_every_format_names_one():
    lib = json.loads(ed.EDIT_STYLES_PATH.read_text())
    ids = {s["id"] for s in lib["styles"]}
    assert lib["default"] in ids
    src_ids = {s["id"] for s in lib["sources"]}
    for s in lib["styles"]:
        assert set(s["evidence"]) <= src_ids, s["id"]
        assert s["confidence"] in ("low", "medium") and s["status"] == "unvalidated"
        assert s["pacing"]["max_gap_s"] <= 3.0
    formats = json.loads(ed.FORMATS_PATH.read_text())["formats"]
    for f in formats:
        assert f["edit_style"] in ids, f["id"]
        style, notes = ed.load_edit_style(f["edit_style"])
        assert not notes and style["id"] == f["edit_style"]
        # most beats can show a real photo or clip
        assert sum(1 for b in f["beats"] if b.get("media")) >= 3, f["id"]


def test_edit_style_falls_back_with_a_note(tmp_path):
    style, notes = ed.load_edit_style("E99")
    assert style["captions"]["style"] == "word_pop" and notes
    style, notes = ed.load_edit_style("E02", tmp_path / "missing.json")
    assert style["id"] is None and notes


def test_sfx_track_drops_sounds_that_crowd(tmp_path):
    path = tmp_path / "sfx.wav"
    kept = ed.make_sfx(path, 5.0, [(0.0, "hit"), (1.0, "whoosh"), (1.2, "hit"), (3.0, "hit")],
                       {"min_gap_s": 0.6, "hit_gain": 0.3, "whoosh_gain": 0.2})
    assert [k["time"] for k in kept] == [0.0, 1.0, 3.0]
    with wave.open(str(path)) as w:
        assert abs(w.getnframes() / w.getframerate() - 5.0) < 0.01
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    assert np.abs(data[: 48000 // 10]).max() > 1000            # hit at 0.0 s
    assert np.abs(data[int(2.0 * 48000):int(2.9 * 48000)]).max() == 0  # silence between sounds


def test_word_pop_captions_stay_in_band_with_the_bigger_word(tmp_path):
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid, edit_style="E02")
    e.plan()
    assert e.captions.style["active_scale"] > 1 and e.captions.style["uppercase"]
    assert e.captions.check() == []
    g = e.captions.groups[0]
    if len(g.tokens) > 1:
        assert e.captions.sprite(0, 0).width != e.captions.sprite(0, None).width


def test_backdrops_and_chart_intros_come_from_sources(tmp_path):
    from PIL import Image
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    Image.new("RGB", (400, 700), (90, 40, 40)).save(assets / "photo.jpg")
    entry = {"source": "Pexels", "license": "Pexels License", "credit_required": False}
    (assets / "sources.json").write_text(json.dumps([
        {**entry, "file": f"assets/{jid}/photo.jpg", "scene": 1, "role": "backdrop", "type": "photo"},
        {**entry, "file": f"assets/{jid}/photo.jpg", "scene": 2, "role": "chart_intro", "type": "photo"},
        {"file": f"assets/{jid}/photo.jpg", "scene": 3, "role": "backdrop", "type": "photo"},  # no license
    ]))
    e = editor_for(tmp_path, jid, edit_style="E01")
    scenes = e.plan()
    e.check()
    assert scenes[0].media_role == "backdrop"
    # a chart_intro entry is never used (Mitch, 2026-12-15): the chart starts on its own
    assert scenes[1].kind == "chart" and scenes[1].media is None and scenes[1].intro_s == 0
    assert scenes[2].media is None and any("no license" in w for w in e.warnings)
    # the hook card's text still sits on top of the backdrop, and the chart follows the intro
    f0 = e.render_frame(0.0)
    assert f0.size == (1080, 1920)
    events = e.sound_events()
    assert (0.0, "hit") in events
    assert not any(k == "whoosh" and abs(t - (scenes[1].start + 0.9)) < 1e-6 for t, k in events)


def test_media_punch_ins_change_the_picture():
    import tempfile
    from PIL import Image
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "p.png"
        Image.radial_gradient("L").convert("RGB").resize((300, 500)).save(p)
        m = ed.MediaSource(p, 108, 192, 30, 6.0, {"punch_in_scale": 1.1, "punch_in_every_s": 2.0,
                                                  "punch_settle_s": 0.1, "ken_burns_zoom": 1.05})
        assert m.punch_times() == [2.0, 4.0]
        assert m.zoom_at(2.5) > m.zoom_at(1.9) * 1.05   # punched in
        assert m.zoom_at(4.5) < m.zoom_at(3.9) / 1.05   # released
        assert m.frame(0.0).size == (108, 192)


def test_spoken_price_counts_as_traced():
    assert ed.untraced_numbers(["It closed at $232, then $1,230"], [231.96, 1234.56]) == []
    assert ed.untraced_numbers(["It closed at $240"], [231.96]) == ["240 in 'It closed at $240'"]


def test_photo_credit_shares_the_one_line_source_box(tmp_path):
    from PIL import Image
    boxes = {"sample_label": [65, 254, 928, 294], "hook_text": [65, 298, 928, 490],
             "main_visual": [65, 498, 928, 1182], "source_line": [65, 1190, 928, 1228],
             "captions": [65, 1232, 928, 1382]}
    fmt = tmp_path / "formats.json"
    fmt.write_text(json.dumps({"layouts": {"boxes": boxes},
                               "formats": [{"id": "F01", "name": "Shock number", "length": {"min_s": 20, "max_s": 45},
                                            "hook": {"on_screen_style": "giant number"}}]}))
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    Image.new("RGB", (400, 700), (90, 40, 40)).save(assets / "photo.jpg")
    (assets / "sources.json").write_text(json.dumps([
        {"file": f"assets/{jid}/photo.jpg", "scene": 1, "role": "backdrop", "type": "photo",
         "source": "Wikimedia Commons", "license": "CC BY 4.0", "credit_required": True,
         "credit_line": "Photo: Rick Obst / Wikimedia Commons, CC BY 4.0 (cropped)"}]))
    e = editor_for(tmp_path, jid, formats_path=fmt, format_id="F01")
    e.plan()
    e.check()  # raises on any layout problem
    foot = [el for el in e.scenes[0].elements if el.name in ("source", "credit")]
    assert len(foot) == 1 and "Rick Obst" in foot[0].text and "Source:" in foot[0].text
    assert ed.inside(foot[0].max_box(), boxes["source_line"])


def test_card_photo_also_shows_sharp_in_the_empty_space(tmp_path):
    # Mitch (2026-12-15): "way too much space not used"
    from PIL import Image
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    Image.new("RGB", (400, 700), (90, 40, 40)).save(assets / "photo.jpg")
    (assets / "sources.json").write_text(json.dumps([
        {"source": "Pexels", "license": "Pexels License", "credit_required": False,
         "file": f"assets/{jid}/photo.jpg", "scene": 1, "role": "backdrop", "type": "photo"}]))
    e = editor_for(tmp_path, jid, edit_style="E01")
    e.no_anim = True  # since 2026-12-19 an animation takes the space first; this test is about the photo
    scenes = e.plan()
    e.check()  # the spotlight never overlaps the card, the caption band or the safe-zone edge
    spots = [el for el in scenes[0].elements if el.name == "spotlight photo"]
    assert len(spots) == 1
    assert spots[0].img.height >= e.style["media"]["spotlight_min_px"]
    off = editor_for(tmp_path, jid, edit_style="E01")
    off.style["media"]["spotlight"] = False
    assert not any(el.name == "spotlight photo" for el in off.plan()[0].elements)


def _overlay(assets, name="article-test", scrim_h=700):
    from PIL import Image
    ov = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ov.paste((15, 19, 40, 255), (0, 0, 1080, scrim_h))
    ov.paste((255, 255, 255, 255), (145, 256, 925, scrim_h - 80))
    ov.save(assets / f"{name}-overlay.png")
    Image.new("RGB", (64, 64)).save(assets / f"{name}.png")


def test_headline_cutout_joins_the_card_at_the_end_of_the_scene(tmp_path):
    # Mitch (2026-12-15): elements should share the screen, not swap halves.
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    _overlay(assets)
    (assets / "sources.json").write_text(json.dumps([
        {"file": f"assets/{jid}/article-test.png", "scene": 4, "type": "article screenshot"}]))
    e = editor_for(tmp_path, jid, edit_style="E01")
    sc = e.plan()[3]
    a, b = sc.overlay_window
    assert b == pytest.approx(sc.length) and b - a <= e.layout["overlay_s"] + 1e-9
    assert any(el.appear <= a for el in sc.elements if el.name.startswith("title"))  # card is up first
    e.check()
    e2 = editor_for(tmp_path, jid, edit_style="E01")
    e2.layout["overlay_align"] = "start"
    assert e2.plan()[3].overlay_window[0] == 0.0


def test_spotlight_entry_fills_the_gap_on_any_card_scene(tmp_path):
    from PIL import Image
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    Image.new("RGB", (1200, 800), (200, 60, 120)).save(assets / "card.jpg")
    (assets / "sources.json").write_text(json.dumps([
        {"source": "own design", "license": "own work", "credit_required": True, "credit_line": "Logo: Test Co",
         "file": f"assets/{jid}/card.jpg", "scene": 1, "role": "spotlight", "type": "photo"}]))
    e = editor_for(tmp_path, jid, edit_style="E01")
    sc = e.plan()[0]
    assert sc.media is None  # a spotlight entry is never used as the background
    spots = [el for el in sc.elements if el.name == "spotlight photo"]
    assert len(spots) == 1
    assert any("Logo: Test Co" in el.text for el in sc.elements if el.name in ("source", "credit"))
    e.check()


def test_photo_holds_the_cutout_spot_until_the_cutout_arrives(tmp_path):
    from PIL import Image
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    _overlay(assets, scrim_h=860)  # tall cutout: no room for the photo under the card
    Image.new("RGB", (1200, 800), (90, 40, 40)).save(assets / "photo.jpg")
    (assets / "sources.json").write_text(json.dumps([
        {"file": f"assets/{jid}/article-test.png", "scene": 3, "type": "article screenshot"},
        {"source": "Pexels", "license": "Pexels License", "credit_required": False,
         "file": f"assets/{jid}/photo.jpg", "scene": 3, "role": "backdrop", "type": "photo"}]))
    e = editor_for(tmp_path, jid, edit_style="E01")
    e.no_anim = True  # this test is about the photo holding the spot; animations hold it the same way
    sc = e.plan()[2]
    spots = [el for el in sc.elements if el.name == "spotlight photo"]
    if sc.overlay_window[0] < 1.0:
        pytest.skip("scene too short for a held photo")
    assert len(spots) == 1
    sp = spots[0]
    assert sp.max_box()[3] <= sc.overlay_box[3]  # it sits where the cutout will be
    assert sp.until == pytest.approx(sc.overlay_window[0] + e.layout["transition_s"])
    e.check()  # under the cutout only before it arrives: allowed
    frame = Image.new("RGBA", (1080, 1920))
    sp.draw(frame, sp.until + 0.01, 0.28)
    assert frame.getbbox() is None


def test_definition_sources_are_never_drawn():
    for bad in ("Plain-language definition", "plain language definition", "General knowledge", None, ""):
        assert ed.clean_source(bad) is None
    assert ed.clean_source("Yahoo (via Finnhub), five sessions to the Dec 14 close") is not None


# ----------------------------------------------- centering and empty space (Mitch, 2026-12-15)

def _plan(tmp_path, **kw):
    jid = make_job(tmp_path, **kw)
    brand = json.loads(ed.BRAND_PATH.read_text())
    e = ed.Editor(ed.JobPaths(tmp_path, jid), brand, demo=True, today=TODAY)
    e.plan()
    return e


def test_column_is_centered_a_few_percent_left_and_inside_the_safe_zone():
    import composition
    brand = json.loads(ed.BRAND_PATH.read_text())
    cx, left, right = composition.column(brand)
    W = brand["frame"]["width"]
    assert 0 <= 100 * (W / 2 - cx) / W <= 4                  # a hair left of center (0.5 percent since 2026-12-16)
    assert abs((left + right) / 2 - cx) < 1                  # margins match around the axis
    sz = brand["safe_zone"]
    assert left >= W * sz["left_percent"] / 100 and right <= W * (1 - sz["right_percent"] / 100)
    big = dict(brand, composition={"center_shift_left_percent": 30})
    assert abs(100 * (W / 2 - composition.column(big)[0]) / W - composition.MAX_SHIFT_PERCENT) < 1e-6   # clamped


def test_every_element_and_the_captions_sit_on_the_axis(tmp_path):
    e = _plan(tmp_path)
    for sc in e.scenes:
        for el in sc.elements:
            if el.name.startswith(("divider", "item")):
                continue
            assert abs(el.x + el.img.width / 2 - e.frame.cx) < 1.0, (sc.index, el.name)
    cap = e.captions
    box = cap.box_of(cap.sprite(0, None))
    assert abs((box[0] + box[2]) / 2 - e.frame.cx) < 1.0


def test_off_axis_headline_cutout_fails_the_centering_check(tmp_path):
    from PIL import Image
    jid = make_job(tmp_path)
    assets = tmp_path / "assets" / jid
    ov = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
    ov.paste((255, 255, 255, 255), (66, 256, 666, 620))   # hugs the left edge
    ov.save(assets / "article-test-overlay.png")
    Image.new("RGB", (64, 64)).save(assets / "article-test.png")
    (assets / "sources.json").write_text(json.dumps([
        {"file": f"assets/{jid}/article-test.png", "scene": 2, "type": "article screenshot"}]))
    assert ed.main(["--job", jid, "--root", str(tmp_path), "--demo", "--fps", "3"], today=TODAY) == 1
    assert "centering" in json.loads((tmp_path / "jobs" / f"{jid}.json").read_text())["logs"][-1]["message"]


def test_empty_band_is_measured_and_text_grows_to_fill_it(tmp_path):
    e = _plan(tmp_path)
    limit = e.comp_limit_px()
    assert abs(limit - (e.content_area()[1] - e.content_area()[0]) * 0.20) < 1e-6
    for sc in e.scenes:
        band, _ = e.empty_band(sc)
        assert not e.clashes(sc)
        if sc.text_scale > 1:
            # grown text really is bigger than the 1.0 build and never past the cap
            assert sc.text_scale <= 1.5 + 1e-9
    # a scene with almost nothing on it is over the limit before growing and is reported
    sc = next(s for s in e.scenes if s.kind != "chart" and s.elements)
    sc.elements = sc.elements[:1]
    assert e.empty_band(sc)[0] > limit
    e.checks.clear()
    e.check_composition()
    check = next(c for c in e.checks if c["name"].startswith("empty space"))
    assert check["result"] == "warn" and "spotlight" in check["detail"]


def test_scaled_layout_scales_text_sizes_only():
    L = ed.DEFAULT_LAYOUT
    big = ed.scaled_layout(L, 1.5)
    assert big["title_px"] == round(L["title_px"] * 1.5) and big["caption_font_px"] == L["caption_font_px"]


# --- libass captions and the Whisper timing check ------------------------------

def test_libass_captions_same_words_and_band(tmp_path):
    import ass_captions
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid, caption_mode="libass")
    e.plan()
    text = ass_captions.build_ass(e.captions, "Montserrat ExtraBold", e.duration)
    assert "PlayResX: 1080" in text and "Montserrat ExtraBold" in text
    assert f"\\pos({round(e.frame.cx)}," in text
    assert text.count("Dialogue:") >= len(e.captions.groups)
    assert "9.4%".upper() in text.upper()
    assert ass_captions.ass_time(3.456) == "0:00:03.46"


def test_libass_render_has_captions_in_band(tmp_path):
    jid = make_job(tmp_path)
    e = editor_for(tmp_path, jid, caption_mode="libass")
    e.plan()
    e.check()
    out = tmp_path / "out.mp4"
    e.render(out)
    assert out.stat().st_size > 10_000


def test_caption_check_compare():
    import caption_check as cc
    exp = [{"word": "Take", "start": 0.0, "end": 0.4}, {"word": "fell", "start": 0.5, "end": 0.8},
           {"word": "hard", "start": 1.0, "end": 1.3}]
    heard = [{"word": "take", "start": 0.0, "end": 0.4}, {"word": "fell", "start": 1.2, "end": 1.5},
             {"word": "hard", "start": 1.6, "end": 1.9}]
    r = cc.compare(exp, heard, tolerance=0.35)
    assert r["matched"] == 3 and r["not_heard"] == []
    assert len(r["off_by_more_than_tolerance"]) == 2 and cc.verdict(r)


# --- collage photos and the continuous camera ----------------------------------

def test_collage_sprite_fits_budget_and_has_alpha():
    from PIL import Image
    im = Image.new("RGB", (500, 300), (200, 80, 80))
    sp = ed.collage_sprite(im, "#ffd84d", 1, 420, 300)
    assert sp.mode == "RGBA" and sp.width <= 420 and sp.height <= 300
    assert sp.getchannel("A").getbbox() is not None


def test_continuous_camera_matches_across_a_cut(tmp_path):
    from PIL import Image
    p = tmp_path / "a.jpg"
    Image.new("RGB", (800, 1400), (90, 90, 160)).save(p)
    cam = {"ken_burns_zoom": 1.1, "ken_burns_pan_px": 36, "punch_in_scale": 1.0, "punch_in_every_s": 0,
           "punch_settle_s": 0.16, "continuous": True}
    odd = ed.MediaSource(p, 270, 480, 30, 3.0, cam, None, direction=1)
    even = ed.MediaSource(p, 270, 480, 30, 3.0, cam, None, direction=-1)
    assert abs(odd.zoom_at(3.0) - even.zoom_at(0.0)) < 1e-6
    assert odd.reverse is False and even.reverse is True


def test_full_format_name_finds_the_format():
    layout, found = ed.load_layout("F02-why-did-it-move")
    assert found is not None and found["id"] == "F02"


def test_chart_hook_shows_the_hook_text_above_a_shorter_chart(tmp_path):
    """F02 opens on a chart: the script's hook text must be on frame 1 above the chart header,
    inside the safe zone, not overlapping, and the later chart keeps its full height (job-0002)."""
    scenes = [("Why did Nvidia just drop 3.56%?", "price chart", None),
              ("It makes the chips behind AI.", "stat card", {"title": "NVIDIA", "big": "$119"}),
              ("It closed at $119, down 3.56%, so", "price chart", None),
              ("What happens next? So the real question is", "stat card", {"title": "WHY?"})]
    jid = make_job(tmp_path, scenes, seconds_per_word=0.95)
    sp = tmp_path / "scripts" / f"{jid}.json"
    script = json.loads(sp.read_text())
    script["format"] = "F02-why-did-it-move"
    script["scenes"][0]["on_screen_text"] = "WHY -3.56%?"
    sp.write_text(json.dumps(script))
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check()
    hook = e.scenes[0]
    el = next(x for x in hook.elements if x.name == "hook text")
    assert el.text == "WHY -3.56%?" and el.appear == 0.0
    assert hook.chart_r is not None and hook.chart_r.chart_box[1] > el.box[3]
    later = e.scenes[2]
    assert later.chart_r is None and later.chart_r is not hook.chart_r
    assert e.chart.chart_box[3] - e.chart.chart_box[1] > hook.chart_r.chart_box[3] - hook.chart_r.chart_box[1]
    frame = e.render_frame(0.5)
    arr = np.asarray(frame)[int(el.y):int(el.y + el.img.height), int(el.x):int(el.x + el.img.width), :3]
    assert (arr.max(axis=2) > 150).mean() > 0.05  # bright hook text is on frame 1
    assert {c["name"]: c["result"] for c in e.checks}.get("hook (first 3 s)") != "fail"


def test_music_is_added_by_default_and_reused(tmp_path, monkeypatch):
    """Mitch 2026-12-16: every production video has music. No --music flag: the editor picks one."""
    import music
    jid = make_job(tmp_path)
    calls = []

    def fake_pick(mood, seconds, out_dir, source="auto", **kw):
        calls.append((mood, round(seconds, 1)))
        with wave.open(str(out_dir / "music.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes(np.zeros(24000, np.int16).tobytes())
        entry = {"asset": "music", "type": "music", "file": str((out_dir / "music.wav").resolve()),
                 "license": "own work", "mood": mood}
        (out_dir / "sources.json").write_text(json.dumps([entry]))
        return entry
    monkeypatch.setattr(music, "pick_and_save", fake_pick)
    paths = ed.JobPaths(tmp_path, jid)
    wav = ed.ensure_music(paths, None)
    assert wav == paths.assets / "music.wav" and len(calls) == 1
    assert ed.ensure_music(paths, None) == wav and len(calls) == 1   # a logged track is reused


def test_card_is_never_cropped_more_than_3_percent():
    # a 4:3 card (1200x900) into a 3:2 box: the old cover-crop cut ~11% (the "TESLA" word, 2026-12-16)
    assert ed.crop_fraction(1200, 900, 900, 600) > 0.1
    w, h = ed.fit_without_clipping(1200, 900, 900, 600)
    assert ed.crop_fraction(1200, 900, w, h) <= ed.MAX_CARD_CROP and w <= 900 and h <= 600
    assert abs(w / h - 4 / 3) < 0.01 and h == 600           # as big as the room allows, whole picture
    # a 3:2 card in a 3:2 box is untouched
    assert ed.fit_without_clipping(1200, 800, 900, 600) == (900, 600)
    # a wide photo in a tall box shrinks the box height, not the picture
    w, h = ed.fit_without_clipping(1200, 600, 600, 600)
    assert (w, h) == (600, 300)


def test_price_mismatches_flags_the_same_price_shown_two_ways():
    import editor
    closes = [360.0, 366.18, 363.56]
    assert editor.price_mismatches(["$366.24", "close $366.18", "$100.00"], closes) == ["$366.24 vs chart close $366.18"]
    assert editor.price_mismatches(["$366.18"], closes) == []


def test_collage_contrast_keeps_hues():
    import colorsys
    import editor
    from PIL import Image, ImageDraw, ImageOps
    import numpy as np
    photo = Image.new("RGB", (300, 400), (10, 30, 150))      # blue flag
    d = ImageDraw.Draw(photo)
    for x in range(20, 280, 60):
        d.ellipse((x, 100, x + 25, 125), fill=(200, 120, 20))  # orange-gold stars

    def hue(im):
        return colorsys.rgb_to_hsv(*[v / 255 for v in np.asarray(im)[112, 32]])[0] * 360

    old = Image.merge("RGB", [ImageOps.autocontrast(c, cutoff=1) for c in photo.split()])  # per channel: the old way
    assert abs(hue(editor.luma_autocontrast(photo)) - hue(photo)) < 12
    assert abs(hue(old) - hue(photo)) > 20          # the old way pushed orange-gold to yellow-green


def test_tiny_price_gaps_are_rounded_to_the_whole_dollar():
    import editor
    closes = [360.0, 366.18, 363.56]
    assert editor.round_tiny_price_gaps("$366.24", closes) == "$366"
    assert editor.round_tiny_price_gaps("$366.18", closes) == "$366.18"      # exact close stays
    assert editor.round_tiny_price_gaps("$370.50", closes) == "$370.50"      # a real difference stays
    assert editor._round_strings({"big": {"text": "$1,366.24"}, "sub": "x"}, [1366.18])["big"]["text"] == "$1,366"
    assert editor.round_tiny_price_gaps("$15.04", [15.00, 14.5]) == "$15.04"          # small prices keep their cents


def test_backdrop_with_light_ghost_text_is_dimmed_until_text_is_readable():
    """Mitch 2026-12-17: white captions over a blurred white 'AMD' card backdrop must not clash."""
    from PIL import Image
    import editor
    bright = Image.new("RGB", (200, 340), (20, 20, 40))
    bright.paste((255, 255, 255), (0, 100, 200, 240))   # a card's big white letters, blurred in the real pipeline
    dim = editor.backdrop_dim_for_contrast(bright, (15, 19, 40), 0.66)
    assert 0.66 < dim <= editor.BACKDROP_MAX_DIM
    dark = Image.new("RGB", (200, 340), (20, 20, 40))
    assert editor.backdrop_dim_for_contrast(dark, (15, 19, 40), 0.66) == 0.66


def _micron_like_backdrop():
    """Fixture from Mitch's job-0007 screenshot (2026-12-17): dark navy chip backdrop with a small grey-white
    'Micron' wordmark right where the white title 'MICRON TECHNOLOGY (MU)' is drawn."""
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (1080, 1920), (15, 19, 40, 255))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((60, 560, 1020, 1400), 40, outline=(120, 160, 210, 255), width=10)   # the chip outline
    d.rectangle((230, 760, 850, 860), fill=(170, 175, 190, 255))                                # light wordmark
    return im


def test_small_logo_wordmark_behind_title_is_darkened_even_when_whole_image_dim_misses_it():
    """The slip: the wordmark is well under 3 percent of the pixels, so the whole-image dim (97th percentile) left it."""
    import numpy as np
    import editor
    im = _micron_like_backdrop()
    assert editor.backdrop_dim_for_contrast(im.convert("RGB"), (15, 19, 40), 0.66) == 0.66   # old check sees nothing
    title_box = (120.0, 700.0, 960.0, 880.0)
    n = editor.darken_behind_text(im, [title_box])
    assert n > 0
    reg = np.asarray(im.convert("L").crop((120, 700, 960, 880)), dtype=float)
    assert reg.max() <= editor.TEXT_BEHIND_MAX_LUMA + 1
    far = np.asarray(im.convert("L").crop((300, 1000, 500, 1100)), dtype=float)               # outside text: untouched
    assert far.max() <= 80


def test_dark_backdrop_behind_text_is_left_alone():
    from PIL import Image
    import editor
    im = Image.new("RGBA", (400, 400), (15, 19, 40, 255))
    assert editor.darken_behind_text(im, [(50.0, 50.0, 350.0, 200.0)]) == 0


def test_editor_fills_card_scenes_itself_with_analyst_and_price_line_animations(tmp_path):
    """Mitch 2026-12-18: gaps and no analyst scene. With no spotlight logged, the editor makes one."""
    extra = {"company": "Micron", "helpful_data": {"analysts": {"source": "Yahoo Finance analyst ratings",
             "now": {"strong_sell": 1, "sell": 1, "hold": 6, "buy": 14, "strong_buy": 38}}}}
    scenes = [("Micron fell 12% in one day, even after revenue quadrupled and then some more.", "stat card",
               {"title": "MICRON", "big": "-12%", "sub": "in one day"}),
              ("Still, 63% of analysts rate Micron a strong buy, which is a lot of them.", "stat card",
               {"title": "ANALYSTS", "big": "63%", "sub": "say strong buy"})]
    jid = make_job(tmp_path, scenes, topic_extra=extra, seconds_per_word=0.9)
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check()
    names = [[el.name for el in sc.elements] for sc in e.scenes]
    # Mitch 2026-12-19: analyst data exists, so the analyst scene shows even in a scene whose voice never says "analysts"
    ok = ("analyst animation", "consensus_gauge animation", "char_analyst_flat animation", "char_analyst_glow animation")
    # Mitch 2026-12-20: the first chart-type scene of a video is the flat vector / glow sketch character chart
    assert any(n in names[0] for n in ("char_chart_flat animation", "char_chart_glow animation", "price line animation"))
    assert any(n in names[1] for n in ok)                # the voice says 63% of analysts: the analyst scene, number lands with the voice


def test_animations_span_the_column_with_format_boxes(tmp_path):
    """Mitch 2026-12-19 (Nike): with the F01 boxes the card text sat in main_visual, so animations came out at 55% of the
    column. The text now starts in hook_text and the animation gets the rest; the editor check enforces 80%."""
    fmt = tmp_path / "formats.json"
    fmt.write_text(json.dumps({"layouts": {"boxes": {"sample_label": [65, 254, 928, 294], "hook_text": [65, 346, 928, 538],
                                                      "main_visual": [65, 546, 928, 1182], "source_line": [65, 1190, 928, 1228],
                                                      "captions": [65, 1232, 928, 1382]}},
                               "formats": [{"id": "F01", "name": "Shock number", "length": {"min_s": 20, "max_s": 45},
                                            "hook": {"on_screen_style": "giant number"}}]}))
    extra = {"company": "Nike", "helpful_data": {"analysts": {"source": "Yahoo Finance analyst ratings",
             "now": {"strong_sell": 3, "sell": 6, "hold": 25, "buy": 8, "strong_buy": 2}}}}
    scenes = [("Nike fell 6.65% after its finance chief admitted losing market share.", "stat card",
               {"kicker": "NIKE (NKE)", "big": "-6.65%", "sub": "after its finance chief admitted losing market share"}),
              ("57 percent of analysts rate Nike a hold, which means they neither push it nor warn against it right now.",
               "stat card", {"title": "ANALYSTS", "big": "57%", "sub": "say hold"}),
              ("Nike makes shoes and clothes that people wear all over the world, every single day of the year.",
               "stat card", {"title": "NIKE", "sub": "shoes and clothes"}),
              ("So which one moved it, the finance chief or the Anthropic chip talks nobody has confirmed yet?",
               "stat card", {"title": "WHICH ONE", "sub": "moved it"})]
    jid = make_job(tmp_path, scenes, topic_extra=extra, seconds_per_word=0.6)
    e = editor_for(tmp_path, jid, formats_path=fmt, format_id="F01")
    e.plan()
    e.check()
    colw = e.frame.col[1] - e.frame.col[0]
    widths = [el.img.width for sc in e.scenes for el in sc.elements if isinstance(el, ed.AnimElement)]
    assert widths and all(w >= 0.88 * colw - 2 for w in widths), widths
    assert {c["name"]: c["result"] for c in e.checks}["animations fill the column"] == "pass"


def _novo_job(tmp_path, chart_last=True, stills=True):
    from PIL import Image
    extra = {"company": "Novo Nordisk", "move_percent": -4.28, "helpful_data": {"analysts": {
        "source": "Yahoo Finance analyst ratings", "now": {"strong_sell": 0, "sell": 1, "hold": 9, "buy": 3, "strong_buy": 1}}}}
    scenes = [("Novo Nordisk stock fell 4.28% after the FDA approved its weight-loss shot.", "stat card",
               {"kicker": "NOVO NORDISK (NVO)", "big": "-4.28%", "sub": "after the FDA approved its weight-loss shot"}),
              ("The shares ended the day near 38 dollars, down 4.28%.", "price chart", None),
              ("The worry is Lilly's lead in the weight-loss race.", "stat card",
               {"kicker": "THE WORRY", "big": "LILLY'S LEAD", "sub": "looks hard to close"}),
              ("In trials, Glemway helped people lose 22.7 percent of their weight.", "headline card",
               {"kicker": "GLEMWAY TRIAL", "title": "22.7% WEIGHT LOSS",
                "headline": {"text": "FDA approves Novo's Glemway for adults with obesity", "source": "Yahoo Finance"}}),
              ("64 percent of analysts rate Novo Nordisk a hold. Can it catch Lilly?", "price chart" if chart_last else "stat card",
               {"title": "ANALYSTS", "big": "64%", "sub": "say hold"} if not chart_last else None)]
    jid = make_job(tmp_path, scenes, topic_extra=extra, seconds_per_word=0.5)
    assets = tmp_path / "assets" / jid
    entries = []
    if stills:
        for n, scene in (("card-a.png", 3), ("card-b.png", 4)):
            Image.new("RGB", (1200, 700), (20, 28, 60)).save(assets / n)
            entries.append({"file": f"assets/{jid}/{n}", "scene": scene, "role": "spotlight", "source": "generated", "license": "own work"})
    (assets / "sources.json").write_text(json.dumps(entries))
    return jid


def test_still_spotlight_cards_and_animations_fill_the_column(tmp_path):
    """Mitch 2026-12-19 (job-0013): a themed still card was a third of the column. Every main visual spans the column."""
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check()
    colw = e.frame.col[1] - e.frame.col[0]
    widths = {sc.index: el.img.width for sc in e.scenes for el in sc.elements if isinstance(el, ed.AnimElement) or el.name == "spotlight photo"}
    assert widths and all(w >= 0.8 * colw - 2 for w in widths.values()), widths
    assert {c["name"]: c["result"] for c in e.checks}["animations fill the column"] == "pass"


def test_analyst_line_on_a_chart_scene_gets_the_analyst_animation(tmp_path):
    """Mitch 2026-12-19: the analyst percent was said over a chart scene, so no analyst animation ran there."""
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    last = e.scenes[-1]
    assert last.kind == "stat"
    assert any(isinstance(el, ed.AnimElement) for el in last.elements)
    assert e.anim_kinds[-1] in ("analyst_say", "consensus_gauge", "char_analyst_flat", "char_analyst_glow")


def test_even_gaps_check_exists_and_passes_on_card_scenes(tmp_path):
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check()
    assert {c["name"]: c["result"] for c in e.checks}["even gaps between elements"] == "pass"


def test_chart_readout_never_contradicts_the_story_move(tmp_path):
    """Mitch 2026-12-19 (job-0013): the story said -4.28% (one day) while the chart header read +2.5% (whole window)."""
    from types import SimpleNamespace as NS
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    chart = NS(s=NS(closes=[100.0, 101.0, 102.5]), event=None)
    e.topic = {"move_percent": -4.28}
    assert e.says_other_percent(NS(tokens=[]), chart) is True
    e.topic = {"move_percent": 2.5}
    assert e.says_other_percent(NS(tokens=[]), chart) is False


def test_price_closes_come_from_the_charts_own_price_file(tmp_path):
    """Mitch 2026-12-19: a topic with no chart section made price_closes fail once and stay failed, so the hook had no visual."""
    jid = _novo_job(tmp_path)
    assets = tmp_path / "assets" / jid
    (assets / "px.csv").write_text("Date,Close\n2026-12-16,40.5\n2026-12-17,40.21\n2026-12-18,38.49\n")
    src = json.loads((assets / "sources.json").read_text())
    src.append({"type": "price chart", "data_file": "px.csv", "data_source": "Yahoo Finance via yfinance", "scene": 2})
    (assets / "sources.json").write_text(json.dumps(src))
    e = editor_for(tmp_path, jid)
    e.chart_series = None
    assert e.price_closes() == [40.5, 40.21, 38.49]


def test_analyst_animation_runs_once_per_video(tmp_path):
    """Mitch 2026-12-19: the analyst scene is the best one; once per video, other scenes get other animations."""
    jid = _novo_job(tmp_path, chart_last=False, stills=False)
    sp = tmp_path / "scripts" / f"{jid}.json"
    d = json.loads(sp.read_text())
    d["scenes"][2]["voiceover"] = "64 percent of analysts rate Novo Nordisk a hold."
    sp.write_text(json.dumps(d))
    e = editor_for(tmp_path, jid)
    e.plan()
    analyst = [k for k in e.anim_kinds if k in ("analyst_say", "consensus_gauge", "rating_shift")]
    assert len(analyst) <= 1, e.anim_kinds
    assert e.anim_kinds.count("price_line") <= ed.MAX_PRICE_LINES


def test_real_video_hook_text_starts_at_the_top_of_the_safe_zone(tmp_path):
    """Mitch 2026-12-19: the format's hook_text box began below the sample-label strip, 100 px of dead space at the top
    of every real video. Without the demo label it starts at the safe-zone top."""
    jid = _novo_job(tmp_path)
    paths = ed.JobPaths(tmp_path, jid)
    brand = json.loads(ed.BRAND_PATH.read_text())
    real = ed.Editor(paths, brand, demo=False, today=TODAY, format_id="F01")
    demo = ed.Editor(paths, brand, demo=True, today=TODAY, format_id="F01")
    if real.frame.boxes is None:
        pytest.skip("F01 has no layout boxes here")
    assert real.frame.boxes["hook_text"][1] <= real.frame.safe[1] + 5
    assert demo.frame.boxes["hook_text"][1] > real.frame.boxes["hook_text"][1]


def test_price_closes_use_the_chart_scenes_own_window(tmp_path, monkeypatch):
    """Mitch 2026-12-19 (job-0013 preview): the topic alone has no window or event, only the chart scene's "chart" settings
    do, so the hook's price line failed to load and the hook was text only."""
    jid = _novo_job(tmp_path)
    sp = tmp_path / "scripts" / f"{jid}.json"
    d = json.loads(sp.read_text())
    d["scenes"][1]["chart"] = {"ticker": "NVO", "start": "2026-10-05", "end": "2026-12-18"}
    sp.write_text(json.dumps(d))
    seen = {}

    def fake(topic, scene_chart, demo, today):
        seen["chart"] = scene_chart
        from types import SimpleNamespace as NS
        return NS(closes=[40.0, 39.0, 38.5]), None, None
    monkeypatch.setattr(ed, "chart_series", fake)
    e = editor_for(tmp_path, jid)
    e.chart_series = None
    assert e.price_closes() == [40.0, 39.0, 38.5]
    assert seen["chart"] == {"ticker": "NVO", "start": "2026-10-05", "end": "2026-12-18"}


def test_text_only_scene_is_centred_between_top_and_source(tmp_path):
    """Mitch 2026-12-19: a text-only hook left one big hole under the text; the space is split evenly above and below."""
    jid = _novo_job(tmp_path, stills=False)
    e = editor_for(tmp_path, jid)
    e.no_anim = True
    e.plan()
    top, _ = e.content_area()
    checked = 0
    for sc in e.scenes:
        els = [x for x in sc.elements if not x.name.startswith(("source", "credit"))]
        src = next((x for x in sc.elements if x.name.startswith("source")), None)
        if sc.kind == "chart" or not els or src is None or any(isinstance(x, ed.AnimElement) or x.name == "spotlight photo" for x in els):
            continue
        above = min(x.max_box()[1] for x in els) - top
        below = (src.box[1] - 16) - max(x.max_box()[3] for x in els)
        assert abs(above - below) <= 40 or min(above, below) < 24, (sc.index, above, below)
        checked += 1
    assert checked >= 1


def test_written_tokens_line_up_when_dollars_is_said_once():
    words = [{"word": w, "start": i * 0.3, "end": i * 0.3 + 0.25}
             for i, w in enumerate("It closed at 860 dollars, now 803.".split())]
    toks = ed.written_tokens("It closed at $860, now $803.", words)
    assert [t.text for t in toks] == ["It", "closed", "at", "$860,", "now", "$803."]
    assert toks[3].end == words[4]["end"] and toks[5].start == words[6]["start"]


def test_price_line_uses_the_scripts_chart_when_topic_has_none(tmp_path):
    # job-0009 (Micron): topic.json had no "chart" block, only the script's chart scene did, so the
    # animated price line never filled the empty card scenes (Mitch, 2026-12-19: high-quality animations)
    jid = make_job(tmp_path)
    t = tmp_path / "data" / jid / "topic.json"
    topic = json.loads(t.read_text())
    topic.pop("chart")
    t.write_text(json.dumps(topic))
    s = tmp_path / "scripts" / f"{jid}.json"
    script = json.loads(s.read_text())
    script["scenes"][1]["chart"] = {"ticker": "TTWO", "start": "2026-10-05", "end": "2026-12-12"}
    s.write_text(json.dumps(script))
    assert editor_for(tmp_path, jid).price_closes()


def _nike_like_job(tmp_path):
    """job-0012 Nike: scene 2 is a "stock clip" (a campus photo) whose voice says "57% of analysts rate Nike a hold"."""
    from PIL import Image
    extra = {"company": "Nike", "move_percent": -6.65, "helpful_data": {"analysts": {
        "source": "Yahoo Finance analyst ratings", "now": {"strong_buy": 2, "buy": 8, "hold": 25, "sell": 6, "strong_sell": 3}}}}
    scenes = [("Nike admitted defeat. Stock fell 6.65%.", "stat card",
               {"kicker": "NIKE (NKE)", "big": "-6.65%", "sub": "after its finance chief admitted defeat"}),
              ("57% of analysts rate Nike a hold.", "stock clip", None),
              ("The shares slid from 34.01 to 31.75 dollars in a single day.", "price chart", None)]
    jid = make_job(tmp_path, scenes, topic_extra=extra, seconds_per_word=1.2)
    assets = tmp_path / "assets" / jid
    Image.new("RGB", (1080, 1920), (40, 90, 160)).save(assets / "campus.jpg")
    (assets / "sources.json").write_text(json.dumps([{"file": f"assets/{jid}/campus.jpg", "scene": 2, "role": "main",
                                                      "source": "Wikimedia Commons", "license": "CC BY 4.0",
                                                      "credit_required": True, "credit_line": "Photo: test, CC BY 4.0"}]))
    return jid


def test_photo_scene_with_an_analyst_line_runs_the_analyst_animation(tmp_path):
    """Mitch 2026-12-20 (job-0012 Nike): the analyst line sat on a bare photo scene with a huge empty area and no
    animation ran anywhere. The photo steps back as the backdrop and the analyst animation takes the spotlight."""
    jid = _nike_like_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check()
    sc = e.scenes[1]
    assert sc.media_role == "backdrop"
    assert any(isinstance(el, ed.AnimElement) for el in sc.elements)
    anim_library_kinds = ("analyst_say", "consensus_gauge", "rating_shift", "char_analyst_flat", "char_analyst_glow")   # Mitch 2026-12-20: the character looks lead
    assert any(k in anim_library_kinds for k in e.anim_kinds), e.anim_kinds
    assert {c["name"]: c["result"] for c in e.checks}["animations fill the column"] == "pass"


def test_blank_space_is_shared_evenly_between_stacked_elements(tmp_path):
    """Mitch 2026-12-24 (permanent): gaps between stacked elements of a card scene are even, never one big hole."""
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    for sc in e.scenes:
        if sc.kind == "chart" or sc.media_role == "main" or sc.overlay is not None:
            continue
        spans = sorted(e.occupied(sc, None, max(0.0, sc.length - 0.2)))
        sizes = [b0 - a1 for (a0, a1), (b0, b1) in zip(spans, spans[1:])]
        if len(sizes) >= 2:
            assert max(sizes) - min(sizes) <= 2 * ed.UNEVEN_GAP_PX, (sc.index, sizes)


def test_no_chart_animation_repeats_in_a_video(tmp_path):
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    charts = [k for k in e.anim_kinds if k.startswith("char_chart") or k == "price_line"]
    assert len(charts) == len(set(charts)), e.anim_kinds


def test_hook_card_with_too_many_or_unspoken_words_fails_not_warns(tmp_path):
    """Nike job-0012 (2026-12-25): an 11-word hook card with words the voice never says shipped because the check only
    warned. Same words on screen and spoken, at most hook_max_words, is a hard rule (CLAUDE.md hook section)."""
    scenes = [("Nike fell 6.65% after the finance chief admitted losing customers.", "price chart", None),
              ("It makes the sneakers and sportswear most people know and wear every single day.", "stat card", {"title": "NIKE"}),
              ("It closed lower on the day, so the real question is what comes next for the company.", "stat card", {"title": "NIKE"})]
    jid = make_job(tmp_path, scenes, seconds_per_word=0.95)
    sp = tmp_path / "scripts" / f"{jid}.json"
    script = json.loads(sp.read_text())
    script["format"] = "F02-why-did-it-move"
    script["scenes"][0]["on_screen_text"] = "Nike finance chief admitted losing ground after the earnings report today"
    sp.write_text(json.dumps(script))
    e = editor_for(tmp_path, jid)
    e.plan()
    e.check_hook()   # the full check() also stops an over-long card at the layout gate; this is the hook rule alone
    hook = next(c for c in e.checks if c["name"] == "hook (first 3 s)")
    assert hook["result"] == "fail", hook["detail"]
    assert "words on the hook card" in hook["detail"] and "not spoken" in hook["detail"]


def test_second_scripted_chart_becomes_a_card_and_the_change_never_counts_through_other_values(tmp_path):
    """Nike job-0012 (2026-12-25): scenes 3 and 6 were the same original price chart, and scene 3's header counted
    +1.9%, +17.4%, +0.1% while the story is -6.65%. A video shows a chart picture once; a readout that counts up is hidden
    when the story's own move is known."""
    scenes = [("Nike fell 6.65% after its finance chief admitted losing customers to rivals.", "stat card", {"title": "NIKE", "big": "-6.65%"}),
              ("It makes sneakers and sportswear most people know and wear every single day of the week.", "stat card", {"title": "NIKE"}),
              ("In one day, the shares fell lower, right after the report and that is a lot.", "price chart", None),
              ("Sales fell 11% and the finance chief told staff the company is losing ground right now.", "stat card", {"title": "SALES"}),
              ("So can the company really pull it off this time? Because", "price chart", None)]
    jid = make_job(tmp_path, scenes, seconds_per_word=0.5, topic_extra={"move_percent": -6.65})
    sp = tmp_path / "scripts" / f"{jid}.json"
    script = json.loads(sp.read_text())
    script["scenes"][4]["on_screen_text"] = "-6.65% / DEC 18"
    sp.write_text(json.dumps(script))
    e = editor_for(tmp_path, jid)
    e.plan()
    kinds = [sc.kind for sc in e.scenes]
    assert kinds.count("chart") == 1 and e.scenes[4].kind == "stat"
    chart_scene = next(sc for sc in e.scenes if sc.kind == "chart")
    assert chart_scene.hide_change is True       # the header never counts through values that contradict -6.65%
    e.topic = {**(e.topic or {}), "company": "Nike", "ticker": "NKE", "move_percent": -6.65}
    card = e.chart_card_for({"on_screen_text": "-6.65% / DEC 18"})
    assert card["big"] == "-6.65%" and card["title"] == "DEC 18"
    assert card["kicker"] == "Nike (NKE)"                            # company and ticker fill the card
    assert card["sub"] == "the stock's move in one day"              # the number is the story's own move
    assert "sub" not in e.chart_card_for({"on_screen_text": "$31.75 / DEC 18"})
    # the scripted second chart comes back as a different chart animation, so the last scene is neither empty nor still
    e2 = editor_for(tmp_path, jid)
    e2.plan()
    e2.check()
    last = e2.scenes[4]
    assert any("animation" in el.name for el in last.elements), [el.name for el in last.elements]
    assert e2.empty_band(last)[0] <= e2.comp_limit_px()


def test_a_still_stretch_over_three_seconds_gets_a_punch_instead_of_only_a_warning(tmp_path):
    """Nike job-0012 (2026-12-26): the last scene sat still for 3.5 s; the check only warned."""
    scenes = [("Nike fell 6.65% after its finance chief admitted losing customers to rivals.", "stat card", {"title": "NIKE", "big": "-6.65%"}),
              ("It makes sneakers and sportswear most people know and wear every single day of the week and weekend too.", "stat card", {"title": "NIKE", "big": "SNEAKERS"}),
              ("So can the company really pull it off this time? Because", "stat card", {"title": "NIKE"})]
    jid = make_job(tmp_path, scenes, seconds_per_word=0.9, topic_extra={"move_percent": -6.65})
    e = editor_for(tmp_path, jid)
    e.plan()
    before = e.max_visual_gap()
    added = e.fill_visual_gaps()
    after = e.max_visual_gap()
    assert before <= 3.0 or (added and after < before)
    assert after <= 3.05 or not added


def test_a_light_picture_behind_text_is_darkened_after_pictures_are_drawn(tmp_path):
    """Nike job-0012 (2026-12-26): the light source line sat on light ghost words from a spotlight picture, drawn after the
    clamp. Pictures now draw first, then the clamp, then text."""
    import numpy as np
    from PIL import Image
    import editor
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.plan()
    sc = next(s for s in e.scenes if any(el.name == "source" for el in s.elements))
    src = next(el for el in sc.elements if el.name == "source")
    x0, y0, x1, y1 = [int(v) for v in src.max_box()]
    bright = Image.new("RGBA", (x1 - x0 + 40, y1 - y0 + 40), (235, 235, 235, 255))
    sc.elements.insert(0, editor.Element("spotlight picture", "", bright, x0 - 20, y0 - 20, appear=0.0, pop=False))
    img = e.scene_frame(sc, sc.start + sc.length - 0.1).convert("L")
    around = np.asarray(img.crop((x0 - 12, y0 - 12, x1 + 12, y0 - 2)), dtype=float)   # just above the line, inside the pad
    assert around.max() <= editor.TEXT_BEHIND_MAX_LUMA + 2


def test_hyperframes_scene_never_repeats_a_number_the_card_shows_and_is_not_cropped(tmp_path):
    """Nike job-0012 (2026-12-28): the hook card said -6.65% and the HyperFrames panel said -6.65% again, and the panel's bottom
    edge was cut off (it has no source strip to crop)."""
    jid = _novo_job(tmp_path)
    e = editor_for(tmp_path, jid)
    e.topic = {**(e.topic or {}), "company": "Nike", "ticker": "NKE", "move_percent": -6.65}
    assert e.card_already_shows({"on_screen_text": "-6.65%", "card": {"big": "-6.65%"}}, "hf_stat", "Nike fell 6.65 percent today.", None)
    assert not e.card_already_shows({"on_screen_text": "SALES -11%", "card": {"big": "-11%"}}, "hf_stat", "Nike fell 6.65 percent today.", None)
    import editor
    assert editor.CAPTION_BEHIND_MAX_LUMA < editor.TEXT_BEHIND_MAX_LUMA


def test_caption_band_darkens_dim_ghost_words_more_than_other_text():
    import numpy as np
    from PIL import Image
    import editor
    im = Image.new("RGBA", (600, 300), (20, 20, 30, 255))
    im.paste(Image.new("RGBA", (400, 60), (62, 62, 70, 255)), (100, 120))     # a dim grey ghost word, under the old 70 clamp
    editor.darken_behind_text(im, [(100.0, 100.0, 500.0, 200.0)], editor.CAPTION_BEHIND_MAX_LUMA)
    assert np.asarray(im.convert("L").crop((120, 125, 480, 175)), dtype=float).max() <= editor.CAPTION_BEHIND_MAX_LUMA + 2
