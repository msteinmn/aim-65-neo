# FUZIX Fortran 77 Compiler (`fort`) — Porting & Implementation Specification

**Target Document:** `./web/docs/Fuzix_UNIX/Fortran/Fuzix-Fortran77_Spec.md`
**Target Binary:** `/bin/fort` (FUZIX `MB81` multi-bank executable)
**Target Output:** Native FUZIX `0x80A8` single-bank relocatable executables (directly runnable from `/bin/sh`)
**Source Location:** `fuzix/userland/fort/` (sharing the frontend with `FOR-NEO v1`, adding a FUZIX backend target)

---

## 1. Executive Summary & Scope

`FOR-NEO v1` is already cleanly split between a portable C89/C99 ANSI Fortran 77 frontend (`lexer.c`, `symtab.c`, `parser.c`, `sema.c`, `main.c`) and a 65C816 native code generator (`codegen65816.c`, `cg_num32.c`, `pgz_writer.c`). Porting it to FUZIX requires two orthogonal pieces:

1. **Compiler Host Port (`/bin/fort`):** Cross-compile the compiler itself with Calypsi 65816 as a FUZIX multi-bank (`MB81`) executable so users can compile `.for` programs natively on-target.
2. **FUZIX Codegen Target (`0x80A8` + POSIX Syscalls):** Replace the bare-metal Bank `$02` `.PGZ` prologue, ROM Monitor UART/SD-DOS `JSL` vectors, and `$00:1000` Direct Page scratch usage with a FUZIX `0x80A8` emitter, `DP = $0600` isolation, Bank `$25` Math ROM trampolines, and POSIX syscall I/O (`read`, `write`, `open`, `close`, `lseek`, `unlink`, `_exit`).

### Key Architectural Wins on FUZIX

* **Zero Relocations in Emitted Fortran Binaries:** Because `codegen65816.c` emits 16-bit bank-local addresses (`JSR`, `JMP`, `LDA abs`, `STA abs`) and FUZIX loads single-bank `0x80A8` executables at `$1000` in any allocated bank with `PBR = DBR = u_page`, rebasing `CG_CODE_BASE` from `$0000` to `$1000` makes every compiled Fortran executable **100% position-independent across all 31 RAM banks with 0 relocation records**.
* **True Unix I/O:** Mapping `PRINT *` / `READ *` / units `5` & `6` to `STDIN_FILENO` (0) and `STDOUT_FILENO` (1) gives compiled Fortran programs automatic support for pipes (`./calc | more`), shell redirection (`./sieve > out.txt`), NEO-MUX `/dev/tty1`–`/dev/tty4`, and `/dev/tty5` LCD.
* **Lifted SD-DOS File Limits:** Replacing the 2-slot SD-DOS table and 15-byte 8.3 `FORT_SD_CMD_BUF` with POSIX file descriptors enables up to **8 concurrent open Fortran units**, full FUZIX paths (up to 64 bytes), and clean `INQUIRE` via `stat()` without borrowing open slots.
* **Shared Math ROM & Teensy FPU Support:** Emitted Fortran code can still invoke Bank `$25` `Math_ROM.raw` (`$25:0000..$25:0054`) via a compact DP-switching trampoline, automatically inheriting Teensy 4.1 HW FPU acceleration controlled by `/bin/fpu`.

---

## 2. Compiler Binary Architecture (`/bin/fort` as `MB81`)

### 2.1 Why `/bin/fort` Must Be Multi-Bank (`MB81`)

In `main.c` and `codegen65816.c`, the compiler allocates three static global structures (`g_cs`, `g_lx`, `g_cg`) in BSS to stay off the 65C816 hardware stack:

| Component | Approximate Size | Notes |
|---|---|---|
| Compiler code + rodata | ~42–52 KiB | 8 C modules (`main`, `lexer`, `symtab`, `parser`, `sema`, `codegen65816`, `cg_num32`, `fuzix_writer`) + `libc.a` |
| `g_cs` (`CompilerState`) | ~22 KiB | `syms[256]`, `nodes[512]`, `str_pool[4096]`, `io_specs[32]`, `data_inits[256]` |
| `g_cg` (`CodeGen`) | ~22 KiB | `code[18432]` + fixup tables (`common_fixups[512]`, `n32_fixups[512]`) |
| `g_lx` (`Lexer`) | ~0.8 KiB | Line buffers + `tok_scratch[256]` |

