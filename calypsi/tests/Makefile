CC      := cc65816
LD      := ln65816

INC_DIR := ../include
LNK_SCM := ../linker/aim65-neo.scm
LIB_OUT := ../../build/calypsi/lib/libaim65neo.a

OBJ_DIR ?= ../../build/calypsi/obj/tests
OUT_DIR ?= ../../build/calypsi/pgz

CFLAGS  := --core=65816 --code-model=large --data-model=large -O1 -I$(INC_DIR)
LDFLAGS := --hosted --cstartup=aim65neo --output-format=pgz

PGZ_TARGETS := \
	$(OUT_DIR)/TESTRTC.PGZ \
	$(OUT_DIR)/PATHS.PGZ \
	$(OUT_DIR)/DIRS.PGZ \
	$(OUT_DIR)/TESTIRQ.PGZ \
	$(OUT_DIR)/APPEND.PGZ

.PHONY: all clean

all: $(PGZ_TARGETS)

$(LIB_OUT):
	$(MAKE) -C .. lib

$(OBJ_DIR)/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(OUT_DIR)/TESTRTC.PGZ: $(OBJ_DIR)/test_rtc_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/TESTRTC.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/PATHS.PGZ: $(OBJ_DIR)/test_paths_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/PATHS.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/DIRS.PGZ: $(OBJ_DIR)/test_dirs_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/DIRS.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/TESTIRQ.PGZ: $(OBJ_DIR)/test_irq_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/TESTIRQ.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/APPEND.PGZ: $(OBJ_DIR)/test_append_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/APPEND.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

clean:
	rm -rf $(OBJ_DIR) $(PGZ_TARGETS)
