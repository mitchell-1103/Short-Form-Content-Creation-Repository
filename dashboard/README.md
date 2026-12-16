# Dashboard

A local page for the two decisions that are yours: which story to make, and whether a finished video goes out.

```
python dashboard/server.py              # open http://127.0.0.1:8765
python dashboard/server.py --no-auto-publish   # Approve only sets the status
```

Runs on your own computer only (127.0.0.1), with the Python standard library. Nothing is hosted.

## What it shows

- **Jobs**: every `jobs/<id>.json`, newest first, with a stage bar and a label saying what it needs.
- **A job**: plays `output/<id>.mp4`, shows the title, description and hashtags from `scripts/<id>.json`, the reviewer's checks and the log.
- **Candidates**: `data/research/<date>/candidates.json` (pick the day in the dropdown), with each score breakdown, cause (confirmed or not), sources and risks. Rejected candidates are listed last and can't be picked. Made-up sample files can't be picked either.

## Buttons and the status rules (CLAUDE.md)

| You click | When | The job becomes |
|---|---|---|
| Pick this story | research / awaiting | research done, then script / queued. Writes `data/<id>/topic.json` from the candidate if it isn't there. If no job is waiting for a pick, it creates the next job id. |
| Approve | review / awaiting | approved, then the upload starts |
| Reject | review / awaiting, or a failed upload | rejected |
| Approve again | publish / failed (an upload failure) | approved, then the upload is retried |

- A failed upload and a failure at an earlier stage look different: a failed upload says "Upload failed: Approve again to retry"; an earlier failure says "Failed at <stage>" and has no Approve button, because the pipeline has to rerun that stage.
- Only this page can change a job: the server refuses changes from any other web page or site.
- After Approve, the dashboard runs `pipeline/publish.py --job <id>`. If YouTube isn't set up yet, the job ends publish / failed with "not signed in"; finish the setup below and click Approve again.

## YouTube upload setup (once, about 10 minutes)

You do this yourself; never paste these files or their contents into a chat.

