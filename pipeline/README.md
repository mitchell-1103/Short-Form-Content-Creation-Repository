# pipeline/price_chart.py

Renders a 5-second, 1080x1920 animated price chart for one ticker and date range.

```
pip install -r pipeline/requirements.txt   # also needs FFmpeg on PATH
python pipeline/price_chart.py AAPL --start 2025-01-01 --end 2025-06-30
```

- Prices: daily closes from Yahoo Finance via yfinance (no API key). `--end` is inclusive.
- Style: colors, fonts, frame size and safe zone from `templates/brand.json`.
- Fonts: Montserrat and Inter are downloaded from Google Fonts into `assets/fonts/` if missing.
- Safe zone: the first and last frames are measured before encoding; the run fails if any element leaves the safe zone.
- Output: `output/<TICKER>_<start>_<end>.mp4` plus `.prices.csv` with every price used. Both are gitignored.
- Real data only: without `--demo`, prices come only from Yahoo Finance. If the fetch fails for any reason, the tool prints the error, exits with code 1, and writes no video.
- Demo: `--demo` renders made-up sample prices (or a `Date,Close` CSV via `--prices-csv file.csv --source-label "..."`) and shows a red SAMPLE DATA label at the top right of the safe zone on every frame. Default output name ends in `_SAMPLE.mp4`. `--prices-csv` and `--source-label` are refused without `--demo`.

Tests (offline, made-up prices, layout and encoding only): `python -m pytest pipeline/tests`
