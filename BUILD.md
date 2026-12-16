# Build mGB Wave64

Use the Makefile in the repository root. The older files in `Source/` and the historical `gbdk-n` submodule are preserved for reference. Wave64 uses GBDK-2020 and does not require submodule initialization.

## Reproduce the cartridge

The tested build uses [GBDK-2020 4.6.0](https://github.com/gbdk-2020/gbdk-2020/releases/tag/4.6.0), GNU Make and Python 3.9 or later on Apple Silicon. The generator uses the standard library. Extract GBDK to `build/tools/gbdk` or set `GBDK_HOME` to the directory containing `bin/lcc`.

```sh
git clone https://github.com/fyne4247/mGB.git
cd mGB
make GBDK_HOME=/path/to/gbdk
cmp build/mGB.gb mGB-Wave64.gb
```

The build writes `build/mGB.gb` and `build/mGB.map`. The two cartridges at the top level stay untouched. The published Wave64 ROM has SHA-256 `1dff698bb3c24dd5250f0604204e6ae1239db0cd52a970455c1e443a095005d9`. The tested `gbdk-macos-arm64.tar.gz` archive has SHA-256 `36bf2b005d5a87c7c343e0ddafb42f53578bf22e52a78f17c4aa74b80e71bc8a`.

To compare the ROM and run the [waveform tests](tests/README.md) together, use `make check GBDK_HOME=/path/to/gbdk` from a full Git clone. The independent comparison reads the original 16 waveforms from upstream history. A source ZIP is sufficient to build the cartridge and run the direct `cmp` check.

## What the build does

- `tools/gen_wavetables.py` writes the bank and linear CC2 table into `build/waves/wavData.inc`. It also creates an audition WAV and a text dump of the 4-bit samples. See the [generator notes](tools/README.md).
- The cartridge retains the MGB title, CGB support, 64 KiB ROM and 32 KiB MBC1 cartridge RAM. The build checks the header, checksums, table addresses, all 1,024 waveform bytes, controller map and calling convention used at the C and assembly boundary.
- Channel 3 CC1 and channel 5 CC1 select the wave slot by halving the controller value and rounding down. Channel 3 CC2 selects slots 32–63. The last selection wins. The serial interrupt handles external-clock MIDI and the reader handles a ring buffer that crosses a memory page.

## Optional Logic kit

For a booted session and AU preset, build the [RetroPlugMac Release AU](https://github.com/fyne4247/RetroPlugMac#building) in a sibling `RetroPlugMac` checkout on macOS. Then run the following from this repository.

```sh
python3 tools/build_wave64_kit.py
```

The script uses the local, uninstalled AU, checks the Wave64 hash and creates the following in `build/kit/`.

- `mGB Wave64.gb` is the same cartridge as `mGB-Wave64.gb`.
- `mGB Wave64.rplg` contains the cartridge and a running CGB-C snapshot.
- `mGB Wave64.aupreset` wraps the same session for an Audio Unit host.
- `mGB Wave64 CC Demo.mid` is the channel 3 controller demo from `examples/`.

Use `--audio-review PATH` to point at another RetroPlugMac checkout or `--component PATH` for a different local component. The kit builder runs in an isolated home and leaves the installed plug-in and existing presets alone.
