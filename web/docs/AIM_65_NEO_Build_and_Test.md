# AIM-65 NEO Build & Test

## Prerequisites
Note: This project was developed on MacOS.

Run **`make setup-deps`** after cloning. It installs the Python test dependencies
and audits every tool below, printing `[OK]` / `[MISSING]` for each. It fails if a
**required** tool is absent (optional tools only warn).

### Required — Core Build
*Monitor, SD-DOS, Editor, Language ROMs, and the Calypsi C runtime.*

| Tool | Purpose |
|---|---|
| **Calypsi 65816 toolchain** in `PATH`: `as65816`, `ln65816`, `cc65816`, `nlib` | Assemble/link all 65816 code and build `libaim65neo.a` |
| **Python 3.7+** with `pip` | Build scripts, disassembler, ROM patchers, simulator, OS SD image |
| **GNU Make** | Build driver |
| **`shasum`** | ROM parity verification and the `checksum` target (bundled with macOS; on Linux ensure `shasum`/Perl is available) |

### Required — Host Tools, Fortran & Go Toolchains

| Tool | Purpose |
|---|---|
| **Host C compiler** (`cc`, C99-compatible) | Native Fortran compiler (`make fort-host`) and host Go VM (`goz_vm_host`) |
| **Go toolchain** (`go` 1.21+) | Build the `gozc` bytecode compiler (`make go-vm`) and run 3-way Go differential tests |
| **`gfortran`** (GNU Fortran) | Fortran test-suite reference compilation (macOS: `brew install gcc`) |

### Optional — CPLD Synthesis (Verilog)

| Tool | Purpose |
|---|---|
| **Docker Desktop** (`docker` CLI + running daemon) | Required only for `make cpld` |
| Quartus II 13.0sp1 | Runs inside the image `ghcr.io/muratovas/sdk-docker-cpld-max2:13.0`, pulled automatically on first `make cpld` — **no local Quartus/Verilog install needed** |

### Optional — Real Hardware Testing (USB-UART)

| Tool | Purpose |
|---|---|
| **`pyserial`** (`python3 -m pip install pyserial`) | Serial transport for `make test-hw` (`--hw-port`) |

### Installed Automatically

- **Python test dependencies** — `pytest`, `pytest-xdist`, `pytest-sugar` (installed by `make setup-deps`)
- **MicroPython source (`v1.29.0`)** — cloned into `Python/micropython/` and patched by `make setup-deps` / `make python-vm`
- **FUZIX 0.5 upstream source** — sparse-cloned into `fuzix/upstream/fuzix-65816/` at pinned commit `f469e587` and patched from `fuzix/patches/01`–`10` automatically by `make fuzix`

> **Which target needs what:** `make` / `make build-all` need the Core Build + Host
> tools. `make test-full` optionally needs `gfortran`. `make cpld` additionally
> needs Docker.

## Building

