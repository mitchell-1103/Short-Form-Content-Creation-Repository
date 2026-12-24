# Daily start that does not depend on GitHub's timer or on Claude (2026-12-24)

Why: GitHub's own cron arrived 7 to 9 hours late (or not at all) on Dec 19-23, and the "7 AM Daily Shorts starter" is a Claude
session, so it stops when Claude's weekly limit is hit. A free outside timer (cron-job.org) can call GitHub's "run this
workflow" API at an exact time, with no Claude involved. The workflow's guard job already makes any later start skip itself
(a pick issue or a running run exists for today), so two starters never double-start a day.

Note: research and the build themselves still use Claude (`claude -p`). If the weekly limit is used up, the day pauses
cleanly ("Claude usage limit reached"; reply `retry` after the reset). A reliable starter only fixes the late/missing start.

## One-time setup (about 5 minutes, on your phone or PC)

1. GitHub > Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token.
   Name: `daily-starter`. Expiration: 1 year. Repository access: Only select repositories > this repo.
   Permissions > Repository permissions > Actions: Read and write. Nothing else. Copy the token (starts `github_pat_`).
2. cron-job.org (free) > Create cronjob.
   - URL: `https://api.github.com/repos/mitchell-1103/Short-Form-Content-Creation-Repository/actions/workflows/daily-shorts.yml/dispatches`
   - Schedule: every day at 07:03, time zone America/Toronto (a second job at 07:33 is a harmless backup).
   - Advanced > Request method: POST. Request body: `{"ref":"main"}`
   - Headers: `Authorization: Bearer <your github_pat_ token>`, `Accept: application/vnd.github+json`,
     `X-GitHub-Api-Version: 2022-11-28`, `Content-Type: application/json`.
   - Save, then press "Test run". GitHub answers 204 and a "Daily Shorts" run appears (event: workflow_dispatch).
3. Keep the token only in cron-job.org. Never paste it in chat or commit it.

## Checks
- Success is HTTP 204. 401/403 = token wrong or missing Actions permission; 404 = wrong URL.
- The status page's timer light counts any start of the day (cron, dispatch or the starter task).
