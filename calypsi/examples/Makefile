CC      := cc65816
LD      := ln65816

INC_DIR := ../include
LNK_SCM := ../linker/aim65-neo.scm
LIB_OUT := ../../build/calypsi/lib/libaim65neo.a

OBJ_DIR ?= ../../build/calypsi/obj/examples
OUT_DIR ?= ../../build/calypsi/pgz

CFLAGS  := --core=65816 --code-model=large --data-model=large -O1 -I$(INC_DIR)
LDFLAGS := --hosted --cstartup=aim65neo --output-format=pgz

PGZ_TARGETS := \
	$(OUT_DIR)/HELLO.PGZ \
	$(OUT_DIR)/ARGS.PGZ \
	$(OUT_DIR)/COPY.PGZ \
	$(OUT_DIR)/LS.PGZ

.PHONY: all clean

all: $(PGZ_TARGETS)

$(LIB_OUT):
	$(MAKE) -C .. lib

$(OBJ_DIR)/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $<

$(OUT_DIR)/HELLO.PGZ: $(OBJ_DIR)/hello_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/HELLO.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/ARGS.PGZ: $(OBJ_DIR)/args_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/ARGS.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/COPY.PGZ: $(OBJ_DIR)/copy_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/COPY.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

$(OUT_DIR)/LS.PGZ: $(OBJ_DIR)/ls_sddos.o $(LIB_OUT) $(LNK_SCM)
	@mkdir -p $(OUT_DIR)
	$(LD) $(LDFLAGS) --list-file=$(OUT_DIR)/LS.lst -o $@ $< $(LIB_OUT) $(LNK_SCM)

clean:
	rm -rf $(OBJ_DIR) $(PGZ_TARGETS)
