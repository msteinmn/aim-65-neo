# ==============================================================================
# Makefile — Unpatched MicroPython for AIM-65 NEO (Calypsi 65816 v5.19+)
# ==============================================================================
# Expected directory layout:
#   ./Makefile
#   ./aim65-neo-mpy.scm
#   ./port/*
#   ./micropython/*          (shallow clone of upstream micropython)
#
# Usage:
#   make NEO_LIBS="/path/to/your/libaim65neo.a" NEO_INC="/path/to/neo/include"
# ==============================================================================

CC      := cc65816
AS      := as65816
LN      := ln65816
PYTHON  ?= python3

# Host C preprocessor used ONLY to scan QSTR / module / root-pointer macros.
QCPP    := gcc -E

# Paths — adjust NEO_INC and NEO_LIBS to point at your AIM-65 NEO C runtime
MICROPYTHON_TAG ?= v1.29.0
MICROPYTHON_URL ?= https://github.com/micropython/micropython.git
MPTOP           ?= micropython
PATCH_DIR       := patches
PATCHES         := $(PATCH_DIR)/calypsi-519.patch $(PATCH_DIR)/calypsi-519-emitbc.patch $(PATCH_DIR)/calypsi-519-gc-info32.patch
CHECKOUT_STAMP  := $(MPTOP)/.checked_out
PATCH_STAMP     := $(MPTOP)/.patched
PORT            := port
BUILD    := build
GENHDR   := $(BUILD)/genhdr

NEO_INC  ?= ../calypsi/include
NEO_LIBS ?= ../build/calypsi/lib/libaim65neo.a

# Compiler & linker models matching aim65-neo-mpy.scm and aim65-startup.s
MODEL    := --code-model=large --data-model=large
MPOPT    ?= -O1 --no-cross-call

# Optional per-file safety flags (pure compiler flags, zero source patches).
# Once booting, you can test `make LEXER_OPT=-O1 VM_SWITCH_FLAGS=` on 5.18.
LEXER_OPT       ?= -O0
VM_SWITCH_FLAGS ?= --force-switch if-else

MP_INC   := -I$(PORT) -I$(MPTOP) -I$(BUILD) -I$(NEO_INC) -I../build/calypsi
CFLAGS    = --core=65816 $(MODEL) $(MPOPT) -DNDEBUG             -Wno-unknown-attributes $(MP_INC) --list-file=$(@:.o=.lst)
AFLAGS   := --core=65816 $(MODEL)
NEO_CMD_DIR ?= ../build/cmd
PGZ_OUT     := $(NEO_CMD_DIR)/PYTHON.PGZ

LINKER      := aim65-neo-mpy.scm
LNFLAGS_COMMON = $(LINKER) --hosted --initialize-large-data --cstartup=aim65neo --cross-reference
LNFLAGS      = $(LNFLAGS_COMMON) --output-format=raw --list-file=$(BUILD)/mpy.map
LNFLAGS_PGZ  = $(LNFLAGS_COMMON) --output-format=pgz --list-file=$(BUILD)/mpy_pgz.map