| Command | Description |
|---|---|
| `make setup-deps` | Install Python test dependencies and audit all required/optional tools (fails if a required tool is missing) |
| `make` | Full clean (`distclean`) then complete rebuild of everything (Monitor, SD-DOS, Editor, Language ROMs, Math ROM, Calypsi C runtime, commands, Fortran, Go VM, MicroPython, OS SD image, FUZIX 0.5 + Bank `$27` ROM, and 512 KB Flash image) |
| `make build-all` | **Incremental** build of all ROMs, libraries, commands, host tools, OS SD image, FUZIX 0.5, and unified 512 KB Flash image (skips if up-to-date) |
| `make neo` | Build only the Monitor + SD-DOS + Editor + Language ROM `.raw` images |
| `make math-rom` | Build the 16 KB Shared Math ROM (`build/rom/Math_ROM.raw` at `$250000`) and generate `math_syms.h`/`.inc` |
| `make calypsi` | Build only the Calypsi C runtime library (`libaim65neo.a`) and example `.hex` apps |
| `make cmd` | Build Unix-like command `.PGZ` utilities (`MORE`, `HEAD`, `TAIL`, `WC`, `FLASHRAW`, `GREP`, `SED`, `FIND`, `CUT`, `DIFF`, `PATCH`, `FORT`) |
| `make fort` | Build the Fortran compiler as a `.PGZ` target executable (`FORT.PGZ`) |
| `make fort-host` | Build the Fortran compiler as a **native host** binary (`build/fort_host`) |
| `make go-vm` | Build the `gozc` Go bytecode compiler, host VM (`goz_vm_host`), and 65C816 Go VM (`build/cmd/GO.PGZ`) |
| `make python-vm` | Build MicroPython for AIM-65 NEO (`build/cmd/PYTHON.PGZ`) |
| `make os-sd` | Generate the FAT16 OS SD-card image (`build/os_sd.img`, including `/BIN/*.PGZ`, `/FORTRAN/*.FOR`, and `/GO/*.GOZ`) |
| `make fuzix` | Clone/patch upstream FUZIX 0.5 and build kernel, Bank `$27` `Fuzix_ROM.raw`, `libc.a`/`libm.a`, 73 userland binaries (incl. `/bin/python` & `/bin/fpu`, + 3 hard links), and `build/fuzix_sd.img` |
| `make fuzix-python` | Rebuild `libc`/`libm`, FUZIX MicroPython v1.29.0 (`/bin/python`), and `build/fuzix_sd.img` |
| `make fuzix-rom` | Rebuild only the packed 64 KB Bank `$27` FUZIX Flash image (`build/rom/Fuzix_ROM.raw`) |
| `make dual-sd` | Combine `build/os_sd.img` (Partition 1, FAT16, macOS-mountable) and `build/fuzix_sd.img` (Partition 2, FUZIX `$7F`, `hda2`) into `build/dual_sd.img` (`DUAL_ACTIVE=fat\|fuzix`, default `fat`) |
| `make flash-image` | Assemble Banks `$20`–`$25` and `$27` into the unified 512 KB SST39VF040 Flash image (`build/rom/aim65_neo_flash_512k.bin`; Bank `$26` erased `0xFF`) |
| `make parity` | Run byte-exact parity verification of disassembled Language ROMs against originals |
| `make checksum` | Print SHA-256 checksums of all generated `.raw` ROM images and `aim65_neo_flash_512k.bin` |
| `make cpld` | Synthesize & verify the CPLD design (Altera MAX II EPM570T100C5 via Docker Quartus) |
| `make cpld-clean` | Remove build/cpld/ synthesis artifacts |
| `make clean` | Remove `build/` artifacts, sub-builds, and fetched `fuzix/upstream/` + `Python/micropython/` trees |
| `make distclean` | Remove `build/` **and** generated `languages/src/` files |

### Build Pipeline

The default `make` target performs a full clean rebuild:

```
make distclean   →  remove all build artifacts and generated sources
make build-all   →  incremental rebuild:
  check-tools    →  verify Calypsi toolchain is in PATH
  dirs           →  create build directories
  parity         →  STAGE 1: disassemble original Language ROMs, reassemble,
                     and verify byte-exact SHA-256 parity against originals
  neo            →  STAGE 2: assemble Monitor, SD-DOS, Editor, and Language
                     sources; link via linker/neo_system.scm into .raw images
  math-rom       →  build 16 KB Shared Math ROM (Math_ROM.raw) + math_syms.h/.inc
  calypsi        →  build Calypsi C runtime library and example apps
  cmd            →  build Unix-like command .PGZ utilities
  fort-host      →  build native Fortran compiler host binary
  python-vm      →  build MicroPython (/BIN/PYTHON.PGZ)
  os-sd          →  generate FAT16 OS SD-card image (build/os_sd.img)
  go-vm          →  build gozc compiler, host Go VM, and /BIN/GO.PGZ
  fuzix          →  build FUZIX 0.5 kernel, Fuzix_ROM.raw (Bank $27), libc/libm, 73 binaries (incl. /bin/python) & build/fuzix_sd.img
  flash-image    →  assemble unified 512 KB SST39VF040 Flash image (build/rom/aim65_neo_flash_512k.bin)
  checksum       →  print SHA-256 of all .raw ROM images + aim65_neo_flash_512k.bin
  teensy-fpu-host → build & verify Teensy 4.1 hardware FPU host simulation
```

