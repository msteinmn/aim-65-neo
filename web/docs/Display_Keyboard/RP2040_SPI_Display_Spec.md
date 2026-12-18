# AIM-65 NEO On-Board SPI Alphanumeric Terminal Display Specification

## 1. Overview & System Architecture

> **Memory & Bank `$00` Alignment:** Bank `$00` peripheral decoding (`$00:A000–$00:AFFF`, `A13`) and the CH9350 keyboard driver/ring (`$00:A500–$00:A61B`) are resident in Bank `$00`.

This specification defines an alphanumeric terminal display for the **AIM-65 NEO** that mirrors the Monitor / SD-DOS primary serial console (`UART Channel A` / USB bridge) in parallel and serves as an independent **80×24 VT100 standalone local console (`/dev/tty5`)** under **FUZIX 0.5** (paired with the CH9350L USB keyboard), without consuming a UART channel or VIA port.

The **Adafruit Feather RP2040 with USB Type A Host**—already present on the board as the on-board CPLD JTAG programmer—acts as a dedicated **I2C-to-SPI Smart Terminal Controller**:

    W65C816S CPU (Monitor OUTPUT / SD-DOS / FUZIX /dev/tty5 / MicroPython)
       │
       ├──► XR68M752 Channel A ($00:A900) ──► MCP2200T USB Bridge ──► Host Terminal
       │
       └──► XR68M752 Channel B ($00:A908) ──► SC18IM704PWJ (I2C Master, 115,200 bps)
                                                  │
                                           3.3V I2C Bus (400 kHz)
                                            ├──► DS3231MZ RTC      (7-bit addr 0x68)
                                            └──► Feather RP2040    (7-bit addr 0x42, I2C Slave)
                                                      │
                                               SPI1 + DMA (24–40 MHz)
                                                      │
                                               SPI TFT LCD (320×240 or 480×320)

### Design Goals
* **Zero Bus Contention:** `SC18IM704PWJ` (`U14`) remains the sole I2C Master. The RP2040 operates strictly as an I2C Slave (`0x42`), coexisting cleanly with the `DS3231MZ` RTC (`0x68`).
* **Parallel Monitor Output:** Every character sent to `UART Channel A` via Monitor `OUTPUT` is mirrored to the RP2040 display when display mirroring is enabled.
* **Non-Blocking Fault Tolerance:** If the RP2040 is unpowered, in bootloader mode, or NACKs on I2C, the Monitor must not hang `UART Channel A`.
* **Full CPLD Programmer Coexistence:** The RP2040's DirtyJTAG v2 CPLD programmer (`GPIO4/5/6/9`) continues to function normally; JTAG pins remain Hi-Z whenever idle.

---

## 2. Hardware & Pin Allocation

### 2.1 Adafruit Feather RP2040 USB Host Pinout
All three subsystems (JTAG, I2C Slave, SPI LCD) map cleanly onto non-overlapping Feather pins:

| Subsystem | Feather Pin | RP2040 GPIO | Signal | Notes |
|---|---|---|---|---|
| **I2C Slave** | `SDA` | `GPIO2` | `I2C1_SDA` | Connects to 3.3V `SDA` bus (`U14` Pin 1 / `U12` Pin 7) |
| **I2C Slave** | `SCL` | `GPIO3` | `I2C1_SCL` | Connects to 3.3V `SCL` bus (`U14` Pin 2 / `U12` Pin 8) |
| **SPI LCD** | `SCK` | `GPIO14` | `SPI1_SCK` | Hardware SPI clock (24–40 MHz) |
| **SPI LCD** | `MO` | `GPIO15` | `SPI1_TX` | `MOSI` to LCD |
| **SPI LCD** | `MI` | `GPIO8` | `SPI1_RX` | `MISO` from LCD (optional for write-only TFTs) |
| **SPI LCD** | `D10` | `GPIO10` | `LCD_CS_N` | Active-low LCD chip select |
| **SPI LCD** | `D11` | `GPIO11` | `LCD_DC` | Data/Command select |
| **SPI LCD** | `D12` | `GPIO12` | `LCD_RST_N` | Active-low LCD reset |
| **SPI LCD** | `D13` | `GPIO13` | `LCD_BL` | Backlight enable / PWM |
| **CPLD JTAG** | `D4/D5/D6/D9` | `GPIO4/5/6/9` | `TMS/TDI/TCK/TDO` | Hi-Z when idle (DirtyJTAG v2) |
| **Reserved** | — | `GPIO16–18` | USB-A Host | Untouched |

