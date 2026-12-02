# AIM-65 NEO User Guide

Welcome to the **AIM-65 NEO**, an open-source 65C816 educational single-board computer inspired by the 1978 Rockwell AIM-65. This guide covers the hardware architecture, running the desktop simulator, connecting to physical hardware over USB, and using the interactive Monitor kernel.

---

## 1. Hardware Overview

The AIM-65 NEO pairs classic, transparent 6502/65C816 architecture with modern memory, programmable glue logic, and microcontroller I/O.

* **Processor — WDC W65C816S:** Starts in 100% 6502-compatible 8-bit emulation mode to run classic AIM-65 software natively, and switches seamlessly into 16-bit native mode with a 24-bit linear address space. Supports hardware single-step and clock control for cycle-by-cycle inspection.
* **I/O Controller — W65C22 (VIA):** Versatile Interface Adapter providing classic parallel I/O ports, timers, and interrupt/handshake lines compatible with the original AIM-65 ecosystem.
* **Memory — 2 MB SRAM & 512 KB Flash:**
  * **2 MB Static RAM (`$000000–$1FFFFF`):** Zero-wait-state RAM for user programs, C applications, and native on-target compilation.
  * **512 KB Flash (`$200000–$27FFFF`):** Non-volatile storage housing the Monitor kernel, SD-DOS, full-screen editor, 65C816 disassembler, and classic Language ROMs (BASIC, NMOS 6502 Assembler, Forth + Mathpack, PL/65, and Instant Pascal).
* **Bus Signal LEDs:** Dedicated LEDs across all address, data, and control bus signals provide immediate, real-time visual feedback during single-stepping, tracing, and hardware debugging.
* **Programmable Glue Logic (CPLD):** An onboard Altera MAX II (`EPM570T100C5`) CPLD handles address decoding, bank switching, and bus timing via open-source Verilog.
* **Teensy 4.1 NE:** High-speed co-processor bridging the 65C816 bus to modern host connectivity, USB serial, and storage/peripheral expansion.
* **Adafruit RP2040:** Dual-core co-processor providing dedicated peripheral control, modern I/O interfacing, and expansion flexibility.
* **Real-Time Clock (DS3231M RTC):** Battery-backed hardware RTC accessible from the Monitor, SD-DOS, and standard C `time()` APIs.

---

## 2. Running the Simulator (Terminal)

You can run the full AIM-65 NEO Monitor, SD-DOS, Language ROMs, and native compilers on macOS or Linux without physical hardware using the included simulator launcher.

### Prerequisites
* **Python 3.7+**
* **Calypsi 65816 toolchain** (`as65816`, `ln65816`, `cc65816`, `nlib`) in `PATH` (if building ROMs from source)

### Launching the Simulator
From the repository root, run:

```bash
./run_sim.sh -q
```

* If `build/rom/*.raw` or `build/os_sd.img` are missing, `run_sim.sh` automatically runs `make` to build all ROMs and the OS SD card image before booting.
* The script boots `aim65_neo_sim` (`--system neo`), mounts `build/os_sd.img`, and loads the full Flash memory map (`$200000–$27FFFF`).
* The simulator runs interactively inside your current terminal window. Once booted, you will see the AIM-65 NEO Monitor prompt (`<`).

*(Optional)* Pass extra simulator flags directly to the script:

```bash
./run_sim.sh --help
```

---

## 3. Connecting to Hardware over USB (Terminal)

Connect the AIM-65 NEO to your workstation via USB and open a serial terminal session.

### Step 1: Find the Serial Port

* **macOS:**
  ```bash
  ls /dev/cu.usb*
  ```
  Look for a device such as `/dev/cu.usbmodemXXXX` or `/dev/cu.usbserial-XXXX`.

* **Linux:**
  ```bash
  ls /dev/ttyACM* /dev/ttyUSB*
  ```
  Look for `/dev/ttyACM0` or `/dev/ttyUSB0`.

### Step 2: Open a Terminal Session

Use **115200 baud, 8N1** (8 data bits, no parity, 1 stop bit, no hardware flow control) with your preferred terminal emulator:

* **`screen` (macOS / Linux):**
  ```bash
  screen /dev/cu.usbmodemXXXX 115200
  ```
  *(To exit `screen`: press `Ctrl-A`, then `K`, then `Y`.)*

* **`picocom` (macOS / Linux):**
  ```bash
  picocom -b 115200 /dev/ttyACM0
  ```
  *(To exit `picocom`: press `Ctrl-A`, then `Ctrl-X`.)*

* **`minicom` (Linux / macOS):**
  ```bash
  minicom -D /dev/ttyACM0 -b 115200
  ```

### Step 3: Verify Connection
Press **Reset** on the AIM-65 NEO board (or press **Enter** in the terminal). The Monitor banner and `<` prompt should appear.

---

## 4. Monitor Commands Overview

At power-on or reset, the AIM-65 NEO boots into the modernized **Monitor kernel** (`<` prompt). Commands are single-character keys:

| Command | Action |
|---|---|
| **`M`** | Display memory contents in hex starting at an address |
| **`/`** | Alter memory contents directly in hex |
| **`Space`** | Advance to the next memory address while inspecting/editing |
| **`I`** | Interactive mnemonic entry (**extended to the full 65C816 instruction set**) |
| **`K`** | Live disassembler (**extended to the full 65C816 instruction set**) |
| **`R`** | Display CPU registers (`A`, `X`, `Y`, `S`, `P`, `PC`) |
| **`A` / `X` / `Y` / `P` / `S`** | Alter individual CPU registers |
| **`G`** | Execute program (`Go`) from current or specified `PC` |
| **`T`** | Single-step instruction execution |
| **`Z`** | Toggle instruction trace mode |
| **`B`** | Set a breakpoint |
| **`#`** | Clear breakpoints / execution traps |
| **`E`** | Launch the built-in `nano`-like full-screen text editor |
| **`L` / `D`** | Load and dump binaries over serial or storage |
| **`1`** | Select a Language ROM (`LANG=` -> `B` BASIC, `A` Assembler, `F` Forth, `L` PL/65, `P` Pascal) |
| **`5`** | Cold-start the selected Language ROM (BASIC, Forth, PL/65, Pascal) |
| **`N`** | Start the original NMOS 6502 2-pass Assembler (or warm-start selected ROM) |
| **`>`** | Enter **SD-DOS** (`SD>` prompt) for FAT16 file management and `.PGZ` execution |

### Quick Session Example (Monitor -> SD-DOS)

```text
< >
SD> LS
SD> CD /FORTRAN
SD> FORT SIEVE.FOR
WROTE SIEVE.PGZ
SD> RUN SIEVE
```
````
