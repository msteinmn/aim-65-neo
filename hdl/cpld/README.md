# AIM-65 NEO CPLD RTL & Testbench (`hdl/cpld/`)

This directory contains the Verilog RTL, Quartus II pin/timing constraints, and Icarus Verilog testbench for the **AIM-65 NEO CPLD** (`AIM65_control_4D`, **Rev E.0**), targeting the **Altera / Intel MAX II `EPM570T100C5`** (TQFP-100).

## File Inventory

| File | Purpose |
|---|---|
| `AIM65_CPLD.v` | Top-level `AIM65_control_4D` (Rev E.0 flat 2.5 MB architecture, `16 MHz` `OSCIN` -> `8 / 4 / 2 / 1 MHz` registered `SYS_PH2`) + `sd_spi_controller` (2-byte double-buffered `16 MHz` shared SPI Mode 0/1 master for SD Card + SPI RTC with `SYS_PH2` auto-wait). |
| `AIM65_CPLD.qsf` | Quartus II device settings (`EPM570T100C5`, unused pins tri-stated, hold-timing optimization) and all 68 TQFP-100 pin assignments (`PIN_73-76` freed). |
| `AIM65_CPLD.sdc` | TimeQuest timing constraints (`OSCIN` = `16.000 MHz` / `62.500 ns`, generated `SYS_PH2_REG`/`SYS_PH2_OUT`, false paths, and 65C816 bus I/O delay budgets). |
| `tb_cpld.v` | Self-checking Verilog testbench verifying 11 CPLD subsystems across all 4 clock speeds, a `< 55 ns` `SYS_PH2` runt-pulse glitch monitor, and optional `+vcd=` waveform dumping. |
| `../../tools/check_cpld_timing.py` | Automated Quartus report gate verifying `OSCIN` Fmax, Setup/Hold/Recovery/Removal slack & TNS, hazard-free bank latches, and EPM570 LE capacity. |

## RTL Architecture Summary (Rev E.0)

* **Single-Domain Clocking & Reset:** Divides `16 MHz` `OSCIN` (`PIN_12`) into a registered, glitch-free `SYS_PH2` at `8.0 / 4.0 / 2.0 / 1.0 MHz` via `CKSEL1:0`, includes a parameterized `1 Hz` slow-mode divider with glitch-free handover, and commits all CPU-domain state on `cpu_cycle_end` (true falling edge of `SYS_PH2` qualified by `RDY`).
* **Flat 2.5 MB Linear Memory Map:** Uses an 8-bit transparent bank latch (`addr_high_latch[0..7]`, hazard-free on `GCLK2`) open during `SYS_PH2` low so `BA0-BA7` and chip selects settle before `SYS_PH2` rises. `BA0-BA2` directly drive `A16-A18` on all 4 x 512 KB SRAMs (`$00:0000-$1F:FFFF`, `RAM_CS0..3`) and the 512 KB Flash (`$20:0000-$27:FFFF`, `ROM_CS`). At `8 MHz`, reads from 70 ns Flash automatically insert one `+62.5 ns` low wait tick.
* **Bank `$00` Overlays & Peripherals (`$00:A000-$00:AFFF`, `$00:E000-$00:FFFF`):**
  * `$00:A000-$00:A03F` — Config Reg 1 (`D[0]` = `RAM_EN_E000`, `D[1]` = `MON_WP`)
  * `$00:A040-$00:A07F` — Config Reg 2 (`D[0]` = `FLASH_WR_EN`, `D[1]` = `STEP_NMI_EN`, `D[2]` = `BRK_TRAP_EN`, `D[3]` = `SLOW_MODE_EN`)
  * `$00:A080-$00:A0BF` — CH9350 115200-baud UART keyboard receiver (`KBD_RX` on `PIN_81`, `IRQ4B_N`)
  * `$00:A0E0-$00:A0E7` — Shared SPI Master (`$A0E0` data, `$A0E1` stat/ctl with `D[5]` = `DEV_SEL` `0:SD_CS_N / 1:RTC_CS_N` and `D[6]` = `CPHA` `0:Mode 0 / 1:Mode 1`, `$A0E2` 5-bit `clk_div` defaulting to `19` = `400 kHz`, `$A0E3` hold flags, `$A0E4-$A0E5` 16-bit auto-wait stream window)
  * `$00:A800-$00:A83F` (`VIA_CS_N`), `$00:A840-$00:A87F` (`T_CS_N`, Teensy 4.1 FPU), `$00:A880-$00:A8BF` (`COPROC_CS_N` on `PIN_71`, ungated for 8 MHz Pico 2 W PIO), `$00:A900-$00:A9FF` (`UART_CS`)
  * `$00:E000-$00:FFFF` — Cold-boot overlay (reads Flash `$20:E000` while `RAM_EN_E000 = 0`, writes through to Bank `$00` SRAM while `MON_WP = 0`)
