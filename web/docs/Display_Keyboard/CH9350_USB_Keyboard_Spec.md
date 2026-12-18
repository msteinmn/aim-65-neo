# AIM-65 NEO Standalone USB Keyboard Specification (CH9350L + EPM570 CPLD + Bank $20)

## 1. Overview & System Architecture

This specification defines the standalone USB keyboard subsystem for the **AIM-65 NEO**, aligned with the **Rev D.0 Linear 2.5 MB CPLD Architecture** (`AIM65_control_4D` on Altera/Intel MAX II **`EPM570T100C5`**, `hdl/cpld/AIM65_CPLD.v`).

Paired with the on-board **RP2040 I2C-to-SPI VT100 Terminal Display** (`0x42`), the **CH9350L USB HID Host Module** (`J7`) turns the AIM-65 NEO into a self-contained standalone computer under both **Monitor / SD-DOS** (multiplexed in parallel with `UART Channel A` `$00:A900`) and **FUZIX 0.5** (independent on-demand `/dev/tty5` console sharing the exact `$00:A500–$00:A61B` Bank `$00` SRAM buffer).

    USB Keyboard ──► CH9350L Module (J7, 5V VBUS, 3.3V TTL UART @ 115,200 8N1)
                        │
                        ▼  KBD_RX (CPLD PIN_78, 8 MHz OSCIN oversampled UART)
                     MAX II EPM570T100C5 CPLD ($00:A080-$00:A0BF, 1-byte buffer + IRQ4B_N PIN_77)
                        │
                        ▼  IRQ-driven byte capture (or tight burst drain) -> 256-byte Bank $00 SRAM ring ($00:A500-$00:A61B)
                     Bank $00 Keyboard Driver (src/AIM-65-KBD.s in MonitorROM, $00:A500-$00:A61B state/ring)
                        ├── Drains CH9350 frames ──► HID-to-ASCII + ANSI Arrow Queue (KBD_Q)
                        └── Multiplexes with UART_A ($00:A900)
                                │
                                ▼
                     Monitor GETTTY / GETKY (resident in Bank $00 MonitorROM)
                     FUZIX /dev/tty5 (neo_console.c in Bank $27 XIP, 1024-byte KernelHighRam RX ring + shared $00:A500-$00:A61B state)

---

## 2. Alignment with CPLD Hardware (`AIM65_CPLD.v` & `AIM65_CPLD.qsf`)

### 2.1 CPLD Resource & Register Reality (`EPM570T100C5`)
Per `aim_65_neo_cpld_architecture_capabilities_specification.md` (Rev D.0):
* **Device & Utilization:** Altera MAX II `EPM570T100C5` (TQFP-100) at **`550 / 570` Logic Elements (`96%`)** and **`72 / 76` I/O pins (`95%`)**. **Zero CPLD logic changes are required (or desirable)**—all frame parsing and HID translation live in 65C816 Bank `$20` Flash (`monitor_api_far`).
* **UART Receiver Timing (Section 6 of `AIM65_CPLD.v`):**
  * Sampled on global `8.000 MHz` `OSCIN` (`PIN_12`) through a 2-FF synchronizer (`kbd_rx_sync`, reset to `2'b11`).
  * `115,200` bps 8N1, LSB-first: `KBD_HALF_TICKS = 34` (`4.25 µs` start-bit center), `KBD_FULL_TICKS = 69` (`8.625 µs/bit`, `115,942` effective baud, `+0.64%` error—well inside UART tolerance).
  * Clock-Domain Crossing (CDC): `kbd_payload_oscin` crosses into `negedge sys_clk` via 2-FF toggle handshake (`kbd_new_toggle` / `kbd_ack_toggle_cpu`), latching `kbd_data_reg` and setting `kbd_irq_flag <= 1'b1`.
* **CPU Read Window (`$00:A080–$00:A0BF`, Bank `$00` Only):**
  * Decoded by `blk_kbd = page_a0xx & A7 & ~A6` (`io_region` gated by `bank_00`).
  * `kbd_data_out = kbd_irq_flag ? kbd_data_reg : 8'hFF;`
  * Any read in `$00:A080–$00:A0BF` (`KBD_READ = $00A080`) returns the latched byte (or `$FF` if `kbd_irq_flag == 0`) and clears `kbd_irq_flag <= 1'b0` on `negedge sys_clk`.
