# AIM-65 NEO CPLD Controller — Architecture & Capabilities Specification (Rev D.0)

## 1. Overview & Target Device

The **AIM-65 NEO CPLD** (`AIM65_control_4D` in `hdl/cpld/AIM65_CPLD.v`) is the central glue-logic, memory-management, clock-control, bus-arbitration, and I/O-controller chip for the 65C816-based AIM-65 NEO computer.

| Parameter | Specification |
|---|---|
| **Top-Level Entity** | `AIM65_control_4D` (with `sd_spi_controller` submodule) |
| **Target Device** | Altera / Intel MAX II **`EPM570T100C5`** (TQFP-100) |
| **Architecture Revision** | Linear 2.5 MB Architecture (Rev D.0) |
| **Master Clock (`OSCIN`)** | `8.000 MHz` (`125.000 ns` period, Global Clock `PIN_12`, `AIM65_CPLD.sdc`) |
| **Unused Pins Policy** | `AS INPUT TRI-STATED` (`AIM65_CPLD.qsf`) |
| **Build Artifacts** | `build/cpld/AIM65_CPLD.pof` + `build/cpld/AIM65_CPLD.svf` (`make cpld`) |
| **RTL Verification** | `hdl/cpld/tb_cpld.v` (6 subsystem suites + `< 100 ns` `SYS_PH2` runt-pulse monitor) |

---

## 2. Clock Generation, Slow Mode & Reset Control

### 2.1 Master Clock Divider (`CKSEL1:CKSEL0`)

The CPLD divides the `8 MHz` `OSCIN` global clock to generate `sys_clk_raw` according to the hardware clock-select pins:

| `CKSEL1` | `CKSEL0` | Divider | `SYS_PH2` Frequency |
|---:|---:|---|---|
| `0` | `0` | `OSCIN / 2` | **4.0 MHz** |
| `0` | `1` | `OSCIN / 4` | **2.0 MHz** |
| `1` | `0` | `OSCIN / 8` | **1.0 MHz** |
| `1` | `1` | `OSCIN / 16` | **0.5 MHz** |

### 2.2 1 Hz Slow-Mode Clock & Glitch-Free Handover

For visual debugging and legacy-speed execution, the CPLD includes a 24-bit divider (`slow_counter`, terminal count `3,999,999` on `8 MHz` `OSCIN`) that produces a **`1 Hz`** clock (`slow_clk_reg`).

- **Activation Condition:** Slow mode engages only when **all three** conditions hold: `SLOW_MODE_EN = 1` (Config Reg 2 `D[3]`), the CPU is in **Emulation/Legacy mode** (`E_FLAG = 1`), and the address is in user space (`$0000–$9FFF`, decoded as `~A15 | (~A14 & ~A13)`).
- **Glitch-Free Handover FSM:** A 3-state synchronizer (`HO_IDLE` $\rightarrow$ `HO_WAIT_OLD_L` $\rightarrow$ `HO_FORCE_LOW`) waits for both the outgoing and incoming clock sources to be `LOW` before toggling `clk_sel_reg`, holding `SYS_PH2` low throughout the transition to prevent runt clock pulses.

### 2.3 `SYS_PH2` Gating, Reset & Debug LED

- **`in_reset`:** Asserted when the 2-FF synchronized `RST_REQ_N` input is active (`rst_btn`) **or** whenever the Bus Arbitration FSM is not in `PROG_NORMAL`. Drives `RESB = ~in_reset`.
- **`SYS_PH2` Gating:** Held `LOW` whenever `in_reset`, `prog_active`, `brk_halt_reg`, `!step_ph2_allow`, `handover_active`, or `sd_wait_hold` is true; otherwise outputs `sys_ph2_base`. `sd_wait_hold` releases only while `sys_ph2_base` is `LOW` to prevent runt `SYS_PH2` pulses.
- **`Debug_LED_N` (`PIN_14`, Active Low):** Illuminated whenever `sys_clk` is high and the CPU is neither in reset nor halted by a `BRK` trap.

