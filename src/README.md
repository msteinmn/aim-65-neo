# AIM-65 NEO Firmware & Utilities (`src/`)

`src/` contains the **65C816 Monitor, FAT16 SD-DOS, full-screen Editor, Shared Math ROM assembly, and SD-DOS `.PGZ` command utilities** (including the dual-OS **FOR-NEO** Fortran 77 compiler) for the **AIM-65 NEO** (WDC W65C816S).

> **Related top-level trees:** Two components described alongside firmware live at the **repository root** rather than inside `src/`:
> * **`calypsi/`** (repo root) — Calypsi 65816 C runtime (`libaim65neo.a`), `include/` headers, `linker/aim65-neo.scm`, and `.PGZ` C examples/tests (`make -C calypsi pgz`).
> * **`languages/`** (repo root) — Original Rockwell Language ROM binaries, disassembler/patch scripts, and generated `languages/src/` assembly (BASIC, 6502 Assembler, Forth + Mathpack, PL/65, and Instant Pascal).

---

## Architecture & Execution Model

* **Monitor Shadow SRAM & Reset (`monitor_vectors.s`):**
  * At reset, `CONFIG_REG_1` (`$00:A000`) starts with `RAM_EN_E000 = 0`, so reads from `$00:E000–$00:FFFF` fetch from Flash Bank `$20` (`$20:E000–$20:FFFF`) while writes pass through to Bank `$00` SRAM.
  * `RESET_BOOT` switches to 65C816 Native Mode (`E = 0`), copies all 8 KiB (`$E000–$FFFF`) into Bank `$00` SRAM via `MVN`, locks `CONFIG_REG_1 = $03` (`RAM_EN_E000 | MON_WP`), and enters `RSET`.
  * The Monitor executes in **Native 8-bit mode** (`E = 0, M = 1, X = 1, DBR = $00, DPR = $0000`) with its hardware stack in Page 1 (`$00:01FF`). Because it runs from SRAM, `CALYPSI_FLASH_BURN` (`$00FFE0`) can erase 4 KiB sectors and program the 512 KiB SST39VF040 Flash (`$20:0000–$27:FFFF`) under `SEI` without fetching instructions from Flash.
* **Autonomous FUZIX Cold-Boot Hook (`FUZIX_AUTO_BOOT_ENTRY`):**
  * During reset, Bank `$20` firmware verifies Flash Bank `$27` (`"FZ81"` magic + CRC16-CCITT) and inspects the SD card MBR. When a FUZIX-only card or a dual-boot card with FUZIX marked active (`$80`) is present (and no abort key such as `ESC` is held), it unpacks Bank `$27` into Bank `$00` SRAM via `MVN` and boots straight into FUZIX 0.5 (`/init`). Otherwise, it enters the AIM-65 NEO Monitor `<` prompt.
* **25-Vector Far API Jump Table (`$00FF00`):**
  * Exports 24 contiguous `JMP long` vectors (`$00FF00–$00FF4C` and `$00FFD4–$00FFE0`, indices `0..23`) plus the `CALYPSI_SD_OPEN_APPEND` extension slot at `$00FF7C` (25 vectors total) for Calypsi C (`libaim65neo.a`), FOR-NEO Fortran, Go (`GO.PGZ`), MicroPython (`PYTHON.PGZ`), and native 65C816 assembly.
  * **Calling contract:** Enter in Native 16-bit mode (`E = 0, M = 0, X = 0`) via `JSL $00FFxx`. Preserves `DPR` and `DBR`, guarantees `REP #$30` on `RTL` exit, and reports `C = 0` on success or `C = 1, A = $FFFF` on error/EOF (`CALYPSI_UART_POLL` at `$00FF10` uses `C = 1` to indicate a character is ready).
