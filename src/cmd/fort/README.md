# FOR-NEO — AIM-65 NEO Fortran 77 Compiler

**FOR-NEO** (`fort`) is a self-contained, single-pass ANSI Fortran 77 Subset compiler targeting the **WDC 65C816** (16-bit native mode) on the **AIM-65 NEO**. It builds from one C99 codebase for three hosts and two target operating systems:

* **Host cross-compiler (`build/fort_host`)** — builds Monitor/SD-DOS `.PGZ` binaries or FUZIX `0x80A8` executables on macOS/Linux.
* **Native Monitor/SD-DOS (`FORT.PGZ`)** — compiles `.FOR` source to `.PGZ` executables under SD-DOS.
* **Native FUZIX (`/bin/fort`)** — multi-bank (`MB81`) native 65C816 compiler that compiles `.for` source directly into runnable FUZIX `0x80A8` binaries on-target.

---

## Key Features

* **Fortran 77 Subset**
  * Program units: `PROGRAM`, `SUBROUTINE`, `FUNCTION`, `COMMON` (blank & named), `DATA`, `PARAMETER`, `IMPLICIT`, `EXTERNAL`, `INTRINSIC`.
  * Types: `INTEGER` (`INTEGER*2` / `INTEGER*4`), `REAL` (32-bit IEEE-754), `LOGICAL`, `CHARACTER*N` (up to 255 bytes), arrays up to 3 dimensions.
  * Control flow: block `IF / ELSEIF / ELSE / ENDIF`, arithmetic `IF`, `DO` loops, `GOTO` / computed `GOTO`, `STOP`, `PAUSE`.
  * I/O: list-directed (`*`), formatted (`FORMAT` with `I`, `F`, `E`, `A`, `L`, `X`, `T`, `/`, repeat counts), internal files (`CHARACTER` buffers), and sequential file I/O (`OPEN`, `CLOSE` with `KEEP`/`DELETE`, `REWIND`, `BACKSPACE`, `ENDFILE`, `INQUIRE` by `UNIT=` or `FILE=`).
* **Shared Bank `$25` Math ROM + Teensy 4.1 HW FPU**
  * Both SD-DOS and FUZIX compiled Fortran binaries call the 22-entry Bank `$25` Math ROM jump table (`$25:0000`–`$25:0054`) for 32-bit integer arithmetic, IEEE-754 `REAL` arithmetic, and intrinsics (`SQRT`, `SIN`, `COS`, `TAN`, `EXP`, `LOG`, `LOG10`, `ATAN`, `ATAN2`).
  * Automatically uses Teensy 4.1 HW FPU acceleration whenever enabled (e.g. via `/bin/fpu hw` on FUZIX).
  * 32-bit decimal formatting and parsing (`PRINT`/`READ` for `INTEGER*4` and `REAL`) are emitted on demand from `cg_num32.c`.
* **Minimal Stack Usage**
  * Large compiler tables (`CompilerState`, `Lexer`, `CodegenState`) are statically allocated in BSS rather than on the 65C816 Bank `$00` hardware stack.

---

## Dual-OS Architecture (Developer Notes)

### Compile-Time Feature Gates

All FUZIX support is guarded so Monitor/SD-DOS `.PGZ` builds have **zero behavioral or size impact**:

| Macro | Enabled In | Behavior |
|---|---|---|
| *(neither defined)* | Monitor/SD-DOS `FORT.PGZ` | SD-DOS `.PGZ` target only; `fuzix_writer.c` not needed; `--standalone` software math supported. |
| `-DFORT_TARGET_FUZIX` | Host `build/fort_host`, native `/bin/fort` | Adds `--target=fuzix`, `--target=pgz`, `-o <out>`, FUZIX POSIX I/O codegen, and `fuzix_writer.c`. Defaults to `--target=pgz` unless `FORT_ON_FUZIX` is also set. |
| `-DFORT_ON_FUZIX` | Native FUZIX `/bin/fort` (`build_userland.py`) | Defaults to `--target=fuzix`, derives Unix output names (`hello.for` -> `hello`), calls `chmod(out, 0755)` after writing, omits `--standalone` software math emitters from `cg_num32.c`, and sizes compiler BSS to fit in one 64 KiB `BssBank`. |

