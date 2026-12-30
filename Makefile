# ============================================================================
# AIM-65 NEO UNIFIED MAKEFILE (Monitor + Language ROMs — Calypsi 65816)
# ============================================================================

AS       := as65816
LD       := ln65816
CC65816  := cc65816
NLIB     := nlib
VENV_PY  := $(CURDIR)/.venv/bin/python3
PYTHON   ?= $(if $(wildcard $(VENV_PY)),$(VENV_PY),python3)
HOST_CC  ?= cc
GFORTRAN ?= gfortran
DOCKER   ?= docker
HOST_CXX         ?= c++
ARDUINO_CLI      ?= $(shell command -v arduino-cli 2>/dev/null || { [ -x "/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli" ] && printf '%s' "/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli"; })
TEENSY_BOARD_URL := https://www.pjrc.com/teensy/package_teensy_index.json
TEENSY_FQBN      := teensy:avr:teensy41
RP2040_BOARD_URL := https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json
RP2040_FQBN      := rp2040:rp2040:adafruit_feather_usb_host:usbstack=tinyusb
OPENFPGALOADER   ?= openFPGALoader
CPLD_SVF         ?= $(BLD_DIR)/cpld/AIM65_CPLD.svf
JTAG_FREQ        ?= 1000000

# ----------------------------------------------------------------------------
# Directories
# ----------------------------------------------------------------------------
SRC_DIR      := src
INC_DIR      := include
LNK_DIR      := linker

LANG_DIR     := languages
LANG_ORIG    := $(LANG_DIR)/orig_roms
LANG_CFG     := $(LANG_DIR)/config
LANG_TOOLS   := $(LANG_DIR)/tools
LANG_SRC     := $(LANG_DIR)/src

BLD_DIR      := build
OBJ_DIR      := $(BLD_DIR)/obj
ROM_DIR      := $(BLD_DIR)/rom
LANG_BLD     := $(BLD_DIR)/lang_orig
PAR_DIR      := $(BLD_DIR)/parity

LINKER_SCRIPT := $(LNK_DIR)/neo_system.scm

# ----------------------------------------------------------------------------
# Assembler & Linker Flags
# ----------------------------------------------------------------------------
ASFLAGS_BASE := --core=65816 --debug -I$(INC_DIR)
ASFLAGS_B0   := $(ASFLAGS_BASE)
ASFLAGS_B20  := $(ASFLAGS_BASE) --code-model=compact --data-model=medium
ASFLAGS_B21  := $(ASFLAGS_BASE) --code-model=compact --data-model=medium
ASFLAGS_B22  := $(ASFLAGS_BASE) --code-model=compact --data-model=medium
ASFLAGS_LANG := --core=65816 --debug

LDFLAGS := --output-format=raw --raw-multiple-memories --no-merge-raw-memories --no-tree-shaking --list-file=$(ROM_DIR)/aim65_neo.txt
PAR_LDFLAGS  := --output-format=raw --raw-multiple-memories --no-tree-shaking --root-symbol START

# ----------------------------------------------------------------------------
# Monitor, SD-DOS & Editor Sources
# ----------------------------------------------------------------------------
BANK0_SRCS := \
	$(SRC_DIR)/monitor_vectors.s \
	$(SRC_DIR)/zpage_shared.s

BANK20_SRCS := \
	$(SRC_DIR)/AIM-65-Monitor-RevB.s \
	$(SRC_DIR)/AIM-65-RTC.s \
	$(SRC_DIR)/AIM-65-UART.s \
	$(SRC_DIR)/AIM-65-KBD.s

BANK21_SRCS := \
	$(SRC_DIR)/AIM-65-SD-DOS.s \
	$(SRC_DIR)/AIM-65-Disassembler-816.s \
	$(SRC_DIR)/AIM-65-Mnemonic_Entry.s \
	$(SRC_DIR)/AIM-65-LineEditor.s

EDITOR_SRCS := \
	$(SRC_DIR)/editor/entry.s \
	$(SRC_DIR)/editor/main.s \
	$(SRC_DIR)/editor/monwrap.s \
	$(SRC_DIR)/editor/term.s \
	$(SRC_DIR)/editor/key.s \
	$(SRC_DIR)/editor/buffer.s \
	$(SRC_DIR)/editor/view.s \
	$(SRC_DIR)/editor/file_io.s \
	$(SRC_DIR)/editor/vars.s

BANK0_OBJS  := $(patsubst $(SRC_DIR)/%.s,$(OBJ_DIR)/%.o,$(BANK0_SRCS))
BANK20_OBJS := $(patsubst $(SRC_DIR)/%.s,$(OBJ_DIR)/%.o,$(BANK20_SRCS))
BANK21_OBJS := $(patsubst $(SRC_DIR)/%.s,$(OBJ_DIR)/%.o,$(BANK21_SRCS))
EDITOR_OBJS := $(patsubst $(SRC_DIR)/%.s,$(OBJ_DIR)/%.o,$(EDITOR_SRCS))

