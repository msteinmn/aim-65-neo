# AIM-65 NEO

## Computing, stripped to its purest form.

*\[Hero Image: AIM-65 NEO on a glossy black surface, warm LED glow\]*

**One instruction. One clock cycle. Total clarity.**

Modern computers are black boxes. The **AIM-65 NEO** opens the lid. Designed for educators, curious minds, and devotees of the legendary Rockwell AIM-65, it is a modern, bare-metal computer built to reveal how silicon actually thinks—from raw clock edges and bus signals to assembly language and native compilers.

## Why AIM-65 NEO

### Learn the machine, not just the abstraction.

The AIM-65 NEO is an educational platform engineered for teaching and mastering computer architecture from the ground up. Largely compatible with the iconic 1978 AIM-65, it pairs vintage transparency with modern reliability.

* **Single-Cycle Insight** — Step through execution one CPU instruction and one clock cycle at a time. Watch addresses, data, and control lines come alive.

* **Bare-Metal Assembly** — Write, assemble, and debug directly on the hardware with zero operating system hiding the details.

* **True Heritage** — Runs classic AIM-65 software and workflows, welcoming both a new generation of learners and veteran 6502 engineers.

## Hardware

### Classic architecture. Modern soul.

Every component on the AIM-65 NEO is chosen for visibility, hackability, and longevity.

#### **WDC 65C816 Processor**

The beloved 6502, evolved. Run in 100% 6502-compatible 8-bit mode for classic AIM-65 software, or unlock full 16-bit native mode with a 24-bit address space.

#### **2 MB Static RAM & 512 kB Flash**

Move effortlessly from traditional 64 KB banks to **2 MB of fast static RAM** and **512 kB of Flash**—plenty of room for monitor firmware, classic language ROMs, and native compilers.

#### **Programmable CPLD**

No fixed glue logic. An onboard CPLD handles address decoding and system control, giving students a real-world playground to learn **Verilog** and digital hardware design—and reshape the machine's architecture in code.

#### **Modern Co-Processors: Teensy & RP2040**

Vintage computing without vintage friction. Integrated **Teensy** and **RP2040** microcontrollers deliver crisp modern interfaces, fast SD storage, and seamless host connectivity—while keeping the 65C816 bus pure and uncompromised.

## Software

### From raw hex to native compilers.

Power on, and you are seconds away from the metal. The AIM-65 NEO ships with a complete software ecosystem spanning five decades of computing.

### The Interactive Monitor (Kernel)

The classic AIM-65 Monitor kernel—modernized under the hood to support the NEO's expanded hardware, memory map, and peripherals:

| Command | Action | 
| ----- | ----- | 
| **`M` / `/` / `Space`** | Inspect and edit memory directly in hex | 
| **`R`** | Display and modify CPU registers (`A`, `X`, `Y`, `S`, `P`, `PC`) | 
| **`I` / `K`** | Interactive mnemonic entry and live disassembler—**extended to the full 65C816 instruction set** | 
| **`G` / `T` / `Z`** | Run code, single-step instructions, and toggle trace mode | 
| **`B` / `#`** | Set breakpoints and clear execution traps | 
| **`L` / `D`** | Load and dump binaries over serial or storage | 
| **`>`** | Enter **SD-DOS** for fast FAT16 file management and `.PGZ` execution | 

### SD-DOS & Screen Editor

A lightweight, MS-DOS-like disk operating system with familiar **Linux-style commands** and a built-in **nano-like full-screen editor** for effortless on-target coding.

* **Built-in Commands** — `ls`, `cd`, `pwd`, `cat`, `cp`, `mv`, `rm`, `mkdir`, `rmdir`, `edit` (nano-style screen editor), `run`, `load`, `save`, `help`

* **Add-on Utilities (`.PGZ`)** — `more`, `head`, `tail`, `wc`, `grep`, `sed`, `find`, `cut`, `diff`, `patch`, `flashraw`, `fort`

### Classic Legacy Languages

Relive—and teach—the golden age of interactive languages. All are available in **Flash**, adapted to run seamlessly with the updated Monitor while faithfully preserving their original behavior and user experience:

* **Microsoft BASIC** — Instant, interactive programming straight from power-on.

* **Forth + Mathpack** — Stack-based elegance for direct hardware control, complete with floating-point and mathematical routines.

* **PL/65 & Pascal** — Structured, high-level programming on classic silicon.

* **2-Pass Assembler** — The authentic original **NMOS 6502** two-pass assembler, preserved for classic workflows.

### Modern Toolchains & Native Compilers

* [**Calypsi 65816 C Cross-Compiler**](https://www.calypsi.cc/) — Write modern, portable C on your Mac or Linux host and target the 65C816 with full large-model support. We provide the complete **AIM-65 NEO C-library** (`libaim65neo`) with startup code, linker scripts, and clean ROM/SD-DOS bindings—giving you everything needed to build standalone embedded applications. *Special thanks to Håkan Thörngren and the [Calypsi toolchain](https://www.calypsi.cc/) for making modern 65C816 C development possible.*

* **Native Fortran 77 Compiler (`FORT.PGZ`)** — A genuine, self-hosted **ANSI Fortran 77** compiler available in clean **C source** and running *directly on the 65C816* (omitting only a few heavyweights such as `DOUBLE PRECISION`, `COMPLEX`, and `EQUIVALENCE`).

  * *Why Fortran?* Compared to interpreted BASIC, it is a leap forward: true compiled native 65C816 machine code for dramatically faster execution, structured subroutines and functions, strong typing, formatted I/O, and dead-code-stripped standalone `.PGZ` binaries.

### Open Source, Simulator & Automated Testing

Everything is **100% open source on GitHub**—from silicon to software, unified under a single **top-level `Makefile`**.

* **Complete Hardware & Logic Sources** — Includes the **Verilog source** for the onboard CPLD alongside the full **KiCAD hardware design** (complete schematics and PCB layouts).

* **Try It Without Hardware** — A comprehensive **AIM-65 NEO simulator** lets educators, students, and enthusiasts boot the real Monitor, SD-DOS, legacy ROMs, and native compilers right on their desktop before touching a soldering iron.

* **Rock-Solid Reliability** — Backed by an **automated functional test suite of \~300 tests** exercising the Monitor, SD-DOS, C runtime, and native 65C816 Fortran code generation end-to-end.

## Built to be understood.

### Open the box. Own the machine.

*\[Call to Action: Explore the Documentation · View on GitHub · Hardware Schematics\]*