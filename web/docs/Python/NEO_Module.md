# MicroPython on AIM-65 NEO — `neo` Board Module Design Specification

| | |
|---|---|
| **Status** | **M6 COMPLETE** — Implemented in `Python/port/modneo.c` & verified by `tests/test_python_machine_m6.py` |
| **Scope** | The `neo` module: board-specific registers, clock/debug control, SD media status, lifecycle, memory inspection |
| **Companion** | `web/docs/MachineModule.md` (the portable `machine` module) |
| **Depends on** | Monitor `$00FFxx` far API, `libaim65neo.a`, `CONFIG_REG` shadow protocol |

Status markers: **IMPLEMENTED** · **DEFERRED** · **OUT OF SCOPE**

---

## 1. Purpose

The `machine` module is kept portable — it exposes concepts common across
MicroPython boards (`mem8/16/32`, `RTC`, `Pin`, `Signal`, `Timer`, `SoftSPI`,
`I2C`, `UART`, `freq`, `soft_reset`).

The **`neo` module** is its board-specific counterpart. It exposes everything
unique to the AIM-65 NEO that has no portable equivalent — and provides the
**sanctioned write paths** to CPLD registers intentionally protected by
`machine.mem8` write guard rails:

- CPLD configuration registers (slow clock, single-step, BRK trap)
- SD-DOS hot-swap media state (`Bank $1F`)
- PGZ application lifecycle (`exit`, `monitor`)
- System & split-heap memory inspection

Local AIM-65 display (`DIBUFF`) and local matrix keyboard (`KBD_READ`) are
**out of scope** — all console I/O runs over UART Channel A / USB.

### 1.1 The split rule

| Scope | Module |
|---|---|
| Portable across generic MicroPython boards | `machine` / `time` |
| Specific to NEO CPLD, Monitor, SD-DOS, or 65C816 | `neo` |

---

## 2. The `CONFIG_REG` Shadow Protocol

**`CONFIG_REG_1` (`$00:A000`) and `CONFIG_REG_2` (`$00:A040`) are write-only.**
Reading them returns undefined bus state. The Monitor maintains shadow copies
in Bank `$00` Monitor RAM:

| Register | Address | Shadow | Shadow Address |
|---|---|---|---|
| `CONFIG_REG_1` | `$00:A000` | `CFG1_SHADOW` | `$00:A483` |
| `CONFIG_REG_2` | `$00:A040` | `CPLD_SHADOW` | `$00:A482` |

**DECIDED:** Every `neo` function that modifies `CONFIG_REG_2` must perform an
atomic **shadow read-modify-write** (with IRQs disabled via `neo_disable_irq`):

1. Read `CPLD_SHADOW` (`$00:A482`).
2. Set or clear the target bit(s).
3. Write the result to `CONFIG_REG_2` (`$00:A040`) **and** `CPLD_SHADOW` (`$00:A482`).

`CONFIG_REG_2` bit 0 (`BIT_FLASH_EN`) and all of `CONFIG_REG_1` (`$03` locked)
are Monitor-owned and are **never** writable through `neo`.

---

## 3. Module Surface — Summary

| Function / Constant | Group | Status |
|---|---|---|
| `neo.sys_info()` | System | IMPLEMENTED |
| `neo.mem_info()` | System | IMPLEMENTED |
| `neo.slow_mode([enable])` | Clock | IMPLEMENTED |
| `neo.step_mode([enable])` | Debug | IMPLEMENTED |
| `neo.brk_trap([enable])` | Debug | IMPLEMENTED |
| `neo.config2()` | Debug / inspection | IMPLEMENTED (read-only) |
| `neo.sd_present()` / `neo.sd_media_changed()` | SD-DOS | IMPLEMENTED (read-only) |
| `neo.exit([code])` | Lifecycle | IMPLEMENTED |
| `neo.monitor()` | Lifecycle | IMPLEMENTED |
| Register & bit-mask constants | Constants | IMPLEMENTED |
| `neo.flash_burn(...)` | Flash | DEFERRED (safety — use Monitor/C utilities) |
| `neo.rtc_alarm(...)` | RTC | DEFERRED |
| `neo.on_irq(handler)` | Interrupts (advanced) | DEFERRED |
| `display_*` / `key_read` | Local Display / KBD | OUT OF SCOPE (UART Channel A / USB only) |

*(Note: `neo.clock_hz()` and `neo.cycles()` are omitted to avoid duplicating
`machine.freq()` and `time.ticks_cpu()`.)*

---

## 4. System Information

### 4.1 `neo.sys_info()`

Thin wrapper around `CALYPSI_SYS_INFO` (`$00FF04`), returning a `dict`:

| Key | Value | Source |
|---|---|---|
| `ram_banks` | `32` (2 MB SRAM) | `A` |
| `rom_rev` | e.g. `0x0B01` | `X` |

### 4.2 `neo.mem_info()`

Reflects the actual `MICROPY_GC_SPLIT_HEAP` layout (`Python/port/mpconfigport.h`):