### Language ROM Parity Verification

Before final assembly, the build disassembles each original Language ROM binary,
reassembles it, and compares SHA-256 hashes to guarantee byte-exact parity:

| Language | Original Size | Verify Target |
|---|---|---|
| BASIC | 8 KB (`$B000–$CFFF`) | `build/parity/basic_8k.raw` |
| Assembler | 4 KB (`$D000–$DFFF`) | `build/parity/assembler_4k.raw` |
| Forth | 8 KB (`$B000–$CFFF`) | `build/parity/forth_8k.raw` |
| PL/65 | 8 KB (`$B000–$CFFF`) | `build/parity/pl65_8k.raw` |
| Pascal 16K (P2–P5) | 16 KB (`$4000–$7FFF`) | `build/parity/pascal_16k.raw` |
| Pascal P6 | 4 KB (`$B000–$BFFF`) | `build/parity/pascal_p6_4k.raw` |

### Build Output Directories

| Directory | Contents |
|---|---|
| `build/rom/` | Final `.raw` ROM images (including `Math_ROM.raw` and `Fuzix_ROM.raw`), `aim65_neo_flash_512k.bin`, and `aim65_neo.txt` listing |
| `build/obj/` | Assembled `.o` object files and `.lst` listings |
| `build/lang_orig/` | Concatenated/converted original Language ROM binaries |
| `build/parity/` | Parity-verification reassembled `.raw` images |
| `build/calypsi/` | Calypsi C runtime library, example `.hex` apps, `rom_syms.h`/`.inc` |
| `build/calypsi/pgz/` | Example `.PGZ` executables (from `calypsi/examples/`) |
| `build/cmd/` | Unix-like command `.PGZ` executables, `FORT.PGZ`, `GO.PGZ`, and `PYTHON.PGZ` |
| `go_neo/build/phase2/` | `gozc` Go bytecode compiler and `goz_vm_host` host reference VM |
| `build/build_math_rom` | Host builder merging `cg_num32.c` + hand-tuned 65C816 assembly into `Math_ROM.raw` |
| `build/fort_host` | Native (host) Fortran compiler binary |
| `build/os_sd.img` | Pre-built FAT16 SD-DOS SD-card image |
| `build/fuzix_sd.img` | Pre-built bootable FUZIX 0.5 SD-card image (MBR partition 1 type `$7F`, 16 MiB fs, 73 binaries incl. `/bin/python` + 3 hard links) |
| `build/dual_sd.img` | Pre-built dual-boot SD-card image (Partition 1: FAT16 SD-DOS, Partition 2: FUZIX 0.5 `hda2` with `/bin/python`; default for `./run_sim.sh`) |
| `build/cpld/` | CPLD synthesis artifacts |

## Running Tests

The project has **550+ tests** total across Monitor, SD-DOS, Editor, Language ROMs, Calypsi C, Shared Math ROM, Teensy 4.1 hardware FPU (including host bus/FPU & simulator tests), RP2040 CPLD programmer & display driver tests, Fortran (`FOR-NEO`), Go (`GO.PGZ`), MicroPython (`PYTHON.PGZ` and FUZIX `/bin/python`), and FUZIX 0.5 (kernel/boot, 73-binary userland, Bank `$25` Math ROM, Flash Bank `$27` autonomous cold boot, and dual-boot SD).

| Command | Description |
|---|---|
| `make test` | Fast suite (`-m "not slow"`, skips the stress/4GB/8GB tests) |
| `make test-full` | Full 550+-test regression suite (including slow stress tests and full FUZIX suites) |
| `make test-calypsi` | Calypsi C-runtime end-to-end tests (`tests/test_calypsi_c_runtime.py`) |
| `make test-sddos` | Fast SD-DOS tests (`tests/test_sd_dos_*.py`, excluding `slow`) |
| `make test-go-vm` | 3-way differential Go VM suite (`go run` vs. `goz_vm_host` vs. 65C816 simulator) |
| `make test-python-vm` | MicroPython VM, MathROM float, and `machine`/`time` M0 suites (`tests/test_python*.py`) |
| `make test-fuzix` | Full FUZIX 0.5 suites (`tests/test_fuzix*.py`): boot, userland, Flash Bank `$27` / dual-boot SD, hardening, Milestone 2/3, Bank `$25` Math ROM, and MicroPython v1.29.0 (`test_fuzix_micropython.py`) |
| `python3 go_neo/bench_neo.py` | 65C816 simulator benchmark suite for `/BIN/GO.PGZ` |
| `python3 -m pytest tests/test_math_rom_*.py` | Shared Math ROM ABI, IEEE-754 ULP accuracy, Calypsi C, and Fortran integration suites |
| `python3 tests/bench_math_rom.py --compare` | Deterministic A/B instruction-count benchmark (`cg_num32.c` baseline vs. hand-tuned 65C816 assembly) |