Total static footprint (~90–95 KiB) exceeds the 56 KiB single-bank window (`$1000..$EFFF`). Building `/bin/fort` via `build_userland.py` as `multibank(code+1, bss+1, ram+0)` (3 banks = 192 KiB total: Bank 0 base code/stack/heap, Bank 1 `farcode`, Bank 2 `zfar` BSS for `g_cs`/`g_cg`) fits comfortably with ~30+ KiB of headroom.

### 2.2 Frontend Changes (Minimal)

* **`lexer.c`, `symtab.c`, `parser.c`, `sema.c`:** **Zero behavioral changes required** — already pure C89/C99 with `<stdio.h>`/`<string.h>`/`<stdlib.h>`.
  * Remove the SD-DOS-only `FORT_SD_CMD_BUF` / `FORT_SD_ACTIVE_FD` / `rom_syms.h` dependency under `#ifdef TARGET_FUZIX`.
  * Relax the `sema.c` `OPEN` check for `STATUS='SCRATCH'` (optional: map to `/tmp/f77_uNN` + `unlink()` on close) and allow paths up to 64 bytes instead of 15 bytes.
* **`main.c`:**
  * Change default output filename derivation from `.PGZ` to stripping `.for`/`.f` (e.g., `sieve.for` -> `sieve`, or `-o <out>` Unix convention alongside positional `[output]`).
  * Add `chmod(out_path, 0755)` after writing the `0x80A8` binary so it is immediately executable.
  * Support `--target=fuzix` (default on FUZIX) and `--target=pgz` (on host cross-compiler) so one shared source tree can build both SD-DOS `.PGZ` and FUZIX `0x80A8` binaries.

---

## 3. Target Executable Memory Map & ABI (`0x80A8`)

### 3.1 Bank Layout (`u_page`, `$1000..$EFFF`)

FUZIX reserves `$0000..$0FFF` (metadata) and `$F000..$FFFF` (saved Math DP at `$F000..$F05E` and kernel context at `$F100..$FFFF`) in every user bank. Compiled Fortran executables must stay strictly inside the **56 KiB** `$1000..$EFFF` window:

| Address Range | Size | Contents |
|---|---|---|
| `$1000..$6FFF` | Up to 24 KiB | Prologue + FUZIX runtime + compiled Fortran code + string literals (`CG_CODE_BASE = 0x1000u`) |
| `$7000..$E9FF` | Up to 30.5 KiB | Static Fortran locals, arrays, dummy pointer tables, and `COMMON` blocks (`CG_DATA_BASE = 0x7000u`, `CG_DATA_LIMIT = 0xEA00u`) |
| `$EA00..$EBFF` | 512 B | `CG_IO_LINE_BUF` (256 B formatted record buffer) + `CG_OUT_BUF` (256 B buffered stdout/file TX) |
| `$EC00..$ECFF` | 256 B | `CG_STR_TMP` (string/float scratch) |
| `$ED00..$EDFF` | 256 B | `CG_PATH_BUF` (NUL-terminated POSIX path staging for `open`/`unlink`/`stat`) |
| `$EE00..$EFFF` | 512 B | Logical unit table (8 slots x 64 B: `unit_plus1`, `fd`, `flags`, saved path) |

*(Optional refinement: place `CG_DATA_BASE` dynamically right after `code_end` rounded up to 256 bytes, giving small programs up to ~48 KiB of array/COMMON space.)*

### 3.2 Direct Page Isolation (`DP = $0600` vs. Math ROM `$1000`)

**Critical difference from SD-DOS:** Under SD-DOS, `codegen65816.c` sets `DP = $1000` and uses `$00..$1A`, `$20..$56`, and `$E0..$F4`. Under FUZIX, `$00:1060..$00:17AF` is **Bank 0 Kernel RAM** — writing to `$10E0..$10F4` would corrupt the kernel.

