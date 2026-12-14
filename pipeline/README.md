# pipeline/price_chart.py

Renders a 1080x1920 animated price chart for any ticker and timeframe. A story (a big drop or climb, a news day, or general stock news) can drive the setup: the timeframe, the camera move, and what gets highlighted.

```
pip install -r pipeline/requirements.txt   # also needs FFmpeg on PATH
python pipeline/price_chart.py AAPL --start 2025-01-01 --end 2025-06-30   # plain chart, 5 s
python pipeline/price_chart.py NVDA --kind climb                             # finds the biggest one-day climb
python pipeline/price_chart.py INTC --event-date 2026-10-30 --kind news \
    --headline "Weak fourth-quarter forecast came with its third-quarter results" \
    --headline-source "tech-insider.org"
python pipeline/price_chart.py --story data/job-0001/topic.json             # same fields from a file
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

What the story changes:

- Timeframe framed around the event day: mostly the run-up, then a short aftermath.
- Focus: the event is always the highlight. After the event day the price continues only as a thin, semi-transparent gray line, with no fill, glow or moving dot, and the header (price, date, change, period) stays on the event day.
- Camera: the chart grows with the line, zooms in on the days around the event as the line reaches it, draws the event day slowly with a pulse, then pulls back part way so the event stays large with some run-up for context. Default length 8 s with an event, 5 s without.
- Highlight: the event day's segment in the highlight color, a dashed marker, the event date on the axis, and a callout such as `Oct 30: ▼ -28.6% in one day` (close vs previous close, from the data). Auto-found events add `Biggest one-day drop in this period` only when it is still true for the timeframe shown.
- Date labels: small labels between the start and end (weekly, monthly, quarterly or yearly, chosen from the visible span). Each sits on a real trading day. The event date and the two ends win any clash; a label that would touch another is hidden.
- Header numbers follow the line and are always exact closes: the price and date of the last fully drawn day, and the change from the first day to that day. Price labels are the exact low, high and their midpoint of what is drawn and in view.
- `.story.json` next to the video records the resolved ticker, timeframe, event day, both closes and the one-day move.

- Prices: daily closes from Yahoo Finance via yfinance (no API key). `--end` is inclusive.
- Unfinished day: if the run happens before the 4 PM ET close, Yahoo's row for today is a live price, so it is dropped (a note is printed). `--keep-today` keeps it and labels it intraday on screen.
- Style: colors, fonts, frame size and safe zone from `templates/brand.json`.
- Fonts: Montserrat and Inter are downloaded from Google Fonts into `assets/fonts/` if missing.
- Safe zone and text: sample frames across the animation are measured before encoding; the run fails if any element leaves the safe zone, any text touches other text, or any text sits inside the chart area.
- Output: `output/<TICKER>_<start>_<end>.mp4` plus `.prices.csv` with every price used and `.story.json`. All gitignored.
- Real data only: without `--demo`, prices come only from Yahoo Finance. If the fetch fails for any reason, the tool prints the error, exits with code 1, and writes no video.
- Demo: `--demo` renders made-up sample prices (or a `Date,Close` CSV via `--prices-csv file.csv --source-label "..."`) and shows a red SAMPLE DATA label at the top right of the safe zone on every frame. Default output name ends in `_SAMPLE.mp4`. `--prices-csv` and `--source-label` are refused without `--demo`.

Tests (offline, made-up prices, layout and encoding only): `python -m pytest pipeline/tests`
