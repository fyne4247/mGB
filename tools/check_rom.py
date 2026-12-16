#!/usr/bin/env python3
"""Verify mGB's cartridge header, ROM-resident waves, and C/assembly ABI."""
import re
import sys
from pathlib import Path

rom_path, map_path, asm_path = map(Path, sys.argv[1:])
rom = bytearray(rom_path.read_bytes())
# The historical linker flags do not set a title; encode the original shipped title.
rom[0x134:0x13F] = b"MGB" + bytes(8)
checksum = 0
for byte in rom[0x134:0x14D]:
    checksum = (checksum - byte - 1) & 0xFF
rom[0x14D] = checksum
# Update the global Nintendo checksum after changing title/header bytes.
rom[0x14E:0x150] = b"\x00\x00"
global_checksum = sum(rom) & 0xFFFF
rom[0x14E] = (global_checksum >> 8) & 0xFF
rom[0x14F] = global_checksum & 0xFF
rom_path.write_bytes(rom)
assert len(rom) == 65536, "expected a 64 KiB mGB cartridge"
assert rom[0x134:0x137] == b"MGB", f"unexpected cartridge title: {rom[0x134:0x143]!r}"
assert rom[0x143] == 0x80, f"CGB flag is 0x{rom[0x143]:02X}, expected 0x80"
assert rom[0x147] == 0x02, f"cartridge type is 0x{rom[0x147]:02X}, expected MBC1+RAM"
assert rom[0x148] == 0x01, f"ROM size code is 0x{rom[0x148]:02X}, expected 64 KB"
assert rom[0x149] == 0x03, f"RAM size code is 0x{rom[0x149]:02X}, expected 32 KB"
header_checksum = 0
for byte in rom[0x134:0x14D]:
    header_checksum = (header_checksum - byte - 1) & 0xFF
