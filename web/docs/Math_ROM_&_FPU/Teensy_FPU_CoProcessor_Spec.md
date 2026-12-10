# AIM-65 NEO Teensy 4.1 NE Math Co-Processor — Architecture & Implementation Specification

## 1. Executive Summary & Goals

This specification defines the hardware bus connection (including the **Rev B optimal single-register `GPIO6` pin assignment**), CPLD chip-select mapping, MMIO register protocol, `Math_ROM.raw` runtime dispatch mechanism, **Python 65C816 simulator extension**, and **Teensy 4.1 NE C++ firmware architecture & bus-contention safeguards** required to use the onboard Teensy 4.1 NE (600 MHz ARM Cortex-M7 with hardware IEEE-754 FPU) as a memory-mapped Math Co-Processor for the AIM-65 NEO.

### Design Objectives

1. **Zero Recompilation for Existing Binaries:** All Assembly, Calypsi C (`libaim65neo.a`), FOR-NEO Fortran 77 (`.PGZ`), MicroPython (`PYTHON.PGZ`), and Go VM programs already call Bank `$25` via the fixed 24-bit `JSL` jump table (`$25:0000–$25:0054`) and pass operands in `$00:1020–$00:102B`. Switching between software `Math_ROM.raw` and Teensy hardware FPU happens transparently inside Bank `$25`.
2. **Runtime Mode Selection:** A single persistent flag byte in Bank `$00` (`MATH_FPU_MODE` at `$00:105F`) selects at runtime whether math calls execute on the 65C816 software routines (`$00`) or offload to the Teensy 4.1 NE (`$01`).
3. **Graceful Hardware Fallback:** Attempting to enable HW FPU mode probes the Teensy `FPU_MAGIC` register (`$00:A84E == $54`). If the Teensy is unpopulated, unprogrammed, or disabled in the simulator, the system safely remains in software mode without hanging.
4. **Clean CPLD Integration:** `AIM65_control_4D` (Rev D.0, Altera MAX II `EPM570T100C5`) decodes `$00:A840–$00:A87F` onto **`T_CS_N`** (`PIN_69`, schematic net `/T_CS`), blocks SRAM during accesses, and keeps the CPLD data bus driver tri-stated.
5. **Single-Register Fast GPIO Hardware Layout:** Placing `D0–D7` on `GPIO6[23:16]`, `A0–A7` on `GPIO6[31:24]`, `SYS_PH2` on `GPIO6[2]`, and `/T_CS` on Pin 13 (onboard LED) allows 1-cycle bus snapshots and 1-register Hi-Z direction switching with zero lookup tables.
6. **Full Simulator & Regression Parity:** The Python 65C816 hardware simulator is extended with a `TeensyFPUDevice` peripheral so all 22 math operations, busy-polling, open-bus fallback, and SW-vs-HW differential benchmarks can be tested in CI (`pytest`).

---

## 2. Hardware Connection & CPLD Bus Interface

### 2.1 CPLD Chip-Select Decode (`AIM65_CPLD.v` / `AIM65_CPLD.qsf`)

In `AIM65_control_4D` (target `EPM570T100C5`), the Teensy 4.1 NE peripheral window is mapped to the 64-byte Bank `$00` I/O block **`$00:A840–$00:A87F`** via **`T_CS_N`** on **`PIN_69`** (schematic net `/T_CS`, formerly labeled `VIA_CS2_N`):

* `io_region` = `bank_00 & A15 & ~A14 & ~A13 & ~A12` (`$00:A000–$00:AFFF`, Bank `$00` or Emulation mode only)
* `via_base` = `io_region & A11 & ~A10 & ~A9 & ~A8` (`$00:A800–$00:A8FF`)
* `normal_t_cs_n` = `~(via_base & ~A7 & A6)` (`$00:A840–$00:A87F`, active-low)
* `periph_selected` includes `~normal_t_cs_n`, automatically inhibiting SRAM (`RAM_CS0..3`).
* During Teensy bus mastering (`prog_active == 1`), `T_CS_N` is forced high (`1'b1`) so the MMIO slave interface never contends with Flash programming.
* Because `T_CS_N` is purely combinational address decode (`A6–A15` + `addr_high_latch`) on an `EPM570T100C5` (~7–10 ns pin-to-pin), no additional `.sdc` timing constraints beyond the 8 MHz `OSCIN` (125 ns) clock definition are required.

### 2.2 Revised Optimal Teensy 4.1 NE (`U1`) Pin Assignment (Rev B)

On the IMXRT1062 (Teensy 4.1), **`GPIO6[31:16]`** is a contiguous 16-bit fast GPIO half-word. Assigning **`D0–D7` to `GPIO6[23:16]`**, **`A0–A7` to `GPIO6[31:24]`**, **`SYS_PH2` to `GPIO6[2]` (Pin 1)**, and **`/T_CS` to Pin 13 (`GPIO7[3]`, onboard LED)** delivers four major hardware/firmware improvements:

