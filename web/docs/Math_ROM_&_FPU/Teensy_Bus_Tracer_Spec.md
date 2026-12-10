# AIM-65 NEO Teensy 4.1 NE Bus Monitor & Logic Analyzer — Architecture & Implementation Specification

## 1. Executive Summary & Goals

This specification defines a split **Hardware Probe + Host Logic Analyzer** architecture for the AIM-65 NEO:

* **Target Probe (Teensy 4.1 NE, 600 MHz ARM Cortex-M7):** A lean, deterministic C++ capture engine (~250 LOC, zero opcode tables or string formatting) that passively samples every 65C816 bus cycle into internal `DMAMEM` (OCRAM), evaluates pre-encoded GPIO trigger masks at bus speed, and streams raw binary captures over 480 Mbps USB-Serial.
* **Host Analyzer (macOS `tools/teensy_trace_gui.py`):** A zero-dependency local web application (Python 3 `http.server` + `pyserial` + HTML5 `<canvas>`) styled as a **modern dark-theme logic analyzer & 65C816 protocol decoder**, complete with waveform/bus tracks, a zoomable subroutine timeline (flamegraph), synchronized Calypsi assembler source matching, and offline `.neotrace` replay.

### Design Objectives

1. **Zero-Wait-State Passive Capture:** Sample every 65C816 bus cycle passively at full speed (0.5–4 MHz current `AIM65_control_4D` `CKSEL` speeds, and up to 8 MHz future clock) without inserting wait states or disturbing CPU execution.
2. **Full 24-Bit Address Reconstruction:** Reconstruct the complete 24-bit address (`$BB:AAAA`) for **both SRAM (`$00:0000–$1F:FFFF`) and Flash (`$20:0000–$27:FFFF`)** by sampling the multiplexed `D0–D7` bus during `SYS_PH2 == 0` (`BA0–BA7`) and `SYS_PH2 == 1` (`D0–D7` + `A0–A15`).
3. **Clean Reset & Mode Awareness:** Leverage `/RESB`, `/RST_REQ`, and `E_Flag` to support cold-boot capture from the very first reset-vector fetch (`$00:FFFC–$00:FFFD`) and visualize Emulation (`E=1`) vs. Native (`E=0`) mode transitions.
4. **Symbol-Aware Hardware Triggering:** Resolve symbol names (e.g., `sd_fopen`, `MATH_FPU_SET_MODE`, or `.PGZ` routines) on the Mac, pre-encode their 24-bit addresses and cycle qualifiers into raw `GPIO6..9` bitmasks, and push them to the Teensy for zero-overhead hardware-speed matching.
5. **Logic Analyzer + Source-Matched 65C816 Decoder:** Decode `VPA`/`VDA`/`E_Flag` cycles on the Mac into exact 65C816 mnemonics (inferring 8-bit vs. 16-bit `M`/`X` immediate widths), render digital waveform & bus tracks alongside a subroutine call timeline, and link every PC to the repo's `.lst` assembler listings.
6. **Strict Electrical Safety & FPU Coexistence:** Keep all bus pins strictly Hi-Z (`INPUT`) in Trace Mode, never assert `BUS_REQ_N` (`PROG_REQ`) during debugging, and switch cleanly between Math Co-Processor (`fpu`) and Bus Tracer (`trace`) modes over USB-Serial.

---

## 2. Hardware Bus Visibility & Mode Boundaries

### 2.1 Available Signals (Rev B Pinout)

The probe targets the **Rev B single-register `GPIO6` pinout** defined in `Teensy_FPU_CoProcessor_Spec.md` (Section 2.2), where `SYS_PH2`, `D0–D7`, and `A0–A7` share `GPIO6` for atomic 1-cycle snapshots:

