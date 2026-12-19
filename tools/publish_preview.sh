#!/usr/bin/env bash
# Keep a preview mp4 in the "previews" GitHub release so the dashboard can play it (Mitch, 2026-12-19).
#   tools/publish_preview.sh <job-id> [mp4 path]     needs GH_TOKEN/GITHUB_TOKEN with contents: write
# One asset per job (preview-<job>.mp4); the newest KEEP (8) assets stay, older ones are deleted.
set -euo pipefail
JOB=${1:?job id}; MP4=${2:-output/$JOB.mp4}; TAG=previews; KEEP=${KEEP:-8}
REPO=${GITHUB_REPOSITORY:-mitchell-1103/Short-Form-Content-Creation-Repository}
export GH_TOKEN=${GH_TOKEN:-${GITHUB_TOKEN:?}}
[ -f "$MP4" ] || { echo "no $MP4"; exit 1; }
gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || gh release create "$TAG" -R "$REPO" --prerelease \
  --title "Dashboard previews" --notes "Preview mp4s made by the Make preview workflow, shown on the dashboard. Not uploaded to YouTube. Old ones are deleted automatically."
cp "$MP4" "/tmp/preview-$JOB.mp4"
gh release upload "$TAG" "/tmp/preview-$JOB.mp4" -R "$REPO" --clobber
gh api "repos/$REPO/releases/tags/$TAG" --jq '.assets|sort_by(.updated_at)|reverse|.[]|[.id,.name]|@tsv' | tail -n +$((KEEP+1)) | while IFS=$'\t' read -r id name; do
  echo "pruning $name"; gh api -X DELETE "repos/$REPO/releases/assets/$id" >/dev/null
done
echo "preview-$JOB.mp4 is on the dashboard"
