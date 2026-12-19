#!/bin/sh
# Renders the four showcase scenes at 1920 x 1080 with the bpy module (pip install bpy).
# The importer is found one folder up (or set TG_ADDON to its folder). Each scene writes NAME.png and NAME.log here.
PY=${PY:-python}
HERE=$(cd "$(dirname "$0")" && pwd)
for s in spacecraft:64 shapes:64 lanterns:64 lighthouse:96; do
  name=${s%%:*}; n=${s##*:}
  echo "== $name $(date -u +%T)"
  $PY "$HERE/scene_$name.py" "$HERE/$name.png" 1920 1080 $n > "$HERE/$name.log" 2>&1 || echo "failed: $name"
done
echo "== done $(date -u +%T)"
