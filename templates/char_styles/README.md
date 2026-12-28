# Character scenes (flat vector + glow sketch)
Engine: `pipeline/char_scene.py`. Rules: CLAUDE.md "Character scenes".
- `styles/*.json`: the two looks (flat vector goes first, glow sketch only when flat already ran in the video: Mitch, 2026-12-28). A new look = copy one, change colors.
- `niches/*.json`: words and numbers. A new niche = copy `stocks.json`, change the words.
Preview: `python pipeline/char_scene.py --out /tmp/char_preview` (mp4 per kind + contact sheet, sample data).
