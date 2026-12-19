# Where viewers stop watching (retention notes)

Built on the yt-retention skill (pedrambuilds/youtube-agent-skill, pinned in .claude/skills/yt-skills.lock.json).

Every Monday the **Retention notes** workflow reads each posted Short's audience-retention curve from YouTube Analytics
(read only, 2+ days after it went public, up to 3 times a video), finds the seconds people left with the skill's drop
finder, and the analyst writes why and the fix into data/retention/notes.md on the pipeline-state branch. The
script-writer and researcher read those notes before every video.

## Turn it on (once, about 2 minutes)
1. In the Google Cloud project you use for uploads, enable **YouTube Analytics API**.
2. Sign in again: double-click tools/sign-in-youtube.bat (or `python pipeline/publish.py --auth`). Google now also asks to
   *view* your YouTube Analytics; it can't change anything.
3. Replace the YOUTUBE_TOKEN_JSON secret with the new token-youtube.json.

Until then uploads work exactly as before and the workflow only shows a warning.

## Without the sign-in
With Claude connected to your Chrome, ask Claude to run **/yt-retention** on a video, then
`python pipeline/retention.py curve --job job-NNNN --file curve.txt`, `drops --job job-NNNN` and `note ...`.

Privacy: the curve and transcript stay in .retention/ (gitignored, not saved). Only the short notes are saved.
