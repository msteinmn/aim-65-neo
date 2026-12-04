# FOR-NEO: Implementation Specification & Phased Development Plan

## 1. Project Specification

**FOR-NEO** is a self-hosted **ANSI X3.9-1978 (Fortran 77) subset compiler** targeting the **WDC 65C816** on the **AIM-65 NEO**. It is written in portable, zero-`malloc` C99 so that the exact same source tree (`src/cmd/fort/`) builds both:

1. **Host cross-compiler (`build/fort_host`)** — compiled with the host C99 compiler (`cc -std=c99 -O2`) for rapid development and CI testing.
2. **Native 65C816 SD-DOS executable (`build/cmd/FORT.PGZ`)** — compiled with the Calypsi 65816 toolchain (`cc65816 --core=65816 --code-model=large --data-model=large`, `-O1` across modules except `codegen65816.c` at `-O0`) and linked against `libaim65neo.a`.

### Core Design Constraints & Guarantees
* **Byte-for-byte parity:** `build/fort_host` and `/BIN/FORT.PGZ` must emit byte-identical `.PGZ` executables for the same `.FOR` input.
* **Strict ANSI X3.9-1978 subset:** Implemented features follow F77 semantics strictly (fixed-form columns 1–72, 1–6 char identifiers without underscores, zero-trip `DO` loops, column-major arrays, non-recursive procedures). Unimplemented F77 features are explicitly rejected at compile time with `[UNSUPPORTED]` diagnostics rather than silently miscompiled.
* **Zero dynamic allocation:** All compiler tables (symbols, AST nodes, statements, labels, fixups, `COMMON`, `DATA`, `FORMAT`, emitted code) use fixed static buffers in `forneo.h` and `codegen65816.c` so `FORT.PGZ` runs deterministically within 65C816 bank limits.
* **Shared Math ROM + compact `.PGZ` binaries:** By default, emitted `.PGZ` programs load into a single 24-bit `'Z'` segment at `$02:0000` (stack at `$00:0200–$00:0FFF`, Direct Page `DPR = $1000` at `$00:1000–$00:10FF` with the shared System Math Register Block at `$00:1020–$00:1033`, code/runtime at `$02:0000–$02:47FF`, static data at `$02:8000–$02:FCFF`, I/O & string scratch at `$02:FD00–$02:FFFF`), calling the 16 KB Flash-resident `Math_ROM.raw` (`$25:0000–$25:3FFF`) via `JSL $25xxxx` and stripping unused runtime blocks (or embedding `cg_num32.c` routines when `--standalone` is passed).

### Source Tree Layout (`src/cmd/fort/`)
* `forneo.h` — Shared IR, AST, symbol/`COMMON`/`DATA`/`FORMAT` tables, and static limits.
* `cg_num32.h` — 32-bit numeric and transcendental runtime module flags (`N32_*`).
* `main.c` — CLI parsing (`-c`/`--check`, `--standalone`, `-v`, `-h`), file orchestration, and diagnostics.
* `lexer.c` — Fixed-form card reader (cols 1–72), continuation joiner (up to 6 lines), tokenizer.
* `symtab.c` — Per-unit symbol/label tables, 34 built-in intrinsics (incl. `ATAN`/`ATAN2`), string pool, `i32` formatter.
* `parser.c` — Recursive-descent parser, constant folding, `FORMAT` bytecode compiler.
* `sema.c` — Type checking, `COMMON` layout, `DO`/`IF`/I/O validation, cross-unit call checking.
* `codegen65816.c` — Direct 65C816 emitter, `Math_ROM.raw` `JSL` dispatch, and dead-code-stripped runtime (`FORMAT`, `CHARACTER`, SD-DOS, internal files).
* `cg_num32.c` — 32-bit `I`/`F`/`E` I/O formatters, `--standalone` fallback emitter, and `Math_ROM.raw` baseline generator.
* `pgz_writer.c` — PGZ (`'Z'`) 24-bit segment binary writer.

---

## 2. Phased Implementation Plan (Completed)