* **Shared Interrupt Output (`IRQ4B_N`, `PIN_77`):**
  * `IRQ4B_N = ((kbd_irq_flag | sd_irq_flag) && !prog_active) ? 1'b0 : 1'b1;`
  * Shared between the CH9350 receiver (`kbd_irq_flag`) and `sd_spi_controller` (`sd_irq = (!rx_empty) | sd_error`). Note that `AIM-65-SD-DOS.s` uses polling (`$00:A0E1` / `$00:A0E4`), so `sd_irq` is only non-zero during active SD SPI transfers.

### 2.2 Finalized Rev B `J7` Header Pinout & CH9350L Module Selection
`J7` is a standard 5-pin `2.54 mm` (`0.1"`) male header wired to match `AIM65_CPLD.qsf` (`PIN_78 = KBD_RX`, `PIN_77 = IRQ4B_N` -> CPU `IRQB`):

| `J7` Pin | AIM-65 NEO Signal | Connects to CH9350L Module | Notes |
|---|---|---|---|
| **Pin 1** | `5V` | `5V` / `VIN5` | Powers CH9350L internal 3.3V regulator and USB keyboard 5V `VBUS` |
| **Pin 2** | `KBD_RCV` (`IO2_78` + `R153` `10 kΩ` pull-up to `3V3`) | Module **`TXD`** | 3.3V CMOS serial HID output (`115,200` 8N1) into CPLD `PIN_78` (`KBD_RX`); `R153` holds line HIGH (`MARK`) when unplugged |
| **Pin 3** | `IO2_81` (optional `KBD_TX`, `TP35`) | Module **`RXD`** (or leave disconnected) | Spare CPLD pin (`PIN_81`) for optional future status/LED commands to CH9350L |
| **Pin 4** | `NC` (`X`) | Leave unconnected (`RST` / `3V3` / `STATE`) | **Never pull `RST` HIGH:** CH9350L `RST` is **active-HIGH** with an internal pull-down; leaving Pin 4 `NC` is safe across all module variants |
| **Pin 5** | `GND` | `GND` | Common ground |

#### Hardware Integration & Module Buying Guidelines
1. **Use a 4-wire Dupont cable (`5V`, `TXD -> J7.2`, `RXD -> J7.3` optional, `GND -> J7.5`):** Third-party CH9350L breakout boards do not share a single header pin order (some swap `TXD`/`RXD` or use a 4-pin header), and the USB-A receptacle is best mounted at the board edge or enclosure panel. A short flying jumper harness adapts to any vendor's silkscreen without PCB respins.
2. **Select a breakout with DIP switches or `SEL`/`S1`/`S0` strap pads:** Choose a CH9350L board (e.g., WCH CH9350L EVB, AliExpress 4-DIP CH9350L USB Host module, or Kamami `KAmod USB HID Extender`) that exposes the mode straps so it can be set to **Lower Computer Mode (`SEL = 1`, <= 3.6V!) + State 2 (`S1:S0 = 10`)** for clean 11-byte fixed keyboard frames (`57 AB 01 ...`) with zero heartbeat traffic. (The Bank `$20` driver also supports factory-default State 0/1 `0x88`/`0x83` frames automatically.)

---

## 3. WCH CH9350L Serial HID Protocol

The WCH **CH9350L** operates in **Lower Computer Mode** (`SEL = 1`) at **`115,200` bps, 8N1** (3.3V TTL logic; `5V` on `J7` Pin 1 powers USB `VBUS`).

### 3.1 Supported Frame Formats
Our Bank `$20` parser supports **both** CH9350L strap modes out of the box so any off-the-shelf CH9350 module works without soldering strap pads:

1. **State 2 / 3 / 4 Fixed 11-Byte Frame (Recommended Strap Setting):**
   * `0x57  0xAB  0x01  [Mod]  [0x00]  [Key0]  [Key1]  [Key2]  [Key3]  [Key4]  [Key5]`
   * No periodic `0x82` heartbeat frames; zero `0xFF` bytes ever appear in valid keyboard frames (HID keyboard usage codes are `0x00..0xE7`), completely avoiding the `$FF` empty-buffer sentinel ambiguity on `$00:A080`.

