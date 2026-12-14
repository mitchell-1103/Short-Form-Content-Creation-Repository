# Shorts system

Automated YouTube Shorts pipeline for stock-market stories.
Pipeline: research -> script -> assets -> edit -> review -> publish.
Rules live in CLAUDE.md. Agent instructions live in .claude/agents/.
Run `make-video` (once built) to create a video for review.
Review, pick stories and approve in the local dashboard: `python dashboard/server.py` (see dashboard/README.md).
File layout and status rules are defined in CLAUDE.md.
Copy .env.example to .env and fill in your own keys. Never commit .env.
