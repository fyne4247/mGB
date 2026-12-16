#!/usr/bin/env python3
"""Independent stdlib checks for tools/gen_wavetables.py outputs."""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path


STOCK_COMMIT = "4e70bdf6e314e444d592d66a5a24830afc7a8de5"
STOCK_SHA256 = "aa42418704e9c11f765d5d4810aafaf91ed7c51c8d4798e96d5c8a12009534d1"
MORPH_FRAMES = 32
FRAME_SECONDS = 0.25
RATE = 44100


def fail(message: str) -> None:
    raise AssertionError(message)


def run_generator(generator: Path, out: Path, dwell: bool = False) -> str:
    out.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, str(generator), "--output-dir", str(out)]
    if dwell:
        command.extend(["--dwell", "0.35"])
    result = subprocess.run(command, check=False, text=True, capture_output=True)
    if result.returncode:
        fail(
            f"generator failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout


def source_header(repo: Path) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(repo), "show", f"{STOCK_COMMIT}:Source/mGB.h"],
        check=False,
        capture_output=True,
    )
    if result.returncode:
        fail(f"cannot read pinned stock header from {repo}: {result.stderr.decode(errors='replace')}")
    return result.stdout


def stock_bytes(header: bytes) -> bytes:
    text = header.decode("utf-8")
    match = re.search(r"const\s+UBYTE\s+wavData\s*\[[^]]+\]\s*=\s*\{(.*?)\};", text, re.S)
    if not match:
        fail("pinned source has no const UBYTE wavData initializer")
    body = re.sub(r"/\*.*?\*/|//[^\n]*", "", match.group(1), flags=re.S)
    values = re.findall(r"0x[0-9a-fA-F]+|\b\d+\b", body)
    data = bytes(int(value, 0) for value in values)
    if len(data) != 256:
        fail(f"pinned original wavData has {len(data)} stock bytes, expected 256")
    digest = hashlib.sha256(data).hexdigest()
    if digest != STOCK_SHA256:
        fail(f"pinned original stock bytes changed: SHA-256 {digest}")
    return data


def strip_c_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)


def parse_c_array(path: Path, name: str, expected_count: int) -> tuple[list[int], str]:
    text = path.read_text(encoding="utf-8")
    declaration = re.search(
        rf"\b{re.escape(name)}\s*\[\s*{expected_count}\s*\]\s*=\s*\{{(.*?)\}}\s*;",
        text,
        re.S,
    )
    if not declaration:
        fail(f"{path.name} is missing {name}[{expected_count}] initializer")
    raw = declaration.group(1)
    clean = strip_c_comments(raw)
    tokens = re.findall(r"0x[0-9a-fA-F]+|\b\d+\b", clean)
    values = [int(token, 0) for token in tokens]
    if len(values) != expected_count:
        fail(f"{name} has {len(values)} values, expected {expected_count}")
    if any(value < 0 or value > 255 for value in values):
        fail(f"{name} contains a value outside byte range")
    return values, raw


def check_wav_rows(raw: str) -> None:
    rows: list[tuple[int, str]] = []
    for line in raw.splitlines():
        literals = re.findall(r"0x[0-9a-fA-F]+|\b\d+\b", strip_c_comments(line))
        if literals:
            rows.append((len(literals), line))
    if len(rows) != 64:
        fail(f"wavData initializer has {len(rows)} data rows, expected 64")
    for slot, (count, line) in enumerate(rows):
        if count != 16:
            fail(f"wavData slot {slot} row has {count} bytes, expected 16")
        comment = re.search(r"//([^\n]*)|/\*([^*]*)\*/", line)
        if not comment:
            fail(f"wavData slot {slot} row has no trailing slot comment")
        text = comment.group(1) or comment.group(2) or ""
        numbers = re.findall(r"\d+", text)
        if not numbers or int(numbers[0]) != slot:
            fail(f"wavData slot {slot} row comment does not name its slot")


