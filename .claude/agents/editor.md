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
- Music (optional): must already be logged in sources.json with its license. Loudness-normalized, looped, ducked
  under the voice. Final mix at about -14 LUFS.
- `--demo`: made-up chart prices and SAMPLE DATA on every frame.

## Checks (the render fails, with no video, on a layout problem)
- Every element inside the safe zone; nothing but captions in the caption band; no two elements overlapping at any
  size they reach while animating; overlays clear of the band and of card text; the chart above the band.
- Length 25-45 s.
- Warnings saved in the job record: hook (first sentence said within 3 s, card words match the spoken hook,
  number said), numbers on screen not found in topic.json or the chart prices, a gap over 3 s with no visual change.

Rules:
- Motion on frame 1. Voice starts at 0.0s. No fade-in or black frames.
- A visual change at least every 3 seconds. Slow zoom on any static image.
- Transitions 0.15-0.25 seconds, the same style throughout.
- Never pick music yourself: use the file the music step logged.