| Signal Group | Teensy 4.1 Rev B Pins | IMXRT1062 Port | Role in Bus Tracer |
|---|---|---|---|
| **`SYS_PH2`** | `1` | `GPIO6[2]` | Master 65C816 clock phase edge detection (`0` = Bank Address, `1` = Data) |
| **`D0–D7` / `BA0–BA7`** | `19, 18, 14, 15, 40, 41, 17, 16` | `GPIO6[16..23]` | Multiplexed `BA0–BA7` (`SYS_PH2=0`) and Data Byte (`SYS_PH2=1`) |
| **`A0–A7`** | `22, 23, 20, 21, 38, 39, 26, 27` | `GPIO6[24..31]` | Low address byte (same register as `SYS_PH2` and `D0–D7`) |
| **`A8–A9`** | `24, 25` | `GPIO6[12..13]` | Upper address bits 8–9 |
| **`A10`, `RWB`, `/OEB`** | `28, 30, 31` | `GPIO8` | Address bit 10, Read/Write direction, Output Enable strobe |
| **`A11`, `VPA`, `VDA`, `E_Flag`, `/RESB`, `RAM_CS0`** | `29, 2, 3, 4, 5, 33` | `GPIO9` | Address bit 11, cycle type (`VPA`/`VDA`), mode (`E`), reset, Bank 0–7 SRAM CS |
| **`A12–A15`, `/T_CS`, `/ROM_CS`, `FLASH_A16..18`, `/WEB`** | `34–37, 13, 10, 6–8, 32` | `GPIO7` | Upper address bits 12–15, chip selects, Flash bank lines, Write Enable |
| **`/RST_REQ`** | `9` | `GPIO7[11]` | Open-drain system reset output (used only by `RESET_ARM`) |

> **Compile-Time Pin Verification Rule:** Firmware bitmasks must be derived from Teensyduino's `CORE_PINx_BIT` and `CORE_PINx_PORTREG` macros (with `static_assert` checks confirming `D0–D7` occupy `GPIO6[23:16]` and `A0–A7` occupy `GPIO6[31:24]`) so host-computed trigger masks match hardware pin layout exactly.

### 2.2 Electrical Safety & CPLD Arbitration Boundaries

* **Strict Hi-Z Passive Monitoring:** On entering `trace` mode, the firmware forces all bus pins (`D0–D7`, `A0–A15`, `FLASH_A16..18`, `/ROM_CS`, `/OEB`, `/WEB`, `RAM_CS0`, `/T_RDY`, `PROG_REQ`) to `INPUT` (Hi-Z). The only pin ever driven in `trace` mode is open-drain `/RST_REQ` (Pin 9) during an explicit `RESET_ARM` pulse (pulled low for ~10 ms, then returned to `INPUT`/Hi-Z).
* **Do NOT Assert `PROG_REQ` (`BUS_REQ_N`):** Per `AIM65_control_4D` (Rev D.0), asserting `BUS_REQ_N` forces `in_reset = 1` and drives `RESB` low—resetting the 65C816 and clearing all CPLD configuration registers (`ram_en_e000`, `mon_wp`, `flash_wr_en`). `BUS_REQ_N` is exclusively for bus-master Flash programming and must remain high/Hi-Z during bus monitoring.
* **Mutual Exclusion with FPU Mode (v1):** `mode fpu` and `mode trace` are mutually exclusive. Serving a hardware FPU transcendental takes ~40–100 Cortex-M7 cycles, which would drop 1–2 bus cycles at 8 MHz. While tracing code that calls `Math_ROM.raw`, the 65C816 naturally remains in software math mode (`FPU_MAGIC` is not driven while in `trace` mode).

---

## 3. System Architecture & Data Flow

By moving all 65C816 decoding, symbolication, and UI rendering onto macOS, the Teensy 4.1 NE stays minimal, deterministic, and easy to verify:

```text
  65C816 Bus (Single-Step / 1 Hz / 0.5–4 MHz / 8 MHz)
        |
        v  (All bus pins INPUT / Hi-Z)
  +---------------------------------------------------------+
  | Teensy 4.1 NE Thin Capture Probe (FASTRUN in ITCM)      |
  |  - Polls SYS_PH2 (GPIO6[2]), IRQs masked during capture |
  |  - Phase 0 (PH2=0): 1x 32-bit read (GPIO6 -> BA0..7)    |
  |  - Phase 1 (PH2=1): 4x 32-bit reads (GPIO6..9)          |
  |  - Pre-encoded 5-word bitmask trigger matcher           |
  |  - Writes 20-byte RawBusSample into 448 KB DMAMEM ring  |
  +---------------------------------------------------------+
        |  USB-Serial @ 480 Mbps (Commands + Binary DUMP + CRC32, ~5–10 ms)
        v
  +---------------------------------------------------------+
  | macOS Host Server (tools/teensy_trace_gui.py)           |
  |  - Loads repo symbols (aim65_neo.txt, *.lst, *_syms.h)  |
  |  - Resolves symbol triggers -> 5x (mask, match) words   |
  |  - Decodes RawBusSample -> 24-bit addr, 65C816 mnemonics|
  |  - Reconstructs JSR/JSL call stack & cycle profiler     |
  |  - Saves/loads offline .neotrace captures               |
  +---------------------------------------------------------+
        |  Local HTTP / JSON API (127.0.0.1)
        v
  +---------------------------------------------------------+
  | Modern Dark-Theme Logic Analyzer Web UI (HTML5 Canvas)  |
  |  - Digital signal & bus waveform tracks (zoom/pan)      |
  |  - Subroutine Timeline / Flamegraph                     |
  |  - Virtual-scrolled Disassembly & Cycle Inspector       |
  |  - Synchronized Calypsi Assembler Source Viewer         |
  +---------------------------------------------------------+
```

---

## 4. Teensy 4.1 NE Thin Capture Probe

### 4.1 Raw Sample Record (`RawBusSample`, 20 Bytes / Cycle)

No bit-shifting, address assembly, or mnemonic lookup occurs on the Teensy. Each bus cycle writes 5 consecutive 32-bit words (20 bytes):

```cpp
struct RawBusSample {
    uint32_t lo_g6;  // SYS_PH2 == 0: BA0-BA7 in bits [23:16]
    uint32_t hi_g6;  // SYS_PH2 == 1: D0-D7 [23:16], A0-A7 [31:24], A8-A9 [13:12]
    uint32_t hi_g7;  // SYS_PH2 == 1: A12-A15, /T_CS, /ROM_CS, FLASH_A16-18, /WEB
    uint32_t hi_g8;  // SYS_PH2 == 1: A10, RWB, /OEB
    uint32_t hi_g9;  // SYS_PH2 == 1: A11, VPA, VDA, E_Flag, /RESB, RAM_CS0
};
```

* **Memory Allocation & RAM Note:** Every standard Teensy 4.1 NE includes **1 MB of fast internal RAM** (512 KB `ITCM`/`DTCM` + 512 KB `DMAMEM`/OCRAM); **no external QSPI PSRAM chip is required**. Allocating `DMAMEM static RawBusSample trace_buf[22937]` (458,740 bytes) inside internal OCRAM guarantees zero-wait-state writes at 4–8 MHz and stores:
  * **5.73 ms** of continuous execution at **4 MHz** (default `CKSEL = 00`)
  * **2.86 ms** of continuous execution at **8 MHz**
  * **22,937 cycles** at any slower `CKSEL` speed (2 MHz, 1 MHz, 0.5 MHz, 1 Hz slow-clock, or manual single-step)

### 4.2 Cycle-by-Cycle Timing Budget (600 MHz Cortex-M7)

| Bus Clock | Half-Phase Duration | M7 Cycles / Half-Phase | Phase 0 (`SYS_PH2=0`) Work | Phase 1 (`SYS_PH2=1`) Work | Margin |
|---|---|---|---|---|---|
| **4 MHz** (CPLD default) | 125.0 ns | 75 cycles | Edge wait + 1 read (`lo_g6`): **~6 cycles** | Edge wait + ~20 ns settle + 4 reads + store + trigger check: **~20 cycles** | **> 3.5x** |
| **8 MHz** (Max target) | 62.5 ns | 37 cycles | Edge wait + 1 read (`lo_g6`): **~6 cycles** | Edge wait + ~15 ns settle + 4 reads + store + trigger check: **~18–22 cycles** | **~1.7x** |