2. **State 0 / 1 Variable-Length Frame (Factory Default Straps):**
   * **Status Heartbeat (4 bytes, ignored by parser):** `0x57  0xAB  0x82  [Status]`
   * **HID Data Frame (`0x88` or `0x83`):**
     `0x57  0xAB  [0x88|0x83]  [Len]  [DevKind]  [Mod]  [0x00]  [Key0..Key5]  [Seq]  [Checksum]`
   * Parser checks `(DevKind & 0x30) == 0x10` (Keyboard endpoint; mouse/consumer endpoints are discarded) and extracts `[Mod]` + `[Key0..Key5]` as soon as the 8-byte boot report body arrives (ignoring `[Checksum]`, which safely sidesteps the rare case where `Checksum == 0xFF`).

---

## 4. Handling Back-to-Back 115,200 bps Bursts (1-Byte CPLD Buffer)

Because `kbd_data_reg` in `AIM65_CPLD.v` is a 1-byte register and CH9350L transmits 11-byte frames back-to-back (`86.8 µs` per byte, `~955 µs` total frame duration):

### 4.1 Primary Mechanism: `IRQ4B_N` Capture in `IRQV3` & `IRQV3_EMU`
In `src/AIM-65-Monitor-RevB.s`, both `IRQV3` (Native Mode) and `IRQV3_EMU` (Emulation Mode, used by BASIC/Forth/Assembler/Pascal/PL65) currently check VIA `IFR` Bit 1 (`CA1` SD Card Detect) and then dispatch or `RTI`.
* Adding a fast check of `$00:A080` (`LDA long:KBD_READ` / `CMP #$FF` / `BEQ ...`) inside `IRQV3` and `IRQV3_EMU` (only when `SD_STAT_CTL` `$00:A0E1` is idle or unconditionally since `$00:A080` is independent of SD FIFOs!) captures every incoming CH9350 UART byte in **`< 10 µs`**—over `8×` faster than the `86.8 µs` byte period—and pushes it into a **256-byte raw ring buffer and driver state in Bank `$00` SRAM (`$00:A500–$00:A61B`)**.
* Even while the CPU is busy mirroring characters over I2C (`~430 µs`) or running BASIC/MicroPython loops, **zero CH9350 bytes are ever dropped**.
* *(Note on `SEI` sections: Only `CALYPSI_FLASH_BURN` masks interrupts with `SEI`, during which the user is not typing.)*

### 4.2 Fallback Burst-Drain in `GETKY_FAR` (If `IRQ4B_N` Is Masked by User Code)
If user code runs with `SEI` (interrupts masked) while polling `GETTTY`/`GETKY`:
* The moment `GETKY_FAR` sees a `0x57` frame header at `$00:A080`, it stays in a bounded ~1.2 ms byte-capture window (polling `$00:A080` with a short timeout counter > `100 µs` inter-byte gap) to slurp all remaining bytes of that CH9350 packet before decoding it. This guarantees reliable keystrokes **both** with interrupts enabled (`CLI`) and with interrupts disabled (`SEI`)!

---

## 5. Zero-ROM-Growth Bank `$00` / Bank `$20` Software Design

### 5.1 Saving ~30+ Bytes in `MonitorROM` (`$00E000–$00FFFF`)
In `src/AIM-65-Monitor-RevB.s`, `GETTTY` (22 bytes) and `GETKY` (26 bytes) are replaced by 5-byte `JSL` trampolines:

    GETTTY:     JSL GETTTY_FAR
                RTS

    GETKY:      JSL GETKY_FAR
                RTS

And the 12-byte `KBD_IRQ_CAPTURE` hook in `IRQV3` / `IRQV3_EMU` calls `JSL KBD_IRQ_FAR`, resulting in a **net reduction** in `MonitorROM` usage while placing the entire CH9350 parser and 256-byte HID lookup tables in `Bank20_MonitorAPI` (`monitor_api_far`, `$20:8000–$20:8FFF`).

### 5.2 State Storage (Bank `$1F` `System_BSS` or `MONRAM`)
To keep `MONRAM` (`$00:A400–$00:A4FF`) clean and uncluttered, keyboard driver state resides in dedicated bytes in `MONRAM+0xEF..0xFE` (16 bytes) + a 256-byte raw UART ring buffer in `Bank $1F` (`sd_dos_bss`):
* `KBD_RAW_HEAD` / `KBD_RAW_TAIL` + `KBD_RAW_BUF[256]` + `KBD_REPORT_BUF[8]` (raw CH9350 UART bytes captured by ISR or `GETKY_FAR`).
* `KBD_FSM_STATE`, `KBD_PKT_LEN`, `KBD_PKT_IDX`, `KBD_DEV_KIND`.
* `KBD_MODS` (Shift/Ctrl/Alt), `KBD_CAPS` (CapsLock toggle), `KBD_PREV_KEYS[6]` (6KRO rollover diffing).
* `KBD_ASCII_Q[4]`, `KBD_ASCII_LEN` (drains multi-byte VT100 sequences like `ESC [ A/B/C/D`).

