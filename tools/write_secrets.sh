#!/usr/bin/env bash
# Write the run's .env and YouTube files from GitHub secrets passed in as environment variables.
# Prints only whether each one is set, never a value. Files are readable by this user only.
set -euo pipefail
umask 077
: > .env
for k in FINNHUB_KEY UNSPLASH_ACCESS_KEY PIXABAY_KEY PEXELS_KEY WIKIMEDIA_USER_AGENT \
         OPENVERSE_CLIENT_ID OPENVERSE_CLIENT_SECRET ELEVENLABS_API_KEY; do
  v="${!k:-}"
  if [ -n "$v" ]; then printf '%s=%s\n' "$k" "$v" >> .env; echo "$k: set"; else echo "$k: not set"; fi
done
if [ -n "${YOUTUBE_CLIENT_SECRET_JSON:-}" ]; then printf '%s' "$YOUTUBE_CLIENT_SECRET_JSON" > client_secret.json; echo "YOUTUBE_CLIENT_SECRET_JSON: set"; else echo "YOUTUBE_CLIENT_SECRET_JSON: not set"; fi
if [ -n "${YOUTUBE_TOKEN_JSON:-}" ]; then printf '%s' "$YOUTUBE_TOKEN_JSON" > token-youtube.json; echo "YOUTUBE_TOKEN_JSON: set"; else echo "YOUTUBE_TOKEN_JSON: not set"; fi
