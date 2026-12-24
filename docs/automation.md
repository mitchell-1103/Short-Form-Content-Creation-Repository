# Daily run in GitHub Actions (hands-off, free)

`.github/workflows/daily-shorts.yml` runs the whole pipeline in the cloud. Your PC can be off. You do two
things a day from the GitHub app on your phone: pick the story and approve the video.

| When | What happens | You |
|---|---|---|
| 7:00 AM New York (12:00 UTC, 8:00 AM in summer) | The researcher finds and scores 10 candidates and opens an issue "job-0007 · Pick today's story" | Reply `pick 3` (GitHub drops most timer runs, so there are eight cron chances 12:03-13:48 UTC; the first that arrives starts the day and the rest skip. The "7 AM Daily Shorts starter" scheduled task is a second layer; docs/external-starter.md adds a free exact-time cron-job.org call that needs no Claude) |
| After your pick | Script, assets, narration (locked voice), edit, cover and review run. The video is uploaded to YouTube as **private** with no publish time, and the issue gets the link, title, description and reviewer checks | Watch it in YouTube Studio, reply `approve` or `reject` |
| After `approve` | The same video gets its publish time: the next free slot in `templates/schedule.json` (4:00 PM New York). The issue says when and closes | Nothing |

- Only replies from your GitHub account with owner rights count (the repo variable `APPROVER_LOGIN`, default the repo owner). Anyone else's comments are ignored.
- `reject`: nothing is published; the private preview stays private (delete it in YouTube Studio if you like).
- A failed build: the issue says what failed; reply `retry`. A failed upload: reply `approve` again.
- Run research now instead of waiting: Actions tab > Daily Shorts > Run workflow.
- Job records, topics and scripts are kept on the `pipeline-state` branch (never merge it). The MP4 is kept 14 days as a run artifact. Your PC's dashboard can show the same jobs: `git fetch origin pipeline-state` and copy them in, or just use the issues.
- Approval-confidence rule: `pipeline/issuebot.py` counts how often you take the recommended pick and approve in a row (`data/automation-streaks.json`). `templates/automation.json` has auto-pick and auto-approve switches, both off; nothing reads them as on until you decide.

## Setup (once, about 30 minutes)

Never paste a secret into a chat. The workflow prints only whether each secret is set.

1. **YouTube API**: follow "YouTube upload setup" in [dashboard/README.md](../dashboard/README.md) on your PC, including setting the app to **In production** (a Testing app's sign-in ends after 7 days, which would stop the daily run). You end up with `client_secret.json` and `token-youtube.json`.
2. **Verify the channel** with a phone number at <https://www.youtube.com/verify>, so custom covers work.
3. **Request the YouTube API audit** (free): <https://support.google.com/youtube/contact/yt_api_form>. Google may keep API uploads private until it approves it. Scheduling itself works (Studio showed the NVIDIA video as Scheduled on 2026-12-16), but watch that the first scheduled video really goes public; if one doesn't, switch it in YouTube Studio meanwhile.
4. **Claude token**: on your PC, with Claude Code installed and signed in to your Claude plan, run `claude setup-token`. The runs then use your plan, not a paid API key, and count against its usage limits.
5. **GitHub secrets**: the repo > Settings > Secrets and variables > Actions > New repository secret:

| Secret | Value |
|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | the token from step 4 |
| `YOUTUBE_CLIENT_SECRET_JSON` | the whole content of `client_secret.json` |
| `YOUTUBE_TOKEN_JSON` | the whole content of `token-youtube.json` |
| `FINNHUB_KEY`, `UNSPLASH_ACCESS_KEY`, `PIXABAY_KEY`, `WIKIMEDIA_USER_AGENT` | from your `.env` |
| `PEXELS_KEY` (optional) | from your `.env` |

6. **Notifications**: in the GitHub app, watch the repo (at least Issues) so the pick and review messages reach your phone.
7. Test it once: Actions > Daily Shorts > Run workflow.

## Cost

Free on a private repo while it stays inside GitHub Free's 2,000 Actions minutes a month (2-CPU Linux runners).
Estimate per video: 3 to 5 minutes of setup, 15 to 25 minutes of Claude agent work, 2 to 4 minutes of narration
and render, up to 10 minutes waiting for YouTube to process before the cover. About 600 to 900 minutes a month;
check Settings > Billing after the first week. The YouTube API's free quota allows about 6 uploads a day; we use one.

## Which YouTube channel (guard)
`templates/youtube-channel.json` names the one channel uploads may go to (`@stocksimple-n7h`). Before any upload, schedule or cover, `publish.py` asks YouTube which channel the saved sign-in belongs to and refuses on a mismatch, naming both. Check it with `python pipeline/publish.py --whoami`. On Windows, double-click `tools/sign-in-youtube.bat` to sign in again and check the channel in one go. `--preview JOB --again` uploads a new preview when the first went to the wrong place.

## Packaging (title, description, hashtags, first comment)

The script-writer writes a `packaging` block for every script (rules, evidence labels and banned wording:
`templates/publish-rules.json`). `publish.py --check <id>` enforces what can be checked; the preview issue shows the
first comment to pin (the pipeline cannot post comments). Each upload saves its pattern in `outputs.packaging`, and
`python pipeline/packaging_loop.py report` compares patterns against the numbers Mitch adds to
`templates/formats.json` `performance.videos`. It says "not enough data" until a group has 5 videos.

## Several videos at once (multi-workflow, 2026-12-17)

- Up to `max_active_workflows` (3) videos can be on their way at once (steps 1 to 5). A scheduled or public video doesn't count.
- **New workflow:** run Daily Shorts with `new_workflow` set (the dashboard's "Create new workflow"). It is the whole process, like the daily one: it reserves the next job (research/running) with its OWN story list (`data/research/<date>/<job>.json`, so the day's list is never overwritten), runs its own research (skipping stories other videos are making), opens its own pick issue, then pick, build, preview and approve as usual. Research no longer queues: the daily one has its own group, each new video's research its own (`shorts-research-<run id>`), so none waits behind or pushes out another.
- **Notifications:** the dashboard shows a 🔔 banner, a bell in the Video menu and a count in the tab title when ANOTHER video waits for you (a story to choose, or a preview to approve). Each is confirmed against that video's issue replies, so a reply you already sent never shows as an alert. Phone push, free: the GitHub mobile app notifies you of new issues and bot comments if you Watch the repo.
- **Upload budget:** `daily_upload_budget` (6) uploads per 24 hours for all videos together, previews and rebuilds included, plus the other videos still building (each will upload soon) (YouTube API quota 10,000 units, an upload costs 1,600). A pick, `retry` or `restart topic` that would go over is refused with the time the next upload frees up. `approve` only sets publishAt, so it is never refused for this.
- Each video has its own issue, its own run names and its own queue (`shorts-job-<id>`), so `cancel` on one never stops or changes another, and `tools/state.sh` saves only the files a run changed.
- Posting stays 1 video a day: an extra approved video gets the next free daily slot (`templates/schedule.json`).
