# Project: stock-market YouTube Shorts channel

**Rules are universal (Mitch, 2026-12-16, permanent):** when Mitch corrects one example (the EU, the Tesla video, one hook), the principle behind it applies to every video, every term and every format, never only to that example. Fix the pattern, add it to the checks, and keep all rules working together.

Audience: viewers aged 15-30. Format: 9:16 vertical, 1080x1920, 25-45 seconds, one story per video.

## Hook (first 2-3 seconds)
- The first seconds are the most valuable (Mitch, 2026-12-16, permanent): zero filler. Start on the number, question or claim itself. Use only a proven hook pattern from templates/formats.json (shocking number, contradiction, direct question, bold claim) and a proven short-form template (formats F01-F10). Never spend those seconds on anything most viewers already know.
- Start mid-story with the most surprising number, fact, or question.
- Big on-screen text AND the same words spoken at 0.0 seconds.
- No greetings, intros, logos, fade-ins, or black frames.
- Rotate hook types: shocking number, contradiction, direct question, bold claim.

## No cryptic hooks, no text-on-text (Mitch, 2026-12-17, permanent, every video)
- STRANGER TEST (Mitch, 2026-12-18, PERMANENT, every video, extends the universal hook rule): if Mitch or Claude, hearing only the hook, would have to ask "who? what? why?", the hook FAILS, however punchy. It must name who did what and why it matters to the stock, in plain words, AND still be a really strong hook that makes people stay and interact. An event word (dinner, meeting, call, deal, talks, visit) always needs the named other side ("a dinner with Xi Jinping"). Never lean on facts we have not verified in topic.json.
- UNIVERSAL HOOK RULE (Mitch, 2026-12-18, PERMANENT, every video): every hook must be STRONG and UNDERSTANDABLE UNIVERSALLY: anyone, with zero context and no knowledge of the story, gets it on first listen AND wants to keep watching. Both at once; a clear but dull hook fails, and a punchy but confusing hook fails. It says WHAT happened to WHICH company or stock in plain words. It works together with the earlier hook rules (proven pattern, number or question first, no filler, no jargon, full name then short form), never against them.
- First-listen test (Mitch, 2026-12-17, corrected the same day): the hook must make sense to a stranger who hears only the hook, with no context from later in the video (they may never get there), and still be a strong pull to keep watching. It does not have to name the stock every time, but it must be about the real story and never lean on something not yet explained ("A dinner moved..." made no sense without the rest of the video). (Mitch, 2026-12-18, "Trump's dinner lifted..." slipped through: a name plus a vague verb is not enough) the hook itself must say WHAT happened to WHICH company or stock in plain words. `script_rules.py` rejects pronoun openers, vague indefinite openers and hooks with no company, stock or market word; the script-writer and reviewer judge the rest with a cold read.
- Text of the same or similar colour never overlaps other text (white on white, a white caption over a white ghost word in a blurred backdrop). The editor dims backdrops until nothing behind text is as light as the text (`backdrop_dim_for_contrast`), element overlaps still fail the render, and the reviewer fails any frame where text sits on same-coloured text.
- Logos and ghost words too (Mitch, 2026-12-17, job-0007 Micron): a small light logo wordmark in the backdrop slipped past the whole-image dim. The editor now also clamps every pixel directly behind any visible text box and the caption band to a dark level (`darken_behind_text`, TEXT_BEHIND_MAX_LUMA), so nothing light sits behind text whatever it is. Test fixture: `_micron_like_backdrop` in pipeline/tests/test_editor.py.

## Structure
Hook, one sentence of context, 2-3 fast beats, payoff that answers the hook.
A visual change at least every 3 seconds. The last line should flow into the first so the video loops. No text or important content should ever be generated outside the safe zones of a viewer's phone.
Safe zone values (top, bottom, left, right) are in templates/brand.json.