* **Shared Math ROM (Bank `$25`) & Teensy 4.1 HW FPU:**
  * `tools/build_math_rom.c` merges `src/cmd/fort/cg_num32.c` baseline wrappers with hand-tuned 65C816 assembly (`src/math_rom/fp_opt.s`, `src/math_rom/fp_trans.s`) into the 16 KiB `build/rom/Math_ROM.raw` (`$25:0000–$25:3FFF`, 22 `JSL` vectors using `$00:1000–$00:105E` with `DPR = $1000`).
  * `$00:105F` (`MATH_FPU_MODE`) dynamically selects between 65C816 software math and the Teensy 4.1 hardware FPU (`$00:A840–$00:A87F`), toggled via `SD> FPU` (`src/cmd/fpu.c`), FUZIX `/bin/fpu`, or MicroPython `neo.fpu_mode()`.
* **Dual-OS Fortran 77 Compiler (`src/cmd/fort/`):**
  * Single zero-`malloc` C99 source tree building three targets: host cross-compiler (`build/fort_host`, supporting `--target=pgz` and `--target=fuzix`), native SD-DOS `/BIN/FORT.PGZ`, and multi-bank FUZIX `/bin/fort` (`MB81(code+3, bss+1, ram+0)`).

---

## `src/` Directory Inventory

| Path | Description & Build Outputs |
|---|---|
| `monitor/` | Rev B 65C816 Monitor, reset/interrupt vectors & `$00FFxx` far jump table (`monitor_vectors.s`), 24-bit `I` mnemonic assembler, 27-mode `K` 65C816 disassembler, soft breakpoints/single-step tracer, and DS3231M RTC commands → `Bank20_Monitor.raw`, `Bank20_MonitorAPI.raw`, `Bank20_Disasm.raw`, `Bank20_Mnemonic.raw`, `Bank20_LineEditor.raw`. |
| `sd_dos/` | FAT16 SD-DOS filesystem (SDSC/SDHC SPI driver, dual-FAT cluster allocator, hierarchical subdirectories, `*`/`?` wildcards, TAB path completion, VIA `CA1` hot-swap, `.PGZ` loader with `/BIN` fallback, and `SD>` shell) → `aim65_neo.raw`. |
| `editor/` | Native 65C816 multi-bank full-screen text editor (`Bank20_Editor.raw` at `$20:5000`, editing large sources across extended SRAM banks). |
| `math_rom/` | Hand-optimized 65C816 IEEE-754 single-precision (`fp_opt.s`, `<= 1 ULP`) and table-driven transcendental (`fp_trans.s`, `<= 2 ULP`) routines + Teensy 4.1 HW FPU hooks → linked into `build/rom/Math_ROM.raw`. |
| `cmd/` | Native 65C816 SD-DOS `.PGZ` command utilities (`src/cmd/Makefile`, linked against `build/calypsi/lib/libaim65neo.a` and `calypsi/linker/aim65-neo.scm`) → `build/cmd/*.PGZ`. |
| `cmd/fort/` | **FOR-NEO** ANSI X3.9-1978 Fortran 77 subset compiler (`forneo.h`, `cg_num32.[ch]`, `main.c`, `lexer.c`, `symtab.c`, `parser.c`, `sema.c`, `codegen65816.c`, `pgz_writer.c`, `fuzix_writer.c`). See [`cmd/fort/README.md`](cmd/fort/README.md). |

### SD-DOS Command Utilities (`src/cmd/Makefile` → `build/cmd/`)

`make cmd` builds **13 `.PGZ` utilities** staged into `/BIN/` on `build/os_sd.img` (alongside `GO.PGZ` from `go_neo/` and `PYTHON.PGZ` from `Python/`):

