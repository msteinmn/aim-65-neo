# AIM-65-Neo-Sim (`aim65_neo_sim/`)

`aim65_neo_sim` is a modular Python simulator for **WDC 65C02S and 65C816** processors with **AIM-65** (classic Rockwell) and **AIM-65 NEO** (24-bit banked 65C816 + FUZIX 0.5) hardware abstraction layers. It powers both interactive CLI debugging (`python3 -m aim65_neo_sim`) and the automated pytest suites covering Monitor, SD-DOS, Calypsi C, MicroPython, FOR-NEO Fortran 77, and FUZIX.

---

## Package Layout

| Path | Lines | Responsibility |
|---|---:|---|
| `__init__.py` | 6 | Package metadata and entry exports. |
| `__main__.py` | 654 | Interactive/batch CLI runner, ROM/PGZ/hex loaders, breakpoints, and watchpoints. |
| `memory.py` | 285 | 24-bit `MemoryBus` supporting banked RAM/ROM, MMIO device dispatch, and CPU/IRQ hooks. |
| `tracer.py` | 283 | Instruction disassembly, execution tracing, and formatted console/log output. |
| `listing_parser.py` | 207 | Parses assembler `.lst` files into symbol/address lookup maps for tracing and debugging. |
| `config/` | 637 | Opcode tables and addressing-mode definitions (`opcodes_65c02.py`, `opcodes_65c816.py`, `__init__.py`). |
| `cpu/` | 2,112 | CPU cores: `cpu_65c02.py` (783 L) and `cpu_65c816.py` (1,312 L, emulation `E=1` and native `E=0` modes). |
| `hal/base.py`, `hal/null_device.py` | 81 | Base MMIO device interface and default unmapped-region handler (`$FF` reads). |
| `hal/aim65/` | 784 | Original Rockwell AIM-65 devices: `aim65_display.py` (6520 PIA + 5x DL1416), `riot_6532.py` (`$A480–$A48F`), `via_6522.py`. |
| `hal/neo/` | 1,934 | AIM-65 NEO HAL (`__init__.py` `setup_neo()`): `via_6522.py` (incl. T2), `uart_xr68m752.py` (DUART + `MemoryConsoleAdapter`), `ch9350_kbd.py` (`$00:A080–$00:A0BF`), `sd_card.py` (SPI + host file-backed SD image), `teensy_fpu.py` (`$00:A840–$00:A87F` HW FPU). |
| `testing/harness.py` | 280 | Headless functional test harness (`AIM65TestHarness`) used by pytest suites. |

---

## Key Architecture Notes

* **Dual-CPU & Dual-System HAL:**
  * Classic AIM-65 uses the 65C02 core and `hal/aim65/*` peripherals.
  * AIM-65 NEO uses `cpu_65c816.py` and `setup_neo()` in `hal/neo/__init__.py`, wiring the 24-bit `MemoryBus` to Bank `$20` Flash (Monitor/SD-DOS/Editor), Bank `$25` (`Math_ROM.raw`), Bank `$27` (`Fuzix_ROM.raw`), SD card images, and MMIO devices.
* **Teensy 4.1 HW FPU & OpenBus Fallback:**
  * `TeensyFPUDevice` registers at `FPU_BASE` (`$00:A840–$00:A87F`) for HW FPU tests.
  * Tests verifying hardware-absent behavior register an `OpenBusDevice` over `$00:A840–$00:A87F` so probes cleanly report no FPU and keep SW Math ROM mode.
* **Headless FUZIX Simulator Pattern:**
  * Boot with `MemoryBus(system="neo")`, load ROMs (`aim65_neo.raw`, `Bank20_*.raw`, `Math_ROM.raw`, `Fuzix_ROM.raw`), attach `MemoryConsoleAdapter` via `setup_neo(bus, sd_image=..., console=...)`, drive `via.tick(cycles)` on every `cpu.step()`, and feed UART keys with `console.send_keys(...)`.

---

## Usage & Testing

Run from the repository root using `.venv/bin/python3`:

```bash
# CLI help / inspection
.venv/bin/python3 -m aim65_neo_sim --help

# Run FUZIX Fortran, Math ROM, MicroPython, and core FUZIX simulator tests
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_fort.py tests/test_fuzix_fort_suite.py tests/test_fuzix_math_rom.py

# Run Python VM / machine module simulator tests
.venv/bin/pytest -p no:sugar -v tests/test_python_vm.py tests/test_python_machine_m6.py
```