* **Sampling Calibration:** A small calibrated NOP delay (~15–20 ns) after detecting `SYS_PH2 == 1` ensures RAM/Flash read data and CPU write data have settled before reading `GPIO6..9_PSR`.
* **Watchdog Timeout:** While armed and waiting for a trigger with `__disable_irq()`, the loop checks `ARM_DWT_CYCCNT` against `timeout_ms` every 4,096 cycles so an unmet trigger cleanly returns `TIMEOUT` instead of hanging the probe.

### 4.3 Host ↔ Teensy USB-Serial Protocol

All commands are single-line ASCII terminated by `\n`; bulk sample transfers use raw binary framing for multi-megabyte/sec throughput over Teensy USB-Serial (480 Mbps):

| Command (Mac → Teensy) | Response (Teensy → Mac) | Description |
|---|---|---|
| `PING` | `OK AIM65-TEENSY v1 REVB` | Probe identification & pinout verification |
| `MODE <fpu\|trace>` | `OK MODE <fpu\|trace>` | Switch between Math Co-Processor and Hi-Z Bus Tracer |
| `TRIG <10x hex32> <flags>` | `OK TRIG` | Load pre-encoded `mask/match` for `lo_g6, hi_g6..9` + `edge_reset` flag |
| `SAMPLES <max> <pre>` | `OK SAMPLES <max> <pre>` | Set ring-buffer depth (`1..22937`) and pre-trigger sample count |
| `ARM <timeout_ms>` | `DONE <count> <trig_idx>` or `TIMEOUT` | Arm trigger and capture until `max` samples collected |
| `RESET_ARM <timeout_ms>` | `DONE <count> <trig_idx>` or `TIMEOUT` | Pulse `/RST_REQ` low (~10 ms), arm `/RESB` rising-edge trigger, release reset |
| `NOW` | `DONE <count> <trig_idx>` | Trigger immediately on next `SYS_PH2` cycle |
| `DUMP` | `BIN <bytes> <crc32>\n` + `<raw bytes>` | Stream linearized `RawBusSample[0..count-1]` (oldest to newest) with CRC32 |

### 4.4 Pre-Encoded Trigger Matching

The Mac computes the 5 `(mask, match)` pairs from the user's trigger expression (address/symbol, mask, `OP`/`READ`/`WRITE`/`DATA`/`ANY`, `EMU`/`NATIVE`, or `/RESB` rising edge) and sends them via `TRIG`. Inside the Teensy's `FASTRUN` loop, trigger evaluation is a single branchless expression (~5 cycles):

```cpp
bool hit = (((lo_g6 ^ trig.match_lo_g6) & trig.mask_lo_g6) |
            ((hi_g6 ^ trig.match_hi_g6) & trig.mask_hi_g6) |
            ((hi_g7 ^ trig.match_hi_g7) & trig.mask_hi_g7) |
            ((hi_g8 ^ trig.match_hi_g8) & trig.mask_hi_g8) |
            ((hi_g9 ^ trig.match_hi_g9) & trig.mask_hi_g9)) == 0;
```

---

## 5. Mac Host Decoder, Symbol Resolver & Profiler

All decoding runs in Python on macOS (`tools/teensy_trace/`), keeping the Teensy firmware simple and enabling instant re-decoding after rebuilding ROMs or `.PGZ` binaries.

### 5.1 65C816 Cycle & Mnemonic Decoder (`decoder_65816.py`)

Each 20-byte `RawBusSample` is unpacked into `(addr24, data, bank_raw, rwb, vpa, vda, emu, resb, rom_cs_n, ram_cs0_n, t_cs_n, flash_bank)`. Because the 65C816 exposes `VPA` and `VDA` on every cycle, the decoder determines instruction boundaries and **8-bit vs. 16-bit `M`/`X` immediate widths** unambiguously without knowing prior CPU register state:

| `VPA` | `VDA` | Cycle Class | Decoder Behavior |
| :---: | :---: | :--- | :--- |
| `1` | `1` | **`OP`** (Opcode Fetch / `SYNC`) | Flush previous instruction; record 24-bit PC, `E`/`N` mode, and look up opcode in 256-entry 65C816 table |
| `1` | `0` | **`OPR`** (Program Operand Fetch) | Append operand byte (1 byte = 8-bit imm, 2 bytes = 16-bit imm, 3 bytes = 24-bit long) |
| `0` | `1` | **`DAT`** (Data Read / Write) | Attach effective memory/stack transfer (`R $00:1020=$3F`, `W $01:01FA=$E2`) |
| `0` | `0` | **`IO`** (Internal Operation) | Increment instruction cycle count |

* **Emulation Mode (`E == 1`):** Masks `addr24` bank to `$00` (matching CPLD `full_addr_hi = legacy_mode ? 8'h00 : addr_high_latch`).
* **Exceptions & Transitions:** Detects `[RESET]`, `[IRQ]`, and `[NMI]` vector fetches (`$00:FFE4–$00:FFFF`), decodes `REP`/`SEP` flag masks (`; M16 X16`), computes branch targets inline, and flags `E -> N` / `N -> E` transitions on `XCE`.
* **Call-Stack & Timeline Reconstruction:** Pairs `JSR`/`JSL` instructions with `RTS`/`RTL` returns (plus `IRQ`/`NMI` ↔ `RTI`) to build a hierarchical subroutine timeline with inclusive/exclusive cycle counts and µs durations.

### 5.2 Automatic Repo-Tree Source & Symbol Resolution (`symbols.py`)

`tools/teensy_trace_gui.py` automatically discovers build artifacts relative to the repository root:

| Repo Artifact | What It Provides |
|---|---|
| `build/rom/aim65_neo.txt` | Master 24-bit linked addresses for Monitor, SD-DOS, Editor, Disassembler, and Language ROMs |
| `build/obj/*.lst` | Exact Calypsi `as65816` assembled bytes, addresses, labels, and original `.s` source lines & comments |
| `build/calypsi/rom_syms.h` & `math_syms.h` | Named entry points for SD-DOS APIs (`$20:xxxx`), Monitor API (`$20:8xxx`), and Shared Math ROM (`$25:0000–$25:005C`) |
| `build/cmd/*.lst` & `build/calypsi/pgz/*.lst` | Optional user-selected `.lst` overlays (e.g., `GO.lst`, `FORT.lst`, `HELLO.lst`) for RAM-loaded `.PGZ` programs |
| `languages/src/` | Disassembled sources for BASIC, Assembler, Forth, PL/65, and Pascal ROMs |

* **Boot Overlay Aliasing:** When `addr24` is in `$00:E000–$00:FFFF` and `/ROM_CS == 0` (`RAM_EN_E000 == 0`), lookups automatically resolve against `$20:E000–$20:FFFF` so Monitor ROM symbols and source lines match seamlessly.
* **Built-In Hardware MMIO Map:** Automatically annotates data accesses to `$00:A000–$00:A07F` (CPLD Config), `$00:A080` (CH9350 KBD), `$00:A0E0–$00:A0E4` (SD SPI), `$00:A800` (VIA), `$00:A840–$00:A850` (Teensy FPU), `$00:A900` (UART), and `$00:1020–$00:105F` (Math DP).

### 5.3 Offline `.neotrace` Capture Format

Captures can be saved to disk as a compact `.neotrace` file (JSON header with timestamp, trigger config, sample count, trigger index, estimated clock rate + raw `RawBusSample[]` binary payload) for offline inspection, regression comparison, or sharing without hardware connected.

---

## 6. Modern Dark-Theme Logic Analyzer Web UI

Served locally by `python3 tools/teensy_trace_gui.py` (opens `http://127.0.0.1:8765` in the default browser; zero external frontend build tools or npm packages required).