---

## 3. Linear 2.5 MB Memory Map & Bank Address Latching

### 3.1 65C816 High-Address Latching (`BA0–BA7`)

On the W65C816, bank address bits `A16–A23` are multiplexed onto the data bus `D[7:0]` during the `SYS_PH2` low phase. The CPLD latches `D[7:0]` on `posedge sys_clk_raw` (when `RDY && cpu_running && !sd_data_oe && !kbd_data_oe`) into `addr_high_latch`.

- In **Native Mode** (`E_FLAG = 0` and not in reset), `full_addr_hi = addr_high_latch`.
- In **Emulation Mode** (`E_FLAG = 1` or in reset), `full_addr_hi` is forced to `$00`.
- `full_addr_hi[7:0]` is driven directly onto external pins `BA0–BA7`.

### 3.2 System Address Map

| Address Range | Banks | Size | Target Device | Chip Select(s) | Notes |
|---|---|---|---|---|---|
| `$00:0000–$1F:FFFF` | `$00–$1F` | 2 MB | 4 × 512 KB Linear SRAM | `RAM_CS0`, `RAM_CS1`, `RAM_CS2_N`, `RAM_CS3_N` | Selected by `full_addr_hi[4:3]`; `RAM_A16..18 = full_addr_hi[2:0]`. Overridden in Bank `$00` by I/O and Boot Overlay. |
| `$20:0000–$27:FFFF` | `$20–$27` | 512 KB | Linear Flash (`SST39VF040`) | `ROM_CS` | Native mode only; `FLASH_A16..18 = full_addr_hi[2:0]`. Reads always enabled; writes gated by `FLASH_WR_EN`. |
| `$28:0000–$FF:FFFF` | `$28–$FF` | — | Unmapped | None | Bus floats / reads `$FF`. |

### 3.3 Bank `$00` Monitor Boot Overlay (`$00:E000–$00:FFFF`)

- **`RAM_EN_E000 = 0` (Boot Default):** Reads from `$00:E000–$00:FFFF` assert `ROM_CS` with `FLASH_A18..16 = 3'b000` (mapping Flash `$20:E000–$20:FFFF`). Writes pass through to Bank `$00` SRAM (`RAM_CS0`), allowing the Monitor to copy/patch itself into RAM.
- **`RAM_EN_E000 = 1`:** Both reads and writes in `$00:E000–$00:FFFF` target Bank `$00` SRAM.
- **`MON_WP = 1`:** Inhibits `WEB` on any write to `$00:E000–$00:FFFF`, write-protecting the Monitor RAM image.

---

## 4. Bank `$00` I/O & Peripheral Decoding (`$00:A000–$00:AFFF`)

All I/O decoding is strictly gated by `bank_00` (`full_addr_hi == $00`), so I/O registers are **never mirrored** into Banks `$01–$FF`.

| Address Range | Access | Peripheral / Function | Control Signal |
|---|---|---|---|
| `$00:A000–$00:A03F` | Write | **Config Reg 1** (`RAM_EN_E000`, `MON_WP`) | Internal (`WEB` inhibited) |
| `$00:A040–$00:A07F` | Write | **Config Reg 2** (`FLASH_WR_EN`, `STEP_NMI_EN`, `BRK_TRAP_EN`, `SLOW_MODE_EN`) | Internal (`WEB` inhibited) |
| `$00:A080–$00:A0BF` | Read | **CH9350 Keyboard Buffer** | Internal (`kbd_data_oe`) |
| `$00:A0E0–$00:A0E7` | R/W | **SD Card SPI Controller** | Internal (`sd_data_oe`) |
| `$00:A800–$00:A83F` | R/W | **Primary VIA (U10)** | `VIA_CS_N` (`PIN_68`) |
| `$00:A840–$00:A87F` | R/W | **Teensy 4.1 FPU Co-Processor** (formerly VIA 2) | `T_CS_N` (`PIN_69`) |
| `$00:A900–$00:A9FF` | R/W | **Dual UART (`XR16M752`)** | `UART_CS` (`PIN_70`) |

