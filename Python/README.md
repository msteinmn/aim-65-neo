# MicroPython on AIM-65 NEO (`Python/`)

This directory hosts the **MicroPython v1.29.0** ports for the **AIM-65 NEO** (WDC W65C816S, native 16-bit mode), targeting both **SD-DOS (`PYTHON.PGZ`)** and **FUZIX 0.5 (`/bin/python`)** from a single upstream MicroPython checkout (`Python/micropython/`, MIT License, Copyright © 2013–2026 Damien P. George).

---

## Dual-OS Port Overview

| Aspect | SD-DOS Port (`port/`, `PYTHON.PGZ`) | FUZIX Port (`port-fuzix/`, `/bin/python`) |
|---|---|---|
| Execution model | Guest `.PGZ` app (`$02:0000`) borrowing the resident AIM-65 NEO Monitor | Multi-bank `MB81` `0x80A8` executable (`num_bss_extra=0`, `num_ram_extra=4` via `build_micropython.py`) |
| Direct Page (`DPR`) | C runtime DP (`$0200`), Bank `$25` trampolines switch to `$1000` | FUZIX userland ABI (`$0600`), bridged to `$00:1020` for Math ROM |
| Object representation | `MICROPY_OBJ_REPR_B` + `aligned(4)` + `MICROPY_GC_SPLIT_HEAP` | `MICROPY_OBJ_REPR_B` + `aligned(4)` + `MICROPY_GC_SPLIT_HEAP` + `MICROPY_NLR_65816` |
| Floating point & math | 32-bit `float` via Bank `$25` Math ROM (`_Float32*` shims + `neo_*`) | 32-bit `float` via Bank `$25` Math ROM / `libm.a` |
| Console & I/O | Monitor `$00FFxx` UART/SD API; FAT16 `r/rb/w/wb/a/ab` (4 slots) | FUZIX POSIX file/socket I/O (`file_fuzix.c`, `modos_fuzix.c`, `modsocket_fuzix.c`) |
| Hardware & `neo` module | `Pin`, `Signal`, `Pin.irq()`, `Timer`, `SoftSPI`, `I2C(0)`, `UART` Ch B, `neo` CPLD/FPU/lifecycle | Root-gated `Pin` (`machine_pin_fuzix.c`), `modmachine_fuzix.c`, `modneo_fuzix.c` |

---

## Hardware, Math & NEO Specifics

### 1. Math ROM (Bank `$25`) & Teensy 4.1 HW FPU
* **Two-boundary routing:** `math` intrinsics and Calypsi 32-bit float arithmetic (`_Float32Add`, `_Float32Sub`, `_Float32Mul`, `_Float32Div`) route through the shared Flash Bank `$25` `Math_ROM.raw` jump table (`$25:0000`), allowing Teensy 4.1 NE FPU (`$00:A840–$00:A87F`) acceleration without editing MicroPython core.
* **IEEE-754 semantics & deviations:** Propagates `qNaN` (`$7FC00000`), `±Inf`, and signed zero (`±0.0`); documented deviations are Flush-To-Zero (FTZ) on subnormals/underflow and round-to-nearest without a sticky bit (within 1 ULP for core/sqrt, 2 ULP for transcendentals).
* **Runtime switching:** Query presence and toggle SW (`0`) vs. HW (`1`) mode via `neo.fpu_available()` and `neo.fpu_mode([mode])` (backed by `MATH_FPU_MODE` at `$00:105F`, shared with `/bin/fpu` and SD-DOS `FPU`).
* **Direct-Page hazard:** Math ROM uses `$00:1000–$00:105F` (`$00:1000–$00:10FF` guard-rail window). Any ISR running during a math call must be pure assembly or save/restore `D` (`via_irq_isr.s`).

