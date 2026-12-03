# FOR-NEO User Guide

FOR-NEO is a self-hosted **ANSI Fortran 77 (X3.9-1978) subset compiler** for the **AIM-65 NEO** (WDC 65C816) that we developed as part of this project. It runs natively under **SD-DOS** (`/BIN/FORT.PGZ`) and compiles `.FOR` source files directly into compact, dead-code-stripped 65C816 `.PGZ` executables linked against the 16 KB Flash-resident `Math_ROM.raw` (`$25:0000`) by default (or self-contained with `--standalone`).

For the full standards audit and exact numeric/intrinsic precision tables, see [FOR-NEO-COMPLIANCE-MATH.md](FOR-NEO-COMPLIANCE-MATH.md).

## Why Fortran?

Created at IBM in 1957 by John Backus's team for *Formula Translation*, Fortran predates C (1972) by fifteen years yet remains one of the fastest and most enduring languages in scientific and high-performance computing—powering climate and weather models, fluid dynamics, astrophysics, and large-scale numerical simulations. Rather than competing with C, the two languages reflect complementary engineering goals: C became the language of systems programming and the machinery that makes computers work, while Fortran became the language of the mathematics that makes computers useful for science. Because Fortran's semantics were designed around mathematical formulas, column-major multidimensional arrays, and strict rules against overlapping array memory (aliasing), compilers have stronger guarantees to optimize numerical loops aggressively—allowing Fortran to match or outperform C in demanding numerical workloads. Although modern Fortran has evolved well beyond fixed-form source with dynamic allocation, modules, array operations, and parallelism, the underlying math has not changed; on the AIM-65 NEO, FOR-NEO brings that same clarity and native-compiled speed to scientific and numerical programming alongside the Calypsi C toolchain, though the 65C816 lacks a HW math co-processor. As a nice extension the Teensy 4.1 could serve as a significantly faster math processor.

## Quick Start on AIM-65 NEO

With the OS SD card mounted, enter SD-DOS (`>`) from the Monitor:

```text
< >
SD> CD /FORTRAN
SD> LS
SD> FORT SIEVE.FOR
WROTE SIEVE.PGZ
SD> SIEVE
PRIMES UP TO 100 = 25
SD>
```

Additional scientific, math, and SD-DOS file-I/O examples live in **`/EXAMPLES`**:

```text
SD> CD /EXAMPLES
SD> LS
SD> FORT GAUSS.FOR
WROTE GAUSS.PGZ
SD> RUN GAUSS
```

If no output filename is supplied, `FORT` derives an 8.3 `.PGZ` name in the current directory (e.g., `GAUSS.FOR` -> `GAUSS.PGZ`). By default, compiled `.PGZ` executables call into the shared 16 KB Flash-resident `Math_ROM.raw` (`$25:0000–$25:3FFF`) via `JSL $25xxxx` and dead-code-strip unused character and formatted-I/O runtime modules (`--standalone` embeds `cg_num32.c` math/transcendental bodies directly into the `.PGZ`).

```text
      PROGRAM MATADD
      REAL A(50,50), B(50,50), C(50,50)
      INTEGER I, J

      DO 20 J = 1, 50
        DO 10 I = 1, 50
          A(I,J) = 2.0
          B(I,J) = 3.0
          C(I,J) = A(I,J) + B(I,J)
   10   CONTINUE
   20 CONTINUE

      PRINT *, C(1,1)
      END
```

## Command-Line Usage

```text
FORT [-c|--check] [--standalone] [-v] <input.for> [output.pgz]
```

| Option | Behavior |
|---|---|
| `-c`, `--check` | Syntax and semantic validation only; emits no `.PGZ` file. |
| `--standalone` | Embed self-contained `cg_num32.c` 32-bit/FP/transcendental routines instead of calling `Math_ROM.raw` (`$25:0000`). |
| `-v` | Verbose summary (`OK: <file> (N units, M globals)`). |
| `--help`, `-h` | Print usage banner and exit. |
| `output.pgz` | Optional explicit output path (defaults to `<stem>.PGZ`). |

**Exit Codes:** `0` on success; `1` on lexical, syntax, semantic, unsupported-construct, codegen, or I/O error.

## Host Cross-Compilation (macOS / Linux)

```bash
make fort-host
build/fort_host examples/fortran/SIEVE.FOR build/SIEVE.PGZ
```