### 2.2 Schematic Pre-Flight Notes
1. **`U14` (`SC18IM704PWJ`) Pin 4 (`RESET#`):** Must not be left floating. Tie to `RESB` (preferred, so system reset clears stuck I2C transactions) or pull up to `3V3` via 10 kΩ.
2. **I2C Pull-Ups (400 kHz Fast Mode):** With `R123`/`R124` (10 kΩ) in parallel with `R159`/`R161` (4.7 kΩ), effective pull-up is ~3.2 kΩ (ideal for 400 kHz). If `J13`'s level shifter (`R159`/`R161`) is left unpopulated, reduce `R123`/`R124` to `2.2 kΩ–4.7 kΩ`.

---

## 3. Transport Layer & Performance Budget

### 3.1 UART Channel B & SC18IM704 Speed Upgrade
At the legacy 9600 baud setting with single-byte `'S' Addr 1 Data 'P'` framing, throughput is limited to ~192 chars/sec (~10 s per 80×24 screen). Upgrading the link removes this bottleneck:

1. **Boot at 9600 bps:** `SC18IM704` always resets to 9600 bps and emits `"OK"`. `INIT_UART` flushes `"OK"` using the fixed `FLUSH_B_RX` routine.
2. **Switch to 115,200 bps:** `INIT_UART` writes `SC18IM704` `BRG0` (`0x00`) and `BRG1` (`0x01`) for 115,200 bps (`7.3728 MHz` internal clock: `BRG = (7372800 / 115200) - 16 = 48 = 0x0030`), then updates `XR68M752` Channel B `DLL = 4`, `DLM = 0` (`7.3728 MHz / (16 × 4) = 115,200 bps`).
3. **Set I2C Clock to 400 kHz:** Write `SC18IM704` `I2CCLKL` (`0x07`) = `0x0A`, `I2CCLKH` (`0x08`) = `0x09` (`7.3728 MHz / 19 ≈ 388 kHz`, strictly within 400 kHz Fast Mode spec). Both `DS3231MZ` and RP2040 support 400 kHz.

### 3.2 Expected Throughput
| Mode | UART B Baud | Framing | Effective Rate | 80×24 Screen (1,920 chars) |
|---|---|---|---|---|
| Legacy | 9,600 bps | 1 byte/frame | ~192 chars/s | ~10.0 s |
| Upgraded (Single-Char) | 115,200 bps | 1 byte/frame | ~2,300 chars/s | ~0.83 s |
| Upgraded (Burst 16–32 B) | 115,200 bps | 16–32 bytes/frame | ~9,500 chars/s | ~0.20 s |

---

## 4. I2C Slave Protocol (Address `0x42`)

The RP2040 listens on 7-bit I2C address **`0x42`** (8-bit write address **`0x84`**, read address **`0x85`**).

* **Raw Stream Default:** Any byte written to `0x42` is appended directly to the RP2040 terminal input ring buffer as standard ASCII / VT100 text. No register prefix is required for normal character output.
* **Supported Control Characters & Escape Sequences:**
  * `0x08` (`BS`): Move cursor left 1 cell (Monitor `ERASE_ONE` sends `BS`, `' '`, `BS`).
  * `0x09` (`TAB`): Advance to next 8-column tab stop.
  * `0x0A` (`LF`): Move down 1 row; trigger hardware vertical scroll on bottom row.
  * `0x0D` (`CR`): Return cursor to column 0.
  * `0x0C` (`FF`): Clear screen and home cursor.
  * Minimal ANSI/VT100 CSI subset: `ESC [ 2 J` (clear screen), `ESC [ H` / `ESC [ r ; c H` (cursor position), `ESC [ K` (clear to end of line).
* **Optional Status Read (`0x85`, 1 byte):** Returns `[7:0]` = free space in RP2040 RX ring buffer (in 16-byte units, `0x00` = full, `0xFF` = ready).