## Platform safe zones (Mitch, 2026-12-15, permanent, for every video)
No text or key visual may sit under the overlays of YouTube Shorts, Instagram Reels or TikTok. templates/brand.json safe_zone is the middle value Mitch chose between today's published ad-template numbers (no platform publishes an official zone for normal posts, so these are estimates): top 13 percent (250 px), bottom 28 percent (about 538 px), left 6 percent, right 14 percent (the like/comment/share column). Everything, including captions, charts, cards, overlays, cutouts and credit lines, stays inside it, and the editor fails the render otherwise. It works together with the centered column (0.5 percent left of center since 2026-12-16) and never replaces it. Re-check the numbers against the platforms' current specs from time to time; ask Mitch before changing them.
- Winning formats keep their layout (Mitch, 2026-12-15): when a format in templates/formats.json is used, the editor places hook_text, main_visual, source_line and captions exactly in that format's layout boxes and follows its beats and hook. Centering, the empty-space limit and the safe zone work inside those boxes, never against them. Every format is "unvalidated" until this channel's own YouTube Studio numbers (performance.videos in formats.json) prove it. Never call a format proven or winning without that evidence.

## Layout and viewer retention (Mitch, 2026-12-15, permanent, for every video)
- Centered: everything that lines up vertically (title, number, card text, chart, photo or card, headline cutout, captions) sits on one vertical axis, almost perfectly centered. The axis is shifted left of the true center by one setting, templates/brand.json composition.center_shift_left_percent (0.5 percent of the width since Mitch asked on 2026-12-16 to move it 2.5 percent right; was 3; allowed 0 to 4), because viewers' thumbs and YouTube's right-side buttons are on the right. The safe zone rules above stay as they are.
- Less empty space: some empty space is fine, but a scene's tallest empty vertical band may not exceed composition.max_empty_band_percent (20 percent) of the content area. First fix it by making the text bigger (the editor scales card text up to composition.max_text_scale, 1.5x, inside the safe zones and without overlaps); if text alone cannot fill it, find or make a relevant visual (themed title card, logo, product art, article cutout, like the GTA VI card) and log it with role "spotlight". The editor measures this and warns.
- Viewer interaction: likes and watching the whole video are the top priority. Use a format from templates/formats.json as the base, a hook in the first second, a loopable ending, a visual change at least every 3 seconds, and where it fits naturally one short comment question in the payoff (see script-writer.md). Advice here is backed only by the sources in the format library or labeled unvalidated until our own YouTube Studio numbers say otherwise. Never invent statistics.

## Packaging for YouTube (Mitch, 2026-12-15, permanent, for every video)
The title, description, hashtags, pinned first comment and the spoken/on-screen call to action are part of the video's job, not an afterthought. The script-writer writes them as the script's "packaging" block, aimed at views first, then watch-through, likes, comments, shares, subscribers and returning viewers, with a returning-viewer angle (series naming, recurring daily framing, a natural follow line, never begging). All rules, their evidence labels (official, observed, folk, unvalidated) and the banned wording are in templates/publish-rules.json only. Hard limits are errors in `python pipeline/publish.py --check <id>` and block the upload: misleading metadata, buy or sell wording, spam calls to action, more than 15 hashtags, numbers in the title that the script lacks. Every title must keep the same promise as the hook and the video. The pattern of each upload is saved in the job record (outputs.packaging) and `python pipeline/packaging_loop.py report` compares patterns against Mitch's own YouTube Studio numbers. It says "not enough data" until 5 videos per group exist. Never claim a title, tag or call-to-action pattern works before then, and never invent statistics. The pipeline cannot post comments: Mitch pins the first comment in YouTube Studio and replies to comments in the first hour. Titles aim for 4-8 words, the Daily workflow posts 1 video a day at its slot (Instant workflows, made with the dashboard's Create new workflow, go public the moment Mitch approves them: Mitch, 2026-12-17, templates/automation.json instant_public_on_approve), and the follow line names what tomorrow brings (rules in publish-rules.json: title, first_comment, cta, posting).