# Core MicroPython sources (py/) — excludes unused foreign arch ASM/NLR files
PY_SRC_NAMES := 	mpstate.c nlr.c malloc.c gc.c pystack.c qstr.c vstr.c 	mpprint.c unicode.c mpz.c reader.c lexer.c parse.c scope.c compile.c 	emitcommon.c emitbc.c asmbase.c emitndebug.c formatfloat.c 	parsenumbase.c parsenum.c emitglue.c persistentcode.c runtime.c 	runtime_utils.c scheduler.c nativeglue.c pairheap.c ringbuf.c 	cstack.c stackctrl.c argcheck.c warning.c profile.c map.c obj.c 	objarray.c objattrtuple.c objbool.c objboundmeth.c objcell.c 	objclosure.c objcode.c objcomplex.c objdeque.c objdict.c 	objenumerate.c objexcept.c objfilter.c objfloat.c objfun.c 	objgenerator.c objgetitemiter.c objint.c objint_longlong.c 	objint_mpz.c objlist.c objmap.c objmodule.c objobject.c 	objpolyiter.c objproperty.c objnone.c objnamedtuple.c objrange.c 	objreversed.c objringio.c objset.c objsingleton.c objslice.c 	objstr.c objstrunicode.c objstringio.c objtemplate.c objtuple.c 	objtype.c objzip.c opmethods.c sequence.c stream.c binary.c 	builtinimport.c builtinevex.c builtinhelp.c modarray.c modbuiltins.c 	modcollections.c modgc.c modio.c modmath.c modcmath.c 	modmicropython.c modstring.c modstruct.c modsys.c moderrno.c 	modthread.c modweakref.c vm.c bc.c showbc.c repl.c smallint.c 	frozenmod.c

SHARED_SRC_NAMES := 	readline/readline.c 	runtime/pyexec.c 	runtime/stdout_helpers.c 	runtime/interrupt_char.c 	runtime/sys_stdio_mphal.c

EXTMOD_SRC_NAMES := modmachine.c machine_mem.c modtime.c virtpin.c machine_signal.c

PORT_SRC_NAMES := 	main.c 	mphalport.c 	gccollect.c 	file_neo.c 	modos_neo.c 	nlr_65816_c.c machine_pin.c via_irq_neo.c machine_timer.c machine_spi_neo.c machine_i2c_neo.c modneo.c

PY_OBJS     := $(addprefix $(BUILD)/py/,$(PY_SRC_NAMES:.c=.o))
SHARED_OBJS := $(addprefix $(BUILD)/shared/,$(SHARED_SRC_NAMES:.c=.o))
EXTMOD_OBJS := $(addprefix $(BUILD)/extmod/,$(EXTMOD_SRC_NAMES:.c=.o))
DRIVER_OBJS := $(BUILD)/drivers/bus/softspi.o
PORT_OBJS   := $(addprefix $(BUILD)/port/,$(PORT_SRC_NAMES:.c=.o)) $(BUILD)/port/nlr_65816.o $(BUILD)/port/float32_mathrom.o $(BUILD)/port/via_irq_isr.o
ALL_OBJS    := $(PY_OBJS) $(SHARED_OBJS) $(EXTMOD_OBJS) $(DRIVER_OBJS) $(PORT_OBJS)

# Sources scanned for QSTRs, MP_REGISTER_MODULE, and MP_REGISTER_ROOT_POINTER
SRC_QSTR := 	$(addprefix $(MPTOP)/py/,$(filter-out nlr%,$(PY_SRC_NAMES))) 	$(MPTOP)/shared/readline/readline.c 	$(MPTOP)/shared/runtime/pyexec.c 	$(addprefix $(MPTOP)/extmod/,$(EXTMOD_SRC_NAMES) machine_spi.c machine_i2c.c) $(addprefix $(PORT)/,$(PORT_SRC_NAMES))

.PHONY: all deps clean patch unpatch

deps: $(PATCH_STAMP)

all: $(BUILD)/mpy.raw $(PGZ_OUT)

# ---- Generated headers (mpversion.h, qstrdefs, moduledefs, root_pointers) ----

$(CHECKOUT_STAMP):
	@if [ ! -d "$(MPTOP)/.git" ]; then \
		echo "[INFO] Cloning MicroPython $(MICROPYTHON_TAG) into $(MPTOP)..."; \
		rm -rf $(MPTOP); \
		git clone --depth 1 --single-branch --branch $(MICROPYTHON_TAG) $(MICROPYTHON_URL) $(MPTOP); \
	fi
	@git -C $(MPTOP) checkout -f HEAD
	@rm -rf $(MPTOP)/docs $(MPTOP)/examples $(MPTOP)/lib $(MPTOP)/logo $(MPTOP)/ports
	@touch $@

