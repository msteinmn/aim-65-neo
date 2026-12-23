# Fuzix 65C816 Kernel Makefile for AIM-65 NEO (Calypsi 65816)

CC      := cc65816
AS      := as65816
LD      := ln65816
HOSTCC  ?= cc
PYTHON  ?= python3

UPSTREAM_URL    := https://codeberg.org/EtchedPixels/FUZIX.git
UPSTREAM_COMMIT := 901db6b06e658af1be0a655f388117db3bbbf5af
UPSTREAM_REPO   := upstream/fuzix-65816
PATCH_DIR       := patches
CHECKOUT_STAMP  := $(UPSTREAM_REPO)/.checked_out
PATCH_STAMP     := $(UPSTREAM_REPO)/.patched
UPSTREAM_K    := $(UPSTREAM_REPO)/Kernel
CPU_DIR       := cpu-65c816-calypsi
PLT_DIR       := platform-neo
BLD_DIR       := build
LINKER_SCM    := neo_fuzix.scm

CFLAGS := --core=65816 --code-model=compact --data-model=small -O1 --no-cross-call \
          -I$(CPU_DIR) -I$(PLT_DIR) -I$(UPSTREAM_K)/include -I$(UPSTREAM_K)/dev

ASFLAGS := --core=65816 --code-model=compact --data-model=small \
           -I$(CPU_DIR) -I$(PLT_DIR) -I$(UPSTREAM_K)/include

CORE_SRCS := \
	start.c version.c kdata.c mm.c timer.c \
	process.c filesys.c inode.c devio.c devsys.c \
	tty.c usermem.c blk512.c dev/blkdev.c dev/devsd.c dev/devsd_discard.c dev/mbr.c \
	syscall_fs.c syscall_fs2.c syscall_fs3.c \
	syscall_proc.c syscall_other.c syscall_exec.c syscall_exec16.c \
	mm/bank65c816.c mm/memalloc_none.c

PLT_CSRCS := main.c devices.c devtty.c devsock.c neo_console.c neosd.c
ASM_SRCS  := $(CPU_DIR)/crt0.s $(CPU_DIR)/lowlevel.s $(CPU_DIR)/usermem.s $(PLT_DIR)/tricks.s

CORE_OBJS := $(patsubst %.c,$(BLD_DIR)/%.o,$(subst /,_,$(CORE_SRCS)))
PLT_OBJS  := $(patsubst %.c,$(BLD_DIR)/plt_%.o,$(PLT_CSRCS))
ASM_OBJS  := $(patsubst %.s,$(BLD_DIR)/asm_%.o,$(notdir $(ASM_SRCS)))
ALL_OBJS  := $(CORE_OBJS) $(PLT_OBJS) $(ASM_OBJS)
PLT_HDRS  := $(wildcard $(PLT_DIR)/*.h $(CPU_DIR)/*.h)
SOCK_SRCS := $(wildcard libsocket/*.c libsocket/include/*.h libsocket/include/sys/*.h)
USER_SRCS := $(wildcard userland/*.c userland/*.h) $(wildcard userland/ubasic/*.c userland/ubasic/*.h) $(wildcard userland/asm/*.c userland/asm/*.h) $(wildcard userland/nano/*.c userland/nano/*.h) $(wildcard ../src/cmd/fort/*.c ../src/cmd/fort/*.h) $(wildcard ../go_neo/vm/*.c ../go_neo/vm/*.h ../go_neo/vm/*.s) $(wildcard userland/ai/*.c userland/ai/*.h)

LIBC_A         := $(BLD_DIR)/libc/libc.a
LIBREADLINE_A  := $(BLD_DIR)/libc/libreadline.a
LIBSOCKET_A    := $(BLD_DIR)/libc/libsocket.a
USERLAND_STAMP := $(BLD_DIR)/.userland_built
MICROPYTHON_BIN := userland/bin/python.bin
MAN_SRCS       := $(wildcard man/src/man*/* man/tools/build_corpus.py)
HOST_MARKSMAN  := $(BLD_DIR)/host_marksman
MAN_STAMP      := $(BLD_DIR)/.man_built
SD_IMG         := ../build/fuzix_sd.img
FUZIX_ROM      := ../build/rom/Fuzix_ROM.raw