This test <code>test_editor_load_105kb_monitor_and_assemble_to_sd</code> assembles the entire original AIM-65 monitor using the original 2-pass Assembler. It takes 10 to 15 minutes, so don't panic.

### Filtering & Targeted Runs

Pass `K=` (pytest `-k` substring/boolean expression), `M=` (pytest `-m` marker
expression), or `PYTEST_ARGS=` to any test target:

```bash
# Run a single test by name
make test K="test_calypsi_directory_apis"

# Run tests matching multiple keywords
make test K="mkdir or rmdir"

# Run only the slow stress tests
make test-full M="slow"

# Re-run only tests that failed on the previous run
python3 -m pytest --lf

# Disable parallel execution when debugging verbose output
make test K="test_calypsi_directory_apis" PYTEST_ARGS="-n 0 -s"
```

### Parallel Execution

When `pytest-xdist` is installed (handled automatically by `make setup-deps`),
`make test*` automatically passes `-n auto` to run emulator tests across all CPU
cores.

### Running Tests on Real Hardware (USB-UART)

You can run hardware-safe pytest suites directly against a physical AIM-65 NEO over USB-UART without affecting simulator tests. When `--hw-port` is passed, `tests/conftest.py` swaps the simulator fixture for `SerialAIM65Harness` (`tests/hw_harness.py`), which drives the board over `pyserial` and cleanly skips any test that calls simulator-only memory poking (`write_mem`/`read_mem`).

#### 1. Setup
1. **Flash the SD card:** Write `build/os_sd.img` to a physical FAT16 SD card (so `/BIN/*.PGZ`, `/GO/*.GOZ`, and `/FORTRAN/*.FOR` are present) and insert it into the AIM-65 NEO.
2. **Install `pyserial`:**
```bash
python3 -m pip install pyserial
```
3. **Connect USB-UART & locate the port:** Connect UART A to your Mac, power on the board to the Monitor `<` prompt, ensure no terminal emulator (`screen`, `minicom`) holds the port, and find the device path:
```bash
ls /dev/cu.usb*
```

#### 2. Running `make test-hw`
```bash
# Run the default hardware-safe suite (always runs sequentially with -n 0)
make test-hw HW_PORT=/dev/cu.usbserial-XXXX

# Filter to specific tests
make test-hw HW_PORT=/dev/cu.usbserial-XXXX K="os_commands or grep"

# Override baud rate, TX character pacing, or test files
make test-hw HW_PORT=/dev/cu.usbserial-XXXX HW_BAUD=115200 HW_CHAR_DELAY=0.002 \
    HW_TEST_FILES="tests/test_boot_and_regs.py tests/test_languages.py"
```

#### 3. Supported vs. Simulator-Only Tests
| Category | Real HW Support | Examples / Notes |
|---|---|---|
| **Monitor, Disassembler & Editor** | **Yes** | `test_boot_and_regs.py`, `test_disassembler_816.py`, `test_editor.py` |
| **SD-DOS & `/BIN` Utilities** | **Yes** | `test_os_commands.py`, `test_sd_dos_path_and_tab.py`, `test_sd_dos_wildcards.py`, `test_sddos_run_pgz.py` |
| **Languages & Runtimes** | **Yes** | `test_languages.py`, `test_python_vm.py`, `test_rtc.py` |
| **Low-Level Bus / Flash / Memory-Poke** | **Skipped** | `test_sd_dos_low_level.py`, `test_sst39vf040_protocol.py`, `test_flashraw.py`, `test_teensy_fpu_device.py`, and tests using `aim65.write_mem()` |