$(PATCH_STAMP): $(CHECKOUT_STAMP) $(PATCHES)
	@git -C $(MPTOP) checkout -f HEAD
	@rm -rf $(MPTOP)/docs $(MPTOP)/examples $(MPTOP)/lib $(MPTOP)/logo $(MPTOP)/ports
	@for p in $(PATCHES); do \
		if [ -f "$$p" ]; then \
			echo "[PATCH] Applying $$p..."; \
			git -C $(MPTOP) apply --check "$$(pwd)/$$p" >/dev/null 2>&1 && \
			git -C $(MPTOP) apply "$$(pwd)/$$p" || { \
				echo "[ERROR] Failed to apply $$p"; \
				exit 1; \
			}; \
		fi; \
	done
	@touch $@

$(GENHDR): | $(PATCH_STAMP)
	mkdir -p $(GENHDR) $(BUILD)/py $(BUILD)/shared/readline $(BUILD)/shared/runtime $(BUILD)/extmod $(BUILD)/port

$(GENHDR)/mpversion.h: | $(GENHDR)
	$(PYTHON) $(MPTOP)/py/makeversionhdr.py $@

$(GENHDR)/qstr.i.last: $(SRC_QSTR) $(PORT)/mpconfigport.h $(wildcard $(MPTOP)/py/*.h $(MPTOP)/extmod/*.h) | $(GENHDR)/mpversion.h
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py pp $(QCPP) output $@ 	  cflags -I$(PORT) -I$(MPTOP) -I$(BUILD) -I../build/calypsi -DNO_QSTR -DMICROPY_PREVIEW_VERSION_2=0 	  cxxflags sources $(SRC_QSTR) dependencies $(PORT)/mpconfigport.h 	  changed_sources $?

$(GENHDR)/qstrdefs.collected.h: $(GENHDR)/qstr.i.last
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py split qstr $< $(GENHDR)/qstr _
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py cat qstr _ $(GENHDR)/qstr $@

$(GENHDR)/moduledefs.collected: $(GENHDR)/qstr.i.last
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py split module $< $(GENHDR)/module _
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py cat module _ $(GENHDR)/module $@

$(GENHDR)/root_pointers.collected: $(GENHDR)/qstr.i.last
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py split root_pointer $< $(GENHDR)/root_pointer _
	$(PYTHON) $(MPTOP)/py/makeqstrdefs.py cat root_pointer _ $(GENHDR)/root_pointer $@

$(GENHDR)/qstrdefs.generated.h: $(GENHDR)/qstrdefs.collected.h $(PORT)/qstrdefsport.h
	cat $(MPTOP)/py/qstrdefs.h $(PORT)/qstrdefsport.h $(GENHDR)/qstrdefs.collected.h 	  | sed 's/^Q(.*)/"&"/' 	  | $(QCPP) -I$(PORT) -I$(MPTOP) -I$(BUILD) -DNO_QSTR -DMICROPY_PREVIEW_VERSION_2=0 - 	  | sed 's/^"\(Q(.*)\)"/\1/' > $(GENHDR)/qstrdefs.preprocessed.h
	$(PYTHON) $(MPTOP)/py/makeqstrdata.py $(GENHDR)/qstrdefs.preprocessed.h > $@.tmp
	@if cmp -s $@.tmp $@; then rm $@.tmp; else mv $@.tmp $@; fi

$(GENHDR)/moduledefs.h: $(GENHDR)/moduledefs.collected
	$(PYTHON) $(MPTOP)/py/makemoduledefs.py $< > $@.tmp
	@if cmp -s $@.tmp $@; then rm $@.tmp; else mv $@.tmp $@; fi

$(GENHDR)/root_pointers.h: $(GENHDR)/root_pointers.collected
	$(PYTHON) $(MPTOP)/py/make_root_pointers.py $< > $@.tmp
	@if cmp -s $@.tmp $@; then rm $@.tmp; else mv $@.tmp $@; fi

GENERATED := 	$(GENHDR)/mpversion.h 	$(GENHDR)/qstrdefs.generated.h 	$(GENHDR)/moduledefs.h 	$(GENHDR)/root_pointers.h

# Track upstream MicroPython headers & Makefile so re-cloning or re-patching
# $(MPTOP) always invalidates stale $(BUILD)/port/*.o and $(BUILD)/*.o objects.
MP_CORE_HDRS := $(wildcard $(MPTOP)/py/*.h $(MPTOP)/extmod/*.h) $(wildcard $(PORT)/*.h) Makefile

# ---- Compilation rules -------------------------------------------------------

$(BUILD)/py/lexer.o: MPOPT = $(LEXER_OPT)
$(BUILD)/py/vm.o: CFLAGS += $(VM_SWITCH_FLAGS)

$(BUILD)/py/%.o: $(MPTOP)/py/%.c $(MP_CORE_HDRS) $(GENERATED)
	@mkdir -p $(dir $@)
	$(CC) -o $@ $< $(CFLAGS)

$(BUILD)/drivers/bus/%.o: $(MPTOP)/drivers/bus/%.c $(MP_CORE_HDRS) $(GENERATED)
	@mkdir -p $(dir $@)
	$(CC) -o $@ $< $(CFLAGS)

$(BUILD)/extmod/%.o: $(MPTOP)/extmod/%.c $(MP_CORE_HDRS) $(GENERATED)
	@mkdir -p $(dir $@)
	$(CC) -o $@ $< $(CFLAGS)

$(BUILD)/shared/%.o: $(MPTOP)/shared/%.c $(MP_CORE_HDRS) $(GENERATED)
	@mkdir -p $(dir $@)
	$(CC) -o $@ $< $(CFLAGS)

$(BUILD)/port/modneo.o: ../build/calypsi/rom_syms.h
$(BUILD)/port/machine_spi_neo.o: $(MPTOP)/extmod/machine_spi.c
$(BUILD)/port/machine_i2c_neo.o: $(MPTOP)/extmod/machine_i2c.c

$(BUILD)/port/%.o: $(PORT)/%.c $(MP_CORE_HDRS) $(GENERATED)
	@mkdir -p $(dir $@)
	$(CC) -o $@ $< $(CFLAGS)

# ---- Link step ---------------------------------------------------------------

$(BUILD)/mpy.raw: $(ALL_OBJS) $(LINKER) $(NEO_LIBS)
	$(LN) -o $@ $(LNFLAGS) $(ALL_OBJS) $(NEO_LIBS)

$(PGZ_OUT): $(ALL_OBJS) $(LINKER) $(NEO_LIBS)
	@mkdir -p $(dir $@)
	$(LN) -o $@ $(LNFLAGS_PGZ) $(ALL_OBJS) $(NEO_LIBS)

clean:
	rm -rf $(BUILD) $(PGZ_OUT) $(MPTOP)

patch:
	git -C $(MPTOP) apply --check ../patches/calypsi-519.patch && git -C $(MPTOP) apply ../patches/calypsi-519.patch

unpatch:
	git -C $(MPTOP) apply -R ../patches/calypsi-519.patch

$(BUILD)/port/nlr_65816.o: $(PORT)/nlr_65816.s | $(GENHDR)
	as65816 -o $@ $< $(AFLAGS) --list-file=$(@:.o=.lst)

$(BUILD)/port/float32_mathrom.o: $(PORT)/float32_mathrom.s | $(GENHDR)
	as65816 -o $@ $< $(AFLAGS) --list-file=$(@:.o=.lst)

$(BUILD)/port/via_irq_isr.o: $(PORT)/via_irq_isr.s | $(GENHDR)
	as65816 -o $@ $< $(AFLAGS) --list-file=$(@:.o=.lst)