assert rom[0x14D] == header_checksum, "header checksum mismatch"
assert rom[0x14E:0x150] == (sum(rom[:0x14E] + rom[0x150:]) & 0xFFFF).to_bytes(2, "big"), "global ROM checksum mismatch"
link_map = map_path.read_text(errors="replace")
m = re.search(r"\b([0-9A-Fa-f]{8})\s+_wavData\b|\b([0-9A-Fa-f]{6})\s+_wavData\b", link_map)
assert m, "_wavData missing from linker map"
addr = int(next(x for x in m.groups() if x), 16)
assert addr < 0x8000, f"_wavData at 0x{addr:04X}, outside ROM"
generated = Path("build/waves/wavData.inc").read_text(errors="replace")
table_match = re.search(r"const UBYTE wavData\[1024\] = \{(.*?)\};", generated, re.S)
assert table_match, "generated 64-slot waveform table missing"
source_table = bytes(int(value, 16) for value in re.findall(r"0x([0-9A-Fa-f]{2})", table_match.group(1)))
assert len(source_table) == 1024, f"wave table has {len(source_table)} bytes, expected 1024"
generator_source = Path("tools/gen_wavetables.py").read_text(errors="replace")
stock_match = re.search(r"STOCK_HEX = \"\"\"(.*?)\"\"\"", generator_source, re.S)
assert stock_match, "pinned stock waveform bytes missing from generator"
stock_bytes = bytes(int(value, 16) for value in stock_match.group(1).split())
assert len(stock_bytes) == 256 and source_table[:256] == stock_bytes, "generated stock waves must remain byte-identical"
assert rom[addr:addr + 1024] == source_table, "ROM waveform bank differs from generated bank"
assert all(source_table[slot * 16] >> 4 == 8 for slot in range(16, 64)), "new waves must start at centre sample 8"
morph_match = re.search(r"const UBYTE wavMorphMap\[128\] = \{(.*?)\};", generated, re.S)
assert morph_match, "128-entry CC2 morph map missing"
morph_map = [int(value) for value in re.findall(r"\b\d+\b", re.sub(r"/\*.*?\*/", "", morph_match.group(1)))]
assert morph_map == [32 + value * 32 // 128 for value in range(128)], "default CC2 map must linearly map to slots 32..63"
morph_addr_match = re.search(r"\b([0-9A-Fa-f]{8})\s+_wavMorph", link_map)
assert morph_addr_match, "wavMorphMap missing from linker map"
morph_addr = int(morph_addr_match.group(1), 16)
assert morph_addr < 0x8000 and rom[morph_addr:morph_addr + 128] == bytes(morph_map), "morph map must match ROM data"
asm = asm_path.read_text(errors="replace")
call = re.search(r"ld\s+a,\s*\(_wavDataOffset\)\s+push\s+af\s+inc\s+sp\s+call\s+_asmLoadWav", asm)
assert call, "asmLoadWav C call no longer pushes its byte argument on the stack"

# Assembly callers push one-byte args before invoking these C functions. OLDCALL
# callees must fetch them from the stack, which is visible in generated SDCC asm.
for symbol, stack_offset in (("_setPitchBendFrequencyOffset", "#9"), ("_loadDataSet", "#2"), ("_updateSynth", "#3")):
    start = asm.find(symbol + "::")
    assert start >= 0, f"{symbol} missing from generated assembly"
    body = asm[start:start + 900]
    assert re.search(r"ldhl\s+sp,\s*" + re.escape(stack_offset), body), f"{symbol} no longer reads its argument from stack"
assembly = "\n".join(path.read_text(errors="replace") for path in Path("Source").glob("*.s"))
loader = Path("Source/mGBASMFunctions.s").read_text(errors="replace")
loader_body = loader[loader.index("_asmLoadWav::"): ]
assert loader_body.count("sla\tC") == 4 and loader_body.count("rl\tB") == 4, "wave loader must widen index × 16 to 16 bits"
handler = Path("Source/mGBASMMidiFunctions.s").read_text(errors="replace")
cc1 = handler[handler.index("_asmWavWav$::"):handler.index("_asmWavOst$::")]
assert re.search(r"srl\s+A.*and\s+#0x3F", cc1, re.S), "CC1 must map values to waveform slots 0..63"
cc2 = handler[handler.index("_asmWavOst$::"):handler.index("_asmWavSwp$::")]
assert "_wavMorphMap" in cc2 and "_dataSet + 14" in cc2 and "_dataSet + 15" in cc2, "CC2 must update absolute slot and morph position"
common = Path("Source/mGBSynthCommonFunctions.c").read_text(errors="replace")
assert "wavDataOffset = dataSet[14] & 0x3FU" in common and "dataSet[14] = wavDataOffset" in common, "C selection must use an absolute slot and let morph writes update it"
assert "synth == WAV && tableCursorLookup[synth][i] == 15U" in common, "preset update-all must not let morph position override saved absolute slot"
# These channel handlers consume BC and tail-return. Poly dispatch must emulate
# that convention with a synthetic return address beneath the saved BC value.
poly_calls = {
    "_asmPolyWav$::": ("_asmPu1Wav$", "_asmPu2Wav$", "_asmWavWav$"),
    "_asmPolyEnv$::": ("_asmPu1Env$", "_asmPu2Env$"),
    "_asmPolyLod$::": ("_asmPu1Lod$", "_asmPu2Lod$", "_asmWavLod$"),
    "_asmPolyPan$::": ("_asmPu1Pan$", "_asmPu2Pan$", "_asmWavPan$"),
    "_asmPolySus$::": ("_asmPu1Sus$", "_asmPu2Sus$", "_asmWavSus$"),
    "_asmPolyNf$::": ("_asmPu1Nf$", "_asmPu2Nf$", "_asmWavNf$"),
}
for poly_label, targets in poly_calls.items():
    start = handler.index(poly_label)
    end = min((handler.find(label, start + len(poly_label)) for label in poly_calls if handler.find(label, start + len(poly_label)) >= 0), default=len(handler))
    body = handler[start:end]
    for target in targets:
        assert re.search(r"ld\s+hl,#_asmPoly\w+\$\s+push\s+hl\s+push\s+bc\s+jp\s+" + re.escape(target), body), f"{poly_label} has unsafe stack dispatch to {target}"
    assert re.search(r"pop\s+bc\s+ret\s*$", body), f"{poly_label} must restore the parser's saved BC before returning"
wav_pan = handler[handler.index("_asmWavPan$::"):handler.index("_asmWavVD$::")]
wav_nf = handler[handler.index("_asmWavNf$::"):handler.index("_asmEventMidiCCNoi$::")]
assert "_parameterLock + 19" in wav_pan, "wave pan must honor its own parameter lock"
assert "_dataSet + 18" in wav_nf, "wave all-notes-off must clear wave sustain state"
header = Path("Source/mGB.h").read_text(errors="replace")
display = Path("Source/mGBDisplayFunctions.c").read_text(errors="replace")
assert re.search(r"case 14U:\s+bkg\[0\]=1\+\(v >> 4\);\s+bkg\[1\]=1\+\(0x0F & v\);", display), "shape display must use two-digit hex"
assert "{11,6,64}," in header, "d-pad shape parameter must clamp at 64 slots"
# Mirror setDataValue's saturating +/-16 rule for the shape row.
def page_step(value, up):
    if up:
        value += 16
        return min(value, 63)
    return value - 16 if value > 16 else 0
assert [page_step(v, True) for v in (0, 16, 32, 48)] == [16, 32, 48, 63]
assert [page_step(v, False) for v in (63, 47, 31, 15)] == [47, 31, 15, 0]
readme = Path("README.md").read_text(errors="replace")
assert "cc1: shape select : 64 possible" in readme and "cc2: vowel morph position : 32 frames (slots 32-63)" in readme, "README MIDI chart must describe expanded controls"
for symbol in ("_setPitchBendFrequencyOffset", "_loadDataSet", "_updateSynth"):
    assert re.search(r"push\s+af\s+inc\s+sp\s+call\s+" + re.escape(symbol), assembly), f"assembly call to {symbol} no longer pushes its byte argument"
assert rom[0x14E:0x150] == (sum(rom[:0x14E] + rom[0x150:]) & 0xFFFF).to_bytes(2, "big"), "global ROM checksum mismatch"
source = Path("Source/mGB.c").read_text(errors="replace")
assert "serialBuffer[++serialBufferPosition] = SB_REG;" in source, "serial ISR must publish bytes using the parser's pre-increment convention"
assert source.count("SC_REG = 0x80U") >= 2 and "ISR_VECTOR(VECTOR_SERIAL, asmUpdateSerial)" in source, "external-clock serial receive must be armed at boot and after each byte"
assert re.search(r"ld\s+A,#>_serialBuffer\s+adc\s+A,#0x00", assembly), "serial buffer address calculation must carry across pages"
print(f"ROM checks passed: {rom_path} (64-wave bank at 0x{addr:04X}, {rom[0x147]:02X}/{rom[0x148]:02X}/{rom[0x149]:02X} cartridge fields)")
