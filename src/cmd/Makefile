CC      := cc65816
LD      := ln65816

ROOT_DIR := ../..
CAL_DIR  := $(ROOT_DIR)/calypsi
INC_DIR  := $(CAL_DIR)/include
LNK_SCM  := $(CAL_DIR)/linker/aim65-neo.scm
LIB_OUT  := $(ROOT_DIR)/build/calypsi/lib/libaim65neo.a

OBJ_DIR  := $(ROOT_DIR)/build/cmd/obj
OUT_DIR  := $(ROOT_DIR)/build/cmd

CFLAGS   := --core=65816 --code-model=large --data-model=large -O1 -I$(INC_DIR)
LDFLAGS  := --hosted --cstartup=aim65neo --output-format=pgz

CMDS     := more head tail wc flashraw grep sed find cut diff patch fpu fort

PGZ_BINS := $(foreach c,$(CMDS),$(OUT_DIR)/$(shell echo $(c) | tr a-z A-Z).PGZ)

.PHONY: all clean

all: $(PGZ_BINS)

$(OBJ_DIR)/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(OUT_DIR)/MORE.PGZ: $(OBJ_DIR)/more.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/HEAD.PGZ: $(OBJ_DIR)/head.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/TAIL.PGZ: $(OBJ_DIR)/tail.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/WC.PGZ: $(OBJ_DIR)/wc.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/FLASHRAW.PGZ: $(OBJ_DIR)/flashraw.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/GREP.PGZ: $(OBJ_DIR)/grep.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/SED.PGZ: $(OBJ_DIR)/sed.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/FIND.PGZ: $(OBJ_DIR)/find.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/CUT.PGZ: $(OBJ_DIR)/cut.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/DIFF.PGZ: $(OBJ_DIR)/diff.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/PATCH.PGZ: $(OBJ_DIR)/patch.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)


$(OUT_DIR)/FPU.PGZ: $(OBJ_DIR)/fpu.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $< $(LIB_OUT) $(LNK_SCM)

FORT_SRCS := fort/main.c fort/lexer.c fort/symtab.c fort/parser.c fort/sema.c fort/codegen65816.c fort/cg_num32.c fort/pgz_writer.c
FORT_OBJS := $(patsubst %.c,$(OBJ_DIR)/%.o,$(FORT_SRCS))

ROM_SYMS_H    := $(ROOT_DIR)/build/calypsi/rom_syms.h
FORT_FLAGS    := -Ifort -I$(ROOT_DIR)/build/calypsi -DFORT_HAS_ROM_SYMS_H
FORT_OPT_OBJS := $(filter-out $(OBJ_DIR)/fort/codegen65816.o,$(FORT_OBJS))

$(FORT_OPT_OBJS): $(OBJ_DIR)/%.o: %.c fort/forneo.h fort/cg_num32.h $(ROM_SYMS_H)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) $(FORT_FLAGS) -o $@ $<

$(OBJ_DIR)/fort/codegen65816.o: fort/codegen65816.c fort/forneo.h fort/cg_num32.h $(ROM_SYMS_H)
	@mkdir -p $(dir $@)
	$(CC) $(filter-out -O1 -O2 -O3,$(CFLAGS)) -O0 $(FORT_FLAGS) -o $@ $<

$(OUT_DIR)/FORT.PGZ: $(FORT_OBJS) $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(@:.PGZ=.lst) -o $@ $(FORT_OBJS) $(LIB_OUT) $(LNK_SCM)

clean:
	rm -rf $(OUT_DIR)