* **Fortran Runtime DP = `$0600`:** FUZIX provides every process with a dedicated 256-byte Direct Page at `$00:0600..$00:06FF`. All existing `DP_*` offsets (`$00..$56`, `$E0..$EF`) work unchanged at `DP = $0600`.
* **Bank `$25` Math ROM Trampoline (`rt_math_tramp`):** Because FUZIX saves/restores `$00:1000..$00:105E` per process, calling a Bank `$25` `Math_ROM.raw` vector (`$25:0000..$25:0054`) simply:
  1. Copies `A32`/`B32` (`$0620..$0627`) -> `$00:1020..$00:1027` (8 bytes).
  2. Sets `DP = $1000` (`LDA #$1000; TCD`).
  3. Calls `JSL $25:xxxx`.
  4. Restores `DP = $0600` (`LDA #$0600; TCD`).
  5. Copies `A32`/`R32` (`$00:1020..$00:102B`) -> `$0620..$062B` (12 bytes).
* **`--standalone` Mode:** Continues to emit in-bank 32-bit math from `cg_num32.c` directly at `DP = $0600` with zero Bank `$25` calls.

### 3.3 FUZIX `0x80A8` Header Emitter (`fuzix_writer.c`)

Replaces `pgz_writer.c` when targeting FUZIX:

* Writes the 16-byte FUZIX `exec` header (`a_magic = 0x80A8`, `a_cpu = 0x05` [65C816], `a_cpufeat = 0`, `a_base = 0x10` [`$1000`], `a_hints = 0`, `a_text = code_len`, `a_data = 0`, `a_bss = 0` [prologue zeroes static BSS], `a_entry = 0x1000`, `a_size = 0`, `a_chmem = 0`).
* Writes `g_cg.code[0 .. g_cg.pc - 1]` immediately following the header (0 relocation records).

---

## 4. Runtime & POSIX Syscall Translation (`codegen65816.c`)

### 4.1 FUZIX Syscall Bridge (`rt_syscall`)

FUZIX 65C816 syscalls use `JSL` to the kernel syscall entry (matching `fuzix/tools/gen_syscalls.py` / `libc.a` ABI: syscall number + arguments on the Bank 0 user stack / DP, returning result in `A` and `errno` on error). A single 30-byte `rt_syscall` helper in the Fortran prologue preserves `X`/`Y`, invokes the kernel trap, and restores `REP #$30` and `DBR = PBR` (`PHK; PLB`).

### 4.2 Mapping Every SD-DOS Runtime Routine to FUZIX

| SD-DOS Routine / Feature | FUZIX Replacement | Notes |
|---|---|---|
| **Prologue (`$02:0000`)** | Entry at `$1000`: `REP #$38`, `PHK; PLB`, zero BSS, `JSR __data_init`, `JSR MAIN` | Kernel already sets `E=0`, `DP=$0600`, `SP=$0FFF`, `PBR=u_page`. |
| **`rt_exit` (`STOP` / `END`)** | Flush `CG_OUT_BUF`, close open unit FDs, invoke `SYS_exit(0)` | Clean process termination & bank reclamation. |
| **`rt_unit_putc`** | Append byte to 256-byte `CG_OUT_BUF`; flush via `write(fd, CG_OUT_BUF, len)` when full or on `\n` | Eliminates 1-byte `write()` syscall overhead; works identically for `fd=1` (console) and open files. |
| **`rt_unit_getc`** | `read(fd, &ch, 1)` (or 64-byte read-ahead buffer for file FDs); `n == 0` sets `DP_IO_EOF = 1` | Works identically for `fd=0` (stdin/pipes) and open files. |
| **`OPEN`** | Stage path to `CG_PATH_BUF`, map `STATUS=` (`OLD` -> `O_RDONLY`, `NEW`/`REPLACE` -> `O_WRONLY\|O_CREAT\|O_TRUNC`, `UNKNOWN` -> `O_RDWR\|O_CREAT`), call `open(path, flags, 0644)` | Stores returned `fd` in 8-slot `unit_tbl[]`. |
| **`CLOSE`** | Flush `CG_OUT_BUF`, call `close(fd)`, and if `STATUS='DELETE'` call `unlink(saved_path)` | Frees slot in `unit_tbl[]`. |
| **`REWIND`** | Flush `CG_OUT_BUF`, call `lseek(fd, 0, SEEK_SET)` | No close/reopen hack needed. |
| **`ENDFILE`** | Flush `CG_OUT_BUF`, call `lseek(fd, 0, SEEK_END)` | Direct POSIX seek. |
| **`BACKSPACE`** | Flush `CG_OUT_BUF`, `lseek(fd, 0, SEEK_CUR)` to get offset, scan backward for previous `\n`, `lseek(fd, pos, SEEK_SET)` | Same algorithm as SD-DOS, backed by `lseek` + `read`. |
| **`INQUIRE`** | By `UNIT=`: check `unit_tbl[]`; by `FILE=`: check `unit_tbl[]` then `open(path, O_RDONLY)` + `close()` (or `stat()`) | Never needs to borrow an active FD slot. |
| **Internal Files (`READ`/`WRITE` on `CHARACTER`)** | **Unchanged** (`DP_IO_MODE == 3`) | Pure memory operations in `u_page`. |