---

## 5. Monitor Parallel Output Integration (65816 Side)

1. **Display Mirror Flag:** Reserve a RAM flag bit (e.g., `DISP_EN`, default `1` if RP2040 ACKs at boot, or `0` if absent/NACKed).
2. **Boot Probe:** At the end of `INIT_UART`, send a 1-byte probe (e.g., `0x0C` Form Feed) to `0x42` and read `SC18IM704` `I2CSTAT` (`0x0A`). If `I2CSTAT == 0xF0` (`OK`), set `DISP_EN = 1`; otherwise clear `DISP_EN = 0` so systems without a display incur zero overhead.
3. **Hook in `OUTPUT`:** After writing the character to `UART Channel A`, check `DISP_EN`.
   * **Phase 2 (Immediate):** Call `I2C_WRITE_BYTE` with `X = $42` (~430 µs/char at 115,200 bps).
   * **Phase 2B (Optional Burst Buffer):** Buffer characters in a 16-byte RAM FIFO and flush via `I2C_WRITE_BUF` on `\r`, `\n`, buffer-full, or before `INALL` waits for a keypress—cutting I2C framing overhead by >4×.
4. **RTC Safety:** `AIM-65-RTC.s` (`RTC_READ_REG` / `RTC_WRITE_REG`) and `machine_i2c_neo.c` already use complete `'S' ... 'P'` frames on Channel B. Because `OUTPUT` and RTC calls are not re-entrant on the single-threaded Monitor, transactions never interleave.

### 5.1 FUZIX 0.5 Standalone Console Integration (`/dev/tty5`)

Under **FUZIX 0.5**, the RP2040 display is driven as an independent **80×24 VT100 local terminal (`/dev/tty5`)** by `fuzix/platform-neo/neo_console.c` (compiled directly into Flash Bank `$27` XIP `FlashCode` alongside the kernel, leaving UART Channel A / NEO-MUX v1 strictly on `/dev/tty1`–`/dev/tty4`):

1. **Shared `DISP_EN` Flag (`$00:A4EE`) & Bounded Boot Probe:** FUZIX leaves `$00:A400..$00:A4FF` (`MONRAM`) untouched. After `pagemap_init()` probes the CH9350 and drains `IRQ4B` before `ei()`, `device_init()` calls `neo_console_init()` to run a bounded atomic SC18IM704 probe (`'S', $84, $01, $0C, 'P'` + `'R', $0A, 'P'`). If `I2CSTAT == $F0`, it sets `DISP_EN = 1` and logs `Console: /dev/tty5 (RP2040 80x24 LCD + CH9350 kbd)`; if absent (`$F1` NACK) or timed out, it sets `DISP_EN = 0` so LCD calls become instant no-ops.
2. **16-Byte Burst Framing (`~9,500 chars/s`):** `neo_lcd_putc()` buffers characters in a 32-byte RAM FIFO and flushes up to 16 bytes per SC18IM704 `'S', $84, len, data..., 'P'` frame (fitting inside the XR68M752 64-byte TX FIFO) on `\r`, `\n`, `0x0C`, 16-byte threshold, or 100 Hz tick.
3. **Preemptive RTC & CH9350 Coexistence:** Unlike the single-threaded Monitor, FUZIX runs a 100 Hz VIA Timer 1 scheduler and `/dev/rtc` reads (`neo_rtc_read_reg()` / `neo_rtc_write_reg()`). Every complete SC18IM704 `'S' ... 'P'` display burst executes under two-level soft-masked `di()`/`irqrestore()` (masking VIA Timer 1 via `neo_kern_masked` while leaving CPU `I=0`), so DS3231M RTC (`$68`) and RP2040 LCD (`$42`) transactions never interleave on UART Channel B while the 31-cycle CH9350 `IRQ4B` fast-path ISR still captures keystrokes without overruns.
4. **Boot-Time Tee & On-Demand 80×24 Session:** Before `/dev/tty5` is activated, `kputchar()` mirrors kernel boot messages and panics to the RP2040 LCD. Once the first CH9350 keypress wakes `/dev/tty5` via `SIGUSR1` (`05:123:ondemand:getty -h /dev/tty5`), the LCD switches to an independent `80×24` `vt100` login session (matching `Vt100Grid<80, 24>`), and flushes cleanly in `neo_tty_close(5)` and `plt_reboot()`.

