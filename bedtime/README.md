# Bedtime story shorts

Vertical 9:16 cartoon story shorts (1080x1920, 30 fps, about 50-58 s after the speed-up): an original fable told big around
one thing that is really true, drawn in a bright flat-vector style (pastel skies, round shapes, big expressive eyes),
narrated by the free Chatterbox voice, with word-by-word captions. Everything is free: our own code-drawn art, an MIT
voice, our own generated music and sound.

The method comes from the free **cartoon-shorts-kit** (MIT, github.com/WinkLore/cartoon-shorts-kit, copy in `kit/`):
idea test, script formula, one row per sentence, timing from the voice's word times, checks before the render.
Its 3D look is replaced by flat 2D vector art (drawn in SVG and rendered by Remotion), which renders on a normal CPU.

## The rules (Mitch, 2026-12-20, permanent, every bedtime short)
1. **Dopamine loop** (the story strategy), in this order:
   - **Stakes + hook together.** Stakes are three things: a character someone can root for, something at risk, and
     urgency. Sentence 1 shows the strange action ("He + past-tense verb + object"), sentence 2 opens "You see," and says
     what is at risk and why now.
   - **The big question.** Just enough context that the viewer asks "how?" or "will it work?". Someone mocks the hero
     before 40 % so the viewer takes a side.
   - **The head fake.** Go against what the viewer expects: at 35-45 % the plan seems to fail ("And nothing happens.").
   - **The rehook.** "Then... Then... Then..." escalation, the question said aloud in 2-9 words ("But how?"), then the
     real answer from inside at 60-75 %.
   - Ending: one image that pays off the hook, no moral, and the last frame matches the first so the short loops.
2. **The kit's script numbers** (`kit/references/script.md`): 205-235 words, 14-21 sentences, mostly narrator (at most
   4 character lines of 10 words), present tense after sentence 1, one big exaggeration, a plant and payoff, a real
   mechanism checked in two sources, no dates, no real people's names, no call to action, no moral.
3. **Stranger test** for the hook (from the main channel's rules): someone who hears only sentence 1 knows who did what,
   and wants to keep watching. Plain everyday words; no sailor or science jargon without a few-word explanation.
4. **Text and audio match what is on screen at every moment.** Every scene starts on its sentence's first word; every
   action lands on the word that names it (times from the voice, never guessed); captions show exactly the words being
   spoken; any other on-screen word (a label like "3 DAYS") appears only while it is being said.
5. **Safe zones** (templates/brand.json): nothing important outside top 250 px, bottom 538 px, left 65 px, right 151 px.
   Characters and props big, the screen filled, no text on same-coloured text.
6. **Speed**: the finished video plays 1.13x (templates/brand.json `final_speed.factor`), applied once at the very end
   (picture and sound together, pitch kept), so everything stays in sync.
7. **Voice**: Chatterbox's own built-in voice (MIT, free for commercial use; no cloned reference, default expressiveness 0.5 and pacing 0.5, chosen 2026-12-25 for a realistic storyteller),
   every sentence checked by Whisper word by word, no clipped first or last sound. Never a paid voice, never a silent
   switch to another voice.
8. **Sound balance** (Mitch, 2026-12-25): the voice is always clearly on top. Music is quiet but must be heard (13 LU under
   the voice, ducked only a little), one-shot effects 16 LU under the voice, rain and sea beds 22 LU under. `prep.py`
   prints every stem's loudness; check it. Music is our own score on real recorded CC0 instruments (`tools/score.py`,
   `stories/<name>/music.json`: moods that change on the story's turning words).
9. **Clean art, also in motion** (Mitch, 2026-12-25): no part may look misaligned: beards, hair and hat edges are clipped to
   the face outline, the upper body moves as one piece, shoes turn with legs, hands touch what they hold or push. Check
   frame strips at 0.2 s around every action, not only stills.
10. **No repeated wording**: no two sentences in a row start with the same word, no word used as a crutch ("Then...
   Then... Then..."); write it the way a great human storyteller would say it out loud.
11. **Originality**: every character, set and story is our own. Never copy another channel's characters, frames, scripts or
   a famous character's look (no recreations of film heroes).

## How a short is made
1. `bedtime-story-writer` agent: idea table, then `stories/<name>/script.json` (one sentence per scene).
2. Push the script to the `bedtime-shorts` branch: the **Bedtime voice** workflow speaks it and commits
   `stories/<name>/narration/` (narration.wav and narration.json with exact word times).
3. `bedtime-animator` agent: `stories/<name>/Short.tsx`, one scene per sentence, every action keyed to a word with `at()`.
4. `python bedtime/tools/prep.py <name>` writes the word times, the score (`tools/score.py`, needs a clone of
   github.com/lemomo-ai/lemo-opuscar for its MIT sampler, with `sh tools/fetch.sh instruments vsco2ce` and `vcsl` run
   there once) and the sound mix; `bedtime/tools/render.sh <name>` renders,
   speeds up 1.13x and writes `out/<name>.mp4`.
5. `bedtime-reviewer` agent checks the stills and the finished video before Mitch sees it.
