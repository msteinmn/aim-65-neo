# AIM-65 NEO Co-Processor Firmware (`firmware/`)

`firmware/` contains the C/C++ firmware and host-side simulation harnesses for the two on-board co-processors on the **AIM-65 NEO**:

1. **`rp2040_jtag/`** — **Adafruit Feather RP2040 (USB Type A Host)**: Dual-function firmware providing an on-board **DirtyJTAG v2 CPLD programmer** and the **80×24 VT100 I²C-to-SPI TFT console driver** (used as `/dev/tty5` in FUZIX and as the standalone display).
2. **`teensy_fpu/`** — **Teensy 4.1 NE (600 MHz ARM Cortex-M7)**: Memory-mapped **IEEE-754 hardware FPU co-processor** (`$00:A840–$00:A87F`, CPLD `T_CS_N`) accelerating Bank `$25` `Math_ROM.raw` calls transparently across Monitor/SD-DOS and FUZIX.

---

## 1. Feather RP2040 Firmware (`firmware/rp2040_jtag/`)

### File Inventory

| File | Size | Role |
|---|---:|---|
| `rp2040_jtag.ino` | 3.6 KB | Top-level Arduino (`arduino-pico` + Adafruit TinyUSB) sketch coordinating the DirtyJTAG USB vendor interface and the I²C/SPI VT100 display loop. |
| `djtag_core.h` | 5.9 KB | DirtyJTAG v2 protocol engine (`CMD_INFO`, `CMD_FREQ`, `CMD_XFER`, `CMD_SETSIG`, `CMD_CLK`) with automatic Hi-Z idle release. |
| `term_ring.h` | 2.4 KB | Lock-free ring buffer decoupling I²C slave receive events from TFT rendering. |
| `term_vt100.h` | 24.1 KB | 80×24 VT100/ANSI escape-sequence parser, cursor state, scrolling, and character-cell grid. |
| `spi_tft_dma.h` | 12.3 KB | High-speed DMA-backed SPI TFT display renderer (`SCK`/`MO`/`MI` on `GPIO14`/`15`/`8`). |
| `test/test_djtag_sim.cpp` | 9.0 KB | Host C++ simulation test verifying JTAG TAP state transitions and Hi-Z idle enforcement. |

### Hardware Interface & Safety Rules

* **CPLD JTAG Pins (via 100 Ω series resistors `R155–R158`, shared with `J15`):**
  * `TMS` = `D4` (`GPIO4`, CPLD Pin 22)
  * `TDI` = `D5` (`GPIO5`, CPLD Pin 23)
  * `TCK` = `D6` (`GPIO6`, CPLD Pin 24)
  * `TDO` = `D9` (`GPIO9`, CPLD Pin 25)
* **Hi-Z Idle Rule:** Whenever no JTAG transfer is active (at boot, after a 500 ms idle timeout, or on USB disconnect), `GPIO4`, `GPIO5`, `GPIO6`, and `GPIO9` are switched to `INPUT` (Hi-Z) so an external programmer attached to `J15` never encounters bus contention.
* **Display Bus:** I²C slave (`SDA`/`SCL` on `GPIO2`/`GPIO3`, address `0x03`, bridged from XR68M752 UART Channel B via SC18IM704) feeds `term_vt100.h` → `spi_tft_dma.h`.

### Building, Testing & Flashing

```bash
# 1. Run host-side virtual JTAG TAP + Hi-Z simulation test
make rp2040-jtag-host

# 2. Build firmware UF2 (build/rp2040_jtag/rp2040_jtag.ino.uf2)
make rp2040-jtag

# 3. Verify CPLD JTAG detection and flash build/cpld/AIM65_CPLD.svf via openFPGALoader
make cpld-detect
make cpld-flash

# 4. Run Python/FUZIX display & /dev/tty5 simulator suites
.venv/bin/pytest -p no:sugar -v tests/test_rp2040_display.py tests/test_fuzix_tty5.py
```

*(For Arduino IDE flashing, select **Board:** `Adafruit Feather RP2040 USB Host` and **USB Stack:** `Adafruit TinyUSB`. See [`../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md`](../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md).)*

