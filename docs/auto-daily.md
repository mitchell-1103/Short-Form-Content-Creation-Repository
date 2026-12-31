# Auto daily (Mitch, 2026-12-30)

One fully automatic video a day. Purple on the dashboard (name `W<n>_Auto`). Nothing to pick, nothing to approve.

| Time (New York / Toronto) | What happens |
|---|---|
| 4:30 PM AM | an outside starter dispatches `auto-daily.yml` (GitHub's own cron lines are the backup) |
| 4:30 PM-10:10 | `start` reserves the job (only one can exist), `research` ranks stories, `auto-pick` takes the best one no other video has |
| until about 11:10 | `build` writes the script, narration, assets, edit, cover and review (same prompt and gates as the Daily build) |
| right after | `auto-approve` approves it unless the reviewer lists a FAIL, `publish` uploads it with publishAt 9:00 PM |
| 9:00 PM | YouTube makes it public (a late build gets a publishAt a few minutes after it finished, the same day) |

Rules that keep it from colliding with the other workflows
- It never uses one of the 3 Live/Daily workflow slots and never takes the 4 PM Daily time. Publishing goes through the same `shorts-schedule` queue, and no two videos go public within 15 minutes.
- It skips stories another video already took, and a Daily or Live pick of the same story is refused too.
- Only one Auto video at a time (`issuebot.py auto-start`), two attempts a day; it builds on the publish day itself: from 4:30 PM to 7:30 PM New York time (after the 4 PM market close) (the hourly timer is the retry), aiming at that day's 9 PM.
- A Claude usage limit pauses it (grey, nothing uploaded); the next attempt or the next day tries again.
- A reviewer FAIL stops it before upload; the dashboard says why. A video with a real fault is never published unseen.
- There is no pinned-comment step. Once the video is live the workflow is finished, and tomorrow's starts at 4:30 PM. A scheduled video is checked for freshness around 8:35 PM (`issuebot.py auto-fresh`, run first by every start): a 3%+ move in its stock or 44 h of age takes it back for a rebuild.

Starting it
- Outside starters (scheduled tasks at 4:32 PM, a 4:52 PM backup, a 6:05 PM retry and an 8:35 PM freshness check) run `gh workflow run auto-daily.yml`; the cron lines in the workflow are a third chance.
- The video menu has "Run the Auto video now" (dispatches with `force`, for a test or a missed day).
- To make it independent of Claude as well, use cron-job.org exactly like docs/external-starter.md, with `auto-daily.yml` in the URL and the body `{"ref":"main"}`, at 4:30 PM America/Toronto.
- Off switch: templates/automation.json `auto_daily.enabled` false.
