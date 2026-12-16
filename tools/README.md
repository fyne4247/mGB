# Wave64 generator

Run `python3 tools/gen_wavetables.py` from the repository root. It uses the Python standard library. Use `--output-dir DIR` to put the results somewhere other than `build/waves/`.

| Output | Contents |
| --- | --- |
| `wavData.inc` | The 64 waveforms and CC2 table compiled into the cartridge |
| `nibbles.txt` | One row per slot with 32 four-bit samples, high nibble first |
| `morph_audition.wav` | Two passes through the 32 vowel frames followed by the 16 new classics, each lasting a quarter of a second at 220 Hz |

The cartridge uses a linear CC2 map. To experiment with a longer time around each vowel, generate a separate set of tables with `python3 tools/gen_wavetables.py --dwell 0.35 --output-dir build/dwell`. The allowed range is 0.0 to 0.9. This changes the controller table only. Keep experimental outputs separate from the standard build.

## Tuning

Slots 0–15 retain the original data from [trash80/mGB 1.3.3](https://github.com/trash80/mGB/blob/4e70bdf6e314e444d592d66a5a24830afc7a8de5/Source/mGB.h) under GPL version 2. New rows use 32 samples, a 220 Hz reference, DC removal, peak normalization and 4-bit quantization. New waves start at center value 8 to reduce level jumps during a reload. The classic bank includes a fixed seed for repeatable noise.

Vowel frames interpolate three resonances between five vowels. The generator applies a tilt of −4.5 dB per octave, bandwidths of 145, 195 and 245 Hz, gains of 0, +1 and −5 dB and a resonator magnitude exponent of 1.75. It checks that all 48 new rows are distinct after quantization.

## Controller demo

The channel 3 test sequence in [Wave64-CC.mid](../examples/Wave64-CC.mid) is produced by `demo_midi()` in `build_wave64_kit.py`. It uses 120 BPM, 4/4, two bars of lead-in, CC1 selections for slots 0, 16, 32 and 63, a six-note phrase and CC2 ramps over held notes. The final note continues for a quarter of a second after the last controller event. An additional quarter-second tail brings the total to 16 seconds.

See [BUILD.md](../BUILD.md) to generate this MIDI file along with a portable RetroPlugMac project and AU preset. The project contains the ROM and a running snapshot including cartridge RAM. The preset stores that same project with its length prefix.