| Utility | Binary | Purpose |
|---|---|---|
| `more` | `MORE.PGZ` | 23-line paginated file viewer (forward/backward scrolling) |
| `head` / `tail` | `HEAD.PGZ`, `TAIL.PGZ` | First / last lines of files (uses fast `CALYPSI_SD_SEEK` on large files) |
| `wc` | `WC.PGZ` | Line, word, and fast-seek byte counts (`-l`, `-w`, `-c`) |
| `grep` | `GREP.PGZ` | Regex pattern search (`-i`, `-v`, `-n`, `-c`, `-l`, wildcards) |
| `sed` | `SED.PGZ` | Stream editor (`s///g`, `&`, ranges, `-n`, `d`, `q`, `-i` in-place) |
| `find` | `FIND.PGZ` | Recursive directory search (`-name`, `-type`, `-size`, `-empty`, `-maxdepth`, `-ls`) |
| `cut` | `CUT.PGZ` | Column/field/byte slicer (`-f`, `-d`, `-s`, `-c`, `-b`, `-o`) |
| `diff` / `patch` | `DIFF.PGZ`, `PATCH.PGZ` | Normal & unified (`-u`) multi-sector file diff and patch applicator (`-R`, `--dry-run`, fuzz) |
| `flashraw` | `FLASHRAW.PGZ` | In-system SST39VF040 Flash programmer with load-address sanity checks |
| `fpu` | `FPU.PGZ` | Inspect Bank `$25` Math ROM / Teensy 4.1 HW FPU status and toggle `ON`/`OFF` (`$00:105F`) |
| `fort` | `FORT.PGZ` | Native self-hosted FOR-NEO Fortran 77 compiler |

---

## 512 KiB Flash Memory Map (`$20:0000–$27:FFFF`)

Assembled by `linker/neo_system.scm`, `make math-rom`, `make fuzix-rom`, and `make flash-image` (`build/rom/aim65_neo_flash_512k.bin`):

| Bank | Address Range | ROM Image(s) in `build/rom/` | Contents |
|---|---|---|---|
| **`$20`** | `$20:0000–$20:FFFF` | `aim65_neo.raw` (`$20:0000`)<br>`Bank20_Editor.raw` (`$20:5000`)<br>`Bank20_MonitorAPI.raw` (`$20:8000`)<br>`Bank20_Disasm.raw` (`$20:9000`)<br>`Bank20_Mnemonic.raw` (`$20:A000`)<br>`Bank20_LineEditor.raw` (`$20:B000`)<br>`Bank20_Monitor.raw` (`$20:E000`) | FAT16 SD-DOS, 65C816 Editor, Monitor Far API, 65C816 Disassembler, Mnemonic Entry, Line Editor, and Rev B Monitor (shadowed to `$00:E000` on reset) |
| **`$21`** | `$21:B000–$21:DFFF` | `Basic_ROM.raw` (`$21:B000`, 8 KiB)<br>`Assembler_ROM.raw` (`$21:D000`, 4 KiB) | Microsoft/Rockwell BASIC & NMOS 6502 2-pass Assembler |
| **`$22`** | `$22:B000–$22:DFFF` | `Forth_ROM.raw` (`$22:B000`, 8 KiB)<br>`Mathpack_ROM.raw` (`$22:D000`, 4 KiB) | AIM-65 Forth & floating-point Mathpack |
| **`$23`** | `$23:B000–$23:CFFF` | `PL65_ROM.raw` (`$23:B000`, 8 KiB) | Rockwell PL/65 compiler |
| **`$24`** | `$24:4000–$24:BFFF` | `Pascal16K_ROM.raw` (`$24:4000`, 16 KiB)<br>`PascalP6_ROM.raw` (`$24:B000`, 4 KiB) | Instant Pascal (`P2–P5` + `P6`) |
| **`$25`** | `$25:0000–$25:3FFF` | `Math_ROM.raw` (`$25:0000`, 16 KiB) | Shared 65C816 Math ROM (22 `JSL` vectors + Teensy 4.1 HW FPU trampolines) |
| **`$26`** | `$26:0000–$26:FFFF` | *(Erased `0xFF`)* | Reserved free bank for user data & `FLASHRAW` testing |
| **`$27`** | `$27:0000–$27:FFFF` | `Fuzix_ROM.raw` (`$27:0000`, 64 KiB) | FUZIX 0.5 XIP Kernel ROM (`"FZ81"` header + `$27:1000–$27:FFFF` XIP code) |

---

## Developer Rules & Gotchas

