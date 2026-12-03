# FORTRAN Test Environment: Host & 65C816 Embedded Testing

This document explains how the AIM-65-NEO FORTRAN (`FOR-NEO` / `FORT`) test
suite works across the host machine and the emulated 65C816 target.

## 1. Architecture Overview

The test pipeline combines two execution layers so that compiler bugs,
runtime-stripping regressions, and 65C816 memory limits are caught early:

1. **Host Layer (`pytest` + `fort_host`)**:
   - `build/fort_host` is compiled from `src/cmd/fort/*.c` with the host
     C99 compiler (`cc`).
   - It runs the exact same lexer, parser, semantic analyzer, and 65C816
     code generator as the native compiler, outputting real 65C816 `.PGZ`
     binaries rapidly on macOS/Linux.
2. **Embedded 65C816 Layer (`AIM65TestHarness` + `py65816` + `FORT.PGZ`)**:
   - `build/cmd/FORT.PGZ` is compiled from the same `src/cmd/fort/*.c`
     sources using the Calypsi 65816 toolchain (`cc65816` / `ln65816`).
   - `AIM65TestHarness` boots the actual AIM-65-NEO Monitor, SD-DOS, and
     16 KB Shared Math (`Math_ROM.raw` at `$250000`) ROMs inside `py65816`,
     attaches a temporary FAT16 virtual SD card
     image, and executes real 65C816 machine code.

## 2. Core Components

- **Host cross-compiler (`build/fort_host`)**: Built via `make fort-host`
  or `make -C src/cmd/fort host`. Consumes `build/calypsi/rom_syms.h`
  (SD-DOS ROM vectors) and `build/calypsi/math_syms.h` (`Math_ROM.raw`
  `$25:xxxx` vectors).
- **Native 65C816 compiler (`build/cmd/FORT.PGZ`)**: Built via `make fort`
  or `make cmd` (`src/cmd/Makefile`) and linked against `libaim65neo.a`
  using `calypsi/linker/aim65-neo.scm` (`codegen65816.c` is compiled at
  `-O0`; all other modules use `-O1`).
- **OS SD image (`build/os_sd.img`)**: Built via `make os-sd`
  (`tools/build_os_sd.py`), packaging `/BIN/FORT.PGZ`, SD-DOS utilities,
  and example `.FOR` programs for both the simulator and hardware.
- **Virtual SD card helpers**: `prepare_clean_sd()`,
  `write_fat16_root_file()`, and `read_fat16_root_file()` build isolated
  FAT16 images inside pytest's `tmp_path`, inject `.FOR` and `.PGZ` files,
  and extract compiled outputs generated inside the emulator.
- **65C816 emulator harness (`AIM65TestHarness`)**: Boots the ROMs from
  `DEFAULT_ROM_DIR`, sends `>` to enter SD-DOS, waits for `SD>`, executes
  `RUN <STEM>` or `RUN FORT <FILE.FOR>`, steps the CPU up to `max_steps`,
  and returns captured serial UART output.

## 3. How Tests Execute End-to-End

### A. Host-Compiled, Target-Executed Tests (`_compile_and_run`)
1. The test writes a focused `.FOR` program into `tmp_path`.
2. `build/fort_host` cross-compiles the `.FOR` source into a 65C816 `.PGZ`.
3. The `.PGZ` is written to a fresh FAT16 SD image.
4. `AIM65TestHarness` boots the AIM-65-NEO ROMs and runs `RUN <STEM>`.
5. Assertions verify UART output, floating-point tolerances, and `.PGZ`
   binary sizes (confirming dead-code stripping of unused runtime blocks).

### B. Native Compiler Parity Tests (`FORT.PGZ` vs. `fort_host`)
1. The same `.FOR` source is compiled on the host with `build/fort_host`.
2. `build/cmd/FORT.PGZ` and the `.FOR` file are copied to a virtual SD card.
3. The 65C816 emulator executes `RUN FORT <FILE.FOR>` natively.
4. The resulting `.PGZ` is read back from the virtual SD image and
   compared byte-for-byte against the host-compiled `.PGZ`.

### C. Host Oracle Cross-Validation (`gfortran`, Optional)
- In `tests/test_fortran_phase1.py`, 4 cross-validation tests compile and
  run reference programs with host `gfortran` and compare results against
  65C816 simulator output.
- These tests skip automatically if `gfortran` is not installed on the host.

## 4. What the Suite Validates

The repository currently runs **301 total tests** across the full regression
suite, including the Fortran compiler and runtime suites:

- **ANSI X3.9-1978 compliance & benchmarks (Phases 1–5, Steps A–C)**:
  Exercises fixed-form parsing, `INTEGER*2`/`INTEGER*4`/`REAL*4`/`LOGICAL`/
  `CHARACTER` types, `DO` loops, `COMMON`/`BLOCK DATA`/`DATA`, `SUBROUTINE`/
  `FUNCTION` calls, formatted & internal file I/O, documentation examples,
  and Step C end-to-end workloads (`F77CMP` compliance suite and `BENCH`
  benchmark) with host + native `FORT.PGZ` parity.
- **Runtime dead-code stripping (`tests/test_fortran_rt_stripping.py`)**:
  Verifies isolated inclusion of `N32_*` 32-bit/FP/transcendental modules
  and base runtime groups (`RT_BASE_CHAR_OPS`, `RT_BASE_FMT_IO`),
  transitive dependencies, and monotonic `.PGZ` size ordering. Because
  every instruction runs on `py65816`, an unpatched `JSR $0000` or missing
  helper immediately fails execution.
- **Transcendentals, math & parity (`tests/test_fortran_transcendentals.py`)**:
  Checks semantic type/arity validation, 65C816 accuracy and edge cases for
  `SIN`, `COS`, `TAN`, `EXP`, `LOG`/`ALOG`, `LOG10`/`ALOG10`, `ATAN`, and
  `ATAN2`, plus byte-identical host vs. native `FORT.PGZ` codegen.
- **Shared Math ROM & ULP accuracy (`tests/test_math_rom_phase3.py`, `phase4_fp.py`, `phase5_trans.py`)**:
  Validates default `JSL $25xxxx` codegen vs. `--standalone` parity, `.PGZ`
  size reduction, `<= 1–2 ULP` IEEE-754 accuracy across 2,500+ edge-case and
  random inputs, and `DPR`/`DBR` ABI preservation.
- **65C816 bank & memory limits**:
  Linking `FORT.PGZ` with Calypsi validates that per-object `zfar` BSS
  fragments stay within 64 KB bank boundaries.

## 5. Build & Test Commands

Build both `fort_host` and native `FORT.PGZ`, and refresh the OS SD image:

```bash
make fort os-sd
