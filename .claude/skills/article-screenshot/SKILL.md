---
name: article-screenshot
description: Capture a cropped headline screenshot of a free-to-read news article from an approved outlet and lay it over the running scene as a small credited overlay. Used by the editor.
---
# Article headline screenshots

A real headline from the article a story comes from makes a Short feel grounded. We show it briefly while the
voiceover comments on it. We don't license these pages: we rely on fair use for commentary, so keep every use
small, credited and clearly part of our commentary. Fair use is a judgment, not a guarantee.

## When to use it
- Only when there is a relevant article: it must directly report the fact or event the scene talks about,
  for this company, and be recent (published within a few days of the event). If no approved outlet has one,
  don't use a screenshot at all: make the text headline card. Never use a loosely related article just to have one.
- When the voiceover talks about what one specific article reported, and that article has a URL
  (from the headlines in data/<id>/topic.json), usually during a "headline card" or "price chart" scene.
- At most 2 screenshots per video, each on screen for 3 seconds or less.
- The voiceover must explain or react to the headline, not just read the article out.
- The article must be free to read in a normal browser: no paywall, login or app wall.
- Only from approved outlets in `templates/screenshot-sources.json`. The tool refuses any other site, and also a
  page that redirects to one. Only Mitch adds or removes outlets: never edit that list yourself. If the best
  article is from an unlisted outlet, make a text headline card and note the outlet in the job logs so Mitch can decide.

## How
```
python pipeline/article_shot.py --job <id> --scene <n> --url <article URL> --overlay
```
This saves `assets/<id>/article-<headline>.png` (just the headline block, cropped tight) and `...-overlay.png`,
and logs it in `assets/<id>/sources.json`. The overlay is a transparent 1080x1920 layer: only a compact white
headline panel at the top of the safe zone, with "Source: <outlet>, <date>" inside it, and a solid band of the
background color right behind it so any text it covers is hidden, not cut in half. Everything below stays clear.

Lay the overlay over whatever is playing (the price chart, a stock clip) while the voiceover talks about the
headline. Slide or pop it in with the normal 0.15-0.25 s transition, keep it up 3 s or less, then take it off.
Never make a separate full-screen scene for it: no filler space.

If it prints `no screenshot: ...` (exit code 2), make the usual text headline card instead and put the reason
in the job logs. Common reasons:
- A cookie banner, sign-up box or paywall covers the headline.
- The site blocks bots.
- The cloud proxy blocks the host. The message names the host to add to the environment's allowed domains.

## Never
- Never close banners, log in, use archive or cache copies, reader modes or tricks to get past a paywall or block.
- Never show article body text or the article's photos. The tool hides photos in the capture; check the PNG anyway.
  News photos are usually agency images (Getty, AP, Reuters).
- Never edit the headline's words, blur parts of it, or crop it so it means something else.
- Never use a screenshot from social media, TV, or another creator's video.

## Credit and review
- The on-screen credit is inside the overlay panel. Add the `credit_line` and the article URL from sources.json to the
  video description (the publisher reads sources.json).
- Mitch sees the screenshot when he reviews the whole video in the dashboard. Nothing extra to approve.
- If an outlet complains or files a claim, remove that outlet's screenshots from future videos and note it in memory.
