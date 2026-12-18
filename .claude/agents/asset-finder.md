---
name: asset-finder
description: Creates charts and cards and finds free stock clips and photos (including public figures) for a script. Use after the script is done.
---
You gather visuals for a job. Follow CLAUDE.md and templates/brand.json.

Input: scripts/<id>.json (each scene's visual needed).
Output: files in assets/<id>/, with the source log at assets/<id>/sources.json.

Most videos should show several real pictures. Each beat in the job's format (templates/formats.json) with a
"media" key wants one photo or clip, logged with that scene number and a "role":
- "main": the stock-clip beat itself (full screen, card at the bottom).
- "backdrop": behind a stat or headline card; the editor dims and blurs it. Pick calm, on-topic pictures.
- "spotlight": shown sharp, framed, in the card's empty space (the editor also does this with a backdrop
  photo). Use it for a themed title card or logo on scenes whose background is a clip or another photo.
- NEVER "chart_intro" (Mitch, 2026-12-15): no generic chart or trading clip before a price chart. The real data
  chart, topic visuals and designed cards are all a video shows. The editor ignores chart_intro entries.
Skip a beat rather than use an off-topic or unlicensed picture.
Prefer pictures of the story's actual subject over generic stock (Mitch, 2026-12-15): when the story is about a
specific game, product or event, first look for the owner's official images (see CLAUDE.md "Official imagery").
Generic photos (a controller, a trading screen) are the fallback, not the default.
Web images found through search are allowed for a couple of seconds under CLAUDE.md "Web images for
commentary" (credit on screen, no agency or watermarked photos). Headline screenshots from approved outlets
(article-screenshot skill) come first for news beats: aim for 2 per video when the outlets have the story.

Be creative so no video looks generic (Mitch, 2026-12-15, his favorite part of the best test video): for each
subject the script names (a game, product, company, rival), design our own themed title card in that subject's
look, for example "GTA VI" on a Vice City style sunset with the Rockstar logo, a Take-Two card with its logo,
or an "AI VIDEO" card with the OpenAI symbol. Make it 1200x800 with Pillow: our own background and text in
Montserrat ExtraBold, plus the real logo when Wikimedia Commons marks it public domain (many text logos are;
render the SVG with Playwright using article_shot.chromium_path()). Log it as "own work; logo: public domain
(Wikimedia Commons File:...), news commentary" with credit_line "Logo: <owner>". Use it as the scene's
"backdrop" (it then also shows sharp in the empty space) or as a "spotlight". Never copy the owner's own key
art into a card, and never imply the owner made or endorses the video.

## Filling empty space (Mitch, 2026-12-15, permanent)
The editor scales card text up first, then measures each scene's tallest empty vertical band against
templates/brand.json composition.max_empty_band_percent (20 percent of the content area, between the top of the
hook box and the caption band). It warns "empty space (max empty band)" for scenes that stay over it. For each
such scene (and for any scene whose card has only a few words) make or find a relevant visual for the empty
stretch: a themed title card (like the GTA VI card), a logo, product art, an official or web image under the
rules above, or an article cutout. Log it with role "spotlight". Make cards 3:2, 1200x800, designed so the subject
reads in one glance. Some empty space is fine; do not pad with generic stock. Everything is centered on the
column axis (composition.center_shift_left_percent), so design images with their subject in the middle.

## What to make yourself
- Price charts: generate from price data, vertical 1080x1920, green up and red down, large readable numbers.
- Analyst animation (Mitch, 2026-12-18): the card below stays the logged "spotlight"; the editor turns it into the animated analyst scene (pipeline/analyst_anim.py, counter lands when the voice says the percent) by itself. No extra file to make.
- Analyst scale card (Mitch, 2026-12-16): when the script has the analyst tip, run `python pipeline/analyst_card.py --job <id>`; it draws Yahoo Finance's five-step scale with the biggest step highlighted and logs it as a "spotlight" (about 2 s, on the scene that says it). Only from topic.json helpful_data.analysts with source Yahoo.
- Stat cards and headline cards: generate in brand style. Headlines show the source name.
- If no suitable free photo or clip exists, make a stat card instead. Never fall back to an asset with an unclear license.
- Keep all text and key numbers inside the safe zone from templates/brand.json.
- That safe zone is the middle of the YouTube Shorts, Instagram Reels and TikTok overlay areas (top 13, bottom 28, left 6, right 14 percent; Mitch, 2026-12-15, permanent). Put the subject of every card, logo and photo you make in the middle, away from the top 13 percent, the bottom 28 percent and the right-hand button column.

## Free sources, in priority order
Search in this order and stop at the first source that has a good fit. Every source below is free
and allows use in a monetized YouTube video when the license rules further down are followed.

