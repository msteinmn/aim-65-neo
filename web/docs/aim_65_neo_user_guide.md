# AIM-65 NEO User Guide

Welcome to the **AIM-65 NEO**, an open-source 65C816 educational single-board computer inspired by the 1978 Rockwell AIM-65. This guide covers the hardware architecture, creating initial SD cards (single-OS and dual-boot), running the desktop simulator, connecting to and dual-booting physical hardware over USB, using the interactive Monitor kernel, and transferring files over USB UART.

---

## 1. Hardware Overview

The AIM-65 NEO pairs classic, transparent 6502/65C816 architecture with modern memory, programmable glue logic, and microcontroller I/O.

* **Processor — WDC W65C816S:** At reset, the Monitor copies itself from Flash (`$20:E000`) into Bank `$00` shadow SRAM (`$00:E000–$00:FFFF`) and runs in **65C816 Native 8-bit mode (`E=0, M=1, X=1`)** with full 24-bit linear addressing. Classic Language ROMs (`BASIC`, `Assembler`, `Forth`, `PL/65`, `Pascal`) automatically switch into 100% 6502-compatible **Emulation mode (`E=1`)** when launched, while modern C, Fortran, Go, MicroPython, 65C816 assembly, and **FUZIX 0.5** run in Native mode.
* **I/O Controller — W65C22 (VIA):** Versatile Interface Adapter (`$00:A800–$00:A80F`) providing parallel I/O ports, timers, and interrupt/handshake lines (including `PA6`/`CA1` SD Card Detect hot-swap IRQ). VIA Timer 1 also drives the 100 Hz preemptive scheduler tick under FUZIX 0.5, Go VM preemptive scheduling interrupts, and the MicroPython `time` module timebase.
* **Serial I/O — XR16M752 DUART:** Dual-channel hardware UART (`$00:A900–$00:A90F`) with hardware FIFO and Auto-RTS/CTS flow control (Channel A = console terminal, Channel B = auxiliary/I2C bridge).
* **Memory — 2 MB SRAM & 512 KB Flash:**
  * **2 MB Static RAM (`$000000–$1FFFFF`):** Zero-wait-state RAM for user programs, C applications, and native on-target compilation (`Bank $1F` is reserved for SD-DOS/Editor system BSS).
  * **512 KB Flash (`$200000–$27FFFF`):** Non-volatile storage housing the Monitor kernel, SD-DOS, full-screen editor, and 65C816 disassembler (Bank `$20`), classic Language ROMs (Banks `$21`–`$24`: BASIC, NMOS 6502 Assembler, Forth + Mathpack, PL/65, and Instant Pascal), the **16 KB Shared Math ROM** (`Math_ROM.raw`, Bank `$25`), free user/`FLASHRAW` space (Bank `$26`), and the packed **64 KB FUZIX 0.5 Kernel ROM** (`Fuzix_ROM.raw`, Bank `$27`).
* **Bus Signal LEDs:** Dedicated LEDs across all address, data, and control bus signals provide immediate, real-time visual feedback during single-stepping, slow-clock tracing, and hardware debugging.
* **Programmable Glue Logic (CPLD):** An onboard Altera MAX II (`EPM570T100C5`) CPLD handles address decoding, bank switching, shadow-RAM write protection, single-step/BRK-trap/slow-clock softswitches, and the hardware FIFO SD-Card SPI controller via open-source Verilog.
* **Teensy 4.1 Hardware FPU:** High-speed (600 MHz) ARM-based co-processor (`$00:A840–$00:A87F`) acting as a hardware FPU co-processor (modeled in the simulator alongside bus/FPU tests), bus logger/master, and Flash programmer.
* **Adafruit RP2040:** Dual-core co-processor serving as an on-board CPLD JTAG programmer and display driver (via I2C/SPI), with corresponding hardware/simulator test coverage.
* **Real-Time Clock (DS3231M RTC):** Battery-backed hardware RTC accessible from the Monitor (`T` / `0`), SD-DOS, and standard C `time()` APIs.
* **Expansion Connectors:** 80-pin expansion, SPI Display, PMOD Connector, CPLD Programming connector, VIA port connector, Reset button, clock selector switch, connector for CH9350 USB for e.g. keyboard.