1. Go to [Google Cloud Console](https://console.cloud.google.com/) signed in with the Google account that owns the channel, and create a project (any name, for example "Shorts uploader").
2. **APIs & Services > Library**: search "YouTube Data API v3" and click **Enable**.
3. **Google Auth Platform** (called "OAuth consent screen" in older menus) > **Get started**: app name, your email, audience **External**, then finish.
4. **Audience**: under Test users, add your own Google account.
5. **Clients > Create client**: type **Desktop app**. Download the JSON and save it in the repo folder as `client_secret.json` (gitignored).
6. Install and sign in:
   ```
   pip install -r pipeline/requirements-publish.txt
   python pipeline/publish.py --auth
   ```
   A browser tab opens. Pick the account and, if asked, the channel. Google may warn that the app isn't verified: it's your own app, so continue. This saves `token-youtube.json` (gitignored).
7. Check without uploading: `python pipeline/publish.py --job <id> --dry-run` (works only on an approved job).

Good to know:

- **Weekly sign-in while in Testing.** Google ends a Testing app's sign-in after 7 days, so uploads then fail with "sign-in expired". Run `--auth` again, or set the app to **In production** on the Audience page (still only usable by you; it just stops the 7-day limit).
- **Scheduled publishing works.** The video goes up private with a `publishAt` time and YouTube flips it public then (confirmed in Studio on 2026-12-16: the NVIDIA video showed Scheduled). Google may still lock an unaudited API project to private, so check that the first scheduled video really goes public; if one doesn't, switch it in Studio and request YouTube's free API compliance audit (support.google.com/youtube/contact/yt_api_form). Note: the API's `videos.list` can leave `publishAt` out even when Studio shows Scheduled, so the page never treats a missing value as proof.
- **Two permissions.** The sign-in asks to upload videos and to manage your YouTube videos. The second is used to wait for processing, set the cover, and give an approved private preview its publish time; nothing else.
- **Daily run in the cloud.** To run research, build and publishing with your PC off, see [docs/automation.md](../docs/automation.md).
- Settings in `.env` (see `.env.example`): `YOUTUBE_PRIVACY` (private by default), `YOUTUBE_CATEGORY_ID`, and the two file paths.

## What gets uploaded

- Title: the script's `title`, checked against `templates/publish-rules.json`. Hard errors stop the upload (over 100 characters, a number in the title that isn't in the script, a SAMPLE script); softer rules (about 60 characters, 3 to 5 hashtags, no hashtags or all caps in the title) are warnings in the job log. Check any job with `python pipeline/publish.py --check <id>`.
- Description: the script's `description`, the hashtags (`#shorts` added if missing, trimmed to 5), a Sources list from the scenes, "This is information, not financial advice." if the description doesn't already say it, then a Credits list: every `credit_line` from `assets/<id>/sources.json` whose `credit_required` is true, with its license URL (or source URL when there is no license URL).
- Tags: the hashtags without `#`. Not made for kids. Privacy from `YOUTUBE_PRIVACY`.
- Publish time: with scheduling on (`templates/schedule.json`, on by default), the video goes up private with a `publishAt` time, the next free daily slot at least 45 minutes away (default 4:00 PM New York time), and YouTube makes it public then. **Pick another time when you approve:** the Approve button has a time field (New York time), or reply `approve 6pm` / `approve 18:00` on the issue. If that time already passed today it uses tomorrow. Change the default for every video in `templates/schedule.json` (`slots`). Change a scheduled video's time later in YouTube Studio; the page follows it. `YOUTUBE_SCHEDULE=off` in `.env` uploads plain private videos instead.
- Cover: `assets/<id>/cover.jpg`, the strongest hook frame picked by `pipeline/cover.py`, sent once YouTube has processed the video. Custom covers need a verified channel ([youtube.com/verify](https://www.youtube.com/verify)); if it fails the upload still counts, and `python pipeline/publish.py --set-cover <id>` retries.
- On success the job gets `outputs.youtube_video_id`, `youtube_url`, `youtube_privacy` and `youtube_publish_at`, and becomes publish / done.

Tests (offline, no Google account needed): `python -m pytest dashboard/tests pipeline/tests/test_publish.py pipeline/tests/test_cover.py`

## Status lights page (phone-friendly, hosted free on GitHub Pages)

`dashboard/status/index.html`, rebuilt every 10 minutes by `.github/workflows/status.yml` with `pipeline/status_check.py`. Read-only; approving stays on the GitHub issue.

One-time setup: repo **Settings > Pages > Source: GitHub Actions**, then run the "Status lights" workflow once. The page is at `https://mitchell-1103.github.io/Short-Form-Content-Creation-Repository/`. It is public, so it shows only job ids, topics, states and public links, never keys or tokens.

Lights (each says when it asked and whom): daily timer fired, latest run result and who started it (timer / your reply / by hand), YouTube sign-in and channel guard, per video: on the channel (within 10 min of upload), right visibility (private until its publish time, public after), and YouTube's public page agreeing with the API. A check that could not ask is grey, never green.

Last workflow run (2026-12-16): a run where every job was skipped (a comment that is not a workflow command, such as one on a pull request, which GitHub reports as an issue reply) or that was cancelled is never a failure; the light looks at the newest run that really did something. A real failure names the step that broke and gives one exact action (usually: reply `retry` on the job's issue, or tap Start research now). Every non-green tile must say what is wrong and one short fix.

Live vs stale: the page tags every light LIVE (your browser asked just now: GitHub runs, YouTube's public page) or SNAPSHOT (server job, with its time). A snapshot older than 45 minutes turns every light grey with a STALE banner.

Never stale while you look (2026-12-16): GitHub's timer is often late or dropped (only 1 of ~38 expected timer runs fired on Dec 16 before 15:00 UTC). So with buttons on, the page itself starts a Status lights run (needs the token permission Actions: Read and write) when its snapshot is over 12 min old (at most once per 8 min, shared across tabs), and right after every Approve, Pick, Reject, Retry, Cancel, Restart and Start research (plus once more ~100 s later). It then watches for the new snapshot and refreshes the lights by itself. Server side: timer at odd minutes, a run when a Daily Shorts run starts and ends, and one automatic retry if the deploy fails. Only a new page version (push) pauses the buttons, a plain data refresh never does.

### Every check, how it is verified, how sure it is

Red needs **direct** evidence (the source itself). Indirect and estimate checks are capped at amber, so a weak check cannot raise a false alarm.

| Tile | How it is verified | Confidence |
|---|---|---|
| 7 AM auto-run | GitHub run list: a `schedule` run started after 12:00 UTC (60 min grace) | direct |
| Pick issue | GitHub issue list: a `shorts-job` issue opened today; red only if the cron run passed but opened none | direct |
| Last workflow run | GitHub run list: result, who started it, the failed step name | direct |
| Status job | Age of the snapshot against the clock | direct |
| YouTube sign-in | YouTube `channels.list(mine)`: token refreshes, handle is the guarded channel, quota errors named | direct |
| jobN on channel | YouTube `videos.list`: video exists, on the right channel, upload processed, 10 min window | direct |
| jobN privacy vs publishAt | YouTube `videos.list` status against the saved publishAt (private before, public after + 15 min grace) | direct |
| jobN public page | YouTube oEmbed (unofficial endpoint) agrees with the API | indirect |
| jobN stage | The job record on pipeline-state (failed, stuck over 90 min, no preview, no publishAt, cover not set) | indirect |
| jobN review checks | The reviewer's checks saved in the job record (includes the Whisper caption check if the reviewer ran it) | indirect |

Not checkable: YouTube API quota (no API exposes it; a quota error shows on the sign-in tile), and whether the tool install in the build passed (the failed step name shows on Last workflow run).

Tile colours: green OK, red broken (direct evidence only, always with a Fix and how long the page takes to update), orange needs a look, yellow can't reach the source (with an action), pink guess (probably fine, cannot be verified). A skipped 7 AM auto-run that you covered by hand is orange "SKIPPED", not red.

### Pick, approve, reject and retry from the status page

Turn on the buttons once per browser: tap "Buttons: off", make a GitHub fine-grained token (this repo only, Issues: Read and write, 90 days), paste it. It is saved only in that browser's localStorage, never in the repo or the page. The page checks that the token belongs to mitchell-1103 before saving it.

Each button asks to confirm, then posts the same reply you would type on the job's issue (`pick N`, `approve`, `reject`, `retry`, `cancel`) as you. **Restart workflow** has two options (`restart all`: cancel this job and run research again; `restart topic`: same story, build again). Both stop a running build first, keep any uploaded video private with its publishAt cleared, and never touch a public one. **Cancel workflow** and Restart ask you to confirm in plain words first. A `cancel` reply starts `.github/workflows/cancel-workflow.yml`: it stops any running Daily Shorts build, marks the job rejected with `outputs.cancelled_at`, and closes the issue. A public video is never touched or deleted. A video that is uploaded but not public yet stays private and its publishAt is cleared. If YouTube can't be reached, nothing changes and the issue says so. The Daily Shorts workflow still only acts on replies from APPROVER_LOGIN with owner rights, so the page itself can approve nothing: without your token the buttons do nothing. Revoke the token any time at github.com/settings/personal-access-tokens. Typing on the GitHub issue keeps working.

After a click, a card at the top shows what happened and the next step ("Sent: picked #1... Next: nothing to do yet", "Preview is ready. Next: 1) Watch 2) Approve or Reject", "Approved and scheduled: public at ..."). It stays until you close it (x), survives a reload, and updates itself every 20 seconds from the pipeline's replies on the job's issue. Errors (token problem, build or upload failed) stay too, with what to do next. While a card is open, that job's pick/approve buttons are hidden so you cannot double-send.

### Current video bar and locked buttons

The top bar always shows the video in progress (its title and job id) and which of 8 steps it is on: 1 Research, 2 Pick, 3 Build, 4 Review, 5 Schedule, 6 Wait for publishAt, 7 Go public, 8 Pin comment. The step comes from the real state: the job's issue thread on GitHub (read live) and the server snapshot, never this browser's memory. Pick, Approve, Reject and Retry are greyed out unless valid for that step, and the pick list shows as LOCKED (collapsed) once a pick was sent. Each click re-reads the issue first and refuses with the reason if the step changed. The issue bot (`pipeline/issuebot.py guard`, rules in `pipeline/flowstep.py`) refuses out-of-step replies too, including a second pick while another job is before the scheduling step, and says why on the issue.