### 4.1 Configuration Registers (Latched on `negedge sys_clk`, Cleared on Reset)

Config writes are valid in both Native and Emulation mode when `~sync_int & ~RWB & bank_00 & ~prog_active`:

- **Config Reg 1 (`$00:A000–$00:A03F`):**
  - `D[0]` — `RAM_EN_E000`: `0` = Read Flash `$20:E000–$20:FFFF` at `$00:E000–$00:FFFF`; `1` = Read Bank `$00` SRAM.
  - `D[1]` — `MON_WP`: `1` = Write-protect `$00:E000–$00:FFFF` SRAM (`WEB` inhibited).
- **Config Reg 2 (`$00:A040–$00:A07F`):**
  - `D[0]` — `FLASH_WR_EN`: `1` = Enable writes to Linear Flash (`$20:0000–$27:FFFF`).
  - `D[1]` — `STEP_NMI_EN`: `1` = Enable NMI single-step in `$0000–$9FFF`.
  - `D[2]` — `BRK_TRAP_EN`: `1` = Halt `SYS_PH2` on `BRK` (`$00`) opcode fetch.
  - `D[3]` — `SLOW_MODE_EN`: `1` = Switch to `1 Hz` clock in Emulation mode `$0000–$9FFF`.

---

## 5. Hardware Debugging: Single-Step, NMI Step & BRK Trap

### 5.1 Hardware Pulse Single-Step (`MODE_SEL` + `STEP_BTN`)

When `MODE_SEL = 1` (single-step DIP switch active), a 3-state sequencer (`STEP_IDLE` $\rightarrow$ `STEP_WAIT_RISE` $\rightarrow$ `STEP_PASS_HIGH`) gates `SYS_PH2` so that each rising edge on `STEP_BTN` passes exactly one full high pulse of `sys_clk_raw`. In legacy mode, `mem_bus_hold = mode_eff & legacy_mode & ~uart_sel` keeps `OEB` asserted between pulses so bus contents remain observable.

### 5.2 NMI Single-Step (`STEP_NMI_EN`)

When `step_en = 1`, every instruction fetch (`sync_int = VPA & VDA`) in user space (`$0000–$9FFF`) triggers a one-shot active-low `NMIB` pulse (`nmi_pulse`) synchronized to `negedge sys_clk`.

### 5.3 `BRK` Opcode Trap (`BRK_TRAP_EN`)

When `brk_trap_en = 1` and `flash_wr_en = 0`, fetching a `BRK` opcode (`D == 8'h00` during `sync_int`) sets `brk_halt_reg = 1`, immediately halting `SYS_PH2`. Pressing `STEP_BTN` (detected via `step_btn_sys_rise`) clears `brk_halt_reg` and resumes execution.

---

## 6. Bus Arbitration FSM (Teensy Flash Programming Handshake)

The CPLD supports external Flash programming (via the Teensy 4.1) using an open-collector request/grant handshake (`BUS_REQ_N` input on `PIN_43`, `BUS_ACK_N` output on `PIN_56`).