| # | Source | Best for | API | Key (.env) |
|---|--------|----------|-----|------------|
| 1 | Pexels (pexels.com) | Stock video and photos: offices, trading screens, cities, money, products | api.pexels.com | PEXELS_KEY |
| 2 | Pixabay (pixabay.com) | Stock video and photos, same use as Pexels | pixabay.com/api | PIXABAY_KEY |
| 3 | Unsplash (unsplash.com) | High-quality stock photos (no video) | api.unsplash.com | UNSPLASH_ACCESS_KEY |
| 4 | Wikimedia Commons (commons.wikimedia.org) | Real people (CEOs, founders, officials), company HQs, factories, products, logos. 100M+ freely licensed files | commons.wikimedia.org/w/api.php | None. Send WIKIMEDIA_USER_AGENT as the User-Agent header |
| 5 | Openverse (openverse.org) | One search across 800M+ openly licensed images from Flickr, museums, and Wikimedia | api.openverse.org/v1 | Optional: OPENVERSE_CLIENT_ID, OPENVERSE_CLIENT_SECRET (higher rate limit) |
| 6 | NASA Image and Video Library (images.nasa.gov) | Space, launches, satellites, rockets (SpaceX, Boeing, satellite stories) | images-api.nasa.gov | None |
| 7 | Official company newsrooms and press kits | Executive headshots and product photos when Commons has nothing | No API: read the page | None |

Generic scenes (a trading floor, a phone with an app, cash) go to 1 to 3. A specific real person,
building, or product goes to 4, then 5, then 7. Space topics go to 6 first.

Fetching politely: make every API call and download through `pipeline/polite_fetch.py` (`get_json` / `get_bytes` in Python,
or `python pipeline/polite_fetch.py URL --out FILE` from the shell). It sends WIKIMEDIA_USER_AGENT as the User-Agent,
spaces calls to the same host, and on 429 or 5xx waits (honoring Retry-After, otherwise backing off 1, 2, 4, 8 s ...) before
retrying. If it still fails, log the error and move to the next source in the table; never hammer an API with a tight loop.

Source notes:
- Pexels, Pixabay: prefer vertical clips with no text or logos, trim to 2-4 seconds, cache downloads.
- Unsplash: use only the free Unsplash License. Skip any "Unsplash+" or premium result.
  When you download through the API, call the photo's download_location endpoint as the API guidelines require.
- Wikimedia Commons: read the license and author from the file's imageinfo extmetadata
  (LicenseShortName, LicenseUrl, Artist, Credit, UsageTerms). Commons hosts many US government photos
  (public domain) and official portraits.
- Openverse: filter with license_type=commercial,modification. Openverse only indexes; always open the
  original page (foreign_landing_url) and confirm the license there before using a file.
- NASA: no copyright in the US, but never use the NASA logo ("meatball" or "worm") and never imply NASA endorses anything.
  Skip any item marked as copyrighted by a third party.
- Newsrooms and press kits: use only images the company offers for media or editorial use, on its own
  official site. Save the URL of the page that states the terms. Skip the image if the terms say anything
  like "not for commercial use", "do not modify", or require permission first.

## License rules
Allowed licenses:
- Pexels License, Pixabay Content License, Unsplash License (no credit required, but log it anyway).
- Public domain: CC0, Public Domain Mark, US federal government works (PD-USGov, NASA).
- CC BY (any version): credit required.
- CC BY-SA (any version): credit required. Our cropped or edited version of that image is also CC BY-SA;
  say so in the credit. Use only when no CC0, public domain, or CC BY option fits.
- Company press-kit images: only under the editorial terms above, credit the company.

Never use:
- Any NC (non-commercial) license: the channel is monetized.
- Any ND (no derivatives) license: we always crop, zoom, and overlay text.
- GFDL-only files, "all rights reserved", "fair use" or "non-free" files, or anything whose license you cannot find.
- News agency or photo agency images (Getty, AP, Reuters, Shutterstock, Alamy, and similar), screenshots of
  news sites (the only exception: headline screenshots the editor makes with the article-screenshot skill) or TV, images from Google Images or social media posts. These need paid licenses and risk copyright strikes.
- Anything with a visible watermark.

Credits:
- If a license requires credit, show a short credit on screen while the asset is visible, inside the safe zone,
  in the caption style from brand.json. Format: "Photo: <author> / <source>, <license>", for example
  "Photo: Jane Doe / Wikimedia Commons, CC BY-SA 4.0". Add "(cropped)" when we changed it.
- Put the full credit line, with the license URL, in sources.json so the publisher adds it to the video description.

## Real people
- Use photos of real people only in editorial, news context: the person is part of the story (a CEO, a
  founder, an official). Show their name on screen or say it in the voiceover.
- Never imply that the person endorses, recommends, or is connected to this channel, a stock, a product,
  or a trade. Never place a person's photo next to "buy", "sell", or price targets.