## Running the Simulator

```bash
./run_sim.sh [OPTIONS]
```

The script automatically:
1. Locates the Python simulator package under `aim65_neo_sim/`
2. Builds Monitor, SD-DOS, Editor, Language ROMs, FUZIX, and `build/dual_sd.img` if missing
3. Loads all ROM images at their Flash addresses and starts the emulator with
   `--system neo` and `--sd-image build/dual_sd.img` (pass `--sd-image build/os_sd.img` or `build/fuzix_sd.img` to override)

Any extra arguments are forwarded to the simulator (e.g., `--debug`, `--trace`).

To cold-boot **FUZIX 0.5** autonomously from Flash Bank `$27` (`Fuzix_ROM.raw`) through the hardware reset vector (`$FFFC`), pass the FUZIX SD image:

    ./run_sim.sh --sd-image build/fuzix_sd.img -q

To test a **dual-boot SD card** (Partition 1 = FAT16 SD-DOS, Partition 2 = FUZIX `hda2`), build and boot `build/dual_sd.img`:

    make dual-sd                                # default: FAT16 active (boot Monitor; run SD> FUZIX for hda2)
    make dual-sd DUAL_ACTIVE=fuzix              # FUZIX active (cold-boot hda2; hold ESC for Monitor)
    ./run_sim.sh -q                             # mounts build/dual_sd.img by default

At reset, Bank `$20` firmware (`FUZIX_AUTO_BOOT_ENTRY`) checks Bank `$27` (`"FZ81"` magic + CRC16-CCITT) and inspects the SD card MBR: no SD card, a FAT16 card, a dual-partition card with FAT16 active (`$80`), a corrupt Bank `$27` CRC, or holding any key (e.g., `ESC`) enters the AIM-65 Monitor `<` prompt; a FUZIX-only card or a dual-partition card with FUZIX active (`$80`) unpacks Bank `$27` into Bank `$00` SRAM via `MVN` and boots straight into `/init` -> `/bin/sh` (`# `).

### Memory Map

```
2 MB SRAM    ($000000–$1FFFFF)
512 KB Flash ($200000–$27FFFF)

Flash Bank $20 ($200000–$20FFFF): SD-DOS ($200000), Editor ($205000), Mnemonic ($20A000), LineEditor ($20B000),
                                  Monitor API ($208000), Disassembler ($209000),
                                  Monitor ($20E000, overlaid at $00E000 on reset)
Flash Bank $21 ($21B000–$21DFFF): BASIC (8 KB) + Assembler (4 KB)
Flash Bank $22 ($22B000–$22DFFF): Forth (8 KB) + Mathpack (4 KB)
Flash Bank $23 ($23B000–$23CFFF): PL/65 (8 KB)
Flash Bank $24 ($244000–$24BFFF): Pascal 16K P2–P5 (16 KB) + Pascal P6 (4 KB)
Flash Bank $25 ($250000–$253FFF): Shared Math ROM (16 KB: int32, IEEE-754 FP & transcendentals)
Flash Bank $26 ($260000–$26FFFF): Reserved / Erased (0xFF) for user & FLASHRAW
Flash Bank $27 ($270000–$27FFFF): FUZIX 0.5 Kernel ROM (64 KB packed image, "FZ81" header + MVN segment table)
```

ROM images loaded by `run_sim.sh`:

| File | Load Address | Description |
|---|---|---|
| `aim65_neo.raw` | `$200000` | SD-DOS ROM |
| `Bank20_Editor.raw` | `$205000` | Editor ROM |
| `Bank20_MonitorAPI.raw` | `$208000` | Monitor API (if present) |
| `Bank20_Disasm.raw` | `$209000` | Disassembler (if present) |
| `Bank20_Mnemonic.raw` | `$20A000` | Mnemonic Entry |
| `Bank20_LineEditor.raw` | `$20B000` | Line Editor |
| `Bank20_Monitor.raw` | `$20E000` | Monitor ROM |
| `Basic_ROM.raw` | `$21B000` | BASIC (8 KB) |
| `Assembler_ROM.raw` | `$21D000` | Assembler (4 KB) |
| `Forth_ROM.raw` | `$22B000` | Forth (8 KB) |
| `Mathpack_ROM.raw` | `$22D000` | Mathpack (4 KB) |
| `PL65_ROM.raw` | `$23B000` | PL/65 (8 KB) |
| `Pascal16K_ROM.raw` | `$244000` | Pascal P2–P5 (16 KB) |
| `PascalP6_ROM.raw` | `$24B000` | Pascal P6 (4 KB) |
| `Math_ROM.raw` | `$250000` | Shared Math ROM (16 KB) |
| `Fuzix_ROM.raw` | `$270000` | FUZIX 0.5 Packed Kernel ROM (64 KB) |

## AIM-65 NEO Calypsi C Examples (`.PGZ` Executables)

This directory contains C example programs targeting SD-DOS on the AIM-65 NEO
using the Calypsi 65816 toolchain
(`--code-model=large --data-model=large --hosted --cstartup=aim65neo`).

| Source File | Output `.PGZ` (FAT16 8.3) | SD-DOS Command | Description |
|---|---|---|---|
| `calypsi/examples/hello_sddos.c` | `HELLO.PGZ` | `RUN HELLO` | Console `printf`, 64 KB heap `malloc`/`free`, and `stdio` file write/read (`CTEST.TXT`) |
| `calypsi/examples/args_sddos.c` | `ARGS.PGZ` | `RUN ARGS ...` | Command-line `argc`/`argv` passing from SD-DOS |
| `calypsi/examples/copy_sddos.c` | `COPY.PGZ` | `RUN COPY <src> <dst>` | File copy using `argc`/`argv` and `stdio` |
| `calypsi/examples/ls_sddos.c` | `LS.PGZ` | `RUN LS [path]` | Directory enumeration via `sd_opendir`/`sd_readdir` |
| `calypsi/tests/test_rtc_sddos.c` | `TESTRTC.PGZ` | `RUN TESTRTC` | DS3231M hardware RTC read/write and standard C `time()` verification |
| `calypsi/tests/test_paths_sddos.c` | `PATHS.PGZ` | `RUN PATHS` | SD-DOS relative/absolute path resolution and file operations |
| `calypsi/tests/test_dirs_sddos.c` | `DIRS.PGZ` | `RUN DIRS` | Directory creation (`sd_mkdir`), navigation (`sd_chdir`/`sd_getcwd`), and removal (`sd_rmdir`) |
| `calypsi/tests/test_irq_sddos.c` | `TESTIRQ.PGZ` | `RUN TESTIRQ` | `IRQV4_FAR` 24-bit C interrupt handler with VIA Timer 1 |
| `calypsi/tests/test_append_sddos.c` | `APPEND.PGZ` | `RUN APPEND` | `fopen(..., "a")`, `sd_open_append()`, and `sd_get_out_pos()` verification |

### Building the `.PGZ` Executables

Ensure `cc65816`, `as65816`, `ln65816`, and `nlib` from the Calypsi toolchain
are in your `PATH`.

Build the ROM symbol header and `libaim65neo.a` runtime library (from the
repository root):
```bash
make
```

Build all `.PGZ` executables from `calypsi/examples/` and `calypsi/tests/`:
```bash
make -C calypsi pgz
```

Built `.PGZ` binaries and `.lst` linker maps are written to `build/calypsi/pgz/`:

- Examples: `HELLO.PGZ`, `ARGS.PGZ`, `COPY.PGZ`, `LS.PGZ`
- Tests: `TESTRTC.PGZ`, `PATHS.PGZ`, `DIRS.PGZ`, `TESTIRQ.PGZ`, `APPEND.PGZ`

To output `.PGZ` files to a custom folder, override `OUT_DIR`:
```bash
make -C calypsi/examples OUT_DIR=/tmp/pgz
```

### FAT16 8.3 Filename Note

Keep `.PGZ` filenames to 1–8 uppercase characters plus `.PGZ`. Longer names
copied from macOS create VFAT short aliases (e.g., `HELLO_~1.PGZ`) in SD-DOS
`DIR` listings.

