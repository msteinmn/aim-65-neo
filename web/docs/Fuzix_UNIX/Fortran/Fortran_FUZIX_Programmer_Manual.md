# FOR-NEO on FUZIX — Fortran 77 Programmer's Manual

**FOR-NEO** (`/bin/fort`) is a self-hosted **ANSI X3.9-1978 (Fortran 77) subset compiler** running natively under **FUZIX 0.5** on the **AIM-65 NEO** (WDC 65C816S). Built from the same C99 source tree (`src/cmd/fort/`) as the Monitor/SD-DOS compiler (`/BIN/FORT.PGZ`), it compiles fixed-form `.for` programs directly into runnable **FUZIX `0x80A8` native 65C816 executables** with POSIX console/file I/O and **Flash Bank `$25` Math ROM / Teensy 4.1 HW FPU** acceleration.

This manual covers everything specific to developing, compiling, and running Fortran 77 programs on **FUZIX**. For the shared Fortran 77 language specification, complete 34-intrinsic precision tables, and compiler internals, refer to the companion SD-DOS FOR-NEO documentation:

* **[FOR-NEO User Guide](../../SD-DOS/Fortran/Fortran_User_Guide.md)** — Fortran 77 syntax, data types, statements, `FORMAT` edit descriptors, bundled sample programs, and diagnostics.
* **[ANSI X3.9-1978 Compliance Report & Math Reference](../../SD-DOS/Fortran/Fortran_77_Compliance.md)** — Standards feature matrix, numeric type ranges, precision guarantees, and all 34 built-in intrinsics.
* **[FOR-NEO Technical Reference](../../SD-DOS/Fortran/Fortran_Technical_Reference.md)** — Compiler architecture, static table limits (`forneo.h`), calling convention, and SD-DOS `.PGZ` memory layout.

> **Documentation path note:** Adjust the relative link prefix (`../../SD-DOS/Fortran/`) above if your SD-DOS Fortran docs reside in a different folder under `web/docs/`.

---

## Quick Start on FUZIX

On a booted AIM-65 NEO FUZIX system, create a program with `nano` (or `ed`/`vile`), compile it with `fort`, and run it directly:

```sh
$ nano hello.for
```

```fortran
      PROGRAM HELLO
      INTEGER I, SUM
      REAL R
      SUM = 0
      DO 10 I = 1, 10
        SUM = SUM + I
   10 CONTINUE
      R = SQRT(25.0)
      PRINT *, 'SUM 1..10 =', SUM
      PRINT *, 'SQRT(25)  =', R
      END
```

```sh
$ fort hello.for
WROTE hello
$ ./hello
SUM 1..10 = 55
SQRT(25)  = 5.0000
```

When `-o` is omitted on FUZIX, `fort` strips the `.for` extension (`hello.for` -> `hello`) and automatically sets executable permissions (`chmod 0755`), so the compiled binary can be executed immediately. For quick syntax/semantic checks or online help, run `fort -c hello.for` or `man fort`.

---

## Command-Line Usage

```text
fort [-c|--check] [-v|--verbose] [-o <out>] [--target=fuzix|pgz] <input.for> [output]
```

| Option | Behavior on FUZIX (`/bin/fort`) |
|---|---|
| `-c`, `--check` | Parse and type-check only; emit no executable. |
| `-v`, `--verbose` | Print compilation summary (`OK: <file> (N units, M globals)`). |
| `-o <out>` | Write executable to `<out>` (also accepts a positional `[output]` argument). |
| `--target=fuzix` | Emit a FUZIX `0x80A8` native 65C816 executable (**default on FUZIX**). |
| `--target=pgz` | Emit a Monitor/SD-DOS `.PGZ` binary (useful for cross-building SD-DOS executables from FUZIX). |
| `-h`, `--help` | Print usage summary and exit `0`. |