### Target Binary & Memory Map Comparison

| Aspect | Monitor / SD-DOS (`.PGZ`) | FUZIX (`0x80A8`) |
|---|---|---|
| Binary format | PGZ loadable segments (`pgz_writer.c`) | FUZIX `0x80A8` header (`PROGLOAD=$1000`, entry `$1010`, `fuzix_writer.c`) |
| Execution bank | Fixed Bank `$02` | Kernel-assigned `u_page` (`PHK ; PLB` sets `DBR = PBR`) |
| Direct Page (`D`) | `$1000` (matches Math ROM registers directly) | `$0600` (FUZIX userland ABI) |
| Code / Runtime | `$02:0000` (up to 18 KiB) | `u_page:$1010..$6FFF` (up to 18 KiB native / 24 KiB host) |
| Static Data / BSS | `$02:8000..$02:FCFF` | `u_page:$7000..$E5FF` |
| Unit File Table | SD-DOS file descriptors via Monitor API | `u_page:$E600..$E7FF` (8 slots x 64 B: `unit+1`, `fd`, flags, NUL-terminated path; zeroed in prologue) |
| Runtime Scratch | `CG_IO_LINE_BUF=$FD00`, `CG_STR_TMP=$FE00` | `CG_FUZIX_LINE_BUF=$EA00`, `CG_FUZIX_STR_TMP=$EC00`, `CG_FUZIX_PATH_BUF=$ED00`, seek/ch/fd `$EE00..$EE07` |
| Console & File I/O | `JSL` to Monitor UART & SD-DOS ROM vectors | `BRK #$00` POSIX syscalls (`_exit=0`, `open=1`, `close=2`, `unlink=6`, `read=7`, `write=8`, `_lseek=9`) |
| Bank `$25` Math ROM | Direct `JSL $2500xx` (DP is already `$1000`) | Preemption-safe bridge (`rt_mrom_in`/`rt_mrom_out`) copies `DP_A32/B32/R32` (`$0620..$062B`) <-> `$00:1020..$00:102B` around `JSL $2500xx` |

### Bank `$25` Preemption Safety Under FUZIX

FUZIX's context switcher (`tricks.s`) saves and restores `$00:1000..$00:105E` per process, and Teensy 4.1 HW FPU trampolines run atomically under `SEI`/`PLP`. Because `rt_mrom_out` preserves `A` and processor status flags (`PHP`/`PHA` ... `PLA`/`PLP`), `CMP32` and `FCMP` return flags intact across Bank `$25` calls.

### Critical Developer Gotchas

1. **Never touch `$F000..$FFFF` in FUZIX codegen:** On FUZIX, the top 4 KiB of a user bank is reserved (`u_data` / kernel common). Always use `CG_EFF_LINE_BUF(cs)` and `CG_EFF_STR_TMP(cs)` instead of raw `CG_IO_LINE_BUF` / `CG_STR_TMP` in runtime emitters.
2. **Calypsi `ln65816` single-bank `zfar` limit (`0xFFF0` = 65,520 B):** When building native `/bin/fort` with `cc65816 --data-model=large`, all `zfar` fragments are placed contiguously inside one `BssBank`. If you enlarge static structs in `forneo.h` or `codegen65816.c`, keep total `zfar` under `65,520` bytes under `-DFORT_ON_FUZIX` (currently controlled via `CG_CODE_MAX`, `CG_MAX_COMMON_FIXUPS`, and `CG_MAX_N32_FIXUPS`).
3. **FUZIX `MB81` bank layout:** `/bin/fort` is registered in `fuzix/tools/build_userland.py` (`CORE_MANIFEST`) with `MB81(code+3, bss+1, ram+0)` (~268 KiB). Any `*.bin` in `fuzix/userland/bin/` is automatically packaged into `/bin/` by `fuzix/tools/mk_sdcard.py`.
4. **Keep SD-DOS warning-free:** Whenever editing shared files, verify compilation **without** `-DFORT_TARGET_FUZIX` (see check command below) so no FUZIX-only helper or variable leaks into the SD-DOS build.
5. **FUZIX `open()` and `_lseek()` ABI:** FUZIX `fcntl.h` uses `O_RDONLY=0`, `O_WRONLY=1`, `O_RDWR=2`, `O_CREAT=0x0100`, `O_TRUNC=0x0400`, and `_lseek(fd, off_t *offset, whence)` takes a pointer to a 32-bit offset in user memory (`CG_FUZIX_SEEK_OFF`), not an immediate value.

