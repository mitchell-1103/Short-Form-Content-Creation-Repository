# Project: stock-market YouTube Shorts channel

Audience: viewers aged 15-30. Format: 9:16 vertical, 1080x1920, 25-45 seconds, one story per video.

## Hook (first 2-3 seconds)
- Start mid-story with the most surprising number, fact, or question.
- Big on-screen text AND the same words spoken at 0.0 seconds.
- No greetings, intros, logos, fade-ins, or black frames.
- Rotate hook types: shocking number, contradiction, direct question, bold claim.

## Structure
Hook, one sentence of context, 2-3 fast beats, payoff that answers the hook.
A visual change at least every 3 seconds. The last line should flow into the first so the video loops. No text or important content should ever be generated outside the safe zones of a viewer's phone.

## Language
Simple and conversational. Explain any jargon in a few words.

## Accuracy (strict)
- Every number must come from the data source. Never from memory.
- Show sources on screen.
- This is information, not financial advice. Never tell viewers to buy or sell.
- Anything not backed by data goes in an "unverified" list and is removed from the script.

## Visuals
- Read templates/brand.json for colors, fonts, safe zones, and caption style.
- visual_source: free
- Allowed visuals: our own generated charts and cards, headlines as text with source credit, Pexels/Pixabay stock, very short news clips used for commentary with the source shown.
- Never use copyrighted music, long clips, or other creators' videos.
- Log the source and license of every asset in sources.json.

## Secrets
Read keys from .env. Never print them, never commit them.

## Job records
Each video is one JSON file in /jobs: id, topic, stage (research, script, assets, edit, review, publish),
status (queued, running, done, failed, awaiting, approved, rejected), inputs, outputs, logs, checks, timestamps.
Update the record at every stage. If a stage fails, set status to failed and put the error in logs.

Status flow:
1. Each stage (research, script, assets, edit, review) moves through queued, then running, then done or failed.
2. When the review stage finishes, the reviewer sets status to "awaiting".
3. The user sets "approved" or "rejected" in the dashboard.
4. The publisher acts only on "approved" jobs. When the upload finishes, it sets stage to publish and status to done.

## Manual approval
Nothing is published unless the job status is "approved".
Only the dashboard's Approve button may set "approved". No agent, script, or automation may set it.
Uploads default to private.
