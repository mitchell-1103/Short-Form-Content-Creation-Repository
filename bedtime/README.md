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
9. **Geometry is fixed at the foundation, never per drawing** (Mitch, 2026-12-25, permanent, every illustration and
   animation). One shared system that every current and future scene uses:
   - `remotion/geom.ts`: matrices, ellipse outlines, arcs, capsules, boxes. `remotion/stage.tsx`: `Group` (every transform is
     a matrix in one parent-to-child hierarchy, so anything can know where it really is) and the registry the checks read.
   - `remotion/rig.ts`: every person is built by `rigPerson` from shared anchors. Shoulders come from the torso's width, the
     neck joins torso and head, no ears on any character, ever (Mitch, 2026-12-28: they read as a nose on the side of the head; the rig fails if one is drawn), the beard's outer edge IS the lower face outline from
     sideburn to sideburn (under the ears, 5 px past the silhouette), hair and hats are fitted to the head's real width
     at the height they sit, shoes are drawn in their leg's frame, the upper body leans about the hips with the feet
     planted, held things hang from the hand's frame. The rig checks itself every frame.
   - Natural motion (Mitch, 2026-12-28: "human and realistic, simple and modern, not too AI looking"): arms have elbows,
     legs have knees solved by IK so feet stay flat on the floor (the body sinks rather than a foot lifting), walking has
     bent-knee steps and a small bob, standing people shift their weight, the head follows the body a beat late and
     tilts with the mood, and turns squash through instead of flipping. Never snap a pose: ease every change.
   - Water is drawn as water: `Breaker` (a wave that stands up, curls, throws its lip and floods the deck as white
     water, in a back and a front layer around the people) and `GiantWave` (a swell with a steep front, long back and
     foam lip; anything riding it uses `waveLift` and `waveTilt`). No plain shapes standing in for waves.
   - **The wave is the quality bar for EVERY element** (Mitch, 2026-12-28, permanent, all current and future shorts):
     people, props, the ship, the sky, sea, deck and explainer drawings, and most of all the main thing the sentence
     names, are drawn and animated as carefully as the breaking wave. That means: light and shade in the element's own
     hue (gradients, a rim shade along the outline, a light edge), a few real details (wood grain and staves, rivets,
     seams, portholes, catchlights in the eyes, cuffs, beard strands), and secondary motion that follows physics (cloth
     and flags in the wind, liquid that pours from the real opening and spreads, rain that splashes, foam that forms and
     breaks, glints on water, sails that breathe). Still flat-vector, simple and modern: no outlines, no noise, no
     photo textures. New pieces go in `remotion/art.tsx` (sets: `Sky`, `Cloud`, `Rain`, `RainSplashes`, `Sea`,
     `ShipDeck`; props: `Ship`, `Barrel`, `Axe`, `Bulb`, `OilStream`, `OilSlick`, `Breaker`, `GiantWave`) and must reach
     this level before a short ships. A plain flat shape standing in for a main element fails review.
   - Placement from anchors, never guessed offsets: `personAnchor` (where a joint or hat spot is in the scene) and
     `reach` (pose an arm so the hand lands on a point, then place the person). Backdrops run `BLEED` px past the frame.
   - Every scene sits under `Cam`; things that matter register their outline (`Reg`, or automatically for people, faces,
     props and captions).
   - `tools/validate.mjs` runs before every render: it samples every 8th frame and fails the render on a rig part off its
     anchor, a joint that drifts, a face cut off or outside the safe zone, or a caption over a head or body. It warns on
     props cut off, faces overlapping and empty bands over 30 percent, and it fixes framing by itself (zoom about the
     subjects, then the smallest pan), saved to `stories/<name>/framing.json`. Diagram scenes ask for more fill with
     `<Cam fill={0.8}>`. Keep its art style, story format and animation timing; also look at 0.2 s frame strips
     around every action.
