# AIM-65 NEO Teensy 4.1 NE FPU Firmware — Architecture & Development Specification

| | |
|---|---|
| **Document** | Teensy 4.1 NE Firmware Architecture, Implementation, Flashing & Bring-Up Specification |
| **Target MCU** | Teensy 4.1 NE (NXP i.MX RT1062, 600 MHz ARM Cortex-M7, `fpv5-d16` HW FPU) |
| **Host Platform** | AIM-65 NEO (W65C816S @ 4–8 MHz, CPLD `AIM65_control_4D` Rev D.0, Bank `$25` `Math_ROM.raw`) |
| **Hardware Revision** | Rev B Optimal Single-Register `GPIO6` Pinout |
| **Firmware Source** | `firmware/teensy_fpu/` (`make teensy-fpu-host`, `make teensy-fpu`, `make teensy-fpu-audit`) |
| **Companion Docs** | `Teensy_FPU_CoProcessor_Spec.md`, `Math-ROM Dev Guide.md`, `Math_ROM_Specification.md` |

---

## 1. Purpose, Scope & Design Principles

This specification defines the C++ firmware architecture, deterministic bus-timing safeguards, pre-hardware simulation test plan, firmware loading workflow, and physical hardware bring-up procedure for the **Teensy 4.1 NE Math Co-Processor** (`firmware/teensy_fpu/`).

Because firmware development and verification occur **before physical Teensy 4.1 and AIM-65 NEO Rev B hardware are assembled**, the firmware is architected so that **100% of the numerical core, bus-protocol state machine, and ARM Cortex-M7 binary audit** are verified on the development workstation before power is ever applied to hardware.

### Core Design Principles

1. **Strict Separation of Core Logic vs. Silicon Registers:** IMXRT1062 register access (`GPIO6`/`GPIO7`/`GPIO8`, `__disable_irq()`) is isolated behind a zero-overhead C++ template policy (`BusIO`). The exact same state machine compiles to raw Cortex-M7 register instructions on Teensy 4.1 and runs against a cycle-accurate 65C816 waveform harness (`MockBusIO`) on macOS/Linux.
2. **Zero Bus Contention by Construction:** On reset and while idle, all 42 Teensy pins are high-impedance inputs (`INPUT`). `D0–D7` (`GPIO6[23:16]`) are driven **only** during a validated read window (`/T_CS == 0 && SYS_PH2 == 1 && RWB == 1`), re-verified after masking IRQs, and released to Hi-Z in a single register write (~5–8 ns) on `SYS_PH2` falling or `/T_CS` rising.
3. **Zero-Wait-State Deterministic Execution:** `loop()`, `service_bus_cycle()`, and `FpuCore::read/write/execute/reset()` execute from 600 MHz ITCM (`FASTRUN`), with `g_fpu` in DTCM. Global IRQs are masked once on entry to `loop()` (`NEO_FPU_DISABLE_ALL_IRQS=1`) so Teensyduino's 1 kHz SysTick and USB ISRs never drop 4–8 MHz 65C816 bus cycles.
4. **Bit-Exact Numerical Contract with `Math_ROM.raw`:** All 22 opcodes (`0..21`) implement exact FTZ (`FPSCR.FZ` bit 24 via `vmrs`/`vmsr`), canonical `qNaN` (`0x7FC00000`), signed-zero, and truncate-toward-zero integer division parity across Assembly, Calypsi C, FOR-NEO Fortran 77, Go VM, and MicroPython.

---

## 2. Software Architecture

### 2.1 Three-Layer Component Diagram

```text
+-------------------------------------------------------------------------+
| Layer 3: Platform Adapter & Entry Point                                 |
|   - Teensy 4.1 Target: src/main.cpp (Teensy41BusIO, FASTRUN loop,       |
|                        42-pin Hi-Z init, global cpsid i, FPSCR.FZ = 1)  |
|   - Host Bus Sim:      test/test_bus_sim.cpp (8 contention & timing     |
|                        suites, both TRDY_WAIT=0 and TRDY_WAIT=1)        |
|   - Host Co-Sim:       libteensy_fpu.dylib / .so (C ABI via ctypes ->   |
|                        aim65_neo_sim + Math_ROM.raw)                    |
+------------------------------------+------------------------------------+
                                     | Template policy <BusIO>
                                     v
+-------------------------------------------------------------------------+
| Layer 2: Rev B Bus Protocol FSM (include/bus_iface.h)                   |
|   - service_bus_cycle<BusIO>(FpuCore&, BusIO&)                          |
|   - 1-cycle GPIO6 atomic snapshot (SYS_PH2 + D0-D7 + A0-A7)             |
|   - PHI2-gated read drive + post-disable_irq() re-validation + Hi-Z     |
|   - Continuous PHI2-high sampling for late-settling write data (t_MDS)  |
|   - Back-to-back 16-bit STA/LDA support with /T_CS continuously low     |
|   - Optional open-drain /T_RDY wait-state stretch (NEO_FPU_USE_TRDY_WAIT)|
+------------------------------------+------------------------------------+
                                     | read(offset) / write(offset, val)
                                     v
+-------------------------------------------------------------------------+
| Layer 1: Hardware-Agnostic FPU Core (include/fpu_core.h, src/fpu_core.cpp)|
|   - 12-byte little-endian register file: FPU_A, FPU_B, FPU_R            |
|   - Control/Status/ID registers: CMD, STAT, MAGIC ($54), VER ($10), CTRL|
|   - 22-opcode dispatcher (I32, F32 core, SQRT, POW_I, transcendentals)  |
|   - Software & Cortex-M7 FPSCR.FZ (vmrs/vmsr) Flush-To-Zero enforcement |
+-------------------------------------------------------------------------+
```

