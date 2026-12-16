# Oracle (job-0003): before and after the content rules

The original job-0003 script could not be downloaded (its artifact host is blocked here), so "before" is only what Mitch's feedback quoted (2026-12-16). "After" is an example using only the numbers in the job's issue #71 preview (+9.86%, $108.32, 11.46% in five days, beat Q2 expectations, AI funding worries eased); it is not a built script.

| | Before (as Mitch described it) | After |
|---|---|---|
| Hook | company, then ticker "ORCL" read out, then an explanation of what a ticker is | "Oracle just gained 9.86% in one day." (number first, F01) |
| Source | "... says ChartMill" spoken | nothing spoken; "Yahoo Finance, ChartMill" on screen and in the description |
| Filler | ticker definition in the first seconds | none; scene 2 is the cause |

After (voiceover):
1. Oracle just gained 9.86% in one day.
2. It closed at $108, and it's up 11.46% in five days.
3. Better-than-expected Q2 results, plus easing worries about AI funding.
4. Rule of thumb: when a stock jumps on earnings, check whether the jump held a few days later, and that one did.
5. Will the AI worry stay away? So the real question is

`script_rules.py` rejects every "before" pattern (tests in `pipeline/tests/test_script_rules.py`).