* **Teensy 4.1 Bus Arbitration (`BUS_REQ_N` / `BUS_ACK_N`):** 6-state FSM halts `SYS_PH2`, deasserts `CPU_BE`, and tri-states `ROM_CS`, `OEB`, `WEB`, and `BA0-BA2` for in-system 512 KB Flash programming while holding SRAM and peripheral chip selects inactive.
* **Status LED:** `Debug_LED` (`PIN_14`, active-high) drives NPN transistor `Q4` (`SS8050`) instead of tapping `OSCIN` directly.

## Verified Fit & Timing Summary (Rev E.0)

* **Logic Elements:** `392 / 570` (`69%`)
* **Device Pins:** `68 / 76` (`89%`)
* **OSCIN Restricted Fmax:** `16.38 MHz` (`+1.456 ns` setup slack, `+1.398 ns` hold slack, `0.000` TNS)
* **SYS_PH2_REG Timing:** `+34.774 ns` setup slack, `+1.364 ns` hold slack, `0.000` TNS
* **Recovery / Removal:** `+52.209 ns` / `+8.108 ns` (`OSCIN`), `+55.409 ns` / `+2.767 ns` (`SYS_PH2_REG`), `0.000` TNS
* **Inferred Latches:** `8 / 8` (`addr_high_latch[0..7]` on `GCLK2`, all verified `Free of Timing Hazards = yes`)

## Building, Simulating, Verifying & Flashing

Run from the **AIM-65-NEO repository root**:

* `make cpld-test` — Compile with `iverilog -g2005 -Wall` (0 warnings) and run all 11 self-checking RTL suites + runt-pulse monitor.
* `make cpld-test-wave` — Run `tb_cpld.v` and write `build/cpld/tb_cpld.vcd` for GTKWave / Surfer inspection.
* `make cpld` — Run `cpld-test`, synthesize and fit via Docker Quartus II 13.0sp1 (`./tools/build_cpld.sh` -> `build/cpld/AIM65_CPLD.pof` + `.svf`), and run `make cpld-verify`.
* `make cpld-verify` — Audit Quartus `.sta.rpt`, `.map.rpt`, and `.fit.rpt` via `tools/check_cpld_timing.py`.
* `make cpld-detect` / `make cpld-flash` — Detect or program the EPM570 via the on-board DirtyJTAG programmer (`openFPGALoader`).
* `make cpld-clean` — Remove `build/cpld` synthesis and simulation artifacts.

## Related Documentation

* Full CPLD architecture & pinout spec: [`../../web/docs/CPLD/AIM_65_NEO_CPLD_Specification.md`](../../web/docs/CPLD/AIM_65_NEO_CPLD_Specification.md)
* On-board JTAG programmer spec: [`../../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md`](../../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md)
* Synthesis helper script: `../../tools/build_cpld.sh`
* Timing & latch audit script: `../../tools/check_cpld_timing.py`