---

## 6. RP2040 Dual-Core Firmware Architecture

The Feather RP2040 runs both the **DirtyJTAG v2 CPLD programmer** and the **SPI LCD Terminal** concurrently using its two Cortex-M0+ cores:

* **Core 0 (Communications & JTAG):**
  * Runs `TinyUSB` + `djtag::Engine` (`firmware/rp2040_jtag/djtag_core.h`) for on-board CPLD programming (JTAG pins stay Hi-Z whenever idle).
  * Runs `Wire1` (`GPIO2`/`GPIO3`) in **I2C Slave Mode** at address `0x42`.
  * `onReceive(int count)` ISR copies incoming bytes into a lock-free **4 KB SPSC ring buffer** in SRAM (zero blocking, < 5 µs ISR latency).
* **Core 1 (Terminal Emulation & SPI DMA Renderer):**
  * Drains the 4 KB ring buffer and runs the ASCII/VT100 state machine against an in-RAM character cell grid (e.g., `80×24` = 1,920 bytes for 480×320 with a 6×12 font, or `53×24` / `40×25` for 320×240 with a 6×10 or 8×8 font).
  * Marks modified cells dirty and blits only dirty glyphs to the SPI LCD over `SPI1` (`GPIO14/15/8`) using DMA.
  * Uses the LCD controller's **Hardware Vertical Scrolling** (`VSCRDEF` / `VSCRSADD` on ILI9341/ST7789/ILI9488) so newlines scroll in < 3 ms with zero full-screen flicker.

---

## 7. Phased Implementation Plan

| Phase | Scope | Deliverables & Verification |
|---|---|---|
| **Phase 1: UART B & SC18IM704 Fixes** *(Done)* | `include/AIM-65-Monitor-RevB-equates.h`, `src/AIM-65-UART.s` | Fixed `FLUSH_B_FAR` `LDY #REG_LSR` loop bug; moved `INIT_UART_FAR` to Bank `$20` (`monitor_api_far`) via 5-byte `JSL/RTS` trampoline; upgraded UART B + `SC18IM704` to 115,200 bps (`DLL=4`, `BRG0=$30`) and 388 kHz I2C (`I2CCLKL=$0A`, `I2CCLKH=$09`); made `I2C_WRITE_BYTE` stack-safe with 7-bit addressing (`0x42`). |
| **Phase 2: Monitor Parallel Output** *(Done)* | `src/AIM-65-Monitor-RevB.s`, `src/AIM-65-UART.s` | Added `DISP_EN` (`MONRAM+0xEE`), boot-time `0x42` probe (`0x0C` Form Feed + `I2CSTAT == $F0`), and parallel mirror hook in `OUTPUT`/`OUTTTY`. *(Optional Phase 2B: 16-byte burst buffer `I2C_WRITE_BUF`.)* |
| **Phase 3: RP2040 I2C Slave + Coexistence** *(Done)* | `firmware/rp2040_jtag/term_ring.h`, `rp2040_jtag.ino` | Added `Wire1` slave (`0x42`, `GPIO2`/`GPIO3`) + lock-free 4 KB SPSC `term::RingBuffer<4096>` on Core 0 alongside `djtag::Engine` with `free_units_16()` status read (`0x85`) and Hi-Z JTAG safety verified. |
| **Phase 4: SPI LCD & VT100 Engine** *(Done)* | `firmware/rp2040_jtag/term_vt100.h`, `spi_tft_dma.h`, `rp2040_jtag.ino` | Implemented 80×24 ring-scrolled `Vt100Grid` (6×12 font, `BS`/`TAB`/`LF`/`FF`/`CR`, ANSI CSI `H/f/J/K/A/B/C/D/m`) and 32 MHz `SPI1` DMA `SpiDmaDisplay` (`ILI9488` RGB666 + `ST7796S` RGB565) with shadow-cell diffing on Core 1. |
| **Phase 4B: FUZIX `/dev/tty5` Driver** *(Done & Verified)* | `fuzix/platform-neo/neo_console.c`, `devtty.c`, `devices.c`, `lowlevel.s`, `mk_sdcard.py`, `tests/test_fuzix_tty5.py` | Bank `$27` XIP driver (51,214 B XIP / 10,226 B free; 8,050 B `KernelHighRam` free) with bounded `$42` boot probe (`DISP_EN` at `$00:A4EE`), soft-masked `di()` 16-byte SC18IM704 bursts coexisting with DS3231M RTC and `IRQ4B`, boot-time `kputchar()` tee, and on-demand `80×24` `vt100` login on `/dev/tty5` verified by `tests/test_fuzix_tty5.py`. |
| **Phase 5: Hardware Bring-Up** | Rev B PCB | Verify `U14` `RESET#` tie-off and 400 kHz I2C waveforms on scope; stress-test parallel Monitor `LIST` / `DIR` output and FUZIX `/dev/tty5` alongside `CMD_C` / `/dev/rtc` reads and `make cpld-detect`. |