1. **Bank `$00`–Only Hardware I/O (`$00:A000–$00:AFFF`):**
   * Peripherals (`CONFIG_REG_1/2`, `KBD_READ` `$A080`, CPLD SD SPI `$A0E0–$A0E4`, VIA 65C22 `$A800–$A80F`, Teensy FPU `$A840–$A87F`, XR68M752 DUART `$A900–$A90F`) are **not** mirrored into Banks `$01–$27`. When `DBR != $00`, always use 24-bit long addressing (`long:0x00Axxx`) or `__far` pointers.
2. **Write-Only CPLD Registers & Shadow Protocol:**
   * `CONFIG_REG_1` (`$00:A000`, shadow `CFG1_SHADOW` at `$00:A483`) and `CONFIG_REG_2` (`$00:A040`, shadow `CPLD_SHADOW` at `$00:A482`) cannot be read directly from hardware. Modify `CONFIG_REG_2` bits (`STEP_NMI`, `BRK_TRAP`, `SLOW_MODE`) only via atomic read-modify-write against `CPLD_SHADOW` under `SEI`, writing the updated byte to both `$00:A040` and `$00:A482`.
3. **24-Bit User Interrupt Chain (`IRQV4_FAR`):**
   * Native-mode interrupt handlers must tail-chain through the 3-byte `IRQV4_FAR` vector at `$00:A4EA–$00:A4EC` via `JML` (the legacy 16-bit `IRQV4` at `$00:A400` is retired in native mode) and restore the saved vector before exiting. Never touch VIA `CA1` (owned by SD-DOS hot-swap) or `$00:A0E0–$00:A0E4` (CPLD SD SPI) directly from user utilities.
4. **ROM Symbol Regeneration (`rom_syms.h` / `rom_syms.inc`):**
   * Moving labels in `src/monitor/` or `src/sd_dos/` shifts linked addresses in `build/rom/aim65_neo.txt` and `AIM-65-SD-DOS.lst`. Rebuild `make neo calypsi fort-host cmd` so `build/calypsi/rom_syms.h` (consumed by `libaim65neo.a` and `FOR-NEO`) stays synchronized.
5. **Calypsi Optimizer & Shared `src/cmd/fort/` Edits:**
   * SD-DOS `.PGZ` utilities compile with `cc65816 --core=65816 --code-model=large --data-model=large -O1`, **except** `src/cmd/fort/codegen65816.c`, which `src/cmd/Makefile` forces to `-O0` (preserving `fuzix_writer.c` strictly for the host/FUZIX builds).
   * After editing `src/cmd/fort/`, verify all four consumers: `make math-rom`, `make fort-host`, `make fort` (`FORT.PGZ`), and `.venv/bin/python3 fuzix/tools/build_userland.py --batch fort`.
6. **FAT16 8.3 Filenames & macOS Mounting:**
   * Keep SD-DOS `.PGZ` names to 1–8 uppercase characters. Never mount an SD image in macOS Finder while the simulator is running, and run `dot_clean -m "/Volumes/<NAME>"` before `hdiutil detach` to strip `._*` AppleDouble files.

---

## Building & Testing

Run all commands from the **repository root** (`AIM-65-NEO/`):

```bash
# 1. Assemble Monitor, SD-DOS, Editor & parity-checked Language ROMs (build/rom/*.raw)
make neo

# 2. Build 16 KiB Shared Math ROM (Bank $25) and symbol headers
make math-rom

# 3. Build Calypsi C runtime (libaim65neo.a) and .PGZ examples/tests (note: top-level calypsi/)
make calypsi
make -C calypsi pgz

# 4. Build all 13 SD-DOS .PGZ utilities (incl. FPU.PGZ & FORT.PGZ) + host fort_host + FAT16 OS SD image
make cmd fort-host os-sd

# 5. Run targeted simulator test suites
make test-sddos
make test-calypsi
.venv/bin/pytest -p no:sugar -v \
  tests/test_boot_and_regs.py \
  tests/test_disassembler_816.py \
  tests/test_editor.py \
  tests/test_os_commands.py \
  tests/test_math_rom_phase3.py \
  tests/test_fortran_phase1.py \
  tests/test_fuzix_fort_suite.py
```
