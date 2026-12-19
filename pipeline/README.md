# pipeline/price_chart.py

Renders a 1080x1920 animated price chart for any ticker and timeframe. A story (a big drop or climb, a news day, or general stock news) can drive the setup: the timeframe, the camera move, and what gets highlighted.

```
pip install -r pipeline/requirements.txt   # also needs FFmpeg on PATH
python pipeline/price_chart.py AAPL --start 2025-01-01 --end 2025-06-30   # plain chart, 5 s
python pipeline/price_chart.py NVDA --kind climb                             # finds the biggest one-day climb
python pipeline/price_chart.py INTC --event-date 2026-10-30 --kind news \
    --headline "Weak fourth-quarter forecast came with its third-quarter results" \
    --headline-source "tech-insider.org"
python pipeline/price_chart.py --story data/job-0001/topic.json --job job-0001   # same fields from a file, saved to assets/job-0001/
python pipeline/price_chart.py TTWO --event-date 2026-12-14 --kind drop \
    --mark-date 2026-11-19 --mark-label Launch                               # quiet second date, e.g. launch day
```

## Story input

Flags or a JSON file (`--story`). In a file the fields can sit at the top level or under `"chart"`, so they fit inside `data/<id>/topic.json`. Flags override the file. See `pipeline/examples/story.json`.

| Field | Meaning |
|---|---|
| `ticker` | Any Yahoo Finance ticker |
| `kind` | `drop`, `climb`, `news` or `general` |
| `event_date` | The trading day the price reacted. A weekend or holiday moves to the next trading day. Without it, `drop`/`climb`/`news` pick the biggest one-day drop/climb/move in the last 180 days of real closes |
| `event_time` | Optional `HH:MM` New York time of the news, for a timed news hook. At or after 16:00 the market can only react the next trading day, so that day becomes the event day |
| `headline`, `headline_source` | Optional one- or two-line news text from research, shown under the event line. A headline needs a source, which is shown on screen as `News: <source>` |
| `start`, `end` | Optional. Default: 75 days before the event to 10 days after it (or today) |
| `mark_date`, `mark_label` | Optional second date to point out, such as a product launch day, with a short label (at most 16 characters, for example `Launch`). Moves to the next trading day if needed. Must fall inside the timeframe and not on the event day |

What the story changes:

- Timeframe framed around the event day: mostly the run-up, then a short aftermath.
- Focus: the event is always the highlight. After the event day the price continues only as a thin, semi-transparent gray line, with no fill, glow or moving dot, and the header (price, date, change, period) stays on the event day.
- Camera: the chart grows with the line, zooms in on the days around the event as the line reaches it, draws the event day slowly with a pulse, then pulls back part way so the event stays large with some run-up for context. Default length 8 s with an event, 5 s without.
- Highlight: the event day's segment in the highlight color, a dashed marker, the event date on the axis, and a callout such as `Oct 30: ▼ -28.6% in one day` (close vs previous close, from the data). Auto-found events add `Biggest one-day drop in this period` only when it is still true for the timeframe shown.
- Date labels: small labels between the start and end (weekly, monthly, quarterly or yearly, chosen from the visible span). Each sits on a real trading day. The event date and the two ends win any clash; a label that would touch another is hidden.
- Header numbers follow the line and are always exact closes: the price and date of the last fully drawn day, and the change from the first day to that day. Price labels are the exact low, high and their midpoint of what is drawn and in view.
- Second date (`mark_date`): a thin dotted gray line and a small hollow gray ring on the price line, plus a small gray label such as `Launch Nov 19` in the date row under the chart, so the line never covers it. It fades in as the line passes it and has lower priority than the event and end dates: if its label would touch one of those, the label is hidden and the marker stays. The event keeps the highlight color, glow and pulse.
- `.story.json` next to the video records the resolved ticker, timeframe, event day, both closes and the one-day move.