---

## 2. Teensy 4.1 NE Hardware FPU Firmware (`firmware/teensy_fpu/`)

### File Inventory

| File | Size | Role |
|---|---:|---|
| `include/bus_iface.h` | 3.6 KB | Rev B IMXRT1062 single-register `GPIO6` bus macros (`D0–D7` = `GPIO6[23:16]`, `A0–A7` = `GPIO6[31:24]`, `SYS_PH2` = `GPIO6[2]`, `/T_CS` = Pin 13 / `GPIO7[3]`, `RWB` = `GPIO8[23]`) and MMIO register offsets (`$00:A840–$00:A850`). |
| `include/fpu_core.h` | 1.4 KB | Core FPU state struct, 22 command opcodes (`0..21` + `$FF` reset), `FPU_MAGIC` (`$54`), `FPU_VER` (`$10`), and FTZ/error status flags. |
| `src/fpu_core.cpp` | 10.3 KB | Hardware IEEE-754 binary32 & `int32` execution engine (`-O3 -mcpu=cortex-m7 -mfpu=fpv5-d16 -mfloat-abi=hard`, `FPSCR.FZ = 1` Flush-To-Zero) matching `Math_ROM.raw` semantics. |
| `src/main.cpp` | 1.8 KB | `FASTRUN` ITCM bus-service loop (`service_bus_cycle()`), interrupt-masked read drive, and immediate Hi-Z release on `SYS_PH2` falling edge. |
| `teensy_fpu.ino` | 66 B | Arduino IDE entry wrapper for `src/main.cpp`. |
| `platformio.ini` | 191 B | PlatformIO Teensy 4.1 build configuration. |
| `Makefile` | 1.0 KB | Builds host simulation binaries (`build/test_bus_sim`, `build/test_bus_sim_trdy`) and shared library (`build/libteensy_fpu.dylib`) for Python `ctypes` differential tests. |
| `test/test_bus_sim.cpp` | 13.7 KB | Host C++ bus-cycle simulator testing all 22 opcodes, FTZ, `BUSY`/`ERR` flags, and optional `/T_RDY` wait-state stretching. |

### Electrical Safety & Bus Rules

* **All Non-Data Pins Hi-Z:** In FPU slave mode, all bus pins remain `INPUT` (Hi-Z). Only `D0–D7` (`GPIO6[23:16]`) are driven as outputs during a valid CPU read (`/T_CS == 0 && RWB == 1`), wrapped in `__disable_irq()` / `__enable_irq()`, and released back to Hi-Z (`GPIO6_GDIR &= ~0x00FF0000`) immediately when `SYS_PH2` falls so the 65C816 can multiplex `BA0–BA7` without contention.
* **`PROG_REQ` (`BUS_REQ_N`) & `RAM_CS0`:** Keep `PROG_REQ` high/Hi-Z and `RAM_CS0` strictly `INPUT` (Hi-Z) in FPU mode.

### Building & Testing

```bash
# 1. Build & run host C++ FPU/bus simulation (also builds build/libteensy_fpu.dylib)
make teensy-fpu-host
# or directly:
make -C firmware/teensy_fpu test

# 2. Run Python/65C816 differential parity & FPU tests
.venv/bin/pytest -p no:sugar -v \
  tests/test_teensy_firmware_cpp.py \
  tests/test_teensy_fpu_device.py \
  tests/test_math_rom_teensy_parity.py \
  tests/test_fpu_e2e.py \
  tests/test_fuzix_math_rom.py

# 3. Build/upload to physical Teensy 4.1 NE (PlatformIO)
pio run -d firmware/teensy_fpu -t upload
```

### Related Documentation

* Shared Bank `$25` Math ROM: [`../src/math_rom/README.md`](../src/math_rom/README.md)
* Teensy 4.1 FPU architecture & Rev B pinout: [`../web/docs/Math_ROM/Teensy_FPU_CoProcessor_Spec.md`](../web/docs/Math_ROM/Teensy_FPU_CoProcessor_Spec.md)
* RP2040 JTAG programmer spec: [`../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md`](../web/docs/CPLD/RP2040_CPLD_Programmer_Spec.md)