### Phase 1 — Frontend, Fixed-Form Lexer, Parser, Semantic Analyzer & CLI
* **Scope:** Fixed-form card reader (cols 1–72, col-1 comments, cols 1–5 labels, col-6 continuations), recursive-descent parser, static AST and symbol tables, default implicit typing (`I–N` `INTEGER`, `A–H`/`O–Z` `REAL`), `PARAMETER` constant folding, semantic type checking, explicit `[UNSUPPORTED]` diagnostics, and CLI flags (`-c`/`--check`, `-v`, `--help`).
* **Verification:** `tests/test_fortran_phase1.py` (39 language/compliance fixtures, CLI checks, optional host `gfortran` oracle cross-validation, native `FORT.PGZ -c`).

### Phase 2 — Direct 65C816 Codegen, `.PGZ` Writer & Self-Hosted Parity
* **Scope:** Direct 16-bit WDC 65C816 instruction emitter (`codegen65816.c`), Bank `$02` code/data layout, Direct Page (`DPR = $1000`, shared math block at `$00:1020–$00:1033`) runtime conventions, 16-bit integer/logical runtime (`rt_mul16`, `rt_divmod16`, `rt_pow16`), Monitor UART console I/O (`PRINT *`, `READ *`), and PGZ (`'Z'`) binary writer (`pgz_writer.c`).
* **Verification:** `tests/test_fortran_phase2.py` (`.PGZ` structure, native 65C816 execution under `py65816`, byte-identical host `fort_host` vs. native `FORT.PGZ` compilation).

### Phase 3 — Arrays, Control Flow, Subprograms & OS SD Packaging
* **Scope:** Up to 3D column-major arrays with custom lower bounds, labeled `DO` loops (zero-trip semantics, positive/negative steps, shared terminal labels), `IF`/`ELSE IF`/`ELSE`/`ENDIF`, logical `IF`, `GOTO`, `CONTINUE`, `STOP`, `SUBROUTINE` and `FUNCTION` pass-by-reference calls (with non-recursive enforcement), and OS SD image staging (`tools/build_os_sd.py` -> `/BIN/FORT.PGZ`, `/FORTRAN/*.FOR`).
* **Verification:** `tests/test_fortran_phase3.py` (3D arrays, dummy `DO`, `GOTO`, nested `STOP`, `build/os_sd.img` bare `FORT`, `/FORTRAN/*.FOR` samples).

### Phase 4 — `COMMON`/`DATA`, `CHARACTER`, `FORMAT` & 32-Bit Numerics
* **Phase 4A (`COMMON` & `DATA`):** Blank and named `COMMON` blocks across program units, `BLOCK DATA`, static `DATA` initialization with repeat counts and implied-`DO` lists.
  * *Verification:* `tests/test_fortran_phase4_common_data.py`.
* **Phase 4B (`CHARACTER` & Core `FORMAT`):** `CHARACTER*n` (`n = 1..255`), `CHARACTER*(*)` dummy arguments/`PARAMETER`, `//` concatenation, `S(lo:hi)` substrings, `CHARACTER FUNCTION`, core `FORMAT` bytecode compiler (`Iw`, `Iw.m`, `A`, `Aw`, `nX`, `'...'`, `/`, nested groups), and ANSI F77 format reversion.
  * *Verification:* `tests/test_fortran_phase4_char_format.py`.
* **Phase 4C (32-Bit `INTEGER*4` & IEEE-754 `REAL*4`):** `cg_num32.c` software 32-bit signed integer and IEEE-754 single-precision floating-point arithmetic, automatic mixed-mode promotion (`INTEGER*2` -> `INTEGER*4` -> `REAL*4`), `SQRT`, `REAL**INTEGER` (`rt_fpow_i`), and `Fw.d` I/O.
  * *Verification:* `tests/test_fortran_phase4_num32.py`.

### Phase 5 — SD-DOS Sequential File I/O
* **Scope:** Up to 2 simultaneous SD-DOS sequential file units supporting `OPEN` (`STATUS='OLD'|'NEW'|'UNKNOWN'|'REPLACE'`), `CLOSE` (`STATUS='KEEP'|'DELETE'`), `READ`, `WRITE`, `REWIND`, `ENDFILE`, `BACKSPACE`, and `INQUIRE` (`FILE=`, `UNIT=`, `EXIST=`, `OPENED=`, `NUMBER=`, `NAMED=`, `NAME=`), with `IOSTAT=`, `END=`, and `ERR=` control-list handling.
* **Verification:** `tests/test_fortran_phase5_*.py`.