---

## 8. Implementation Status

* **AIM-65 NEO (65816 Monitor) — Complete:** Phases 1 and 2 are implemented in `include/AIM-65-Monitor-RevB-equates.h`, `src/AIM-65-UART.s`, and `src/AIM-65-Monitor-RevB.s`. `INIT_UART_FAR` runs from Bank `$20` (`monitor_api_far`) to preserve `MonitorROM` (`$00E000–$00FFFF`) space.
* **AIM-65 NEO (FUZIX 0.5 `/dev/tty5`) — Complete (Verified):** Bank `$27` XIP driver in `fuzix/platform-neo/neo_console.c` (51,214 B XIP, 10,226 B free; 8,050 B `KernelHighRam` free) provides independent `80×24` VT100 console output on `/dev/tty5` with 16-byte burst framing, soft-masked `di()` UART B RTC/CH9350 coexistence, shared `$00:A4EE` `DISP_EN` caching, and boot-time `kputchar()` tee—verified end-to-end by `tests/test_fuzix_tty5.py`.
* **Feather RP2040 Firmware — Complete (Phases 3 & 4):** Implemented in `firmware/rp2040_jtag/` (`term_ring.h`, `term_vt100.h`, `spi_tft_dma.h`, `rp2040_jtag.ino`) and verified by `make rp2040-jtag-host` and `make rp2040-jtag` (89.5 KB Flash / 33.1 KB RAM).
* **Rev B Hardware Bring-Up — Remaining (Phase 5):** Tie `U14` Pin 4 (`RESET#`) to `RESB` (or 10 kΩ to `3V3`), verify 388 kHz I2C pull-ups, and test parallel Monitor output alongside RTC reads and `make cpld-detect`.

---

## 9. Installing and Running on the Feather RP2040

### Build and Flash Steps

1. **Check dependencies:** Run `make setup-deps` and verify `[OK]` appears for `rp2040:rp2040 (Adafruit Feather RP2040 core)` and `openFPGALoader`.
2. **Run host simulation & build UF2:**

    make rp2040-jtag-host
    make rp2040-jtag

   This compiles `firmware/rp2040_jtag/rp2040_jtag.ino` (with `djtag_core.h` and `term_ring.h`) for `rp2040:rp2040:adafruit_feather_usb_host:usbstack=tinyusb` into `build/rp2040_jtag/rp2040_jtag.ino.uf2`.
3. **Enter BOOTSEL mode:** Hold `BOOT`, tap `RESET` (or hold `BOOT` while connecting USB), then release `BOOT` until the `RPI-RP2` drive mounts.
4. **Copy UF2 to board:** Copy `build/rp2040_jtag/rp2040_jtag.ino.uf2` to the `RPI-RP2` drive. The board unmounts and starts automatically.
5. **Verify operation:**
   * **CPLD JTAG:** JTAG pins stay Hi-Z at idle and when USB is unmounted; test with `make cpld-detect` or `make cpld-flash`.
   * **I2C Slave (`0x42`):** Core 0 receives bytes on `Wire1` (`GPIO2` SDA, `GPIO3` SCL) into the 4 KB `term::RingBuffer<4096>` (`onReceive`) and reports free space in 16-byte units on read (`onRequest`), while Core 1 drains the buffer.