- Prices: daily closes from Yahoo Finance via yfinance (no API key). `--end` is inclusive.
- Unfinished day: if the run happens before the 4 PM ET close, Yahoo's row for today is a live price, so it is dropped (a note is printed). `--keep-today` keeps it and labels it intraday on screen.
- Style: colors, fonts, frame size and safe zone from `templates/brand.json`.
- Fonts: Montserrat and Inter are downloaded from Google Fonts into `assets/fonts/` if missing.
- Safe zone and text: sample frames across the animation are measured before encoding; the run fails if any element leaves the safe zone, any text touches other text, or any text sits inside the chart area.
- Output: with `--job <id>`, `assets/<id>/chart_<TICKER>_<start>_<end>.mp4` (per the job file layout), and the chart is logged in `assets/<id>/sources.json` as a generated asset with its data source. Without `--job`, `output/<TICKER>_<start>_<end>.mp4`. Either way `.prices.csv` (every price used) and `.story.json` sit next to the video. All gitignored.
- Real data only: without `--demo`, prices come only from Yahoo Finance. If the fetch fails for any reason, the tool prints the error, exits with code 1, and writes no video.
- Demo: `--demo` renders made-up sample prices (or a `Date,Close` CSV via `--prices-csv file.csv --source-label "..."`) and shows a red SAMPLE DATA label at the top right of the safe zone on every frame. Default output name ends in `_SAMPLE.mp4`. `--prices-csv` and `--source-label` are refused without `--demo`.

Tests (offline, made-up prices, layout and encoding only): `python -m pytest pipeline/tests`

# pipeline/narrate.py

Turns a script (`scripts/<id>.json`) into a natural-sounding voiceover, with exact word timings for captions.