### 1.1 Cold-Boot Sequence & Boot Options

At power-on or hardware reset (`$FFFC` -> `RESET_BOOT`), the AIM-65 NEO copies Bank `$20` Monitor ROM into Bank `$00:E000–$00:FFFF` shadow SRAM, initializes the VIA and DUART Channel A console, and invokes `FUZIX_AUTO_BOOT_ENTRY` in Bank `$20` SD-DOS. The boot path is selected automatically from the inserted SD card and keyboard state:

| Boot Condition | Detection Check | Result |
|---|---|---|
| **No SD card inserted** | VIA `PA6` card detect (`SD_CARD_PRESENT == 0`) | Enters the **AIM-65 Monitor** (`<` prompt) |
| **FAT16 SD-DOS card** (`build/os_sd.img`) | LBA 0 FAT VBR/BPB or MBR without a FUZIX partition | Enters the **AIM-65 Monitor** (`<` prompt) with SD-DOS (`>`) ready |
| **FUZIX SD card + key held (e.g., `ESC`)** | DUART Channel A RX FIFO ready (`$00:A905` bit 0) | **Rescue escape hatch** — skips FUZIX and stays in the **AIM-65 Monitor** (`<`) |
| **Corrupt / erased Bank `$27`** | Missing `"FZ81"` header or CRC16-CCITT mismatch against `$27:0008` | Safely falls back to the **AIM-65 Monitor** (`<` prompt) without touching Bank `$00` SRAM |
| **Dual-boot SD card, FAT16 active** (`make dual-sd`) | MBR has FAT16 (`$06`) + FUZIX (`$7F`/`$7E`), FUZIX not marked `$80` | Enters the **AIM-65 Monitor** (`<`); launch FUZIX on demand anytime from `SD>` with **`FUZIX`** (or `FUZIX 2`) |
| **FUZIX-only card** (`build/fuzix_sd.img`) or **Dual-boot card, FUZIX active** (`DUAL_ACTIVE=fuzix`) | Bank `$27` `"FZ81"` + CRC16-CCITT valid + FUZIX `$7F`/`$7E` partition (marked `$80` on dual cards) | Writes `"FZBT"` + `"hda<1..4>"` mailbox at `$00:04F0`, disables VIA IRQs, clears `MON_WP` (`CONFIG_REG_1 = $01`), `MVN`-unpacks Bank `$27` into Bank `$00` SRAM, and boots **FUZIX 0.5** directly to `/init` -> `-sh` (`# ` prompt, no `bootdev:` pause) |

---

## 2. Creating Initial SD Cards & Dual-Boot Media

Both the **Python simulator** and **physical AIM-65 NEO hardware** use the exact same raw sector-for-sector SD card images. Before booting FUZIX on real hardware, ensure the onboard 512 KB `SST39VF040` Flash also contains Bank `$27` (`Fuzix_ROM.raw`).

### 2.1 Choose & Build Your SD-Card Image

From the repository root, build the image that matches your workflow:

| Target Command | Output Image | Size & Partition Layout | Boot Behavior |
|---|---|---|---|
| `make os-sd` | `build/os_sd.img` | 32 MB — Partition 1: FAT16 (`$06`) with `/BIN/*.PGZ`, Fortran, Go, MicroPython, `/MONITOR.S` | Boots Monitor (`<`) / SD-DOS (`>`) |
| `make fuzix` | `build/fuzix_sd.img` | 17 MB — Partition 1: FUZIX 0.5 (`$7F`, `/dev/hda1`, 73 binaries incl. `/bin/python` & `/bin/fpu`) | Auto-boots FUZIX 0.5 directly (`# `) |
| `make fuzix-python` | `build/fuzix_sd.img` | Rebuilds `libc`/`libm`, FUZIX MicroPython v1.29.0 (`/bin/python`), and `fuzix_sd.img` | Auto-boots FUZIX 0.5 directly (`# `) |
| `make dual-sd` | `build/dual_sd.img` | 48 MB — Part 1 (`$06`, active `$80`): FAT16 SD-DOS (LBA `2048–65535`); Part 2 (`$7F`): FUZIX 0.5 (`/dev/hda2`, LBA `65536–98303`) | Boots Monitor (`<`); run `SD> FUZIX` on demand (default for `./run_sim.sh`) |
| `make dual-sd DUAL_ACTIVE=fuzix` | `build/dual_sd.img` | Same dual-boot layout, with Partition 2 (`$7F`) marked active (`$80`) | Auto-boots FUZIX 0.5 on `hda2`; hold `ESC` at reset for Monitor/SD-DOS |

To build everything needed for both **Flash** and a **dual-boot SD card** in one step:

```bash
# 1. Build ROMs, C runtime, utilities, Fortran, Go, Python, and FUZIX (Bank $27 + userland)
make && make fuzix

# 2. Assemble the unified 512 KB Flash image (Banks $20-$25 + Bank $27; Bank $26 erased 0xFF)
make flash-image    # -> build/rom/aim65_neo_flash_512k.bin

# 3. Create the dual-boot SD card image:
make dual-sd                        # Default: boots Monitor/SD-DOS (launch FUZIX via `SD> FUZIX`)
# OR:
make dual-sd DUAL_ACTIVE=fuzix      # Default: auto-boots FUZIX 0.5 on /dev/hda2
```

You can also toggle which partition is marked active (`$80`) on an already-built `os_sd.img` + `fuzix_sd.img` pair without rebuilding the userland:

```bash
python3 tools/build_dual_sd.py --active fat     # Boot Monitor / SD-DOS by default
python3 tools/build_dual_sd.py --active fuzix   # Auto-boot FUZIX 0.5 by default
```

### 2.2 Writing an Image to a Physical microSD Card (Real Hardware)

Any standard **SDHC microSD card** (2 GB–32 GB) works. Because the image includes the MBR partition table, write it to the **whole raw disk device** (not a partition like `disk2s1` or `sdb1`).

> **Warning:** Double-check the target disk identifier before running `dd`. Writing to the wrong device will erase that drive.

#### macOS

```bash
# 1. Insert your microSD card and identify its disk number (e.g., /dev/disk4)
diskutil list

# 2. Unmount any auto-mounted volumes on that card (keep the disk attached)
diskutil unmountDisk /dev/diskN

# 3. Write the image using the raw /dev/rdiskN node for high speed
sudo dd if=build/dual_sd.img of=/dev/rdiskN bs=1m status=progress
sync

# 4. Eject safely before removing the card
diskutil eject /dev/diskN
```

#### Linux

```bash
# 1. Identify the microSD device (e.g., /dev/sdb or /dev/mmcblk0)
lsblk

# 2. Unmount any auto-mounted partitions
sudo umount /dev/sdX* 2>/dev/null || true

# 3. Write the image and flush all buffers
sudo dd if=build/dual_sd.img of=/dev/sdX bs=1M conv=fsync status=progress
sync
```

### 2.3 Programming the 512 KB Flash for Dual-Boot Hardware

Real hardware requires the Bank `$20` Monitor/SD-DOS (with dual-boot MBR detection and `SD> FUZIX`) and Bank `$27` (`Fuzix_ROM.raw`) to be present in the `SST39VF040` Flash:

* **External Flash programmer (e.g., XGecu T48 / TL866):** Flash `build/rom/aim65_neo_flash_512k.bin` directly to the `SST39VF040`.
* **In-system via Teensy 4.1 co-processor or `FLASHRAW.PGZ`:** Program updated `Bank $20` (`AIM65_NEO_ROM.raw`) and `Bank $27` (`Fuzix_ROM.raw`) images in-system without removing the Flash chip.

### 2.4 Dual-Boot Card Maintenance & macOS Compatibility

* **macOS Finder / Linux Desktop:** Inserting a dual-boot microSD card into your host mounts **Partition 1 (FAT16 SD-DOS)** natively so you can drag-and-drop `.PGZ`, `.FOR`, `.GOZ`, or `.PY` files while **Partition 2 (FUZIX `$7F`)** remains safely untouched.
* **Safe On-Target Reformatting:** Running **`SD> INIT`** or Monitor **`8`** reformats **only Partition 1** (capped below Partition 2's starting LBA) and preserves MBR Partitions 2–4 intact.

---

## 3. Running the Simulator (SD-DOS, FUZIX & Dual-Boot)

You can run the full AIM-65 NEO Monitor, SD-DOS, Language ROMs, Shared Math ROM, native compilers, and dual-boot FUZIX 0.5 on macOS or Linux without physical hardware using `run_sim.sh`.

### Prerequisites
* **Python 3.7+**
* **Calypsi 65816 toolchain** (`as65816`, `ln65816`, `cc65816`, `nlib`) in `PATH` (if building ROMs or SD images from source)

### 3.1 Launching the Simulator (Default Dual-Boot Mode)

From the repository root, run:

```bash
./run_sim.sh -q
```

* `run_sim.sh` mounts **`build/dual_sd.img`** by default (auto-building ROMs and `build/dual_sd.img` if missing) and loads the complete Flash map (`$200000–$27FFFF`, including `Math_ROM.raw` at `$250000` and `Fuzix_ROM.raw` at `$270000`).
* With the default FAT16-active dual-boot layout, you land at the `ROCKWELL AIM 65` banner and Monitor prompt (`<`). Type `>` to enter `SD>` for FAT16 tools, or run **`SD> FUZIX`** anytime to cold-launch FUZIX 0.5 (with `/bin/python` MicroPython v1.29.0) on `/dev/hda2`.
* To mount a single-OS FAT16 SD-DOS image instead, pass `--sd-image build/os_sd.img`.

### 3.2 Running the Simulator with Dual-Boot (`build/dual_sd.img`)

#### Mode A — Boot into Monitor/SD-DOS, Launch FUZIX on Demand (Default)

Build the dual-boot image with FAT16 active and launch the simulator (`build/dual_sd.img` is the default):

```bash
make dual-sd
./run_sim.sh -q
```

The simulator boots to the Monitor `<` prompt. Enter SD-DOS and launch FUZIX whenever you want:

```text
ROCKWELL AIM 65
< >
SD> LS
SD> FUZIX
```

SD-DOS validates the `"FZ81"` magic and CRC16-CCITT checksum in Bank `$27`, writes `"FZBT"` + `"hda2"` into the `$00:04F0` boot mailbox, unpacks the FUZIX kernel into Bank `$00` SRAM via `MVN`, and boots straight into the FUZIX `# ` shell on `/dev/hda2` (no `bootdev:` prompt). You can also specify a partition explicitly with `SD> FUZIX 2`.

#### Mode B — Auto-Boot Directly into FUZIX 0.5 on Cold Reset

Build the dual-boot image with Partition 2 marked active (`$80`), then boot the simulator:

```bash
make dual-sd DUAL_ACTIVE=fuzix
./run_sim.sh -q
```

* At power-on, the simulator automatically detects the active `$7F` partition and boots directly into FUZIX 0.5 (`# ` prompt) with `/dev/hda2` mounted as root.
* To enter the Monitor/SD-DOS instead (using the rescue escape hatch), press a key such as **`ESC`** during cold boot—or rebuild with `python3 tools/build_dual_sd.py --active fat`.

#### Mode C — FUZIX-Only SD Image (`hda1`)

```bash
make fuzix
./run_sim.sh --sd-image build/fuzix_sd.img -q
```

> **Simulator persistence note:** Reads and writes inside the simulator update the mounted `.img` file directly on disk. Always run `sync` inside FUZIX before exiting the simulator (or copy `build/dual_sd.img` to a scratch file if you want a disposable session).

Pass extra simulator flags directly to `run_sim.sh` (e.g., `--debug`, `--trace`). The simulator is also used to execute the full regression test suite:

```bash
./run_sim.sh --help
```

---

## 4. Connecting to Hardware & Dual-Booting over USB (Terminal)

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

Use **115200 baud, 8N1** (8 data bits, no parity, 1 stop bit; Channel A also supports hardware RTS/CTS flow control under FUZIX for lossless terminal pastes) with your preferred terminal emulator:

* **`tools/neo.py term` (macOS / Linux — recommended for file transfers):**
  ```bash
  python3 tools/neo.py term --port /dev/cu.usbserial-XXXX
  ```
  *(Press `Ctrl-T` (or `Ctrl-]`) to open the `neo>` prompt for `put`/`get` file transfers without closing the serial connection; see Section 6.)*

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

### Step 3: Dual-Booting on Real Hardware

Insert your flashed microSD card into the AIM-65 NEO slot and press the **Reset** button on the board:

* **Dual-boot card (`active=fat`, default):** Boots to `ROCKWELL AIM 65` and the Monitor `<` prompt. Press `>` to use SD-DOS, vintage Language ROMs, Fortran, Go, or MicroPython. At any time, run **`SD> FUZIX`** (or `SD> FUZIX 2`) to cold-launch FUZIX 0.5 from Bank `$27` into the `# ` shell on `/dev/hda2`.
* **Dual-boot card (`active=fuzix`) or FUZIX-only card (`build/fuzix_sd.img`):** Unpacks Bank `$27` automatically and boots straight to the FUZIX 0.5 `# ` shell prompt.
* **Rescue escape hatch (`ESC`):** Hold **`ESC`** (or tap any key) in your terminal while pressing **Reset** to bypass FUZIX auto-boot and stay in the AIM-65 Monitor (`<`).
* **Switching back from FUZIX to Monitor/SD-DOS:** Always run **`sync`** at the FUZIX `# ` prompt to flush dirty blocks to the microSD card before pressing **Reset** (hold `ESC` if Partition 2 is marked active) or powering off.

---

## 5. Complete Monitor Command Reference

At power-on or reset, the AIM-65 NEO boots into the **Monitor kernel** (`<` prompt). Commands are single-character keys (case-insensitive). Addresses accept 16-bit (`AAAA`) or 24-bit (`BB:AAAA`, `BKBB:AAAA`, or 3–6 hex digits) formats.

### Memory Inspection, Editing & Assembly

| Command | Action |
|---|---|
| **`M`** | Display 16 bytes of memory in hex + ASCII starting at a 24-bit address (`BB:AAAA`) |
| **`Space`** | Display the next 16 bytes of memory (wraps across 64 KB bank boundaries) |
| **`/`** | Alter up to 16 consecutive memory locations in hex (`Space` skips a byte, `CR` ends early; verifies writes) |
| **`I`** | Interactive mnemonic entry / mini-assembler (**extended to the full 65C816 instruction set**, 24-bit `PB:PC`) |
| **`K`** | Live disassembler (**extended to the full 65C816 instruction set**, 24-bit `BB:AAAA` with optional instruction count) |

### 65C816 CPU Registers & Execution Control

| Command | Action |
|---|---|
| **`R`** | Display saved 65C816 registers: `PB:**** PS AAAA XXXX YYYY SSSS DB DPPP EE` |
| **`*`** | Alter 24-bit Program Counter & Program Bank (`PB:PC`) |
| **`A` / `X` / `Y`** | Alter Accumulator (`C`), `X`, or `Y` (4 hex digits in Native mode; 2 hex digits in Emulation mode) |
| **`P`** | Alter 8-bit Processor Status Register (`PS`) |
| **`S`** | Alter 16-bit Stack Pointer (`SH:SL`; `SH` is forced to `$01` in Emulation mode) |
| **`J`** | Alter 8-bit Data Bank Register (`DBR`) |
| **`W`** | Alter 16-bit Direct Page Register (`DPR`) |
| **`C`** | Alter CPU Emulation Mode flag (`00` = Native 65C816, `01` = Emulation 6502) |
| **`G`** | Go (execute) at `PB:PC` with optional step count (`Space` = run continuously, `CR` = 1 step) |

### Breakpoints, Tracing & Hardware CPLD Softswitches

| Command | Action |
|---|---|
| **`B`** | Set one of 4 software breakpoints (`0`–`3`) at a 24-bit address (`BB:AAAA`) |
| **`?`** | Display all 4 configured 24-bit breakpoint addresses |
| **`#`** | Clear all 4 breakpoints and disable `BKFLG` |
| **`4`** | Toggle software breakpoint checking (`ON` / `OFF`) during single-step NMI |
| **`H`** | Display the last 5 `PB:PC` addresses from the single-step trace history ring |
| **`V`** | Toggle register display (`REGF`) before each single-step (`ON` / `OFF`) |
| **`Z`** | Toggle disassembly trace (`DISFLG`) before each single-step (`ON` / `OFF`) |
| **`Q`** | Toggle hardware **Single-Step NMI** (`SS ON` / `SS OFF`; mutually exclusive with `U`) |
| **`U`** | Toggle hardware **BRK Trap** (`TRAP ON` / `TRAP OFF`; mutually exclusive with `Q`) |
| **`O`** | Toggle **Slow Clock** mode (`SLOW ON` ~1 Hz user execution / `SLOW OFF` full speed) |
| **`F`** | Toggle **Flash Write Enable** (`FLASH EN` / `FLASH DIS`; default OFF) |

### Editors, Language ROMs & User Hook

| Command | Action |
|---|---|
| **`E`** | Launch the original AIM-65 line text editor |
| **`2`** | Launch the built-in `nano`-like full-screen text editor (**cold start**) |
| **`3`** | Re-enter the full-screen text editor (**warm start**, preserving buffer) |
| **`1`** | Select & copy a Language ROM from Flash into Bank `$00` (`LANG=` -> `B` BASIC, `A` Assembler, `F` Forth + Mathpack, `L` PL/65, `P` Pascal) |
| **`5`** | Cold-start the loaded Language ROM (`$B000`, Emulation mode) |
| **`6`** | Warm-start the loaded Language ROM (`$B003`, Emulation mode) |
| **`N`** | Start the NMOS 6502 2-Pass Assembler (`$D000`, Emulation mode; or Forth Mathpack) |
| **`9`** | Execute user-defined hook vector (`KEYF3` at `$00:A892`; defaults to safe `RTS`) |

### SD-Card Storage & Real-Time Clock (RTC)

| Command | Action |
|---|---|
| **`>`** | Enter the interactive **SD-DOS** shell (`SD>` prompt) for FAT16 file management, `.PGZ` execution, and `FUZIX` launch |
| **`7`** | View current SD-Card directory (`FILENAME EXT SIZE SECT`) |
| **`8`** | Initialize / format Partition 1 as FAT16 (`ERASE ALL?` confirmation; preserves MBR Partitions 2–4 such as FUZIX `$7F`/`$7E`) |
| **`L`** | Load a binary file (`> 64 KB` multi-bank capable) from SD-Card into 24-bit SRAM (`$00:0200–$00:9FFF` or `$01:0000–$1E:FFFF`) |
| **`D`** | Dump an inclusive 24-bit memory range (`FROM=`..`TO=`, `> 64 KB` multi-bank capable across `$00:0200–$00:9FFF` or `$01:0000–$1E:FFFF`) to a new SD-Card file |
| **`T`** | Display current DS3231M RTC date & time *(Note: takes precedence over legacy line-editor re-entry `REENTR`)* |
| **`0`** | Set current DS3231M RTC date & time |

### Quick Session Example (Monitor -> SD-DOS -> FUZIX)

SD-DOS accepts lowercase and uppercase input. Pressing **`TAB`** expands paths (in uppercase, matching FAT16) or lists matching candidates below the prompt, wildcard `*` and `?` accepted:

```text
< >
SD> LS
SD> CD /FORTRAN
SD> FORT SIEVE.FOR
WROTE SIEVE.PGZ
SD> SIEVE
PRIMES UP TO 100 = 25
SD> FUZIX
```

```text
SD> help
LS CD PWD MKDIR RMDIR RM DEL CP MV CMP CAT HEX GREP SED FIND CUT DIFF RUN FREE STAT INIT FUZIX HELP
```

---

## 6. Transferring Files over USB UART (`tools/neo.py`)

You can copy files directly between your workstation and the AIM-65 NEO FAT16 SD card over the console USB-serial cable—without removing the SD card. The Monitor automatically detects the transfer preamble while idle at the `<` prompt, hands off to SD-DOS, validates 512-byte blocks with CRC-16, and returns cleanly to `<`.

### Prerequisites
* **Python 3.7+** and **`pyserial`** (installed automatically via `make setup-deps`).
* AIM-65 NEO sitting at the **Monitor `<` prompt**.

### Port Selection
`tools/neo.py` resolves the serial port in this order:
1. `--port /dev/cu.usbserial-XXXX` (explicit CLI flag)
2. `NEO_PORT` environment variable (`export NEO_PORT=/dev/cu.usbserial-XXXX`)
3. Auto-detection of a single `/dev/cu.usbserial*` device on macOS

### Option A: Single-Cable Interactive Terminal (`term`)
Keep one terminal session open and switch to file transfers at any time with **`Ctrl-T`** (or **`Ctrl-]`**):

```bash
python3 tools/neo.py term
```

While at the AIM-65 NEO `<` prompt, press **`Ctrl-T`** (or **`Ctrl-]`**) to enter the local `neo>` menu:

```text
neo> put build/calypsi/pgz/HELLO.PGZ /BIN/HELLO.PGZ
PUT complete: build/calypsi/pgz/HELLO.PGZ -> /BIN/HELLO.PGZ (4096 bytes)

neo> get /MONITOR.S ./MONITOR.S
GET complete: /MONITOR.S -> MONITOR.S (32768 bytes)

neo> c
```

Available `neo>` commands:
* `put <local_file> <neo_path>` — Send a local file to the NEO SD card (overwrites existing regular files).
* `get <neo_path> <local_file>` — Download a file from the NEO SD card to your workstation.
* `c` (or empty Enter) — Return to the live serial terminal.
* `help` — Show command usage.
* `exit` — Close the serial terminal and quit `neo.py`.

### Option B: Direct CLI (`put` / `get`)
When no other terminal emulator has the serial port open, run `put` or `get` directly from your shell:

```bash
# Push a .PGZ or .GOZ file from your Mac/Linux host to the NEO SD card
python3 tools/neo.py put ./HELLO.GOZ /GO/HELLO.GOZ --port /dev/cu.usbserial-XXXX

# Pull a file from the NEO SD card to your workstation
python3 tools/neo.py get /FORTRAN/SIEVE.FOR ./SIEVE.FOR --port /dev/cu.usbserial-XXXX
```

During transfer, the NEO console displays `RECEIVING` (for `put`) or `SENDING` (for `get`), followed by `DONE` (or `ERR` on missing file / I/O error) before returning to `<`.