### 5.3 HID-to-ASCII & Control Mapping (US-QWERTY Default)
* **Letters (`0x04..0x1D`):** `'a'..'z'`, XORed with `0x20` when `(Shift ^ CapsLock) == 1`; masked with `0x1F` (`0x01..0x1A`) when `Ctrl` is held (`Ctrl-C` -> `0x03`).
* **Digits & Symbols (`0x1E..0x38`):** Full US-QWERTY unshifted and shifted lookup tables (`1..0`, `!..)`, `-/_`, `=/+`, `[/ {`, `]/}`, `\/|`, `;/:`, `'/"`, `` ` / ~ ``, `,</`, `./>`, `//?`).
* **Editing & Navigation Keys:**
  * `Enter` (`0x28`) / Keypad `Enter` (`0x58`) -> `0x0D` (`CR`)
  * `Escape` (`0x29`) -> `0x1B` (`ESCAPE`)
  * `Backspace` (`0x2A`) -> `0x08` (`BS`)
  * `Tab` (`0x2B`) -> `0x09` (`TAB`)
  * `Space` (`0x2C`) -> `0x20`
  * `Delete` (`0x4C`) -> `0x7F` (`DEL`)
  * `Up / Down / Right / Left` (`0x52 / 0x51 / 0x4F / 0x50`) -> `1B 5B 41 / 42 / 43 / 44` (`ESC [ A/B/C/D`)

### 5.4 FUZIX 0.5 Integration (`/dev/tty5`, Shared `$00:A500–$00:A61B` SRAM & `IRQ4B` Transitions)

Under **FUZIX 0.5**, `fuzix/platform-neo/neo_console.c` (compiled into Flash Bank `$27` XIP `FlashCode`) reuses `$00:A500–$00:A61B` for shared parser/CapsLock state while capturing incoming CH9350 bytes into a **1024-byte Bank `$00` `KernelHighRam` RX ring** (`neo_kbd_rx_buf[1024]`, `neo_kbd_rx_head`, `neo_kbd_rx_tail`) alongside FUZIX's TTY rings (`tbuf1..tbuf5`) and NEO-MUX state:

* **Cross-OS Buffer Preservation (SD-DOS <-> FUZIX):** Leaving `$00:A400–$00:A4FF` (`MONRAM`/`DISP_EN`) and `$00:A500–$00:A61B` (CH9350 state) free of FUZIX TTY/MUX buffers eliminates cross-OS corruption on reboot (including headless boards without an RP2040 LCD) and preserves CapsLock state (`KBD_FLAGS` bit 0) across SD-DOS -> FUZIX boot.
* **Level-Sensitive `IRQ4B` & 1-Byte CPLD Latch Handling Across All Boundaries:** Because `$00:A080` is a 1-byte latch with no CPLD interrupt mask bit (`86.8 µs` = ~347 cycles/byte @ 4 MHz):
  1. **SD-DOS -> FUZIX (`pagemap_init()` before `fuzix_main()` calls `ei()`):** `neo_console_reset_kbd(1U)` drains `$00:A080` until `0xFF`, resets `$A600..$A61B` and `neo_kbd_rx_head`/`tail`, and sets `neo_kbd_present` (exiting early on 16 consecutive `0x00` reads when no CH9350 latch is attached).
  2. **Two-Level Soft-Masked `di()` & 31-Cycle Fast-Path ISR (`lowlevel.s`):** Kernel `di()` sets `neo_kern_masked = 1` and masks VIA Timer 1 (`$40 -> $A80E`) while preserving CPU `I=0`. On any `IRQ4B`, `interrupt_handler` reads `$00:A080` into `neo_kbd_rx_buf[1024]` in ~31 cycles and returns via fast `RTI` if `neo_kern_masked == 1` (triggering a full burst drain if `>= 768` bytes queue while unmasked). Hard-`sei` critical paths (`neosd.c` SD SPI loops and 24-byte chunked `MVN` transfers in `tricks.s`) invoke `neo_kbd_poll_fast()` when `neo_kbd_present == 1`. `neo_kbd_poll()` parses both State 2/3/4 (`0x01`) and State 0/1 (`0x88`/`0x83`/`0x82`) frames (plus `Ctrl-[` / `Ctrl-\` / `Ctrl-]`).
  3. **FUZIX -> Monitor (`plt_reboot()` -> `_b0_hard_reset`):** `neo_console_shutdown()` resets `$A600..$A61B` and drains `$00:A080`, and `_b0_hard_reset` (`crt0.s`) sets `DBR = $00`, clears VIA IER/IFR (`$A80E`/`$A80D = $7F`), and drains `$00:A080` until `0xFF` before restoring the Monitor Flash overlay.
* **Early Boot & On-Demand `/dev/tty5` Spawning:** Keystrokes before `/init` starts feed `/dev/tty1` (`bootdev:`). Once multi-user `/init` is running, the first CH9350 keypress sets `neo_tty5_active = 1`, raises carrier on minor `5`, and sends `SIGUSR1` to PID 1 to spawn `05:123:ondemand:getty -h /dev/tty5` lazily; logging out (`neo_tty_close(5)`) drops carrier and returns the 64 KiB user bank to the free pool.

---

## 6. Phased Implementation Plan

| Phase | Scope | Deliverables & Verification |
|---|---|---|
| **Phase 1: Verilog & Schematic Audit** *(Done)* | `AIM65_CPLD.v`, `.qsf`, `J7` | Verified `EPM570T100C5` (550/570 LEs), `115,200` 8N1 receiver at `$00:A080–$00:A0BF` (`PIN_78` = `KBD_RX`, `PIN_77` = `IRQ4B_N`), 1-byte buffer + `$FF` empty return. Flagged `J7` Pin 2 (`IO2_78`) vs. Pin 3 (`R153` `KBD_RCV`) schematic fix. |
| **Phase 2: Simulator CH9350 HAL** *(Done)* | `aim65_neo_sim/hal/neo/ch9350_kbd.py`, `__init__.py`, `__main__.py`, `testing/harness.py` | Added `CH9350KeyboardDevice` at `$00:A080–$00:A0BF` with `IRQ4B` wiring into `cpu.irq_check` and State 2/3/4 (`0x01`) + State 0/1 (`0x88`/`0x82`) frame helpers. |
| **Phase 3: Bank `$20` Driver & Monitor Hooks** *(Done)* | `src/AIM-65-KBD.s`, `src/AIM-65-Monitor-RevB.s`, `src/AIM-65-UART.s`, `Makefile` | Replaced `GETTTY`/`GETKY` with 5-byte `JSL` trampolines; hooked `KBD_IRQ_CAPTURE_FAR` into `IRQV3`/`IRQV3_EMU` (preserving 16-bit `C`/`X`/`Y` and `IRQV4_FAR` chaining); implemented 256-byte Bank `$1F` ring buffer, dual-mode CH9350 parser, and US-QWERTY/ANSI arrow translator in `monitor_api_far`. |
| **Phase 4: Automated `pytest` Suite** *(Done)* | `tests/test_ch9350_keyboard.py` | Added and passed 6 HAL & full-system 65C816 tests covering absent CH9350 (`$FF`), State 0/1 heartbeats without keyboard, State 2/3/4 and State 0/1 Monitor commands, and `IRQV4_FAR` chaining. |
| **Phase 4B: FUZIX `/dev/tty5` Driver** *(Done & Verified)* | `fuzix/platform-neo/neo_console.c`, `devtty.c`, `main.c`, `devices.c`, `neosd.c`, `tricks.s`, `lowlevel.s`, `crt0.s`, `mk_sdcard.py`, `tests/test_fuzix_tty5.py` | Bank `$27` XIP CH9350 driver with 1024-byte `KernelHighRam` RX ring, `pagemap_init()` `neo_kbd_present` probe/drain before `ei()`, `I=0` soft-masked `di()` 31-cycle fast-path ISR, `neo_kbd_poll_fast()` in SD/MVN loops, early `bootdev:` input, on-demand `SIGUSR1` `/dev/tty5` spawning + bank reclamation, and cycle-accurate 1-byte CPLD timing verification. |
| **Phase 5: Rev B Hardware Bring-Up** | Rev B PCB | Fix `J7` `R153` pull-up onto `PIN_78` (`KBD_RX`); verify standalone Monitor and FUZIX `/dev/tty5` boot + typing on USB keyboard (`J7`) with output on RP2040 SPI TFT (`0x42`) and `UART_A` unplugged. |
