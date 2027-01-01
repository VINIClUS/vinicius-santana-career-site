#!/usr/bin/env bash
# Runs headless Blender in the isolated profile, at most 2 processes at once.
# Usage: avatar/scripts/blender.sh [file.blend] --python script.py -- args
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export BLENDER_USER_RESOURCES="${BLENDER_USER_RESOURCES:-$root/avatar/work/blender_user}"
mkdir -p "$BLENDER_USER_RESOURCES" "$root/avatar/work/locks"
while true; do
  for slot in 1 2; do
    exec 9>"$root/avatar/work/locks/blender.$slot"
    if flock -n 9; then exec blender -b --python-exit-code 1 "$@"; fi
  done
  sleep 1
done
