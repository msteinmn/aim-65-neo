# AIM-65 NEO CPLD RTL & Testbench (`hdl/cpld/`)

This directory contains the Verilog RTL, Quartus II pin/timing constraints, and Icarus Verilog testbench for the **AIM-65 NEO CPLD** (`AIM65_control_4D`), targeting the **Altera / Intel MAX II `EPM570T100C5`** (TQFP-100).

## File Inventory

| File | Size | Purpose |
|---|---:|---|
| `AIM65_CPLD.v` | 40 KB | Top-level `AIM65_control_4D` (Rev D.0 linear 2.5 MB architecture) + `sd_spi_controller` (2-byte double-buffered 8 MHz `OSCIN` SPI engine with glitch-free `SYS_PH2` auto-wait). |
| `AIM65_CPLD.qsf` | 3.7 KB | Quartus II device settings (`EPM570T100C5`, unused pins tri-stated, hold-timing optimization) and all 72 TQFP-100 pin assignments. |
| `AIM65_CPLD.sdc` | 86 B | TimeQuest timing constraints (`OSCIN` = `8.000 MHz` / `125.000 ns` period + `derive_clock_uncertainty`). |
| `tb_cpld.v` | 12.6 KB | Self-checking Verilog testbench verifying 6 CPLD subsystems plus a `< 100 ns` `SYS_PH2` runt-pulse glitch monitor. |

## RTL Architecture Summary

* **Clocking & Reset:** Divides `8 MHz` `OSCIN` (`PIN_12`) by `2/4/8/16` (`4.0 / 2.0 / 1.0 / 0.5 MHz`) via `CKSEL1:0`, includes a `1 Hz` slow-mode divider with a 3-state glitch-free handover FSM, and gates `SYS_PH2` on reset, bus arbitration, `BRK` trap, hardware single-step, clock handover, and SD stream auto-wait (`sd_wait_hold`).
* **Linear 2.5 MB Memory Map:** Latches 65C816 bank address `BA0–BA7` from `D[7:0]` during `SYS_PH2` low (forced to `$00` in Emulation mode), decoding `$00:0000–$1F:FFFF` to 4 × 512 KB SRAM (`RAM_CS0..3`) and `$20:0000–$27:FFFF` to 512 KB Flash (`ROM_CS`).
* **Bank `$00` Overlays & Peripherals (`$00:A000–$00:AFFF`, `$00:E000–$00:FFFF`):**
  * `$00:A000–$00:A03F` — Config Reg 1 (`RAM_EN_E000`, `MON_WP`)
  * `$00:A040–$00:A07F` — Config Reg 2 (`FLASH_WR_EN`, `STEP_NMI_EN`, `BRK_TRAP_EN`, `SLOW_MODE_EN`)
  * `$00:A080–$00:A0BF` — CH9350 115200-baud UART keyboard receiver (with 2-FF `OSCIN` ↔ `sys_clk` CDC)
  * `$00:A0E0–$00:A0E7` — SD Card SPI Mode 0 controller (`$A0E0` data, `$A0E1` stat/ctl, `$A0E2` 5-bit `clk_div`, `$A0E3` hold flags, `$A0E4–$A0E5` 16-bit auto-wait stream window)
  * `$00:A800–$00:A83F` (`VIA_CS_N`), `$00:A840–$00:A87F` (`T_CS_N`, Teensy 4.1 FPU), `$00:A900–$00:A9FF` (`UART_CS`)
  * `$00:E000–$00:FFFF` — Monitor boot overlay (reads Flash `$20:E000` while `RAM_EN_E000 = 0`, writes through to Bank `$00` SRAM while `MON_WP = 0`)
* **Teensy Bus Arbitration (`BUS_REQ_N` / `BUS_ACK_N`):** 6-state FSM (`PROG_RST_HOLD` → `PROG_NORMAL` → `PROG_SAFE` → `PROG_TRI` → `PROG_ACK` → `PROG_RELEASE`) safely halts the 65C816 and tri-states Flash control/address lines for in-system Flash programming.

## Building, Simulating & Flashing

Run from the **AIM-65-NEO repository root**:

```bash
# 1. Synthesize & fit with Docker Quartus II 13.0sp1 (outputs build/cpld/AIM65_CPLD.pof + .svf)
make cpld

# 2. Run the Icarus Verilog RTL testbench (6 subsystems + SYS_PH2 runt-pulse check)
iverilog -g2005 -o /tmp/tb_cpld hdl/cpld/AIM65_CPLD.v hdl/cpld/tb_cpld.v && vvp /tmp/tb_cpld

# 3. Program the CPLD via the on-board Feather RP2040 DirtyJTAG programmer
make cpld-detect
make cpld-flash

# 4. Clean synthesis artifacts
make cpld-clean
```

### Related Documentation

* Full CPLD architecture & pinout spec: [`../../web/docs/CPLD/AIM_65_NEO_CPLD_Specification.md`](../../web/docs/CPLD/AIM_65_NEO_CPLD_Specification.md)
* On-board RP2040 JTAG programmer spec: [`../../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md`](../../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md)
* Synthesis helper script: `tools/build_cpld.sh`