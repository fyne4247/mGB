#!/usr/bin/env python3
"""Generate mGB's 64-wave bank, CC2 map, nibble dump, and audition audio.

Slots 0-15 are preserved from trash80/mGB 1.3.3 Source/mGB.h (GNU GPL version 2).
Generated additions are intended for the same project and remain under its GPL.
"""
from __future__ import annotations

import argparse
import math
import random
import struct
import wave
from pathlib import Path

F0 = 220.0
SAMPLES = 32
HARMONICS = 16
TILT_DB = -4.5
VOWELS = [
    ("ah", 730.0, 1090.0, 2440.0),
    ("eh", 530.0, 1840.0, 2480.0),
    ("ee", 270.0, 2290.0, 3010.0),
    ("oh", 570.0, 840.0, 2410.0),
    ("oo", 300.0, 870.0, 2240.0),
]
BANDWIDTHS = (145.0, 195.0, 245.0)
FORMANT_GAIN_DB = (0.0, 1.0, -5.0)
RESONATOR_POWER = 1.75
MORPH_FRAMES = 32
MORPH_BASE = 32
SAMPLE_RATE = 44100
FRAME_SECONDS = 0.25
AUDIO_GAIN = 0.72

# Verbatim packed stock table from trash80/mGB 1.3.3 Source/mGB.h.
STOCK_HEX = """
01 23 45 67 89 AB CD EF FE DC BA 98 76 54 32 10
22 55 77 AA BB DD EE FF EE DD BB AA 77 66 44 00
01 23 45 67 89 AB CD EF 00 00 00 00 00 00 00 00
FF EE DD CC BB AA 99 88 77 66 55 44 33 22 11 00
FF 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 FF FF 00 00
FF FF FF FF 00 00 00 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 FF FF FF FF FF FF FF FF
16 13 AA B3 25 81 E8 2A 1B EB F8 85 E1 28 FF A4
34 09 91 A7 63 B8 99 A1 3F E4 D0 61 66 73 59 7C
86 04 2F AC 85 17 D6 A1 03 CF 27 E4 F8 27 89 2C
30 1B D4 93 D3 6E 35 13 53 05 75 B9 79 CF 36 00
D4 2C C6 4E 2C 12 E2 15 8B AF 3D EF 6E F1 BF D9
43 17 2B F3 12 C2 CB 8C 3B 43 F2 DF 5D F9 EF 31
6D 46 F6 7A EE 17 35 F4 DA FE 7C 28 B8 55 12 57
FF 82 BB 85 EF D4 7C A1 05 B4 FF C1 95 27 30 03
"""
STOCK_BYTES = bytes(int(token, 16) for token in STOCK_HEX.split())


def unpack_row(packed: bytes) -> list[int]:
    return [n for byte in packed for n in (byte >> 4, byte & 0x0F)]


def pack_row(nibbles: list[int]) -> bytes:
    return bytes((nibbles[i] << 4) | nibbles[i + 1] for i in range(0, 32, 2))


def remove_dc(values: list[float]) -> list[float]:
    mean = sum(values) / len(values)
    return [value - mean for value in values]


def normalize(values: list[float]) -> tuple[list[float], float]:
    centered = remove_dc(values)
    peak = max(abs(value) for value in centered)
    if peak == 0.0:
        return [0.0] * len(centered), 0.0
    return [value / peak for value in centered], peak


def quantize(values: list[float]) -> list[int]:
    normalized, _ = normalize(values)
    result = [max(0, min(15, int(round((value + 1.0) * 7.5)))) for value in normalized]
    result[0] = 8
    return result


def partial_wave(partials: dict[int, float], phases: dict[int, float] | None = None) -> list[float]:
    phases = phases or {}
    return [
        sum(amplitude * math.sin(2.0 * math.pi * harmonic * n / SAMPLES + phases.get(harmonic, 0.0))
            for harmonic, amplitude in partials.items())
        for n in range(SAMPLES)
    ]