| State | Behavior |
|---|---|
| `PROG_RST_HOLD` | Entered on `rst_btn`; holds reset/tri-state for `63` `OSCIN` ticks (`~7.9 µs`) after `BUS_REQ_N` is released before entering `PROG_NORMAL`. |
| `PROG_NORMAL` | Normal 65C816 operation (`CPU_BE = 1`, `BUS_ACK_N = 1`). |
| `PROG_SAFE` | Entered when `BUS_REQ_N` asserts; halts `SYS_PH2`, sets `CPU_BE = 0`, drives `ROM_CS/OEB/WEB = 1` and `FLASH_A16..18 = 0` for `16` `OSCIN` ticks. |
| `PROG_TRI` | Tri-states `ROM_CS`, `OEB`, `WEB`, and `FLASH_A16..18` (`1'bz`) for `16` `OSCIN` ticks to guarantee zero bus contention. |
| `PROG_ACK` | Asserts `BUS_ACK_N = 0` while Flash lines remain tri-stated until `BUS_REQ_N` deasserts. |
| `PROG_RELEASE` | Deasserts `BUS_ACK_N = 1` and waits `32` `OSCIN` ticks before returning to `PROG_NORMAL`. |

---

## 7. CH9350 Keyboard UART Receiver (`$00:A080–$00:A0BF`)

- **Serial Parameters:** `115200` baud, 8N1, LSB-first, sampled on `8 MHz` `OSCIN` (`KBD_HALF_TICKS = 34` for start-bit centering, `KBD_FULL_TICKS = 69` per bit).
- **Clock-Domain Crossing (CDC):** Received bytes are latched into `kbd_payload_oscin` and transferred to the `sys_clk` domain via a 2-FF toggle/acknowledge handshake (`kbd_new_toggle` / `kbd_ack_toggle_cpu`).
- **CPU Interface:** Arriving bytes set `kbd_irq_flag` (asserting shared `IRQ4B_N`). Reading `$00:A080–$00:A0BF` drives `kbd_data_reg` onto `D[7:0]` (or `$FF` if no byte is pending) and clears `kbd_irq_flag`.
- **Software Driver & Protocol:** Decoded in Bank `$00` `MonitorROM` (`src/AIM-65-KBD.s`, `monitor_code`) with its 256-byte ring buffer and state in Bank `$00` SRAM (`$00:A500–$00:A61B`); see `Keyboard/CH9350_USB_Keyboard_Spec.md` for CH9350L frame parsing, `IRQ4B_N` buffering, and `J7` (`PIN_78`) wiring.

---

## 8. SD Card SPI Master Controller (`$00:A0E0–$00:A0E7`)

Implemented in `sd_spi_controller` using a **2-byte double-buffered architecture** (`tx_hold` + `tx_shift`, `rx_shift` + `rx_hold`) clocked in the **`8 MHz` `OSCIN` domain**, operating in **SPI Mode 0** (`CPOL = 0`, `CPHA = 0`, MSB-first) with back-to-back byte reload (zero `IDLE` gap) and **glitch-free `SYS_PH2` auto-wait** for high-speed streaming.

### 8.1 Register Map

| Offset | Address | Name | Read Behavior | Write Behavior |
|---|---|---|---|---|
| `+0` | `$00:A0E0` | `SD_DATA` | Pop `rx_hold` (`$FF` if empty) | Load `tx_hold` (sets `sd_error` if already full) |
| `+1` | `$00:A0E1` | `SD_STAT/CTL` | `[7] sd_irq, [6] tx_full, [5] rx_empty, [4] sd_busy, [3] sd_error, [2] cs_reg, [1] enable_reg, [0] tx_empty` | `[0] enable_reg, [1] cs_reg, [2\|3] clear sd_error, [4] flush hold regs & reset SPI FSM` |
| `+2` | `$00:A0E2` | `SD_CLK_DIV` | Read `{3'b000, clk_div_reg[4:0]}` | Set 5-bit SPI half-period divider (`0` = 4 MHz SCLK on 8 MHz `OSCIN`; reset default `9`) |
| `+3` | `$00:A0E3` | `SD_FIFO_COUNT` | `{3'b000, rx_hold_full, 3'b000, tx_hold_full}` | — |
| `+4..+5` | `$00:A0E4–$00:A0E5` | `SD_STREAM` | 16-bit stream window: pop `rx_hold` **and** auto-push `$FF` to `tx_hold`; stalls `SYS_PH2` via `sd_wait_hold` if `rx_hold` not ready | Push byte to `tx_hold`; stalls `SYS_PH2` via `sd_wait_hold` if `tx_hold` is full |