`build/fort_host` and native `/BIN/FORT.PGZ` share the exact same C frontend and 65C816 backend and produce byte-for-byte identical `.PGZ` binaries.

## Supported Fortran 77 Language Elements

### Source Format
* **Fixed-form columns 1–72** (columns 73+ ignored).
* **Comments:** `C`, `c`, or `*` in column 1, or blank lines.
* **Statement labels:** 1–5 digits in columns 1–5.
* **Continuation lines:** Any non-blank, non-`0` character in column 6 (up to 6 continuations per statement, max 512 joined chars).
* **Identifiers:** 1–6 ASCII letters/digits starting with a letter (case-insensitive; underscores rejected).

### Data Types & Declarations
* **`INTEGER` / `INTEGER*2`** — 16-bit signed two's complement (`-32768` to `32767`).
* **`INTEGER*4`** — 32-bit signed two's complement (`-2147483648` to `2147483647`).
* **`REAL` / `REAL*4`** — 32-bit IEEE-754 single precision (~6–7 significant decimal digits).
* **`LOGICAL`** — 16-bit boolean (`.FALSE.` = `0`, `.TRUE.` = non-zero).
* **`CHARACTER*n`** (`n = 1..255`) — Fixed-length ASCII strings; **`CHARACTER*(*)`** supported for dummy arguments and `PARAMETER`.
* **Default implicit typing:** Undeclared names beginning with `I`–`N` default to `INTEGER` (`*2`); names beginning with `A`–`H` or `O`–`Z` default to `REAL` (`*4`).
* **`PARAMETER (NAME = const_expr, ...)`** — Compile-time integer, logical, real, or character constants.
* **`DIMENSION` / arrays** — Up to **3 dimensions** with optional explicit lower bounds (e.g., `REAL A(-2:2, 0:1, 1:3)`), stored in Fortran **column-major** order. Subscripts must be `INTEGER` (`*2`).
* **`COMMON` & `BLOCK DATA`** — Blank `COMMON //` and named `COMMON /NAME/` shared across units; static initialization via `BLOCK DATA` and `DATA`.
* **`DATA`** — Static initialization of scalars, arrays, `CHARACTER` strings, and `COMMON` members, including repeat counts (`4*0.0`) and implied-`DO` lists.

### Statements, Procedures & Control Flow
* Program units: `PROGRAM` (or implicit main), `SUBROUTINE`, `FUNCTION` (numeric, logical, `CHARACTER*n`), `BLOCK DATA`, `END`.
* Assignment (`=`), `CONTINUE`, `STOP [msg]`, `RETURN`, `CALL`, unconditional `GOTO label`.
* Logical `IF (cond) stmt`, block `IF (cond) THEN` / `ELSE IF (cond) THEN` / `ELSE` / `ENDIF`.
* Labeled `DO label var = start, stop [, step]` — zero-trip semantics, positive/negative steps, shared terminal `CONTINUE` labels.
* Pass-by-reference arguments (scalars, arrays, expressions, and `CHARACTER` strings with hidden lengths). Recursive `FUNCTION` calls are rejected per ANSI F77.

### Operators & Character Operations
* **Arithmetic:** `+`, `-`, `*`, `/`, `**` (`INTEGER**INTEGER`, `REAL**INTEGER`), unary `+` / `-`, automatic mixed-mode promotion.
* **Relational:** `.EQ.`, `.NE.`, `.LT.`, `.LE.`, `.GT.`, `.GE.` (numeric and space-padded `CHARACTER`).
* **Logical:** `.NOT.`, `.AND.`, `.OR.`, `.EQV.`, `.NEQV.`.
* **Character:** `//` concatenation and `S(lo:hi)` substrings.

### Intrinsic Functions (34 Built-In)
* **Math / Numeric:** `ABS`, `IABS`, `SQRT`, `MOD`, `AMOD`, `SIGN`, `ISIGN`, `DIM`, `IDIM`, `MIN`, `MAX`, `MIN0`, `MAX0`, `AMIN1`, `AMAX1`.
* **Trigonometric, Inverse Trig, Exponential & Logarithmic:** `SIN`, `COS`, `TAN`, `EXP`, `LOG`, `ALOG`, `LOG10`, `ALOG10`, `ATAN`, `ATAN2`.
* **Conversion / Rounding:** `INT`, `IFIX`, `NINT`, `REAL`, `FLOAT`.
* **Character:** `LEN`, `INDEX`, `CHAR`, `ICHAR`.

