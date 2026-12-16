"""Tests for pipeline/music.py. Offline: catalogs and downloads are faked.
Run: python -m pytest pipeline/tests"""

import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import music as mu  # noqa: E402


@pytest.mark.parametrize("value, seconds", [
    ("3:12", 192.0), ("1:02:03", 3723.0), (95, 95.0), ("95", 95.0), ("", None), ("n/a", None), (None, None),
])
def test_parse_length(value, seconds):
    assert mu.parse_length(value) == seconds


def test_split_tags():
    assert mu.split_tags("Bright, Uplifting/Driving") == ["bright", "uplifting", "driving"]
    assert mu.split_tags(None) == []


PIECES = [
    {"title": "Dark Pulse", "filename": "Dark Pulse.mp3", "feel": "Dark, Intense, Driving",
     "genre": "Electronica", "length": "2:40", "isrc": "X1"},
    {"title": "Sunny Bounce", "filename": "Sunny Bounce.mp3", "feel": "Bright, Bouncy",
     "genre": "Pop", "length": "2:10"},
    {"title": "Too Short", "feel": "Dark, Intense", "genre": "Electronica", "length": "0:30"},
    {"title": "Funny Polka", "feel": "Bright, Humorous", "genre": "Polka", "length": "3:00"},
    {"title": "Apero Hour", "feel": "Bright, Uplifting", "genre": "Jazz", "length": "3:00"},
    {"title": "Jingle", "feel": "Bright", "genre": "Holiday", "length": "3:00"},
]


def test_rank_by_mood_length_and_rules():
    tracks = mu.incompetech_tracks(PIECES)
    tense = mu.rank_tracks(tracks, "tense", 30, "job-1", set(), set())
    assert [t.title for t in tense] == ["Dark Pulse"]          # too short, wrong feel dropped
    up = mu.rank_tracks(tracks, "upbeat", 30, "job-1", {"apero hour"}, set())
    titles = [t.title for t in up]
    assert "Sunny Bounce" in titles
    assert "Apero Hour" not in titles                            # blocklist
    assert "Funny Polka" not in titles and "Jingle" not in titles  # comedy/holiday avoided


def test_recently_used_is_ranked_last():
    tracks = mu.incompetech_tracks(PIECES)
    up = mu.rank_tracks(tracks, "upbeat", 30, "j", set(), {"sunny bounce"})
    assert up[-1].title == "Sunny Bounce"


def test_incompetech_track_fields_and_credit():
    t = mu.incompetech_tracks(PIECES)[0]
    assert t.url.endswith("mp3-royaltyfree/Dark%20Pulse.mp3")
    assert t.license == "CC BY 4.0" and t.credit_required
    line = t.credit_line("cut to 30.0 s")
    assert line.startswith('"Dark Pulse" Kevin MacLeod (incompetech.com)')
    assert "Creative Commons: By Attribution 4.0" in line and mu.CC_BY_4 in line


def tone(seconds, quiet_intro=0.0):
    t = np.arange(int(seconds * mu.SR)) / mu.SR
    x = 0.5 * np.sin(2 * np.pi * 220 * t)
    x[: int(quiet_intro * mu.SR)] *= 0.01
    return np.stack([x, x], axis=1).astype(np.float32)


def test_playing_start_skips_quiet_intro():
    audio = tone(60, quiet_intro=4.0)
    assert 3.5 <= mu.playing_start(audio, 30) <= 4.5


def test_cut_length_level_and_fade():
    clip = mu.cut(tone(60), 2.0, 30.0)
    assert len(clip) == 30 * mu.SR
    assert abs(float(np.abs(clip).max()) - 10 ** (-1 / 20)) < 1e-3
    assert np.abs(clip[-10:]).max() < 0.01                       # faded out at the end
    assert np.abs(clip[int(0.01 * mu.SR):int(0.1 * mu.SR)]).max() > 0.5  # no fade-in


def test_cut_refuses_too_short():
    with pytest.raises(mu.MusicError):
        mu.cut(tone(20), 0.0, 30.0)


@pytest.mark.parametrize("mood", mu.MOODS)
def test_generated_bed(mood):
    a = mu.generate_bed(mood, 12.0, seed=1)
    assert a.shape == (12 * mu.SR, 2)
    assert not np.isnan(a).any()
    assert np.abs(a[: mu.SR]).max() > 0.1                        # music from 0.0 s


