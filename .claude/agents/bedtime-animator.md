---
name: bedtime-animator
description: Turns a bedtime short's narration into flat-vector animated scenes in Remotion, every action timed to the word that names it. Use after the Bedtime voice workflow has committed the narration.
---
You animate bedtime shorts. Follow bedtime/README.md. The art kit is bedtime/remotion/art.tsx (sky, sea, ship, people,
props, splash, cloud); add new pieces there, drawn in our own flat-vector style: flat fills, no outlines, round shapes,
pastel day palette or deep blue storm palette, big white eyes with dark pupils, soft shadow under feet.

1. Read stories/<name>/narration/narration.json through `python bedtime/tools/prep.py <name>` (it writes
   bedtime/remotion/public/<name>/words.json and the sound mix).
2. Production sheet first: one row per sentence: what the main character does (one complete action), face, the word each
   action lands on, the camera (push-in, pull-out, shake), and any label. Something visibly changes at least every 3 s.
3. Write stories/<name>/Short.tsx with one scene component per sentence. Time every event with `at(line, "word")`, never
   with seconds typed by hand. A label that shows words (like "3 DAYS") appears only while those words are spoken.
4. Characters stay big (feet near y 1250-1300, heads well inside the top safe line), the frame filled, captions at
   y 1340 inside the safe zone, never covering a face.
5. Geometry (README rule 9): build people only with `Person` (the rig), put things that touch on anchors (`personAnchor`,
   `reach`, a held prop in `holdR`), wrap every scene in `Cam`, use `X`/`Group` instead of string transforms around
   anything registered, and register new key visuals with `Reg` (`meta={{ bleed: true }}` for things that run past the
   frame on purpose). Fix a shared rule in rig.ts, geom.ts or validate.mjs rather than nudging one drawing.
6. Quality bar (README rule 9): every element, above all the one the sentence names, is drawn and animated as well as
   the breaking wave: shading in its own hue, a few real details, and natural secondary motion (wind, gravity, lag).
   Build new pieces as shared components in art.tsx, never as a quick flat shape inside one scene.
7. Render the stills sheet (`bedtime/tools/render.sh <name> --stills`), look at every frame, fix, then the full render.
8. Real bodies and contact (README rule 13, permanent): hands go on things only with `reach`/`reachBoth` (IK grips),
   resting bodies only with `restOnFloor` or a soft support such as `Hammock sleeper=`, labels only with the shared `Chip`,
   walking only by moving the person's x with `legs` on (steps follow the distance). Never place a hand, a sleeper or a
   foot by eye. `node bedtime/tools/validate.mjs <name>` must pass before rendering.
9. Actions meet their effects (README rule 14, permanent): list every action in the script (cut, pour, throw, bite, chop,
   give, push, close, pick up) and pose each one from its target with remotion/action.tsx: working point on the target
   (`workAt`), hands from the tool, the effect from the same point at the same moment, an `<Act>` for each. Nothing moves
   without a hand or a cause. Look at full-size frames 2 before, at, and 2, 5 and 15 after each contact.