### Step A — Character & Numeric Conversion Intrinsics
* **Scope:** Full built-in support for `LEN`, `INDEX`, `CHAR`, `ICHAR`, `INT`, `IFIX`, `NINT`, `REAL`, `FLOAT`, plus numeric intrinsics (`ABS`, `IABS`, `MOD`, `AMOD`, `SIGN`, `ISIGN`, `DIM`, `IDIM`, `MIN`, `MAX`, `MIN0`, `MAX0`, `AMIN1`, `AMAX1`) and strict semantic diagnostics.
* **Verification:** `tests/test_fortran_step_a_intrinsics_char_conv.py` (host + native parity).

### Step B — Extended `FORMAT` Descriptors & Internal File I/O
* **Scope:** `Ew.d`, `Lw`, `nH`, `Tn`, `TLn`, `TRn` edit descriptors, tab-buffered line flushing via `CG_IO_LINE_BUF` (`$02:FD00–$02:FDFF`), and internal file `READ`/`WRITE` on scalar `CHARACTER` variables (`DP_IO_MODE = 3`).
* **Verification:** `tests/test_fortran_step_b_format_internal_io.py` (host + native parity).

### Step C — ANSI F77 Compliance, Scientific Benchmarks & Documentation Examples
* **Scope:** End-to-end compliance workload (`F77CMP`), 65C816 scientific benchmark (`BENCH`: Sieve, 6x6 `REAL*4` MatMul, Simpson integration, Newton-Raphson `SQRT(2)`, `INTEGER*4` sum of cubes), and 6 bundled `/EXAMPLES/*.FOR` programs (`TEMPTB`, `GAUSS`, `NUMINT`, `STATS`, `TRIG`, `BIGFAC`).
* **Verification:** `tests/test_fortran_step_c_compliance_bench.py`, `tests/test_fortran_doc_examples.py`.

### Post-Step C — Runtime Dead-Code Stripping & Transcendental Math
* **Runtime Dead-Code Stripping & Shared Math ROM:** Modularized `cg_num32.c` (`N32_*` flags in `cg_num32.h`) and base runtime groups (`RT_BASE_CHAR_OPS`, `RT_BASE_FMT_IO`) with transitive dependency resolution, paired with default `JSL $25xxxx` dispatch to the 16 KB `Math_ROM.raw` (`$25:0000–$25:3FFF`) and `--standalone` fallback for self-contained `.PGZ` binaries.
  * *Verification:* `tests/test_fortran_rt_stripping.py`, `tests/test_math_rom_phase3.py`.
* **Transcendental Intrinsics:** Added IEEE-754 `REAL*4` `SIN`, `COS`, `TAN`, `EXP`, `LOG`/`ALOG`, `LOG10`/`ALOG10`, `ATAN`, and `ATAN2` (34 built-in intrinsics, backed by table-driven 65C816 routines in `Math_ROM.raw`).
  * *Verification:* `tests/test_fortran_transcendentals.py`, `tests/test_math_rom_phase4_fp.py`, `tests/test_math_rom_phase5_trans.py` (semantic validation, `<= 1–2 ULP` accuracy, edge cases, host vs. native `FORT.PGZ` parity).

---

## 3. Explicitly Out of Scope (Rejected with `[UNSUPPORTED]`)

* `DOUBLE PRECISION` (`REAL*8`), `COMPLEX`, `LOGICAL*4`
* `IMPLICIT`, `EQUIVALENCE`, assumed-size `(*)` arrays, >3 array dimensions
* Arithmetic `IF`, computed/assigned `GOTO`, `ASSIGN`, `PAUSE`, `ENTRY`, alternate `RETURN` (`*n`), statement functions, `EXTERNAL`/`INTRINSIC` procedure arguments, Fortran 90 free-form / `ENDDO`
* Direct-access / unformatted / scratch file I/O (`ACCESS='DIRECT'`, `FORM='UNFORMATTED'`, `RECL=`, `REC=`, `STATUS='SCRATCH'`)
* Inverse/hyperbolic trig (`ASIN`, `ACOS`, `SINH`, `COSH`, `TANH`), `AINT`, `ANINT`, and lexical character intrinsics (`LGE`, `LGT`, `LLE`, `LLT`)
````[cite: 8, 9, 13, 14, 15, 16]
