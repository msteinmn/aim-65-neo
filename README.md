![AIM-65 NEO](web/assets/img/AIM-65_NEO_Intro.jpg)

# AIM-65 NEO

**AIM-65 NEO** is a modern reimagining of the classic Rockwell AIM-65 single-board computer, built specifically for **educators, students, and curious builders** who want to understand how a computer works from high-level languages and a multi-process Unix OS all the way down to bus signals, timers, and memory banks.

Powered by the WDC **65C816** (16-bit 6502-compatible) microprocessor, the NEO bridges vintage computer architecture with modern conveniences: FAT16 SD-card storage and **dual-boot SD-DOS + FUZIX 0.5 Unix**, USB serial console with multiplexed terminals and TCP/TLS/UDP networking, standalone LCD/keyboard I/O, hardware RTC, co-processor support, and clock control from **8 MHz down to 1 Hz or single-step** execution.

> **Project website & full documentation:** [https://aim65.caliviaconsult.com/](https://aim65.caliviaconsult.com/)

---

## Built for Learning Computer Systems from the Metal Up

Modern computers hide hardware behind layers of abstraction. AIM-65 NEO makes every layer inspectable, tangible, and hackable:

* **Slow Clock & Single-Step Inspection:** Slow the clock down to 1 Hz or single-step instructions to watch buses, registers, and peripherals in action.
* **End-to-End Stack Visibility:** Trace a program from high-level source code (**Python**, **Go**, **C**, **Fortran**, **Pascal**, **BASIC** / **uBASIC**, **Forth**, **PL/65**, or native **65C816 assembly**) or a live **FUZIX 0.5** Unix shell down to 65C816 machine instructions, Flash ROM banks, SRAM banks, and SD-card sectors.
* **Real Hardware + Full Simulator:** Experiment on real hardware or run the 550+-test Python hardware-accurate system simulator (including dual-boot SD-DOS/FUZIX, native FUZIX toolchain tests, and the 3-way differential Go test harness) on macOS or Linux.

---

## Hardware Capabilities & Specifications

| Subsystem | Specification & Capabilities |
| :--- | :--- |
| **CPU** | WDC **65C816** (6502-compatible 8/16-bit core with 24-bit addressing), running up to **8 MHz** and down to **1 Hz** / single-step |
| **Memory** | **2 MB SRAM** (`$000000–$1FFFFF`) and **512 KB Flash** (`$200000–$27FFFF`), including the **16 KB Shared Math ROM** (`$250000–$253FFF`) and packed **64 KB FUZIX 0.5 Kernel ROM** (`$270000–$27FFFF`) |
| **VIA 65C22 and UART** | Allocated in `$00A000–$00AFFF`, dual-channel XR16M752 DUART, I²C master, USB serial bridge, DS3231M RTC, and 100 Hz timer interrupts |
| **Co-Processors** | **Teensy 4.1** hardware FPU co-processor, bus logger & Flash programmer (with simulator support) and **Adafruit RP2040** CPLD JTAG programmer & display driver (with dedicated test coverage) |
| **Storage & Dual-Boot** | Hardware SPI FIFO **SD-card** controller supporting FAT16 SD-DOS (`.PGZ` / `.GOZ` loading), FUZIX 0.5 root partitions, or **single-card dual-boot** (Part 1 FAT16 + Part 2 FUZIX `hda2`) |
| **I/O, Console & Networking** | Single USB serial UART console supporting `tools/neo.py` file transfer and **NEO-MUX v1** (`tools/neo_term.py`) for multi-pane terminals (`/dev/tty1`–`/dev/tty4`) + host-proxied TCP/TLS/UDP sockets (`/dev/sock0`–`/dev/sock3`), plus standalone LCD & USB keyboard support and 65C22 VIA timers/I/O |
| **Glue Logic** | **Altera MAX II EPM570** CPLD (synthesized in one command via Docker Quartus — no local Quartus install required) |

---

## The Software Stack: Monitor to Modern Languages & Unix

AIM-65 NEO layers a clean, inspectable software stack from low-level system control up to modern runtimes and a preemptive Unix operating system:

1. **Monitor & Screen Editor:** Native 65C816 Monitor (preserving classic AIM-65 workflows plus single-step and slow-clock debugging), 65C816 mnemonic entry and disassembler, breakpoints, register/memory inspection, and a built-in nano-style full-screen text editor.
2. **SD-DOS & `.PGZ` Utilities:** FAT16 filesystem with TAB completion, wildcards, `.PGZ` loader, USB UART file transfers (`tools/neo.py`), on-demand `FUZIX` launcher, and Unix-style tools (`MORE`, `HEAD`, `TAIL`, `WC`, `GREP`, `SED`, `FIND`, `CUT`, `DIFF`, `PATCH`, `FLASHRAW`).
3. **Legacy AIM-65 Languages (Byte-Exact ROM Parity):** Original **BASIC**, **Assembler**, **Forth + Math Pack**, **PL/65**, and **Pascal**, disassembled and re-linked with byte-exact SHA-256 parity verification.
4. **Fortran 77 (`FORT`):** Compiler available both as a native host cross-compiler (`fort_host`) and as a self-hosted `.PGZ` (`FORT.PGZ`) running on the NEO, linked against the Bank `$25` Shared Math ROM.
5. **C (`Calypsi 65816`):** C-Runtime with `libaim65neo.a`, standard `libc` stubs and headers, SD-DOS/RTC/VIA/Math ROM headers and file system operations, and `.PGZ` / `.HEX` executables.
6. **Go (`gozc` + `/BIN/GO.PGZ`):** Bytecode compiler (`gozc`) on macOS/Linux paired with a native 65C816 Go VM (`/BIN/GO.PGZ`) featuring a Bank `$01` streaming loader, **256 KB BiBOP GC heap** across Banks `$08–$0B`, assembly hot-path dispatch, goroutines, channels, maps, closures, interfaces, and `defer`/`panic`/`recover` with an IRQ-based preemptive scheduler and full NEO hardware support.
7. **Python 3 (`/BIN/PYTHON.PGZ` & FUZIX `/bin/python`):** MicroPython v1.29.0 available both bare-metal under SD-DOS (`/BIN/PYTHON.PGZ`) and as a native 10-bank FUZIX userland executable (`/bin/python`, 256 KiB split GC heap, Bank `$25` `Math_ROM.raw` + Teensy FPU, POSIX `open()`/`os`/`time`, pipes, raw-`termios` REPL with `Ctrl-C`, root-gated `machine` HAL for `/dev/rtc` + VIA `Pin`/`Signal`/`SoftSPI`, and concurrent multi-process execution).
8. **uBASIC (`/bin/ubasic` on FUZIX):** Multi-bank (`MB81`) interactive BASIC interpreter with a `READY.` REPL, IEEE-754 single-precision floating-point math (backed by Bank `$25` `Math_ROM.raw` and optional Teensy 4.1 HW FPU acceleration), `DEF FN`, transcendentals, string functions, 8 buffered I/O channels (`#1`–`#8`) for local FUZIX files, and built-in **TCP, TLS, and UDP** networking (`tcp://`, `tls://`, `udp://`) over NEO-MUX.
9. **Native 65C816 Assembler & Build Toolchain (on FUZIX):** Self-hosted `/bin/as`, `/bin/ld`, `/bin/ar`, `/bin/nm`, `/bin/osize`, `/bin/dumprelocs`, and `/bin/make` supporting full W65C816S assembly, `.smart` M/X width tracking, scoped/numeric local labels, nested `.macro`/`.rept`/`.if` directives, `.include`/`-I`, `.incbin`, `.asciiz`, up to 16 logical banks (`MB81` multi-bank executables), `-l<name>`/`-P`/`LDLIB` static library linking, BSD archive inspection, and `lib.a(member.o)` `make` rules.
10. **FUZIX 0.5 Unix OS & Dual-Boot:** Full multi-process Unix-like OS stored in Flash Bank `$27` (`Fuzix_ROM.raw`, validated by `FZ81` magic + CRC16-CCITT and unpacked via `MVN`), featuring 100 Hz VIA Timer 1 preemption, 31 physical 64 KiB user RAM banks (`1,984 KiB` available, up to 16 logical banks per multi-bank process), 24-bit large-model Calypsi `libc.a` + Bank `$25` `libm.a` (with `/bin/fpu` Teensy 4.1 HW FPU control) + `libsocket.a`, V7 Bourne shell (`sh`) plus interactive `fsh` (`libreadline`), man pages (`man`), and a full native userland including `/bin/python`, `/bin/ubasic`, and the native 65C816 assembler toolchain. Supports dedicated FUZIX cards (`build/fuzix_sd.img`) or **single-card dual-boot** (`build/dual_sd.img`) with active-partition auto-boot (`$80`), on-demand `SD> FUZIX`, and an `ESC` rescue hatch back to the Monitor.

---

## Quick Start

```bash
make setup-deps     # install Python test deps + audit required tools
make && make fuzix  # build ROMs, C runtime, utilities, Fortran, Go VM, MicroPython, and FUZIX 0.5
make flash-image    # assemble unified 512 KB SST39VF040 Flash image (Banks $20-$25 + $27)
make fuzix-python   # rebuild libc/libm + FUZIX /bin/python (MicroPython v1.29.0) + fuzix_sd.img
make dual-sd        # create dual-boot SD image (Part 1 FAT16 SD-DOS + Part 2 FUZIX hda2)

./run_sim.sh -q                                # boot default dual-boot SD image (build/dual_sd.img)
./run_sim.sh --sd-image build/fuzix_sd.img -q  # auto-boot FUZIX-only image (hda1)
make test                                      # fast test suite (make test-full runs all 550+ tests)
make test-asm                                  # native FUZIX 65C816 assembler, linker, ar & make tests
```

Requires the [Calypsi 65816 toolchain](https://www.calypsi.cc/) in `PATH` (plus the Go toolchain for `make go-vm`). Full build, dual-boot SD-card setup, test, and language guides are available in the [User Guide](AIM_65_NEO_user_guide.md) and on the [project website](https://aim65.caliviaconsult.com/).

---

## Repository Layout

| Path | Contents |
| :--- | :--- |
| `src/` | Monitor, SD-DOS, editor, `.PGZ` utilities & Fortran compiler sources |
| `fuzix/` | FUZIX 0.5 kernel port (`platform-neo`, `cpu-65c816-calypsi`), Bank `$27` ROM packer, `libc.a`/`libm.a`/`libsocket.a`, native 65C816 assembler/`make` toolchain, `/bin/ubasic`, `/bin/python`, man pages, and userland binaries |
| `go_neo/` | `gozc` bytecode compiler, host VM, 65C816 VM (`GO.PGZ`), benchmarks & tests |
| `Python/` | MicroPython v1.29.0 source, SD-DOS (`port/`) and FUZIX (`port-fuzix/`) ports, `machine`/`neo` modules, labs, and tests |
| `languages/` | Original AIM-65 ROM images, disassembler & byte-exact parity tools |
| `calypsi/` | Calypsi 65816 C runtime (`libaim65neo.a`), headers, linker scripts & examples |
| `aim65_neo_sim/` | Hardware-accurate Python 65C816 system simulator |
| `tests/` | `pytest` regression, differential & FUZIX hardening test suite (550+ tests) |
| `hdl/cpld/` | Verilog & constraints for the Altera MAX II CPLD |
| `tools/` | Build & host utilities (OS/dual-boot SD builders, 512 KB Flash packer, `neo.py` UART file transfer, `neo_term.py` NEO-MUX terminal/network proxy, CPLD helpers) |
| `linker/`, `include/` | System linker scripts & shared headers |
| `web/` | Project website and technical documentation |

## Links

* **Project website:** [https://aim65.caliviaconsult.com/index.html](https://aim65.caliviaconsult.com/index.html)
* **Calypsi 65816 toolchain:** [https://www.calypsi.cc/](https://www.calypsi.cc/)
* **Original AIM-65 archive:** [http://retro.hansotten.nl/6502-sbc/aim-65/aim-65/](http://retro.hansotten.nl/6502-sbc/aim-65/aim-65/)

### AI Chat & POSIX Agent (`/bin/ai`)

- **Binary:** Single-bank 64 KiB (`0x80A8`) FUZIX C client built from `fuzix/userland/ai/{ai.h,ai_proto.c,ai_render.c,ai_main.c,ai_tools.c}` with raw POSIX I/O (`read`/`write`, no `stdio` overhead) and `fork()`-safe relocations.
- **Proxy & Port:** `./run_sim.sh --web` and `tools/neo_term.py` automatically launch the embedded AI proxy on `127.0.0.1:8799` (separate from the `8765–8794` HTTP GUI range used by `SD-Card_explorer.py` and `LogicAnalyzer.py`), so running `ai` or `ai -a` inside FUZIX works out of the box with no `AI_PROXY` export required (standalone fallback: `python3 tools/ai_proxy.py`).
- **Tools & Gate:** `run_shell`, `read_file`, `write_file`, `edit_file`, `list_dir`, and `sys_info` with `[y/n/a/q]` approval (`-y` to auto-approve).
- **Man page:** `fuzix/man/src/man1/ai.1` (`man ai`).