### 2.2 Repository Directory Layout

```text
firmware/teensy_fpu/
├── teensy_fpu.ino          # Minimal sketch marker for Arduino IDE / arduino-cli
├── platformio.ini          # Optional PlatformIO Teensy 4.1 configuration
├── Makefile                # Host C++17 build: dual TRDY_WAIT bus sims + shared lib
├── include/
│   ├── fpu_core.h          # FpuCore class, register offsets, optional C ABI
│   └── bus_iface.h         # Rev B GPIO6/7/8 masks & service_bus_cycle<BusIO>()
├── src/
│   ├── fpu_core.cpp        # 22-opcode numerical implementation + C ABI wrappers
│   └── main.cpp            # Teensy 4.1 setup()/FASTRUN loop() & Teensy41BusIO
└── test/
    └── test_bus_sim.cpp    # 8-suite 65C816 waveform & contention invariant verifier
```

### 2.3 Verified ARM Cortex-M7 Build Footprint & Placement (`make teensy-fpu-audit`)

Compiled via PJRC `teensy:avr@1.62.0` (`arm-none-eabi-g++` 15.2.1, `-mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard`):

| Resource | Measured Usage | Placement / Verification |
|---|---|---|
| **Flash** | 17,736 B code + 6,088 B data + 8,940 B headers | >8.09 MB free |
| **RAM1 (ITCM + DTCM)** | 15,184 B ITCM code, 6,880 B DTCM vars | `loop`, `FpuCore::read/write/execute/reset` verified in `.text.itcm`; `g_fpu` in DTCM (`0x200018a8`) |
| **RAM2** | 12,416 B | 511,872 B free |
| **Hardware FPU** | Native `vadd.f32`, `vsub.f32`, `vmul.f32`, `vdiv.f32`, `vsqrt.f32`, `sdiv` | Zero soft-float `__aeabi_f*` helpers linked |
| **Hardware FTZ** | `vmrs` / `vmsr` on `FPSCR` bit 24 (`FZ`) | Synced on `setup()`, `$FF` soft reset, and `FPU_CTRL` writes |

---

## 3. Hardware Bus Interface, Timing & Bring-Up Hazard Analysis (Rev B)

### 3.1 Single-Register Fast GPIO Mapping (`GPIO6` / `GPIO7` / `GPIO8`)

| Bus Group | Rev B Teensy Pins | IMXRT1062 Port & Bits | Bit Mask | Series Resistor | Direction in FPU Mode |
|---|---|---|---|---|---|
| **`SYS_PH2`** | Pin `1` | `GPIO6[2]` | `0x00000004` | 33 Ω | Input |
| **`/T_RDY`** | Pin `0` | `GPIO6[3]` | `0x00000008` | 33 Ω + 10 kΩ PU | Input / Hi-Z (open-drain LOW only if `NEO_FPU_USE_TRDY_WAIT=1`) |
| **`D0–D7`** | Pins `19, 18, 14, 15, 40, 41, 17, 16` | `GPIO6[23:16]` | `0x00FF0000` | 68 Ω | Input (Output **only** on validated CPU Read) |
| **`A0–A7`** | Pins `22, 23, 20, 21, 38, 39, 26, 27` | `GPIO6[31:24]` | `0xFF000000` | 68 Ω | Input (low address byte is `$40..$7F`; firmware masks `& 0x3F`) |
| **`/T_CS`** | Pin `13` (onboard LED) | `GPIO7[3]` | `0x00000008` | 47 Ω | Input (active-low CPLD decode for `$00:A840–$00:A87F`) |
| **`RWB`** | Pin `30` | `GPIO8[23]` | `0x00800000` | 47 Ω | Input (`1` = CPU Read, `0` = CPU Write) |
| **`/OEB`** | Pin `31` | `GPIO8[22]` | `0x00400000` | 47 Ω | Input |
| **All other pins** | `2–12, 24–25, 28–29, 32–37` | Various | — | 47–68 Ω | **Strict Input (Hi-Z)** |