**Default Output Naming:**
* With `--target=fuzix` (default on FUZIX): strips the final extension (`sieve.for` -> `sieve`). If the input filename has no extension, appends `.out` (`prog` -> `prog.out`). Automatically calls `chmod(out, 0755)`.
* With `--target=pgz`: replaces/appends `.PGZ` (`sieve.for` -> `sieve.PGZ`).

**Exit Codes:** `0` on success; `1` on lexical, syntax, semantic, unsupported-construct, codegen, or I/O error; `2` on invalid CLI arguments.

**Note on `--standalone`:** Unlike SD-DOS `FORT.PGZ`, native FUZIX `/bin/fort` omits the `--standalone` software math option because Flash Bank `$25` (`Math_ROM.raw`) is permanently mapped in the AIM-65 NEO FUZIX environment. Compiled binaries always dispatch 32-bit math and transcendentals to Bank `$25`.

---

## Host Cross-Compilation (macOS / Linux -> FUZIX)

The host compiler (`build/fort_host`) supports both targets from the same binary:

```bash
# Build the host cross-compiler from the AIM-65-NEO repository root
make fort-host

# Cross-compile a Fortran 77 program into a FUZIX 0x80A8 executable
./build/fort_host --target=fuzix examples/fortran/SIEVE.FOR -o build/sieve.bin

# Cross-compile for Monitor/SD-DOS (.PGZ remains default on host)
./build/fort_host examples/fortran/SIEVE.FOR build/SIEVE.PGZ
```

Host-compiled (`fort_host --target=fuzix`) and natively compiled (`/bin/fort`) FUZIX executables share the exact same 65C816 backend and produce identical runtime results.

---

## Key Differences: FUZIX vs. Monitor / SD-DOS

The Fortran 77 language subset, 34 intrinsics, `FORMAT` descriptors, and diagnostics (`<FILE>:<LINE>: [<STAGE>] <message>`) are **identical** across both operating systems. The differences are at the OS, memory-map, and I/O layers:

| Feature | Monitor / SD-DOS (`FORT.PGZ`) | FUZIX (`/bin/fort`) |
|---|---|---|
| Compiler executable | `/BIN/FORT.PGZ` (single-bank SD-DOS tool) | `/bin/fort` (`MB81(code+3, bss+1, ram+0)`, ~268 KiB) |
| Default output binary | `.PGZ` loaded at fixed Bank `$02` | FUZIX `0x80A8` loaded at kernel-assigned `u_page:$1000` (entry `$1010`), `chmod 0755` |
| Direct Page (`DPR`) | `$1000` | `$0600` (FUZIX userland ABI) |
| Max compiled code size | 18 KiB (`CG_CODE_MAX = 18432`) | 18 KiB via native `/bin/fort`; 24 KiB via `fort_host --target=fuzix` |
| Static data / BSS space | `$02:8000–$02:FCFF` (~31.2 KiB) | `u_page:$7000–$E5FF` (~29.5 KiB) |
| Console I/O (`PRINT *`, `READ *`) | Monitor UART (`JSL $00FF08` / `$00FF0C`) | POSIX `stdin` (`fd 0`) & `stdout` (`fd 1`) via `BRK #$00` — pipe & redirect friendly |
| Simultaneous open files | 2 units (SD-DOS FAT16) | **8 units** (`u_page:$E600–$E7FF`, FUZIX POSIX filesystem) |
| Filenames | FAT16 8.3 uppercase | Case-sensitive Unix paths (up to 30-char names, subdirectories like `/tmp/out.dat`) |
| Bank `$25` Math ROM | Direct `JSL $2500xx` (`DPR = $1000`) | Preemption-safe bridge (`DP=$0620..$062B` <-> `$00:1020..$00:102B`) + `JSL $2500xx` |
| Teensy 4.1 HW FPU | System Math ROM switch | Controlled per-command or system-wide via `/bin/fpu` (`fpu on`, `fpu run hw ...`) |