## Unix-like Command Utilities (`.PGZ`)

Built via `make cmd` into `build/cmd/`:

| Command | Description |
|---|---|
| `MORE.PGZ` | Paginated file viewer |
| `HEAD.PGZ` | Print first lines of a file |
| `TAIL.PGZ` | Print last lines of a file |
| `WC.PGZ` | Word/line/character count |
| `FLASHRAW.PGZ` | Raw Flash memory access utility |
| `GREP.PGZ` | Pattern search in files |
| `SED.PGZ` | Stream editor |
| `FIND.PGZ` | File search |
| `CUT.PGZ` | Field/column extraction |
| `DIFF.PGZ` | File comparison |
| `PATCH.PGZ` | Apply patch files |
| `FORT.PGZ` | Fortran compiler (see below) |

## Fortran Compiler (FORT)

The Fortran compiler is built in two forms:

### Target `.PGZ` (runs on AIM-65 NEO)

```bash
make fort          # builds build/cmd/FORT.PGZ
```

The target build compiles `fort/codegen65816.c` with `-O0` (to avoid optimizer
issues in the 65816 code generator) while all other Fortran sources use `-O1`.

### Native Host Binary (for cross-compilation)

```bash
make fort-host     # builds build/fort_host
```

The host build auto-generates `build/calypsi/rom_syms.h` from the SD-DOS ROM
symbol table (`AIM-65-SD-DOS.lst` + `aim65_neo.txt` map + `SD-DOS-Variables.h`)
so the compiler can emit calls to SD-DOS routines at their actual linked
addresses.

### Shared Math ROM Linking (`Math_ROM.raw`)

By default, `FORT.PGZ` and `fort_host` emit 4-byte `JSL $25xxxx` calls into the
16 KB Flash-resident `Math_ROM.raw` (`$250000`), keeping compiled `.PGZ`
executables compact and sharing hand-tuned 65C816 assembly routines for IEEE-754
arithmetic, `SQRT`, and transcendentals (`SIN`, `COS`, `TAN`, `EXP`, `LOG`,
`LOG10`, `ATAN`, `ATAN2`). Pass `--standalone` (`FORT --standalone MYPROG.F`) to
embed self-contained runtime routines directly into the `.PGZ` binary.

### Fortran Source Files

`main.c`, `lexer.c`, `symtab.c`, `parser.c`, `sema.c`, `codegen65816.c`,
`cg_num32.c`, `pgz_writer.c` — all under `src/cmd/fort/`.

## Go Compiler & 65C816 Virtual Machine (`gozc` / `GO.PGZ`)

AIM-65 NEO supports running Go programs compiled on macOS into `.GOZ` bytecode
and executed natively on the 65C816 by `/BIN/GO.PGZ` (42.5 KB, with Bank `$01`
streaming loader, Bank `$08` BiBOP GC heap, assembly hot-path dispatch, and lazy
8.2 ms VIA Timer 1 goroutine preemption).

```bash
make go-vm                                         # builds gozc, goz_vm_host, and build/cmd/GO.PGZ
./go_neo/build/phase2/gozc -o HELLO.GOZ hello.go   # compile .go -> .GOZ bytecode
./go_neo/build/phase2/goz_vm_host HELLO.GOZ        # optional host verification
```

`make os-sd` automatically stages `/BIN/GO.PGZ` and 13 compiled example programs
into `/GO/*.GOZ` on `build/os_sd.img`. See [Go User Guide](Go/Go-User-Guide.md)
and [Go Technical Specification](Go/Go-Specification.md) for full details.

## Mounting the SD-Card Image on macOS (Finder)

You can mount either a virtual FAT16 SD image (`sdcard.img`) or a physical SD
card on macOS so it appears directly in Finder under Locations.

### Virtual SD Image (`sdcard.img`)

> **Important:** Stop the AIM-65 NEO simulator before mounting `sdcard.img` on
> macOS. Mounting the same FAT16 image read-write in both macOS and the
> simulator simultaneously will corrupt the filesystem.

Attach and mount the image from Terminal (or double-click `sdcard.img` in
Finder):
```bash
hdiutil attach sdcard.img
```