### 3.2 Bus Cycle Waveforms & Contention Safeguards

Because `T_CS_N` in `AIM65_CPLD.v` is purely combinational address decode, `/T_CS` asserts while `SYS_PH2` is still low (`BA0–BA7` on `D0–D7`) and **remains continuously low** across back-to-back 16-bit native-mode `STA`/`LDA` transfers (`$A840 -> $A841`).

#### CPU Read Cycle (`RWB = 1`)

```text
SYS_PH2 : ____/‾‾‾‾‾‾‾‾‾‾‾‾‾‾\____
/T_CS   : __\__________________/‾‾
D0-D7   : [BA0-7][=== FPU OUT ===][next BA]
GDIR6   : ______/‾‾‾‾‾‾‾‾‾‾‾‾‾‾\__  (driven ONLY while SYS_PH2=1 & /T_CS=0 & RWB=1)
```

1. Wait for `/T_CS == 0`, then wait for `SYS_PH2 == 1` (abort immediately if `/T_CS` rises during `SYS_PH2 == 0`).
2. Fetch `out = core.read(off)`, mask IRQs (`disable_irq()`), and **re-validate** `SYS_PH2 == 1 && /T_CS == 0 && RWB == 1` before asserting `GPIO6_GDIR |= MASK_DATA` (eliminating any ISR-delayed bus contention window).
3. Spin on `(GPIO6_PSR & MASK_SYS_PH2) && !(GPIO7_PSR & MASK_T_CS)` and immediately execute `GPIO6_GDIR &= ~MASK_DATA` (~5–8 ns Hi-Z release).

#### CPU Write Cycle (`RWB = 0`)

```text
SYS_PH2 : ____/‾‾‾‾‾‾‾‾‾‾‾‾‾‾\____
/T_CS   : __\__________________/‾‾
D0-D7   : [BA0-7][t_MDS][CPU DATA][next BA]
Sample  :       ^^^^^^^^^^^^^^     (continuous sample; last value before PHI2 fall wins)
```

1. Never assert `GPIO6_GDIR |= MASK_DATA`.
2. Continuously snapshot `last_g6 = GPIO6_PSR` throughout `SYS_PH2 == 1` so late-settling 65C816 write data (`t_MDS` ~30–40 ns) is captured cleanly.
3. On `SYS_PH2` falling (or `/T_CS` rising), commit `core.write(w_off, in)` and return immediately so the second byte of a 16-bit `STA` (where `/T_CS` stays continuously low) is captured on the next `SYS_PH2` rising edge.

### 3.3 Critical Hardware Bring-Up Notes (4 MHz vs. 8 MHz & Interrupts)

> **1. Global Interrupt Masking (`NEO_FPU_DISABLE_ALL_IRQS=1`, Default):**
> Teensyduino enables a 1 kHz SysTick ISR and USB interrupts by default. At 4 MHz (250 ns/cycle) or 8 MHz (125 ns/cycle), a 1–5 µs ISR stalls polling for 4–40 65C816 bus cycles and drops operand bytes. `src/main.cpp` therefore executes `__disable_irq()` once on entry to `FASTRUN loop()`. To reflash the Teensy 4.1, press the physical **`PROG` button** on the Teensy (handled in hardware by the MKL02 bootloader chip, independent of CPU IRQ state). For bench testing with USB auto-reboot, build with `-DNEO_FPU_DISABLE_ALL_IRQS=0`.

> **2. Synchronous `FpuCore::execute()` vs. 8 MHz Cold-Cache Transcendentals:**
> Because `FpuCore::execute()` executes synchronously inside `loop()`, `newlib` transcendentals (`sinf`, `cosf`, `tanf`, `expf`, `logf`, `atan2f`) stored in QSPI Flash complete well inside the 65C816's 5-cycle `LDA long:$00A84D` fetch window at **4 MHz** (~1.25 µs). At **8 MHz** (~625 ns window), a cold-cache transcendental could still be running when the 65C816 samples `FPU_STAT` (`$00:A84D`), leaving `D0–D7` undriven (reading the prior bank byte `$00`, which looks like `BUSY=0`).
>
> **Built-in Mitigation:** Recompile with **`-DNEO_FPU_USE_TRDY_WAIT=1`** (verified in `build/test_bus_sim_trdy`). On `REG_CMD` writes, the Teensy asserts open-drain **`/T_RDY`** (Pin 0, `GPIO6[3]`) LOW before calling `core.write()` and releases it to Hi-Z immediately afterward, cleanly pausing the 65C816 until the result is ready. *(Alternative hardware backup: a weak pull-up on `D7` causes undriven `FPU_STAT` reads to return bit 7 = `1` (`BUSY`), forcing the 65C816 `BMI @wait` loop to retry until the Teensy finishes.)*