def check_nibbles(path: Path, wav_data: list[int]) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) != 64:
        fail(f"nibbles.txt has {len(lines)} lines, expected 64")
    unpacked: list[int] = []
    for slot, line in enumerate(lines):
        parts = line.split()
        if len(parts) != 32:
            fail(f"nibbles.txt line {slot + 1} has {len(parts)} values, expected 32")
        try:
            values = [int(part, 10) for part in parts]
        except ValueError:
            fail(f"nibbles.txt line {slot + 1} contains a non-decimal value")
        if any(value < 0 or value > 15 for value in values):
            fail(f"nibbles.txt line {slot + 1} contains a value outside 0..15")
        unpacked.extend(values)
    expected = [n for byte in wav_data for n in (byte >> 4, byte & 0x0F)]
    if unpacked != expected:
        fail("nibbles.txt does not match high-nibble-first wavData packing")


def parameter_rows(stdout: str) -> dict[int, tuple[float, ...]]:
    labels = [r"\bframe\b", r"\bF1(?:_Hz)?", r"\bF2(?:_Hz)?", r"\bF3(?:_Hz)?", r"\bpeak"]
    if not all(re.search(label, stdout, re.I) for label in labels):
        fail("generator stdout is missing the frame/F1 parameter table")
    rows: dict[int, tuple[float, ...]] = {}
    for line in stdout.splitlines():
        nums = re.findall(r"(?<![A-Za-z])[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", line)
        if len(nums) < 5:
            continue
        try:
            frame = int(float(nums[0]))
            values = tuple(float(value) for value in nums[1:5])
        except ValueError:
            continue
        if 0 <= frame < MORPH_FRAMES:
            if frame in rows:
                fail(f"stdout parameter table repeats frame {frame}")
            if not all(math.isfinite(value) and value > 0 for value in values):
                fail(f"stdout parameter row {frame} contains invalid formants or peak")
            rows[frame] = values
    if set(rows) != set(range(MORPH_FRAMES)):
        fail(f"stdout parameter table has {len(rows)} of 32 frame rows")
    return rows


def check_bank(wav_data: list[int], stock: bytes) -> None:
    data = bytes(wav_data)
    if data[:256] != stock:
        fail("slots 0..15 differ from the pinned original wavData bytes")
    waves = [data[i * 16 : (i + 1) * 16] for i in range(64)]
    new_waves = waves[16:]
    if len(set(new_waves)) != 48:
        fail("new slots 16..63 are not all distinct")
    for slot, packed in enumerate(new_waves, start=16):
        nibbles = [n for byte in packed for n in (byte >> 4, byte & 0x0F)]
        if nibbles[0] != 8:
            fail(f"new slot {slot} does not start at centre value 8")
        if max(nibbles) == min(nibbles):
            fail(f"new slot {slot} has no waveform variation")


def check_wav(path: Path) -> None:
    with wave.open(str(path), "rb") as wav:
        channels, width, rate, frames = (
            wav.getnchannels(), wav.getsampwidth(), wav.getframerate(), wav.getnframes()
        )
        block_frames = round(FRAME_SECONDS * RATE)
        loop_frames = MORPH_FRAMES * block_frames
        expected_morph = loop_frames * 2
        expected_total = (MORPH_FRAMES * 2 + 16) * block_frames
        if channels != 1 or width != 2 or rate != RATE:
            fail(f"audition WAV metadata is {channels}ch/{width * 8}bit/{rate}Hz, expected mono/16-bit/44100Hz")
        if frames != expected_total:
            fail(f"audition WAV has {frames} frames, expected {expected_total} for two morph loops plus 16 classics")
        samples = struct.unpack("<" + "h" * frames, wav.readframes(frames))
    if not any(samples):
        fail("audition WAV is silent")
    if samples[:loop_frames] != samples[loop_frames:expected_morph]:
        fail("the two 32-frame morph audition loops do not repeat identically")
    block = round(FRAME_SECONDS * RATE)
    for frame in range(MORPH_FRAMES * 2):
        chunk = samples[frame * block : (frame + 1) * block]
        if not chunk or min(chunk) == max(chunk):
            fail(f"audition morph frame {frame % MORPH_FRAMES} has no time-varying signal")
    for slot in range(16):
        start = expected_morph + slot * block
        chunk = samples[start : start + block]
        if not chunk or min(chunk) == max(chunk):
            fail(f"audition classic slot {16 + slot} has no time-varying signal")