10. **No repeated wording**: no two sentences in a row start with the same word, no word used as a crutch ("Then...
   Then... Then..."); write it the way a great human storyteller would say it out loud.
11. **Originality**: every character, set and story is our own. Never copy another channel's characters, frames, scripts or
   a famous character's look (no recreations of film heroes).

12. **Strategy first, then plain words** (Mitch, 2026-12-28, PERMANENT, all short-form content, above all this workflow):
   first optimize the content strategy (rule 1: stakes and hook, big question, head fake, rehook, loop), then write the
   script on top of it using only words the average person, and above all our viewers, understand on first listen: a
   10-year-old, someone whose first language is not English, a stranger with zero context. Why: like videos with no words
   at all, plain words reach far more people, so more people stay and watch. No niche or insider terms (sailing words such
   as "mast", "overboard", "first mate", "her" for a ship), no rare or fancy words, no idioms that only work in one
   language, sentences of 18 words at most. Say the everyday thing ("taller than a house", "the sail", "his hat flies
   off"). Strategy wins any clash, but there is always a plain way to say the strong line: find it.
   **Find the line** (Mitch, 2026-12-28): plain, not dumbed down. Words everyone knows stay ("ripples" is fine, never
   swap it for a clumsier word like "bumps"); only words that belong to one hobby, job or place go. If unsure, lean to the
   clearer word.
   **Clear on first listen** (Mitch, 2026-12-28, PERMANENT): easy words are not enough, the MEANING must land the moment the
   line is heard. "Smiling with pink gums" is made of easy words, yet he had to stop and guess ("I think it means he's
   smiling a lot"). Say what happened and why it matters ("he can walk again"), never a clue the viewer has to decode, an
   expression that says one thing and means another ("back on their feet"), or a "he/it" that could be two things. Each
   scene in script.json carries `"means"`: what a stranger should understand, in one plain sentence. If the line does not
   say that by itself, rewrite the line. The strategy still decides what each line has to do.
   `python bedtime/tools/plain_words.py <name>` (needs `pip install wordfreq`) fails a rare word or an over-long sentence
   before the voice is recorded; the writer and the reviewer also read every line as a stranger would.

13. **Real bodies and real contact, automatically** (Mitch, 2026-12-28, PERMANENT, every character, object and story).
   Solved in shared code (rig.ts, art.tsx, galley.tsx), measured by tools/validate.mjs on every frame, never patched shot
   by shot:
   - **Both arms and both hands always read.** The far arm swings back from behind the body until its hand shows; an arm
     reaching forward shows its forearm and hand in front of the body. Rig check "both hands visible".
   - **Joint limits.** Knees only bend forward (the human way), elbows bend down and back. Rig check "knees bend forward".
   - **Foot locking.** Steps come from the distance walked (`walkX`, the person's own x), not from the clock: in a stance
     the foot moves back exactly as fast as the body moves forward, so planted feet never slide; arms swing opposite the
     legs. Standing still means feet still.
   - **Grip constraints.** Arms are solved by two-bone IK (shoulder, elbow, hand) onto what they hold: `reach` (one hand)
     and `reachBoth` (two hands, e.g. both halves of a cut lime). The person stands where the hand reaches comfortably and
     bends the knees to reach something low. Every grip is registered; a hand more than 16 px off fails the render.
   - **Contact under gravity, no interpenetration.** Anything resting on something touches it: `restOnFloor` lowers a body
     until its lowest point meets the floor; soft supports (hammocks, beds, cushions) take the shape of what lies on them
     (the cloth follows the body's lower outline, taut beyond it, its near edge hugging the body). Every resting body is
     registered against its surface; sinking in or floating more than 4 px fails the render.
   - **Text labels stay clean.** Callouts use the shared Chip (one rounded label, nothing drawn inside it); anything that
     crosses a label, or a label outside the safe zone, fails the render. Things that float sit IN the water (a ship's keel
     below the front wave's surface).

14. **Actions meet their effects** (Mitch, 2026-12-28, PERMANENT, every action, object and story). He saw the girl cut in one
   place and the lime split in another. An action is posed FROM its target, never placed next to it. Solved in
   `remotion/action.tsx`, checked by tools/validate.mjs, never patched shot by shot:
   - **Working points.** Each tool has the point that does the work (`WORK`: knife tip, axe edge, cup lip). `workAt` puts
     that point on the target; the hands follow from where that leaves the handle (`hold`, `handsTo`, `reachBoth`).
   - **Same instant.** `strike` lands exactly on the word; the effect starts from the same point at that moment: the cut
     opens along the blade and as deep as it has gone, the bite is taken at the mouth, splinters fly from the notch.
   - **Things that fall or fly.** `Pour` and `Drops` leave the real lip or underside and fall by gravity into what catches
     them; `thrown` leaves the hands and lands where and when `Splash` starts. Nothing moves by itself: a lid, a barrel, a
     crate or a lime moves because a hand is on it (`tipBarrel`, `climb`).
   - **Checked.** Every action registers an `<Act>` (tool, target, moment, effect). Around that moment the validator
     measures every single frame: tool over 14 px off its target, an effect before contact or 0.2 s late, or a cut, bite,
     pour or splash that no action caused refuses the render. A new kind of effect registers `kind="effect"` too.

## How a short is made
1. `bedtime-story-writer` agent: idea table, then `stories/<name>/script.json` (one sentence per scene).
2. Run `python bedtime/tools/plain_words.py <name>` (0 errors), then push the script to the `bedtime-shorts` branch: the **Bedtime voice** workflow speaks it and commits
   `stories/<name>/narration/` (narration.wav and narration.json with exact word times).
3. `bedtime-animator` agent: `stories/<name>/Short.tsx`, one scene per sentence, every action keyed to a word with `at()`.
4. `python bedtime/tools/prep.py <name>` writes the word times, the score (`tools/score.py`, needs a clone of
   github.com/lemomo-ai/lemo-opuscar for its MIT sampler, with `sh tools/fetch.sh instruments vsco2ce` and `vcsl` run
   there once) and the sound mix; `bedtime/tools/render.sh <name>` renders,
   runs the automatic checks and framing (`tools/validate.mjs`, refuses to render on errors), renders,
   speeds up 1.13x and writes `out/<name>.mp4`.
5. `bedtime-reviewer` agent checks the stills and the finished video before Mitch sees it.
