# AIM-65 NEO SD-Card Performance & CPLD Optimization Specification

**Target Hardware:** Altera MAX II EPM570T100C5 (CPLD Rev D.0) + WDC W65C816S @ 4 MHz (`OSCIN` = 8 MHz)  
**Target Software:** AIM-65 SD-DOS (`AIM-65-SD-DOS.s`), FUZIX 0.5 (`fuzix/platform-neo/neosd.c`), and Cycle-Accurate Simulator  
**Goals:**
1. Reclaim **~150–175 LEs (~30% of the EPM570)** by replacing the two 8-byte register FIFOs with a 2-byte double buffer.
2. Increase peak SD-Card SPI throughput from **~117–235 KB/s** to **500 KB/s (4 MHz SCLK)** with zero CPU polling overhead.
3. Maintain full compatibility across **SD-DOS**, **FUZIX**, **CH9350 keyboard IRQ**, **Teensy bus grants**, and **single-step / slow-mode** debugging.

---

## 1. Current Baseline Audit

| Component | Current Implementation | Bottleneck / Finding |
| :--- | :--- | :--- |
| **CPLD (`sd_spi_controller`)** | Clocked on `negedge sys_clk` (4 MHz max); `FIFO_BITS = 3` (8-byte TX + 8-byte RX register arrays). | Consumes ~260 LEs (~45% of EPM570). Max SCLK is 2 MHz (`div=0`), with a 1-cycle `SPI_IDLE` gap between bytes (~235 KB/s). |
| **CPLD Bus Qualification** | Strobes and `D_oe` use `sys_clk` rather than gated `SYS_PH2`. | Single-step, BRK-halt, and slow mode can cause spurious FIFO pops and data-bus contention. |
| **CPLD Shared IRQ** | `sd_irq = (!rx_empty) \| sd_error` OR'd onto `IRQ4B_N` with CH9350 keyboard. | Asserts continuously during every SPI transfer, forcing FUZIX to mask IRQs and manually poll the keyboard. |
| **CPLD `SD_CS_N`** | `sd_active = enable_reg & cs_reg & ~prog_active`. | A Teensy bus grant (`prog_active`) deasserts `SD_CS_N` mid-transfer, aborting active SD tokens. |
| **SD-DOS (`AIM-65-SD-DOS.s`)** | Uses `SD_FAST_RUN` (`div=0`), `CMD17`/`CMD24`, 8-byte FIFO pre-priming in `SD_READ_SECTOR_LBA`, and 8-byte burst push/drain in `SD_WRITE_SECTOR_LBA`. | **Critical Lockstep Dependency:** Priming 8 bytes into `SD_DATA` before reading will overflow a 2-byte RX double buffer unless SD-DOS is updated alongside the CPLD. |
| **FUZIX (`neosd.c`)** | `sd_spi_clock(go_fast)` writes `SD_CLK_DIV = go_fast ? 1 : 9`. | Currently capped at `div=1` (1 MHz SCLK, ~117 KB/s) instead of `div=0`. Changing `1` to `0` is an immediate 2x software-only win. |

---

## 2. CPLD Hardware Specification (`AIM65_control_4D` + `sd_spi_controller`)

### 2.1 Register Map (`$00A0E0–$00A0E7`, Bank $00 Only)

No address window expansion is required. `$A0E5` is aliased to `$A0E4` by dropping `~A0` from `sel_stream`:

    wire sel_data   = sd_sel & ~A2 & ~A1 & ~A0; // $A0E0: Raw Data (no auto-push, no auto-wait)
    wire sel_stat   = sd_sel & ~A2 & ~A1 &  A0; // $A0E1: Status (R) / Control (W)
    wire sel_clk    = sd_sel & ~A2 &  A1 & ~A0; // $A0E2: Clock Divider (5-bit, 0..31)
    wire sel_cnt    = sd_sel & ~A2 &  A1 &  A0; // $A0E3: Buffer Occupancy ({rx_full, tx_full})
    wire sel_stream = sd_sel &  A2 & ~A1;       // $A0E4 & $A0E5: 16-bit Auto-Wait Stream Port

**16-bit Access Behavior on `$A0E4/$A0E5`:**
- **Read (`LDA $A0E4` with M=16):** Reads `$A0E4` (low byte) then `$A0E5` (high byte). Each cycle pops `rx_hold` and auto-pushes `$FF` to `tx_hold`. If `rx_hold_full == 0`, `SYS_PH2` auto-wait stretches the bus cycle until the byte arrives.
- **Write (`STA $A0E4` with M=16):** Writes `$A0E4` (low byte) then `$A0E5` (high byte) to `tx_hold`. If `tx_hold_empty == 0`, `SYS_PH2` auto-wait stretches the bus cycle until `tx_hold` is transferred to `tx_shift`.

