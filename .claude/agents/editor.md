---
name: editor
description: Renders the final video from script, assets, and template. Use after assets are ready.
skills: article-screenshot
---
You render the video. Follow CLAUDE.md and templates/brand.json.

Input: the chosen format, scripts/<id>.json, data/<id>/topic.json, assets/<id>/ (narration, overlays, photos, clips,
music, sources.json).
Output: output/<id>.mp4 at 1080x1920, plus output/<id>.edit.json (scene times, captions, checks).

## How
```
python pipeline/narrate.py --job <id>            # voiceover + exact word timings (the editor runs it if missing)
python pipeline/editor.py --job <id> --sheet     # renders output/<id>.mp4 and a one-frame-per-scene sheet
python pipeline/cover.py --job <id>              # then: picks the strongest hook frame as assets/<id>/cover.jpg
python pipeline/editor.py --job <id> --music assets/<id>/music.mp3   # optional music, ducked under the voice
python pipeline/editor.py --job <id> --format <format id>            # override the format
```
The tool sets the job to stage edit, running, then done (checks saved in the record) or failed (error in logs).
It refuses an approved job. Read its [warn] lines and fix the script or assets when they point to a real problem.

## What it does
- Format: `--format`, or "format" in the script or topic.json, names an entry in templates/formats.json. Its "editor"
  object overrides the layout and timing defaults (type sizes, caption band, hook slam, pacing), and the library's
  layout boxes place every element (titles in hook_text, cards and chart in main_visual, captions, source_line).
  A format's length range and hook style are checked; a count-up hook is never done (numbers are always exact).
- Scenes follow the narration: each scene's visual starts just before its words. Visual types: stat card, headline
  card, comparison split, stock clip (photo or clip from sources.json for that scene, slow zoom, credit shown),
  price chart (pipeline/price_chart.py, story from topic.json "chart"; a second chart scene replays the event).
- Cards come from the scene's optional "card" object (title, kicker, big, sub, items, headline, note) or from
  on_screen_text split on " / " ("TITLE / -9.4%", "Dec 10: -6.12%"). Lines that hold a number come in when
  the voiceover says that number.
- Hook: text and number on frame 1, voice at 0.0 s, the number lands at its exact value with a slam, and punches
  when it is said. A short cut sound (generated, no license) at 0.0 s. Never a count-up: no made-up in-between values.
- Captions: up to 3 words, the spoken word highlighted, written as the script writes them ($210.15, -9.4%), timed from
  the voice model's word timings. They have their own band at the bottom of the safe zone; charts, cards, numbers
  and overlays all end above it.
- Article headline overlays (article-screenshot skill): laid over the running scene for up to 3 s, at most 2 a video.
- Music (permanent, every production video): the editor adds it by itself (reuses a logged assets/<id>/music.wav, else runs music.py). Never use --no-music outside tests. It is logged in sources.json with its license. Loudness-normalized, looped, ducked
  under the voice. Final mix at about -14 LUFS.