### 6.1 Visual Design & Theme
* **Dark Logic-Analyzer Palette:** Deep slate/charcoal canvas (`#0D1117` background, `#161B22` panels, `#30363D` hairline borders, crisp monospace typography) inspired by Saleae Logic 2 / PulseView.
* **Semantic Color Coding:**
  * **Opcode Fetch (`OP`):** Cyan (`#58A6FF`)
  * **Data Read (`R`):** Emerald (`#3FB950`)
  * **Data Write (`W`):** Amber/Orange (`#D29922`)
  * **Exceptions (`RESET`/`IRQ`/`NMI`):** Crimson (`#F85149`)
  * **Mode Switch (`E <-> N`):** Violet (`#BC8CFF`)
  * **Hardware I/O (`IO/SD`, `IO/FPU`, `IO/UART`, `IO/VIA`):** Gold badge highlights

### 6.2 Workspace Layout

```text
+------------------------------------------------------------------------------+
| [Port: usbmodem...] [Connect] [Mode: TRACE v]   Trig: [sd_fopen    ] [OP v]  |
| Samples: [8192] Pre: [512]  [Arm] [Reset & Capture] [Now]  [Load] [Save]     |
+------------------------------------------------------------------------------+
| LOGIC ANALYZER WAVEFORM & DECODED BUS TRACKS (Zoomable / Pannable Canvas)    |
|  SYS_PH2  _|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_|‾|_      |
|  VPA/VDA  [OP ][IO ][OP ][OPR][DAT][OP ][OPR][OPR][DAT][DAT]                 |
|  RWB      ‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾|___|‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾      |
|  E_Flag   ‾‾‾‾‾‾‾‾‾‾‾‾‾|_______________________________________________      |
|  /ROM_CS  |___________|‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾‾|__________________|      |
|  Addr24   <00:E000><00:E001><00:E002><00:E003><00:E005><00:E008><00:E009>    |
|  Data     <  78   ><  18   ><  FB   ><  C2   ><  30   ><  A9   ><  00   >    |
|  Decoded  <  SEI  ><  CLC  ><  XCE  >< REP #$30       >< LDA #$1000    >    |
+------------------------------------------------------------------------------+
| SUBROUTINE TIMELINE / FLAMEGRAPH (Synchronized Time Axis)                    |
|  [ main_loop ------------------------------------------------------------ ]  |
|    [ sd_fopen -------------------- ]       [ MATH_F32_SIN ------- ]          |
|      [ fat16_find_entry ---- ]  [ sd_read_sector ]                           |
|  ^ Cycle 0              ^ Trigger (* +0)                      ^ Cycle 8192   |
+------------------------------------------------------------------------------+
| FILTER: [ addr / symbol / mnemonic / IO:SD / W / E->N ]  [Disasm] [Cycles]   |
+--------------------------------------+---------------------------------------+
| DECODED TRACE (Virtual Scrolled)     | SOURCE VIEWER (build/obj/*.lst / .s)  |
|  +0 * N 20:0412 JSL $200840 -> sd_.. |  410: ; open file on SD-DOS           |
|  +4   N 20:0840 PHD         W 01:FE  |  411: sd_fopen:                       |
|  +8   N 20:0841 LDA #$0001           | >412:   jsl fat16_find_entry          |
| +11   N 20:0844 STA $00A0E0 [IO/SD]  |  413:   bcs @err                      |
+--------------------------------------+---------------------------------------+
```

### 6.3 Interactive Features
* **Synchronized Cross-Highlighting:** Clicking a cycle on the waveform canvas, a bar in the subroutine flamegraph, or a row in the disassembly table highlights the exact same cycle across all four views and jumps the source viewer to the corresponding `.lst` line.
* **Cycle-Delta Measurement Cursors (A/B):** Drop Cursor A and Cursor B on the waveform/timeline to measure exact 65C816 cycle counts and elapsed microseconds between any two events (e.g., ISR latency or SD-DOS sector read time).
* **Instant Search & Region Filtering:** Filter trace rows by symbol, 24-bit address range (e.g., `00:A840..00:A850`), mnemonic, read/write direction, or hardware region (`FLASH`, `SRAM0`, `IO/SD`, `IO/FPU`).
* **Overlay `.PGZ` Listings:** Load any `.lst` file from `build/cmd/` or `build/calypsi/pgz/` directly from the toolbar to symbolicate RAM-resident programs (`GO.PGZ`, `FORT.PGZ`, `PYTHON.PGZ`).
* **Export:** Export raw captures (`.neotrace`), filtered disassembly/cycles (`.csv`), or a standalone HTML snapshot.

