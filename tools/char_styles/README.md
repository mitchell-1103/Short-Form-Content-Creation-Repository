# char_styles (SAMPLES ONLY, not wired into the pipeline)
Code-drawn walking/explaining character clips (PIL + ffmpeg, free, no GPU).
- engine.py: pose + render + mp4 (niche-neutral)
- styles/*.json: look (palette, glow, motion): flat_vector, glow_sketch
- niches/*.json: words, numbers, prop (stocks.json)
Run: python tools/char_styles/engine.py <style> <niche> <outdir>  (about 2 min per clip)
New niche = copy niches/stocks.json, change words/series. New look = copy a styles/*.json.
Known sample flaws: walk-in leg crosses the left safe zone for ~1 s; sample tag touches the feet.