1. **Single-Register 8-Bit Data Bus (`GPIO6[23:16]`):** Reading `D0–D7` is `(GPIO6_PSR >> 16) & 0xFF`; driving `D0–D7` is a single `GPIO6_DR_CLEAR` / `GPIO6_DR_SET` pair; tri-stating `D0–D7` back to Hi-Z is a single `GPIO6_GDIR &= ~0x00FF0000` (~3 ns, no lookup table).
2. **Simultaneous Clock + Address + Data Snapshot:** Because `SYS_PH2` (`GPIO6[2]`), `D0–D7` (`GPIO6[23:16]`), and `A0–A7` (`GPIO6[31:24]`) all live in **`GPIO6`**, one 32-bit read of `GPIO6_PSR` captures the clock state, the 6-bit MMIO offset (`(v >> 24) & 0x3F`), and the data byte (`(v >> 16) & 0xFF`) atomically in 1 cycle (1.67 ns).
3. **Clean `SYS_PH2` Clock Line:** Removing the onboard LED load from `SYS_PH2` (moving it from Pin 13 to Pin 1) keeps the 4–8 MHz 65C816 clock edge sharp.
4. **Visual Activity Indicator on `/T_CS` (Pin 13):** Connecting `/T_CS` to Pin 13 gives visual confirmation of Teensy FPU traffic. *(Note: Pin 13's LED is wired to GND through ~470 Ω, so it glows steady when `/T_CS` is idle-high and flickers/dims during active-low FPU bursts.)*

#### Schematic Change Summary (Rev A → Rev B KiCad Edits)

Pins **`0`, `2–12`, and `30–32`** (15 pins total: `/T_RDY`, `VPA`, `VDA`, `E_Flag`, `/RESB`, `FLASH_A16..18`, `/RST_REQ`, `/ROM_CS`, `PROG_REQ`, `/BUS_ACK`, `RWB`, `/OEB`, `/WEB`) **do not change**. Update only the nets below in KiCad (keep existing series damping resistor values: `33 Ω` on `SYS_PH2`, `47 Ω` on `/T_CS`, `68 Ω` on `D0–D7`, `A0–A15`, and `RAM_CS0`):

| Signal | Rev A Teensy Pin (Mod Pin) | **Rev B Teensy Pin (Mod Pin)** | IMXRT1062 Fast GPIO | Series Resistor | Reason for Change |
|---|---|---|---|---|---|
| **`/T_CS`** | `1` (Pin 3) | **`13`** (`13_SCK_LED`, Pin 35) | `GPIO7[3]` | 47 Ω | Moves onboard LED to chip select |
| **`SYS_PH2`** | `13` (Pin 35) | **`1`** (`1_TX1_CTX2_MISO1`, Pin 3) | `GPIO6[2]` | 33 Ω | Unloaded clock; shares `GPIO6` with `D`/`A` |
| **`D0`** | `33` (Pin 25) | **`19`** (`19_A5_SCL`, Pin 41) | `GPIO6[16]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D1`** | `34` (Pin 26) | **`18`** (`18_A4_SDA`, Pin 40) | `GPIO6[17]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D2`** | `35` (Pin 27) | **`14`** (`14_A0_TX3`, Pin 36) | `GPIO6[18]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D3`** | `36` (Pin 28) | **`15`** (`15_A1_RX3`, Pin 37) | `GPIO6[19]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D4`** | `37` (Pin 29) | **`40`** (`40_A16`, Pin 32) | `GPIO6[20]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D5`** | `38` (Pin 30) | **`41`** (`41_A17`, Pin 33) | `GPIO6[21]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D6`** | `39` (Pin 31) | **`17`** (`17_A3_TX4`, Pin 39) | `GPIO6[22]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`D7`** | `40` (Pin 32) | **`16`** (`16_A2_RX4`, Pin 38) | `GPIO6[23]` | 68 Ω | Contiguous `GPIO6[23:16]` data byte (right edge) |
| **`A0`** | `14` (Pin 36) | **`22`** (`22_A8_CTX1`, Pin 44) | `GPIO6[24]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A1`** | `15` (Pin 37) | **`23`** (`23_A9_CRX1`, Pin 45) | `GPIO6[25]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A2`** | `16` (Pin 38) | **`20`** (`20_A6_TX5`, Pin 42) | `GPIO6[26]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A3`** | `17` (Pin 39) | **`21`** (`21_A7_RX5`, Pin 43) | `GPIO6[27]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A4`** | `18` (Pin 40) | **`38`** (`38_CS1_IN1`, Pin 30) | `GPIO6[28]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A5`** | `19` (Pin 41) | **`39`** (`39_MISO1`, Pin 31) | `GPIO6[29]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A6`** | `20` (Pin 42) | **`26`** (`26_A12_MOSI1`, Pin 18) | `GPIO6[30]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A7`** | `21` (Pin 43) | **`27`** (`27_A13_SCK1`, Pin 19) | `GPIO6[31]` | 68 Ω | Contiguous `GPIO6[31:24]` low address byte |
| **`A8`** | `22` (Pin 44) | **`24`** (`24_A10_TX6`, Pin 16) | `GPIO6[12]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A9`** | `23` (Pin 45) | **`25`** (`25_A11_RX6`, Pin 17) | `GPIO6[13]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A10`** | `24` (Pin 16) | **`28`** (`28_RX7`, Pin 20) | `GPIO8[18]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A11`** | `25` (Pin 17) | **`29`** (`29_TX7`, Pin 21) | `GPIO9[31]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A12`** | `26` (Pin 18) | **`34`** (`34_RX8`, Pin 26) | `GPIO7[15]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A13`** | `27` (Pin 19) | **`35`** (`35_TX8`, Pin 27) | `GPIO7[14]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A14`** | `28` (Pin 20) | **`36`** (`36_CS`, Pin 28) | `GPIO7[13]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`A15`** | `29` (Pin 21) | **`37`** (`37_CS`, Pin 29) | `GPIO7[12]` | 68 Ω | Upper address (Flash programming / bus log) |
| **`RAM_CS0`** | `41` (Pin 33) | **`33`** (`33_MCLK2`, Pin 25) | `GPIO9[7]` | 68 Ω | Frees Pin 41 for `D5` (`GPIO6[21]`) |

#### Unchanged Control, Auxiliary & Bus-Mastering Signals (Rev A = Rev B)

| Signal | Teensy Pin (Mod Pin) | IMXRT1062 Fast GPIO | Conditioning | CPLD Pin | Role |
|---|---|---|---|---|---|
| **`/T_RDY`** | `0` (Pin 2) | `GPIO6[3]` | `R120` (33 Ω) + `R122` (10 kΩ pull-up) | `PIN_3` (`RDY`) | Open-drain optional wait-state line (keep Hi-Z normally) |
| **`VPA`, `VDA`, `E_Flag`, `/RESB`** | `2, 3, 4, 5` (Pins 4–7) | `GPIO9[4,5,6,8]` | `R1, R3, R5, R7` (47 Ω) | `PIN_1, 2, 5, 53` | CPU cycle & reset monitoring (inputs in FPU mode) |
| **`FLASH_A16..18`** | `6, 7, 8` (Pins 8–10) | `GPIO7[10,17,16]` | `R9, R11, R13` (47 Ω) | `PIN_71..73` | High Flash address lines (Hi-Z except during Flash prog) |
| **`/RST_REQ`** | `9` (Pin 11) | `GPIO7[11]` | `R15` (330 Ω) + `D2` (`BAT54LSYL`) | `PIN_36` (`RST_REQ_N`) | Open-drain system reset request |
| **`/ROM_CS`** | `10` (Pin 12) | `GPIO7[0]` | `R17` (47 Ω) | `PIN_61` | Flash chip select (Hi-Z except during Flash prog) |
| **`PROG_REQ` (`BUS_REQ_N`)** | `11` (Pin 13) | `GPIO7[2]` | Direct | `PIN_43` | Bus arbitration request (keep high/Hi-Z in FPU mode) |
| **`/BUS_ACK` (`BUS_ACK_N`)** | `12` (Pin 14) | `GPIO7[1]` | `R21` (47 Ω) | `PIN_56` | Bus grant from CPLD |
| **`RWB`, `/OEB`, `/WEB`** | `30, 31, 32` (Pins 22–24) | `GPIO8[23,22]`, `GPIO7[12]`* | `R36, R38, R40` (47 Ω) | `PIN_4, 57, 58` | 65C816 read/write & memory strobes |
| **Power (`VIN`)** | Pin 48 | — | `J1` (5 V jumper) + `D1` (`SS14`) + `C1` (10 µF) | — | 5 V board power or USB-powered (`VUSB` & `3V3` NC) |

> **Electrical Safety Rule:** In Math Co-Processor (MMIO slave) mode, the Teensy **must** configure all non-data pins as **inputs (Hi-Z)**. Only `D0–D7` (`GPIO6[23:16]`) are temporarily driven as outputs during a valid read cycle (`/T_CS == 0 && RWB == 1 && /OEB == 0`), and `/T_RDY` (`GPIO6[3]`) is only driven low as open-drain if wait-state stretching is enabled.

---

### 2.3 Bus Arbitration FSM (`BUS_REQ_N` / `BUS_ACK_N`) & Mode Boundaries

`AIM65_control_4D` implements a 6-state bus arbitration FSM clocked by the 8 MHz `OSCIN` (125 ns/tick) so the Teensy 4.1 NE can take over the bus as a **bus master** (e.g., for in-system SST39VF040 Flash programming). `BUS_REQ_N` (`PIN_43`, Teensy Pin 11 `PROG_REQ`, active-low) passes through a 2-FF synchronizer (`bus_req_sync_reg`) before entering the FSM.

| State | Duration (`OSCIN`) | `BUS_ACK_N` | `SYS_PH2` / `RESB` / `CPU_BE` | Flash Lines (`ROM_CS`, `OEB`, `WEB`, `FLASH_A16..18`) | Purpose |
|---|---|---|---|---|---|
| `PROG_NORMAL` | — | `1` (idle) | Running / `1` / `1` | Normal CPU decode | Standard 65C816 operation (FPU slave & passive bus tracing) |
| `PROG_SAFE` | 16 ticks (2 µs) | `1` | `0` / `0` / `0` | Driven inactive (`1`, `A16..18 = 0`) | Halts clock, resets CPU, tri-states 65C816 (`CPU_BE = 0`), parks Flash safely |
| `PROG_TRI` | 16 ticks (2 µs) | `1` | `0` / `0` / `0` | Hi-Z (`1'bz`) | Break-before-make tri-state window before granting bus |
| `PROG_ACK` | While `BUS_REQ_N == 0` | `0` (granted) | `0` / `0` / `0` | Hi-Z (`1'bz`) | Teensy owns Flash bus (`A0–A15`, `D0–D7`, `FLASH_A16..18`, `/ROM_CS`, `/OEB`, `/WEB`) |
| `PROG_RELEASE` | 32 ticks (4 µs) | `1` | `0` / `0` / `0` | Hi-Z (`1'bz`) | Release guard window: Teensy must tri-state its drivers within 4 µs of `BUS_ACK_N` rising |
| `PROG_RST_HOLD` | 63 ticks (~7.9 µs) | `1` | `0` / `0` / `0` | Hi-Z (`1'bz`) | Power-on/reset hold; stays held if `BUS_REQ_N` is low during reset (never asserts `BUS_ACK_N`) |

#### Operational Scope & Safety Rules

* **Bus-Master Operations Only (Not Bus Debugging):** Because `in_reset = rst_btn | (prog_state != PROG_NORMAL)` and `RESB = ~in_reset`, asserting `BUS_REQ_N` **always resets the 65C816** and clears all CPLD configuration registers (`ram_en_e000`, `mon_wp`, `flash_wr_en`, etc.). Do **not** assert `BUS_REQ_N` for passive bus monitoring, tracing, or pause-and-resume debugging—keep `PROG_REQ` high/Hi-Z in both FPU and Bus Tracer modes.
* **Peripheral Isolation During `prog_active`:** `T_CS_N`, `VIA_CS_N`, `UART_CS`, `IRQ4B_N`, and `NMIB` are forced high (`1'b1`), and the CPLD data bus driver (`D`) is tri-stated (`8'hzz`).
* **`RAM_CS0` Must Remain Hi-Z on Teensy:** During `prog_active`, `AIM65_control_4D` drives `RAM_CS0..3` **HIGH (`1'b1`)**, not Hi-Z (`1'bz`). Teensy firmware must keep its `RAM_CS0` pin strictly configured as `INPUT` (Hi-Z) to prevent bus contention against the CPLD output pin.
* **Reset Startup Discipline:** Teensy firmware must keep `PROG_REQ` (`BUS_REQ_N`) high or Hi-Z during power-on and system reset so the CPLD can exit `PROG_RST_HOLD` cleanly (> 10 µs after `/RESB` releases) before requesting bus ownership.

---

## 3. MMIO Register Map (`$00:A840–$00:A87F`)

All multi-byte registers are **little-endian** to match the 65C816 and the `MATH_REG_*` Direct Page layout (`$00:1020–$00:102B`), enabling fast 16-bit `LDA`/`STA` transfers in native mode.

| Address | Offset (`A5..A0`) | Access | Symbol | Size | Description |
|---|---|---|---|---|---|
| `$00:A840–A841` | `$00–$01` | R/W | `FPU_A_LO` | 16-bit | Operand A / Primary Result bits 0–15 |
| `$00:A842–A843` | `$02–$03` | R/W | `FPU_A_HI` | 16-bit | Operand A / Primary Result bits 16–31 |
| `$00:A844–A845` | `$04–$05` | R/W | `FPU_B_LO` | 16-bit | Operand B bits 0–15 |
| `$00:A846–A847` | `$06–$07` | R/W | `FPU_B_HI` | 16-bit | Operand B bits 16–31 |
| `$00:A848–A849` | `$08–$09` | R | `FPU_R_LO` | 16-bit | Secondary Result bits 0–15 (remainder for `DIVMOD`, or signed 16-bit `-1/0/+1` for `CMP`) |
| `$00:A84A–A84B` | `$0A–$0B` | R | `FPU_R_HI` | 16-bit | Secondary Result bits 16–31 (remainder high word for `DIVMOD`) |
| `$00:A84C` | `$0C` | W | `FPU_CMD` | 8-bit | Write opcode `0..21` to execute operation; write `$FF` for soft reset |
| `$00:A84D` | `$0D` | R | `FPU_STAT` | 8-bit | Status register (see Section 3.1) |
| `$00:A84E` | `$0E` | R | `FPU_MAGIC` | 8-bit | Fixed presence signature: `$54` (`'T'`) |
| `$00:A84F` | `$0F` | R | `FPU_VER` | 8-bit | Firmware/protocol version: `$10` (v1.0) |
| `$00:A850` | `$10` | R/W | `FPU_CTRL` | 8-bit | Control register (see Section 3.2) |
| `$00:A851–A87F` | `$11–$3F` | — | *Reserved* | 47 B | Reserved for future Teensy services (double-precision, vector ops, bus logging); reads return `$00` |

### 3.1 Status Register (`FPU_STAT`, `$00:A84D`)

| Bit | Mask | Name | Description |
|---|---|---|---|
| 7 | `$80` | `BUSY` | `1` while the Teensy is computing; `0` when result is ready in `FPU_A`/`FPU_R`. Placed in bit 7 so 65C816 can poll with `LDA` + `BMI`. |
| 6–2 | `$7C` | *Reserved* | Reads `0` |
| 1 | `$02` | `FTZ_ACTIVE` | Mirrors `FPU_CTRL.FTZ_EN` (`1` = Flush-To-Zero enabled) |
| 0 | `$01` | `ERR` | `1` if an invalid opcode (`> 21` and `!= $FF`) was written to `FPU_CMD`; cleared on next valid command or `FPU_CTRL.CLEAR_ERR` |

### 3.2 Control Register (`FPU_CTRL`, `$00:A850`)

| Bit | Mask | Name | Default | Description |
|---|---|---|---|---|
| 0 | `$01` | `FTZ_EN` | `1` | Flush subnormal inputs and underflowing outputs to signed zero (matches `Math_ROM.raw` & Cortex-M7 `FPSCR.FZ`) |
| 1 | `$02` | `CLEAR_ERR` | `0` | Write `1` to clear `FPU_STAT.ERR` (self-clearing) |
| 7–2 | `$FC` | *Reserved* | `0` | Write `0` |

### 3.3 Command Opcodes (`FPU_CMD`, `$00:A84C`)

Command opcodes map **1:1** to the `Math_ROM.raw` jump table slot indices (`0..21`):

| Opcode | Symbol | Operands | Result | Recommended Dispatch in HW Mode |
|---:|---|---|---|---|
| `0` (`$00`) | `MATH_I32_NEG` | `A` | `A = -A` | Keep in 65C816 SW (faster than MMIO copy) |
| `1` (`$01`) | `MATH_I32_MUL` | `A, B` | `A = (A * B) & 0xFFFFFFFF` | Offload to Teensy |
| `2` (`$02`) | `MATH_I32_DIVMOD` | `A, B` | `A = trunc(A/B)`, `R = A % B` (`B==0 -> 0,0`) | Offload to Teensy |
| `3` (`$03`) | `MATH_I32_POW` | `A, B` | `A = A ** B` (`B<0 -> 0`) | Offload to Teensy |
| `4` (`$04`) | `MATH_I32_CMP` | `A, B` | `R_LO = -1 / 0 / +1` (`$FFFF/$0000/$0001`) | Keep in 65C816 SW (faster than MMIO copy) |
| `5` (`$05`) | `MATH_I32_TO_F32` | `A` (`int32`) | `A` (`float32`) | Offload to Teensy |
| `6` (`$06`) | `MATH_F32_TO_I32` | `A` (`float32`) | `A` (`int32`, trunc toward zero) | Offload to Teensy |
| `7` (`$07`) | `MATH_F32_ADD` | `A, B` | `A = A + B` | Offload to Teensy |
| `8` (`$08`) | `MATH_F32_SUB` | `A, B` | `A = A - B` | Offload to Teensy |
| `9` (`$09`) | `MATH_F32_MUL` | `A, B` | `A = A * B` | Offload to Teensy |
| `10` (`$0A`) | `MATH_F32_DIV` | `A, B` | `A = A / B` | Offload to Teensy |
| `11` (`$0B`) | `MATH_F32_CMP` | `A, B` | `R_LO = -1 / 0 / +1` (`-0.0 == +0.0`) | Offload or SW (both fast) |
| `12` (`$0C`) | `MATH_F32_SQRT` | `A` | `A = sqrt(A)` | Offload to Teensy |
| `13` (`$0D`) | `MATH_F32_POW_I` | `A` (`f32`), `B` (`i32`) | `A = A ** B` | Offload to Teensy |
| `14` (`$0E`) | `MATH_F32_SIN` | `A` (rad) | `A = sin(A)` | Offload to Teensy |
| `15` (`$0F`) | `MATH_F32_COS` | `A` (rad) | `A = cos(A)` | Offload to Teensy |
| `16` (`$10`) | `MATH_F32_TAN` | `A` (rad) | `A = tan(A)` | Offload to Teensy |
| `17` (`$11`) | `MATH_F32_EXP` | `A` | `A = exp(A)` | Offload to Teensy |
| `18` (`$12`) | `MATH_F32_LOG` | `A` | `A = ln(A)` | Offload to Teensy |
| `19` (`$13`) | `MATH_F32_LOG10` | `A` | `A = log10(A)` | Offload to Teensy |
| `20` (`$14`) | `MATH_F32_ATAN` | `A` | `A = atan(A)` | Offload to Teensy |
| `21` (`$15`) | `MATH_F32_ATAN2` | `A` (`y`), `B` (`x`) | `A = atan2(y, x)` | Offload to Teensy |
| `255` (`$FF`) | `FPU_RESET` | — | Clears `FPU_A/B/R`, `ERR`, sets `FTZ_EN=1` | Reset helper |

> **Note:** Even though `MATH_I32_NEG` (0) and `MATH_I32_CMP` (4) are faster locally on the 65C816, both the Teensy firmware and the Python simulator **must implement all 22 opcodes (`0..21`)** so direct MMIO tests and future callers work uniformly.

---

## 4. Runtime Mode Selection & `Math_ROM.raw` Implementation

### 4.1 Persistent Flag in Math Direct Page (`$00:1000–$00:105F`)

Reserve the top byte of the existing 96-byte Math Direct Page:

| Symbol | Address | Reset Value | Meaning |
|---|---|---|---|
| `MATH_FPU_MODE` | `$00:105F` | `$00` | `$00` = Software `Math_ROM.raw`; `$01` = Teensy 4.1 HW FPU |

* Monitor reset and `libaim65neo` startup initialize `$00:105F` to `$00`.
* Because `Math_ROM.raw` trampolines execute with `DPR = $1000`, `MATH_FPU_MODE` is accessed via 2-byte Direct Page addressing (`$5F`).

### 4.2 New Jump Table Utility Slots (Backwards-Compatible)

Slots `22..63` in `$25:0000–$25:00FF` are currently reserved safe `RTL` entries. Assign two slots for clean mode management from Assembly, C, and Fortran:

| Slot | Vector | Symbol | Inputs | Outputs | Behavior |
|---:|---|---|---|---|---|
| 22 | `$250058` | `MATH_FPU_SET_MODE` | `A` (low byte: `0` or `1`) | `A` (`$0000` or `$0001` active mode) | If requesting `1`, probes `$00:A84E == $54`. Only sets `$00:105F = 1` if Teensy responds; otherwise forces `$00:105F = 0`. |
| 23 | `$25005C` | `MATH_FPU_GET_MODE` | — | `A` (`$0000` or `$0001`) | Returns current `MATH_FPU_MODE` (`$00:105F` zero-extended to 16-bit). |

### 4.3 Trampoline & Shared MMIO Helpers (`$25:0100` & `$25:0240–$25:0FFF`)

There are **2,710 bytes free** in `$25:0240–$25:0FFF`. The entire Teensy dispatcher and helpers require **< 250 bytes**.

#### Trampoline Pattern (in `tools/build_math_rom.c`)

```asm
; Example: Slot 14 — MATH_F32_SIN ($25:0038)
tramp_f32_sin:
    php
    rep #$38                ; 16-bit A/X/Y, binary mode
    phd
    pea $1000               ; DPR = $1000
    pld
    sep #$20                ; 8-bit A
    lda $5f                 ; MATH_FPU_MODE ($00:105F)
    beq @sw_sin
    lda #$0e                ; Opcode 14 = MATH_F32_SIN
    rep #$20
    jsr teensy_unary_op
    bra @done
@sw_sin:
    rep #$20
    jsr opt_fsin            ; Phase 5 software implementation
@done:
    pld
    plp
    rtl
```

#### Shared MMIO Helpers (`src/math_rom/teensy_fpu.s`)

```asm
; Assumes 16-bit A/X/Y (M=0, X=0), DPR=$1000
; Entry: A (low byte) = FPU_CMD opcode (0..21)
; Preserves DPR, DBR, P; clobbers A, X, Y

FPU_BASE   = $00A840
FPU_A_LO   = $00A840
FPU_A_HI   = $00A842
FPU_B_LO   = $00A844
FPU_B_HI   = $00A846
FPU_R_LO   = $00A848
FPU_R_HI   = $00A84A
FPU_CMD    = $00A84C
FPU_STAT   = $00A84D
FPU_MAGIC  = $00A84E

teensy_binary_op:
    tax                     ; Save opcode in X
    lda $24                 ; MATH_REG_B_LO
    sta long:FPU_B_LO
    lda $26                 ; MATH_REG_B_HI
    sta long:FPU_B_HI
    txa                     ; Restore opcode and fall through

teensy_unary_op:
    tax                     ; Save opcode in X
    lda $20                 ; MATH_REG_A_LO
    sta long:FPU_A_LO
    lda $22                 ; MATH_REG_A_HI
    sta long:FPU_A_HI
    txa
    sep #$20                ; 8-bit A for command & status poll
    sta long:FPU_CMD        ; Trigger execution on Teensy
@wait:
    lda long:FPU_STAT       ; Bit 7 = BUSY
    bmi @wait
    rep #$20                ; 16-bit A
    lda long:FPU_A_LO
    sta $20                 ; MATH_REG_A_LO
    lda long:FPU_A_HI
    sta $22                 ; MATH_REG_A_HI
    rts

teensy_divmod_op:
    jsr teensy_binary_op    ; Executes opcode 2, populates A_LO/A_HI
    lda long:FPU_R_LO
    sta $28                 ; MATH_REG_R_LO
    lda long:FPU_R_HI
    sta $2a                 ; MATH_REG_R_HI
    rts

teensy_cmp_op:
    jsr teensy_binary_op    ; Executes opcode 4 or 11
    lda long:FPU_R_LO       ; Return signed 16-bit (-1/0/+1) in A
    rts
```

#### Calypsi C API (`calypsi/include/aim65neo/math32.h`)

```c
#define NEO_FPU_MODE_SW  0
#define NEO_FPU_MODE_HW  1

uint8_t neo_fpu_available(void);        /* Returns 1 if FPU_MAGIC == 0x54 */
uint8_t neo_fpu_set_mode(uint8_t mode); /* Calls MATH_FPU_SET_MODE; returns active mode */
uint8_t neo_fpu_get_mode(void);         /* Calls MATH_FPU_GET_MODE */
```

---

## 5. Python 65C816 Simulator Extension

### 5.1 Module Layout (`aim65_neo_sim/hal/neo/`)

Create **`aim65_neo_sim/hal/neo/teensy_fpu.py`** alongside the existing NEO HAL peripherals (`via_6522.py`, `uart_xr68m752.py`, and the SD SPI controller) and wire it into `setup_neo()` in `aim65_neo_sim/hal/neo/__init__.py`.

### 5.2 `setup_neo()` & `AIM65TestHarness` Integration

Register `TeensyFPUDevice` on `MemoryBus` inside `setup_neo()` for Bank `$00` `$00:A840–$00:A87F` (matching `T_CS_N` on CPLD `PIN_69`):

```python
# aim65_neo_sim/hal/neo/__init__.py
def setup_neo(
    mem: MemoryBus,
    sd_image: Optional[str] = None,
    console=None,
    enable_teensy_fpu: bool = True,
    teensy_busy_cycles: int = 0,
) -> Dict[str, object]:
    ...
    teensy_fpu = TeensyFPUDevice(busy_cycles=teensy_busy_cycles) if enable_teensy_fpu else None
    if teensy_fpu is not None:
        # Map $00:A840-$00:A87F (64 bytes, Bank $00 only) onto MemoryBus
        mem.register_io(0xA840, 0xA87F, teensy_fpu.read, teensy_fpu.write)
    # When enable_teensy_fpu=False, $00:A840-$00:A87F remains unmapped (open bus $FF)
    return {"via": via, "uart": uart, "sd": sd, "teensy_fpu": teensy_fpu}
```

Extend **`AIM65TestHarness`** (`__init__`, `from_rom_dir`, and `reset`) to expose the device cleanly for `pytest` suites, following the same pattern as `self.sd`:

* **Constructor / `from_rom_dir()`:** Accept `enable_teensy_fpu: bool = True` and `teensy_busy_cycles: int = 0`, forwarding them to `setup_neo()`. Store `self.teensy_fpu = self.hal["teensy_fpu"]`.
* **`reset()`:** Call `if self.teensy_fpu is not None: self.teensy_fpu.reset()` alongside `self.mem.reset()` so register state and `op_counts` are clean between test runs.
* **Test helper (mirroring `force_sd_busy_polls`):** Add `force_fpu_busy_polls(self, count: int)` on `AIM65TestHarness` to test the 65C816 `BMI @wait` polling loop deterministically.
* **CLI (`run_sim.sh` / simulator entry point):** Add `--teensy-fpu` (default) and `--no-teensy-fpu` (simulates unpopulated hardware / open-bus `$FF`).

### 5.3 Exact Numerical Semantics & Python Pitfalls

To guarantee bit-exact parity with both `Math_ROM.raw` and the Cortex-M7 hardware FPU, `TeensyFPUDevice` must enforce:

1. **IEEE-754 Single-Precision Conversion:** Always pack/unpack via `struct.pack('<f', x)` / `struct.unpack('<I', ...)` and clamp intermediate Python `float` (64-bit) results back to 32-bit `float32` after every operation.
2. **Flush-To-Zero (FTZ):** When `FPU_CTRL.FTZ_EN == 1` (default), any subnormal float (`(bits & 0x7F800000) == 0` and `(bits & 0x007FFFFF) != 0`) is flushed to signed zero (`bits & 0x80000000`) on both input and output.
3. **Canonical Quiet NaN:** Any `NaN` output (e.g., `0.0/0.0`, `Inf - Inf`, `sqrt(-1.0)`, `log(-1.0)`, `sin(Inf)`) returns **`0x7FC00000`**.
4. **Signed Integer Division (`MATH_I32_DIVMOD`):** Python's `//` and `%` perform **floor** division (`-7 // 2 == -4`, `-7 % 2 == 1`), whereas C, Fortran, Cortex-M7 `SDIV`, and `Math_ROM.raw` **truncate toward zero** (`-7 / 2 == -3`, `-7 % 2 == -1`). Implement explicitly as:
   ```python
   if b == 0:
       q, r = 0, 0
   elif a == -0x80000000 and b == -1:
       q, r = -0x80000000, 0
   else:
       q = int(a / b)  # truncates toward zero in Python 3
       r = a - q * b
   ```
5. **Signed Zero Preservation:** Preserve `-0.0` (`0x80000000`) across `ADD` (`-0.0 + -0.0`), `SUB`, `MUL`, `DIV`, `SQRT`, `SIN`, `TAN`, and `ATAN`. For `MATH_F32_CMP`, normalize `-0.0` to `+0.0` so `cmp(-0.0, +0.0) == 0`.
6. **Float-to-Int32 (`MATH_F32_TO_I32`):** Truncate toward zero (`math.trunc(x)`), handling NaN/Inf consistently with `Math_ROM.raw`.
7. **Simulated `BUSY` Latency:** On write to `FPU_CMD`, compute the result immediately and set `self._busy_remaining = self.busy_cycles`. Each read of `FPU_STAT` decrements the counter and returns `0x80` while `> 0`, then clears `BUSY`.

### 5.4 Reference `TeensyFPUDevice` Skeleton (`aim65_neo_sim/hal/neo/teensy_fpu.py`)

```python
import math
import struct

FPU_MAGIC = 0x54  # 'T'
FPU_VER   = 0x10  # v1.0
QNAN_BITS = 0x7FC00000


def _u32_to_i32(u: int) -> int:
    u &= 0xFFFFFFFF
    return u - 0x100000000 if (u & 0x80000000) else u


def _ftz_u32(bits: int, ftz: bool) -> int:
    if ftz and (bits & 0x7F800000) == 0 and (bits & 0x007FFFFF) != 0:
        return bits & 0x80000000
    return bits & 0xFFFFFFFF


def _u32_to_f32(bits: int, ftz: bool) -> float:
    bits = _ftz_u32(bits, ftz)
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _f32_to_u32(val: float, ftz: bool) -> int:
    if math.isnan(val):
        return QNAN_BITS
    try:
        bits = struct.unpack("<I", struct.pack("<f", val))[0]
    except OverflowError:
        bits = 0xFF800000 if math.copysign(1.0, val) < 0 else 0x7F800000
    return _ftz_u32(bits, ftz)


class TeensyFPUDevice:
    """Simulated Teensy 4.1 NE Hardware FPU mapped at $00:A840-$00:A87F."""

    def __init__(self, busy_cycles: int = 0) -> None:
        self.busy_cycles = busy_cycles
        self.op_counts: dict[int, int] = {}
        self.mmio_reads = 0
        self.mmio_writes = 0
        self.reset()

    def reset(self) -> None:
        self.regs = bytearray(12)  # [0..3]=A, [4..7]=B, [8..11]=R
        self.ftz_en = True
        self.err = False
        self._busy_remaining = 0

    def _get_u32(self, off: int) -> int:
        return int.from_bytes(self.regs[off:off + 4], "little")

    def _set_u32(self, off: int, val: int) -> None:
        self.regs[off:off + 4] = (val & 0xFFFFFFFF).to_bytes(4, "little")

    def read(self, offset: int) -> int:
        self.mmio_reads += 1
        offset &= 0x3F
        if 0x00 <= offset <= 0x0B:
            return self.regs[offset]
        if offset == 0x0D:  # FPU_STAT
            busy = 0x80 if self._busy_remaining > 0 else 0x00
            if self._busy_remaining > 0:
                self._busy_remaining -= 1
            return busy | (0x02 if self.ftz_en else 0x00) | (0x01 if self.err else 0x00)
        if offset == 0x0E:  # FPU_MAGIC
            return FPU_MAGIC
        if offset == 0x0F:  # FPU_VER
            return FPU_VER
        if offset == 0x10:  # FPU_CTRL
            return 0x01 if self.ftz_en else 0x00
        return 0x00

    def write(self, offset: int, value: int) -> None:
        self.mmio_writes += 1
        offset &= 0x3F
        value &= 0xFF
        if 0x00 <= offset <= 0x07:
            self.regs[offset] = value
        elif offset == 0x0C:  # FPU_CMD
            self._execute(value)
        elif offset == 0x10:  # FPU_CTRL
            self.ftz_en = bool(value & 0x01)
            if value & 0x02:
                self.err = False

    def _execute(self, cmd: int) -> None:
        if cmd == 0xFF:
            self.reset()
            return
        if cmd > 21:
            self.err = True
            return

        self.err = False
        self.op_counts[cmd] = self.op_counts.get(cmd, 0) + 1
        self._busy_remaining = self.busy_cycles

        a_u = self._get_u32(0)
        b_u = self._get_u32(4)
        a_i = _u32_to_i32(a_u)
        b_i = _u32_to_i32(b_u)
        a_f = _u32_to_f32(a_u, self.ftz_en)
        b_f = _u32_to_f32(b_u, self.ftz_en)

        # Integer ops (0..4)
        if cmd == 0:    # I32_NEG
            self._set_u32(0, -a_i)
        elif cmd == 1:  # I32_MUL
            self._set_u32(0, a_i * b_i)
        elif cmd == 2:  # I32_DIVMOD
            if b_i == 0:
                q, r = 0, 0
            elif a_i == -0x80000000 and b_i == -1:
                q, r = -0x80000000, 0
            else:
                q = int(a_i / b_i)
                r = a_i - q * b_i
            self._set_u32(0, q)
            self._set_u32(8, r)
        elif cmd == 3:  # I32_POW
            if b_i < 0:
                res = 0
            else:
                res, base, exp = 1, a_i, b_i
                while exp > 0:
                    if exp & 1:
                        res = (res * base) & 0xFFFFFFFF
                    base = (base * base) & 0xFFFFFFFF
                    exp >>= 1
            self._set_u32(0, res)
        elif cmd == 4:  # I32_CMP
            cmp_res = 0xFFFF if a_i < b_i else (1 if a_i > b_i else 0)
            self._set_u32(8, cmp_res)
        # Conversions & FP core (5..11)
        elif cmd == 5:  # I32_TO_F32
            self._set_u32(0, _f32_to_u32(float(a_i), self.ftz_en))
        elif cmd == 6:  # F32_TO_I32
            res = 0 if (math.isnan(a_f) or math.isinf(a_f)) else int(math.trunc(a_f))
            self._set_u32(0, res)
        elif cmd == 7:  # F32_ADD
            self._set_u32(0, _f32_to_u32(a_f + b_f, self.ftz_en))
        elif cmd == 8:  # F32_SUB
            self._set_u32(0, _f32_to_u32(a_f - b_f, self.ftz_en))
        elif cmd == 9:  # F32_MUL
            self._set_u32(0, _f32_to_u32(a_f * b_f, self.ftz_en))
        elif cmd == 10: # F32_DIV
            if b_f == 0.0:
                if a_f == 0.0 or math.isnan(a_f):
                    self._set_u32(0, QNAN_BITS)
                else:
                    neg = (a_u ^ b_u) & 0x80000000
                    self._set_u32(0, neg | 0x7F800000)
            else:
                self._set_u32(0, _f32_to_u32(a_f / b_f, self.ftz_en))
        elif cmd == 11: # F32_CMP
            af = 0.0 if a_f == 0.0 else a_f
            bf = 0.0 if b_f == 0.0 else b_f
            cmp_res = 0xFFFF if af < bf else (1 if af > bf else 0)
            self._set_u32(8, cmp_res)
        # Roots, powers & transcendentals (12..21)
        elif cmd == 12: # F32_SQRT
            if math.isnan(a_f) or a_f < 0.0:
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, a_u & 0x80000000)
            else:
                self._set_u32(0, _f32_to_u32(math.sqrt(a_f), self.ftz_en))
        elif cmd == 13: # F32_POW_I
            try:
                res = a_f ** b_i
            except (ZeroDivisionError, OverflowError):
                res = math.copysign(math.inf, a_f) if (b_i & 1) else math.inf
            self._set_u32(0, _f32_to_u32(res, self.ftz_en))
        elif cmd == 14: # F32_SIN
            res = math.nan if (math.isnan(a_f) or math.isinf(a_f)) else math.sin(a_f)
            self._set_u32(0, _f32_to_u32(res, self.ftz_en))
        elif cmd == 15: # F32_COS
            res = math.nan if (math.isnan(a_f) or math.isinf(a_f)) else math.cos(a_f)
            self._set_u32(0, _f32_to_u32(res, self.ftz_en))
        elif cmd == 16: # F32_TAN
            res = math.nan if (math.isnan(a_f) or math.isinf(a_f)) else math.tan(a_f)
            self._set_u32(0, _f32_to_u32(res, self.ftz_en))
        elif cmd == 17: # F32_EXP
            try:
                res = math.exp(a_f)
            except OverflowError:
                res = math.inf
            self._set_u32(0, _f32_to_u32(res, self.ftz_en))
        elif cmd == 18: # F32_LOG
            if math.isnan(a_f) or a_f < 0.0:
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, 0xFF800000)  # -Inf
            else:
                self._set_u32(0, _f32_to_u32(math.log(a_f), self.ftz_en))
        elif cmd == 19: # F32_LOG10
            if math.isnan(a_f) or a_f < 0.0:
                self._set_u32(0, QNAN_BITS)
            elif a_f == 0.0:
                self._set_u32(0, 0xFF800000)  # -Inf
            else:
                self._set_u32(0, _f32_to_u32(math.log10(a_f), self.ftz_en))
        elif cmd == 20: # F32_ATAN
            self._set_u32(0, _f32_to_u32(math.atan(a_f), self.ftz_en))
        elif cmd == 21: # F32_ATAN2
            self._set_u32(0, _f32_to_u32(math.atan2(a_f, b_f), self.ftz_en))
```

---

## 6. Teensy 4.1 NE C++ Firmware Optimization & Bus Contention Analysis

### 6.1 Language, Compiler Flags & Optimization Strategy

Implement the Teensy 4.1 NE firmware in **C++ (Teensyduino / PlatformIO with `arm-none-eabi-gcc`)** compiled with:

```text
-O3 -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard
```

Hand-written ARM assembly is **not** required: at `-O3`, GCC lowers C++ `float` arithmetic directly to single-instruction Cortex-M7 hardware FPU ops (`VADD.F32`, `VSUB.F32`, `VMUL.F32`, `VDIV.F32`, `VSQRT.F32`). To achieve deterministic, assembly-grade bus timing in C++, apply four techniques:

1. **`FASTRUN` (ITCM Placement):** Annotate the bus-service loop and `execute_fpu_cmd()` with `FASTRUN` so they execute out of 600 MHz zero-wait-state Instruction Tightly Coupled Memory (eliminating Flash cache-miss jitter).
2. **Single-Register Fast GPIO (`GPIO6`):** With the Rev B pinout, `D0–D7` (`GPIO6[23:16]`), `A0–A7` (`GPIO6[31:24]`), and `SYS_PH2` (`GPIO6[2]`) all reside in `GPIO6`. Use `GPIO6_PSR`, `GPIO6_DR_SET`, `GPIO6_DR_CLEAR`, and `GPIO6_GDIR` directly instead of `digitalRead()`/`digitalWrite()` (~2–5 ns per operation vs. ~30 ns).
3. **Interrupt Masking Around Active Bus Drive:** Disable interrupts (`__disable_irq()`) before switching `GPIO6_GDIR` to output on a CPU Read, spin-wait for `SYS_PH2 == 0` (or `/T_CS == 1`), immediately restore `GPIO6_GDIR` to Hi-Z input, and then re-enable interrupts (`__enable_irq()`). This prevents USB or SysTick ISRs from stretching a read drive into the next 65C816 cycle.
4. **Cortex-M7 Hardware Flush-To-Zero:** On boot (and on `FPU_CTRL` write), set bit 24 (`FZ`) of `FPSCR` via `__set_FPSCR(__get_FPSCR() | (1U << 24))` to align subnormal handling with `Math_ROM.raw`.

### 6.2 Timing Budget (600 MHz Cortex-M7 vs. 4 MHz / 8 MHz 65C816)

* At 4 MHz `SYS_PH2`, one bus cycle is **250 ns** (~125 ns high phase = **75 Cortex-M7 cycles**).
* At 8 MHz `SYS_PH2`, one bus cycle is **125 ns** (~62.5 ns high phase = **37 Cortex-M7 cycles**).
* With Rev B `GPIO6` layout:
  * Sampling `/T_CS`, `RWB`, `A0–A5`, and driving `D0–D7` takes **~6–10 cycles (~10–17 ns)** — easily meeting 4 MHz and 8 MHz read setup times.
  * Hardware FPU single-precision ops (`+`, `-`, `*`, `/`, `sqrt`): **1–14 cycles (2–23 ns)**.
  * Single-precision transcendentals (`sinf`, `cosf`, `tanf`, `expf`, `logf`, `atanf`, `atan2f`): **~40–100 cycles (65–170 ns)** — completes before the 65C816 finishes fetching the next instruction to poll `FPU_STAT`.

### 6.3 Reference Rev B `FASTRUN` Bus-Loop Pattern (C++)

```cpp
// Rev B Fast GPIO Masks (Teensy 4.1 IMXRT1062)
static constexpr uint32_t MASK_SYS_PH2 = (1u << 2);       // Pin 1  -> GPIO6[2]
static constexpr uint32_t MASK_DATA    = 0x00FF0000u;     // D0-D7  -> GPIO6[23:16]
static constexpr uint32_t MASK_T_CS    = (1u << 3);       // Pin 13 -> GPIO7[3] (LED)
static constexpr uint32_t MASK_RWB     = (1u << 23);      // Pin 30 -> GPIO8[23]

FASTRUN void service_bus_cycle() {
    // 1. Wait for /T_CS low (active-low on Pin 13 / GPIO7[3])
    if (GPIO7_PSR & MASK_T_CS) return;

    // 2. Atomic snapshot of SYS_PH2, D0-D7, and A0-A7 in 1 cycle
    uint32_t g6  = GPIO6_PSR;
    uint8_t  off = (g6 >> 24) & 0x3Fu;
    bool     rwb = (GPIO8_PSR & MASK_RWB) != 0;

    if (rwb) {
        // CPU READ: mask IRQs, drive D0-D7, release IMMEDIATELY on SYS_PH2 fall
        uint8_t out = read_fpu_reg(off);
        __disable_irq();
        GPIO6_DR_CLEAR = MASK_DATA;
        GPIO6_DR_SET   = ((uint32_t)out << 16);
        GPIO6_GDIR    |= MASK_DATA;                     // Drive D0-D7
        while ((GPIO6_PSR & MASK_SYS_PH2) && !(GPIO7_PSR & MASK_T_CS)) {}
        GPIO6_GDIR    &= ~MASK_DATA;                    // Immediate Hi-Z!
        __enable_irq();
    } else {
        // CPU WRITE: sample D0-D7 while SYS_PH2 is high
        while (!(GPIO6_PSR & MASK_SYS_PH2) && !(GPIO7_PSR & MASK_T_CS)) {}
        uint8_t in = (GPIO6_PSR >> 16) & 0xFFu;
        write_fpu_reg(off, in);
        while (!(GPIO7_PSR & MASK_T_CS)) {}             // Wait for cycle end
    }
}
```

### 6.4 Bus Contention Risk Assessment & Mitigations

**Overall Risk: Low** when the firmware safeguards below are followed, with **68 Ω series damping resistors** on `D0–D7` limiting worst-case transient fault current to ~48 mA if a brief overlap ever occurs during bring-up.

| Contention Vector | Risk Level | Root Cause | Hardware / Firmware Mitigation |
|---|---|---|---|
| **65C816 Bank Address (`BA0–BA7`) during `SYS_PH2` low** | **Critical to get right** | The 65C816 multiplexes `BA0–BA7` onto `D0–D7` during every `SYS_PH2` low phase. Holding `D0–D7` driven past the falling edge of `SYS_PH2` collides with the CPU and corrupts the CPLD `addr_high_latch`. | Poll `SYS_PH2` (`GPIO6[2]`) directly and execute `GPIO6_GDIR &= ~0x00FF0000` in 1 register write (~3 ns) the instant `SYS_PH2` falls or `/T_CS` rises. |
| **Teensy ISR stall during a CPU Read** | **Preventable** | A USB or SysTick interrupt firing while `D0–D7` is driven as output would hold the bus for microseconds. | Wrap the entire `GPIO6_GDIR |= MASK_DATA` … `GPIO6_GDIR &= ~MASK_DATA` window in `__disable_irq()` / `__enable_irq()`. |
| **Teensy driving during a CPU Write** | **Preventable** | Driving `D0–D7` when `RWB == 0` collides directly with the 65C816 write drivers. | Never assert `GPIO6_GDIR |= MASK_DATA` unless `/T_CS == 0 && RWB == 1` (and optionally `/OEB == 0`). Initialize `D0–D7` as `INPUT` at the top of `setup()`. |
| **CPLD / SRAM / Flash vs. Teensy** | **Zero** | Simultaneous chip selects. | `AIM65_CPLD.v` deasserts `RAM_CS0..3`, `ROM_CS`, `VIA_CS_N`, `UART_CS`, and tri-states its own `D` driver (`8'hzz`) whenever `T_CS_N` is low. |
| **Unprogrammed / Resetting Teensy** | **Zero** | Teensy powered on with blank Flash or held in reset. | IMXRT1062 GPIOs default to high-impedance inputs on reset. |

---

## 7. Implementation Roadmap & Verification Plan

### Phase 1 — Simulator Peripheral (`aim65_neo_sim/hal/neo/teensy_fpu.py`)
* Implement `TeensyFPUDevice` with all 22 opcodes, FTZ, `FPU_MAGIC`/`FPU_VER`, `FPU_CTRL`, and configurable `busy_cycles`.
* Wire `$00:A840–$00:A87F` into `setup_neo()` (`aim65_neo_sim/hal/neo/__init__.py`), expose `self.teensy_fpu` + `force_fpu_busy_polls()` in `AIM65TestHarness`, and add `--teensy-fpu` / `--no-teensy-fpu` CLI flags.
* Add unit test suite **`tests/test_teensy_fpu_device.py`** covering all 22 opcodes, IEEE-754 corner cases (`±0.0`, `±Inf`, `qNaN`, subnormal FTZ), `I32_DIVMOD` truncation toward zero, invalid opcodes (`ERR` bit), and open-bus `$FF` when disabled.

### Phase 2 — `Math_ROM.raw` Dual-Mode Dispatcher
* Reserve `MATH_FPU_MODE` (`$00:105F`) and add `MATH_FPU_SET_MODE` (`$250058`) and `MATH_FPU_GET_MODE` (`$25005C`) to `tools/build_math_rom.c` and generated `math_syms.inc` / `math_syms.h`.
* Add `src/math_rom/teensy_fpu.s` and update Bank `$25` trampolines to branch on `$00:105F`.
* Add `neo_fpu_available()`, `neo_fpu_set_mode()`, and `neo_fpu_get_mode()` to `libaim65neo.a`.

### Phase 3 — Differential Verification & Benchmarking
* Add **`tests/test_math_rom_teensy_parity.py`**:
  * Run the existing Phase 4 & Phase 5 random + edge-case test vectors twice: once with `MATH_FPU_MODE = 0` (SW) and once with `MATH_FPU_MODE = 1` (Teensy HW), asserting `<= 1 ULP` (core/`sqrt`) and `<= 2 ULP` (transcendentals) agreement plus strict `DPR`/`DBR`/`P` preservation.
  * Verify `busy_cycles = 3` exercises the 65C816 `BMI @wait` polling loop cleanly.
  * Verify `MATH_FPU_SET_MODE(1)` returns `0` and falls back to SW when `enable_teensy_fpu=False`.
* Extend **`tests/bench_math_rom.py`** with `--compare-fpu` to report 65C816 instruction counts for **Baseline (`--no-opt`) vs. Phase 5 SW vs. Teensy HW FPU**.
* Run full regression (`make build-all && python3 -m pytest -n auto`).

### Phase 4 — Teensy 4.1 NE Hardware Bring-Up (Rev B Pinout)
* Apply the Rev B KiCad schematic pin changes (Section 2.2) and verify `SYS_PH2` and `D0–D7` turn-off timing on an oscilloscope at 4 MHz and 8 MHz.
* Flash the `FASTRUN` IMXRT1062 `GPIO6` MMIO slave firmware onto the Teensy 4.1 NE.
* Run a Calypsi C / FOR-NEO diagnostic `.PGZ` on real hardware that toggles `neo_fpu_set_mode(0)` vs. `neo_fpu_set_mode(1)` and compares wall-clock RTC timing and ULP accuracy across all 22 functions.
