![AIM-65 NEO](assets/img/AIM-65_NEO_Intro.jpg)

# AIM-65 NEO

**AIM-65 NEO** is a modern reimagining of the classic Rockwell AIM-65 single-board computer, built specifically for **educators, students, and curious builders** who want to understand how a computer works from high-level languages all the way down to bus signals, timers, and memory banks.

Powered by the WDC **65C816** (16-bit 6502-compatible) microprocessor, the NEO bridges vintage computer architecture with modern conveniences: FAT16 SD-card storage, USB serial console and standalone LCD/keyboard I/O, hardware RTC, co-processor support, and clock control from **8 MHz down to 1 Hz or single-step** execution.

> **Project website & full documentation:** https://aim65.caliviaconsult.com/

---

## Built for Learning Computer Systems from the Metal Up

Modern computers hide hardware behind layers of abstraction. AIM-65 NEO makes every layer inspectable, tangible, and hackable:

* **Slow Clock & Single-Step Inspection:** Slow the clock down to 1 Hz or single-step instructions to watch buses, registers, and peripherals in action.
* **End-to-End Stack Visibility:** Trace a program from high-level source code (**Go**, **C**, **Fortran**, **Pascal**, **BASIC**, **Forth**, or **PL/65**) down to 65C816 machine instructions, Flash ROMs, SRAM banks, and FAT16 clusters.
* **Real Hardware + Full Simulator:** Experiment on real hardware or run the 476-test Python system simulator and 3-way differential Go test harness on macOS.

---

## Hardware Capabilities & Specifications

| Subsystem | Specification & Capabilities |
| :--- | :--- |
| **CPU** | WDC **65C816** (6502-compatible 8/16-bit core with 24-bit addressing), running up to **8 MHz** and down to **1 Hz** / single-step |
| **Memory** | **2 MB SRAM** (`$000000–$1FFFFF`) and **512 KB Flash** (`$200000–$27FFFF`), including a **16 KB Shared Math ROM** (`$250000–$253FFF`) |
| **VIA 65C22 and UART** | Allocated in (`$00A000–$00AFFF`), I2C Master, USB, RTC Clock |
| **Co-Processors** | **Teensy 4.1** hardware FPU co-processor (with simulator support) and **Adafruit RP2040** CPLD programmer & display driver (with dedicated test coverage) |
| **Storage** | FAT16 **SD-card** storage with subdirectories, paths, and `.PGZ` / `.GOZ` program loading |
| **I/O & Console** | Single USB serial UART console plus standalone LCD & keyboard support, 65C22 VIA timers/I/O |
| **Glue Logic** | **Altera MAX II EPM570** CPLD (synthesized in one command via Docker Quartus — no local Quartus install required) |

---

## The Software Stack: Monitor to Modern & Legacy Languages

AIM-65 NEO layers a clean, inspectable software stack from low-level system control up to modern runtimes:

1. **Monitor & Screen Editor:** Native 65C816 Monitor (preserving classic AIM-65 workflows plus single-step and slow-clock debugging), mnemonic entry, disassembler, breakpoints, register and memory view/change, and a new full-screen nano-style text editor.
2. **SD-DOS & `.PGZ` Utilities:** FAT16 filesystem, directory navigation with wildcards, `.PGZ` loader, and Unix-style tools (`MORE`, `HEAD`, `TAIL`, `WC`, `GREP`, `SED`, `FIND`, `CUT`, `DIFF`, `PATCH`, `FLASHRAW`).
3. **Legacy AIM-65 Languages (Byte-Exact ROM Parity):** Original **BASIC**, **Assembler**, **Forth + Math Pack**, **PL/65**, and **Pascal**, disassembled and re-linked with byte-exact SHA-256 parity verification.
4. **Fortran (`FORT`):** Compiler available both as a native host cross-compiler (`fort_host`) and as a self-hosted `.PGZ` (`FORT.PGZ`) running on the NEO, linked against the Shared Math library.
5. **C (`Calypsi 65816`):** C-Runtime with `libaim65neo.a`, standard `libc` stubs and headers, SD-DOS/RTC/VIA/Math ROM headers and file system operations, and `.PGZ` / `.HEX` executables.
6. **Go (`gozc` + `/BIN/GO.PGZ`):** Bytecode compiler (`gozc`) on macOS paired with a native 65C816 Go VM (`/BIN/GO.PGZ`) featuring a Bank `$01` streaming loader, **256 KB BiBOP GC heap** across Banks `$08–$0B`, assembly hot-path dispatch, goroutines, channels, maps, closures, interfaces, and `defer`/`panic`/`recover` with an IRQ-based preemptive scheduler with full NEO HW support.
7. **Python (`/BIN/PYTHON.PGZ`):** Standard MicroPython compiled against the NEO C-Runtime.
We found a few Calypsi C-Compiler bugs in the process, which we filed.
---

## Quick Start

    make setup-deps     # install Python test deps + audit required tools
    make                # full clean build: ROMs, C runtime, utilities, Fortran, Go VM, SD image
    ./run_sim.sh -q     # boot AIM-65 NEO in the system simulator
    make test           # fast test suite (make test-full runs all 476 tests)

Requires the [Calypsi 65816 toolchain](https://www.calypsi.cc/) in `PATH` (plus the Go toolchain for `make go-vm`). Full build, test, and language guides are available on the [project website](https://aim65.caliviaconsult.com/).

---

## Repository Layout

| Path | Contents |
| :--- | :--- |
| `src/` | Monitor, SD-DOS, editor, `.PGZ` utilities & Fortran compiler sources |
| `go_neo/` | `gozc` bytecode compiler, host VM, 65C816 VM (`GO.PGZ`), benchmarks & tests |
| `python/` | `python` MicroPython source, build, and test files |
| `languages/` | Original AIM-65 ROM images, disassembler & parity tools |
| `calypsi/` | Calypsi 65816 C runtime (`libaim65neo.a`), headers, linker scripts & examples |
| `aim65_neo_sim/` | Python 65C816 system simulator |
| `tests/` | `pytest` regression & differential test suite (476 tests) |
| `hdl/cpld/` | Verilog & constraints for the Altera MAX II CPLD |
| `tools/` | Build scripts (OS SD-card image builder, CPLD build helpers) |
| `linker/`, `include/` | System linker scripts & shared headers |
| `web/` | Project website and technical documentation |

## Links

* **Project website:** https://aim65.caliviaconsult.com/index.html
* **Calypsi 65816 toolchain:** https://www.calypsi.cc/
* **Original AIM-65 archive:** http://retro.hansotten.nl/6502-sbc/aim-65/aim-65/