def classic_waves() -> list[tuple[str, list[int]]]:
    waves: list[tuple[str, list[int]]] = []
    waves.append(("sine", quantize(partial_wave({1: 1.0}))))
    for name, duty in (("pulse_12_5", 0.125), ("pulse_37_5", 0.375), ("square_50", 0.5)):
        raw = [1.0 if n / SAMPLES < duty else -1.0 for n in range(SAMPLES)]
        waves.append((name, quantize(raw)))
    waves.append(("organ_third", quantize(partial_wave({1: 1.0, 3: 0.34}))) )
    waves.append(("saw_second_boost", quantize(partial_wave({k: (1.8 if k == 2 else 1.0) / k for k in range(1, 17)}))))
    for name, levels in (("staircase_4", 4), ("staircase_8", 8)):
        raw = [2.0 * math.floor(n / SAMPLES * levels) / (levels - 1) - 1.0 for n in range(SAMPLES)]
        waves.append((name, quantize(raw)))
    waves.append(("half_rectified_sine", quantize([max(0.0, math.sin(2 * math.pi * n / SAMPLES)) for n in range(SAMPLES)])))
    waves.append(("sine_plus_octave", quantize(partial_wave({1: 1.0, 2: 0.55}))))
    waves.append(("bell_1_4_7", quantize(partial_wave({1: 1.0, 4: 0.48, 7: 0.28}))))
    waves.append(("hollow_odd", quantize(partial_wave({k: 1.0 / (k ** 1.5) for k in range(1, 17, 2)}))))
    spike = []
    for n in range(SAMPLES):
        distance = min(n, SAMPLES - n)
        spike.append(max(0.0, 1.0 - distance / 3.0))
    waves.append(("narrow_triangle_spike", quantize(spike)))
    triangle = [1.0 - 4.0 * abs(n / SAMPLES - 0.5) for n in range(SAMPLES)]
    waves.append(("folded_triangle", quantize([abs(2.2 * x) - 0.9 for x in triangle])))
    waves.append(("equal_harmonic_buzz", quantize(partial_wave({k: 1.0 for k in range(1, 17)}))))
    rng = random.Random(0x4D4742)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(SAMPLES)]
    smooth = [(noise[(i - 1) % 32] + 2.0 * noise[i] + noise[(i + 1) % 32]) / 4.0 for i in range(SAMPLES)]
    waves.append(("soft_noise_seed_4D4742", quantize(smooth)))
    assert len(waves) == 16
    return waves


def interpolate_vowel(t: float) -> tuple[float, float, float]:
    segment = int(t) % len(VOWELS)
    fraction = t - math.floor(t)
    left = VOWELS[segment][1:]
    right = VOWELS[(segment + 1) % len(VOWELS)][1:]
    return tuple(a + (b - a) * fraction for a, b in zip(left, right))  # type: ignore[return-value]


def vowel_wave(formants: tuple[float, float, float]) -> tuple[list[int], float]:
    raw = []
    for n in range(SAMPLES):
        sample = 0.0
        for harmonic in range(1, HARMONICS + 1):
            frequency = harmonic * F0
            tilt = 10.0 ** ((TILT_DB / 20.0) * math.log2(harmonic))
            resonance = 0.0
            for formant, bandwidth, gain_db in zip(formants, BANDWIDTHS, FORMANT_GAIN_DB):
                gain = 10.0 ** (gain_db / 20.0)
                resonance += gain * (1.0 / math.sqrt(1.0 + ((frequency - formant) / (bandwidth / 2.0)) ** 2)) ** RESONATOR_POWER
            sample += tilt * resonance * math.sin(2.0 * math.pi * harmonic * n / SAMPLES)
        raw.append(sample)
    _, peak = normalize(raw)
    return quantize(raw), peak


def make_vowels() -> tuple[list[tuple[str, list[int]]], list[tuple[float, float, float, float]]]:
    frames = []
    parameters = []
    for frame in range(MORPH_FRAMES):
        t = frame / MORPH_FRAMES * len(VOWELS)
        f1, f2, f3 = interpolate_vowel(t)
        row, peak = vowel_wave((f1, f2, f3))
        frames.append((f"vowel_{frame:02d}", row))
        parameters.append((f1, f2, f3, peak))
    if len({tuple(row) for _, row in frames}) != MORPH_FRAMES:
        raise ValueError("quantized vowel frames are not all distinct; adjust formant tuning")
    return frames, parameters


