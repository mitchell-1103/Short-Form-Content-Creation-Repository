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

Turns a script (`scripts/<id>.json`) into a natural-sounding voiceover, with exact word timings for captions. Free, runs on CPU, no API key.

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
- **Voices:** `am_fenrir` (default, male), `am_michael`, `am_puck`, and female voices `af_heart` (the top-rated Kokoro voice) and `af_bella`; a wrong name lists them all.
- **Pacing:** each scene is spoken on its own. The hook starts at 0.0 s, there is a 0.3 s beat after it, 0.18 s between other scenes, and short pauses at full stops and commas. `--speed` (default 1.2), `--hook-pause`, `--scene-pause`, `--sentence-pause` and `--clause-pause` tune it. A warning is printed when the total falls outside 25-45 s.
- **Spoken form:** the voice reads `$210.15` as "210 dollars and 15 cents", `$3.5B` as "3.5 billion dollars", `-9.4%` as "minus 9.4 percent" and `Nov 19` as "November 19th". Captions use these spoken words, so they always match what is heard.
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
```

- Reads each scene's voiceover the way `narrate.py` will say it (`$210.15` is "210 dollars and 15 cents"), counts syllables (numbers by how they are spoken), and adds sentence pauses and `narrate.py`'s pauses between scenes.
- Fitted to the 2026-12-14 Take-Two narration: am_fenrir at speed 1.2 read `pipeline/examples/script.json` in 44.8 s; the estimate is 45.0 s. `--speed` matches a different `narrate.py --speed`.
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
