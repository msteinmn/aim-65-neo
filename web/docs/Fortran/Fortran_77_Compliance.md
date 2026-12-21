# FOR-NEO ANSI X3.9-1978 Compliance Report & Math Reference

## Executive Summary

FOR-NEO is a self-hosted **ANSI X3.9-1978 (Fortran 77) subset compiler** targeting the WDC 65C816 (AIM-65 NEO). Both the host cross-compiler (`build/fort_host`) and the native SD-DOS executable (`/BIN/FORT.PGZ`) build from the same C99 source tree and emit byte-for-byte identical `.PGZ` binaries.

* **Regression status:** Full repository regression suite passing across Monitor, SD-DOS, Calypsi C, Shared Math ROM (Phases 1–5), and `FOR-NEO` (Phases 1–5, Steps A–C, dead-code stripping, transcendentals, and documentation examples).
* **Strictness:** Where a Fortran 77 feature is implemented, FOR-NEO enforces ANSI X3.9-1978 rules strictly (columns 1–72, 6-character identifiers without underscores, zero-trip `DO` loops, column-major arrays, non-recursive `FUNCTION`s, specification-before-executable ordering).
* **Scope:** Omitted standard features are explicitly rejected at compile time with `[UNSUPPORTED]` diagnostics rather than silently miscompiled.

## Compliance & Benchmark Test Suite Assessment

### What You Can Trust
1. **End-to-end 65C816 execution:** Compiled `.PGZ` binaries run on the actual AIM-65 NEO 65C816 simulator (`AIM65TestHarness`) under SD-DOS, validating code generation, Direct Page conventions, stack unwinding, FAT16 file I/O, and runtime math.
2. **Host/native compiler parity:** Compliance, file I/O, formatting, and benchmark tests compile each program with both `fort_host` and native `FORT.PGZ` and verify matching output (and byte-identical binaries on `build/os_sd.img`).
3. **Real bug detection:** The Step C suite caught a real codegen defect (spilling 32-bit `REAL` expression arguments to 2-byte temporaries in user `FUNCTION` calls).

### Known Limitations & Blind Spots
1. **Self-authored oracle:** Tests were written alongside the compiler rather than imported from an independent conformance suite such as the **NIST/NBS Fortran Compiler Validation System (FCVS)**.
2. **`gfortran` oracle tests optional:** The 4 `gfortran` cross-validation tests in `test_fortran_phase1.py` skip automatically when `gfortran` is not installed on the host.
3. **IEEE-754 edge cases:** Core FP primitives (`opt_fadd`/`fsub`/`fmul`/`fdiv`) and transcendentals in `Math_ROM.raw` are stress-tested across 2,500+ edge-case and random inputs (`<= 1–2 ULP`) in `test_math_rom_phase4_fp.py` and `test_math_rom_phase5_trans.py`; extreme `Ew.d` formatter exponents are not exhaustively fuzzed.
4. **Subset vs. full standard:** Passing Step C confirms conformance of the *implemented subset*, not drop-in compatibility with arbitrary mainframe F77 codebases (e.g., Netlib/LAPACK).

### Step C Telemetry Baseline (65C816 Simulator)

| Program | Workload | `.PGZ` Size | 65C816 Instructions | Parity |
|---|---|---:|---:|---|
| `F77CMP` | Zero-trip/neg-step `DO`, `COMMON`/`DATA`, `SUBROUTINE`/`FUNCTION`, `Ew.d`/`Lw`/`nH`/`T`/`TR`, internal file round-trip | 6,437 B | 99,500 | Host + Native `FORT.PGZ` |
| `BENCH` | Sieve (N=500), 6x6 `REAL*4` MatMul, Simpson integration + Newton-Raphson `SQRT(2)`, `INTEGER*4` sum of cubes 1..50 | 8,389 B | 555,000 | Host + Native `FORT.PGZ` |

## ANSI X3.9-1978 Feature Matrix

