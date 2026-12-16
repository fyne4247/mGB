# Verifying mGB Wave64

## Cartridge and tables

From a full clone, follow the [build instructions](../BUILD.md) and run the checks from the repository root.

```sh
make check GBDK_HOME=/path/to/gbdk
```

This compares the compiled cartridge with `mGB-Wave64.gb` and runs `python3 tests/verify_wavetables.py tools/gen_wavetables.py`. The checker reads the original table from upstream commit `4e70bdf6e314e444d592d66a5a24830afc7a8de5`, verifies the digest and compares all 256 original bytes. It checks 4-bit packing, uniqueness and center starts for the 48 new slots, both controller maps, the 20-second preview and repeatability. An alternate dwell curve must preserve both endpoints, the waves and the preview.

If running the checker outside a full clone, pass `--source-repo PATH` to point it at a full clone containing that upstream commit.

## SameBoy playback

The optional emulator tests use Clang, zlib and [RetroPlugMac](https://github.com/fyne4247/RetroPlugMac) with its bundled SameBoy sources. The default checkout path is `../RetroPlugMac`. To use a different path, set `RETROPLUG_REPO`. Generate the open boot images first using RGBDS and Python.

```sh
export RETROPLUG_REPO="$(cd ../RetroPlugMac && pwd)"
python3 "$RETROPLUG_REPO/scripts/build_bootroms.py"
tests/run_core_verify.sh mGB.gb
tests/run_core_verify.sh mGB-Wave64.gb wave64 build/waves/nibbles.txt
```

The first run checks the original ROM. The second exercises the complete bank on CGB-C and DMG-B. Each run sends serial MIDI, checks the screen, measures audio before and after note on/off on channels 1–4 and checks note 57 near 220 Hz on the wave channel. The Wave64 check compares all 64 wave RAM rows and all 128 CC2 values. It also exercises held sweeps, channel 5, controller precedence, edit locks and the screen’s hexadecimal display.

The control tests page through `00`, `10`, `20`, `30`, `3F` and back. For presets they hold Select steady before pressing B, then recall with B alone. They check slot 63 in preset 0 and slot 5 in preset 1. The harness reads cartridge RAM for diagnostics. All edits use the emulated controls.

## Audio Unit on Apple Silicon

Use the [Release build](https://github.com/fyne4247/RetroPlugMac#building) of RetroPlugMac. The scripts run offline, use a scratch settings folder and keep generated files under `tests/build/`. They do not open Logic. Keeping a shared `CFFIXED_USER_HOME` unset lets the runners choose isolated defaults.

```sh
au="$RETROPLUG_REPO/build/au-clt-release/RetroPlugMac.component"
tests/run_au_smoke.sh tests/mgb-smoke.json mGB-Wave64.gb "$au"
tests/run_au_restore_wait.sh tests/mgb-smoke.json mGB-Wave64.gb "$au"
```

The first checks immediate snapshot playback. The second waits through startup and sends a fresh note. Some older plug-ins mute the beginning of restored sessions. Omitting the last argument of the smoke test selects the registered AU. The delayed restore test defaults to the local Release build.

To compare two builds, pass the existing and candidate components, followed by the Wave64 and original ROMs.

```sh
tests/run_au_stereo_verify.sh \
  "$HOME/Library/Audio/Plug-Ins/Components/RetroPlugMac.component" \
  "$au" mGB-Wave64.gb mGB.gb
```

This runs eight combinations across both builds, both cartridges and both models. It compares pulse pitch, level and harmonics, noise statistics, and left/right separation. It checks that notes and both CC2 ramps remain audible. The SameBoy tests above check the exact controller-to-wave mapping.
