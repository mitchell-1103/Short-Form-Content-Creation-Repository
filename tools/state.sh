#!/usr/bin/env bash
# Keep the daily run's job state between GitHub Actions runs on the pipeline-state branch.
#   tools/state.sh restore   copy the saved state into this checkout
#   tools/state.sh save "message"   commit this checkout's state to pipeline-state and push
# Saved: jobs/job-*.json, data/ (topics, candidates, streaks), scripts/, and each job's
# assets/<id>/sources.json, cover.jpg and cover.json. Videos, clips and audio are not saved here
# (the MP4 is a workflow artifact). Secrets never are: .env and the YouTube files are not copied.
set -euo pipefail
BRANCH=pipeline-state
DIR="${RUNNER_TEMP:-/tmp}/pipeline-state"

checkout_state() {
  rm -rf "$DIR"
  if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
    git fetch -q --depth 1 origin "$BRANCH"
    git worktree add -q -f "$DIR" FETCH_HEAD
    git -C "$DIR" checkout -q -B "$BRANCH"
  else
    git worktree add -q -f --detach "$DIR"
    git -C "$DIR" checkout -q --orphan "$BRANCH"
    git -C "$DIR" rm -rq --cached . >/dev/null 2>&1 || true
    find "$DIR" -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +
    printf 'Job state for the daily Shorts run (tools/state.sh). Not code; do not merge.\n' > "$DIR/README.md"
  fi
}

copy_state() {  # $1 from, $2 to
  local from=$1 to=$2
  mkdir -p "$to/jobs" "$to/data" "$to/scripts"
  find "$from/jobs" -maxdepth 1 -name 'job-*.json' -exec cp {} "$to/jobs/" \; 2>/dev/null || true
  [ -d "$from/data" ] && cp -R "$from/data/." "$to/data/"
  [ -d "$from/scripts" ] && find "$from/scripts" -maxdepth 1 -name 'job-*.json' -exec cp {} "$to/scripts/" \;
  if [ -d "$from/assets" ]; then
    for d in "$from"/assets/job-*; do
      [ -d "$d" ] || continue
      id=$(basename "$d"); mkdir -p "$to/assets/$id"
      for f in sources.json cover.jpg cover.json; do [ -f "$d/$f" ] && cp "$d/$f" "$to/assets/$id/"; done
    done
  fi
  return 0
}

case "${1:-}" in
  restore)
    checkout_state
    copy_state "$DIR" .
    git worktree remove -f "$DIR"
    echo "state restored"
    ;;
  save)
    msg=${2:-"Update job state"}
    checkout_state
    copy_state . "$DIR"
    git -C "$DIR" add -A -f jobs data scripts assets README.md 2>/dev/null || git -C "$DIR" add -A -f .
    if git -C "$DIR" diff --cached --quiet; then echo "state unchanged"; git worktree remove -f "$DIR"; exit 0; fi
    git -C "$DIR" -c user.name="shorts-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
      commit -q -m "$msg"
    for i in 1 2 3 4; do git -C "$DIR" push -q origin "HEAD:$BRANCH" && break; sleep $((2 ** i)); done
    git worktree remove -f "$DIR"
    echo "state saved"
    ;;
  *) echo "usage: tools/state.sh restore|save [message]" >&2; exit 2 ;;
esac