---

## 4. MMIO Register Map & Numerical Contract

### 4.1 Register Window (`$00:A840–$00:A87F`, Little-Endian)

| Offset | Address | Access | Symbol | Description |
|---|---|---|---|---|
| `$00–$03` | `$00:A840–A843` | R/W | `FPU_A_LO/HI` | 32-bit Operand A / Primary Result |
| `$04–$07` | `$00:A844–A847` | R/W | `FPU_B_LO/HI` | 32-bit Operand B |
| `$08–$0B` | `$00:A848–A84B` | R | `FPU_R_LO/HI` | Secondary Result (`DIVMOD` remainder; `CMP` signed 16-bit `-1/0/+1` in `R_LO`) |
| `$0C` | `$00:A84C` | W | `FPU_CMD` | Execute opcode `0..21`; `$FF` = soft reset (`FpuCore::reset()`) |
| `$0D` | `$00:A84D` | R | `FPU_STAT` | Bit 7: `BUSY`, Bit 1: `FTZ_ACTIVE`, Bit 0: `ERR` |
| `$0E` | `$00:A84E` | R | `FPU_MAGIC` | Fixed `$54` (`'T'`) presence signature |
| `$0F` | `$00:A84F` | R | `FPU_VER` | Protocol/firmware version `$10` (v1.0) |
| `$10` | `$00:A850` | R/W | `FPU_CTRL` | Bit 0: `FTZ_EN` (default `1`), Bit 1: `CLEAR_ERR` (write `1` to clear `ERR`) |
| `$11–$3F` | `$00:A851–A87F` | R | *Reserved* | Returns `$00` |

### 4.2 Edge-Case & Precision Contract (All 22 Opcodes)

| Category | Opcodes | Mandatory Rules |
|---|---|---|
| **32-bit Integer** | `0` (`NEG`), `1` (`MUL`), `2` (`DIVMOD`), `3` (`POW`), `4` (`CMP`) | Two's-complement wrap on `NEG`/`MUL`/`POW`; `DIVMOD` truncates toward zero, `(0, 0)` on `B == 0`, `(INT32_MIN, 0)` on `INT32_MIN / -1`; `POW` returns `0` for `B < 0`; `CMP` writes `$FFFF`/`$0000`/`$0001` to `FPU_R_LO`. |
| **Conversions & Core FP** | `5` (`I32->F32`), `6` (`F32->I32`), `7` (`ADD`), `8` (`SUB`), `9` (`MUL`), `10` (`DIV`), `11` (`CMP`) | `FTZ` applied on inputs & outputs when `FTZ_EN == 1`; `F32->I32` truncates toward zero (`NaN`/`±Inf` -> `0`, saturates out-of-range); `0/0` -> `0x7FC00000`, `±x/0` -> `±Inf`; `F32_CMP` normalizes `-0.0` to `+0.0`. |
| **Roots, Powers & Transcendentals** | `12` (`SQRT`), `13` (`POW_I`), `14` (`SIN`), `15` (`COS`), `16` (`TAN`), `17` (`EXP`), `18` (`LOG`), `19` (`LOG10`), `20` (`ATAN`), `21` (`ATAN2`) | Any `NaN` -> `0x7FC00000`; `sqrt(±0.0) -> ±0.0`; `sqrt(x < 0)`, `log(x < 0)`, `log10(x < 0)`, `sin/cos/tan(±Inf)` -> `qNaN`; `log(±0.0)`/`log10(±0.0)` -> `-Inf` (`0xFF800000`); `POW_I` uses double-precision binary exponentiation rounded once to `float32`. |
| **Control** | `$FF` (`RESET`), `22..254` (Invalid) | `$FF` clears `A`/`B`/`R` & `ERR`, restores `FTZ_EN = 1` & `FPSCR.FZ = 1`. Opcodes `22..254` set `FPU_STAT.ERR = 1` without modifying `A`/`B`/`R`. |

---

## 5. Pre-Hardware Verification & Test Plan (Tiers 1–4)

All four pre-hardware tiers execute automatically on the host workstation with zero hardware dependencies:

### Tier 1 — C++ Rev B Bus-Waveform & Contention Invariant Suite (`make teensy-fpu-host`)

Compiles `test/test_bus_sim.cpp` with `-Wall -Wextra -Werror` in **two variants** (`NEO_FPU_USE_TRDY_WAIT=0` and `NEO_FPU_USE_TRDY_WAIT=1`) and verifies 8 adversarial waveform suites using real `$40..$7F` (`A6=1, A7=0`) bus addresses:

1. **ID & Reserved Registers:** `$00:A84E` (`$54`), `$00:A84F` (`$10`), `$00:A84D` (`$02`), `$00:A851–A87F` (`$00`).
2. **Back-to-Back 16-Bit `STA`/`LDA` Bursts:** 4-byte writes and reads with `/T_CS` staying **continuously LOW** across consecutive cycles + `/T_RDY` assertion count verification.
3. **Full `Math_ROM.raw` `teensy_divmod_op` Replay:** Zero-gap 18-cycle sequence (`B`, `A`, `CMD`, `STAT`, `A`, `R`) with realistic `BA0–BA7` (`$00`, `$25`) and `t_MDS` stale-byte transitions.
4. **Clock-Domain Extremes:** Minimum-width 8 MHz pulse (2 high ticks) vs. 1 Hz slow-mode pulse (20 high ticks).
5. **ISR-Stall Contention Injection:** Deliberately injects an ISR stall right before `disable_irq()` into three hazardous states (`SYS_PH2=0` bank phase, `/T_CS=1`, and `RWB=0` CPU write) and proves `D0–D7` is **never** driven.
6. **Early `/T_CS` Deassertion Skew:** `/T_CS` rises while `SYS_PH2` is still high; verifies immediate `GPIO6_GDIR` release.
7. **`FPU_CTRL` FTZ Toggling, Invalid Opcodes & Soft Reset:** Subnormal flush vs. preserve, opcodes `22`/`128`/`254` preserving `A`, `CLEAR_ERR`, and `$FF` reset.
8. **Combinational `/T_CS` Glitches (`SYS_PH2=0`):** Both read and write glitches confined to `SYS_PH2=0` produce zero drives and zero state changes.
9. **Open-Drain `/T_RDY` Safety:** Asserts `GPIO6_DR_SET` is **never** called with `MASK_T_RDY` and `GPIO6_GDIR` is only set for `REG_CMD` when `NEO_FPU_USE_TRDY_WAIT=1`.

### Tier 2 — Host C++ Shared Library vs. Python Simulator Parity (`tests/test_teensy_firmware_cpp.py`)

Loads `firmware/teensy_fpu/build/libteensy_fpu.dylib` via `ctypes` and diffs all 22 opcodes, edge cases (`±0.0`, subnormal FTZ, `±Inf`, `qNaN`, `INT32_MIN / -1`), and random vectors against `aim65_neo_sim`'s `TeensyFPUDevice`.

### Tier 3 — Full 65C816 `Math_ROM.raw` Co-Simulation (`tests/test_teensy_firmware_cpp.py`)

Mounts `libteensy_fpu.dylib` directly at `$00:A840–$00:A87F` inside `AIM65TestHarness`, boots `aim65_neo.raw` + `Math_ROM.raw`, enables HW mode via `JSL $250058`, and executes 65C816 math calls end-to-end through the compiled C++ firmware.

### Tier 4 — ARM Cortex-M7 Cross-Compilation & Disassembly Audit (`make teensy-fpu-audit`)

Compiles `firmware/teensy_fpu` for `teensy:avr:teensy41` via `arduino-cli` and audits `build/teensy_fpu/teensy_fpu.ino.elf` with `arm-none-eabi-objdump`:
* Verifies `loop` and `FpuCore::*` reside in `.text.itcm`.
* Verifies native `VFPv5` instructions (`vadd.f32`, `vsub.f32`, `vmul.f32`, `vdiv.f32`, `vsqrt.f32`, `sdiv`) and zero `__aeabi_f*` soft-float calls.
* Verifies `loop()` uses single-register `GPIO6` access and `cpsid i` protection.

### Tier 4B — End-to-End SD-DOS `/BIN/FPU.PGZ` & MicroPython Switching (`tests/test_fpu_e2e.py`)

Boots the full AIM-65 NEO OS SD image (`build/os_sd.img`) inside `AIM65TestHarness` with `enable_teensy_fpu=True` and `enable_teensy_fpu=False`:
- Verifies boot-default `SW` mode (`$00:105F = $00`) and confirms `FPU STATUS` and `FPU --HELP` are strictly non-mutating.
- Verifies `FPU ON` (`$00:105F = $01`), `FPU OFF` (`$00:105F = $00`), version reporting (`TEENSY FPU: PRESENT (V1.0)`), and graceful fallback (`NO TEENSY FPU DETECTED`, staying in `SW` mode) when `$00:A840–$00:A87F` floats open-bus (`$FF`).
- Boots `PYTHON.PGZ`, verifies `neo.fpu_available() == True` and initial `neo.fpu_mode() == 0`, switches live via `neo.fpu_mode(1)`, confirms hardware `MATH_F32_SIN` (opcode `14`) and `MATH_F32_SQRT` (opcode `12`) transactions fire on the Teensy FPU device with `< 1e-5` numerical agreement against `SW` mode, and switches cleanly back via `neo.fpu_mode(0)`.

