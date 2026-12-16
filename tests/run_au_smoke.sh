#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
repo=${RETROPLUG_REPO:-$root/../../RetroPlugMac}
source_json=${1:?usage: run_au_smoke.sh project.json rom.gb [RetroPlugMac.component]}
rom=${2:?usage: run_au_smoke.sh project.json rom.gb [RetroPlugMac.component]}
repo=$(cd "$repo" && pwd)
source_json=$(cd "$(dirname "$source_json")" && pwd)/$(basename "$source_json")
rom=$(cd "$(dirname "$rom")" && pwd)/$(basename "$rom")
mkdir -p "$root/build"
out="$root/build"

real_home=$(cd "$HOME" && pwd -P)
if [[ -n "${CFFIXED_USER_HOME:-}" ]]; then
  mkdir -p "$CFFIXED_USER_HOME"
  requested_home=$(cd "$CFFIXED_USER_HOME" && pwd -P)
else
  requested_home=
fi
if [[ "$requested_home" == "$real_home" ]]; then
  CFFIXED_USER_HOME=$(mktemp -d "$out/au-home-smoke.XXXXXX")
elif [[ -n "$requested_home" ]]; then
  CFFIXED_USER_HOME=$requested_home
else
  mkdir -p "$out/au-home-smoke"
  CFFIXED_USER_HOME=$(cd "$out/au-home-smoke" && pwd -P)
fi
export CFFIXED_USER_HOME
echo "Using isolated AU test home: $CFFIXED_USER_HOME"

python3 - "$source_json" "$rom" "$out/mgb-smoke.json" <<'PY'
import json, pathlib, sys
src, rom, dst = sys.argv[1:]
data = json.loads(pathlib.Path(src).read_text())
def replace(obj):
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == 'romPath': obj[key] = str(pathlib.Path(rom).resolve())
            else: replace(value)
    elif isinstance(obj, list):
        for value in obj: replace(value)
replace(data)
pathlib.Path(dst).write_text(json.dumps(data, indent=2) + '\n')
PY
clang++ -std=c++17 -arch arm64 -O2 "$repo/tests/AuStateSmokeTest.cpp" \
  -o "$out/AuStateSmokeTest" -framework AudioToolbox -framework CoreFoundation
"$out/AuStateSmokeTest" "$out/mgb-smoke.json" "$out/mgb-saved.zip" "${@:3}"
