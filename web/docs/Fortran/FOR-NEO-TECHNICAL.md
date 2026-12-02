# FOR-NEO Technical Reference

## Architecture Overview

FOR-NEO is a single-binary, zero-`malloc` C99 compiler targeting native **16-bit WDC 65C816** code. Both the host cross-compiler (`build/fort_host`) and the native AIM-65 NEO executable (`build/cmd/FORT.PGZ`) compile from `src/cmd/fort/` and emit byte-for-byte identical `.PGZ` binaries.

```text
src/cmd/fort/
  forneo.h        Shared IR, AST, symbol/COMMON/DATA/FORMAT tables, static limits
  cg_num32.h      32-bit numeric & transcendental runtime module flags (`N32_*`)
  main.c          CLI parsing, file orchestration, and diagnostic reporting
  lexer.c         Fixed-form card reader (cols 1-72), continuation joiner, tokenizer
  symtab.c        Per-unit symbol/label tables, 32 intrinsics (incl. trig/exp/log), string pool, i32 formatter
  parser.c        Recursive-descent parser, constant folding, FORMAT bytecode compiler
  sema.c          Type checking, COMMON layout, DO/IF/I/O validation, cross-unit calls
  codegen65816.c  Direct 65C816 emitter + dead-code-stripped FORMAT/CHAR/SD-DOS/internal-file runtime
  cg_num32.c      Modular software INTEGER*4 & IEEE-754 REAL*4 arithmetic, SQRT, POW, trig/EXP/LOG, F/E I/O
  pgz_writer.c    PGZ ('Z') 24-bit segment binary writer
```

## Static Memory Budgets (`forneo.h` & `codegen65816.c`)

| Constant | Value | Purpose |
|---|---:|---|
| `FN_LINE_BUF_SZ` | 512 | Joined statement buffer (line + up to 6 continuations) |
| `FN_RAW_LINE_SZ` | 160 | Single physical source line buffer |
| `FN_TOK_SCRATCH_SZ` | 256 | Static string literal token buffer |
| `FN_STMT_TOKENS` | 128 | Max tokens per statement |
| `FN_MAX_SYMS` | 256 | Symbols per program unit |
| `FN_MAX_LABELS` | 128 | Numeric labels per unit |
| `FN_MAX_FIXUPS` | 256 | Forward branch/call patches |
| `FN_MAX_NODES` | 512 | AST expression nodes per unit |
| `FN_MAX_STMTS` | 256 | Statement entries per unit |
| `FN_STR_POOL_SZ` | 4,096 | Per-unit identifier & string literal pool (bytes) |
| `FN_MAX_GLOBALS` | 64 | Cross-unit `SUBROUTINE` / `FUNCTION` / `COMMON` table |
| `FN_MAX_DIMS` | 3 | Max array dimensions |
| `FN_MAX_PARAMS` | 16 | Max dummy arguments per subprogram |
| `FN_MAX_CTRL_DEPTH` | 16 | Max nested `DO` / `IF..THEN..ENDIF` depth |
| `FN_MAX_COMMONS` | 16 | Blank + named `COMMON` blocks per program |
| `FN_MAX_DATA_INITS` | 256 | Merged static numeric `DATA` initializer spans |
| `FN_MAX_UNIT_DATA` | 128 | Pending `DATA` spans per program unit |
| `FN_MAX_CHAR_INITS` | 64 | Persistent `CHARACTER` `DATA` initializers |
| `FN_CHAR_POOL_SZ` | 512 | Persistent `CHARACTER` `DATA` string bytes |
| `FN_MAX_FORMATS` | 32 | `FORMAT` specifications per program unit |
| `FN_FMT_BUF_SZ` | 512 | Compiled `FORMAT` bytecode bytes per unit |
| `FN_MAX_IO_SPECS` | 32 | `OPEN`/`CLOSE`/I/O control-list specs per unit |
| `FN_CHAR_MAX_LEN` | 255 | Max `CHARACTER*n` length |
| `CG_CODE_MAX` | 18,432 | Max emitted code + runtime stub size (bytes) |
| `CG_MAX_CALL_FIXUPS` | 128 | Cross-unit `JSR` call fixups |
| `CG_MAX_COMMON_FIXUPS` | 512 | `COMMON` base address fixups |

