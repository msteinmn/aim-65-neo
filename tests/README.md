# AIM-65 NEO Automated Test Suite (`tests/`)

`tests/` contains the `pytest`-based regression, differential, and hardware-in-the-loop verification suites for the **AIM-65 NEO**. Most suites execute compiled 65C816 ROMs, `.PGZ` binaries, and FUZIX 0.5 images end-to-end on the cycle-stepped **`aim65_neo_sim`** simulator, with hardware-safe subsets also runnable directly against a physical board over USB-UART (`--hw-port`).

---

## Test Groups

Rather than a single monolithic script, tests are grouped by subsystem so you can run fast, targeted checks during development:

| Test Group | Pattern / Scope | What It Verifies |
|---|---|---|
| **Monitor, CPU & Flash** | `test_boot_and_regs`, `test_execution`, `test_debug_and_banks`, `test_disassembler_816`, `test_flashraw`, `test_sst39vf040_protocol`, `test_rtc`, `test_uart_xfer` | Cold boot, Native/Emulation mode switching, 24-bit bank addressing, 65C816 `I`/`K` assembler & disassembler, soft breakpoints, single-step tracing, SST39VF040 Flash SDP protocol, DS3231M RTC, and CRC16 UART file transfer. |
| **Editor & Legacy Language ROMs** | `test_editor`, `test_languages`, `test_language_audit` | Multi-bank 65C816 full-screen Editor (including 105 KB Monitor assembly stress test), legacy line editor, and original Rockwell BASIC, 6502 Assembler, Forth + Mathpack, PL/65, and Instant Pascal ROMs. |
| **SD-DOS & OS Utilities** | `test_sd_dos_*`, `test_sddos_run_pgz`, `test_os_commands` | Low-level SPI/SDHC/SDSC protocol, FAT16 cluster chains, subdirectories, wildcards, TAB completion, VIA `CA1` hot-swap, `.PGZ` loader + `/BIN` fallback, and all SD-DOS Unix-like utilities (`MORE`, `HEAD`, `TAIL`, `WC`, `GREP`, `SED`, `FIND`, `CUT`, `DIFF`, `PATCH`). |
| **Calypsi C Runtime** | `test_calypsi_*` | Hosted `libaim65neo.a` C runtime, `stdio`/directory/append APIs, and 24-bit `IRQV4_FAR` C interrupt handlers. |
| **Shared Math ROM & Teensy FPU** | `test_math_rom_*`, `test_teensy_*`, `test_fpu_e2e` | Bank `$25` `Math_ROM.raw` `JSL` jump table, `<= 1–2 ULP` IEEE-754 accuracy across 2,500+ edge/random inputs, SW vs. Teensy 4.1 HW FPU parity, `TeensyFPUDevice` MMIO, and Teensy C++ firmware host checks. |
| **FOR-NEO Fortran 77** | `test_fortran_*` + `tests/fortran/` | ANSI X3.9-1978 lexer/parser/semantic diagnostics (`valid/`, `invalid_syntax/`, `invalid_sema/`, `unsupported/`), `.PGZ` codegen, `COMMON`/`DATA`/`CHARACTER`/`FORMAT`, SD-DOS & internal file I/O, dead-code stripping, transcendentals, and host vs. native `FORT.PGZ` byte-identical parity. |
| **Go-NEO VM** | `test_go_vm` | 3-way differential testing (`go run` vs. `goz_vm_host` vs. 65C816 `/BIN/GO.PGZ`) covering arithmetic, `float32`, slices, strings, goroutines/channels, preemption, maps, closures, interfaces, `defer`/`panic`/`recover`, and `"os"` file I/O. |
| **MicroPython & Machine HAL** | `test_python_*` | MicroPython v1.29.0 VM & upstream subset, `machine` milestones M0–M6 (`mem8/16/32`, `RTC`, `Pin`, `Signal`, `Pin.irq()`, `Timer`, `SoftSPI`, `I2C`, `neo` module), hardware labs, and `boot.py`/`main.py` auto-exec. |
| **FUZIX 0.5** | `test_fuzix_*` | Kernel boot, syscalls, Bank `$27` XIP Flash auto-boot, dual-boot & MBR/EBR partitions, multi-bank `MB81` executables, NEO-MUX v1 & `/dev/tty5`, `/dev/sock0..3` networking, Bank `$25` Math ROM preemption, multi-user login/`su`/`sudo`, `fsh`, `man`, `nano`, `as`/`ld`, `ubasic`, `/bin/python`, and `/bin/fort`. |
| **Hardware Peripherals** | `test_ch9350_keyboard`, `test_rp2040_display` | CH9350L USB HID keyboard UART framing/decoding and RP2040 80×24 VT100 I2C display driver. |

---

## Shared Harness, Fixtures & Helpers

| File / Directory | Role |
|---|---|
| `conftest.py` | Shared pytest fixtures: `aim65` (isolated per-test `AIM65TestHarness` with `tmp_path` SD copy), `sd_sandbox`, `sd_integrity_guard`, and `--hw-port` switching to real hardware. |
| `hw_harness.py` | `SerialAIM65Harness` driving a physical AIM-65 NEO over USB-UART (`pyserial`), cleanly skipping simulator-only memory-poke tests. |
| `sd_dos_sandbox.py` | `DriverSandbox` for invoking individual Bank `$20` SD-DOS assembly routines directly with resolved `.lst`/`.txt` symbols. |
| `sd_integrity.py` | FAT16 filesystem validator checking FAT1/FAT2 consistency, cluster chains, and directory integrity before/after write tests. |
| `fortran_sd_helpers.py` | Shared SD-staging and native `FORT.PGZ` execution helpers for Fortran tests. |
| `bench_math_rom.py` | Deterministic 65C816 instruction-count benchmark comparing baseline (`--no-opt`), Phase 5 assembly SW, and Teensy 4.1 HW FPU (`--compare`, `--compare-fpu`). |
| `fortran/` | Reusable `.for` compliance fixtures (`valid/`, `invalid_syntax/`, `invalid_sema/`, `unsupported/`) shared by both SD-DOS and FUZIX Fortran suites. |

---

## Running Tests

Run from the **AIM-65-NEO repository root** (parallel execution via `pytest-xdist` is enabled automatically by `make` targets):

```bash
# Fast regression suite (skips @pytest.mark.slow 4GB/8GB SD format stress tests)
make test

# Full regression suite (including slow stress tests and all FUZIX suites)
make test-full

# Targeted subsystem make targets
make test-sddos
make test-calypsi
make test-go-vm
make test-python-vm
make test-fuzix

# Filter by keyword (-k) or marker (-m)
make test K="mkdir or rmdir"
make test-full M="slow"

# Run directly with pytest (single group or file, no parallel for verbose debugging)
.venv/bin/pytest -p no:sugar -v tests/test_math_rom_*.py
.venv/bin/pytest -p no:sugar -v -n 0 -s tests/test_fuzix_fort.py

# Run hardware-safe suites against a physical AIM-65 NEO over USB-UART
make test-hw HW_PORT=/dev/cu.usbserial-XXXX

# Run Math ROM instruction-count benchmarks
.venv/bin/python3 tests/bench_math_rom.py --compare-fpu
```