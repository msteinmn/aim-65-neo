HOST_CC     ?= cc
ROM_SYMS_H  := ../../../build/calypsi/rom_syms.h
HOST_CFLAGS ?= -std=c99 -Wall -Wextra -pedantic -O2 -DFORT_HAS_ROM_SYMS_H -DFORT_TARGET_FUZIX -I../../../build/calypsi
HOST_BIN    := ../../../build/fort_host

SRCS := main.c lexer.c symtab.c parser.c sema.c codegen65816.c cg_num32.c pgz_writer.c fuzix_writer.c

.PHONY: all host rom_syms clean

all: host

rom_syms:
	@mkdir -p $(dir $(ROM_SYMS_H))
	@python3 -c 'import os, sys; sys.path.insert(0, "../../.."); \
lst, mp, hdr = "../../../build/obj/AIM-65-SD-DOS.lst", "../../../build/rom/aim65_neo.txt", "../../../include/SD-DOS-Variables.h"; \
syms = __import__("aim65_neo_sim.listing_parser", fromlist=["load_sd_dos_symbols"]).load_sd_dos_symbols(lst, mp, hdr) if (os.path.isfile(lst) and os.path.isfile(mp)) else {"SD_CMD_BUF": 0x1F71FA, "SD_ACTIVE_FD": 0x1F729F, "SD_CARD_PRESENT": 0x1F6D9C, "SD_MEDIA_CHANGED": 0x1F6D9D}; \
txt = "/* Auto-generated from AIM-65-SD-DOS ROM symbol table */\n#ifndef FORT_ROM_SYMS_H\n#define FORT_ROM_SYMS_H\n#define FORT_SD_CMD_BUF           0x{:06X}UL\n#define FORT_SD_ACTIVE_FD         0x{:06X}UL\n#define NEO_SD_CARD_PRESENT_ADDR  0x{:06X}UL\n#define NEO_SD_MEDIA_CHANGED_ADDR 0x{:06X}UL\n#endif\n".format(syms["SD_CMD_BUF"], syms["SD_ACTIVE_FD"], syms["SD_CARD_PRESENT"], syms["SD_MEDIA_CHANGED"]); \
(not os.path.isfile("$(ROM_SYMS_H)") or open("$(ROM_SYMS_H)").read() != txt) and open("$(ROM_SYMS_H)", "w").write(txt)'

host: rom_syms $(SRCS) forneo.h cg_num32.h
	@mkdir -p $(dir $(HOST_BIN))
	$(HOST_CC) $(HOST_CFLAGS) -o $(HOST_BIN) $(SRCS)

clean:
	rm -f $(HOST_BIN)