### 2.2 Control Register (`$A0E1` Write) Extensions

| Bit | Name | Behavior |
| :--- | :--- | :--- |
| **0** | `ENABLE` | Enable SPI engine (1 = enabled, 0 = idle). |
| **1** | `CS_ASSERT` | Assert `SD_CS_N` low when `ENABLE=1`. |
| **2 / 3** | `CLR_ERR` | Writing 1 to either bit clears `sd_error`. |
| **4** | `FLUSH` | Resets `tx_hold_empty=1`, `rx_hold_full=0`, `spi_state=SPI_IDLE`, `sd_error=0`. |
| **5** | `RX_DISCARD` | **New:** When 1, completed RX bytes are discarded (do not set `rx_hold_full` or `sd_error`). Used by sector-write loops to eliminate dummy RX draining. |
| **6** | `IRQ_EN` | **New:** Gates `sd_irq` (default `0` at reset). Prevents spurious `IRQ4B_N` storms on the shared keyboard IRQ line. |

### 2.3 Double-Buffer Architecture & LE Budget

Replace `tx_mem[0:7]`, `rx_mem[0:7]`, and all 4-bit FIFO pointers with explicit 1-byte hold registers paired with the existing shift registers:

- **TX path:** `tx_hold[7:0]` + `tx_hold_empty` (1 bit) -> feeds `tx_shift[7:0]`.
- **RX path:** `rx_shift[7:0]` -> feeds `rx_hold[7:0]` + `rx_hold_full` (1 bit).
- **Zero-gap back-to-back transfer:** On the final falling SCLK edge (`bit_cnt == 3'd7`), the engine simultaneously commits `rx_shift` to `rx_hold` (unless `rx_discard == 1`) and, if `!tx_hold_empty`, immediately loads `tx_shift <= tx_hold`, sets `tx_hold_empty <= 1'b1`, and continues directly to `SPI_WAIT_RISE` without returning to `SPI_IDLE`.

**Estimated EPM570 LE Savings:**

| Resource | Rev D.0 (8B FIFOs) | Rev D.1 (Double Buffer) | Delta |
| :--- | :--- | :--- | :--- |
| Data storage (`tx_mem` + `rx_mem`) | 128 LEs | 16 LEs (`tx_hold` + `rx_hold`) | -112 LEs |
| FIFO pointers & wrap logic | 16 LEs | 2 LEs (`tx_hold_empty`, `rx_hold_full`) | -14 LEs |
| 8:1 read muxes (x2) | ~40 LEs | 0 LEs | -40 LEs |
| Count subtractors (`$A0E3`) | ~25 LEs | ~4 LEs | -21 LEs |
| `spi_cnt` + `clk_div_reg` (8-bit -> 5-bit) | 16 LEs | 10 LEs | -6 LEs |
| Shift regs, FSM, control bits | ~40 LEs | ~37 LEs | -3 LEs |
| `SYS_PH2` auto-wait + edge detect | 0 LEs | ~14 LEs | +14 LEs |
| **Total SD Controller** | **~265 LEs** | **~83 LEs** | **~-182 LEs (~31% of EPM570)** |

### 2.4 `OSCIN`-Clocked SPI Engine (500 KB/s)

- Re-clock `sd_spi_controller` from `negedge sys_clk` to `posedge OSCIN` (8 MHz).
- Because `sys_clk_raw` and `slow_clk_reg` are both generated from `OSCIN`, the entire CPLD remains a **single synchronous clock domain** (no async CDC synchronizers required).
- **Divider formula:** `SCLK = OSCIN / (2 * (clk_div_reg + 1))`.
  - Reset default: `clk_div_reg = 5'd19` -> `8 MHz / 40 = 200 kHz` (or `5'd9` -> `400 kHz`, within SD init spec).
  - Fast mode: `clk_div_reg = 5'd0` -> `8 MHz / 2 = 4.0 MHz` (16 `OSCIN` ticks/byte = **500 KB/s**).
- **Teensy bus grant immunity:** Change `sd_active` to `enable_reg & cs_reg` (drop `~prog_active`) so `SD_CS_N` stays asserted across Teensy grants.

### 2.5 Glitch-Free `SYS_PH2` Auto-Wait & Bus Qualification

1. **Detecting a stalled stream access (evaluated while `SYS_PH2 == 0`):**

       wire sd_stream_acc = ~sync_int & sd_sel & A2 & ~A1 & ~prog_active;
       wire sd_need_wait  = sd_stream_acc & enable_reg & cs_reg &
                            (RWB ? ~rx_hold_full : ~tx_hold_empty);

