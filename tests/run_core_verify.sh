#!/bin/bash
set -euo pipefail
root=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "${RETROPLUG_REPO:-$root/../../RetroPlugMac}" && pwd)
rom=${1:?usage: run_core_verify.sh ROM.gb [stock|diagnostic|phase3|wave64] [nibbles.txt]}
mode=${2:-stock}
if [[ "$mode" != stock && "$mode" != diagnostic && "$mode" != phase3 && "$mode" != wave64 ]]; then
  echo "mode must be stock, diagnostic, phase3, or wave64" >&2
  exit 2
fi
rom="$(cd "$(dirname "$rom")" && pwd)/$(basename "$rom")"
nibbles=""
if [[ "$mode" == wave64 ]]; then
  nibbles=${3:?wave64 mode requires nibbles.txt}
  nibbles="$(cd "$(dirname "$nibbles")" && pwd)/$(basename "$nibbles")"
fi
sb="$repo/thirdparty/SameBoy"
core="$sb/Core"
if [[ ! -f "$repo/src/generated/bootroms/cgb_boot_fast.h" ]]; then
  echo "missing generated CGB fast boot header; run the RetroPlugMac boot ROM generation step" >&2
  exit 2
fi
if [[ ! -f "$repo/src/generated/bootroms/dmg_boot.h" ]]; then
  echo "missing generated DMG boot header; run the RetroPlugMac boot ROM generation step" >&2
  exit 2
fi
obj="$root/build/core-obj"
mkdir -p "$obj"
# Use RetroPlugMac's generated open fast-boot image from the same SameBoy source.
cd "$root"
for src in "$core"/*.c; do
  name=$(basename "${src%.c}")
  clang -g -O0 -std=gnu11 -DGB_INTERNAL -DGB_DISABLE_TIMEKEEPING -D_GNU_SOURCE -DGB_VERSION='"verification"' -I"$sb" -I"$core" -c "$src" -o "$obj/$name.o"
done
clang++ -g -O0 -std=c++17 -DGB_INTERNAL -DGB_DISABLE_TIMEKEEPING -I"$sb" -I"$core" "$root/SameBoyMgbVerify.cpp" -I"$repo/src" \
  "$obj"/*.o -lz -lm -o "$root/build/SameBoyMgbVerify"
if [[ "$mode" == wave64 ]]; then
  for model in cgb dmg; do
    for channel in 0 1 2 3; do
      "$root/build/SameBoyMgbVerify" "$rom" "$channel" "$mode" "$model" "$nibbles"
    done
  done
else
  for channel in 0 1 2 3; do
    "$root/build/SameBoyMgbVerify" "$rom" "$channel" "$mode"
  done
fi