MON_OBJS    := $(BANK0_OBJS) $(BANK20_OBJS) $(BANK21_OBJS) $(EDITOR_OBJS)
DEPS        := $(wildcard $(INC_DIR)/*.h)

# ----------------------------------------------------------------------------
# Language ROM Tools, Inputs & Disassembler Flags
# ----------------------------------------------------------------------------
DISASM       := $(LANG_TOOLS)/dis6502_calypsi.py
HEX2BIN      := $(LANG_TOOLS)/hex2bin.py
MON_MAP      := $(LANG_CFG)/monitor_trampolines.txt

PATCH_BASIC  := $(LANG_TOOLS)/patch_basic_neo.py
PATCH_FORTH  := $(LANG_TOOLS)/patch_forth_neo.py
PATCH_MATH   := $(LANG_TOOLS)/patch_mathpack_neo.py
PATCH_PASCAL := $(LANG_TOOLS)/patch_pascal_neo.py

ORIG_BASIC_B000 := $(LANG_ORIG)/basic/basic_b000.bin
ORIG_BASIC_C000 := $(LANG_ORIG)/basic/basic_c000.bin
ORIG_ASM_D000   := $(LANG_ORIG)/assembler/AIM-65\ Assembler\ R3224.bin
ORIG_FORTH_B000 := $(LANG_ORIG)/forth/AIM65-Forth-ROM2.bin
ORIG_FORTH_C000 := $(LANG_ORIG)/forth/AIM65-Forth-ROM1.bin
ORIG_PL65_B000  := $(LANG_ORIG)/pl65/AIM65-PL65-ROM2.bin
ORIG_PL65_C000  := $(LANG_ORIG)/pl65/AIM65-PL65-ROM1.bin
ORIG_MATH_D000  := $(LANG_ORIG)/forth/mathpack_d000.bin

ORIG_PASCAL_P2  := $(LANG_ORIG)/pascal/R32P2.HEX
ORIG_PASCAL_P3  := $(LANG_ORIG)/pascal/R32P3.HEX
ORIG_PASCAL_P4  := $(LANG_ORIG)/pascal/R32P4.HEX
ORIG_PASCAL_P5  := $(LANG_ORIG)/pascal/R32P5.HEX
ORIG_PASCAL_P6  := $(LANG_ORIG)/pascal/R32P6.HEX

BASIC_FLAGS := --section basic_rom \
	--entry 0xB003 --entry 0xB5A5 --entry 0xCA36 \
	--rts-table 0xB00A-0xB043 --word-table 0xB044-0xB071 --op-table 0xB072-0xB08F

ASM_FLAGS   := --section assembler_rom \
	--entry 0xD68A --entry 0xD690 --entry 0xD69D

FORTH_FLAGS := --section forth_rom \
	--entry 0xB003 \
	--entry 0xB276 --entry 0xB279 --entry 0xB282 --entry 0xB28F \
	--entry 0xB2A8 --entry 0xB2BF --entry 0xB2CD --entry 0xB2DB \
	--entry 0xB2EB --entry 0xB2FE --entry 0xB3B7 --entry 0xB3FF \
	--entry 0xB413 --entry 0xB421

PL65_FLAGS  := --section pl65_rom \
	--entry 0xB610 --entry 0xB651 --entry 0xB678 --entry 0xB67D \
	--entry 0xB697 --entry 0xB6B3 --entry 0xB6D3 --entry 0xB6E1

MATH_FLAGS  := --section mathpack_rom --entry 0xD2B9

PASCAL_16K_FLAGS := --section pascal_16k_rom \
	--word-table 0x4000-0x40DF \
	--noreturn-jsr 0xB29B --noreturn-jsr 0x54D5 \
	--inline1-jsr 0x4A04 \
	--entry 0x40E0 --entry 0x5A50 --entry 0x5A72 --data 0x5A87 \
	--entry 0x5ABA --entry 0x7F9E --entry 0x7FC1 --entry 0x7FFD

PASCAL_P6_FLAGS := --section pascal_p6_rom \
	--word-table 0xB006-0xB07F \
	--word-table 0xBEC9-0xBEEC \
	--noreturn-jsr 0xB29B \
	--inline1-jsr 0x4A04 \
	--entry 0xB000 --entry 0xB003 --entry 0xBE2C --entry 0xBF45

LANG_SRCS := \
	$(LANG_SRC)/basic/basic.s \
	$(LANG_SRC)/assembler/assembler.s \
	$(LANG_SRC)/forth/forth.s \
	$(LANG_SRC)/forth/mathpack.s \
	$(LANG_SRC)/pl65/pl65.s \
	$(LANG_SRC)/pascal/pascal_16k.s \
	$(LANG_SRC)/pascal/pascal_p6.s

LANG_OBJS := $(patsubst $(LANG_SRC)/%.s,$(OBJ_DIR)/languages/%.o,$(LANG_SRCS))

ALL_OBJS  := $(MON_OBJS) $(LANG_OBJS)

# Output Targets
PARITY_STAMP := $(PAR_DIR)/.parity_verified
TARGET_STAMP := $(ROM_DIR)/.build_complete

# ----------------------------------------------------------------------------
# Top-Level Targets
# ----------------------------------------------------------------------------
.DEFAULT_GOAL := all
.PHONY: all build-all parity neo math-rom flash-image calypsi cmd fort fort-host os-sd dual-sd fuzix fuzix-rom fuzix-python clean distclean dirs checksum check-tools setup-deps test test-full test-calypsi test-sddos go-vm test-go-vm python python-vm test-python-vm test-fuzix test-ubasic test-asm test-hw

PYTEST_XDIST = $(shell $(PYTHON) -c "import xdist; print('-n auto')" 2>/dev/null)
PYTEST_FLAGS = $(PYTEST_XDIST) $(if $(K),-k "$(K)") $(if $(M),-m "$(M)") $(PYTEST_ARGS)

# Default workflow: full clean of all generated artifacts followed by complete rebuild
all:
	$(MAKE) distclean
	$(MAKE) build-all

# Incremental build of all ROMs, libraries, target commands, host tools, and OS SD image
build-all: check-tools dirs parity neo math-rom calypsi cmd fort-host python-vm os-sd go-vm fuzix dual-sd flash-image checksum teensy-fpu-host

# Verify Calypsi toolchain is available
check-tools:
	@command -v $(AS)      >/dev/null 2>&1 || { echo "[ERROR] $(AS) not found in PATH. Install the Calypsi 65816 toolchain."; exit 1; }
	@command -v $(LD)      >/dev/null 2>&1 || { echo "[ERROR] $(LD) not found in PATH. Install the Calypsi 65816 toolchain."; exit 1; }
	@command -v $(CC65816) >/dev/null 2>&1 || { echo "[ERROR] $(CC65816) not found in PATH. Install the Calypsi 65816 toolchain."; exit 1; }
	@command -v $(NLIB)    >/dev/null 2>&1 || { echo "[ERROR] $(NLIB) not found in PATH. Install the Calypsi 65816 toolchain."; exit 1; }

# Install Python test dependencies and audit every external tool required by the
# build. Tools marked REQUIRED cause this target to fail if missing; OPTIONAL
# tools (CPLD/Docker) are reported but do not fail.

MICROPYTHON_TAG ?= v1.29.0

setup-deps:
	@rc=0; \
	chk() { \
		if command -v "$$1" >/dev/null 2>&1; then \
			printf '  [OK]       %s\n' "$$1"; \
		else \
			printf '  [MISSING]  %-10s %s\n' "$$1" "$$2"; \
			[ "$$3" = req ] && rc=1; \
		fi; \
	}; \
	echo "======================================================================"; \
	echo "Dependency setup & audit"; \
	echo "======================================================================"; \
	if [ ! -x ".venv/bin/python3" ]; then \
		echo "[INFO] Creating local Python virtualenv (.venv)..."; \
		python3 -m venv .venv; \
	fi; \
	.venv/bin/python3 -c "import pytest, xdist, pytest_sugar, serial, markdown, aiohttp" >/dev/null 2>&1 || { \
		echo "[INFO] Installing Python dependencies into .venv (pytest, pytest-xdist, pytest-sugar, pyserial, markdown, aiohttp)..."; \
		.venv/bin/python3 -m pip install pytest pytest-xdist pytest-sugar pyserial markdown aiohttp; \
	}; \
	$(MAKE) -C Python PYTHON="$(PYTHON)" MICROPYTHON_TAG="$(MICROPYTHON_TAG)" deps; \
	echo ""; \
	echo "Core build (Monitor, SD-DOS, Editor, Language ROMs, Calypsi runtime):"; \
	chk $(AS)       "Calypsi 65816 toolchain" req; \
	chk $(LD)       "Calypsi 65816 toolchain" req; \
	chk $(CC65816)  "Calypsi 65816 toolchain" req; \
	chk $(NLIB)     "Calypsi 65816 toolchain" req; \
	chk $(PYTHON)   "Python 3.7+" req; \
	chk shasum      "ROM parity/checksum targets" req; \
	echo ""; \
	echo "Host tools & Fortran test suite:"; \
	chk $(HOST_CC)  "C99 host compiler (make fort-host)" req; \
	chk $(GFORTRAN) "GNU Fortran (Fortran test suite); macOS: brew install gcc" req; \
	echo ""; \
	echo "Teensy 4.1 NE FPU firmware (host sim + ARM Cortex-M7 cross-compile):"; \
	chk $(HOST_CXX) "C++17 host compiler (firmware/teensy_fpu host sim)" req; \
	ACLI="$(ARDUINO_CLI)"; \
	if [ -z "$$ACLI" ] || [ ! -x "$$ACLI" ]; then \
	    if command -v brew >/dev/null 2>&1; then \
	        echo "[INFO] Installing Arduino IDE via Homebrew (brew install --cask arduino-ide)..."; \
	        brew install --cask arduino-ide || rc=1; \
	        ACLI="/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli"; \
	    fi; \
	fi; \
	if [ -n "$$ACLI" ] && [ -x "$$ACLI" ]; then \
	    printf '  [OK]       arduino-cli (%s)\n' "$$ACLI"; \
	    if "$$ACLI" core list 2>/dev/null | grep -q "^teensy:avr"; then \
	        echo "  [OK]       teensy:avr (Teensy 4.1 core)"; \
	    else \
	        echo "[INFO] Installing PJRC Teensy core (teensy:avr) via arduino-cli..."; \
	        "$$ACLI" config add board_manager.additional_urls "$(TEENSY_BOARD_URL)" >/dev/null 2>&1 || true; \
	        "$$ACLI" core update-index && "$$ACLI" core install teensy:avr || { \
	            echo "  [MISSING]  teensy:avr  Failed to install PJRC Teensy core"; \
	            rc=1; \
	        }; \
	    fi; \
	    if "$$ACLI" core list 2>/dev/null | grep -q "^rp2040:rp2040"; then \
	        echo "  [OK]       rp2040:rp2040 (Adafruit Feather RP2040 core)"; \
	    else \
	        echo "[INFO] Installing earlephilhower RP2040 core (rp2040:rp2040) via arduino-cli..."; \
	        "$$ACLI" config add board_manager.additional_urls "$(RP2040_BOARD_URL)" >/dev/null 2>&1 || true; \
	        "$$ACLI" core update-index && "$$ACLI" core install rp2040:rp2040 || { \
	            echo "  [MISSING]  rp2040:rp2040  Failed to install earlephilhower RP2040 core"; \
	            rc=1; \
	        }; \
	    fi; \
	    chk $(OPENFPGALOADER) "CPLD JTAG programmer (make cpld-detect/cpld-flash); macOS: brew install openfpgaloader" opt; \
	else \
	    echo "  [MISSING]  arduino-ide Install Arduino IDE 2.x (brew install --cask arduino-ide)"; \
	    rc=1; \
	fi; \
	echo ""; \
	echo "Optional - CPLD synthesis (Verilog via Docker Quartus):"; \
	chk $(DOCKER)   "Docker Desktop (make cpld); image pulled automatically" opt; \
	chk iverilog    "Icarus Verilog (CPLD RTL tests); macOS: brew install icarus-verilog" opt; \
	chk vvp         "Icarus Verilog runtime (CPLD RTL tests)" opt; \
	echo ""; \
	echo "Python test dependencies:"; \
	$(PYTHON) -c "import pytest"        >/dev/null 2>&1 && echo "  [OK]       pytest"        || echo "  [MISSING]  pytest"; \
	$(PYTHON) -c "import xdist"         >/dev/null 2>&1 && echo "  [OK]       pytest-xdist"   || echo "  [MISSING]  pytest-xdist"; \
	$(PYTHON) -c "import pytest_sugar"  >/dev/null 2>&1 && echo "  [OK]       pytest-sugar"   || echo "  [MISSING]  pytest-sugar"; \
	echo ""; \
	echo "Agentic AI & RAG tooling (.venv-agent, ctags, rg, OpenCode V2, Ollama, ChromaDB Docker):"; \
	if [ ! -x ".venv-agent/bin/python3" ]; then \
	    echo "[INFO] Creating isolated agent virtualenv (.venv-agent)..."; \
	    python3 -m venv .venv-agent || rc=1; \
	fi; \
	if [ -x ".venv-agent/bin/python3" ]; then \
	    (.venv-agent/bin/python3 -c "import numpy, requests, rank_bm25, mcp, tree_sitter, pypdf" >/dev/null 2>&1 && [ -x ".venv-agent/bin/fortls" ]) || { \
	        echo "[INFO] Installing wheel-only RAG/MCP dependencies into .venv-agent..."; \
	        .venv-agent/bin/python3 -m pip install --no-cache-dir --only-binary=:all: numpy requests rank-bm25 mcp tree-sitter pypdf fortls || rc=1; \
	    }; \
	    if .venv-agent/bin/python3 -c "import numpy, requests, rank_bm25, mcp, tree_sitter, pypdf" >/dev/null 2>&1 && [ -x ".venv-agent/bin/fortls" ]; then \
	        echo "  [OK]       .venv-agent (numpy, requests, rank-bm25, mcp, tree-sitter, pypdf, fortls)"; \
	    else \
	        echo "  [MISSING]  .venv-agent packages"; \
	        rc=1; \
	    fi; \
	fi; \
	UCTAGS=$$(command -v ctags 2>/dev/null || true); \
	if [ -z "$$UCTAGS" ] || ! "$$UCTAGS" --version 2>/dev/null | grep -qi "Universal Ctags"; then \
	    for p in /usr/local/bin/ctags /opt/homebrew/bin/ctags; do \
	        if [ -x "$$p" ] && "$$p" --version 2>/dev/null | grep -qi "Universal Ctags"; then UCTAGS="$$p"; break; fi; \
	    done; \
	fi; \
	if [ -z "$$UCTAGS" ] || ! "$$UCTAGS" --version 2>/dev/null | grep -qi "Universal Ctags"; then \
	    if command -v brew >/dev/null 2>&1; then \
	        echo "[INFO] Installing Universal Ctags via Homebrew (brew install universal-ctags)..."; \
	        brew install universal-ctags || rc=1; \
	        UCTAGS=$$(command -v ctags 2>/dev/null || true); \
	    fi; \
	fi; \
	if [ -n "$$UCTAGS" ] && "$$UCTAGS" --version 2>/dev/null | grep -qi "Universal Ctags"; then \
	    printf '  [OK]       universal-ctags (%s)\n' "$$UCTAGS"; \
	else \
	    echo "  [MISSING]  universal-ctags (macOS BSD ctags unsupported; run: brew install universal-ctags)"; \
	    rc=1; \
	fi; \
	if ! command -v rg >/dev/null 2>&1 && command -v brew >/dev/null 2>&1; then \
	    echo "[INFO] Installing ripgrep via Homebrew (brew install ripgrep)..."; \
	    brew install ripgrep || rc=1; \
	fi; \
	chk rg "ripgrep (exact code search); macOS: brew install ripgrep" req; \
	if ! command -v opencode >/dev/null 2>&1 && command -v brew >/dev/null 2>&1; then \
	    echo "[INFO] Installing OpenCode V2 via Homebrew (brew install anomalyco/tap/opencode-v2)..."; \
	    brew install anomalyco/tap/opencode-v2 || true; \
	fi; \
	if command -v opencode >/dev/null 2>&1; then \
	    OC_VER=$$(opencode --version 2>/dev/null | head -n 1); \
	    printf '  [OK]       opencode (%s)\n' "$$OC_VER"; \
	else \
	    echo "  [MISSING]  opencode (install: brew install anomalyco/tap/opencode-v2 or curl -fsSL https://opencode.ai/v2/install | bash)"; \
	fi; \
	if command -v ollama >/dev/null 2>&1; then \
	    echo "  [OK]       ollama"; \
	    if ollama list >/dev/null 2>&1; then \
	        if ollama list 2>/dev/null | grep -q "^nomic-embed-text"; then \
	            echo "  [OK]       ollama model: nomic-embed-text"; \
	        else \
	            echo "[INFO] Pulling Ollama embedding model (nomic-embed-text)..."; \
	            ollama pull nomic-embed-text && echo "  [OK]       ollama model: nomic-embed-text" || echo "  [MISSING]  ollama model: nomic-embed-text"; \
	        fi; \
	    else \
	        echo "  [WARN]     ollama daemon not running (start Ollama to verify/pull nomic-embed-text)"; \
	    fi; \
	else \
	    echo "  [MISSING]  ollama (install from https://ollama.com for local embeddings)"; \
	fi; \
	if curl -sf --connect-timeout 1 --max-time 2 http://127.0.0.1:8765/api/v2/heartbeat >/dev/null 2>&1; then \
	    echo "  [OK]       chromadb (Docker @ 127.0.0.1:8765)"; \
	elif command -v $(DOCKER) >/dev/null 2>&1; then \
	    echo "  [IDLE]     chromadb (stopped; auto-starts on demand via make rag-up / scripts/ensure_docker.sh rag)"; \
	else \
	    echo "  [MISSING]  docker (needed for CPLD synthesis and ChromaDB RAG)"; \
	fi; \
	echo "======================================================================"; \
	if [ "$$rc" -ne 0 ]; then \
		echo "[ERROR] One or more required dependencies are missing."; \
		exit 1; \
	fi; \
	echo "All required dependencies present."

# Fast test suite (skips @pytest.mark.slow); override with K="pattern" or M="expr"
test: setup-deps build-all
	$(PYTHON) -m pytest $(if $(M),,-m "not slow") $(PYTEST_FLAGS)

test-full: setup-deps build-all
	$(PYTHON) -m pytest $(PYTEST_FLAGS)

test-calypsi: setup-deps build-all
	$(PYTHON) -m pytest tests/test_calypsi_c_runtime.py $(PYTEST_FLAGS)

test-sddos: setup-deps build-all
	$(PYTHON) -m pytest tests/test_sd_dos_*.py $(if $(M),,-m "not slow") $(PYTEST_FLAGS)

test-go-vm: setup-deps build-all
	$(PYTHON) -m pytest tests/test_go_vm.py $(PYTEST_FLAGS)

test-python-vm: setup-deps build-all
	$(PYTHON) -m pytest tests/test_python*.py $(PYTEST_FLAGS)

test-fuzix: check-tools dirs neo fuzix
	$(PYTHON) -m pytest tests/test_fuzix*.py $(PYTEST_FLAGS)

test-ubasic: check-tools dirs neo fuzix
	$(PYTHON) -m pytest tests/test_fuzix_ubasic.py tests/test_fuzix_ubasic_net.py $(PYTEST_FLAGS)

test-asm: check-tools dirs neo fuzix
	$(PYTHON) -m pytest -p no:sugar tests/test_fuzix_asm_toolchain.py $(PYTEST_FLAGS)

# Real hardware tests over USB-UART (requires flashed SD card + board at Monitor '<' prompt)
# Usage: make test-hw HW_PORT=/dev/cu.usbserial-XXXX [HW_BAUD=115200] [K="pattern"]
HW_BAUD       ?= 115200
HW_CHAR_DELAY ?= 0.002
HW_TEST_FILES ?= tests/test_boot_and_regs.py tests/test_disassembler_816.py tests/test_os_commands.py tests/test_languages.py tests/test_sd_dos_path_and_tab.py tests/test_sd_dos_wildcards.py

test-hw:
	@if [ -z "$(HW_PORT)" ]; then \
		echo "ERROR: Set HW_PORT=/dev/cu.usb... (available ports:)"; \
		ls -1 /dev/cu.usb* 2>/dev/null || echo "  (no /dev/cu.usb* devices found)"; \
		exit 1; \
	fi
	@$(PYTHON) -c "import serial" >/dev/null 2>&1 || { echo "ERROR: pyserial missing (run: $(PYTHON) -m pip install pyserial)"; exit 1; }
	$(PYTHON) -m pytest -v -n 0 --hw-port $(HW_PORT) --hw-baud $(HW_BAUD) --hw-char-delay $(HW_CHAR_DELAY) $(if $(K),-k "$(K)",) $(HW_TEST_FILES)

neo: dirs $(TARGET_STAMP)

MATH_ROM_BIN   := $(BLD_DIR)/build_math_rom
MATH_ROM_RAW   := $(ROM_DIR)/Math_ROM.raw
MATH_OPT_OBJ   := $(BLD_DIR)/obj/fp_opt.o
MATH_TRANS_OBJ := $(BLD_DIR)/obj/fp_trans.o
MATH_TEENSY_OBJ := $(BLD_DIR)/obj/teensy_fpu.o
MATH_TRANS_TBL := $(SRC_DIR)/math_rom/trans_tbl.inc
MATH_OPT_RAW   := $(ROM_DIR)/math_opt.raw
MATH_SYM_INC   := $(BLD_DIR)/calypsi/math_syms.inc
MATH_SYM_H     := $(BLD_DIR)/calypsi/math_syms.h

$(MATH_ROM_BIN): tools/build_math_rom.c $(SRC_DIR)/cmd/fort/cg_num32.c $(SRC_DIR)/cmd/fort/cg_num32.h $(SRC_DIR)/cmd/fort/forneo.h
	@mkdir -p $(BLD_DIR)
	$(HOST_CC) -O2 -I$(SRC_DIR)/cmd/fort -o $@ tools/build_math_rom.c $(SRC_DIR)/cmd/fort/cg_num32.c

$(MATH_TRANS_TBL): tools/gen_trans_tables.py
	$(PYTHON) tools/gen_trans_tables.py $@

$(MATH_OPT_OBJ): $(SRC_DIR)/math_rom/fp_opt.s $(SRC_DIR)/math_rom/qsqr_tbl.inc
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_LANG) -I$(SRC_DIR)/math_rom --list-file=$(@:.o=.lst) -o $@ $<

$(MATH_TRANS_OBJ): $(SRC_DIR)/math_rom/fp_trans.s $(MATH_TRANS_TBL)
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_LANG) -I$(SRC_DIR)/math_rom --list-file=$(@:.o=.lst) -o $@ $<

$(MATH_TEENSY_OBJ): $(SRC_DIR)/math_rom/teensy_fpu.s
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_LANG) -I$(SRC_DIR)/math_rom --list-file=$(@:.o=.lst) -o $@ $<

$(MATH_OPT_RAW): $(MATH_OPT_OBJ) $(MATH_TRANS_OBJ) $(MATH_TEENSY_OBJ) linker/math_opt.scm
	@mkdir -p $(ROM_DIR)
	$(LD) linker/math_opt.scm $(MATH_OPT_OBJ) $(MATH_TRANS_OBJ) $(MATH_TEENSY_OBJ) -o $(ROM_DIR)/math_opt.bin --output-format=raw --no-tree-shaking --list-file=$(ROM_DIR)/math_opt.txt

$(MATH_ROM_RAW) $(MATH_SYM_INC) $(MATH_SYM_H): $(MATH_ROM_BIN) $(MATH_OPT_RAW)
	@mkdir -p $(ROM_DIR) $(BLD_DIR)/calypsi
	$(MATH_ROM_BIN) --opt $(MATH_OPT_RAW) $(MATH_ROM_RAW) $(MATH_SYM_INC) $(MATH_SYM_H)

math-rom: dirs $(MATH_ROM_RAW) $(MATH_SYM_INC) $(MATH_SYM_H)

calypsi: neo math-rom check-tools
	$(MAKE) -C calypsi PYTHON="$(PYTHON)"

go-vm: calypsi
	@mkdir -p go_neo/build/phase2
	cd go_neo/gozc && go build -o ../build/phase2/gozc .
	$(MAKE) -C go_neo/vm all

python: python-vm
python-vm: calypsi
	$(MAKE) -C Python PYTHON="$(PYTHON)" MICROPYTHON_TAG="$(MICROPYTHON_TAG)" deps
	$(MAKE) -C Python PYTHON="$(PYTHON)" all ../build/cmd/PYTHON.PGZ

cmd: calypsi
	$(MAKE) -C $(SRC_DIR)/cmd

fort-host: calypsi
	$(MAKE) -C $(SRC_DIR)/cmd/fort host

fort: calypsi fort-host
	$(MAKE) -C $(SRC_DIR)/cmd ../../build/cmd/FORT.PGZ

os-sd: neo cmd fort-host go-vm python-vm
	$(PYTHON) tools/build_os_sd.py

DUAL_ACTIVE ?= fat
dual-sd: os-sd fuzix
	$(PYTHON) tools/build_dual_sd.py --active $(DUAL_ACTIVE)

FUZIX_ROM_RAW  := $(ROM_DIR)/Fuzix_ROM.raw
FLASH_512K_BIN := $(ROM_DIR)/aim65_neo_flash_512k.bin

fuzix: check-tools dirs math-rom
	$(MAKE) -C fuzix HOSTCC="$(HOST_CC)" PYTHON="$(PYTHON)"

fuzix-rom: check-tools dirs
	$(MAKE) -C fuzix HOSTCC="$(HOST_CC)" PYTHON="$(PYTHON)" rom

fuzix-python: check-tools dirs math-rom
	$(MAKE) -C fuzix HOSTCC="$(HOST_CC)" PYTHON="$(PYTHON)" libc micropython sd

$(FLASH_512K_BIN): $(TARGET_STAMP) $(MATH_ROM_RAW) $(FUZIX_ROM_RAW) tools/build_flash_image.py
	$(PYTHON) tools/build_flash_image.py --rom-dir $(ROM_DIR) --out $@

flash-image: neo math-rom fuzix-rom $(FLASH_512K_BIN)

dirs:
	@mkdir -p $(OBJ_DIR) $(ROM_DIR) $(LANG_BLD) $(PAR_DIR)

# ============================================================================
# STEP 0: CONCATENATE & CONVERT ORIGINAL LANGUAGE ROM IMAGES
# ============================================================================

$(LANG_BLD)/basic/basic_orig_8k.bin: $(ORIG_BASIC_B000) $(ORIG_BASIC_C000)
	@mkdir -p $(dir $@)
	cat "$(ORIG_BASIC_B000)" "$(ORIG_BASIC_C000)" > $@

$(LANG_BLD)/assembler/asm_orig_4k.bin: $(ORIG_ASM_D000)
	@mkdir -p $(dir $@)
	cp $(ORIG_ASM_D000) $@

$(LANG_BLD)/forth/forth_orig_8k.bin: $(ORIG_FORTH_B000) $(ORIG_FORTH_C000)
	@mkdir -p $(dir $@)
	cat "$(ORIG_FORTH_B000)" "$(ORIG_FORTH_C000)" > $@

$(LANG_BLD)/pl65/pl65_orig_8k.bin: $(ORIG_PL65_B000) $(ORIG_PL65_C000)
	@mkdir -p $(dir $@)
	cat "$(ORIG_PL65_B000)" "$(ORIG_PL65_C000)" > $@

$(LANG_BLD)/pascal/pascal_orig_16k.bin: $(ORIG_PASCAL_P2) $(ORIG_PASCAL_P3) $(ORIG_PASCAL_P4) $(ORIG_PASCAL_P5) $(HEX2BIN)
	@mkdir -p $(dir $@)
	$(PYTHON) $(HEX2BIN) $(ORIG_PASCAL_P2) $(LANG_BLD)/pascal/p2.bin 0x1000
	$(PYTHON) $(HEX2BIN) $(ORIG_PASCAL_P3) $(LANG_BLD)/pascal/p3.bin 0x1000
	$(PYTHON) $(HEX2BIN) $(ORIG_PASCAL_P4) $(LANG_BLD)/pascal/p4.bin 0x1000
	$(PYTHON) $(HEX2BIN) $(ORIG_PASCAL_P5) $(LANG_BLD)/pascal/p5.bin 0x1000
	cat $(LANG_BLD)/pascal/p2.bin $(LANG_BLD)/pascal/p3.bin $(LANG_BLD)/pascal/p4.bin $(LANG_BLD)/pascal/p5.bin > $@

$(LANG_BLD)/pascal/pascal_p6_orig_4k.bin: $(ORIG_PASCAL_P6) $(HEX2BIN)
	@mkdir -p $(dir $@)
	$(PYTHON) $(HEX2BIN) $(ORIG_PASCAL_P6) $@ 0x1000

# ============================================================================
# STEP 1: BYTE-EXACT PARITY VERIFICATION (--parity -> build/parity/*.raw)
# ============================================================================

parity: $(PARITY_STAMP)

$(PARITY_STAMP): $(LANG_BLD)/basic/basic_orig_8k.bin \
                 $(LANG_BLD)/assembler/asm_orig_4k.bin \
                 $(LANG_BLD)/forth/forth_orig_8k.bin \
                 $(LANG_BLD)/pl65/pl65_orig_8k.bin \
                 $(LANG_BLD)/pascal/pascal_orig_16k.bin \
                 $(LANG_BLD)/pascal/pascal_p6_orig_4k.bin \
                 $(DISASM) $(MON_MAP)
	@echo "======================================================================"
	@echo "STAGE 1: Disassembling & Verifying Byte-Exact Parity (Orig 0xExxx)"
	@echo "======================================================================"
	@mkdir -p $(PAR_DIR)/basic $(PAR_DIR)/assembler $(PAR_DIR)/forth $(PAR_DIR)/pl65 $(PAR_DIR)/pascal
	$(PYTHON) $(DISASM) $(LANG_BLD)/basic/basic_orig_8k.bin 0xB000 --parity --monitor-map $(MON_MAP) $(BASIC_FLAGS) --out $(PAR_DIR)/basic/basic.s --scm-out $(PAR_DIR)/basic/basic.scm
	$(PYTHON) $(DISASM) $(LANG_BLD)/assembler/asm_orig_4k.bin 0xD000 --parity --monitor-map $(MON_MAP) $(ASM_FLAGS) --out $(PAR_DIR)/assembler/assembler.s --scm-out $(PAR_DIR)/assembler/assembler.scm
	$(PYTHON) $(DISASM) $(LANG_BLD)/forth/forth_orig_8k.bin 0xC000 --parity --monitor-map $(MON_MAP) $(FORTH_FLAGS) --out $(PAR_DIR)/forth/forth.s --scm-out $(PAR_DIR)/forth/forth.scm
	$(PYTHON) $(DISASM) $(LANG_BLD)/pl65/pl65_orig_8k.bin 0xC000 --parity --monitor-map $(MON_MAP) $(PL65_FLAGS) --out $(PAR_DIR)/pl65/pl65.s --scm-out $(PAR_DIR)/pl65/pl65.scm
	$(PYTHON) $(DISASM) $(LANG_BLD)/pascal/pascal_orig_16k.bin 0x4000 --parity --monitor-map $(MON_MAP) $(PASCAL_16K_FLAGS) --out $(PAR_DIR)/pascal/pascal_16k.s --scm-out $(PAR_DIR)/pascal/pascal_16k.scm
	$(PYTHON) $(DISASM) $(LANG_BLD)/pascal/pascal_p6_orig_4k.bin 0xB000 --parity --monitor-map $(MON_MAP) $(PASCAL_P6_FLAGS) --out $(PAR_DIR)/pascal/pascal_p6.s --scm-out $(PAR_DIR)/pascal/pascal_p6.scm
	$(AS) $(ASFLAGS_LANG) -o $(PAR_DIR)/basic/basic.o $(PAR_DIR)/basic/basic.s
	$(LD) $(PAR_DIR)/basic/basic.scm $(PAR_DIR)/basic/basic.o -o $(PAR_DIR)/basic_8k.raw $(PAR_LDFLAGS)
	$(AS) $(ASFLAGS_LANG) -o $(PAR_DIR)/assembler/assembler.o $(PAR_DIR)/assembler/assembler.s
	$(LD) $(PAR_DIR)/assembler/assembler.scm $(PAR_DIR)/assembler/assembler.o -o $(PAR_DIR)/assembler_4k.raw $(PAR_LDFLAGS)
	$(AS) $(ASFLAGS_LANG) -o $(PAR_DIR)/forth/forth.o $(PAR_DIR)/forth/forth.s
	$(LD) $(PAR_DIR)/forth/forth.scm $(PAR_DIR)/forth/forth.o -o $(PAR_DIR)/forth_8k.raw $(PAR_LDFLAGS)
	$(AS) $(ASFLAGS_LANG) -o $(PAR_DIR)/pl65/pl65.o $(PAR_DIR)/pl65/pl65.s
	$(LD) $(PAR_DIR)/pl65/pl65.scm $(PAR_DIR)/pl65/pl65.o -o $(PAR_DIR)/pl65_8k.raw $(PAR_LDFLAGS)
	$(AS) $(ASFLAGS_LANG) -o $(PAR_DIR)/pascal/pascal_16k.o $(PAR_DIR)/pascal/pascal_16k.s
	$(LD) $(PAR_DIR)/pascal/pascal_16k.scm $(PAR_DIR)/pascal/pascal_16k.o -o $(PAR_DIR)/pascal_16k.raw $(PAR_LDFLAGS)
	$(AS) $(ASFLAGS_LANG) -o $(PAR_DIR)/pascal/pascal_p6.o $(PAR_DIR)/pascal/pascal_p6.s
	$(LD) $(PAR_DIR)/pascal/pascal_p6.scm $(PAR_DIR)/pascal/pascal_p6.o -o $(PAR_DIR)/pascal_p6_4k.raw $(PAR_LDFLAGS)
	@for pair in \
		"BASIC:$(LANG_BLD)/basic/basic_orig_8k.bin:$(PAR_DIR)/basic_8k.raw" \
		"Assembler:$(LANG_BLD)/assembler/asm_orig_4k.bin:$(PAR_DIR)/assembler_4k.raw" \
		"Forth:$(LANG_BLD)/forth/forth_orig_8k.bin:$(PAR_DIR)/forth_8k.raw" \
		"PL/65:$(LANG_BLD)/pl65/pl65_orig_8k.bin:$(PAR_DIR)/pl65_8k.raw" \
		"Pascal 16K:$(LANG_BLD)/pascal/pascal_orig_16k.bin:$(PAR_DIR)/pascal_16k.raw" \
		"Pascal P6:$(LANG_BLD)/pascal/pascal_p6_orig_4k.bin:$(PAR_DIR)/pascal_p6_4k.raw"; do \
		NAME=$${pair%%:*}; REST=$${pair#*:}; ORIG=$${REST%%:*}; NEW=$${REST#*:}; \
		ORIG_SHA=$$(shasum -a 256 "$$ORIG" | awk '{print $$1}'); \
		NEW_SHA=$$(shasum -a 256 "$$NEW" | awk '{print $$1}'); \
		if [ "$$ORIG_SHA" = "$$NEW_SHA" ]; then \
			echo "[PASS] $$NAME parity verified ($$NEW_SHA)"; \
		else \
			echo "[FAIL] $$NAME parity mismatch! Orig=$$ORIG_SHA New=$$NEW_SHA"; \
			exit 1; \
		fi; \
	done
	@touch $@

# ============================================================================
# STEP 2A: GENERATE .EXTERN-LINKED LANGUAGE SOURCES (languages/src/*/*.s)
# ============================================================================