---

---

## 6. Firmware Loading, Hardware Bring-Up & Verification Guide (Tier 5)

Follow this procedure **in order** once the Teensy 4.1 NE and AIM-65 NEO Rev B PCB are assembled.

### 6.1 Prerequisites & Building the Firmware `.hex`

1. Verify the toolchain is installed (`make setup-deps` installs Arduino IDE 2.x and PJRC `teensy:avr` automatically if missing):
   ```bash
   make setup-deps
   make teensy-fpu-audit
   ```
   Confirm the output artifact exists at **`build/teensy_fpu/teensy_fpu.ino.hex`**.
2. *(Optional — 8 MHz wait-state build):* To enable open-drain `/T_RDY` wait-state stretching for 8 MHz operation, compile with:
   ```bash
   "/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli" compile      --fqbn teensy:avr:teensy41      --build-property "build.flags.defs=-D__IMXRT1062__ -DTEENSYDUINO=162 -DNEO_FPU_USE_TRDY_WAIT=1"      --output-dir build/teensy_fpu_trdy      firmware/teensy_fpu
   ```

### 6.2 Loading Firmware onto the Teensy 4.1 (Before Installing into NEO!)

> **⚠️ POWER SAFETY WARNING:** Always flash the Teensy 4.1 **unplugged from the AIM-65 NEO** first. If you ever connect USB while the Teensy is installed in the NEO board, verify the `5 V` power jumper **`J1`** (and `D1` Schottky protection) is set so USB `5 V` and the NEO `5 V` rail never fight each other, or power the NEO off and remove `J1` before plugging in USB.

Choose any of the three supported loading methods:

* **Method A — Command Line via `arduino-cli` (Recommended):**
  1. Connect the Teensy 4.1 to your Mac/Linux host with a known-good **data** Micro-USB cable (not a charge-only cable).
  2. Discover the Teensy port:
     ```bash
     ACLI="/Applications/Arduino IDE.app/Contents/Resources/app/lib/backend/resources/arduino-cli"
     "$ACLI" board list
     ```
  3. Upload the compiled `.hex`:
     ```bash
     "$ACLI" upload -p <PORT> --fqbn teensy:avr:teensy41 --input-dir build/teensy_fpu
     ```
  4. **Press the physical `PROG` pushbutton** on the Teensy 4.1 when prompted (always required on subsequent flashes because `NEO_FPU_DISABLE_ALL_IRQS=1` disables USB auto-reboot). The red bootloader LED near the USB connector blinks briefly and goes dark when flashing finishes.

* **Method B — Arduino IDE 2.x GUI:**
  1. Open `firmware/teensy_fpu/teensy_fpu.ino` in Arduino IDE.
  2. Select **Tools → Board → Teensy → Teensy 4.1**, **CPU Speed: 600 MHz**, **Optimize: Faster (`-O2` / `-O3`)**.
  3. Click **Upload** (→), then press the physical **`PROG`** button on the Teensy 4.1 when Teensy Loader opens.

* **Method C — PJRC Teensy Loader GUI / `teensy_loader_cli`:**
  1. Open `build/teensy_fpu/teensy_fpu.ino.hex` in PJRC **Teensy Loader** (`~/Library/Arduino15/packages/teensy/tools/teensy-tools/*/teensy.app`), enable **Auto**, and press the **`PROG`** button on the Teensy 4.1.

### 6.3 Stage 1 — Standalone Bench Electrical Pre-Flight (Unplugged)

Perform this check **before** inserting the Teensy into the AIM-65 NEO headers to guarantee zero contention risk on first power-up:

1. Power the flashed Teensy 4.1 over USB on the bench (not plugged into the NEO).
2. Measure `3.3 V` rail on the Teensy `3V3` pin (expect `3.27–3.33 V`).
3. Verify **Hi-Z on all bus pins (`0–41`)**, especially `D0–D7` (Pins `19, 18, 14, 15, 40, 41, 17, 16`) and `/T_RDY` (Pin `0`):
   * Touch a `10 kΩ` resistor from `3.3 V` to a pin -> multimeter reads `~3.3 V`.
   * Touch the same `10 kΩ` resistor from `GND` to the same pin -> multimeter reads `~0.0 V`.
   * **Pass criterion:** Every tested pin follows the `10 kΩ` pull-up/pull-down effortlessly (no pin actively driven high or low). If any pin fights a `10 kΩ` resistor, **stop and check firmware/pinout before inserting**.
