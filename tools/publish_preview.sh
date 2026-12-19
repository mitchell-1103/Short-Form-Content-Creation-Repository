#!/usr/bin/env bash
# Keep a preview mp4 in the "previews" GitHub release so the dashboard can play it (Mitch, 2026-12-19).
#   tools/publish_preview.sh <job-id> [mp4 path] [built-at ISO time]     needs GH_TOKEN/GITHUB_TOKEN with contents: write
# Per job: preview-<job>.mp4 (720x1280, small, faststart so it starts playing at once) and preview-<job>.jpg (poster
# frame). The asset label holds the real build time (ISO), which the dashboard shows. The newest KEEP (8) jobs stay.
set -euo pipefail
JOB=${1:?job id}; MP4=${2:-output/$JOB.mp4}; BUILT=${3:-$(date -u +%Y-%m-%dT%H:%M:%SZ)}; TAG=previews; KEEP=${KEEP:-8}
REPO=${GITHUB_REPOSITORY:-mitchell-1103/Short-Form-Content-Creation-Repository}
export GH_TOKEN=${GH_TOKEN:-${GITHUB_TOKEN:?}}
[ -f "$MP4" ] || { echo "no $MP4"; exit 1; }
gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || gh release create "$TAG" -R "$REPO" --prerelease \
  --title "Dashboard previews" --notes "Preview mp4s made by the Make preview workflow, shown on the dashboard. Not uploaded to YouTube. Old ones are deleted automatically."
T=$(mktemp -d)
# a light copy for the phone: 720x1280, crf 28, moov atom first (plays before it has downloaded), audio kept
ffmpeg -v error -y -i "$MP4" -vf "scale=720:1280:flags=lanczos" -c:v libx264 -preset veryfast -crf 28 -pix_fmt yuv420p \
  -c:a aac -b:a 96k -movflags +faststart "$T/preview-$JOB.mp4"
ffmpeg -v error -y -ss 1.0 -i "$T/preview-$JOB.mp4" -frames:v 1 -q:v 4 "$T/preview-$JOB.jpg"
ls -la "$T" | tail -n +2
gh release upload "$TAG" "$T/preview-$JOB.mp4#$BUILT" "$T/preview-$JOB.jpg#$BUILT" -R "$REPO" --clobber
gh api "repos/$REPO/releases/tags/$TAG" --jq '.assets[]|select(.name|endswith(".mp4"))|[.updated_at,.id,.name]|@tsv' | sort -r | tail -n +$((KEEP+1)) | while IFS=$'\t' read -r _ id name; do
  echo "pruning $name"; gh api -X DELETE "repos/$REPO/releases/assets/$id" >/dev/null
  pid=$(gh api "repos/$REPO/releases/tags/$TAG" --jq ".assets[]|select(.name==\"${name%.mp4}.jpg\")|.id"); [ -z "$pid" ] || gh api -X DELETE "repos/$REPO/releases/assets/$pid" >/dev/null
done
echo "preview-$JOB.mp4 is on the dashboard (built $BUILT)"