2. **Glitch-free `SYS_PH2` stretch:**
   Latch `sd_wait_hold` in `posedge OSCIN` **only when `SYS_PH2 == 0`** (or `sys_ph2_base == 0`), and release it when `!sd_need_wait` (or `in_reset` / `prog_active`). Gate `SYS_PH2` with `~sd_wait_hold`.
   - Because `SYS_PH2` is held low (max ~2 us per byte at `div=0`), the W65C816S pauses cleanly on both reads and writes while the `OSCIN` SPI engine completes the byte.
   - **Safety escape:** `sd_need_wait` is gated by `enable_reg & cs_reg` so an uninitialized or deselected SD controller can never lock up the CPU bus.
3. **True `SYS_PH2` strobe qualification:**
   Generate a single-cycle `OSCIN` strobe on the falling edge of the **actual gated `SYS_PH2`**:

       reg ph2_d;
       always @(posedge OSCIN or posedge in_reset)
           if (in_reset) ph2_d <= 1'b0;
           else          ph2_d <= SYS_PH2;
       wire ph2_fall = ph2_d & ~SYS_PH2;

   Qualify all CPU register reads/writes in `sd_spi_controller` with `ph2_fall`, and qualify `D_oe` with `SYS_PH2` instead of `sys_clk`. This eliminates spurious pops during BRK-halt, single-step, and slow mode.

---

## 3. SD-DOS Firmware Specification (`AIM-65-SD-DOS.s`)

### 3.1 Lockstep Update for Double Buffer + 16-bit Stream Read

Existing `SD_READ_SECTOR_LBA` primes 8 bytes into `SD_DATA` and polls `ST_RX_EMPTY`. With the Rev D.1 CPLD:
1. Prime **1 dummy `$FF`** byte into `SD_DATA` (`$A0E0`) to start the first byte shifting.
2. Switch to **16-bit A (`REP #0x20`), 8-bit X (`SEP #0x10`)** and read two 256-byte halves using `LDA long:SD_STREAM` (`$00A0E4`, which reads `$A0E4` then `$A0E5` with hardware auto-wait):

       ; First 256 bytes (16 bytes per iteration, 16 iterations -> 256 bytes)
       ; Note: X advances by 16 once at the end of the unrolled block (NOT per-word!)
       REP #0x20                 ; 16-bit A
       SEP #0x10                 ; 8-bit X, Y
       LDX #0
       SRSL_H1$:
           LDA long:SD_STREAM : STA (dp:DST_PTR),Y   ; or STA buf+0,X for fixed buffer
           ...                                       ; unroll x8 words (16 bytes)
           TXA : CLC : ADC #16 : TAX                 ; or 8x INX:INX without +2 offset
           BNE SRSL_H1$

   *(Implementation note: `SD_READ_SECTOR_LBA` writes to `(dp:DST_PTR),Y` in Bank `$1F`. With `REP #0x30` (16-bit A, X, Y), an 8x unrolled `LDA long:SD_STREAM` / `STA (dp:DST_PTR),Y` / `INY` / `INY` loop runs at ~8.5 cycles/byte (~470 KB/s at 4 MHz) and handles any buffer pointer in `DST_PTR` with zero bank-crossing issues.)*
3. **Final 2 bytes:** Read the last word from `SD_DATA` (`$A0E0`, after waiting `ST_RX_EMPTY==0`) or flush after reading the 2 CRC bytes so no stray `$FF` remains in `tx_hold`.

### 3.2 Lockstep Update for Double Buffer + 16-bit Stream Write

Existing `SD_WRITE_SECTOR_LBA` burst-pushes 8 bytes and drains 8 RX bytes. With Rev D.1:
1. Set `CTL_RX_DISCARD` (bit 5 of `$A0E1`) before the 512-byte payload.
2. Stream all 256 16-bit words directly via `LDA (dp:DST_PTR),Y` / `STA long:SD_STREAM` (`$00A0E4`) with hardware auto-wait — **no RX polling or draining required**.
3. Wait for `ST_BUSY == 0`, clear `CTL_RX_DISCARD`, then send the 2 dummy CRC bytes and read the `$05` data response token.

### 3.3 Optional High-Impact SD-DOS Win: `CMD18` Multi-Block Read

For contiguous `.PGZ` loads (`FAT_CMD_RUN`) and `LOAD_ENTRY`:
- Within a single FAT16 cluster (`FAT_SEC_PER_CLUS` = 8..128 sectors, 4–64 KB contiguous), issue **`CMD18` (READ_MULTIPLE_BLOCK)** once per cluster instead of `CMD17` per sector, and terminate with **`CMD12` (STOP_TRANSMISSION)** at the cluster boundary.
- Cuts per-sector command/token overhead by ~30–50% on 350 KB files (e.g., `PYTHON.PGZ`, `FORT.PGZ`), bringing a 350 KB load down to **~0.7 s**.