4. Verify the Rev B schematic/PCB pin continuity between the Teensy socket and the 65C816/CPLD matches Section 3.1 (in particular: Pin `1` -> `SYS_PH2`, Pin `13` -> `/T_CS`, Pins `19,18,14,15,40,41,17,16` -> `D0..D7`, Pins `22,23,20,21,38,39,26,27` -> `A0..A7`, Pin `30` -> `RWB`).

### 6.4 Stage 2 — First Power-On & Monitor MMIO Smoke Test (4 MHz `SYS_PH2`)

1. **Power off** the AIM-65 NEO, unplug USB from the Teensy, verify `J1` (5 V feed) is installed, and seat the Teensy 4.1 into `U1` (double-checking pin 1 / USB orientation!).
2. Power on the AIM-65 NEO while watching current draw (expect baseline NEO current + ~100 mA for Teensy 4.1 at 600 MHz). Confirm the NEO Monitor banner (`<`) boots normally—this alone confirms the Teensy is not holding `D0–D7`, `/T_RDY`, or `/RST_REQ` down.
3. Observe the Teensy Pin 13 LED (`/T_CS`): it should glow steady (since `/T_CS` idles HIGH).
4. **Probe ID and Status registers from the Monitor (`<`):**
   ```text
   <M 00A84C
   00A84C  00 02 54 10 01 00 00 00
   ```
   * **Expected bytes:**
     * `$00:A84D` (`FPU_STAT`) = **`02`** (`BUSY=0`, `FTZ_ACTIVE=1`, `ERR=0`)
     * `$00:A84E` (`FPU_MAGIC`) = **`54`** (`'T'`)
     * `$00:A84F` (`FPU_VER`) = **`10`** (v1.0)
     * `$00:A850` (`FPU_CTRL`) = **`01`** (`FTZ_EN=1`)
   * **If `$00:A84E` reads `$FF` or `$00`:** Check CPLD `T_CS_N` (`PIN_69`) reaches Teensy Pin 13, check `SYS_PH2` on Pin 1, and verify `RWB` on Pin 30.
5. **Execute a manual FP addition (`1.0f + 2.0f = 3.0f`) directly from the Monitor:**
   * Write `FPU_A = 1.0f` (`00 00 80 3F`) and `FPU_B = 2.0f` (`00 00 00 40`) to `$00:A840–A847`:
     ```text
     <M 00A840
     </ 00 00 80 3F 00 00 00 40
     ```
   * Trigger `MATH_F32_ADD` (opcode `$07`) by writing `$07` to `FPU_CMD` (`$00:A84C`):
     ```text
     <M 00A84C
     </ 07
     ```
   * Read back `FPU_A` (`$00:A840–A843`):
     ```text
     <M 00A840
     00A840  00 00 40 40 ...
     ```
   * **Pass criterion:** `$00:A840–A843` reads **`00 00 40 40`** (`0x40400000` = `3.0f` in IEEE-754 little-endian), and `$00:A84D` reads `02`.

### 6.5 Stage 3 — Oscilloscope Bus-Timing & Contention Sign-Off

Connect a 4-channel oscilloscope (>= 100 MHz bandwidth, `10x` probes, short ground springs):
* **Ch1:** `SYS_PH2` (Teensy Pin `1` / 33 Ω resistor)
* **Ch2:** `/T_CS` (Teensy Pin `13` / CPLD `PIN_69`) — **Trigger: Falling Edge**
* **Ch3:** `RWB` (Teensy Pin `30`)
* **Ch4:** `D0` (or `D2`, which is `1` in `$54` = `0b01010100`, Teensy Pin `14` on the **65C816 side** of the 68 Ω damping resistor)

Put the 65C816 in a tight Monitor loop reading `$00:A84E` (`LDA $00A84E ; BRA -5` at `$02:0000`), and measure:

| Measurement | Target @ 4 MHz (250 ns) | Target @ 8 MHz (125 ns) | Failure Signature / Action |
|---|---|---|---|
| **Read drive delay** (`SYS_PH2` rise -> `D2` valid high) | `< 35 ns` | `< 25 ns` | Check Teensy running at 600 MHz and `loop` in ITCM |
| **Read Hi-Z release** (`SYS_PH2` fall -> `D2` released before next `BA0–BA7`) | **`< 15 ns`** | **`< 12 ns`** | Any half-voltage "staircase" step on `D2` right after `SYS_PH2` falls indicates brief contention with `BA0–BA7` |
| **Write cycle** (`RWB = 0`, `/T_CS = 0`) | Zero voltage step on `D0–D7` | Zero voltage step on `D0–D7` | Confirm Teensy never drives during `RWB = 0` |
| **`SYS_PH2` edge quality** (Pin 1) | Clean monotonic rise/fall, `< 5 ns` | Clean monotonic rise/fall, `< 5 ns` | Confirm LED was moved off `SYS_PH2` to Pin 13 (Rev B) |

