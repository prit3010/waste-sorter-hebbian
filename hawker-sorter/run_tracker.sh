#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"
while true; do
  echo "[supervisor] Starting realtime_tracker.py at $(date -Iseconds)"
  .venv/bin/python realtime_tracker.py "$@"
  code=$?
  echo "[supervisor] realtime_tracker.py exited ($code); restarting in 2s..."
  sleep 2
done