| Category | Supported & Verified | Omitted / Rejected (`[UNSUPPORTED]`) |
|---|---|---|
| **Source form** | Fixed-form cols 1–72 (73+ ignored), col-1 `C`/`c`/`*` comments, labels cols 1–5, col-6 continuations (up to 6), 1–6 char alphanumeric identifiers | Underscores in identifiers, >6-char identifiers, Fortran 90 free-form |
| **Data types** | `INTEGER` / `INTEGER*2` (16-bit), `INTEGER*4` (32-bit), `REAL` / `REAL*4` (IEEE-754 32-bit), `LOGICAL` (16-bit), `CHARACTER*n` (`n=1..255`), `CHARACTER*(*)` (dummy/`PARAMETER`) | `DOUBLE PRECISION` (`REAL*8`), `COMPLEX`, `LOGICAL*4`, `REAL*8` |
| **Declarations** | Default implicit typing (`I–N` `INTEGER`, `A–H,O–Z` `REAL`), `PARAMETER`, `DIMENSION` (up to 3D with custom lower bounds), `COMMON` (blank & named), `BLOCK DATA`, `DATA` (repeat counts & implied-`DO`) | `IMPLICIT`, `EQUIVALENCE`, `SAVE` (variables are statically allocated), assumed-size `(*)` arrays, >3 array dimensions |
| **Control flow** | `DO` (zero-trip, positive/negative step, shared terminal label), block `IF`/`ELSE IF`/`ELSE`/`ENDIF`, logical `IF`, unconditional `GOTO`, `CONTINUE`, `STOP` | Arithmetic `IF (L1,L2,L3)`, computed `GOTO`, `ASSIGN` / assigned `GOTO`, `PAUSE`, Fortran 90 `ENDDO` |
| **Procedures** | `PROGRAM` (or implicit main), `SUBROUTINE`, `FUNCTION` (numeric, logical, `CHARACTER`), pass-by-reference, non-recursive enforcement | `ENTRY`, alternate returns (`*n`), statement functions, `EXTERNAL`/`INTRINSIC` procedure arguments |
| **Character ops** | Assignment (space-padded/truncated), `//` concatenation, `S(lo:hi)` substrings, relational ops (`.EQ.`–`.GE.`), `LEN`, `INDEX`, `CHAR`, `ICHAR` | `LGE`, `LGT`, `LLE`, `LLT` lexical intrinsics |
| **I/O statements** | Console `*`, SD-DOS sequential formatted files (`OPEN`, `CLOSE`, `READ`, `WRITE`, `REWIND`, `ENDFILE`, `BACKSPACE`, `INQUIRE`), internal files (`CHARACTER` variable unit), `IOSTAT=`, `END=`, `ERR=` | `ACCESS='DIRECT'`, `FORM='UNFORMATTED'`, `RECL=`, `REC=`, `STATUS='SCRATCH'`, `OPEN` without `FILE=` |
| **`FORMAT` descriptors** | `Iw`, `Iw.m`, `Fw.d`, `Ew.d`, `Lw`, `A`, `Aw`, `nX`, `nH`, `'...'`, `Tn`, `TLn`, `TRn`, `/`, repeat counts, group nesting (up to 2 levels), format reversion | `Gw.d`, `Dw.d`, `kP` scale factor, `BN`/`BZ`, `S`/`SP`/`SS`, >2 nested parenthesis levels |

> **Storage-unit note:** ANSI X3.9-1978 defines `INTEGER` and `REAL` as occupying one numeric storage unit of equal size. On the 65C816, FOR-NEO defaults `INTEGER` to 16-bit (`INTEGER*2`, 2 bytes) while `REAL` is 32-bit (`REAL*4`, 4 bytes). Match types consistently across `COMMON` blocks (or use `INTEGER*4` when matching 4-byte `REAL*4` width).

## Numeric Types & Precision

| Type | Size | Representation | Range / Precision |
|---|---:|---|---|
| `INTEGER` / `INTEGER*2` | 2 bytes | Signed 16-bit two's complement | -32,768 to +32,767 |
| `INTEGER*4` | 4 bytes | Signed 32-bit two's complement (`Math_ROM.raw` / `cg_num32.c`) | -2,147,483,648 to +2,147,483,647 |
| `REAL` / `REAL*4` | 4 bytes | IEEE-754 single precision (1 sign, 8 exp, 23 mantissa; `Math_ROM.raw` / `cg_num32.c`) | ~1.2E-38 to ~3.4E+38, ~6–7 decimal digits |
| `LOGICAL` | 2 bytes | 16-bit boolean | `.FALSE.` (`0`), `.TRUE.` (`1` / non-zero) |

* **Promotion:** `INTEGER*2` -> `INTEGER*4` -> `REAL*4`.
* **Exponentiation (`**`):** Supports `INTEGER**INTEGER` and `REAL*4**INTEGER` (positive or negative integer exponents via `rt_fpow_i`). `REAL**REAL` is not built in.

## Supported Math & Intrinsic Functions (34 Total)

### Numeric & Math Intrinsics

