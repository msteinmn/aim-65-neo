# Build Go VM for Mac host and AIM-65 NEO (Calypsi 65C816)
NEO_ROOT    ?= ../..
CALYPSI_INC ?= $(NEO_ROOT)/calypsi/include
MATH_INC    ?= $(NEO_ROOT)/build/calypsi
NEO_LIB     ?= $(NEO_ROOT)/build/calypsi/lib/libaim65neo.a
NEO_SCM     ?= $(NEO_ROOT)/calypsi/linker/aim65-neo.scm

BUILD_DIR   := ../build/phase2

CC_HOST     := cc
CFLAGS_HOST := -O2 -Wall -Wextra

CC_NEO      := cc65816
AS_NEO      := as65816
LD_NEO      := ln65816
CFLAGS_NEO  := --core=65816 --code-model=large --data-model=large -O1 -DAIM65_NEO -I$(CALYPSI_INC)
ASFLAGS_NEO := --core=65816 -I$(MATH_INC)

.PHONY: all host neo clean

all: host neo

host: $(BUILD_DIR)/goz_vm_host

$(BUILD_DIR)/goz_vm_host: goz_vm.c maps.c main_host.c goz_vm.h neo_math_bridge.h
	@mkdir -p $(BUILD_DIR)
	$(CC_HOST) $(CFLAGS_HOST) -o $@ goz_vm.c maps.c main_host.c

neo: $(BUILD_DIR)/goz_vm_neo.hex $(NEO_ROOT)/build/cmd/GO.PGZ

$(BUILD_DIR)/goz_vm.o: goz_vm.c goz_vm.h neo_math_bridge.h
	@mkdir -p $(BUILD_DIR)
	$(CC_NEO) $(CFLAGS_NEO) -o $@ goz_vm.c

$(BUILD_DIR)/maps.o: maps.c maps.h goz_vm.h
	@mkdir -p $(BUILD_DIR)
	$(CC_NEO) $(CFLAGS_NEO) -o $@ maps.c

$(BUILD_DIR)/main_neo.o: main_neo.c goz_vm.h
	@mkdir -p $(BUILD_DIR)
	$(CC_NEO) $(CFLAGS_NEO) -o $@ main_neo.c

$(BUILD_DIR)/vm_asm.o: vm_asm.s
	@mkdir -p $(BUILD_DIR)
	$(AS_NEO) $(ASFLAGS_NEO) -o $@ vm_asm.s

$(BUILD_DIR)/goz_vm_neo.hex: $(BUILD_DIR)/goz_vm.o $(BUILD_DIR)/maps.o $(BUILD_DIR)/main_neo.o $(BUILD_DIR)/vm_asm.o
	$(LD_NEO) --hosted --initialize-large-data --cstartup=aim65neo --output-format=intel-hex \
		-o $@ $(BUILD_DIR)/goz_vm.o $(BUILD_DIR)/maps.o $(BUILD_DIR)/main_neo.o $(BUILD_DIR)/vm_asm.o $(NEO_LIB) $(NEO_SCM)

$(NEO_ROOT)/build/cmd/GO.PGZ: $(BUILD_DIR)/goz_vm.o $(BUILD_DIR)/maps.o $(BUILD_DIR)/main_neo.o $(BUILD_DIR)/vm_asm.o
	@mkdir -p $(NEO_ROOT)/build/cmd
	$(LD_NEO) --hosted --initialize-large-data --cstartup=aim65neo --output-format=pgz \
		-o $@ $(BUILD_DIR)/goz_vm.o $(BUILD_DIR)/maps.o $(BUILD_DIR)/main_neo.o $(BUILD_DIR)/vm_asm.o $(NEO_LIB) $(NEO_SCM)

clean:
	rm -f $(BUILD_DIR)/goz_vm.o $(BUILD_DIR)/maps.o $(BUILD_DIR)/main_neo.o $(BUILD_DIR)/vm_asm.o $(BUILD_DIR)/goz_vm_neo.hex $(BUILD_DIR)/goz_vm_host
