#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
audio_review=${AUDIO_REVIEW_REPO:-${RETROPLUG_REPO:-$root/../../RetroPlugMac}}
project=${1:?usage: run_au_restore_wait.sh project.json ROM.gb [component.bundle]}
rom=${2:?usage: run_au_restore_wait.sh project.json ROM.gb [component.bundle]}
audio_review=$(cd "$audio_review" && pwd)
bundle=${3:-$audio_review/build/au-clt-release/RetroPlugMac.component}
project=$(cd "$(dirname "$project")" && pwd)/$(basename "$project")
rom=$(cd "$(dirname "$rom")" && pwd)/$(basename "$rom")
if [[ ! -e "$bundle" ]]; then echo "missing AU bundle: $bundle" >&2; exit 2; fi
bundle=$(cd "$(dirname "$bundle")" && pwd)/$(basename "$bundle")
mkdir -p "$root/build"
real_home=$(cd "$HOME" && pwd -P)
if [[ -n "${CFFIXED_USER_HOME:-}" ]]; then
  mkdir -p "$CFFIXED_USER_HOME"
  requested_home=$(cd "$CFFIXED_USER_HOME" && pwd -P)
else
  requested_home=
fi
if [[ "$requested_home" == "$real_home" ]]; then
  CFFIXED_USER_HOME=$(mktemp -d "$root/build/au-home-restore.XXXXXX")
elif [[ -n "$requested_home" ]]; then
  CFFIXED_USER_HOME=$requested_home
else
  mkdir -p "$root/build/au-home-restore"
  CFFIXED_USER_HOME=$(cd "$root/build/au-home-restore" && pwd -P)
fi
export CFFIXED_USER_HOME
echo "Using isolated AU test home: $CFFIXED_USER_HOME"
python3 - "$project" "$rom" "$root/build/au-restore-project.json" <<'PY'
import json, pathlib, sys
src, rom, dst = sys.argv[1:]
data=json.loads(pathlib.Path(src).read_text())
def fix(v):
    if isinstance(v, dict):
        for k,x in list(v.items()):
            if k == 'romPath': v[k]=str(pathlib.Path(rom).resolve())
            else: fix(x)
    elif isinstance(v,list):
        for x in v: fix(x)
fix(data)
pathlib.Path(dst).write_text(json.dumps(data,indent=2)+'\n')
PY
if [[ ! -f "$audio_review/tests/AuTestHost.h" ]]; then
  echo "missing test host. Set RETROPLUG_REPO to the RetroPlugMac checkout" >&2
  exit 2
fi
clang++ -std=c++17 -arch arm64 -O2 -I"$audio_review/tests" "$root/AuRestoreWaitTest.cpp" \
  -o "$root/build/AuRestoreWaitTest" -framework AudioToolbox -framework CoreFoundation -ldl
"$root/build/AuRestoreWaitTest" "$root/build/au-restore-project.json" "$bundle"
