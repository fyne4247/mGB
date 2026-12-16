GBDK_HOME ?= build/tools/gbdk
LCC := $(GBDK_HOME)/bin/lcc
BUILD := build
OBJ := $(BUILD)/obj
ROM := $(BUILD)/mGB.gb
ASM := Source/mGBASMFunctions.s Source/mGBASMSynthFunctions.s Source/mGBASMMidiFunctions.s

.PHONY: all clean check
all: $(ROM)

$(OBJ):
	mkdir -p $@

$(OBJ)/mgb_save.o: Source/mgb_save.c | $(OBJ)
	"$(LCC)" -Wa-l -Wf-ba0 -c -o $@ $<

$(BUILD)/waves/wavData.inc: tools/gen_wavetables.py
	python3 tools/gen_wavetables.py --output-dir $(BUILD)/waves

$(OBJ)/mGB.o: Source/mGB.c $(wildcard Source/*.c) Source/mGB.h $(BUILD)/waves/wavData.inc | $(OBJ)
	"$(LCC)" -ISource -Wa-l -Wl-m -Wl-j -DUSE_SFR_FOR_REG -c -o $@ $<

$(ROM): $(OBJ)/mGB.o $(OBJ)/mgb_save.o $(ASM) tools/check_rom.py
	"$(LCC)" -Wl-m -Wl-yt2 -Wl-yo4 -Wl-ya4 -Wm-yc -o $@ $(OBJ)/mGB.o $(OBJ)/mgb_save.o $(ASM)
	python3 tools/check_rom.py $(ROM) $(BUILD)/mGB.map $(OBJ)/mGB.asm

check: $(ROM)
	cmp $(ROM) mGB-Wave64.gb
	python3 tests/verify_wavetables.py tools/gen_wavetables.py

clean:
	rm -rf $(BUILD)/obj $(BUILD)/mGB.gb $(BUILD)/mGB.map