$(LANG_SRC)/basic/basic.s: $(LANG_BLD)/basic/basic_orig_8k.bin $(DISASM) $(MON_MAP) $(PATCH_BASIC)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0xB000 --monitor-map $(MON_MAP) $(BASIC_FLAGS) --out $@
	$(PYTHON) $(PATCH_BASIC) $@

$(LANG_SRC)/forth/forth.s: $(LANG_BLD)/forth/forth_orig_8k.bin $(DISASM) $(MON_MAP) $(PATCH_FORTH)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0xB000 --monitor-map $(MON_MAP) $(FORTH_FLAGS) --out $@
	$(PYTHON) $(PATCH_FORTH) $@

$(LANG_SRC)/assembler/assembler.s: $(LANG_BLD)/assembler/asm_orig_4k.bin $(DISASM) $(MON_MAP)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0xD000 --monitor-map $(MON_MAP) $(ASM_FLAGS) --out $@

$(LANG_SRC)/pl65/pl65.s: $(LANG_BLD)/pl65/pl65_orig_8k.bin $(DISASM) $(MON_MAP)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0xB000 --monitor-map $(MON_MAP) $(PL65_FLAGS) --out $@

$(LANG_SRC)/forth/mathpack.s: $(ORIG_MATH_D000) $(DISASM) $(MON_MAP) $(PATCH_MATH)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0xD000 --monitor-map $(MON_MAP) $(MATH_FLAGS) --out $@
	$(PYTHON) $(PATCH_MATH) $@