---

## 7. Repository Layout

| Path | Responsibility |
|---|---|
| `teensy/aim65_neo_teensy/platformio.ini` | Teensy 4.1 build config (`-O3 -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard`) |
| `teensy/aim65_neo_teensy/src/bus_pins.h` | Rev B pin definitions, `CORE_PINx_BIT` masks, `static_assert` checks, `bus_set_all_hiz()` |
| `teensy/aim65_neo_teensy/src/fpu_engine.h/.cpp` | Math Co-Processor MMIO slave (`FASTRUN` loop from `Teensy_FPU_CoProcessor_Spec.md`) |
| `teensy/aim65_neo_teensy/src/trace_probe.h/.cpp` | `RawBusSample`, 448 KB `DMAMEM` ring buffer, `FASTRUN` capture loop, `/RST_REQ` pulse, binary `DUMP` + CRC32 |
| `teensy/aim65_neo_teensy/src/main.cpp` | Boot initialization (`bus_set_all_hiz()`), USB-Serial command parser, `fpu` / `trace` mode switch |
| `tools/teensy_trace/decoder_65816.py` | Full 256-opcode 65C816 table, `VPA`/`VDA`/`E_Flag` decoder, call-stack & flamegraph builder |
| `tools/teensy_trace/symbols.py` | Parser for `build/rom/aim65_neo.txt`, `build/obj/*.lst`, `rom_syms.h`, `math_syms.h`, and MMIO map |
| `tools/teensy_trace/probe_client.py` | `pyserial` transport, Rev B trigger-mask pre-encoder, CRC32 verification, `.neotrace` I/O |
| `tools/teensy_trace_gui.py` | Local HTTP server + modern dark-theme HTML5 Canvas Logic Analyzer & Decoder UI |

---

## 8. Phased Implementation & Verification Plan

### Phase 1 — Mac Decoder, Symbol Parser & Dark-Theme UI (No Hardware Needed)
* Implement `decoder_65816.py`, `symbols.py`, and `teensy_trace_gui.py` with a built-in **synthetic trace generator** (or trace capture exported from the Python 65C816 simulator) so the entire logic analyzer waveform canvas, flamegraph, and `.lst` source matching can be verified immediately on macOS.
* Add `pytest` unit tests covering 8/16-bit `M`/`X` immediate width inference, `XCE` transitions, `$00:E000` boot overlay aliasing, and `JSR`/`JSL` call-tree reconstruction.

### Phase 2 — Teensy 4.1 NE Thin Probe Bring-Up (Rev B Pinout)
* Implement `bus_pins.h`, `trace_probe.cpp`, and `main.cpp` with `bus_set_all_hiz()` at boot.
* Bring up on AIM-65 NEO at **0.5 MHz (`CKSEL=11`)** with `NOW` and `RESET_ARM`, verifying `$00:FFFC` reset-vector capture, CRC32 transfer integrity, and `BA0–BA7` decoding against `Bank20_Monitor.raw`.

### Phase 3 — Full-Speed 4 MHz & 8 MHz Timing Calibration
* Step `CKSEL` up to **1 MHz -> 2 MHz -> 4 MHz** (and 8 MHz), tuning the Phase 0 / Phase 1 sample-delay NOPs until 22,937 consecutive cycles decode with zero glitches and `BA0–BA7` matches `FLASH_A16..18` on all Flash accesses.

### Phase 4 — Unified FPU + Bus Tracer Firmware
* Integrate `fpu_engine.cpp` with `MODE fpu` / `MODE trace` switching from the Mac GUI toolbar, verifying clean Hi-Z release in `trace` mode and `FPU_MAGIC == $54` restoration in `fpu` mode without resetting the 65C816.