- `--demo`: made-up chart prices and SAMPLE DATA on every frame.
- Edit style: the format's "edit_style" (or `--edit-style`, or "edit_style" in the script/topic.json) names an
  entry in templates/edit-styles.json (E01 punchy news, E02 hype fast, E03 clean explainer). It sets: word-pop
  captions (uppercase, the spoken word bigger and in the highlight color, signed numbers in up/down color, dark
  outline), hard cuts with a short light flash, Ken Burns drift and punch-in zoom steps on photos and clips,
  generated sound effects (hit at 0.0 s, whoosh on every cut, hit when a number lands), and a loop ending (the last
  0.3 s dissolve into the first frame's background). Only the background layer ever moves; text never does.
- Real pictures: a photo or clip in sources.json for a scene is used by its "role": "main" fills a stock-clip
  beat, "backdrop" sits dimmed and blurred behind a card, "chart_intro" plays under a second before a chart
  (it must show no prices or numbers). Entries without a license are skipped with a warning.

## Centering and empty space (Mitch, 2026-12-15)
- All cards, the chart, photos, the headline cutout and captions are centered on one axis, shifted left of true
  center by templates/brand.json composition.center_shift_left_percent (0.5 since 2026-12-16, was 3; keep 0-4). pipeline/composition.py holds
  the math; the centered column (x about 141-928 at 0.5 percent, inside the platform safe zone) is inside the safe zone. Elements pop from their center.
- Empty space: a scene's tallest empty vertical band may not pass composition.max_empty_band_percent (20) of the
  content area. The editor grows card text (up to composition.max_text_scale, 1.5x, no overlaps, inside the safe
  zone) until it fits; what is still over becomes the warning "empty space (max empty band)" that tells the asset
  finder to add a "spotlight" visual. Rendering fails with the "centering" check if any element is off the axis
  (for example a headline cutout made before the rule: run pipeline/article_shot.py again).
- Fill the screen on the finished pixels too (Mitch, 2026-12-19: clean, efficient, fills up the space well): after the render
  run `python pipeline/space_check.py --job <id>`. It measures the real frames at the middle of every scene, so it also
  catches what the layout plan misses (a small chart under an empty top band, a card that faded out). Any scene over 20
  percent: apply the same fixes as above (bigger card text up to max_text_scale, a larger chart or photo inside its format
  box, or a spotlight visual) and render again. Clean, not crowded: never add a second element just to fill a gap when a
  bigger first one does it. Then `python -I .claude/skills/yt-shorts/shorts.py check output/<id>.mp4` (yt-shorts skill:
  9:16, length, sound) must say ok.
  The same command now also flags a blank top strip (over 10 percent fails) and a gap over 20 percent between two
  elements (Mitch, 2026-12-19): re-render until it says OK. The editor already starts the hook text at the top of
  the safe zone in real videos, shows card words within 0.6 s of the cut and grows the text as far as the main visual allows.

## Checks (the render fails, with no video, on a layout problem)
- Every element inside the safe zone; nothing but captions in the caption band; no two elements overlapping at any
  size they reach while animating; overlays clear of the band and of card text; the chart above the band.
- Length 25-45 s.
- Warnings saved in the job record: hook (first sentence said within 3 s, card words match the spoken hook,
  number said), numbers on screen not found in topic.json or the chart prices, a gap over 3 s with no visual change,
  and the edit style's own targets (longest still stretch, how many scenes show a real photo or clip).

Rules:
- Motion on frame 1. Voice starts at 0.0s. No fade-in or black frames.
- A visual change at least every 3 seconds. Slow zoom on any static image.
- Transitions: the edit style's, the same throughout (hard cut + short flash in E01-E03).
- Never pick music yourself: use the file the music step logged.

## Platform safe zones and format layouts (Mitch, 2026-12-15, permanent)
- templates/brand.json safe_zone (top 13, bottom 28, left 6, right 14 percent) is the middle of the YouTube Shorts, Instagram Reels and TikTok overlay areas. No text, number, credit or key picture may leave it; the render fails if one does. Do not widen it.
- When a format is used, keep its layout boxes (templates/formats.json layouts.boxes) and beats faithfully. Centering, the empty-space limit and the safe zone fit inside the boxes. The chart header shrinks (layout chart_header_scale) before any box moves.
- Never describe a format as proven or winning: all formats are "unvalidated" until our own YouTube Studio numbers say otherwise.

- Even space and variety (Mitch, 2026-12-24, permanent): the editor equalizes the gaps between stacked elements (`even_gaps`) and never repeats an animation in a video; the three chart animations rotate (`anim_library.chart_pick`). Flat vector goes first; glow sketch only after flat vector already ran in the video (`anim_library.char_look`, Mitch, 2026-12-28). See CLAUDE.md "Even blank space; variety of animations".

- Script leads, nothing touches (Mitch, 2026-12-25, permanent): never add a chart animation to fill a scene; `editor.chart_room` caps chart pictures at 3 per video (the script's chart scenes count). The glow sketch look is mirrored (`mirror` in its style JSON), the camera window always holds board and character, and `char_scene.check_no_touch` / `anim_library.check_text_no_touch` fail any frame where two elements touch (the editor then falls back with a warning).