.PHONY: all deps kernel rom libc userland micropython man sd clean dirs

all: kernel rom libc userland micropython sd

kernel: deps $(BLD_DIR)/fuzix.hex

rom: $(FUZIX_ROM)

libc: deps $(LIBC_A) $(LIBREADLINE_A) $(LIBSOCKET_A)

userland: $(USERLAND_STAMP)

micropython: $(MICROPYTHON_BIN)

sd: $(SD_IMG)
	@echo "[OK] Linked $(BLD_DIR)/fuzix.hex ($(words $(ALL_OBJS)) objects)."

deps: $(PATCH_STAMP) $(UPSTREAM_K)/include/sysinfoblk.h

$(CHECKOUT_STAMP):
	@mkdir -p $(dir $(UPSTREAM_REPO))
	@if [ ! -d "$(UPSTREAM_REPO)/.git" ]; then \
		git clone --filter=blob:none --no-checkout $(UPSTREAM_URL) $(UPSTREAM_REPO); \
		git -C $(UPSTREAM_REPO) sparse-checkout init --no-cone; \
		git -C $(UPSTREAM_REPO) sparse-checkout set \
		  /Kernel/include \
		  /Kernel/tools \
		  /Kernel/cpu-65c816 \
		  /Kernel/platform/platform-v65c816 \
		  /Kernel/platform/platform-rcbus-65c816 \
		  '/Kernel/*.c' \
		  '/Kernel/Makefile*' \
		  /Kernel/quiet.mk \
		  /Kernel/mm/bank65c816.c \
		  /Kernel/mm/memalloc_none.c \
		  /Kernel/dev/blkdev.c \
		  /Kernel/dev/blkdev.h \
		  /Kernel/dev/devsd.c \
		  /Kernel/dev/devsd_discard.c \
		  /Kernel/dev/devsd.h \
		  /Kernel/dev/mbr.c \
		  /Kernel/dev/mbr.h \
		  /Kernel/dev/gpt.h \
		  /Library/include \
		  /Library/libs \
		  /Library/tools \
		  /Applications/V7/cmd \
		  /Applications/util \
		  /Applications/man2 \
		  /Applications/ar \
		  /Applications/MWC/cmd/make.c \
		  /Applications/MWC/cmd/make.h \
		  /Target; \
	fi
	git -C $(UPSTREAM_REPO) cat-file -e $(UPSTREAM_COMMIT)^{commit} 2>/dev/null || git -C $(UPSTREAM_REPO) fetch --depth=1 origin $(UPSTREAM_COMMIT)
	git -C $(UPSTREAM_REPO) checkout -f $(UPSTREAM_COMMIT)
	@touch $@

