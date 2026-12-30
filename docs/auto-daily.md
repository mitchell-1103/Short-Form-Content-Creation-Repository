# Auto daily (Mitch, 2026-12-30)

One fully automatic video a day. Purple on the dashboard (name `W<n>_Auto`). Nothing to pick, nothing to approve.

| Time (New York / Toronto) | What happens |
|---|---|
| 11:00 AM | an outside starter dispatches `auto-daily.yml` (GitHub's own cron lines are the backup) |
| 11:00-11:10 | `start` reserves the job (only one can exist), `research` ranks stories, `auto-pick` takes the best one no other video has |
| until about 11:45 | `build` writes the script, narration, assets, edit, cover and review (same prompt and gates as the Daily build) |
| right after | `auto-approve` approves it unless the reviewer lists a FAIL, `publish` uploads it with publishAt 12:00 PM |
| 12:00 PM | YouTube makes it public (a late build gets a publishAt a few minutes after it finished, the same day) |

Rules that keep it from colliding with the other workflows
- It never uses one of the 3 Live/Daily workflow slots and never takes the 4 PM Daily time. Publishing goes through the same `shorts-schedule` queue, and no two videos go public within 15 minutes.
- It skips stories another video already took, and a Daily or Live pick of the same story is refused too.
- Only one Auto video at a time (`issuebot.py auto-start`), two attempts a day, start window 11 AM to 3 PM; a timer that arrives late still builds the same day.
- A Claude usage limit pauses it (grey, nothing uploaded); the next attempt or the next day tries again.
- A reviewer FAIL stops it before upload; the dashboard says why. A video with a real fault is never published unseen.
- Mitch still pins the first comment by hand after it is public (the API cannot post comments).

Starting it
- The outside starter (a scheduled task at 11:00 and a backup at 11:20 ET) runs `gh workflow run auto-daily.yml`; the cron lines in the workflow are a third chance.
- The video menu has "Run the Auto video now" (dispatches with `force`, for a test or a missed day).
- To make it independent of Claude as well, use cron-job.org exactly like docs/external-starter.md, with `auto-daily.yml` in the URL and the body `{"ref":"main"}`, at 11:00 America/Toronto.
- Off switch: templates/automation.json `auto_daily.enabled` false.