## Target `.PGZ` Memory Map & Execution Model

Compiled programs emit a single **PGZ (`'Z'`)** segment loaded at **`$02:0000`** with entry point **`$02:0000`**:

| Address Range | Bank | Usage |
|---|---|---|
| `$00:0200–$00:02FF` | `$00` | Direct Page (`DP = $0200`): scratch temps, 32-bit regs, I/O state, saved caller state |
| `$00:0300–$00:0FFF` | `$00` | Hardware stack (`SP` saved at entry, restored on `END`/`STOP`) |
| `$02:0000–$02:47FF` | `$02` | Dead-code-stripped runtime stub + compiled 65C816 native code (up to `CG_CODE_MAX = 18 KB`) |
| `$02:8000–$02:FCFF` | `$02` | Static data segment (`DBR = $02`, zero-cleared + `DATA`-initialized at startup) |
| `$02:FD00–$02:FDFF` | `$02` | `CG_IO_LINE_BUF`: formatted record / tab-buffered output line scratch (256 B) |
| `$02:FE00–$02:FFFF` | `$02` | `CG_STR_TMP`: character concatenation & numeric formatting scratch (512 B) |

### Direct Page Layout (`DP = $0200`)

| Offset | Symbol | Usage |
|---|---|---|
| `$00–$0A` | `DP_T0`..`DP_NEG` | 16-bit scratch, `DP_PTR` (`$08`), sign flag (`$0A`) |
| `$0C–$12` | `DP_SPTR0/1`, `DP_SLEN0/1` | Character pointer & length registers |
| `$14–$1A` | `DP_FCOL`, `DP_FLEN`, `DP_FMODE`, `DP_LAST_CR` | Formatted input cursor/length, mode, CRLF state |
| `$20–$5F` | `DP_A32_*`..`DP_D32_*`, fmt scratch | 32-bit `INTEGER*4` & IEEE-754 `REAL*4` regs, transcendentals, and `F`/`E` formatter (`cg_num32.c`) |
| `$E0–$EE` | `DP_IO_MODE`, `DP_IO_EOF`, `DP_IO_ERR`, `DP_IF_*`, `DP_OUT_*` | Active I/O channel (`0`=console, `1..2`=SD slot, `3`=internal/record), EOF/ERR, tab cursor |
| `$F0–$F4` | `DP_SAV_SP`, `DP_SAV_DP`, `DP_SAV_DBR` | Saved SD-DOS caller state |

### Embedded Runtime, Dead-Code Stripping & Calling Convention
* **16-bit & 32-bit math:** `rt_mul16`, `rt_divmod16`, `rt_pow16`, plus `cg_num32.c` (`INTEGER*4` mul/div/cmp/pow/IO and IEEE-754 `REAL*4` add/sub/mul/div/cmp/sqrt/fpow_i, transcendentals `SIN`/`COS`/`TAN`/`EXP`/`LOG`/`ALOG`/`LOG10`/`ALOG10`, and `F`/`E` I/O).
* **Runtime dead-code stripping:** Unused base runtime groups (`RT_BASE_CHAR_OPS`, `RT_BASE_FMT_IO`) and `N32_*` 32-bit/FP/transcendental modules (along with their transitive dependencies) are omitted from emitted `.PGZ` binaries to keep target executables compact.
* **I/O & `FORMAT`:** Monitor UART (`JSL $00FF8C` / `$00FF90`), SD-DOS sequential file vectors (2 simultaneous slots with `OPEN`/`CLOSE`/`READ`/`WRITE`/`REWIND`/`ENDFILE`/`BACKSPACE`/`INQUIRE`), internal `CHARACTER` buffer I/O (`DP_IO_MODE=3`), and tab-buffered line flushing via `CG_IO_LINE_BUF`.
* **Pass-by-reference calls:** Call sites pass 16-bit Bank `$02` pointers in `g->param_base` (and string lengths in `g->char_len_base`). Rvalue expressions spill to 2-byte (16-bit) or 4-byte (`INTEGER*4`/`REAL*4`) temporaries. Return values arrive in `A` (16-bit), `DP_A32_LO/HI` (32-bit), or `DP_SPTR0/SLEN0` (`CHARACTER`).

