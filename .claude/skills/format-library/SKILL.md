---
name: format-library
description: Pick a Shorts format from templates/formats.json for a story, follow its beats and layout, and add or update formats only from verifiable evidence. Used by the researcher, script writer, editor and reviewer.
---
# Format library

`templates/formats.json` holds the channel's numbered Shorts formats (F01-shock-number, F02-why-did-it-move, ...).
Each format has: when to use it, length (target/min/max inside 25-45 s), a hook spec for the first 3 seconds,
beat-by-beat timings with the visual type and layout for each beat, voice and on-screen templates, word budgets,
music mood, evidence and confidence. `layouts` gives fixed pixel boxes (hook text, main visual, captions,
source line) that sit inside the safe zone and never overlap.

Quick commands:
```
python pipeline/formats.py list            # ids, hook types, lengths, confidence
python pipeline/formats.py show F03        # full definition of one format (read this, not the 59 KB file)
python pipeline/formats.py check           # validate the library (run after any edit)
python pipeline/formats.py script scripts/<id>.json   # check a script against its format
```

## Picking a format (researcher)
1. For each candidate, choose the format whose `use_when` fits best and whose `avoid_when` does not apply.
2. Do not pick the same `hook_type` as the channel's previous video (look at the latest topic.json's "format").
3. Prefer higher `confidence`, and once formats have `performance` data, the better `viewed_pct` and
   `avg_pct_viewed`, when two formats fit equally well. Fit to the story always wins over confidence.
4. Record `format_id` in candidates.json and `"format"` in topic.json and the script (full id, for example "F03-good-news-bad-stock") and a one-line `format_reason`.

## Fit check and proposals
`python pipeline/formats.py fit <candidates.json> [--write]` picks a format per candidate and checks it fits the
25-45 s window and the story's data (chart, headlines, sourced numbers, comparison pair). New format ideas go into
`templates/format-proposals.json` (status "proposed"), never straight into formats.json; Mitch approves with
`python pipeline/formats.py approve F08` (or `reject`). Proposals cannot claim more than medium confidence.

## Adding or changing a format
- Only from evidence you can cite: YouTube's own statements, a public breakdown, or the channel's own YouTube
  Studio numbers. Add each source to `sources` with a `quality` note. Never invent view counts or say a format
  "wins" without numbers; new formats start with `status: "unvalidated"`.
- Copy structure and style only, never another creator's wording, branding, footage or music.
- Keep lengths inside CLAUDE.md's 25-45 s. If evidence points outside that range, add a `flag_for_mitch` note
  and tell Mitch; do not change the rule.
- Number new formats F08, F09, ... in order and run `python pipeline/formats.py check` until it prints OK.

## Proving formats
After a video is published, add an entry to its format's `performance.videos` from YouTube Studio
(job id, viewed vs swiped away %, average % viewed, average view duration, 7-day views). With 5 or more videos
per format, compare them and set `status` to "proven" or "weak" from those numbers only.
