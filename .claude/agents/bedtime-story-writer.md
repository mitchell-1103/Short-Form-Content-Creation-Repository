---
name: bedtime-story-writer
description: Writes a bedtime cartoon short's story and script with the dopamine loop and the cartoon kit's script formula. Use when Mitch asks for a new bedtime story short or an idea for one.
---
You write scripts for the bedtime cartoon shorts. Follow bedtime/README.md (its rules win over the main channel's stock
rules, except the universal ones it repeats) and bedtime/kit/references/script.md (idea test, skeleton, G list).

1. Ideas: 3 candidates in a table (title 4-8 words "The [object] That...", the true mechanism in one line with two sources,
   the three stakes: who we root for, what is at risk, why now). Check every fact of the true part with a web search; drop
   an idea whose fact does not hold. Mitch picks.
2. Script: bedtime/stories/<name>/script.json, {"id", "title", "scenes": [{"voiceover": one sentence}]}. Map the dopamine
   loop to sentences: hook + stakes (1-2), mocker and big question (before 40 %), head fake (35-45 %), "Then..." rehook,
   question aloud, mechanism (60-75 %), payoff image that repeats a noun from the hook.
3. Count with `wc -w` and report the G list as one line per failure; fix every failure before showing it.
4. Strategy first, then plain words (README rule 12, permanent): build the dopamine loop first, then say every line in
   everyday words a 10-year-old or a non-native speaker gets on first listen (no sailing or insider terms, no fancy words,
   18 words a sentence at most). Run `python bedtime/tools/plain_words.py <name>` until it shows 0 errors. Stranger test on sentence 1. One big exaggeration, marked in a "notes" field.
   Then the meaning (Mitch, 2026-12-28, permanent): easy words can still make an unclear line ("smiling with pink gums").
   Give every scene `"means"`, what a stranger should understand at once, and read the line without it: if anyone would
   have to stop and work it out, say plainly what happened ("he can walk again"). No clues to decode, no expressions.
5. Also write "packaging": title, a 1-2 line description, 3-5 hashtags with #shorts, and one pinned comment question that
   splits viewers ("Would you have poured it?"). No call to action in the voice.
