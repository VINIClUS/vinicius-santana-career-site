#!/usr/bin/env bash
# Rebuilds the rig and every library clip for a body, then checks everything. Stops at the first failure.
# Usage: avatar/motion/rebuild.sh BODY.blend [--freeze]     (BODY has its body_maps.npz beside it)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
body="${1:?usage: rebuild.sh BODY.blend [--freeze]}"; shift
blender() { avatar/scripts/blender.sh --python "$@"; }
build=avatar/work/motion/build
looped=(walk_relaxed_inplace idle_relaxed typing_seated)
clips=("${looped[@]}" wave_right)
# only a freeze may rewrite the versioned skeleton; a provisional one stays in the build folder
skeleton="$build/skeleton.json"
case " $* " in *" --freeze "*) skeleton=avatar/data/skeleton.json ;; esac

blender avatar/scripts/rig.py -- --body "$body" --skeleton "$skeleton" "$@"
for clip in "${clips[@]}"; do blender avatar/scripts/retarget.py -- --clip "$clip" --preview; done
# the untouched retarget has to fail, otherwise the checks are not measuring anything
blender avatar/scripts/retarget.py -- --clip walk_procedural --raw
if blender avatar/scripts/motion_check.py -- --skeleton "$skeleton" --clip "$build/walk_procedural_raw"; then
  echo "raw retarget passed the checks: the checker is broken" >&2; exit 1
fi
blender avatar/scripts/motion_check.py -- --skeleton "$skeleton" --self-test --write --clip "${clips[@]/#/avatar/motion/}"
node avatar/scripts/validate_glb.mjs "$build/avatar.glb" avatar/motion/*/clip.glb \
  --skeleton "$skeleton" --clips "$(IFS=,; echo "${clips[*]}")" --loop "$(IFS=,; echo "${looped[*]}")"
blender avatar/scripts/rig.py -- --control
rm -f avatar/motion/*/*.blend1
echo "REBUILD OK"