$(LANG_SRC)/pascal/pascal_16k.s: $(LANG_BLD)/pascal/pascal_orig_16k.bin $(DISASM) $(MON_MAP) $(PATCH_PASCAL)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0x4000 --monitor-map $(MON_MAP) $(PASCAL_16K_FLAGS) --out $@
	$(PYTHON) $(PATCH_PASCAL) $@

$(LANG_SRC)/pascal/pascal_p6.s: $(LANG_BLD)/pascal/pascal_p6_orig_4k.bin $(DISASM) $(MON_MAP) $(PATCH_PASCAL)
	@mkdir -p $(dir $@)
	$(PYTHON) $(DISASM) $< 0xB000 --monitor-map $(MON_MAP) $(PASCAL_P6_FLAGS) --out $@
	$(PYTHON) $(PATCH_PASCAL) $@

# ============================================================================
# STEP 2B: ASSEMBLE MONITOR, SUBSYSTEMS & LANGUAGE ROMS
# ============================================================================

# Bank 0 Bridge & Shared ZP
$(BANK0_OBJS): $(OBJ_DIR)/%.o: $(SRC_DIR)/%.s $(DEPS)
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_B0) --list-file=$(@:.o=.lst) -o $@ $<

# Monitor Modules
$(BANK20_OBJS): $(OBJ_DIR)/%.o: $(SRC_DIR)/%.s $(DEPS)
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_B20) --list-file=$(@:.o=.lst) -o $@ $<