## Formats (Mitch, 2026-12-15)
The researcher keeps the format library fresh and fits a format to each story: new formats are proposed in templates/format-proposals.json and used only after Mitch approves them, and every candidate gets a format that fits the 25-45 s window and its own data (see .claude/skills/format-library/SKILL.md). Evidence stays honest: never "proven" without our own YouTube Studio numbers.

## Helpful content (Mitch, 2026-12-15, permanent)
Winning formats and a strong hook pull viewers in; being helpful makes them like, comment, share and follow. Every video should leave the viewer with something useful (what a move means, what to watch next, how to check it, a simple rule of thumb), and stock explainers can be mostly helpful. Information only, never buy or sell advice, and every number still comes from the data source.

## No filler, no basics (Mitch, 2026-12-16, permanent, enforced by pipeline/script_rules.py)
- Never say a source aloud ("says ChartMill", "according to Yahoo"). Sources go on screen and in the description only.
- Never read or spell out the ticker ("ORCL"), never explain what a ticker, stock or share is, never define anything most viewers already know. Say the company name; the card shows the ticker.
- "Helpful" means mostly-unknown, actionable information (how to read the move, what to check or watch, what it usually means for the price), still information only, never buy or sell advice. Basic definitions do not count as helpful. Explain only terms most 15-30 year olds really don't know, in a few words.
- No filler openers ("Hey", "So", "Look", "Did you know", "Today", "Breaking") in the hook. `python pipeline/script_length.py` runs these checks and rejects the script; the reviewer re-runs `python pipeline/script_rules.py --job <id>`.