---

## POSIX Console, Pipes & Sequential File I/O

Compiled FUZIX Fortran binaries execute POSIX system calls directly via `BRK #$00` without linking `libc.a`, keeping executables compact (typically 1–5 KiB).

### Standard Input, Output & Redirection

`PRINT *`, `WRITE(*, ...)`, `READ *`, and `READ(*, ...)` use POSIX file descriptors `1` (`stdout`) and `0` (`stdin`). Programs integrate cleanly with FUZIX shell pipelines and redirection:

```sh
$ ./stats < /tmp/input.dat > /tmp/report.txt
$ ./sieve | wc -l
```

### Sequential File I/O (Up to 8 Simultaneous Units)

All FOR-NEO sequential file statements work with standard FUZIX paths:

* **`OPEN(UNIT=u, FILE='path', STATUS=...)`** — supports `'OLD'`, `'NEW'`, `'UNKNOWN'`, and `'REPLACE'`, mapped to FUZIX `open()` (`O_RDONLY=0`, `O_WRONLY=1`, `O_RDWR=2`, `O_CREAT=0x0100`, `O_TRUNC=0x0400`).
* **`CLOSE(UNIT=u, STATUS='KEEP'|'DELETE')`** — closes the POSIX descriptor and calls `unlink()` when `STATUS='DELETE'`.
* **`READ(u, ...)` / `WRITE(u, ...)`** — list-directed and formatted sequential records with `IOSTAT=`, `END=`, and `ERR=`.
* **`REWIND u`**, **`BACKSPACE u`**, **`ENDFILE u`** — implemented via FUZIX `_lseek()`.
* **`INQUIRE(FILE=... | UNIT=..., EXIST=, OPENED=, NUMBER=, NAMED=, NAME=)`** — queries the 8-slot unit table and POSIX filesystem.

#### Example: POSIX File Pipeline on FUZIX

```fortran
      PROGRAM FILEIO
      INTEGER I, V, SUM, IOS
      LOGICAL EX
      OPEN(UNIT=10, FILE='/tmp/nums.txt', STATUS='UNKNOWN')
      DO 10 I = 1, 5
        WRITE(10, 100) I * 10
   10 CONTINUE
  100 FORMAT(I5)
      REWIND 10
      SUM = 0
   20 READ(10, 100, IOSTAT=IOS, END=30) V
      SUM = SUM + V
      GOTO 20
   30 CONTINUE
      CLOSE(UNIT=10, STATUS='DELETE')
      INQUIRE(FILE='/tmp/nums.txt', EXIST=EX)
      PRINT *, 'SUM =', SUM, ' STILL EXISTS =', EX
      END
```

```sh
$ fort fileio.for -o /tmp/fileio
WROTE /tmp/fileio
$ /tmp/fileio
SUM = 150  STILL EXISTS = F
```

---

## Math ROM (Bank `$25`) & Teensy 4.1 HW FPU Acceleration

Every FUZIX Fortran program automatically calls Flash Bank `$25` (`Math_ROM.raw`, `$25:0000–$25:0054`) for all 22 32-bit numeric operations:

* **`INTEGER*4`:** `NEG`, `MUL`, `DIVMOD`, `POW`, `CMP`.
* **`REAL*4` (IEEE-754):** `I2F`, `F2I`, `ADD`, `SUB`, `MUL`, `DIV`, `CMP`, `SQRT`, `POW_I`.
* **Transcendentals:** `SIN`, `COS`, `TAN`, `EXP`, `LOG`/`ALOG`, `LOG10`/`ALOG10`, `ATAN`, `ATAN2`.

### Controlling HW vs. SW Floating-Point Mode

On AIM-65 NEO systems equipped with the Teensy 4.1 FPU, switch modes at runtime with `/bin/fpu` — **no recompilation is required**:

