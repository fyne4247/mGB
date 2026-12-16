#!/usr/bin/env python3
"""Build a portable mGB Wave64 Logic/AU demo kit in ignored build/kit/."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import zipfile


ROM_SHA256 = "1dff698bb3c24dd5250f0604204e6ae1239db0cd52a970455c1e443a095005d9"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REVIEW = ROOT.parent / "RetroPlugMac"


def varlen(value):
    value = int(value)
    encoded = [value & 0x7F]
    value >>= 7
    while value:
        encoded.insert(0, (value & 0x7F) | 0x80)
        value >>= 7
    return bytes(encoded)


def demo_midi():
    """One 120 BPM channel-3 track with startup lead-in, bank steps, and ramps."""
    events = []

    def add(tick, order, message):
        events.append((tick, order, message))

    # Tempo 120 BPM and 4/4 meter.
    add(0, -3, b"\xff\x51\x03\x07\xa1\x20")
    add(0, -2, b"\xff\x58\x04\x04\x02\x18\x08")

    # Two full bars give a raw cartridge four seconds before its first note.
    lead_in = 8 * 480
    add(lead_in - 1, 0, bytes((0xB2, 1, 0)))
    add(lead_in, 0, bytes((0x92, 57, 100)))
    # Select slots 0, 16, 32, and 63 while note 57 is held.
    for beat, value in enumerate((0, 32, 64, 126)):
        if beat:
            add(lead_in + beat * 480, 1, bytes((0xB2, 1, value)))
    add(lead_in + 4 * 480, 0, bytes((0x82, 57, 0)))

    # A second lead phrase, still entirely on channel 3.
    lead = ((60, 0), (64, 240), (67, 480), (69, 720), (72, 960), (69, 1200))
    for i, (note, at) in enumerate(lead):
        start = lead_in + 5 * 480 + at
        add(start, 0, bytes((0x92, note, 92)))
        add(start + 180, 0, bytes((0x82, note, 0)))

    # CC2 ramps contain each 7-bit value once. At 120 BPM, 960 ticks = 1 s.
    start = lead_in + 12 * 480
    for ramp_index, duration in enumerate((960, 3840)):
        add(start, 0, bytes((0x92, 57, 100)))
        for value in range(128):
            tick = start + (value * duration + 63) // 127
            add(tick, 1, bytes((0xB2, 2, value)))
        start += duration
        if ramp_index == 1:
            start += 240  # Keep note 57 held for a quarter-second after CC2=127.
        add(start, 2, bytes((0x82, 57, 0)))
        if ramp_index == 0:
            start += 480  # Half-second gap between ramps.

    add(start + 240, 3, b"\xff\x2f\x00")  # Leave a quarter-second tail after the final note-off.

    events.sort(key=lambda event: (event[0], event[1]))
    track = bytearray()
    previous = 0
    for tick, _, message in events:
        track.extend(varlen(tick - previous))
        track.extend(message)
        previous = tick
    return b"MThd" + struct.pack(">IHHH", 6, 0, 1, 480) + b"MTrk" + struct.pack(">I", len(track)) + track


def checked_zip(archive_path, rom_bytes):
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise RuntimeError("portable project ZIP failed its CRC check")
        names = set(archive.namelist())
        required = {"project.lua", "1.gb", "1.state"}
        if names != required:
            raise RuntimeError(f"project ZIP entries are {sorted(names)}, expected {sorted(required)}")
        project = archive.read("project.lua").decode("utf-8")
        if archive.read("1.gb") != rom_bytes:
            raise RuntimeError("AU project ROM differs from accepted Wave64 ROM")
        if not archive.read("1.state"):
            raise RuntimeError("AU project has an empty machine state")
        for fragment in (
            'romPath = "mGB Wave64.gb"',
            'saveType = "state"',
            'audioRouting = "stereoMixDown"',
            'midiRouting = "sendToAll"',
            'model = "cgbC"',
        ):
            if fragment not in project:
                raise RuntimeError(f"portable project is missing setting {fragment!r}")
        if "/" in project or "\\" in project or "/Volumes/" in project or "/Users/" in project:
            raise RuntimeError("portable project.lua contains an absolute or slash-separated path")


def omit_redundant_sram(archive_path):
    """State saves contain RAM; saveType=state ignores a parallel 1.sav."""
    temp_path = archive_path.with_suffix(".tmp")
    with zipfile.ZipFile(archive_path, "r") as source, zipfile.ZipFile(temp_path, "w") as target:
        for info in source.infolist():
            if info.filename != "1.sav":
                target.writestr(info, source.read(info.filename))
    temp_path.replace(archive_path)


def checked_midi(data):
    if data[:4] != b"MThd" or struct.unpack(">IHHH", data[4:14]) != (6, 0, 1, 480):
        raise RuntimeError("demo MIDI must be one type-0 track at 480 PPQ")
    if data[14:18] != b"MTrk":
        raise RuntimeError("demo MIDI has no track chunk")
    length = struct.unpack(">I", data[18:22])[0]
    track = data[22:22 + length]
    if len(track) != length:
        raise RuntimeError("demo MIDI track length is inconsistent")

    events, offset, tick = [], 0, 0

    def read_varlen(position):
        value = 0
        while True:
            byte = track[position]
            position += 1
            value = (value << 7) | (byte & 0x7F)
            if not byte & 0x80:
                return value, position

    while offset < len(track):
        delta, offset = read_varlen(offset)
        tick += delta
        status = track[offset]
        offset += 1
        if status == 0xFF:
            kind = track[offset]
            offset += 1
            size, offset = read_varlen(offset)
            payload = track[offset:offset + size]
            offset += size
            events.append((tick, "meta", kind, payload))
            continue
        if status & 0xF0 not in (0x80, 0x90, 0xB0) or status & 0x0F != 2:
            raise RuntimeError(f"unexpected MIDI status 0x{status:02X}; only channel 3 notes and CC are allowed")
        size = 2 if status & 0xF0 == 0xB0 or status & 0xF0 in (0x80, 0x90) else 0
        payload = track[offset:offset + size]
        offset += size
        if len(payload) != size:
            raise RuntimeError("truncated MIDI event")
        events.append((tick, status & 0xF0, payload[0], payload[1]))
        if status == 0xB2 and payload[0] not in (1, 2):
            raise RuntimeError("demo MIDI includes a controller other than CC1/CC2")

    if [event[1:] for event in events if event[1] == "meta" and event[2] in (0x51, 0x58)] != [
        ("meta", 0x51, b"\x07\xa1\x20"), ("meta", 0x58, b"\x04\x02\x18\x08")
    ]:
        raise RuntimeError("demo MIDI must declare 120 BPM and 4/4")
    cc1_events = [event for event in events if event[1] == 0xB0 and event[2] == 1]
    cc2_events = [event for event in events if event[1] == 0xB0 and event[2] == 2]
    if ([event[3] for event in cc1_events] != [0, 32, 64, 126]
            or [event[3] for event in cc2_events] != list(range(128)) * 2):
        raise RuntimeError("demo MIDI CC1 slots or complete CC2 ramps are incomplete")
    if cc1_events[0][0] != 8 * 480 - 1:
        raise RuntimeError("first CC1 must precede the note after a full four-second lead-in")
    if [cc2_events[i + 127][0] - cc2_events[i][0] for i in (0, 128)] != [960, 3840]:
        raise RuntimeError("CC2 ramps must last exactly one and four seconds at 120 BPM")
    note_on = [event[2] for event in events if event[1] == 0x90 and event[3] > 0]
    note_off = [event[2] for event in events if event[1] == 0x80 or (event[1] == 0x90 and event[3] == 0)]
    active, held_durations = {}, []
    for event in events:
        if event[1] == 0x90 and event[3] > 0:
            active[event[2]] = event[0]
        elif event[1] == 0x80 or (event[1] == 0x90 and event[3] == 0):
            if event[2] not in active:
                raise RuntimeError("demo MIDI has a note-off without a matching note-on")
            duration = event[0] - active.pop(event[2])
            if event[2] == 57:
                held_durations.append(duration)
    note57_ons = [event[0] for event in events if event[1] == 0x90 and event[2] == 57 and event[3] > 0]
    note57_offs = [event[0] for event in events if event[1] == 0x80 and event[2] == 57]
    end_events = [event for event in events if event[1] == "meta" and event[2] == 0x2F]
    if (active or note_on.count(57) != 3 or note_off.count(57) != 3
            or held_durations != [1920, 960, 4080]
            or note57_ons != [3840, 9600, 11040]
            or note57_offs != [5760, 10560, 15120]
            or len(end_events) != 1 or end_events[0][0] != 15360
            or end_events[0][3] != b""
            or not set((60, 64, 67, 69, 72)).issubset(note_on)):
        raise RuntimeError("demo MIDI needs a four-second lead-in, exact ramps, note-offs, and a quarter-second tail")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rom", type=Path, default=ROOT / "build/mGB.gb")
    parser.add_argument("--audio-review", type=Path, default=DEFAULT_REVIEW)
    parser.add_argument("--component", type=Path)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "build/kit")
    args = parser.parse_args()

    rom_path = args.rom.resolve()
    review = args.audio_review.resolve()
    component = (args.component or review / "build/au-clt-release/RetroPlugMac.component").resolve()
    output = args.output_dir.resolve()
    expected_output = (ROOT / "build/kit").resolve()
    if output != expected_output:
        raise SystemExit(f"output must remain in the ignored kit directory: {expected_output}")
    if not rom_path.is_file() or hashlib.sha256(rom_path.read_bytes()).hexdigest() != ROM_SHA256:
        raise SystemExit(f"ROM must match published Wave64 SHA-256 {ROM_SHA256}: {rom_path}")
    if not (review / "tests/AuTestHost.h").is_file():
        raise SystemExit(f"missing offline host: {review / 'tests/AuTestHost.h'}")
    if not (component / "Contents/MacOS/RetroPlugMac").is_file():
        raise SystemExit(f"missing staged AU component: {component}")

    rom_bytes = rom_path.read_bytes()
    output.mkdir(parents=True, exist_ok=True)
    # Isolate any AU host-created files from the user's normal home directory.
    au_home = ROOT / "build/au-home"
    au_home.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["CFFIXED_USER_HOME"] = str(au_home)

    rom_copy = output / "mGB Wave64.gb"
    project_seed = output / ".project-seed.json"
    project_zip = output / "mGB Wave64.rplg"
    preset = output / "mGB Wave64.aupreset"
    midi = output / "mGB Wave64 CC Demo.mid"
    host = ROOT / "build/SaveWave64Kit"
    shutil.copyfile(rom_path, rom_copy)
    project = {
        "projectVersion": "1.0.0",
        "retroPlugVersion": "0.3.4",
        "settings": {
            "saveType": "state", "audioRouting": "stereoMixDown", "zoom": 2,
            "midiRouting": "sendToAll", "layout": "auto", "includeRom": True,
        },
        "systems": [{
            "systemType": "sameBoy", "romPath": "mGB Wave64.gb", "sramPath": "",
            "sameBoy": {"model": "cgbC", "gameLink": False, "skipBootRom": True},
            "input": {"key": "default.lua", "pad": "default.lua"},
            "uiComponents": {}, "audioComponents": {},
        }],
    }
    project_seed.write_text(json.dumps(project, indent=2) + "\n", encoding="utf-8")

    compile_command = [
        "clang++", "-arch", "arm64", "-std=c++17", "-O2",
        str(ROOT / "tools/SaveWave64Kit.cpp"), "-I", str(review / "tests"),
        "-framework", "AudioToolbox", "-framework", "CoreFoundation", "-ldl",
        "-o", str(host),
    ]
    subprocess.run(compile_command, check=True)
    subprocess.run([str(host), project_seed.name, preset.name, project_zip.name, str(component)],
                   cwd=output, env=env, check=True)

    # The AU saves SRAM separately even though the chosen state-save project
    # restores the complete cartridge RAM from 1.state. Drop the redundant file
    # and point the preset's ClassInfo at the same portable three-entry ZIP.
    omit_redundant_sram(project_zip)
    with preset.open("rb") as stream:
        preset_plist = plistlib.load(stream)
    project_bytes = project_zip.read_bytes()
    preset_plist["data"] = struct.pack("<I", len(project_bytes)) + project_bytes
    preset.write_bytes(plistlib.dumps(preset_plist, fmt=plistlib.FMT_XML, sort_keys=True))
    with preset.open("rb") as stream:
        preset_plist = plistlib.load(stream)
    state_data = preset_plist.get("data")
    if (preset_plist.get("name") != "mGB Wave64"
            or not {"type", "subtype", "manufacturer", "version", "data"}.issubset(preset_plist)
            or not isinstance(state_data, bytes) or len(state_data) < 5):
        raise RuntimeError("AU preset is missing its name or binary state payload")
    expected_size = struct.unpack("<I", state_data[:4])[0]
    if expected_size != len(state_data) - 4 or state_data[4:] != project_bytes:
        raise RuntimeError("AU preset data is not the length-prefixed project ZIP")
    checked_zip(project_zip, rom_bytes)
    midi_data = demo_midi()
    checked_midi(midi_data)
    midi.write_bytes(midi_data)
    if project_seed.exists():
        project_seed.unlink()

    print(f"Kit generated under {output}")
    for path in (rom_copy, project_zip, preset, midi):
        print(f"{path.name}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