def make_morph_map(dwell: float) -> list[int]:
    if not 0.0 <= dwell <= 0.9:
        raise ValueError("--dwell must be between 0.0 and 0.9")
    if dwell == 0.0:
        return [MORPH_BASE + min(31, value * MORPH_FRAMES // 128) for value in range(128)]
    result = []
    for value in range(128):
        phase = value / 128.0
        morph_phase = phase * len(VOWELS)
        warped_phase = morph_phase - dwell * math.sin(2.0 * math.pi * morph_phase) / (2.0 * math.pi)
        frame = min(31, int(warped_phase * MORPH_FRAMES / len(VOWELS)))
        result.append(MORPH_BASE + frame)
    result[0] = MORPH_BASE
    result[-1] = MORPH_BASE + 31
    return result


def emit_inc(path: Path, rows: list[tuple[str, list[int]]], morph_map: list[int]) -> None:
    lines = ["/* Generated by tools/gen_wavetables.py; do not hand-edit. */", "const UBYTE wavData[1024] = {"]
    for slot, (name, nibbles) in enumerate(rows):
        packed = pack_row(nibbles)
        lines.append("\t" + ", ".join(f"0x{byte:02X}" for byte in packed) + f", /* {slot:02d} {name} */")
    lines.extend(["};", "", "const UBYTE wavMorphMap[128] = {"])
    for offset in range(0, 128, 16):
        values = ", ".join(str(value) for value in morph_map[offset:offset + 16])
        lines.append(f"\t{values}, /* CC {offset:03d}-{offset + 15:03d} */")
    lines.append("};")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def emit_nibbles(path: Path, rows: list[tuple[str, list[int]]]) -> None:
    path.write_text("".join(" ".join(str(value) for value in row) + "\n" for _, row in rows), encoding="ascii")


def row_value(row: list[int], phase: float) -> float:
    position = (phase % 1.0) * SAMPLES
    index = int(position)
    fraction = position - index
    a = (row[index] - 7.5) / 7.5
    b = (row[(index + 1) % SAMPLES] - 7.5) / 7.5
    return (a + (b - a) * fraction) * AUDIO_GAIN


def emit_audition(path: Path, rows: list[tuple[str, list[int]]]) -> None:
    frame_samples = round(FRAME_SECONDS * SAMPLE_RATE)
    audio = bytearray()
    sequence = rows[32:64] * 2 + rows[16:32]
    for _, row in sequence:
        for sample_index in range(frame_samples):
            phase = sample_index * F0 / SAMPLE_RATE
            value = max(-1.0, min(1.0, row_value(row, phase)))
            audio.extend(struct.pack("<h", int(round(value * 32767.0))))
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(SAMPLE_RATE)
        output.writeframes(audio)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("build/waves"), help="output directory (default: build/waves)")
    parser.add_argument("--dwell", type=float, default=0.0, metavar="0..0.9", help="ease CC2 around vowel anchors; 0 keeps the linear map")
    args = parser.parse_args()

    if len(STOCK_BYTES) != 256:
        raise ValueError(f"embedded stock table has {len(STOCK_BYTES)} bytes, expected 256")
    stock_rows = [(f"stock_{slot:02d}", unpack_row(STOCK_BYTES[slot * 16:(slot + 1) * 16])) for slot in range(16)]
    classics = classic_waves()
    vowels, parameters = make_vowels()
    rows = stock_rows + classics + vowels
    assert len(rows) == 64
    if len({tuple(row) for _, row in rows[16:]}) != 48:
        raise ValueError("generated classic and vowel rows must all be distinct")
    morph_map = make_morph_map(args.dwell)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    emit_inc(args.output_dir / "wavData.inc", rows, morph_map)
    emit_nibbles(args.output_dir / "nibbles.txt", rows)
    emit_audition(args.output_dir / "morph_audition.wav", rows)

    print("frame F1_Hz F2_Hz F3_Hz peak_before_normalize")
    for frame, (f1, f2, f3, peak) in enumerate(parameters):
        print(f"{frame:02d} {f1:7.1f} {f2:7.1f} {f3:7.1f} {peak:.7f}")
    print(f"Wrote {args.output_dir / 'wavData.inc'}")
    print(f"Wrote {args.output_dir / 'nibbles.txt'}")
    print(f"Wrote {args.output_dir / 'morph_audition.wav'}")


if __name__ == "__main__":
    main()