| Key | Meaning |
|---|---|
| `heap_banks` | Tuple of active SRAM bank range used by split GC slices (`(0x10, 0x13)`, 8 × ~32 KB slices) |
| `heap_total` | Total managed GC heap bytes |
| `heap_free` | Current free bytes (`gc.mem_free()`) |
| `heap_alloc` | Current allocated bytes (`gc.mem_alloc()`) |
| `code_bank` | Application bank (`0x02`) |
| `sd_dos_bank` | Reserved SD-DOS BSS bank (`0x1F`) |

---

## 5. Clock Control

### 5.1 `neo.slow_mode([enable])`

Controls `CONFIG_REG_2` bit 3 (`BIT_SLOW_EN = 0x08`, ~1 Hz CPLD clock).

- `neo.slow_mode()` -> `bool` (reads `CPLD_SHADOW & 0x08`).
- `neo.slow_mode(True)` / `neo.slow_mode(False)` -> atomic shadow read-modify-write (§2).

### 5.2 Relationship with `machine.freq()` and `time`

- Nominal max PHI2 is **4 MHz**, variable via hardware DIP switches and down to
  **1 Hz** via CPLD `SLOW_EN`.
- `machine.freq()` reads `CPLD_SHADOW & BIT_SLOW_EN` and automatically returns
  `1` when `neo.slow_mode(True)` is active, or the configured nominal rate
  (default `4_000_000`, adjustable via `machine.freq(hz)`).
- Because VIA T1 is PHI2-derived, `time.ticks_ms()` slows proportionally in
  slow mode.

---

## 6. Debug Control

### 6.1 `neo.step_mode([enable])`

Getter/setter for `CONFIG_REG_2` bit 1 (`BIT_STEP_EN = 0x02`) via shadow
read-modify-write.

Warning: Enabling single-step while Python is executing single-steps the
*interpreter* instructions, not Python lines, dramatically slowing execution.
Intended for use immediately before dropping to the Monitor (`neo.monitor()`).

### 6.2 `neo.brk_trap([enable])`

Getter/setter for `CONFIG_REG_2` bit 2 (`BIT_BRK_EN = 0x04`) via shadow
read-modify-write.

### 6.3 `neo.config2()`

Returns the current `CPLD_SHADOW` (`$00:A482`) byte (read-only).

---

## 7. SD-DOS Media Status

The Monitor's `IRQV3_SD_CD$` handler services VIA `CA1` hot-swap interrupts
and updates Bank `$1F` flags automatically.

- `neo.sd_present()` -> `bool` (reads `SD_CARD_PRESENT` resolved via `rom_syms.h`, currently `$1F:6D9C`; matches `Pin("PA6", Pin.IN).value()`).
- `neo.sd_media_changed()` -> `bool` (reads `SD_MEDIA_CHANGED` resolved via `rom_syms.h`, currently `$1F:6D9D`).

---

## 8. Lifecycle

### 8.1 `neo.exit([code=0])`

Validates `0..255` (`ValueError` otherwise), sets `neo_exit_requested` /
`neo_exit_code` in `Python/port/main.c`, and raises `SystemExit` to unwind the
VM cleanly. `main()` runs `neo_via_irq_deinit()`, `gc_sweep_all()`, and
`mp_deinit()`, then returns `code` directly to SD-DOS (`SD>`).

### 8.2 `neo.monitor()`

Runs `neo_via_irq_deinit()` to release `IRQV4_FAR`, then calls
`neo_warm_start()` (`CALYPSI_WARM_START`, `$00FF00`) to enter the Monitor `<` prompt.

Warning (One-way): Abandons MicroPython and the SD-DOS loader's saved `SP`/`DP`.
Does not return.

### 8.3 Distinct from `machine.soft_reset()`

| Call | Behavior |
|---|---|
| `machine.soft_reset()` | Re-initializes the Python VM and stays inside `PYTHON.PGZ` |
| `neo.exit([code])` | Cleanly tears down and returns `code` to the `SD>` prompt |
| `neo.monitor()` | One-way jump to the Monitor `<` prompt |

---

## 9. Deferred & Out-of-Scope Items

- **`neo.flash_burn(...)`** — Deferred. Sector erase (~18 ms) exceeds one VIA T1
  wrap, clobbers `SD_CMD_BUF`, and carries high brick risk; flash updates remain
  in Monitor / C utilities.
- **`neo.rtc_alarm(...)`** — Deferred post-M6 until DS3231M `INT/SQW` wiring is confirmed.
- **`neo.on_irq(handler)`** — Deferred; `Pin.irq()` (M2) and `Timer` (M3) manage `IRQV4_FAR` (`$00:A4EA`) safely internally.
- **Local Display (`DIBUFF`) & Keyboard (`KBD_READ`)** — Out of scope; console I/O is exclusively UART Channel A / USB.

---

## 10. Constants

All register addresses are full **24-bit Bank `$00` addresses**; all `CONFIG_REG_2`
flags are **bit masks** (matching `AIM-65-Monitor-RevB-equates.h`).