### 2. Memory Model, Alignment & `GC_SPLIT_HEAP`
* **Tagged-pointer alignment:** Under `MICROPY_OBJ_REPR_B`, concrete object pointers require `(ptr & 3) == 0` so they do not collide with small-int or QSTR/immediate tags; `MICROPY_OBJ_BASE_ALIGNMENT` is `__attribute__((aligned(4)))`.
* **Bank `$00` ownership (SD-DOS):** Monitor ZP (`$0000–$00CF`), stack (`$0100–$01FF`), C DP (`$0200–$02FF`), C stack (`$0300–$0FFF`), Math ROM scratch (`$1000–$10FF`), I/O (`$A000–$AFFF`, not mirrored into `$01–$27`), monitor RAM (`$A400–$A4FF`), and `MON_WP` shadow SRAM (`$E000–$FFFF`) are protected; debug builds add `mem8/16/32` guard rails.
* **Split GC heap:** Uses `MICROPY_GC_SPLIT_HEAP` across banks/slices (`$04–$1E` in SD-DOS, keeping each slice below 32 KiB for 16-bit `ptrdiff_t` safety) separate from the C heap.

### 3. Interrupts, Timebase, Lifecycle & `neo` Module (SD-DOS)
* **Polled VIA T1 timebase:** Free-run latch `$FFFE` with T1 IRQ disabled; delta accumulation drives `time.ticks_ms/us/cpu` (clock-domain cycles, not wall time), while `machine.RTC` (DS3231M) provides wall clock.
* **24-bit IRQ chaining:** `Pin.irq()` (`CA2`, `CB1`, `CB2`) and `Timer` (VIA T2 with sub-tick chaining) tail-chain on `IRQV4_FAR` (`$00:A4EA–$00:A4EC`) and defer callbacks with `mp_sched_schedule()`.
* **Three distinct exits:** `machine.soft_reset()` / `reset()` re-initialises the VM; `neo.exit(code)` tears down and returns `code` (`0..255`) to `SD>`; `neo.monitor()` releases `IRQV4_FAR` and warm-starts (`$00FF00`) to Monitor `<`.
* **CPLD shadow RMW:** `neo.slow_mode()`, `neo.step_mode()`, and `neo.brk_trap()` read-modify-write `CPLD_SHADOW` (`$00:A482`) and update `CONFIG_REG_2` (`$00:A040`) atomically while preserving `FLASH_WR_EN` and `CONFIG_REG_1`.

---

## Directory Layout

| Path | Role |
|---|---|
| `Makefile` | Builds `PYTHON.PGZ` (clones upstream `v1.29.0` into `micropython/` and applies `patches/`). |
| `aim65-neo-mpy.scm` | Calypsi `ln65816` linker script for the SD-DOS `PYTHON.PGZ` build. |
| `patches/` | Calypsi 65816 patches (`calypsi-519.patch`, `calypsi-519-emitbc.patch`, `calypsi-519-gc-info32.patch`, plus `calypsi-518.patch.orig`). |
| `port/` | SD-DOS port (`main.c`, `mpconfigport.h`, `mphalport.c`, `float32_mathrom.s`, `via_irq_isr.s`, `machine_*.c`, `modneo.c`, `nlr_65816*.s`). |
| `port-fuzix/` | FUZIX port (`main.c`, `mpconfigport.h`, `mphalport.c`, `file_fuzix.c`, `modos_fuzix.c`, `modsocket_fuzix.c`, `machine_pin_fuzix.c`, `modmachine_fuzix.c`, `modneo_fuzix.c`, `modtime_fuzix.c`). |
| `micropython/` | *(Generated)* Upstream MicroPython `v1.29.0` checkout (`0fd6c573`). |
| `build/` | *(Generated)* Intermediate QSTR headers, objects, and build artifacts. |

---

## Building & Testing

```bash
# SD-DOS PYTHON.PGZ (from repo root)
make -C Python deps patch
make -C Python

# FUZIX /bin/python (multi-bank 0x80A8)
.venv/bin/python3 fuzix/tools/build_micropython.py

# Pytest suites
.venv/bin/pytest -p no:sugar -v tests/test_python_vm.py tests/test_python_machine_m*.py tests/test_fuzix_micropython.py
```