### 8.2 Glitch-Free `SYS_PH2` Auto-Wait (`$00:A0E4–$00:A0E5`)

During `SYS_PH2` low, the CPLD decodes `sd_stream_next` (Bank `$00` `$A0E4` or `$A0E5`, non-`SYNC`). If `sd_need_wait` is asserted (`sd_active & (rwb ? (~rx_hold_full & (sd_busy | tx_hold_full)) : tx_hold_full)`), `sd_wait_hold` stretches `SYS_PH2` low until the SPI transfer finishes and `sys_ph2_base` is low, allowing tight 16-bit `LDA $00A0E4` / `STA $00A0E4` block-transfer loops with zero polling overhead and zero runt clock pulses.

### 8.3 Interrupt Sharing (`IRQ4B_N`)

`IRQ4B_N` (`PIN_77`, active low) is shared between the keyboard receiver and the SD controller:
$$\text{IRQ4B\_N} = \neg\big((\text{kbd\_irq\_flag} \lor \text{rx\_hold\_full} \lor \text{sd\_error}) \land \neg\text{prog\_active}\big)$$

---

## 9. TQFP-100 Pinout Summary (`AIM65_CPLD.qsf`)

| Functional Group | Signals & Pin Assignments |
|---|---|
| **Clock** | `OSCIN` (`PIN_12`, Global Clock) |
| **CPU Status** | `VPA` (`1`), `VDA` (`2`), `RDY` (`3`), `RWB` (`4`), `E_FLAG` (`5`) |
| **Data Bus `D[7:0]`** | `D0` (`6`), `D1` (`7`), `D2` (`8`), `D3` (`15`), `D4` (`16`), `D5` (`17`), `D6` (`18`), `D7` (`19`) |
| **Address Bus `A0–A15`** | `A0` (`44`), `A1` (`47`), `A2` (`48`), `A3` (`49`), `A4` (`50`), `A5` (`51`), `A6` (`20`), `A7` (`21`), `A8` (`26`), `A9` (`27`), `A10` (`28`), `A11` (`29`), `A12` (`30`), `A13` (`33`), `A14` (`34`), `A15` (`35`) |
| **Controls & Arbitration** | `RST_REQ_N` (`36`), `STEP_BTN` (`38`), `MODE_SEL` (`40`), `CKSEL0` (`41`), `CKSEL1` (`42`), `BUS_REQ_N` (`43`), `BUS_ACK_N` (`56`) |
| **CPU Outputs** | `SYS_PH2` (`52`), `RESB` (`53`), `NMIB` (`54`), `CPU_BE` (`55`) |
| **Memory & Peripherals** | `OEB` (`57`), `WEB` (`58`), `ROM_CS` (`61`), `RAM_CS0` (`66`), `RAM_CS1` (`67`), `VIA_CS_N` (`68`), `T_CS_N` (`69`), `UART_CS` (`70`), `RAM_CS2_N` (`99`), `RAM_CS3_N` (`100`) |
| **High Address Lines** | `FLASH_A16` (`71`), `FLASH_A17` (`72`), `FLASH_A18` (`73`), `RAM_A16` (`74`), `RAM_A17` (`75`), `RAM_A18` (`76`) |
| **Bank Address `BA0–BA7`** | `BA0` (`82`), `BA1` (`83`), `BA2` (`84`), `BA3` (`85`), `BA4` (`86`), `BA5` (`87`), `BA6` (`89`), `BA7` (`91`) |
| **Keyboard, LED & SD SPI** | `IRQ4B_N` (`77`), `KBD_RX` (`78`), `Debug_LED_N` (`14`), `SD_CS_N` (`92`), `SD_CLK` (`95`), `SD_MISO` (`97`), `SD_MOSI` (`98`) |