macOS prints the device node and mount point (for example, `/Volumes/NO NAME`
or `/Volumes/AIM65NEO`), and the volume appears in the Finder sidebar under
Locations.

Open the mounted SD card directly in a Finder window:
```bash
open "/Volumes/NO NAME"
```
(Replace `NO NAME` with the mounted volume name shown by `hdiutil attach`.)

Copy `.PGZ` executables via Finder drag-and-drop or Terminal:
```bash
cp build/calypsi/pgz/*.PGZ "/Volumes/NO NAME/"
cp build/cmd/*.PGZ "/Volumes/NO NAME/"
```

Clean macOS hidden `._*` metadata files and eject safely:

> macOS automatically creates hidden AppleDouble (`._HELLO.PGZ`) and Spotlight
> files on FAT16 volumes. Strip them and unmount cleanly before starting the
> simulator:

```bash
dot_clean -m "/Volumes/NO NAME"
hdiutil detach "/Volumes/NO NAME"
```
(Alternatively, click the Eject icon next to the volume in Finder after running
`dot_clean`.)

### Physical SD Card (for Hardware)

Insert the FAT16-formatted SD card into your Mac's SD card reader; it mounts
automatically in Finder under Locations (`/Volumes/<CARD_NAME>`).

Drag and drop `.PGZ` files from `build/calypsi/pgz/` and `build/cmd/` onto the
card in Finder.

Run `dot_clean -m "/Volumes/<CARD_NAME>"` (optional, keeps `DIR` clean) and
click Eject in Finder before removing the card.

### Physical Flash & FUZIX SD Card (for Hardware)

- **SST39VF040 512 KB Flash:** Burn `build/rom/aim65_neo_flash_512k.bin` (built by `make flash-image`) using a Flash programmer or Teensy, or update individual banks (such as `$27:0000` for `Fuzix_ROM.raw`) in-system with `FLASHRAW.PGZ`.
- **FUZIX-Only SD Card:** Write `build/fuzix_sd.img` as a raw disk image to a dedicated SD card (`diskutil unmountDisk /dev/diskN && sudo dd if=build/fuzix_sd.img of=/dev/rdiskN bs=1m`). Inserting this card at power-on boots FUZIX 0.5 (`hda1`) automatically; hold `ESC` during reset to enter the Monitor instead.
- **Dual-Boot SD Card (macOS-Mountable):** Build `build/dual_sd.img` (`make dual-sd` or `make dual-sd DUAL_ACTIVE=fuzix`) and write it with `dd` (`diskutil unmountDisk /dev/diskN && sudo dd if=build/dual_sd.img of=/dev/rdiskN bs=1m`). Partition 1 (FAT16, type `$06`) mounts natively in macOS Finder (and via `hdiutil attach build/dual_sd.img`) while macOS silently ignores Partition 2 (FUZIX `$7F`, `hda2`). Reformatting FAT16 from the board via `SD> INIT` or Monitor `8` caps Partition 1 below Partition 2 and preserves Partitions 2–4 intact.

## Running in SD-DOS

From the AIM-65 NEO Monitor (`<`), enter SD-DOS with `>` and use `RUN`
(the `.PGZ` extension is optional):

```
<>>
SD> DIR
SD> RUN HELLO
AIM-65 NEO Calypsi C Runtime Ready!
...
SD> RUN FORT MYPROG.F
...
SD> GO /GO/FIB.GOZ
...
SD>
```

## CPLD Synthesis

The CPLD design targets the **Altera MAX II EPM570T100C5** and is synthesized via
Docker Quartus II 13.0sp1 (no local Quartus install required — see Prerequisites).

- **Sources:** `hdl/cpld/AIM65_CPLD.v`, `AIM65_CPLD.qsf`, `AIM65_CPLD.sdc`
- **Flow:** `quartus_map` → `quartus_fit` → `quartus_asm` → `quartus_sta`
- **Output:** `build/cpld/AIM65_CPLD.pof` (plus `.fit.rpt` and per-stage logs)

```bash
make cpld           # run synthesis & verification
make cpld-clean     # remove build/cpld/ artifacts
```
