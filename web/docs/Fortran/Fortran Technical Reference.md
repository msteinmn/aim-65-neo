# FOR-NEO Technical Reference

## Architecture Overview

FOR-NEO is a single-binary, zero-`malloc` C99 compiler targeting native **16-bit WDC 65C816** code. Both the host cross-compiler (`build/fort_host`) and the native AIM-65 NEO executable (`build/cmd/FORT.PGZ`) compile from `src/cmd/fort/` and emit byte-for-byte identical `.PGZ` binaries.

```text
src/cmd/fort/
  forneo.h        Shared IR, AST, symbol/COMMON/DATA/FORMAT tables, static limits
  cg_num32.h      32-bit numeric & transcendental runtime module flags (N32_*) & hook table
  main.c          CLI parsing (incl. --standalone), file orchestration, and diagnostics
  lexer.c         Fixed-form card reader (cols 1-72), continuation joiner, tokenizer
  symtab.c        Per-unit symbol/label tables, 34 intrinsics (incl. trig/exp/log/atan), string pool, i32 formatter
  parser.c        Recursive-descent parser, constant folding, FORMAT bytecode compiler
  sema.c          Type checking, COMMON layout, DO/IF/I/O validation, cross-unit calls
  codegen65816.c  Direct 65C816 emitter + Math_ROM JSL dispatch + stripped FORMAT/CHAR/SD-DOS/internal-file runtime
  cg_num32.c      32-bit I/O formatters (F/E/I), standalone fallback emitter, and Math_ROM baseline generator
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
| `$00:0200-$00:0FFF` | `$00` | Hardware stack (`SP` saved at entry, restored on `END`/`STOP`) |
| `$00:1000-$00:10FF` | `$00` | Direct Page (`DPR = $1000`): shared System Math Register Block (`$1000-$105F`), I/O state, saved caller state |
| `$02:0000-$02:47FF` | `$02` | Dead-code-stripped runtime stub + compiled 65C816 native code (up to `CG_CODE_MAX = 18 KB`) |
| `$02:8000-$02:FCFF` | `$02` | Static data segment (`DBR = $02`, zero-cleared + `DATA`-initialized at startup) |
| `$02:FD00-$02:FDFF` | `$02` | `CG_IO_LINE_BUF`: formatted record / tab-buffered output line scratch (256 B) |
| `$02:FE00-$02:FFFF` | `$02` | `CG_STR_TMP`: character concatenation & numeric formatting scratch (512 B) |
| `$25:0000-$25:3FFF` | `$25` | Flash-resident **Shared Math ROM** (`Math_ROM.raw`, 16 KB): 22-vector `JSL` jump table + hand-tuned 65C816 FP & table-driven transcendentals |

### Direct Page Layout (`DPR = $1000`)

| Offset | Physical Address | Symbol | Usage |
|---|---|---|---|
| `$00-$0A` | `$00:1000-$100B` | `DP_T0`..`DP_NEG` | 16-bit scratch, `DP_PTR` (`$08`), sign/preserved flag (`$0A`) |
| `$0C-$12` | `$00:100C-$1013` | `DP_SPTR0/1`, `DP_SLEN0/1` | Character pointer & length registers |
| `$14-$1A` | `$00:1014-$101B` | `DP_FCOL`, `DP_FLEN`, `DP_FMODE`, `DP_LAST_CR` | Formatted input cursor/length, mode, CRLF state |
| `$20-$33` | `$00:1020-$1033` | `DP_A32_*`..`DP_D32_*` | **System Math Register Block** (shared zero-copy ABI with `Math_ROM.raw`) |
| `$34-$5F` | `$00:1034-$105F` | FP / fmt scratch | `Math_ROM.raw` scratch & `F`/`E` numeric formatter workspace (`cg_num32.c`) |
| `$E0-$EE` | `$00:10E0-$10EF` | `DP_IO_MODE`, `DP_IO_EOF`, `DP_IO_ERR`, `DP_IF_*`, `DP_OUT_*` | Active I/O channel (`0`=console, `1..2`=SD slot, `3`=internal/record), EOF/ERR, tab cursor |
| `$F0-$F4` | `$00:10F0-$10F5` | `DP_SAV_SP`, `DP_SAV_DP`, `DP_SAV_DBR` | Saved SD-DOS caller state |

### Shared Math ROM Dispatch, `--standalone` Mode & Calling Convention
* **Shared Math ROM by default (`$25:0000`):** All 22 32-bit `INTEGER*4` (`NEG`, `MUL`, `DIVMOD`, `POW`, `CMP`), IEEE-754 `REAL*4` (`I2F`, `F2I`, `ADD`, `SUB`, `MUL`, `DIV`, `CMP`, `SQRT`, `POW_I`), and transcendental operations (`SIN`, `COS`, `TAN`, `EXP`, `LOG`/`ALOG`, `LOG10`/`ALOG10`, `ATAN`, `ATAN2`) emit 4-byte `JSL $25xxxx` calls into the 16 KB `Math_ROM.raw`. Because `FOR-NEO` runs with `DPR = $1000`, operands in `DP_A32`/`DP_B32` require zero copying, and hand-tuned 65C816 assembly + ROM lookup tables deliver **1.4x-9x** faster core FP and **3.6x-25x** faster transcendentals while shrinking trig-heavy `.PGZ` binaries by >3 KB.
* **`--standalone` CLI mode:** Passing `--standalone` disables `$25:xxxx` `JSL` calls and embeds dead-code-stripped `cg_num32.c` 65C816 math/transcendental bodies directly into the `.PGZ` executable.
* **Embedded runtime & dead-code stripping:** 16-bit integer helpers (`rt_mul16`, `rt_divmod16`, `rt_pow16`), `CHARACTER` ops (`RT_BASE_CHAR_OPS`), `FORMAT` engine (`RT_BASE_FMT_IO`), and 32-bit `I`/`F`/`E` I/O formatters (`N32_I32_IO`, `N32_F32_IO`) are emitted into the `.PGZ` only when referenced.
* **I/O & `FORMAT`:** Monitor UART (`JSL $00FF8C` / `$00FF90`), SD-DOS sequential file vectors (2 simultaneous slots with `OPEN`/`CLOSE`/`READ`/`WRITE`/`REWIND`/`ENDFILE`/`BACKSPACE`/`INQUIRE`), internal `CHARACTER` buffer I/O (`DP_IO_MODE=3`), and tab-buffered line flushing via `CG_IO_LINE_BUF`.
* **Pass-by-reference calls:** Call sites pass 16-bit Bank `$02` pointers in `g->param_base` (and string lengths in `g->char_len_base`). Rvalue expressions spill to 2-byte (16-bit) or 4-byte (`INTEGER*4`/`REAL*4`) temporaries. Return values arrive in `A` (16-bit), `DP_A32_LO/HI` (32-bit), or `DP_SPTR0/SLEN0` (`CHARACTER`).

## Native Toolchain, Host Cross-Compiler & OS SD Packaging

* **Host cross-compiler (`src/cmd/fort/Makefile`):** Built via `make fort-host` with `cc -std=c99 -O2` into `build/fort_host`, consuming auto-generated `build/calypsi/rom_syms.h` (SD-DOS vectors) and `build/calypsi/math_syms.h` (`Math_ROM.raw` `$25:xxxx` vectors).
* **Native 65C816 build (`src/cmd/Makefile`):** Built via `make fort` / `make cmd` with `cc65816 --core=65816 --code-model=large --data-model=large` (`-O1` for all modules except `codegen65816.c`, which is compiled at `-O0`) and linked against `libaim65neo.a` into `build/cmd/FORT.PGZ`.
* **Shared Math ROM (`tools/build_math_rom.c`):** Built via `make math-rom`; merges `cg_num32.c` baseline wrappers with hand-tuned 65C816 assembly (`src/math_rom/fp_opt.s`, `src/math_rom/fp_trans.s`) into the 16 KB `build/rom/Math_ROM.raw` image.
* **OS SD Image (`tools/build_os_sd.py`):** Built via `make os-sd`; stages `/BIN/FORT.PGZ` directly into FAT16 `/BIN`, core samples (`examples/fortran/*.FOR`) into `/FORTRAN`, and documentation examples (`examples/fortran/docs/*.FOR`) into `/EXAMPLES`.

## Verification Suite

The Fortran and Math ROM suites run as part of the full **301-test** repository regression suite (`make test` / `make test-full`):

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
| `tests/test_fortran_rt_stripping.py` | Isolated `N32_*` & `RT_BASE_*` dead-code stripping (incl. `--standalone`), transitive dependencies, monotonic `.PGZ` size ordering |
| `tests/test_fortran_transcendentals.py` | Semantic validation, 65C816 accuracy & edge cases for `SIN`/`COS`/`TAN`/`EXP`/`LOG`/`ALOG`/`LOG10`/`ALOG10`/`ATAN`/`ATAN2`, host vs. native `FORT.PGZ` parity |
| `tests/test_math_rom_phase3.py` | Default `Math_ROM.raw` `JSL $25xxxx` codegen vs. `--standalone` parity, `.PGZ` size reduction, and native `FORT.PGZ` equivalence |
| `tests/test_math_rom_phase4_fp.py` & `phase5_trans.py` | `<= 1-2 ULP` IEEE-754 accuracy & `DPR`/`DBR` ABI stress suites across 2,500+ random & edge-case inputs |
