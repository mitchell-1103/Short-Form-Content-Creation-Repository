# When Claude usage runs out (Mitch, 2026-12-17)

Only these use Claude tokens:
- `daily-shorts.yml` research: one `claude -p` (the researcher agent).
- `daily-shorts.yml` build: one `claude -p` (script-writer, asset-finder, editor, reviewer, run inline).
- The outside scheduled task "7 AM Daily Shorts starter" (a Claude session; if it cannot run, start Daily Shorts with Actions > Run workflow or the dashboard's New video).
- Claude chat/threads that write code or fix things.

Everything else is plain code and costs no tokens: dashboard and status page, pick / approve / reject / cancel / restart / retry replies (`issuebot.py`), helpful_data, voice (ElevenLabs George), editor render, cover, music, preview upload and publishing (`publish.py`), scheduling and slot grid, status.yml, cancel-workflow, redo-preview. Running a workflow from the dashboard uses Claude only in those two `claude -p` steps (billed to the CLAUDE_CODE_OAUTH_TOKEN plan).

When the limit is hit, `claude_usage.py` exits 75. The research or build step ends cleanly, `jobrecord.py claude-limit` marks the job paused (stage failed, warn log, `outputs.claude_limit`), no preview is uploaded (no YouTube quota used), and the issue gets "Claude usage limit reached ... Reply `retry`". The page shows a grey "Paused" with one fix. Nothing retries by itself; other videos' runs are untouched (per-video concurrency groups). `retry` clears the flag and rebuilds.
