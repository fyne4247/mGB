#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
repo=${RETROPLUG_REPO:-$root/../../RetroPlugMac}
audio_review=${AUDIO_REVIEW_REPO:-$repo}
installed=${1:-$HOME/Library/Audio/Plug-Ins/Components/RetroPlugMac.component}
staged=${2:-$audio_review/build/au-clt-release/RetroPlugMac.component}
wave64=${3:-$root/../mGB-Wave64.gb}
stock=${4:-$root/../mGB.gb}

for path in "$installed" "$staged" "$wave64" "$stock" \
            "$audio_review/tests/AuTestHost.h" "$root/mgb-smoke.json"; do
  if [[ ! -e "$path" ]]; then echo "missing required input: $path" >&2; exit 2; fi
done
installed=$(cd "$(dirname "$installed")" && pwd)/$(basename "$installed")
staged=$(cd "$(dirname "$staged")" && pwd)/$(basename "$staged")
wave64=$(cd "$(dirname "$wave64")" && pwd)/$(basename "$wave64")
stock=$(cd "$(dirname "$stock")" && pwd)/$(basename "$stock")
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
  CFFIXED_USER_HOME=$(mktemp -d "$out/au-home-stereo.XXXXXX")
elif [[ -n "$requested_home" ]]; then
  CFFIXED_USER_HOME=$requested_home
else
  mkdir -p "$out/au-home"
  CFFIXED_USER_HOME=$(cd "$out/au-home" && pwd -P)
fi
export CFFIXED_USER_HOME
echo "Using isolated AU test home: $CFFIXED_USER_HOME"

clang++ -std=c++17 -arch arm64 -O2 -I"$audio_review/tests" \
  "$root/AuStereoVerify.cpp" -o "$out/AuStereoVerify" \
  -framework AudioToolbox -framework CoreFoundation -ldl

run_case() {
  local bundle=$1 rom=$2 model=$3 mode=$4 label=$5
  local project="$out/au-stereo-${label}.json"
  python3 - "$root/mgb-smoke.json" "$rom" "$model" "$project" <<'PY'
import json, pathlib, sys
source, rom, model, destination = sys.argv[1:]
data = json.loads(pathlib.Path(source).read_text())
data['systems'][0]['romPath'] = str(pathlib.Path(rom).resolve())
data['systems'][0]['sameBoy']['model'] = model
pathlib.Path(destination).write_text(json.dumps(data, indent=2) + '\n')
PY
  echo "=== $label ==="
  # Every invocation creates a fresh process and explicitly loads one bundle.
  local log="$out/au-stereo-${label}.log"
  if "$out/AuStereoVerify" "$bundle" "$project" "$mode" >"$log" 2>&1; then
    grep -E '^(channel_|channel_metric|cc2_|stereo_pan|PASS:)' "$log" || true
  else
    tail -n 100 "$log" >&2
    return 1
  fi
}

for bundle_name in installed staged; do
  if [[ "$bundle_name" == installed ]]; then bundle=$installed; else bundle=$staged; fi
  for model in cgbC dmgB; do
    for tuple in "stock:$stock" "wave64:$wave64"; do
      mode=${tuple%%:*}
      rom=${tuple#*:}
      run_case "$bundle" "$rom" "$model" "$mode" "${bundle_name}-${model}-${mode}"
    done
  done
done

python3 - "$out" <<'PY'
import pathlib, re, sys
root = pathlib.Path(sys.argv[1])
rows = {}
for log in root.glob("au-stereo-*.log"):
    label = log.stem.removeprefix("au-stereo-")
    metrics = {}
    for line in log.read_text(errors="replace").splitlines():
        match = re.match(r"channel_metric channel=(\d+) (.*)$", line)
        if match:
            metrics[int(match.group(1))] = {
                key: float(value) for key, value in
                re.findall(r"([a-z0-9_]+)=([-+0-9.eE]+)", match.group(2))
            }
    if metrics:
        rows[label] = metrics

def rel(a, b):
    return abs(a - b) / max(abs(a), abs(b), 1.0e-12)

for bundle in ("installed", "staged"):
    for model in ("cgbC", "dmgB"):
        stock = rows[f"{bundle}-{model}-stock"]
        expanded = rows[f"{bundle}-{model}-wave64"]
        for channel in (1, 2):
            a, b = stock[channel], expanded[channel]
            if abs(a["pitch_hz"] - b["pitch_hz"]) > 1.0:
                raise SystemExit(f"{bundle}/{model} channel {channel}: pitch changed")
            if rel(a["rms"], b["rms"]) > 0.10:
                raise SystemExit(f"{bundle}/{model} channel {channel}: level changed over 10%")
            for harmonic in ("h2", "h3", "h4"):
                if abs(a[harmonic] - b[harmonic]) > 0.05:
                    raise SystemExit(f"{bundle}/{model} channel {channel}: {harmonic} balance changed")
            print(f"compare {bundle}/{model} channel{channel}: pitch {a['pitch_hz']:.1f}/{b['pitch_hz']:.1f}Hz, rms ratio {rel(a['rms'], b['rms']):.3f}")
        a, b = stock[4], expanded[4]
        if rel(a["rms"], b["rms"]) > 0.10 or abs(a["crest"] - b["crest"]) > 0.20:
            raise SystemExit(f"{bundle}/{model} channel 4: noise level/crest changed beyond tolerance")
        if abs(a["zcr"] - b["zcr"]) > 0.05 or any(
            abs(a[f"ac{lag}"] - b[f"ac{lag}"]) > 0.10 for lag in (1, 2, 4, 8, 16, 32)
        ):
            raise SystemExit(f"{bundle}/{model} channel 4: noise statistics changed beyond tolerance")
        print(f"compare {bundle}/{model} channel4: noise rms ratio {rel(a['rms'], b['rms']):.3f}, zcr diff {abs(a['zcr']-b['zcr']):.3f}, crest diff {abs(a['crest']-b['crest']):.3f}")
print("PASS: stock/final pulse pitch, harmonic balance, and noise statistics are within tolerance")
PY
