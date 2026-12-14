PYTHON ?= python3
CC      := cc65816
AS      := as65816
AR      := nlib
LD      := ln65816

INC_DIR := include
LNK_SCM := linker/aim65-neo.scm

ROM_MAP := ../build/rom/aim65_neo.txt
BSS_HDR := ../include/SD-DOS-Variables.h

BLD_DIR := ../build/calypsi
OBJ_DIR := $(BLD_DIR)/obj
LIB_DIR := $(BLD_DIR)/lib
APP_DIR := $(BLD_DIR)/apps
ROM_INC := $(BLD_DIR)/rom_syms.inc
MATH_INC := $(BLD_DIR)/math_syms.inc

LIB_OUT := $(LIB_DIR)/libaim65neo.a

CFLAGS  := --core=65816 --code-model=large --data-model=large -O1 -I$(INC_DIR)
ASFLAGS := --core=65816 --code-model=large --data-model=large -I$(INC_DIR) -I$(BLD_DIR)
LDFLAGS := --hosted --cstartup=aim65neo --output-format=intel-hex

ASM_SRCS := \
	runtime/aim65-startup.s \
	drivers/monitor_api.s \
	drivers/sddos_api.s \
	drivers/rtc_api.s \
	drivers/math32_api.s \
	drivers/irq_api.s

C_SRCS := \
	runtime/initial-stack.c \
	runtime/args.c \
	runtime/sddos_dir.c \
	runtime/stub_exit.c \
	runtime/stub_io.c \
	runtime/stub_time.c \
	runtime/stub_assert.c

LIB_OBJS := \
	$(patsubst %.s,$(OBJ_DIR)/%.o,$(ASM_SRCS)) \
	$(patsubst %.c,$(OBJ_DIR)/%.o,$(C_SRCS))

.PHONY: all lib example pgz clean

all: lib example pgz

lib: $(LIB_OUT)

$(ROM_INC): $(ROM_MAP) $(BSS_HDR)
	@mkdir -p $(dir $@)
	$(PYTHON) -c 'import sys; sys.path.insert(0, ".."); from aim65_neo_sim.listing_parser import load_sd_dos_symbols; syms = load_sd_dos_symbols(lst_path="../build/obj/AIM-65-SD-DOS.lst", map_path="../build/rom/aim65_neo.txt", bss_header_path="../include/SD-DOS-Variables.h"); open("../build/calypsi/rom_syms.h", "w").write("/* Auto-generated from AIM-65-SD-DOS ROM symbol table */\n#ifndef FORT_ROM_SYMS_H\n#define FORT_ROM_SYMS_H\n#define FORT_SD_CMD_BUF           0x{:06X}UL\n#define FORT_SD_ACTIVE_FD         0x{:06X}UL\n#define NEO_SD_CARD_PRESENT_ADDR  0x{:06X}UL\n#define NEO_SD_MEDIA_CHANGED_ADDR 0x{:06X}UL\n#endif\n".format(syms["SD_CMD_BUF"], syms["SD_ACTIVE_FD"], syms["SD_CARD_PRESENT"], syms["SD_MEDIA_CHANGED"])); open("../build/calypsi/rom_syms.inc", "w").write("SD_CMD_BUF: .equlab 0x{:06X}\nSD_ACTIVE_FD: .equlab 0x{:06X}\nSD_CUR_IN_SLOT: .equlab 0x{:06X}\nSD_IN_BUF: .equlab 0x{:06X}\nSD_IN2_BUF: .equlab 0x{:06X}\nSD_IN_IDX: .equlab 0x{:06X}\nFAT_IN_REM: .equlab 0x{:06X}\nSD_IN_LEN: .equlab 0x{:06X}\nSD_CUR_OUT_SLOT: .equlab 0x{:06X}\nSD_OUT_BUF: .equlab 0x{:06X}\nSD_OUT2_BUF: .equlab 0x{:06X}\nSD_OUT_IDX: .equlab 0x{:06X}\nSD_OUT_LEN: .equlab 0x{:06X}\n".format(syms["SD_CMD_BUF"], syms["SD_ACTIVE_FD"], syms["SD_CUR_IN_SLOT"], syms["SD_IN_BUF"], syms["SD_IN2_BUF"], syms["SD_IN_IDX"], syms["FAT_IN_REM"], syms["SD_IN_LEN"], syms["SD_CUR_OUT_SLOT"], syms["SD_OUT_BUF"], syms["SD_OUT2_BUF"], syms["SD_OUT_IDX"], syms["SD_OUT_LEN"]))'

$(OBJ_DIR)/drivers/sddos_api.o: $(ROM_INC)

$(MATH_INC): ../tools/build_math_rom.c ../src/cmd/fort/cg_num32.c ../src/cmd/fort/cg_num32.h
	$(MAKE) -C .. math-rom

$(OBJ_DIR)/drivers/math32_api.o: $(MATH_INC)

$(OBJ_DIR)/%.o: %.s
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS) -o $@ $<

$(OBJ_DIR)/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(LIB_OUT): $(LIB_OBJS)
	@mkdir -p $(LIB_DIR)
	rm -f $@
	$(AR) $@ $(LIB_OBJS)

example: $(APP_DIR)/hello_sddos.hex $(APP_DIR)/test_rtc_sddos.hex $(APP_DIR)/test_paths_sddos.hex $(APP_DIR)/test_dirs_sddos.hex $(APP_DIR)/test_append_sddos.hex

$(OBJ_DIR)/examples/hello_sddos.o: examples/hello_sddos.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(APP_DIR)/hello_sddos.hex: $(OBJ_DIR)/examples/hello_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(APP_DIR)
	$(LD) $(LDFLAGS) --list-file=$(APP_DIR)/hello_sddos.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

clean:
	rm -rf $(BLD_DIR)

$(OBJ_DIR)/tests/test_rtc_sddos.o: tests/test_rtc_sddos.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(APP_DIR)/test_rtc_sddos.hex: $(OBJ_DIR)/tests/test_rtc_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(APP_DIR)
	$(LD) $(LDFLAGS) --list-file=$(APP_DIR)/test_rtc_sddos.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OBJ_DIR)/tests/test_paths_sddos.o: tests/test_paths_sddos.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(APP_DIR)/test_paths_sddos.hex: $(OBJ_DIR)/tests/test_paths_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(APP_DIR)
	$(LD) $(LDFLAGS) --list-file=$(APP_DIR)/test_paths_sddos.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OBJ_DIR)/tests/test_dirs_sddos.o: tests/test_dirs_sddos.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(APP_DIR)/test_dirs_sddos.hex: $(OBJ_DIR)/tests/test_dirs_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(APP_DIR)
	$(LD) $(LDFLAGS) --list-file=$(APP_DIR)/test_dirs_sddos.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

pgz: $(LIB_OUT)
	$(MAKE) -C examples
	$(MAKE) -C tests

$(OBJ_DIR)/tests/test_append_sddos.o: tests/test_append_sddos.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(APP_DIR)/test_append_sddos.hex: $(OBJ_DIR)/tests/test_append_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(APP_DIR)
	$(LD) $(LDFLAGS) --list-file=$(APP_DIR)/test_append_sddos.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)