```sh
# Inspect Math ROM and Teensy 4.1 FPU status
$ fpu status
Math ROM: Bank $25 present
Teensy FPU: present ($00:A840)
Active mode: SW (65C816 Math ROM)

# Run a single Fortran binary using the Teensy 4.1 HW FPU, then restore prior mode
$ fpu run hw ./bench

# Or toggle system-wide mode (root)
$ fpu on
Math ROM mode set to: HW (Teensy 4.1 FPU)
$ ./bench
$ fpu off
```

If no Teensy 4.1 FPU is attached, Bank `$25` falls back transparently to its hand-tuned 65C816 software routines (`<= 1–2 ULP`).

### Preemption & Multitasking Safety

Bank `$25` calls from compiled Fortran binaries are fully preemption-safe under FUZIX multitasking:
1. Before each `JSL $2500xx`, the runtime helper `rt_mrom_in` copies `DP_A32`/`DP_B32` from the process's Direct Page (`$00:0620–$00:0627`) to the System Math Register Block (`$00:1020–$00:1027`).
2. FUZIX's kernel context switcher (`tricks.s`) saves and restores `$00:1000–$00:105E` per process, and Teensy HW FPU trampolines run atomically under `SEI`/`PLP`.
3. On return, `rt_mrom_out` copies `$00:1020–$00:1023` (`A32`) and `$00:1028–$00:102B` (`R32`) back to `$00:0620..$00:062B` while preserving `A` and processor status flags (`PHP`/`PHA` ... `PLA`/`PLP`) so `CMP32` and `FCMP` branch flags remain intact.

---

## FUZIX Target Binary Layout (`0x80A8`)

Compiled Fortran programs run as standard single-bank FUZIX `0x80A8` executables in a kernel-allocated 64 KiB bank (`u_page`):

| Address Range | Bank | Usage |
|---|---|---|
| `$00:0600–$00:06FF` | `$00` | Direct Page (`DPR = $0600`): 16-bit scratch, `DP_A32/B32/R32` (`$0620–$062B`), I/O channel & `EOF`/`ERR` flags |
| `$00:1000–$00:105F` | `$00` | Per-process saved System Math Register Block (bridged during Bank `$25` `JSL` calls) |
| `u_page:$1000–$100F` | `u_page` | 16-byte FUZIX `0x80A8` executable header (`PROGLOAD = $1000`, `base_page = $10`) |
| `u_page:$1010–$6FFF` | `u_page` | Entry prologue (`REP #$38 ; PHK ; PLB`), dead-code-stripped runtime, and compiled 65C816 code |
| `u_page:$7000–$E5FF` | `u_page` | Static data & BSS (`COMMON`, scalars, arrays, `DATA`; zero-cleared and `DATA`-initialized on startup) |
| `u_page:$E600–$E7FF` | `u_page` | 8-slot FUZIX unit table (8 x 64 B: `unit+1`, POSIX `fd`, flags, NUL-terminated path) |
| `u_page:$EA00–$EBFF` | `u_page` | `CG_FUZIX_LINE_BUF`: formatted/tabbed record line buffer |
| `u_page:$EC00–$ECFF` | `u_page` | `CG_FUZIX_STR_TMP`: character concatenation & numeric formatting scratch |
| `u_page:$ED00–$EDFF` | `u_page` | `CG_FUZIX_PATH_BUF`: NUL-terminated path buffer for POSIX `open`/`unlink` |
| `u_page:$EE00–$EE07` | `u_page` | Syscall scratch (`CG_FUZIX_SEEK_OFF` 32-bit `off_t`, single-byte/fd scratch) |
| `u_page:$F000–$FFFF` | `u_page` | Reserved by FUZIX kernel (`u_data` / common) — never accessed by user Fortran code |
| `$25:0000–$25:3FFF` | `$25` | Shared Flash Math ROM (`Math_ROM.raw`, 22-entry `JSL` jump table) |

### Syscalls Used by the Runtime