---

## 4. FUZIX Kernel Driver Specification (`fuzix/platform-neo/neosd.c`)

### 4.1 Phase 1 (Immediate, Zero CPLD Changes)

In `fuzix/platform-neo/neosd.c` line 27:

    void sd_spi_clock(bool go_fast)
    {
        sd_wait_idle();
        SD_CLK_DIV = go_fast ? 0 : 9;   /* 0 = 2.0 MHz @ 4 MHz sys_clk (was 1 = 1.0 MHz) */
    }

This immediately doubles FUZIX SD throughput with zero hardware changes.

### 4.2 Phase 2 (With Rev D.1 CPLD)

1. **Clock divider:** With `OSCIN = 8 MHz`, `SD_CLK_DIV = go_fast ? 0 : 19;` gives 200 kHz init and 4.0 MHz run (500 KB/s).
2. **Sector read (`sd_spi_receive_sector`):** Prime 1 `$FF` byte, then stream 256 16-bit words from `*(volatile uint16_t *)0x00A0E4` (or a small 16-bit assembly helper in `platform-neo/tricks.s`) into the FUZIX block buffer.
3. **Sector write (`sd_spi_transmit_sector`):** Set `CTL_RX_DISCARD`, stream 256 16-bit words to `*(volatile uint16_t *)0x00A0E4`, wait for `ST_BUSY == 0`, clear `CTL_RX_DISCARD`.
4. **IRQ cleanup:** Because `IRQ_EN` defaults to `0`, `sd_irq` no longer fires on `IRQ4B_N`. Remove the `__cpu_di()` / `neo_kbd_poll_fast()` workaround from `sd_spi_tx_byte()` and sector loops so keyboard and UART interrupts remain responsive during disk I/O.

---

## 5. Simulator & Verification Plan

### 5.1 Simulator Synchronization

Before deploying Rev D.1 to hardware, update the Python simulator's SD SPI device model to support:
- `$A0E4/$A0E5` 16-bit stream reads/writes.
- `CTL_RX_DISCARD` (bit 5) and `CTL_IRQ_EN` (bit 6) on `$A0E1`.
- 2-byte double-buffer semantics (so any remaining 8-byte FIFO priming bug in SD-DOS or FUZIX is caught immediately by pytest).

### 5.2 Verification Checklist

| Test | Target | Pass Criteria |
| :--- | :--- | :--- |
| **Quartus Fit (EPM570T100C5)** | CPLD Rev D.1 | Total LEs <= 70% (~400/570 LEs); `OSCIN` Fmax >= 16 MHz; zero combinational loops on `SYS_PH2`. |
| **SD-DOS Regression** | `pytest tests/test_sd_dos_*.py tests/test_sddos_run_pgz.py` | 100% pass with 2-byte double-buffer model. |
| **FUZIX Regression** | `pytest tests/test_fuzix_boot.py tests/test_fuzix_hardening.py tests/test_fuzix_net.py` | 100% pass; `fsck` clean after heavy read/write. |
| **Hardware Benchmark** | Real AIM-65 NEO + 350 KB `PYTHON.PGZ` | Load time <= 1.0 s (CMD17) / <= 0.75 s (CMD18); `CMP` byte-identical; CH9350 keyboard & Teensy FPU unaffected. |

---

## 6. Recommended Phased Rollout

1. **Phase 1 (Software-only, today):** Change `SD_CLK_DIV` in `fuzix/platform-neo/neosd.c` from `1` to `0` (instant 2x FUZIX speedup).
2. **Phase 2 (CPLD Rev D.1 + Simulator):** Implement double buffer, `OSCIN` 4 MHz SPI engine, `SYS_PH2` auto-wait, `ph2_fall` qualification, `$A0E4/$A0E5` alias, `RX_DISCARD`, and `IRQ_EN`. Verify Quartus fit (~175 LEs freed).
3. **Phase 3 (Driver Lockstep):** Update `AIM-65-SD-DOS.s` and `fuzix/platform-neo/neosd.c` to use 1-byte prime + 16-bit `$A0E4` streaming + `RX_DISCARD`. Run full pytest suite and hardware burn-in.
4. **Phase 4 (Optional SD-DOS `CMD18`):** Add per-cluster `CMD18`/`CMD12` multi-block reads to `FAT_CMD_RUN` and `LOAD_ENTRY` for maximum `.PGZ` load speed.