def test_generated_source_entry(tmp_path):
    e = mu.pick_and_save("tense", 10.0, tmp_path, source="generated", salt="x", log=lambda *a, **k: None)
    assert (tmp_path / "music.wav").exists()
    data = json.loads((tmp_path / "sources.json").read_text())
    assert data[-1]["asset"] == "music" and data[-1]["source"] == "generated"
    assert data[-1]["credit_required"] is False and e["content_id_risk"] == "none"
    assert Path(data[-1]["file"]).resolve() == (tmp_path / "music.wav").resolve()


def test_logged_path_matches_editor(tmp_path, monkeypatch):
    """editor.py --music assets/<id>/music.wav finds the entry by its repo-relative path."""
    monkeypatch.setattr(mu, "REPO", tmp_path)
    out = tmp_path / "assets" / "job-7"
    e = mu.pick_and_save("neutral", 6.0, out, source="generated", log=lambda *a, **k: None)
    assert e["file"] == "assets/job-7/music.wav"
    import editor
    entry = editor.find_music_entry(json.loads((out / "sources.json").read_text()),
                                    tmp_path / "assets/job-7/music.wav", tmp_path)
    assert entry and entry["license"]


def test_auto_uses_incompetech_and_logs_credit(tmp_path, monkeypatch):
    monkeypatch.setattr(mu, "incompetech_catalog", lambda refresh=False: PIECES)
    fake = tmp_path / "fake.wav"
    import soundfile as sf
    sf.write(fake, tone(160, quiet_intro=3.0), mu.SR)
    monkeypatch.setattr(mu, "download", lambda t: fake)
    monkeypatch.setattr(mu, "recently_used", lambda job: set())
    out = tmp_path / "assets"
    (out).mkdir()
    (out / "sources.json").write_text(json.dumps([{"asset": "narration", "file": "narration.wav"}]))
    e = mu.pick_and_save("tense", 30.0, out, salt="job-9", log=lambda *a, **k: None)
    assert e["title"] == "Dark Pulse" and e["license"] == "CC BY 4.0"
    assert e["credit_line"].startswith('"Dark Pulse" Kevin MacLeod')
    assert e["start_in_track"] >= 2.5
    data = json.loads((out / "sources.json").read_text())
    assert [d["asset"] for d in data] == ["narration", "music"]  # other entries kept


def test_auto_falls_back_to_generated(tmp_path, monkeypatch):
    def down(refresh=False):
        raise mu.MusicError("not reachable")

    def ov(mood):
        raise mu.MusicError("throttled")
    monkeypatch.setattr(mu, "incompetech_catalog", down)
    monkeypatch.setattr(mu, "openverse_tracks", ov)
    e = mu.pick_and_save("upbeat", 8.0, tmp_path, salt="j", log=lambda *a, **k: None)
    assert e["source"] == "generated"
    assert any("incompetech" in r for r in e["fallback_reasons"])


def test_openverse_refuses_share_alike_and_nc(monkeypatch):
    results = {"results": [
        {"license": "by-sa", "url": "u1", "foreign_landing_url": "p", "creator": "a", "duration": 99000},
        {"license": "by-nc", "url": "u2", "foreign_landing_url": "p", "creator": "a", "duration": 99000},
        {"license": "cc0", "url": "u3", "foreign_landing_url": "p", "creator": "", "duration": 99000},
        {"license": "by", "license_version": "4.0", "url": "u4", "foreign_landing_url": "p",
         "creator": "", "duration": 99000},
        {"license": "cc0", "url": "u5", "foreign_landing_url": "p", "category": "pronunciation",
         "duration": 99000},
    ]}
    monkeypatch.setattr(mu, "http_get", lambda *a, **k: json.dumps(results).encode())
    monkeypatch.setattr(mu, "openverse_token", lambda: None)
    got = mu.openverse_tracks("tense")
    assert [t.url for t in got] == ["u3"]   # BY-SA, NC, uncredited BY and non-music dropped


# --- matching by format, story, tempo ------------------------------------------

def piece(title, feel, collection, bpm, instruments, length="2:30"):
    return {"title": title, "feel": feel, "collection_name": collection, "bpm": str(bpm),
            "instruments": instruments, "length": length}