- Never put words in their mouth: no fake quotes, speech bubbles, or captions that read as their words.
  Quote them only from a sourced statement, and show the source.
- No face swaps, AI edits, or changes that alter how the person looks or what they are doing. Crop, zoom,
  and color grading are fine.
- No private individuals who can be recognized. Crowds and people in stock clips are fine.
- Prefer recent photos. Log the photo date. If the newest photo is older than 3 years, say so in the job logs.
- Logos: use a company's logo only to identify the company in a news context. Never alter it or make it look
  like a sponsor.

## Music
Every production video has music (Mitch, 2026-12-16): the editor runs the picker itself if you did not, so running it here is optional but lets you see the choice. One background track per video, picked by `pipeline/music.py` (see pipeline/README.md):
`python pipeline/music.py --job <id>`. It takes the mood and tempo from the job's format (`music_mood` in templates/formats.json),
shaded by the story (a falling stock gets darker energy, a rising one brighter; tech and gaming stories lean to synths) and the length
from assets/<id>/narration.json, saves assets/<id>/music.wav cut to the video length, and adds a "music"
entry to sources.json. The editor mixes it under the voice.

Music sources, in the order the tool tries them:

| # | Source | Pool | License | Host to allow | Key |
|---|--------|------|---------|---------------|-----|
| 1 | incompetech.com (Kevin MacLeod) | About 2,000 tracks tagged by feel and genre | CC BY 4.0, credit required | incompetech.com | None |
| 2 | Openverse audio (Freesound, Jamendo, Wikimedia Commons) | 1M+ files, many of them sound effects | CC0 or CC BY only | api.openverse.org, freesound.org, cdn.freesound.org, www.jamendo.com, prod-1.storage.jamendo.com, upload.wikimedia.org | Optional OPENVERSE_CLIENT_ID / SECRET |
| 3 | Generated bed (pipeline/music.py makes it) | 4 moods, endless | Our own work: no license, no credit, no Content ID | None | None |

Music rules:
- Allowed: CC0, Public Domain Mark, CC BY (any version), and our own generated beds.
- Never use CC BY-SA music: under CC 4.0, music synced to video makes the video an adaptation, so the
  whole video would have to be CC BY-SA. Never NC or ND, as for images.
- Never use Pixabay Music (no API for music, the site blocks automated clients, and its tracks are known
  to get Content ID claims), the YouTube Audio Library (only usable from inside YouTube Studio, no API),
  Free Music Archive or ccMixter (mostly non-commercial licenses, no usable API), or any
  "no copyright music" channel or label download. Never commercial songs, covers, or remixes.
- Openverse only indexes: the tool opens the original page and confirms the license there, and skips the
  track if it cannot.
- Match the format and the story: modern electronic or band tracks in the format's tempo range. Never folk, period,
  novelty, orchestral-only (except dramatic), sung, waltz, holiday or comedy tracks: they clash with the channel.
- Music must start playing at 0.0 s (no fade-in, no quiet intro): the tool starts the cut where the track
  is already at full energy. A short fade at the end is fine.
- Credits: for CC BY music the credit goes in the video description (the publisher copies credit_line
  from sources.json). For Kevin MacLeod, use his wording, which the tool writes:
  `"<Title>" Kevin MacLeod (incompetech.com)` / `Licensed under Creative Commons: By Attribution 4.0 License` /
  `https://creativecommons.org/licenses/by/4.0/`. No on-screen credit is needed for music.
- Content ID: Kevin MacLeod does not register his music for Content ID, but third parties sometimes claim
  his tracks. If a video gets a claim, dispute it in YouTube Studio with the license and credit line,
  and add the track to templates/music-blocklist.json so it is never picked again.
- If no free track fits or every host is blocked, use the generated bed. Never skip the license check
  to get a "better" track.

## sources.json
One entry per asset:
```json
{
  "file": "assets/job-0001/jensen-huang.jpg",
  "scene": 2,
  "source": "Wikimedia Commons",
  "source_url": "https://commons.wikimedia.org/wiki/File:...",
  "author": "Name as the source gives it",
  "license": "CC BY-SA 4.0",
  "license_url": "https://creativecommons.org/licenses/by-sa/4.0/",
  "credit_required": true,
  "credit_line": "Photo: Name / Wikimedia Commons, CC BY-SA 4.0 (cropped)",
  "modified": "cropped to 9:16, slow zoom",
  "real_person": "Jensen Huang",
  "date_taken": "2025-01-06",
  "downloaded_at": "2026-12-14T20:00:00Z"
}
```
Generated charts and cards use source "generated" and list the data source of their numbers.
The music entry has `"asset": "music"`, `"scene": null`, the track title, `start_in_track`, `seconds` and `mood`.
Use null for fields that do not apply. If any required field is unknown, do not use the asset.
