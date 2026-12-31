# Run the daily flow from chat (runbook)

Mitch asks in the project chat; a thread does the GitHub part. Same commands, same guard, same state as the
dashboard buttons. Nothing new can approve by itself: only Mitch's words in chat count, and the thread posts them.

## Why this is safe
- A thread's `gh` token is **mitchell-1103** (check: `gh api user --jq .login`). Its issue comments arrive as
  `user.login = mitchell-1103`, `author_association = OWNER`, exactly like the dashboard buttons (which also post as him).
  So `daily-shorts.yml` and `cancel-workflow.yml` accept them. No workflow change.
- `pipeline/issuebot.py guard` still refuses a command that is out of step (e.g. `approve` before a preview).
- Tradeoff: the thread acts with Mitch's account. Rule: post only what Mitch said in chat, one command per request.
  `approve` / `reject` / `cancel` / `restart` only on his clear word, never on a guess.

## 1. Read the state (read-only, anyone, even the chat coordinator)
Public JSON: `https://mitchell-1103.github.io/Short-Form-Content-Creation-Repository/status.json` (refreshed ~10 min,
and after every Daily Shorts run). Use the `chat` block:

| field | meaning |
|---|---|
| `idle` | true = nothing active, a run may start (a live video leaves nothing to do) |
| `step`, `label`, `who` | Step 0-8 (0 = nothing); `who` = you / pipeline / failed |
| `job`, `issue` | active job id and its GitHub issue number |
| `commands` | what makes sense now: `pick N`, `approve`, `approve 6pm`, `reject`, `retry`, `cancel`, `restart_topic`, `restart_all` |
| `preview_link` | private YouTube link, only at step 4 |
| `publish_at` | scheduled time (UTC) |

| `upcoming[]` | everything scheduled, sorted: `kind` run (daily 12:00 UTC cron = 7/8 AM ET, 12:30 backup only if the first didn't run) or go_public (publishAt of each video); each has `et` and `in` (time left) |
| `next_step_eta` | time left to the next step when waiting: step 6/7 = until it goes public; step 3 = estimated preview time (last build's length); null when waiting on Mitch |

"Status" answer = step N of 8 + label, `next_step_eta`, then `upcoming` (today, tomorrow, later). The private YouTube
upload is not scheduled: it happens when the build finishes (the preview). `approve` only sets publishAt.

Pick options: `jobs[]` row of the active job, `candidates[]` = `rank, company, ticker, move_percent, cause, hook, format, recommended, confirmed`.
Summarize each in one short line, mark the recommended one.
Steps: 1 Research, 2 Pick, 3 Build, 4 Review, 5 Schedule, 6 Wait, 7 Go public, 8 Live.

The snapshot can be up to ~10 min old. **Before any action, confirm live** (thread):
```
R=mitchell-1103/Short-Form-Content-Creation-Repository
gh api "repos/$R/actions/workflows/daily-shorts.yml/runs?per_page=10" --jq '.workflow_runs[]|select(.status!="completed")|[.id,.event,.status]'
gh api "repos/$R/issues?labels=shorts-job&state=open" --jq '.[]|[.number,.title]'
```
Open `shorts-job` issue = a job is still going (the issue closes on cancel).

## 2. Commands (a thread runs these; replace N / ISSUE)
Start a run (only when step 0 / idle: no unfinished run, no open job issue except a step-8 one):
```
gh workflow run daily-shorts.yml --repo $R --ref main
```
If something is active: tell Mitch the step and ask whether to cancel (below) or wait. Never start on top of it.

Everything else is an **issue reply** on the active job's issue (`chat.issue`):
```
gh api -X POST repos/$R/issues/ISSUE/comments -f body='pick 2'
```
Bodies (first line only is read): `pick N` · `approve` · `approve 6pm` (NY time) · `reject` · `retry` ·
`cancel` · `restart topic` (same story, rebuild) · `restart all` (end it, new research run).
`cancel`/`restart` are refused on a public video (step 7-8) by design.

After posting, wait ~1 min, then watch the run: `gh run list --workflow daily-shorts.yml --repo $R -L 3`.
The bot answers on the issue (read it: `gh api repos/$R/issues/ISSUE/comments --jq '.[-1].body'`);
if it refused (out of step), pass that sentence to Mitch.

## 3. Per step, what the chat does
- Idle: "Nothing running. Start a run?" -> workflow dispatch.
- Step 2: list the candidates short, recommend one; on his pick post `pick N`.
- Step 3/5/6/7: just report; nothing to press.
- Step 4: give `preview_link` (private, he must be signed in as the channel owner), title, publish time; ask approve (time?) or reject.
- Failed: say which stage; offer `retry` / `restart topic` / `restart all`.
- Step 8: the video is live and nothing is left; a new run is allowed. `last_live` in status.json has its link and go-live time.