CATALOG = [
    piece("Full Orchestra", "Action, Aggressive, Dark, Driving, Epic, Intense", "Action", 128,
          "Cellos, French Horns, Trombones, Violins, Percussion, Basses"),
    piece("Synth Drive", "Aggressive, Driving, Intense", "Hard Electronic", 122, "Synths, Percussion"),
    piece("Happy Bounce", "Bright, Bouncy, Uplifting", "Medium Electronic", 120, "Synths, Drums"),
    piece("Slow Synth", "Driving, Intense", "Hard Electronic", 80, "Synths"),
    piece("Tavern Tune", "Bright, Driving", "Rock Medium", 120, "Lute, Recorder, Drums"),
    piece("Sung Hit", "Driving, Intense", "Medium Electronic", 120, "Synths, Vocals"),
    piece("Lounge Waltz", "Driving, Grooving", "Disco and Lounge", 120, "Synths, Bass"),
]


def test_mood_from_format_text():
    assert mu.mood_from_text("energetic, 115-130 BPM, matches the hype") == ("energetic", (115, 130))
    assert mu.mood_from_text("playful-tense, plucky, 100-120 BPM") == ("playful", (100, 120))
    assert mu.mood_from_text("clean, minimal, 95-110 BPM")[0] == "minimal"
    assert mu.mood_from_text(None) == (None, None)


def test_every_library_format_maps_to_a_mood():
    lib = json.loads((mu.REPO / "templates" / "formats.json").read_text())
    entries = lib.get("formats", lib) if isinstance(lib, dict) else lib
    for f in entries:
        mood, bpm = mu.mood_from_text(f["music_mood"])
        assert mood in mu.PROFILES and bpm, f["id"]


def test_energetic_hype_on_a_drop_picks_driving_synths():
    tracks = mu.incompetech_tracks(CATALOG)
    ranked = mu.rank_tracks(tracks, "energetic", 30, "j", set(), set(), (115, 130), tech=True, kind="drop")
    titles = [t.title for t in ranked]
    assert titles[0] == "Synth Drive"
    assert "Full Orchestra" not in titles      # orchestral-only clashes with a modern hype Short
    assert "Happy Bounce" not in titles        # happy on a falling stock
    assert "Tavern Tune" not in titles and "Sung Hit" not in titles and "Lounge Waltz" not in titles
    assert titles.index("Synth Drive") < titles.index("Slow Synth")   # tempo fits


def test_climb_keeps_bright_tracks():
    tracks = mu.incompetech_tracks(CATALOG)
    titles = [t.title for t in mu.rank_tracks(tracks, "upbeat", 30, "j", set(), set(), kind="climb")]
    assert "Happy Bounce" in titles


def test_dramatic_allows_orchestra():
    tracks = mu.incompetech_tracks(CATALOG)
    assert "Full Orchestra" in [t.title for t in mu.rank_tracks(tracks, "dramatic", 30, "j", set(), set())]


def test_job_plan_prefers_format_over_topic_mood(tmp_path, monkeypatch):
    monkeypatch.setattr(mu, "REPO", tmp_path)
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "formats.json").write_text(json.dumps(
        {"formats": [{"id": "F04", "music_mood": "energetic, 115-130 BPM"}]}))
    (tmp_path / "data" / "job-1").mkdir(parents=True)
    (tmp_path / "data" / "job-1" / "topic.json").write_text(json.dumps(
        {"format": "F04", "music_mood": "dramatic", "chart": {"kind": "drop"},
         "headlines": [{"headline": "GTA 6 wins Game of the Year"}]}))
    plan = mu.job_music_plan("job-1")
    assert (plan["mood"], plan["bpm"], plan["kind"], plan["tech"]) == ("energetic", (115, 130), "drop", True)


def test_check_gate(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(mu, "REPO", tmp_path)
    (tmp_path / "output").mkdir(); (tmp_path / "assets" / "j").mkdir(parents=True)
    assert mu.check_job_music("j") == 1                      # nothing rendered
    (tmp_path / "output" / "j.edit.json").write_text(json.dumps({"music": None}))
    (tmp_path / "assets" / "j" / "sources.json").write_text("[]")
    assert mu.check_job_music("j") == 1                      # rendered without music
    (tmp_path / "output" / "j.edit.json").write_text(json.dumps({"music": "assets/j/mu.wav"}))
    (tmp_path / "assets" / "j" / "sources.json").write_text(json.dumps([{"asset": "music", "license": "CC BY 4.0"}]))
    assert mu.check_job_music("j") == 0