# SD-DOS Modules
$(BANK21_OBJS): $(OBJ_DIR)/%.o: $(SRC_DIR)/%.s $(DEPS)
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_B21) --list-file=$(@:.o=.lst) -o $@ $<

# Editor Modules
$(EDITOR_OBJS): $(OBJ_DIR)/%.o: $(SRC_DIR)/%.s $(DEPS)
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_B22) --list-file=$(@:.o=.lst) -o $@ $<

# Language ROM Modules (depend on parity verification completing first)
$(LANG_OBJS): $(OBJ_DIR)/languages/%.o: $(LANG_SRC)/%.s $(PARITY_STAMP)
	@mkdir -p $(dir $@)
	$(AS) $(ASFLAGS_LANG) --list-file=$(@:.o=.lst) -o $@ $<

# ============================================================================
# STEP 2C: UNIFIED SINGLE-PASS LINK INTO .RAW ROM IMAGES
# ============================================================================

$(TARGET_STAMP): $(ALL_OBJS) $(LINKER_SCRIPT)
	@echo "======================================================================"
	@echo "STAGE 2: Linking Monitor + Language ROMs via $(LINKER_SCRIPT)"
	@echo "======================================================================"
	$(LD) $(LINKER_SCRIPT) $(ALL_OBJS) -o $(ROM_DIR)/aim65_neo.bin $(LDFLAGS)
	@touch $@
	@ls -lh $(ROM_DIR)/*.raw

checksum: $(TARGET_STAMP) $(MATH_ROM_RAW) $(FUZIX_ROM_RAW)
	@cd $(ROM_DIR) && shasum -a 256 *.raw $(notdir $(FLASH_512K_BIN))

clean:
	$(MAKE) -C calypsi clean
	$(MAKE) -C $(SRC_DIR)/cmd clean
	$(MAKE) -C $(SRC_DIR)/cmd/fort clean
	$(MAKE) -C go_neo/vm clean
	$(MAKE) -C Python clean
	$(MAKE) -C fuzix clean
	$(MAKE) -C firmware/teensy_fpu clean
	rm -rf $(BLD_DIR) fuzix/upstream Python/micropython

distclean: clean
	rm -rf $(LANG_SRC)

# ============================================================================
# CPLD SYNTHESIS & VERIFICATION (Altera MAX II EPM570T100C5 via Docker Quartus)
# ============================================================================

.PHONY: cpld-test cpld-test-wave cpld-verify cpld cpld-clean

cpld-test:
	@command -v iverilog >/dev/null 2>&1 || { echo "[ERROR] iverilog not found. Install via: brew install icarus-verilog"; exit 1; }
	@mkdir -p $(BLD_DIR)/cpld
	iverilog -g2005 -Wall -o $(BLD_DIR)/cpld/tb_cpld.vvp hdl/cpld/AIM65_CPLD.v hdl/cpld/tb_cpld.v
	vvp $(BLD_DIR)/cpld/tb_cpld.vvp

cpld-test-wave:
	@command -v iverilog >/dev/null 2>&1 || { echo "[ERROR] iverilog not found. Install via: brew install icarus-verilog"; exit 1; }
	@mkdir -p $(BLD_DIR)/cpld
	iverilog -g2005 -Wall -o $(BLD_DIR)/cpld/tb_cpld.vvp hdl/cpld/AIM65_CPLD.v hdl/cpld/tb_cpld.v
	vvp $(BLD_DIR)/cpld/tb_cpld.vvp +vcd=$(BLD_DIR)/cpld/tb_cpld.vcd

cpld-verify:
	$(PYTHON) tools/check_cpld_timing.py

cpld: cpld-test
	./tools/build_cpld.sh
	$(MAKE) cpld-verify

cpld-clean:
	rm -rf $(BLD_DIR)/cpld

# ============================================================================
# TEENSY 4.1 NE FPU FIRMWARE (Host Simulation & ARM Cortex-M7 Cross-Compile)
# ============================================================================
.PHONY: teensy-fpu-host teensy-fpu teensy-fpu-audit

teensy-fpu-host:
	$(MAKE) -C firmware/teensy_fpu all

firmware/teensy_fpu/teensy_fpu.ino:
	printf '// Sketch marker; setup() and FASTRUN loop() live in src/main.cpp\n' > $@

teensy-fpu: firmware/teensy_fpu/teensy_fpu.ino
	@[ -n "$(ARDUINO_CLI)" ] && [ -x "$(ARDUINO_CLI)" ] || { echo "[ERROR] arduino-cli not found. Run 'make setup-deps'."; exit 1; }
	@mkdir -p $(BLD_DIR)/teensy_fpu
	"$(ARDUINO_CLI)" compile \
	    --fqbn $(TEENSY_FQBN) \
	    --output-dir $(BLD_DIR)/teensy_fpu \
	    firmware/teensy_fpu

teensy-fpu-audit: teensy-fpu
	@OBJDUMP=$$(find "$$HOME/Library/Arduino15/packages/teensy" "$$HOME/.arduino15/packages/teensy" -name "arm-none-eabi-objdump" 2>/dev/null | head -n 1); \
	[ -n "$$OBJDUMP" ] || { echo "[ERROR] arm-none-eabi-objdump not found in Arduino15 teensy package."; exit 1; }; \
	ELF="$(BLD_DIR)/teensy_fpu/teensy_fpu.ino.elf"; \
	echo "=== 1. Check .text.itcm (FASTRUN) placement ==="; \
	"$$OBJDUMP" -t "$$ELF" | grep -E "(loop|FpuCore)" | sort; \
	echo ""; \
	echo "=== 2. Check VFPv5 hardware FP instructions vs. soft-float ==="; \
	"$$OBJDUMP" -d "$$ELF" | grep -E "\b(vadd\.f32|vsub\.f32|vmul\.f32|vdiv\.f32|vsqrt\.f32|sdiv)\b" | head -n 20; \
	"$$OBJDUMP" -t "$$ELF" | grep -E "__aeabi_f(add|sub|mul|div)" || echo "[OK] No soft-float __aeabi_f* calls found"; \
	echo ""; \
	echo "=== 3. Disassemble loop() (verify GPIO6/7/8 + cpsid/cpsie bracketing) ==="; \
	"$$OBJDUMP" -d --demangle "$$ELF" | awk '/<loop>:/,/^$$/' | head -n 90

# ============================================================================
# RP2040 ON-BOARD CPLD JTAG PROGRAMMER (Adafruit Feather RP2040 USB Host)
# ============================================================================
.PHONY: rp2040-jtag-host rp2040-jtag cpld-detect cpld-flash

rp2040-jtag-host: firmware/rp2040_jtag/djtag_core.h firmware/rp2040_jtag/test/test_djtag_sim.cpp
	@mkdir -p $(BLD_DIR)/rp2040_jtag
	$(HOST_CXX) -std=c++17 -Wall -Wextra -Werror firmware/rp2040_jtag/test/test_djtag_sim.cpp -o $(BLD_DIR)/rp2040_jtag/test_djtag_sim
	$(BLD_DIR)/rp2040_jtag/test_djtag_sim

rp2040-jtag: firmware/rp2040_jtag/rp2040_jtag.ino
	@[ -n "$(ARDUINO_CLI)" ] && [ -x "$(ARDUINO_CLI)" ] || { echo "[ERROR] arduino-cli not found. Run 'make setup-deps'."; exit 1; }
	@if ! "$(ARDUINO_CLI)" core list 2>/dev/null | grep -q "^rp2040:rp2040"; then \
		echo "[INFO] Installing earlephilhower rp2040 core via arduino-cli..."; \
		"$(ARDUINO_CLI)" config add board_manager.additional_urls "$(RP2040_BOARD_URL)" >/dev/null 2>&1 || true; \
		"$(ARDUINO_CLI)" core update-index && "$(ARDUINO_CLI)" core install rp2040:rp2040; \
	fi
	@mkdir -p $(BLD_DIR)/rp2040_jtag
	"$(ARDUINO_CLI)" compile \
	    --fqbn $(RP2040_FQBN) \
	    --output-dir $(BLD_DIR)/rp2040_jtag \
	    firmware/rp2040_jtag

cpld-detect:
	@command -v $(OPENFPGALOADER) >/dev/null 2>&1 || { echo "[ERROR] openFPGALoader not found. Install via: brew install openfpgaloader"; exit 1; }
	$(OPENFPGALOADER) -c dirtyJtag --freq $(JTAG_FREQ) --detect

cpld-flash: cpld
	@command -v $(OPENFPGALOADER) >/dev/null 2>&1 || { echo "[ERROR] openFPGALoader not found. Install via: brew install openfpgaloader"; exit 1; }
	$(OPENFPGALOADER) -c dirtyJtag --freq $(JTAG_FREQ) $(CPLD_SVF)

# On-demand RAG vector database lifecycle (does not run during setup-deps)
.PHONY: rag-up rag-stop rag-index
rag-up:
	@DOCKER="$(DOCKER)" ./scripts/ensure_docker.sh rag

rag-index:
	@./.venv-agent/bin/python3 tools/mcp_rag/indexer.py

rag-stop:
	@if [ -f "docker/docker-compose.rag.yml" ] && command -v $(DOCKER) >/dev/null 2>&1 && $(DOCKER) info >/dev/null 2>&1; then \
	    $(DOCKER) compose -f docker/docker-compose.rag.yml stop; \
	else \
	    echo "[INFO] Docker daemon not running; ChromaDB already stopped."; \
	fi