---

## 5. Phased Implementation Plan

### Phase 1 — Host Cross-Compiler FUZIX Target (`fort_host --target=fuzix`)
* Refactor `codegen65816.c` to parameterize `CG_CODE_BASE` (`0x1000` vs `0x0000`), `CG_DATA_BASE` (`0x7000` vs `0x8000`), and `TARGET_FUZIX` vs `TARGET_PGZ`.
* Implement `fuzix_writer.c` (`0x80A8` header writer, 0 relocs).
* Implement FUZIX prologue, `SYS_exit`, buffered `rt_unit_putc` (`write`), `rt_unit_getc` (`read`), and `rt_math_tramp` (`DP=$1000` wrapper for Bank `$25` `Math_ROM.raw`).
* **Exit Criteria:** Host `fort_host --target=fuzix hello.for hello.bin` produces a valid `0x80A8` binary that boots and prints `Hello` + `REAL*4`/`SIN`/`SQRT` output inside the FUZIX simulator.

### Phase 2 — FUZIX POSIX File I/O (`OPEN`, `CLOSE`, `REWIND`, `BACKSPACE`, `ENDFILE`, `INQUIRE`)
* Replace SD-DOS `VEC_SD_*` calls in `codegen65816.c` with POSIX `open`, `close`, `lseek`, `unlink` syscalls and the 8-slot `unit_tbl[]`.
* Add `chmod(out_path, 0755)` in `main.c` when built for FUZIX.
* **Exit Criteria:** Existing Fortran file I/O test programs (`OPEN`, `WRITE`, `REWIND`, `BACKSPACE`, `INQUIRE`, `CLOSE STATUS='DELETE'`) run and pass inside FUZIX.

### Phase 3 — Native On-Target `/bin/fort` (`MB81` Multi-Bank Build)
* Add `fort` to `fuzix/tools/build_userland.py` as `multibank(code+1, bss+1, ram+0)` (placing `g_cs` and `g_cg` in `zfar` BSS).
* Stage `/bin/fort` in `build/fuzix_sd.img` and `build/dual_sd.img`, and add `fuzix/man/src/man1/fort.1` + `Fuzix_userland.md` entry.
* **Exit Criteria:** Inside FUZIX, `fort /tmp/sieve.for /tmp/sieve && /tmp/sieve` compiles and executes natively on-target.

### Phase 4 — Automated Test Suite (`tests/test_fuzix_fort.py`)
* Fast host tests: compile & verify `0x80A8` header structure (`a_magic == 0x80A8`, `a_entry == 0x1000`, `relocs == 0`).
* Simulator tests (`@pytest.mark.slow`):
  1. Native on-target compile & run of integer/array/subroutine (`sieve.for`) + pipe redirection (`./sieve | wc -l`).
  2. Native on-target compile & run of `REAL*4` + Bank `$25` Math ROM transcendentals (`SIN`, `COS`, `SQRT`, `EXP`, `LOG`).
  3. Native on-target compile & run of POSIX file I/O (`OPEN`, `WRITE`, `REWIND`, `READ`, `BACKSPACE`, `INQUIRE`, `CLOSE`).