$(PATCH_STAMP): $(CHECKOUT_STAMP) $(wildcard $(PATCH_DIR)/*.patch)
	@git -C $(UPSTREAM_REPO) checkout -f $(UPSTREAM_COMMIT)
	@for p in $(sort $(wildcard $(PATCH_DIR)/*.patch)); do \
		echo "[PATCH] Applying $$p..."; \
		git -C $(UPSTREAM_REPO) apply --check "$$(pwd)/$$p" >/dev/null 2>&1 && \
		git -C $(UPSTREAM_REPO) apply "$$(pwd)/$$p" || { \
			echo "[ERROR] Failed to apply $$p"; \
			exit 1; \
		}; \
	done
	@touch $@

$(UPSTREAM_K)/tools/makeversion: $(PATCH_STAMP)
	$(HOSTCC) $(UPSTREAM_K)/tools/makeversion.c -o $@

$(UPSTREAM_K)/include/sysinfoblk.h: $(UPSTREAM_K)/tools/makeversion
	cd $(UPSTREAM_K) && ./tools/makeversion 0.5 0 neo

dirs:
	@mkdir -p $(BLD_DIR)

$(BLD_DIR)/mm_%.o: $(UPSTREAM_K)/mm/%.c $(UPSTREAM_K)/include/sysinfoblk.h $(PLT_HDRS) | dirs
	$(CC) $(CFLAGS) -o $@ $<

$(BLD_DIR)/dev_%.o: $(UPSTREAM_K)/dev/%.c $(UPSTREAM_K)/include/sysinfoblk.h $(PLT_HDRS) | dirs
	$(CC) $(CFLAGS) -o $@ $<

$(BLD_DIR)/%.o: $(UPSTREAM_K)/%.c $(UPSTREAM_K)/include/sysinfoblk.h $(PLT_HDRS) | dirs
	$(CC) $(CFLAGS) -o $@ $<

$(BLD_DIR)/plt_%.o: $(PLT_DIR)/%.c $(UPSTREAM_K)/include/sysinfoblk.h $(PLT_HDRS) | dirs
	$(CC) $(CFLAGS) -o $@ $<

$(BLD_DIR)/asm_crt0.o: $(CPU_DIR)/crt0.s | dirs
	$(AS) $(ASFLAGS) -o $@ $<

$(BLD_DIR)/asm_lowlevel.o: $(CPU_DIR)/lowlevel.s | dirs
	$(AS) $(ASFLAGS) -o $@ $<

$(BLD_DIR)/asm_usermem.o: $(CPU_DIR)/usermem.s | dirs
	$(AS) $(ASFLAGS) -o $@ $<

$(BLD_DIR)/asm_tricks.o: $(PLT_DIR)/tricks.s | dirs
	$(AS) $(ASFLAGS) -o $@ $<

$(BLD_DIR)/fuzix.hex: $(ALL_OBJS) $(LINKER_SCM)
	$(LD) $(LINKER_SCM) $(ALL_OBJS) --cstartup=neo_fuzix -o $@ --output-format=intel-hex --list-file=$(BLD_DIR)/fuzix.lst

$(LIBC_A) $(LIBREADLINE_A) $(LIBSOCKET_A): $(PATCH_STAMP) tools/build_libc.py tools/gen_syscalls.py userland/setjmp_calypsi.s $(SOCK_SRCS) | dirs
	$(PYTHON) tools/build_libc.py

$(USERLAND_STAMP): $(LIBC_A) $(LIBREADLINE_A) $(LIBSOCKET_A) $(PATCH_STAMP) tools/build_userland.py userland/crt0_libc.s $(USER_SRCS)
	$(PYTHON) tools/build_userland.py --batch
	@touch $@

$(MICROPYTHON_BIN): $(LIBC_A) tools/build_micropython.py $(wildcard ../Python/port-fuzix/*.c ../Python/port-fuzix/*.h)
	$(PYTHON) tools/build_micropython.py


man: $(MAN_STAMP)

$(HOST_MARKSMAN): deps upstream/fuzix-65816/Applications/util/marksman.c | dirs
	cc -O2 -o $@ upstream/fuzix-65816/Applications/util/marksman.c

$(MAN_STAMP): $(HOST_MARKSMAN) $(MAN_SRCS) $(USERLAND_STAMP)
	python3 man/tools/build_corpus.py --repo-root .. --marksman-bin $(HOST_MARKSMAN)
	touch $@

$(SD_IMG): $(USERLAND_STAMP) $(MICROPYTHON_BIN) tools/mk_sdcard.py userland/init.c userland/init_login.c userland/crt0.s userland/syscalls.s userland/fuzix_sys.h userland/user.scm $(MAN_STAMP)
	$(PYTHON) tools/mk_sdcard.py

$(FUZIX_ROM): $(BLD_DIR)/fuzix.hex tools/pack_flash_kernel.py
	$(PYTHON) tools/pack_flash_kernel.py --in $(BLD_DIR)/fuzix.hex --out $@

clean:
	rm -rf $(BLD_DIR) upstream userland/bin userland/*.bin $(SD_IMG) $(FUZIX_ROM)