### Input / Output & `FORMAT` Descriptors
* **Console I/O:** List-directed `PRINT *`, `READ *`, `WRITE(*,*)`, `READ(*,*)`, and formatted `WRITE(*, fmt)` / `READ(*, fmt)`.
* **SD-DOS Sequential File I/O (up to 2 simultaneous units):** `OPEN` (`STATUS='OLD'|'NEW'|'UNKNOWN'|'REPLACE'`), `CLOSE` (`STATUS='KEEP'|'DELETE'`), `READ`, `WRITE`, `REWIND`, `ENDFILE`, `BACKSPACE`, and `INQUIRE` (`FILE=`, `UNIT=`, `EXIST=`, `OPENED=`, `NUMBER=`, `NAMED=`, `NAME=`), with `IOSTAT=`, `END=`, `ERR=`.
* **Internal File I/O:** `WRITE(char_var, fmt)` and `READ(char_var, fmt)` on scalar `CHARACTER` variables.
* **`FORMAT` edit descriptors:** `Iw`, `Iw.m`, `Fw.d`, `Ew.d`, `Lw`, `A`, `Aw`, `nX`, `nH`, `'...'`, `Tn`, `TLn`, `TRn`, `/`, repeat counts, up to 2 nested group levels, and ANSI F77 format reversion.

### Explicitly Unsupported Constructs
`DOUBLE PRECISION`, `COMPLEX`, `LOGICAL*4`, `IMPLICIT`, `EQUIVALENCE`, assumed-size `(*)` arrays, >3 array dimensions, computed/assigned `GOTO`, arithmetic `IF`, Fortran 90 `ENDDO`, `ACCESS='DIRECT'`, `FORM='UNFORMATTED'`, `RECL=`, `REC=`, `STATUS='SCRATCH'`, inverse/hyperbolic trigonometric intrinsics (`ASIN`, `ACOS`, `SINH`, `COSH`, `TANH`), `AINT`, `ANINT`, and recursive subprogram calls are rejected with `[UNSUPPORTED]` or `[SEMANTIC]` diagnostics.

## Bundled Sample Programs on the OS SD Card

### `/FORTRAN` — Core Quick-Start Samples (`examples/fortran/`)

| File | Demonstrates |
|---|---|
| `SIEVE.FOR` | Sieve of Eratosthenes (`LOGICAL` array, nested `DO`, `PRINT *`) |
| `FACT.FOR` | Factorials `1!`–`7!` plus `IGCD`/`ILCM` (`FUNCTION`, `MOD`, `GOTO`) |
| `MATRIX.FOR` | 3x3 integer matrix multiplication (`SUBROUTINE`, 2D arrays, nested `DO`) |
| `GUESS.FOR` | Interactive number guessing game (`READ *`, `IF`/`ELSE IF`, `IABS`, `MOD`) |

### `/EXAMPLES` — Scientific, Math & SD-DOS Examples (`examples/fortran/docs/`)

| File | Demonstrates |
|---|---|
| `TEMPTB.FOR` | Formatted Celsius/Fahrenheit/Kelvin table (`REAL*4`, `H` literals, `T`/`TR` tabs, `F`/`E`) |
| `GAUSS.FOR` | 4x4 linear system solver `Ax = b` with partial pivoting (`REAL` 2D arrays, `SUBROUTINE`, `ABS`) |
| `NUMINT.FOR` | Simpson's rule integration + Newton-Raphson root finder & `SQRT(2)` check (`REAL FUNCTION`, `Ew.d`) |
| `STATS.FOR` | SD-DOS file & internal-file pipeline (`OPEN`, `WRITE`, `REWIND`, `INQUIRE`, `READ(..., END=)`, `SQRT`) |
| `TRIG.FOR` | Pure-Fortran `FSIN`, `FCOS`, `FEXP` mini-library in `REAL*4` (`AMOD`, `NINT`, `REAL**INT`) |
| `BIGFAC.FOR` | 32-bit `INTEGER*4` factorials `1!`–`12!` and sum of cubes 1..50 beyond 16-bit range |

## Diagnostics Format

```text
<FILE>:<LINE>: [<STAGE>] <message>
```

Stages: `[LEX]`, `[SYNTAX]`, `[SEMANTIC]`, `[UNSUPPORTED]`, `[CODEGEN]`, `[IO]`.
