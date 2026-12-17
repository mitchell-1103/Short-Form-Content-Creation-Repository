#!/usr/bin/env bash
# Keep the daily run's job state between GitHub Actions runs on the pipeline-state branch.
#   tools/state.sh restore   copy the saved state into this checkout
#   tools/state.sh save "message"   commit this checkout's state to pipeline-state and push
# Saved: jobs/job-*.json, data/ (topics, candidates, streaks), scripts/, and each job's
# assets/<id>/sources.json, cover.jpg and cover.json. Videos, clips and audio are not saved here
# (the MP4 is a workflow artifact). Secrets never are: .env and the YouTube files are not copied.
#
# Several runs can be active at once (one per video), so save writes back ONLY the files this run changed or
# added since its restore (a fingerprint list is kept at restore), on top of the newest branch. A push that loses
# the race fetches again and re-applies those files, so one video's run never overwrites another video's state.
set -euo pipefail
BRANCH=pipeline-state
DIR="${RUNNER_TEMP:-/tmp}/pipeline-state"
MANIFEST="${RUNNER_TEMP:-/tmp}/pipeline-state.restored"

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

state_files() {  # $1 dir: every saved file, relative to $1
  ( cd "$1" && {
      find jobs -maxdepth 1 -name 'job-*.json' 2>/dev/null
      find data -type f 2>/dev/null
      find scripts -maxdepth 1 -name 'job-*.json' 2>/dev/null
      find assets -mindepth 2 -maxdepth 2 -path 'assets/job-*' \( -name sources.json -o -name cover.jpg -o -name cover.json \) 2>/dev/null
    } | sort ) || true
}

changed_files() {  # files in this checkout that are new or differ from what restore brought in
  local f
  state_files . | while IFS= read -r f; do
    [ -n "$f" ] || continue
    if [ ! -f "$MANIFEST" ] || ! grep -qxF "$(sha1sum "$f" | cut -c1-40)  $f" "$MANIFEST"; then echo "$f"; fi
  done
}

case "${1:-}" in
  restore)
    checkout_state
    copy_state "$DIR" .
    git worktree remove -f "$DIR"
    state_files . | while IFS= read -r f; do [ -n "$f" ] && sha1sum "$f"; done > "$MANIFEST"
    echo "state restored"
    ;;
  save)
    msg=${2:-"Update job state"}
    mapfile -t CHANGED < <(changed_files)
    if [ "${#CHANGED[@]}" -eq 0 ]; then echo "state unchanged"; exit 0; fi
    printf 'saving %s\n' "${CHANGED[@]}"
    for i in 1 2 3 4 5; do
      checkout_state   # the newest branch, so other videos' saves since our restore are kept
      for f in "${CHANGED[@]}"; do mkdir -p "$DIR/$(dirname "$f")"; cp "$f" "$DIR/$f"; done
      [ -f "$DIR/README.md" ] || printf 'Job state for the daily Shorts run (tools/state.sh). Not code; do not merge.\n' > "$DIR/README.md"
      git -C "$DIR" add -A -f -- "${CHANGED[@]}" README.md
      if git -C "$DIR" diff --cached --quiet; then git worktree remove -f "$DIR"; echo "state unchanged"; exit 0; fi
      git -C "$DIR" -c user.name="shorts-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
        commit -q -m "$msg"
      if git -C "$DIR" push -q origin "HEAD:$BRANCH"; then git worktree remove -f "$DIR"; echo "state saved"; exit 0; fi
      git worktree remove -f "$DIR"
      echo "push lost a race with another run (try $i); fetching the newest state and trying again"
      sleep $((2 ** i))
    done
    echo "state NOT saved after 5 tries" >&2
    exit 1
    ;;
  *) echo "usage: tools/state.sh restore|save [message]" >&2; exit 2 ;;
esac