| Syscall | Number | Fortran Usage |
|---|---:|---|
| `_exit` | `0` | Normal `END` / `STOP` termination |
| `open` | `1` | `OPEN`, `INQUIRE(FILE=...)` |
| `close` | `2` | `CLOSE`, `INQUIRE(FILE=...)` |
| `unlink` | `6` | `CLOSE(..., STATUS='DELETE')` |
| `read` | `7` | `READ *` (`fd 0`), `READ(u, ...)` |
| `write` | `8` | `PRINT *` / `WRITE(*, ...)` (`fd 1`), `WRITE(u, ...)` |
| `_lseek` | `9` | `REWIND`, `BACKSPACE`, `ENDFILE` (via 32-bit `off_t` pointer at `$EE00`) |

---

## Using `make` with Fortran on FUZIX

Because FUZIX includes `/bin/make`, you can manage Fortran projects with a standard `Makefile`:

```makefile
FORT = /bin/fort

all: sieve gauss

sieve: sieve.for
	$(FORT) sieve.for -o sieve

gauss: gauss.for
	$(FORT) gauss.for -o gauss

clean:
	rm -f sieve gauss
```

---

## Building `/bin/fort` & Running the FUZIX Test Suite

From the `AIM-65-NEO` repository root on macOS/Linux:

```bash
# 1. Build native FUZIX /bin/fort (Calypsi 65C816 MB81 -> fuzix/userland/bin/fort.bin)
.venv/bin/python3 fuzix/tools/build_userland.py --batch fort

# 2. Rebuild FUZIX man pages (man1/fort.1) and SD image (build/fuzix_sd.img)
make -C fuzix PYTHON=.venv/bin/python3 man sd

# 3. Run the FUZIX Fortran test suites (simulator Phases 1–4 + reused SD-DOS fixtures + SW/HW FPU)
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_fort.py tests/test_fuzix_fort_suite.py
```

| Test File | Coverage |
|---|---|
| `tests/test_fuzix_fort.py` | FUZIX `0x80A8` header & codegen, Phase 1 simulator execution, Phase 2 POSIX file I/O (`OPEN`/`WRITE`/`REWIND`/`READ`/`BACKSPACE`/`INQUIRE`/`CLOSE DELETE`), Phase 3 native on-target `/bin/fort` compile & run |
| `tests/test_fuzix_fort_suite.py` | All valid & invalid/unsupported SD-DOS fixtures (`tests/fortran/`), Bank `$25` `JSL` emission check, single-session simulator execution of reused SD-DOS programs cross-checked against `gfortran`, SW Math ROM vs. Teensy 4.1 HW FPU parity, and native `/bin/fort` `sieve.for` parity |

---

## Limits & Practical Tips on FUZIX

* **Single-file compilation:** FOR-NEO compiles one `.for` source file containing a main program and all of its `SUBROUTINE`/`FUNCTION`/`BLOCK DATA` units directly into an executable (no separate `.o` linker step).
* **Native `/bin/fort` compiler budgets:** To fit native `/bin/fort`'s static tables within a single 64 KiB Calypsi `BssBank`, `-DFORT_ON_FUZIX` sets `CG_CODE_MAX = 18432`, `CG_MAX_COMMON_FIXUPS = 256`, and `CG_MAX_N32_FIXUPS = 128` (all other limits in `forneo.h` match the SD-DOS Technical Reference). For programs exceeding 18 KiB of emitted code, cross-compile with `build/fort_host --target=fuzix` (`CG_CODE_MAX = 24576`).
* **Fixed-form column rules:** Keep code in columns 7–72, labels in columns 1–5, continuations in column 6, and comments with `C`/`c`/`*` in column 1. See the [FOR-NEO User Guide](../../SD-DOS/Fortran/Fortran_User_Guide.md) and [Compliance Report](../../SD-DOS/Fortran/Fortran_77_Compliance.md) for the full language reference.
