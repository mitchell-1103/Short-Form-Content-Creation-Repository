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