def check_output(out: Path, stdout: str, stock: bytes, dwell: bool = False) -> tuple[bytes, bytes, bytes, dict[int, tuple[float, ...]]]:
    required = [out / "wavData.inc", out / "nibbles.txt", out / "morph_audition.wav"]
    missing = [path.name for path in required if not path.is_file()]
    if missing:
        fail("generator omitted required output(s): " + ", ".join(missing))
    inc = required[0].read_bytes()
    wav_data, raw_rows = parse_c_array(required[0], "wavData", 1024)
    morph_map, _ = parse_c_array(required[0], "wavMorphMap", 128)
    check_wav_rows(raw_rows)
    if any(value < 32 or value > 63 for value in morph_map):
        fail("wavMorphMap contains a slot outside 32..63")
    if morph_map[0] != 32 or morph_map[-1] != 63:
        fail("wavMorphMap endpoints must map CC 0 -> 32 and CC 127 -> 63")
    if any(a > b for a, b in zip(morph_map, morph_map[1:])):
        fail("wavMorphMap is not monotone")
    if not dwell and morph_map != [32 + min(31, value * 32 // 128) for value in range(128)]:
        fail("default wavMorphMap differs from the independently computed linear CC2 map")
    check_bank(wav_data, stock)
    check_nibbles(required[1], wav_data)
    check_wav(required[2])
    rows = parameter_rows(stdout)
    return inc, required[1].read_bytes(), required[2].read_bytes(), rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("generator", type=Path, help="path to tools/gen_wavetables.py")
    parser.add_argument(
        "--source-repo",
        type=Path,
        help="git checkout containing upstream commit 4e70bdf (defaults to generator's repository)",
    )
    parser.add_argument("--build-dir", type=Path, default=Path(__file__).resolve().parent / "build")
    args = parser.parse_args()
    generator = args.generator.resolve()
    if not generator.is_file():
        fail(f"generator not found: {generator}")
    repo = args.source_repo.resolve() if args.source_repo else generator.parent.parent
    stock = stock_bytes(source_header(repo))
    args.build_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="waves-a-", dir=args.build_dir) as a_dir, tempfile.TemporaryDirectory(
        prefix="waves-b-", dir=args.build_dir
    ) as b_dir:
        a = Path(a_dir)
        b = Path(b_dir)
        stdout_a = run_generator(generator, a)
        stdout_b = run_generator(generator, b)
        checked_a = check_output(a, stdout_a, stock)
        checked_b = check_output(b, stdout_b, stock)
        if checked_a != checked_b:
            fail("two default runs produced different arrays, nibble dumps, audition audio, or parameter tables")

        with tempfile.TemporaryDirectory(prefix="waves-dwell-", dir=args.build_dir) as dwell_dir:
            dwell = Path(dwell_dir)
            dwell_stdout = run_generator(generator, dwell, dwell=True)
            dwell_checked = check_output(dwell, dwell_stdout, stock, dwell=True)
            dwell_map, _ = parse_c_array(dwell / "wavData.inc", "wavMorphMap", 128)
            default_map, _ = parse_c_array(a / "wavData.inc", "wavMorphMap", 128)
            if dwell_checked[0] == checked_a[0] or dwell_map == default_map:
                fail("--dwell did not change wavMorphMap/output data")
            # Dwell changes control timing, not the generated audio bank.
            default_waves, _ = parse_c_array(a / "wavData.inc", "wavData", 1024)
            dwell_waves, _ = parse_c_array(dwell / "wavData.inc", "wavData", 1024)
            if dwell_waves != default_waves or dwell_checked[1:] != checked_a[1:]:
                fail("--dwell changed wavData, nibble dump, audition audio, or formant parameters")

    print("PASS: stock bytes pinned; 64-wave bank, CC2 maps, nibble packing, WAV signal/metadata, and repeatability verified")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (AssertionError, OSError, wave.Error) as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