**Locked voice (Mitch, 2026-12-19):** the default engine is ElevenLabs George (`narrate_elevenlabs.py`: voice JBFqnCBsd6RMkjVDRZzb, 1.08x with ffmpeg atempo (the editor then plays the whole video 5% faster, about 1.13x heard), 0.2 s between lines, word times from ElevenLabs' character timestamps). It needs `ELEVENLABS_API_KEY` (GitHub secret or .env) and stops with that reason if the key is missing. If ElevenLabs fails, that one video falls back to Chatterbox. `--engine chatterbox` or `--engine kokoro` only when Mitch asks. The Kokoro notes below describe the fallback engines.

```
pip install -r pipeline/requirements.txt          # FFmpeg on PATH for the MP3 copy
python pipeline/narrate.py --job job-0001 --download-models   # first run fetches the model (~350 MB)
python pipeline/narrate.py --job job-0001 --voice am_fenrir --speed 1.25
python pipeline/narrate.py pipeline/examples/script.json --out /tmp/narration
```

Writes to `assets/<id>/`:

| File | What |
|---|---|
| `narration.wav` | 24 kHz mono master track, peak about -1 dBFS |
| `narration.mp3` | Same audio for quick listening |
| `narration.json` | Total length, each scene's start/end, every spoken word's start/end, warnings |
| `sources.json` | A `narration` entry is added: model, voice, license |

- **Voice:** [Kokoro-82M](https://github.com/hexgrad/kokoro) v1.0, Apache 2.0 for the model and all voices, so monetized use is allowed and no credit is required. The ONNX runtime wrapper `kokoro-onnx` is MIT; its text-to-phoneme step uses espeak-ng/phonemizer (GPL-3.0 tools; the audio you make is not covered by their license). The narration is a synthetic voice: tick YouTube's "altered or synthetic content" box only if a video makes a real person appear to say something.
- **Model files** are downloaded from the `model-files-v1.1` release on github.com (allowed in the cloud environment), checked against pinned SHA-256 sums, and kept in `models/kokoro/`, which git ignores.
- **Voices:** `am_michael` (default, male, locked by Mitch 2026-12-15; `am_eric` is second best), `am_fenrir`, `am_puck`, and female voices `af_heart` (the top-rated Kokoro voice) and `af_bella`; a wrong name lists them all.
- **Pacing:** each scene is spoken on its own. The hook starts at 0.0 s, there is a 0.3 s beat after it and 0.18 s between other scenes. Inside a line the voice pauses like a person at the script's punctuation: 0.14 s at a comma, semicolon or colon, 0.24 s at a full stop, question or exclamation mark, and 0.38 s at an ellipsis (`...`) or em-dash (`—`). The voice model on its own barely stops at a comma and runs straight through a dash, so `narrate.py` adds the silence after synthesis: it tops up the gap the model left, or cuts one in at the quietest point after the word (never inside it) with a tiny fade, and moves every later word timing along so captions stay exact. `--speed` (default 1.2), `--hook-pause`, `--scene-pause`, `--sentence-pause`, `--clause-pause` and `--beat-pause` tune it. A warning is printed when the total falls outside 25-45 s.
- **Intonation:** the voice model says "Is it over?" and "It's over!" with the same falling pitch as "It's over." (measured 2026-12-15; text tricks like `??` or Kokoro's arrow symbols change nothing). So after synthesis a yes/no question's last word glides up 4 semitones (a why/what/how question 2.5), cancelling the model's drop, and an exclamation is lifted 1.5 semitones, kept from dropping at the end and made 2 dB louder. It uses Praat's PSOLA pitch shifting (via praat-parselmouth), which moves no sound in time, so word timings and length are unchanged. `--question-rise`, `--wh-question-rise`, `--exclaim-lift` and `--exclaim-gain-db` tune it (0 turns each off).
- **Excited delivery:** the hook (first scene), any line with `!`, and any scene marked `"delivery": "excited"` are spoken about 8% faster, with pitch lifted 1 semitone and its movement widened 1.5x (an animated voice moves more), a 2-semitone, 2.5 dB punch on the line's key number ("9.4 percent"), and 1.5 dB more level. `"delivery": "normal"` turns it off for a scene; `--no-excited` turns it off everywhere, and `--excited-speed`, `--excited-lift`, `--excited-range`, `--excited-gain-db`, `--punch-semitones` and `--punch-gain-db` tune it. Each scene's delivery is in `narration.json`. Measured on three hooks: 9% shorter, 1.4 semitones higher, pitch movement 5.0 to 6.7 semitones (SD).
- **Clean sound (2026-12-15):** Mitch heard a robotic effect. Two causes were fixed: the first, hand-written PSOLA placed pitch marks by waveform peak, which jitters on this voice (pitch-bent lines measured 2.9-3.5% jitter; with Praat's PSOLA 1.7-2.7%), and the excited lines' limiter bent the whole line through a tanh curve whenever one peak went over (now only the loud peaks are turned down). A 3 dB presence lift around 4 kHz (`--presence-db`, 0 = off) makes word-first consonants clearer: Kokoro often gives a d after another sound one 25 ms frame ("says day"), so it was easy to miss.
- **Clear line starts:** Kokoro under-articulates the first sound it says, so the first consonant of every line came out half there (Mitch: "half the letter gets cut out"). Each line is now spoken after a full stop, as if mid-speech, and the audio before its first sound is cut away (`clean_start()`). The first 40 ms of each scene went from 22-45 dB below the scene's level to about level with it.
- **Spoken form:** prices are said in whole dollars (`$210.15` is "210 dollars"; cents only under $40, so `$12.05` is "12 dollars and 5 cents"; nearest 10 from $1,000 and nearest 100 from $10,000). The voice reads `$3.5B` as "3.5 billion dollars", `-9.4%` as "minus 9.4 percent" and `Nov 19` as "November 19th". Captions show a price the way it is heard (`$210`), while cards and the chart keep the exact price.
- **Word timings** come from the model itself: the v1.1 export reports how long each phoneme is spoken, and each word is matched to its phonemes. No Whisper pass is needed. With a model that reports no durations, words are spread over their scene by length (`"word_timing": "estimate"`).
- `pipeline/examples/script.json` is a voice sample rebuilt from the 2026-12-14 Take-Two test video. It is not a publishable script.

# pipeline/article_shot.py

Captures a tight screenshot of a news article's headline (kicker, headline, byline and date) and can turn it into a transparent overlay that the editor lays over the running scene, with the source credited on screen. The editor uses it through the article-screenshot skill (`.claude/skills/article-screenshot/SKILL.md`), which holds the usage rules.

```
python pipeline/article_shot.py --job job-0001 --scene 5 --url https://www.cnbc.com/2026/12/11/story.html --overlay
```

- Only approved outlets: the URL's host (and the page it redirects to) must match a domain in `templates/screenshot-sources.json`, or it refuses before opening anything.
- Opens the page in headless Chromium at phone width (3x for sharpness), finds the `<h1>`, checks it matches the article's `og:title`, and captures only that block. Photos inside the block are hidden, because article photos are usually agency images.
- `--overlay` also writes `<name>-overlay.png`: a transparent 1080x1920 layer with only a compact white headline panel at the top of the safe zone, above the middle-third captions, with `Source: <outlet>, <date>` inside it. A solid band of the brand background sits right behind the panel and fades out below it, so text the panel covers (such as a chart header) is hidden instead of cut in half. The rest is clear, so the chart or clip keeps playing underneath.
- Logs the file in `assets/<id>/sources.json` with the URL, outlet, date, headline and the credit line for the video description.
- Never clicks, logs in, closes banners or hides paywalls. If something covers the headline, the headline doesn't match, the site blocks bots, or the cloud proxy blocks the host (the message names the host to allow), it exits with code 2 and no image, and the editor makes a text headline card instead.
- In cloud sessions it uses the preinstalled Chromium at `/opt/pw-browsers/chromium` (or `CHROMIUM_PATH`). Elsewhere run `python -m playwright install chromium` once.

# pipeline/script_length.py

Estimates how long a script takes to speak and rejects it outside 25-45 s. The script writer runs it on every draft.

```
python pipeline/script_length.py --job job-0001     # scripts/<id>.json; exit 0 ok, 1 rejected, 2 unreadable
python pipeline/script_length.py pipeline/examples/script.json --json
python pipeline/loop_check.py --job job-0001      # the last line must run into the hook (script_length runs it too); exit 1 rejected
```

- Reads each scene's voiceover the way `narrate.py` will say it (`$210.15` is "210 dollars and 15 cents"), counts syllables (numbers by how they are spoken), and adds sentence pauses and `narrate.py`'s pauses between scenes.
- Adds `narrate.py`'s pauses at each comma, full stop, ellipsis and dash inside a line. Syllable rate fitted on 2026-12-15 (am_fenrir, speed 1.2, 22 scenes): `pipeline/examples/script.json` narrates in 40.3 s and the estimate is 40.5 s (prices said in whole dollars). `--speed` matches a different `narrate.py --speed`.
- Style check (the spoken-word rules in `.claude/agents/script-writer.md`): brackets, stage directions or markdown in a voiceover line reject the script; more than 15 words with no pause, an uncontracted "it is" or "do not", or more than 2 ellipses/dashes print a `style warning`.
- A rejection says how far over or under it is and roughly how many words to cut or add. It is an estimate: `narrate.py` measures the real audio and warns again.

# pipeline/polite_fetch.py

A shared, polite HTTP GET for asset searches and downloads (Wikimedia Commons, Openverse, Pexels, Pixabay, Unsplash, NASA). No extra packages.

```
from polite_fetch import get_json, get_bytes, FetchError
data = get_json("https://commons.wikimedia.org/w/api.php", params={"action": "query", ...})
```
```
python pipeline/polite_fetch.py "https://api.openverse.org/v1/images/?q=factory&license_type=commercial,modification"
python pipeline/polite_fetch.py URL --out assets/job-0001/photo.jpg
```

- Retries 429, 500, 502, 503, 504 and dropped connections, up to 6 tries. Waits as long as the `Retry-After` header says; otherwise backs off about 1, 2, 4, 8, 16 s with jitter.
- Keeps at least 0.5 s between calls to the same host.
- Gives up with `FetchError` if the server asks for more than 120 s (`--max-wait`), when tries run out, or at once on other 4xx errors (bad key, missing file).
- Sends `WIKIMEDIA_USER_AGENT` from the environment as the User-Agent. Error messages leave out the query string, so keys passed in URLs are never printed.

# pipeline/editor.py

Assembles the finished Short from a job: hook card, chart, cards, photos or clips, article headline overlays, narration, word-timed captions and optional music, into `output/<id>.mp4` (1080x1920, 30 fps, H.264 + AAC).

```
python pipeline/editor.py --job job-0001 --sheet                    # + output/job-0001.frames.png
python pipeline/editor.py --job job-0001 --music assets/job-0001/music.mp3   # optional: music is added by itself if omitted
python pipeline/editor.py --job job-0001 --no-music                 # tests only
python pipeline/editor.py --job job-0001 --format <id>               # a format from templates/formats.json
python pipeline/editor.py --job job-0001 --demo                      # sample prices, SAMPLE DATA label
```

- **Inputs:** `scripts/<id>.json` (scenes: `voiceover`, `on_screen_text`, `visual`, `source`, optional `card`), `assets/<id>/narration.json` and `.wav` (made by narrate.py, run automatically if missing), `data/<id>/topic.json` (`chart` story, `format`, the verified numbers), `assets/<id>/sources.json` (overlays, photos and clips by `scene`; music by `file`).
- **Layout boxes:** with a format, `layouts.boxes` in formats.json places everything: titles in `hook_text`, cards and the chart in `main_visual` (the chart header sits above it), captions in `captions`, sources and credits in `source_line`, SAMPLE DATA in `sample_label`. Chart scenes also use `source_line` for the chart's price and news source line, and draw the chart compact (period beside the change, one source line), so a news chart with a two-line headline keeps its line tall. The render fails if a box leaves the safe zone or the chart's line area is under 320 px. `test_every_library_format_passes_the_editor_checks` runs every format in formats.json through these checks.
- **Edit style:** `templates/edit-styles.json` (E01-E03, named by each format's `edit_style`, or `--edit-style`) sets the editing: word-pop captions, hard cuts with a short flash, Ken Burns and punch-in zooms on photos and clips (background only, text never moves), generated hit/whoosh sounds on cuts and numbers (own work, logged as `editor-sfx`), and a loop ending. Photos and clips in sources.json are used by `role`: `main`, `backdrop` (behind a card, dimmed and blurred) or `chart_intro` (under a second before a chart). Evidence and confidence for each choice are in the file; all styles are unvalidated until our own retention numbers come in.
- **Format:** the chosen format's `editor` settings in `templates/formats.json` override `DEFAULT_LAYOUT` in editor.py (type sizes, caption band, hook slam size, stagger, overlay time, loudness). Unknown keys are ignored; an unknown format falls back to the defaults with a warning.
- **Card fields** (`card`, all optional): `kicker`, `title` (string with ` / ` between lines, or a list; the last line is in the highlight color), `big` (the key number), `sub`, `items` (`label`, `value`, optional `tone` `up`/`down`/`highlight`/`text`, `note`), `headline` (`text`, `source`), `note`. Without `card`, `on_screen_text` is split on ` / `: number-only parts become the big number, `Label: value` parts become items, the rest is the title. Chart scenes show the chart's own numbers; their `on_screen_text` is not drawn.
- **Captions** sit in their own band at the bottom of the safe zone (`captions.band_height_px` in brand.json). Charts are rendered with that band removed from their safe zone, so the line, labels and numbers end above it.
- **Layout check:** before encoding, every element's box at its largest animated size must be inside the safe zone, outside the caption band and clear of every other element and overlay. Any failure stops the run with exit code 1 and no video, and the job is set to failed.
- **Numbers:** the hook number is exact from frame 1 (no count-up). Numbers on cards and in the voiceover are compared with topic.json and the chart's prices; misses are listed as a warning in the job's checks.
- **Audio:** narration, generated sound effects from the edit style (hit at 0.0 s, whooshes on cuts, hits on numbers), and the music if given (must be logged in sources.json with a license; looped). The voice is set to -16 LUFS and the music bed to -28.5 LUFS (+1.5 dB, about 10% louder, Mitch 2026-12-16), ducked about 6 dB more while words are spoken, so the music sits about 24.5 dB under the voice during speech and about 16.5 dB under it in pauses. The master is a fixed +2 dB gain and a peak limiter (about -14 LUFS, true peak under -1 dBTP), not a dynamic loudness filter, which would lift the music in every pause. `voice_lufs` and `music_lufs` can be set per format.
- **Outputs:** `output/<id>.mp4`, `output/<id>.edit.json` (scene times, captions, checks, warnings), and `editor-cards` / `editor-sfx` entries in sources.json. The job record gets stage `edit`, status `done` or `failed`, the video path and the checks.

Tests: `python -m pytest pipeline/tests/test_editor.py` (offline, sample prices, silent narration).

# pipeline/music.py

Picks a free background track by mood and video length, cuts it to fit, and logs its license and credit. The editor mixes it under the voice (ducking happens there, not here).

```
python pipeline/music.py --job job-0001                    # mood from topic.json, length from narration.json
python pipeline/music.py --job job-0001 --mood upbeat       # tense, upbeat, neutral or dramatic
python pipeline/music.py --kind drop --length 32 --out /tmp/music
python pipeline/music.py --job job-0001 --source generated  # skip downloads
```

Then render with `python pipeline/editor.py --job job-0001 --music assets/job-0001/music.wav`; the editor finds the logged entry by that path.

Writes `assets/<id>/music.wav` (44.1 kHz stereo, exactly the video length, peak -1 dBFS) and a `music` entry in `assets/<id>/sources.json` with source, author, license, license URL, credit line, start point in the track, mood and length.

- **Sources, tried in order:** incompetech.com (Kevin MacLeod, ~2,000 tracks, CC BY 4.0, public JSON catalog, no key), then Openverse audio (CC0 and CC BY only; Freesound, Jamendo, Wikimedia Commons), then a generated bed. Rules and banned sources are in `.claude/agents/asset-finder.md`, "Music".
- **Mood comes from the format first:** with `--job`, the format (script, topic.json or the job record, or `--format`) gives its `music_mood` from `templates/formats.json`, for example F04 `energetic, 115-130 BPM`. Without a format, `music_mood` in topic.json, then the chart kind (`drop` tense, `climb` upbeat, `news`/`general` neutral). Moods: tense, upbeat, energetic, driving, curious, playful, neutral, minimal, reflective, dramatic.
- **Matching:** each mood has a profile: the incompetech collections that fit (for example Hard and Medium Electronic for energetic), feel tags that fit and that clash, and a tempo range (the format's BPM range wins). Tracks outside the mood's collections, with folk, period, novelty or sung parts (lute, accordion, banjo, choir, vocals...), mostly orchestral (unless dramatic), or waltzes, rags, holiday, horror or comedy are never picked.
- **The story shades the pick:** an energetic or upbeat format on a falling stock drops happy, bouncy tracks and favors dark, driving ones; a rising stock drops dark, uneasy ones. Gaming, AI, chip and crypto stories lean to synth tracks.
- **Length:** a track must be at least the video length plus 8 s. The cut starts where the track is already at full energy, so music plays from 0.0 s with no fade-in, and fades out over the last 0.6 s.
- **Variety:** ties between equally good tracks are broken per job id, and tracks used by other recent jobs are ranked last.
- **Blocklist:** `templates/music-blocklist.json` lists tracks never to use (for example one that got a Content ID claim).
- **Generated bed:** pad chords, bass and light drums made from code, one style per mood. Our own work: no license, no credit, no Content ID claim. Used when every download source fails, with the reasons printed.
- **Network:** incompetech needs `incompetech.com` allowed. Openverse needs `api.openverse.org` plus the hosts the files live on (`freesound.org`, `cdn.freesound.org`, `www.jamendo.com`, `prod-1.storage.jamendo.com`, `upload.wikimedia.org`). Downloads are cached in `models/music-cache/` (gitignored). Wikimedia and Openverse rate-limit shared cloud IPs; the tool backs off and retries, then moves on.

Tests (offline): `python -m pytest pipeline/tests/test_music.py`

# pipeline/formats.py

Checks the Shorts format library in `templates/formats.json` (F01-shock-number ... F07-one-word-explainer) and
checks a script against its format. See `.claude/skills/format-library/SKILL.md`.

```
python pipeline/formats.py list
python pipeline/formats.py show F03
python pipeline/formats.py check                          # lengths, 3 s visual rule, layout boxes inside the safe zone and not overlapping
python pipeline/formats.py script scripts/job-0002.json   # scene per beat, visual types, word budgets, length
```
Tests: `python -m pytest pipeline/tests/test_formats.py` (no extra packages).

## Captions: libass and the Whisper check

`editor.py` burns the word-pop captions in with FFmpeg's libass (`pipeline/ass_captions.py`) by default: same words, timing, colors and caption band as before, with a smoother outline, soft shadow and eased pop. `--captions pil` draws them with the editor's own sprites instead (also the automatic fallback if FFmpeg has no libass). The layout checks are unchanged.

`python pipeline/caption_check.py --job <id>` listens to narration.wav with faster-whisper (MIT, model tiny.en from huggingface.co) and reports caption words that are off by more than 0.35 s or not heard. Advisory: it writes output/<id>.captioncheck.json and never blocks a render.


# pipeline/script_rules.py

Mitch's 2026-12-16 content rules, run by `script_length.py` on every draft (so a rejected script stops the job) and by the reviewer:

```
python pipeline/script_rules.py --job job-0003    # exit 1 on any ERROR
```

Errors: a source said aloud ("says ChartMill", "according to Yahoo", any known outlet or data provider), the ticker read or spelled out (from `data/<id>/topic.json`), a definition of basics (ticker, stock, share, "for those who don't know"), a filler opener in the hook ("Hey", "So", "Look", "Did you know", "Today"). Warning: a hook with no number, question or contrast. A short gloss of a real jargon term is still allowed.
