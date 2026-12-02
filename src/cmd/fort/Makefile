HOST_CC     ?= cc
ROM_SYMS_H  := ../../../build/calypsi/rom_syms.h
HOST_CFLAGS ?= -std=c99 -Wall -Wextra -pedantic -O2 -DFORT_HAS_ROM_SYMS_H -I../../../build/calypsi
HOST_BIN    := ../../../build/fort_host

SRCS := main.c lexer.c symtab.c parser.c sema.c codegen65816.c cg_num32.c pgz_writer.c

.PHONY: all host rom_syms clean

all: host

rom_syms:
	@mkdir -p $(dir $(ROM_SYMS_H))
	@python3 -c 'import os, sys; sys.path.insert(0, "../../.."); \
lst, mp, hdr = "../../../build/obj/AIM-65-SD-DOS.lst", "../../../build/rom/aim65_neo.txt", "../../../include/SD-DOS-Variables.h"; \
syms = __import__("aim65_neo_sim.listing_parser", fromlist=["load_sd_dos_symbols"]).load_sd_dos_symbols(lst, mp, hdr) if (os.path.isfile(lst) and os.path.isfile(mp)) else {"SD_CMD_BUF": 0x1F71F8, "SD_ACTIVE_FD": 0x1F729D}; \
txt = "/* Auto-generated from AIM-65-SD-DOS ROM symbol table */\n#ifndef FORT_ROM_SYMS_H\n#define FORT_ROM_SYMS_H\n#define FORT_SD_CMD_BUF    0x{:06X}UL\n#define FORT_SD_ACTIVE_FD  0x{:06X}UL\n#endif\n".format(syms["SD_CMD_BUF"], syms["SD_ACTIVE_FD"]); \
(not os.path.isfile("$(ROM_SYMS_H)") or open("$(ROM_SYMS_H)").read() != txt) and open("$(ROM_SYMS_H)", "w").write(txt)'

host: rom_syms $(SRCS) forneo.h cg_num32.h
	@mkdir -p $(dir $(HOST_BIN))
	$(HOST_CC) $(HOST_CFLAGS) -o $(HOST_BIN) $(SRCS)

clean:
	rm -f $(HOST_BIN)
