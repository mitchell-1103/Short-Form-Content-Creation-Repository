#!/usr/bin/env bash
# bedtime/tools/render.sh <story> [--stills]
# Renders the story at 1080x1920, 30 fps, then plays it 1.13x (templates/brand.json final_speed.factor) once, at the very
# end: picture setpts and sound atempo together (pitch kept), so captions, actions and voice stay in sync.
set -euo pipefail
cd "$(dirname "$0")/.."
id="$1"; shift || true
[ -d node_modules ] || npm install --no-audit --no-fund -s
if [ "${1:-}" = "--stills" ]; then
  rm -rf "out/$id/stills"; node tools/stills.mjs "$id"
  ffmpeg -loglevel error -y -pattern_type glob -i "out/$id/stills/f*.png" -vf "scale=216:384,tile=7x3" -frames:v 1 "out/$id/sheet.png"
  echo "out/$id/sheet.png"; exit 0
fi
# automatic visual checks and framing fixes first: the render is refused if any error remains
node tools/validate.mjs "$id"
factor=$(python3 -c "import json;print(json.load(open('../templates/brand.json'))['final_speed']['factor'])")
browser=(); [ -x /usr/bin/google-chrome ] && browser=(--browser-executable=/usr/bin/google-chrome)
npx remotion render remotion/index.ts "$id" "out/$id/raw.mp4" --public-dir=remotion/public --concurrency=4 \
  --timeout=120000 --log=error "${browser[@]}"
ffmpeg -loglevel error -y -i "out/$id/raw.mp4" -filter_complex "[0:v]setpts=PTS/${factor},fps=30[v];[0:a]atempo=${factor}[a]" \
  -map "[v]" -map "[a]" -c:v libx264 -preset medium -crf 18 -pix_fmt yuv420p -c:a aac -b:a 192k -movflags +faststart "out/$id.mp4"
echo "out/$id.mp4 ($(ffprobe -v error -show_entries format=duration -of csv=p=0 "out/$id.mp4") s, ${factor}x)"