## Voice and screen show the same number; animated analyst scene (Mitch, 2026-12-18, permanent, every video)
- The number the narrator says is the number on screen at that moment; rounding is fine ("$860" spoken, $859.62 shown). `pipeline/sync_check.py` compares every spoken price, percent and unit amount (word times from narration.json) with a timeline of what is on screen (cards, the analyst animation, the chart's price and change readout; captions excluded) within 0.3 s. The editor records it as the check "voice and screen show the same number": fail when the number is shown only at another time, warn when the screen shows a different number of the same kind. A chart scene whose voice says the final price or change shows that readout from frame 1 (`header_final`), never counting up through other prices (Micron job-0007 said $802 while the readout showed $337, $931, $743).
- When the script has the analyst tip, the spotlight is an animation (`pipeline/analyst_anim.py`: an analyst figure, a speech bubble with the "NN% of analysts rate <company> a <step>" counter, and Yahoo's five-step scale growing underneath), drawn in HTML/SVG and captured with Chromium: free, no new site. Its counter lands on the percent at the moment the voice says it. Same numbers, source and information-only rules as the still scale card, which stays the fallback (`SHORTS_NO_ANALYST_ANIM=1` or any render error).

## Finished video plays 5% faster (Mitch, 2026-12-19, permanent, every video)
templates/brand.json `final_speed.factor` (1.05) speeds up the finished video once, at the very end of the render (`editor.py`: picture `setpts`, voice+music+sounds `atempo`, pitch kept, no chipmunk). Captions, visuals and the voice-and-screen number check are all timed on the normal clock first, so they stay in sync. The 25-45 s rule is measured on the FINISHED video, so the narration may run 26.25-47.25 s (`narrate.MIN_SECONDS/MAX_SECONDS` follow the factor). 1.0 turns it off; do not change it without Mitch's ask.

## Animation library (Mitch, 2026-12-19, permanent)
`pipeline/anim_library.py` holds our own polished animated scenes for the empty stretch of a card scene: `analyst_say` (analyst character, speech bubble, % counter, five-step scale), `consensus_gauge` (dial needle to the top analyst step), `rating_shift` (last month vs now, strong buy / buy counts), `target_gauge` (analysts' low/average/high price target vs the current price, only with a verified price target), `past_moves` (the stock's earlier moves of the same size and what came next, one bar each, "5 of 8 went up", only with topic.json similar_moves) and `price_line`. Every workflow (Daily, Instant, redo-preview) renders through the same editor, so all of them get the library; a scene only shows when the voice says the number (script-writer: when helpful_data has analyst counts, a price target or similar moves, say the key number out loud so the matching animation can run). The editor picks one by what the voice says and what topic.json can prove (never invents data), never the same scene twice in a row (also not as the previous video's last one; kinds are saved in the job record as outputs.animations), and every scene follows the same rules: no overlaps, safe zones and the centred column, the number on screen lands exactly when the voice says it, source on screen. `python pipeline/anim_library.py --sheet x.png --video x.mp4` previews all of them. New scenes go in this file, with a test in pipeline/tests/test_anim_library.py.

## Animations fill the column; no gaps (Mitch, 2026-12-19, permanent, every video, every workflow)
An animation scene is the main visual: it spans at least 80% of the safe column's width (`editor.py` ANIM_MIN_COLUMN). By design the card text sits in the format's hook_text box and steps back (ANIM_TEXT_SCALES) until the animation reaches that width; if it never does, the animation is dropped for the photo instead of shipping small. The editor check "animations fill the column" fails a smaller one. Scenes with an article cutout keep their text and grow it to fill the space under the cutout (no dead band between cutout and text), and `grow_text` keeps the 20% empty-band limit working inside the format boxes. Test: `test_animations_span_the_column_with_format_boxes`.

## Main visuals are the focus; even gaps; analysts every time (Mitch, 2026-12-19, permanent, every video, every format)
Extends "Animations fill the column". Every main visual of a card scene (animation, themed still card like Novo vs Lilly, pie/gauge) is the focus of its scene: animations span at least 88% of the safe column, still cards at least 80% (paper border included), the card text steps back (ANIM_TEXT_SCALES) to make room, and the library pages' own source strip is cropped off so the picture is bigger (the source stays on screen in the scene's source line). A chart scene whose voice says "N% of analysts" becomes an analyst card scene with an animation (never the same animation twice in a row, so gauge and analyst character alternate). The editor check "even gaps between elements" warns when stacked elements are more than MAX_GAP_PX apart; "animations fill the column" fails the render. Tests: `test_still_spotlight_cards_and_animations_fill_the_column`, `test_analyst_line_on_a_chart_scene_gets_the_analyst_animation`, `test_even_gaps_check_exists_and_passes_on_card_scenes`. A video is built with the commit that was main when its run STARTED, so judge a fix only on a build started after its merge.

Follow-up (Mitch, 2026-12-19, after the Novo preview): text steps UP as well as back (ANIM_TEXT_SCALES starts at 1.25): the editor picks the largest card text that still lets the main visual reach its column share and stays inside the column and safe zone (`fits_safe`), so little space is left over. The hook gets a visual too (glowing price line from the chart's own price file; `price_closes` never remembers a failure), the glowing price line appears at most MAX_PRICE_LINES (2) times per video (no repetition), and the chart's header change is hidden whenever it would contradict topic.json move_percent (a whole-window +2.5% next to a -4.28% story). Reviewer: a narration "not verified" warning is a WARN, not a FAIL.

Round 3 (Mitch, 2026-12-19, permanent, every video, every format): (1) the review looks at the FINISHED frames: `space_check.py` now fails a blank top strip (over 10 percent of the safe height) or a gap over 20 percent between two elements (warns at 6 and 12), besides the 30 percent empty band; the reviewer also opens real frames and fails anything that looks uneven. (2) Real videos (not demo) start the format's hook_text box at the top of the safe zone (the sample-label strip is dead space there), card words without a number show within 0.6 s of the cut (TEXT_DELAY_MAX_S), so no scene sits with a big hole above its animation. (3) The analyst animation is the best scene: ONE analyst-type scene per video (anim_library.ANALYST_KINDS), placed in the hook or the scene after it whenever the hook rules allow (script-writer.md); the other scenes get other animations (price line at most twice), never the same one repeated. (4) The first 3 seconds need a real visual next to the hook; text only is the last resort.

## Music (Mitch, 2026-12-16, permanent, every production video)
Every video has a quiet background music bed, like the GameStop video of 2026-12-15 (incompetech "Chill Wave", CC BY 4.0, mixed at voice -16 LUFS, music -28.5 LUFS ducked under the voice (raised about 10% on 2026-12-16, Mitch: lean into the licensed music, the voice must always stay clearly on top), master about -14 LUFS). pipeline/editor.py adds it by itself: it reuses assets/<id>/music.wav if sources.json logs it, otherwise runs pipeline/music.py (incompetech CC BY, then Openverse CC0/CC BY, then our own generated bed; the format's music_mood picks the style). Never render a production video with --no-music. The daily build fails (`python pipeline/music.py --check <id>`) if the video has no licensed music. CC BY credit goes in the description (publish.py copies credit_line). Music rules and banned sources: .claude/agents/asset-finder.md. Do not change the levels without Mitch's ask (editor.py DEFAULT_LAYOUT voice_lufs/music_lufs).

## Helpful with a purpose, in plain words (Mitch, 2026-12-16, permanent, extends the two sections above; enforced by pipeline/script_rules.py)
- Helpful is not "say known things". It means giving the story a point: when it fits, relate the move to what a viewer could do with the knowledge, for example whether a dip could be a buying opportunity, with concrete data: "Nvidia fell on the CEO scandal, but now 38 analysts rate it a strong buy, up from 29 last month." Good data: analyst ratings and price-target changes now vs before, valuation vs its own history, what similar past dips did next. Not the whole video and never a story with no point: the story and hook still lead, and it stays interesting.
- Information only. Say what analysts rate or what happened before; never tell the viewer to buy, sell or hold ("you should buy", "buy the dip", "great time to buy" are errors). The not-advice line stays. Every number comes from the data source (topic.json "helpful_data"); a claim without data is left out. Flag any wording that could read as advice to Mitch.
- Plain everyday language: name people and companies the way normal viewers say them. A last name alone is not enough ("Saylor's bitcoin company" is wrong); use the full name ("Michael Saylor's company") or the company itself ("Strategy, the company that buys Bitcoin"). Only very famous names (Musk, Trump, Bezos, Zuckerberg, Buffett...) may stand alone. No insider shorthand ("the Street", "sell-side").

## Voice (Mitch, 2026-12-15, locked)
Since 2026-12-16 (Mitch picked it from samples) the narration engine is Chatterbox (MIT, pipeline/narrate_chatterbox.py) at the "sample 6" settings, with three voices taking turns by day as an A/B test: af_heart (warm female), bm_george (British male) and af_heart_uk (the warm female, slightly British, Mitch picked sample 11), all cloned from Kokoro-made references. Every sentence is checked after it is spoken (transcript must match the words and numbers, "?" must rise, no shouting) and re-spoken when it fails. The voice is saved per job (narration.json, packaging.voice) and `packaging_loop.py report` compares voices after 5 videos each (three voices means about 15 videos); never call one better before that. If Chatterbox cannot run, narrate.py falls back to Kokoro am_michael (the old locked voice, am_eric second). Do not change voice or delivery settings without Mitch's ask. Defaults live in pipeline/narrate.py.

## Language
No jargon (Mitch, 2026-12-17, permanent, every video): never use words viewers may not understand when talking about stocks ("rallied", "sell-off", "bullish", "headwinds", "volatility"...). Say the plain thing ("jumped", "went up together", "fell"). script_rules.py rejects the common ones; the script-writer and reviewer judge the rest.

Simple and conversational. Explain any jargon in a few words. Always choose the wording that is more human, clearer, makes more sense and is easier to understand; direct and accurate, but most importantly human and conversational (Mitch, 2026-12-16, permanent): say "the Fed", not "FOMC". For every organisation or long name (the European Union/EU, the Federal Reserve/the Fed, the SEC, the DOJ, the FTC, the FDA... the list is TERMS in script_rules.py): the full name the first time, the short form after, always with "the" (a real person never starts with the bare name, and a trimmed hook must not lose its "The"); never repeat the full name, subtitles show what is spoken. script_rules.py rejects the common shorthand, a bare name without "the" and a repeated full name; when two rules seem to clash, meet both.

Narration is natural spoken grammar, tuned for retention (Mitch, 2026-12-16, permanent): keep the articles and small words a real person says; no headline-speak ("European Union approved Tesla, but stock stalled" becomes "The European Union just approved Tesla's self-driving, and the stock barely moved").

## Accuracy (strict)
- Every number must come from the data source. Never from memory.
- Show sources on screen.
- This is information, not financial advice. Never tell viewers to buy or sell.
- Anything not backed by data goes in an "unverified" list and is removed from the script.
- Never generate made-up prices or numbers. Demo or test data is allowed only with an explicit --demo flag and a visible SAMPLE DATA label on the video.

## Visuals
- Read templates/brand.json for colors, fonts, safe zones, and caption style.
- visual_source: free
- Allowed visuals: our own generated charts and cards, headlines as text with source credit, cropped screenshots of a free-to-read article's headline (headline, outlet and date only, at most 2 per video, 3 seconds each, for commentary, only from the approved outlets in templates/screenshot-sources.json, which only Mitch changes) made with the article-screenshot skill in .claude/skills/article-screenshot/SKILL.md, free stock and photos from the sources listed in .claude/agents/asset-finder.md (Pexels, Pixabay, Unsplash, Wikimedia Commons, Openverse, NASA, official company press kits) under its license rules, very short news clips used for commentary with the source shown.
- Official imagery of the story's subject (Mitch, 2026-12-15): prefer specific, recognizable images over generic stock, for example official Rockstar Games screenshots or key art when the story is about GTA 6. Take them only from the owner's official site or press page, use them for news commentary only, show each for a few seconds at most, and credit the owner in small text on screen while visible (for example "Image: Rockstar Games"). Log them in sources.json with license "official image, news commentary (fair use)". Never use the owner's music or long trailer clips.
- Web images for commentary (Mitch, 2026-12-15): an image found on the open web (for example through Google Images) may be shown for a couple of seconds as news commentary, with a small on-screen credit naming where it came from, and logged in sources.json with license "web image, news commentary (fair use)". Never from Getty, AP, Reuters, AFP or other photo agencies, never a watermarked image, and never another creator's thumbnail or video frame.
- Photos of real people are for news context only: never imply they endorse anything. No news agency photos (Getty, AP, Reuters).
- When a license requires credit, show it on screen while the asset is visible and add it to the video description.
- Never use copyrighted music, long clips, or other creators' videos.
- Log the source and license of every asset in sources.json.
- Fonts: Montserrat and Inter. If they are missing, download them from Google Fonts into assets/fonts/.

## Previews use the newest full pipeline (Mitch, 2026-12-19, permanent, every preview)
A preview Mitch is shown (in chat or anywhere) is built by the real, newest pipeline from main: Chatterbox voice rotation, asset-finder assets, the animation library, music, the 5% speed-up and every check. Never a hand-made local render, never the Kokoro fallback voice (`SHORTS_REQUIRE_CHATTERBOX=1` makes narrate.py fail instead), and if Chatterbox cannot run, say so instead of delivering a bad-voice preview. The default path is the dashboard's "Make preview of this video (no upload)" (`.github/workflows/preview-render.yml`, its own concurrency group `shorts-preview-<job>`, not the Daily Shorts workflow: no upload, no slot, no state saved, no change to any video's step). The finished mp4 is a workflow artifact; the normal build's private YouTube preview stays the way to watch it on a phone. Token cost: a build or preview costs about 250k-1.4M Claude tokens (about $1.1-1.5 equivalent, 7-30 turns, measured on job-0009/0010/0012); doing it from chat adds that PLUS the chat session's own tokens, the dashboard button adds only the build's. So the dashboard path is the default; use chat only for what needs judgement.

## Token use (Mitch, 2026-12-17, permanent, every session and run)
Spend tokens only where they improve the video; never skip a check or lower quality to save them.
- Read only what the step needs: `python pipeline/formats.py show <id>` for one format (never read templates/formats.json whole, 59 KB); `--help` or grep for pipeline code (editor.py is 128 KB); a one-line python/jq for the fields you need from big JSON.
- Keep command output short: `-q` installs, `| tail -n 40` on long logs, no progress bars (the workflow sets TQDM_DISABLE).
- Do not re-run a check that passed when nothing it reads has changed.
- The daily run logs its tokens per step (pipeline/claude_usage.py, data/usage/); `python pipeline/claude_usage.py report` gives before/after numbers.

## YouTube agent skills (Mitch, 2026-12-19: all 12, "apply whenever helpful")
All 12 of pedrambuilds/youtube-agent-skill's skills, copied unchanged at a pinned commit (.claude/skills/yt-skills.lock.json;
tools/check_yt_skills.py and pipeline/tests/test_retention.py fail on any change). In the flow: yt-retention (the weekly
"Retention notes" workflow and pipeline/retention.py write data/retention/notes.md; script-writer and researcher read it;
docs/retention.md), yt-script (its read-the-notes-first step), yt-hook (among the five hooks), yt-human, yt-title and yt-seo
(pipeline/yt_checks.py, warnings only), yt-shorts (shorts.py check on every render), yt-thumb (thumbs.py check on
cover_wide.jpg). Local, with Claude in Chrome or in chat: yt-stats (read Studio's numbers into formats.json
performance.videos for packaging_loop.py), yt-reply (drafts replies; posts only after Mitch's yes), yt-ideas (outlier finance
Shorts as idea input), yt-plan (a week plan to compare with templates/schedule.json; it never changes the slots without
Mitch), yt-retention by hand. This file wins wherever a skill says otherwise.

## Fill the screen (Mitch, 2026-12-19, permanent, every video)
Clean, efficient, and it fills up the space well. Besides the editor's layout check, pipeline/space_check.py measures the
finished pixels: the tallest empty band inside the safe zone at the middle of each scene. The editor fixes anything over
composition.max_empty_band_percent (20) and renders again; the reviewer fails over 30 percent. Clean beats crowded: a
bigger first element before a second one.

## Secrets
Read keys from .env. Never print them, never commit them.

## Research and topic selection
The researcher finds 10 candidates, filters and scores them, summarizes each, and recommends one. The user always makes the final pick. The filters and scoring weights are defined only in .claude/agents/researcher.md. Do not copy them anywhere else.

## Job records
Each video is one JSON file in /jobs: id, topic, stage (research, script, assets, edit, review, publish),
status (queued, running, done, failed, awaiting, approved, rejected), inputs, outputs, logs, checks, timestamps.
Update the record at every stage. If a stage fails, set status to failed and put the error in logs.

Status flow:
1. The researcher creates the job record (jobs/<id>.json) when research starts, so the record exists before the user picks. The research stage moves through queued, then running, then ends in "awaiting" (the user's pick) instead of "done", or failed. Picking a candidate, in the dashboard, by telling Claude Code, or by Mitch's "pick N" reply on the job's GitHub issue, writes data/<id>/topic.json, sets the research stage to done and queues the script stage.
2. The script, assets, and edit stages each move through queued, then running, then done or failed.
3. The review stage ends in "awaiting" (set by the reviewer) instead of "done".
4. The user sets "approved" or "rejected" in the dashboard, or with an "approve" or "reject" reply on the job's GitHub issue.
5. The publisher acts only on "approved" jobs. When the upload finishes, it sets stage to publish and status to done. If the upload fails, it sets status to failed and logs the error.
6. To retry a failed upload, the user clicks Approve again in the dashboard, or replies "approve" again on the issue.

## File layout (per job id, for example job-0001)
- jobs/<id>.json: the job record
- data/<id>/topic.json: research output
- scripts/<id>.json: the script
- assets/<id>/: charts, cards, clips, and sources.json
- output/<id>.mp4: the rendered video
- data/research/<date>/candidates.json: the 10 candidates for that day.
Agent files that mention script.json, topic.json, or sources.json mean these paths.
jobs/sample-job.json is only an example of the record format.

## No-conflict rule (Mitch, 2026-12-17, permanent, every workflow)
Any workflow (Daily or Live/Instant) can be started at any time without colliding with another workflow, a scheduled action or time, an open chat/change, or the dashboard. Rules: publish slots sit on a 15-minute grid (templates/schedule.json slot_minutes; the 16:00 anchor stacks max_per_anchor videos 4:00, 4:15, 4:30, 4:45); `approve 3:45pm` rounds up to the grid and takes the next free step if busy; no two videos go public within slot_minutes (Studio-set times count; rejected, failed, cancelled and past times don't). Scheduling runs one at a time (concurrency `shorts-schedule`) and the last run also schedules any approved video whose run GitHub dropped (it keeps only 1 waiting run per group). Daily research has its own group, every New video's research its own (run id). Each video builds in `shorts-job-<id>`; cancel only touches its own video. New workflow code must keep this: no shared global group that can drop a waiting run, no fixed time that two videos can take.

## Manual approval
Nothing is published unless the job status is "approved".
Only the dashboard's Approve button, or Mitch's own "approve" reply on the job's GitHub issue (Mitch, 2026-12-15), may set "approved". The daily run (.github/workflows/daily-shorts.yml, pipeline/issuebot.py) acts on a reply only when it comes from his GitHub login with owner rights. No agent, script, or automation may set "approved" on its own.
Before approval, the daily run may upload a reviewed video as private, with no publish time, only so Mitch can watch it (Mitch, 2026-12-15). It stays private unless he approves it.
Uploads default to private. When scheduling is on (templates/schedule.json), an approved video is uploaded private with a publish time at the next free daily slot, and YouTube makes it public then. Exception (Mitch, 2026-12-17): an Instant workflow (made with Create new workflow) goes public as soon as Mitch approves it, unless he gives a time ("approve 6pm"); it never takes or moves the Daily video's publish time.

## Folder names
Never put source code in folders named lib, build, dist, downloads, target, var, parts, env, or site, because .gitignore ignores them. Use src/, tools/, dashboard/, and pipeline/ instead.

## No cut-off words; plain, popular wording (Mitch, 2026-12-19, permanent, every video)
- Audio: no sentence may start or end mid-sound (job Novo Nordisk, ~0:20: "still" lost its s). `narrate_chatterbox.trim` keeps grace around every sentence (KEEP_FRONT 0.10 s, KEEP_TAIL 0.14 s, floor -60 dB, never cuts within 0.08 s of Whisper's first/last word edge). Gate: `check_edges` (re-rolls a sentence the model itself clipped) and `edge_clipped` on the finished sentence; any clipped edge fails the narration step (`narrate.synthesize_chatterbox` exits). Good audio starts and ends in near silence, so it is never flagged. Tests in test_narrate_chatterbox.py.
- Words: stick to popular things people already know and understand; write like a real, modern social-media news page. The researcher collects the facts (and says which are unknown to most viewers); the script-writer turns them into plain, natural wording. `script_rules.py` errors: insider phrasing ("Lilly's lead", pipeline, market share, guidance, moat...) and any content word said more than twice in a video ("drug" again and again; the company's own name is exempt). Say "weight-loss shot", "medicine", "treatment" or name the thing, and explain a term in a few words or drop it. Earlier rules stay: full name first then short form, no sources aloud, no tickers, no jargon.