---

## Source Layout

| File | Responsibility |
|---|---|
| `forneo.h` | Shared AST, symbol table, I/O spec, diagnostics, and compiler state limits (`FN_MAX_*`). |
| `main.c` | CLI parsing (`-c`, `-v`, `-o`, `--target=fuzix\|pgz`, `--standalone`), default output naming, and compiler driver. |
| `lexer.c` | Fixed-form Fortran 77 lexical analyzer (columns 1–72, continuations, Hollerith/character literals). |
| `symtab.c` | Per-unit symbol, label, AST node, `COMMON`, and `DATA` tables. |
| `parser.c` | Recursive-descent Fortran 77 parser and statement/expression builder. |
| `sema.c` | Semantic validation, type promotion, and `DATA`/`COMMON` resolution. |
| `codegen65816.c` | 65C816 code generator, prologues, Bank `$25` bridge, formatted/list-directed I/O, and dual-OS (SD-DOS & FUZIX POSIX) file I/O runtimes. |
| `cg_num32.h`, `cg_num32.c` | Bank `$25` Math ROM vector definitions, 32-bit decimal I/O (`PRINT`/`READ`), and (non-`FORT_ON_FUZIX`) `--standalone` software math emitters. |
| `pgz_writer.c` | Monitor/SD-DOS `.PGZ` binary writer. |
| `fuzix_writer.c` | FUZIX `0x80A8` binary writer (sets mode `0755` under `FORT_ON_FUZIX`). |
| `Makefile` | Host cross-compiler build (`build/fort_host`) and `rom_syms.h` generation. |

---

## Building & Testing

Run all commands from the `AIM-65-NEO` repository root:

```bash
# 1. Build host cross-compiler (supports both --target=pgz and --target=fuzix)
make -C src/cmd/fort host

# Example host cross-compilation for FUZIX:
./build/fort_host --target=fuzix hello.for -o hello.bin

# 2. Verify warning-free Monitor/SD-DOS compile (without -DFORT_TARGET_FUZIX)
(cd src/cmd/fort && cc -std=c99 -Wall -Wextra -pedantic -Werror -fsyntax-only \
  -DFORT_HAS_ROM_SYMS_H -I../../../build/calypsi \
  main.c lexer.c symtab.c parser.c sema.c codegen65816.c cg_num32.c pgz_writer.c)

# 3. Build native FUZIX /bin/fort (Calypsi 65C816 MB81 multi-bank -> fuzix/userland/bin/fort.bin)
.venv/bin/python3 fuzix/tools/build_userland.py --batch fort

# 4. Run FUZIX Fortran test suite (host header/parse + Phases 1/2/3 in 65C816 FUZIX simulator)
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_fort.py
```

### Using `/bin/fort` on FUZIX

```sh
# Compile and run (default output strips .for extension and chmods 0755)
fort hello.for
./hello

# Or specify an explicit output path
fort hello.for -o /tmp/hello
/tmp/hello

# Syntax/semantic check only
fort -c hello.for
```