### 6.6 Stage 4 — OS, Language & Benchmark Verification (`4 MHz`, then `8 MHz`)

1. **SD-DOS `FPU` utility:** Boot to `SD>` and run:
   ```text
   SD> FPU STATUS
   TEENSY FPU: PRESENT (V1.0)
   MATH MODE:  SW (65C816) ($00:105F=00)

   SD> FPU ON
   MATH MODE: HW (TEENSY 4.1)
   ```
   *(Observe Pin 13 LED flickering/dimming during active math bursts.)*
2. **MicroPython A/B Accuracy & Speedup Test:** Launch `PYTHON` from `SD>` and run:
   ```python
   import math, neo, time

   assert neo.fpu_available()
   def run_bench(mode):
       neo.fpu_mode(mode)
       t0 = time.ticks_us()
       acc = 0.0
       for i in range(1, 201):
           acc += math.sin(i * 0.05) + math.sqrt(i * 1.0)
       dt = time.ticks_diff(time.ticks_us(), t0)
       return dt, acc

   t_sw, r_sw = run_bench(0)
   t_hw, r_hw = run_bench(1)
   print("SW:", t_sw, "us  res=", r_sw)
   print("HW:", t_hw, "us  res=", r_hw)
   print("Speedup: %.2fx  diff=%.2e" % (t_sw / t_hw, abs(r_sw - r_hw)))
   ```
   **Pass criterion:** `abs(r_sw - r_hw) < 1e-4` and HW mode is significantly faster.
3. **FOR-NEO Fortran 77 & Calypsi C Verification:** Run `TRIG.FOR`, `NUMINT.FOR`, and a Calypsi C 22-opcode ULP loop with `FPU OFF` vs. `FPU ON`, confirming matching output (`<= 1 ULP` core/`sqrt`, `<= 2 ULP` transcendentals).
4. **8 MHz Validation & Soak:** Switch the NEO clock option to 8 MHz, repeat the oscilloscope capture (Section 6.5) and MicroPython/Fortran tests. If any transcendental returns a stale value at 8 MHz due to cold-cache execution exceeding 625 ns, flash the `NEO_FPU_USE_TRDY_WAIT=1` build (Section 6.1) and verify `/T_RDY` pulses cleanly low on `Ch3` during `sinf`/`atan2f` calls.

---

## 7. Step-by-Step Development Roadmap

| Step | Task | Command / Deliverable | Status / Exit Gate |
|---:|---|---|---|
| **1** | **Scaffold & Build Core + Bus FSM** | `firmware/teensy_fpu/` (`fpu_core`, `bus_iface.h`, `main.cpp`, `test_bus_sim.cpp`, `Makefile`) | **Done** (`make teensy-fpu-host`) |
| **2** | **`ctypes` Differential & 65C816 Co-Sim Suite** | `tests/test_teensy_firmware_cpp.py` in `pytest` | **Done** (100% parity across all 22 opcodes + `Math_ROM.raw`) |
| **3** | **Adversarial Bus-Waveform & Contention Hardening** | Post-`disable_irq()` re-check, 8-suite `test_bus_sim.cpp` (real `$40..$7F`, ISR stall, 8 MHz/1 Hz pulses, dual `TRDY_WAIT=0/1`) | **Done** (`-Wall -Wextra -Werror`, zero warnings) |
| **4** | **ARM Cortex-M7 Cross-Compile & Disassembly Audit** | `make setup-deps && make teensy-fpu-audit` (`arduino-cli` + `teensy:avr`) | **Done** (`.text.itcm`, native `VFPv5`, `cpsid i`, 17.7 KB Flash) |
| **5** | **Pre-HW Wrap-Up (ABI Hardening, `FPU.PGZ` & MicroPython E2E, Docs & HTML Build)** | `calypsi/drivers/math32_api.s` (`##` `M=0` fix), `src/cmd/fpu.c` hex formatter, `tests/test_fpu_e2e.py`, updated `Teensy_Firmware_Architecture_Spec.md`, regenerated HTML docs, full `pytest -n auto` | **Done** (All 4 tiers + E2E + full regression green) |
| **6** | **Rev B Hardware Bring-Up @ 4 MHz** | Flash `.hex`, bench Hi-Z test, Monitor `$00:A84E` + `1.0+2.0` test, scope check, `FPU ON` benchmarks | Pending Rev B PCB + Teensy 4.1 |
| **7** | **8 MHz Timing & Soak Validation** | Repeat scope capture + 10-minute mixed C/Fortran/Python soak at 8 MHz; enable `NEO_FPU_USE_TRDY_WAIT=1` if needed | Pending Rev B PCB + Teensy 4.1 |
