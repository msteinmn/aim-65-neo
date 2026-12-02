# AIM-65 NEO

A modern reimagining of the classic Rockwell AIM-65 single-board computer, built
around the WDC **65C816** processor — fully 6502-compatible, with modern
peripherals: SD-card storage, a USB terminal or standalone LCD + keyboard,
hardware RTC, and operation from 8 MHz down to 1 Hz or single-step.

### 🌐 Project website & full documentation
**https://msteinmn.github.io/aim-65-neo/**

## Highlights

- **Monitor** — rewritten AIM-65 monitor preserving the original behaviour, with
  single-step and slow-clock debugging support
- **SD-DOS** — FAT16 filesystem on SD card with directories, paths, and `.PGZ`
  program loading
- **Language ROMs** — original BASIC, Assembler, Forth + Math Pack, PL/65, and
  Pascal, disassembled and re-linked with **byte-exact parity verification**
- **C development** — Calypsi 65816 toolchain support with the `libaim65neo.a`
  runtime library
- **Unix-like utilities** — MORE, HEAD, TAIL, WC, GREP, SED, FIND, CUT, DIFF,
  PATCH, FLASHRAW as native `.PGZ` executables
- **Fortran** — the FORT compiler, built both as a host cross-compiler and as a
  self-hosted `.PGZ` running on the AIM-65 NEO itself
- **Simulator** — Python 65C816 system emulator with **281 regression tests**
- **Hardware** — 2 MB SRAM, 512 KB Flash, Altera MAX II EPM570 CPLD glue logic
  (synthesized via Docker Quartus — no local Quartus install needed)

## Quick start

```bash
make setup-deps   # install Python test deps + audit required tools
make              # full clean build: ROMs, C runtime, utilities, Fortran, SD image
./run_sim.sh      # boot the system in the simulator
make test         # fast test suite (make test-full runs all 281 tests)
```

Requires the [Calypsi 65816 toolchain](https://www.calypsi.cc/) in `PATH`.
Full prerequisites, build targets, and test usage are in the
[build & test guide](https://msteinmn.github.io/aim-65-neo/docs.html).

## Documentation

All documentation is published on the project website:

- **[Documentation home](https://msteinmn.github.io/aim-65-neo/docs.html)** —
  build & test guide, Monitor, SD-DOS, and the Fortran 77 manual & reference PDFs

## Repository layout

| Path | Contents |
|---|---|
| `src/` | Monitor, SD-DOS, editor, utilities & Fortran compiler sources |
| `languages/` | Original ROM images, disassembler & patch tools |
| `calypsi/` | C runtime library, headers, linker scripts, examples |
| `aim65_neo_sim/` | Python system simulator |
| `tests/` | pytest regression suite (281 tests) |
| `hdl/cpld/` | Verilog for the MAX II CPLD |
| `tools/` | Build helpers (OS SD image, CPLD build) |
| `linker/`, `include/` | System linker scripts & shared headers |
| `web/` | Project website (published via GitHub Pages) |

## Links

- **Project website:** https://msteinmn.github.io/aim-65-neo/
- **Calypsi toolchain:** https://www.calypsi.cc/
- **Original AIM-65 archive:** http://retro.hansotten.nl/6502-sbc/aim-65/aim-65/