## Native Toolchain, Host Cross-Compiler & OS SD Packaging

* **Host cross-compiler (`src/cmd/fort/Makefile`):** Built via `make fort-host` with `cc -std=c99 -O2` into `build/fort_host`, using `build/calypsi/rom_syms.h` (auto-generated from the SD-DOS ROM symbol table) for ROM I/O addresses.
* **Native 65C816 build (`src/cmd/Makefile`):** Built via `make fort` / `make cmd` with `cc65816 --core=65816 --code-model=large --data-model=large` (`-O1` for all modules except `codegen65816.c`, which is compiled at `-O0`) and linked against `libaim65neo.a` into `build/cmd/FORT.PGZ`.
* **OS SD Image (`tools/build_os_sd.py`):** Built via `make os-sd`; stages `/BIN/FORT.PGZ` directly into FAT16 `/BIN`, core samples (`examples/fortran/*.FOR`) into `/FORTRAN`, and documentation examples (`examples/fortran/docs/*.FOR`) into `/EXAMPLES`.

## Verification Suite

The Fortran suites run as part of the full **281-test** repository regression suite (`make test` / `make test-full`):

| Test File | Scope |
|---|---|
| `tests/test_fortran_phase1.py` | 39 language/compliance fixtures, CLI checks, optional `gfortran` oracle cross-validation, native `FORT.PGZ -c` |
| `tests/test_fortran_phase2.py` | `.PGZ` structure, native execution, self-hosted byte-identical compilation |
| `tests/test_fortran_phase3.py` | 3D arrays, dummy `DO`, `GOTO`, nested `STOP`, `build/os_sd.img` bare `FORT`, `/FORTRAN/*.FOR` |
| `tests/test_fortran_phase4_common_data.py` | `COMMON`, `BLOCK DATA`, `DATA` repeats/implied-`DO`, self-hosted parity |
| `tests/test_fortran_phase4_char_format.py` | `CHARACTER` ops/substrings/assumed-length/`CHARACTER FUNCTION`, format reversion |
| `tests/test_fortran_phase4_num32.py` | `INTEGER*4` & IEEE-754 `REAL*4` arithmetic, intrinsics, `Fw.d` I/O |
| `tests/test_fortran_phase5_*.py` | `OPEN`/`CLOSE`, control lists, SD-DOS 2-unit I/O, `REWIND`/`ENDFILE`/`BACKSPACE`/`INQUIRE` |
| `tests/test_fortran_step_a_intrinsics_char_conv.py` | Character & numeric conversion intrinsics + diagnostics (host + native parity) |
| `tests/test_fortran_step_b_format_internal_io.py` | `Ew.d`, `Lw`, `nH`, `Tn`/`TLn`/`TRn` & internal file I/O (host + native parity) |
| `tests/test_fortran_step_c_compliance_bench.py` | ANSI F77 compliance (`F77CMP`) & 65C816 scientific benchmarks (`BENCH`) |
| `tests/test_fortran_doc_examples.py` | All 6 `/EXAMPLES/*.FOR` documentation programs + `build/os_sd.img` staging |
| `tests/test_fortran_rt_stripping.py` | Isolated `N32_*` & `RT_BASE_*` dead-code stripping, transitive dependencies, monotonic `.PGZ` size ordering |
| `tests/test_fortran_transcendentals.py` | Semantic validation, 65C816 accuracy & edge cases for `SIN`/`COS`/`TAN`/`EXP`/`LOG`/`ALOG`/`LOG10`/`ALOG10`, host vs. native `FORT.PGZ` parity |