| Intrinsic | Arguments | Return Type | Precision | Behavior |
|---|---|---|---|---|
| `ABS(x)` | `REAL*4` or `INTEGER*2` | Matches arg | 32-bit float / 16-bit int | Generic absolute value `|x|` |
| `IABS(i)` | `INTEGER*2` | `INTEGER*2` | 16-bit int | Integer absolute value `|i|` |
| `SQRT(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit (`<= 1 ULP`) | Table-seeded Q0.15 + 8x8 QSQR interpolation + 1 Newton-Raphson step (`opt_fsqrt`); returns `0.0` for `x <= 0` |
| `SIN(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Sine of `x` (radians) |
| `COS(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Cosine of `x` (radians) |
| `TAN(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Tangent of `x` (radians) |
| `EXP(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Natural exponential `e**x` |
| `LOG(x)` / `ALOG(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Natural logarithm `ln(x)` |
| `LOG10(x)` / `ALOG10(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Common (base-10) logarithm `log10(x)` |
| `ATAN(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Arctangent of `x` (radians in `[-pi/2, +pi/2]`) |
| `ATAN2(y, x)` | 2 x `REAL*4` | `REAL*4` | IEEE-754 32-bit | Four-quadrant arctangent `atan2(y, x)` (radians in `[-pi, +pi]`) |
| `MOD(a, b)` | 2 x `INTEGER*2` | `INTEGER*2` | 16-bit int | Remainder `a - int(a/b)*b` (sign of `a`) |
| `AMOD(a, b)` | 2 x `REAL*4` | `REAL*4` | IEEE-754 32-bit | Floating-point remainder `a - int(a/b)*b` |
| `SIGN(a, b)` | 2 x `REAL*4` or `INTEGER*2` | Matches args | 32-bit float / 16-bit int | Transfer sign of `b` to `|a|` (`-0.0` treated as non-negative) |
| `ISIGN(a, b)` | 2 x `INTEGER*2` | `INTEGER*2` | 16-bit int | Integer transfer of sign |
| `DIM(a, b)` | 2 x `REAL*4` or `INTEGER*2` | Matches args | 32-bit float / 16-bit int | Positive difference `max(a - b, 0)` |
| `IDIM(a, b)` | 2 x `INTEGER*2` | `INTEGER*2` | 16-bit int | Integer positive difference `max(a - b, 0)` |
| `MIN(a, b, ...)` | 2+ x `REAL*4` or `INTEGER*2` | Matches args | 32-bit float / 16-bit int | Generic minimum |
| `MAX(a, b, ...)` | 2+ x `REAL*4` or `INTEGER*2` | Matches args | 32-bit float / 16-bit int | Generic maximum |
| `MIN0(a, b, ...)` | 2+ x `INTEGER*2` | `INTEGER*2` | 16-bit int | Specific integer minimum |
| `MAX0(a, b, ...)` | 2+ x `INTEGER*2` | `INTEGER*2` | 16-bit int | Specific integer maximum |
| `AMIN1(a, b, ...)` | 2+ x `REAL*4` | `REAL*4` | IEEE-754 32-bit | Specific real minimum |
| `AMAX1(a, b, ...)` | 2+ x `REAL*4` | `REAL*4` | IEEE-754 32-bit | Specific real maximum |

### Type Conversion & Rounding Intrinsics

| Intrinsic | Arguments | Return Type | Behavior |
|---|---|---|---|
| `INT(x)` | `INTEGER*2`, `INTEGER*4`, or `REAL*4` | `INTEGER*2` | Truncate toward zero to 16-bit integer |
| `IFIX(x)` | `REAL*4` | `INTEGER*2` | Truncate `REAL*4` toward zero to `INTEGER*2` |
| `NINT(x)` | `REAL*4` | `INTEGER*2` | Nearest integer (round half away from zero) |
| `REAL(x)` | `INTEGER*2`, `INTEGER*4`, or `REAL*4` | `REAL*4` | Convert numeric argument to IEEE-754 `REAL*4` |
| `FLOAT(i)` | `INTEGER*2` or `INTEGER*4` | `REAL*4` | Convert integer to IEEE-754 `REAL*4` |

### Character Intrinsics

| Intrinsic | Arguments | Return Type | Behavior |
|---|---|---|---|
| `LEN(s)` | `CHARACTER` | `INTEGER*2` | Declared length of string/variable |
| `INDEX(s, sub)` | 2 x `CHARACTER` | `INTEGER*2` | 1-based position of `sub` in `s`, or `0` |
| `CHAR(i)` | `INTEGER*2` | `CHARACTER*1` | ASCII character for code `i` (`0..255`) |
| `ICHAR(c)` | `CHARACTER` | `INTEGER*2` | ASCII code of first character of `c` |

### Transcendental, Exponential & Logarithmic Intrinsics

| Intrinsic | Arguments | Return Type | Precision | Behavior |
|---|---|---|---|---|
| `SIN(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Sine of `x` (radians) |
| `COS(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Cosine of `x` (radians) |
| `TAN(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Tangent of `x` (radians) |
| `EXP(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Natural exponential $e^x$ |
| `LOG(x)` / `ALOG(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Natural logarithm $\ln(x)$ |
| `LOG10(x)` / `ALOG10(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Common (base-10) logarithm $\log_{10}(x)$ |
| `ATAN(x)` | `REAL*4` | `REAL*4` | IEEE-754 32-bit | Arctangent $\operatorname{atan}(x)$ in $[-\pi/2, +\pi/2]$ |
| `ATAN2(y, x)` | 2 x `REAL*4` | `REAL*4` | IEEE-754 32-bit | Four-quadrant $\operatorname{atan2}(y, x)$ in $[-\pi, +\pi]$ |

### Remaining Omitted Intrinsics

Inverse and hyperbolic trigonometric functions (`ASIN`, `ACOS`, `SINH`, `COSH`, `TANH`) as well as `AINT` and `ANINT` are not built into `Math_ROM.raw` / `cg_num32.c` and are rejected with `[UNSUPPORTED]`.