| Constant | Value | Notes |
|---|---|---|
| `neo.CONFIG_REG_1` | `0x00A000` | Write-only; Monitor-locked (`$03`) |
| `neo.CONFIG_REG_2` | `0x00A040` | Write-only; use shadow protocol |
| `neo.IRQV4_FAR` | `0x00A4EA` | 24-bit native-mode user IRQ vector (`IRQV4` at `0x00A400` is legacy) |
| `neo.CPLD_SHADOW` | `0x00A482` | `CONFIG_REG_2` shadow |
| `neo.CFG1_SHADOW` | `0x00A483` | `CONFIG_REG_1` shadow |
| `neo.FLASH_WR` | `0x01` | `BIT_FLASH_EN` — Monitor-managed, do not set |
| `neo.STEP_NMI` | `0x02` | `BIT_STEP_EN` — Single-step NMI enable |
| `neo.BRK_TRAP` | `0x04` | `BIT_BRK_EN` — Hardware BRK trap enable |
| `neo.SLOW_MODE` | `0x08` | `BIT_SLOW_EN` — 1 Hz slow clock enable |

---

## 11. What Stays Out of `neo`

| Item | Lives in | Reason |
|---|---|---|
| `mem8` / `mem16` / `mem32` | `machine` | Portable (with NEO 24-bit guard rails) |
| `freq()` / `unique_id()` | `machine` | Portable (M0 complete) |
| `RTC` datetime get/set | `machine.RTC` | Portable (M0 complete) |
| `Pin`, `Signal`, `Timer`, `SoftSPI`, `I2C`, `UART` | `machine` | Portable (M1–M5) |
| `soft_reset()` | `machine` | Portable |
| `ticks_ms` / `ticks_us` / `ticks_cpu` / `sleep_ms` | `time` | Standard module (VIA T1 backed) |
| `math` functions | `math` | Standard module (MathROM backed) |
| File I/O (`open`, `os`) | Built-in / `os` | Direct SD-DOS bindings (`MICROPY_VFS=0`) |

---

## 12. Implementation & Verification (M6)

- **`Python/port/modneo.c`**: Implements `neo` module (`MP_REGISTER_MODULE(MP_QSTR_neo, neo_module)`), with `MICROPY_OBJ_BASE_ALIGNMENT` (`aligned(4)`) on `neo_module` so `REPR_B` never decodes the module pointer as a QSTR/immediate.
- **`Python/port/main.c`**: Checks `neo_exit_requested` after REPL unwind to return `neo_exit_code` to SD-DOS instead of soft-rebooting the VM.
- **`Python/Makefile`**: Builds `modneo.c` into `PYTHON.PGZ`.
- **`tests/test_python_machine_m6.py`** (5/5 passing):
  - `test_neo_info_constants_and_sd_flags` — verifies `sys_info()`, `mem_info()`, all register/bit-mask constants, and `sd_present()` / `sd_media_changed()`.
  - `test_neo_cpld_shadow_and_freq_integration` — verifies atomic `slow_mode()` / `brk_trap()` shadow RMW, `machine.freq()` switching to `1` Hz in slow mode, and `neo.exit(300)` `ValueError` validation.
  - `test_neo_exit_returns_to_sddos` — verifies `neo.exit(0)` cleanly returns to `SD>`.
  - `test_neo_monitor_returns_to_monitor_prompt` — verifies `neo.monitor()` drops cleanly to the Monitor `<` prompt.
  - `test_python_file_append_text_and_binary` — verifies `open(..., "a")` and `"ab"` end-to-end via `O_APPEND` / `$00FF7C`.

---

## Hardware FPU Control (Teensy 4.1 NE Co-Processor)

MicroPython's 32-bit floating-point arithmetic (`+`, `-`, `*`, `/`) and `math` module functions route through the Bank `$25` Shared Math ROM (`Math_ROM.raw`). You can query or switch between the 65C816 software backend and the Teensy 4.1 NE hardware FPU (`$00:A840–$00:A87F`) at runtime with zero recompilation:

* **`neo.fpu_available() -> bool`**: Probes the Teensy FPU magic register (`$00:A84E == $54`) and returns `True` if the hardware FPU is present, or `False` otherwise.
* **`neo.fpu_mode([mode]) -> int`**:
  * With no arguments, returns the active backend (`0` = 65C816 SW, `1` = Teensy 4.1 HW).
  * With `mode` (`0`/`False` for SW, `1`/`True` for HW), updates `MATH_FPU_MODE` (`$00:105F`) and returns the active mode. Requesting HW mode when no Teensy FPU is present safely falls back to `0` (SW).

```python
import math, neo

print("Teensy FPU present:", neo.fpu_available())
print("Active mode:", neo.fpu_mode())        # 0 = SW, 1 = HW

if neo.fpu_available():
    neo.fpu_mode(1)                          # Switch to Teensy HW FPU
    print("sin(1.0) =", math.sin(1.0))
    neo.fpu_mode(0)                          # Switch back to 65C816 SW
```

> **Tip:** Modes set via `neo.fpu_mode()`, the SD-DOS `FPU ON` / `FPU OFF` command, or the Monitor (`M 00105F` + `/ 01`) all share `$00:105F` and persist across programs.
