# AIM-65 NEO Host Tools (`tools/`)

`tools/` contains both **interactive user-facing host applications** (browser-based terminal, SD-card image explorer, 65C816 logic analyzer, and host CLI) and the **build, image-packaging, and benchmarking helpers** invoked by the top-level `Makefile`.

---

## 1. User-Facing Tools

### AIM-65 NEO Web Terminal (`neo_term.py` + `static/`)

A browser-based, multi-session terminal concentrator for operating a physical AIM-65 NEO (USB-UART at `115200 8N1` with Auto-RTS/CTS) or `aim65_neo_sim` alongside local Mac/Linux host shells. Uses vendored offline `xterm.js` assets in `tools/static/` (`xterm.min.js`, `xterm.min.css`).

* **Dual-OS auto-switching:** Runs in **Raw Single-Console Mode** (`MONITOR / SD-DOS · RAW`) for bare-metal Monitor `<` and `SD>`, and automatically switches to **NEO-MUX v1** (`FUZIX · MUX 4CH + TCP/IP`) upon detecting FUZIX's boot beacon (`ESC _ NEO-MUX 1 ESC \`).
* **4 concurrent FUZIX TTYs + TCP/IP:** Multiplexes `/dev/tty1`–`/dev/tty4` (lazy-spawned to save 64 KiB banks) and Channel 5 host-offloaded TCP/UDP/DNS/TLS networking (`/dev/sock0`–`/dev/sock3`) for `/bin/httpget`, `/bin/ntpdate`, `/bin/nc`, and MicroPython `socket`.
* **Workspace features:** Single / 2-pane Split / 4-pane Grid layouts, safe `SYNC` broadcast, phosphor themes, session `.log` export, and automatic paste pacing.

```bash
# Launch simulator + Web Terminal (default dual_sd.img)
./run_sim.sh --web

# Connect to physical AIM-65 NEO over USB-UART
python3 tools/neo_term.py --auto-serial /dev/cu.usbserial-XXXX --open

# Hot-attach to an already-booted FUZIX system
python3 tools/neo_term.py --auto-serial /dev/cu.usbserial-XXXX --mux --open
```

*Full manual:* `web/docs/` (`AIM-65_NEO_Web_Terminal_User_Manual.md`)

---

### SD-Card Explorer (`SD-Card_explorer.py`)

A single-file, zero-dependency, **strictly read-only** (`mmap ACCESS_READ`) web viewer for AIM-65 NEO SD-card images containing **FUZIX (`blk512`)** and/or **FAT16** filesystems (including multi-partition MBR/EBR and dual-boot images like `build/dual_sd.img`).

* **Five inspection tabs:** **Browser** (directory tree, inode/entry detail, 128 KB preview, full download, glob search), **Disk map** (per-block/sector color map with conflict/lost detection), **Treemap**, **Superblock / BPB**, and **Partitions** (MBR `hda1`–`hda4` + EBR `hda5`–`hda15`).
* **Live view (`● Live`):** Watches the image file with `< 0.1%` idle CPU via long-poll (`/api/watch`) to follow live simulator or host writes in near real time.
* **Headless validation (`--dump`):** Walks all decoded partitions and replays viewer checks from the CLI.

```bash
# Open interactive web viewer (auto-selects free port 8765–8794)
python3 tools/SD-Card_explorer.py build/dual_sd.img

# Headless partition & filesystem integrity dump
python3 tools/SD-Card_explorer.py build/dual_sd.img --dump
```

*Full manual:* `web/docs/` (`SD-Card_explorer_manual.md`)

---

### 65C816 Logic Analyzer & Bus Tracer (`LogicAnalyzer.py` + `teensy_trace/`)

A local dark-theme HTML5 `<canvas>` **logic analyzer and 65C816 protocol decoder** for passive Rev B Teensy 4.1 NE bus captures (and simulator-exported traces).

* **Supporting package (`tools/teensy_trace/`):**
  * `decoder_65816.py` — 256-opcode 65C816 cycle decoder using `VPA`/`VDA`/`E_Flag` to infer 8/16-bit `M`/`X` immediate widths, detect `RESET`/`IRQ`/`NMI`, and reconstruct `JSR`/`JSL` subroutine flamegraphs.
  * `symbols.py` — Automatically resolves 24-bit addresses against `build/rom/aim65_neo.txt`, `build/obj/*.lst`, `build/calypsi/{rom,math}_syms.h`, `.PGZ` `.lst` overlays, and Bank `$00` hardware MMIO registers.
  * `revb_format.py` — Rev B `GPIO6..9` `RawBusSample` unpacking, trigger-mask encoding, and `.neotrace` binary file I/O.
  * `sim_capture.py` — Generates/exports compatible captures directly from `aim65_neo_sim` for offline testing without hardware.

```bash
python3 tools/LogicAnalyzer.py
```

*Architecture spec:* `web/docs/` (`Teensy_Bus_Tracer_Spec.md`)

---

### Host Utility CLI (`neo.py`)

Command-line host helper for interacting with the AIM-65 NEO (serial/file transfer and board utility workflows). Run `python3 tools/neo.py --help` to list subcommands and options.

---

## 2. Build, Packaging & Benchmark Helpers

These tools are invoked automatically by the top-level `Makefile` during ROM, Flash, SD-card, CPLD, and documentation builds:

| File | Invoked By | Purpose |
|---|---|---|
| `build_math_rom.c` | `make math-rom` | Host C builder (`build/build_math_rom`) that merges `src/cmd/fort/cg_num32.c`, the `$25:0000` `JSL` jump table, Teensy 4.1 HW FPU trampolines, and `build/rom/math_opt.raw` into the 16 KiB `build/rom/Math_ROM.raw` plus `build/calypsi/math_syms.{h,inc}` (supports `--no-opt` for baseline A/B builds). |
| `gen_trans_tables.py` | `make math-rom` | Deterministically generates the Phase 5 transcendental lookup tables (`src/math_rom/trans_tbl.inc`, 3,788 B at `$25:3000`). |
| `build_os_sd.py` | `make os-sd` | Builds the FAT16 SD-DOS OS SD-card image (`build/os_sd.img`), staging `/BIN/*.PGZ`, `/FORTRAN/*.FOR`, `/EXAMPLES/*.FOR`, and `/GO/*.GOZ`. |
| `build_dual_sd.py` | `make dual-sd` | Combines `build/os_sd.img` (Partition 1, FAT16, macOS-mountable) and `build/fuzix_sd.img` (Partition 2, FUZIX `$7F`, `hda2`) into `build/dual_sd.img` with selectable active boot partition (`DUAL_ACTIVE=fat\|fuzix`). |
| `build_flash_image.py` | `make flash-image` | Packs Flash Banks `$20`–`$25` and `$27` (leaving Bank `$26` erased `0xFF`) into the unified 512 KiB SST39VF040 image `build/rom/aim65_neo_flash_512k.bin`. |
| `build_cpld.sh` | `make cpld` | Runs Altera MAX II (`EPM570T100C5`) Quartus II 13.0sp1 synthesis (`quartus_map` → `fit` → `asm` → `sta`) inside Docker, outputting `build/cpld/AIM65_CPLD.pof`. |
| `gen_docs_manifest.py` | Web docs build | Scans `web/docs/` and generates the documentation manifest/index for the project website. |
| `bench_sddos.py` | Manual / Perf | Benchmarks SD-DOS FAT16 and command performance on the 65C816 simulator. |

> **Note:** FUZIX-specific build scripts (`build_libc.py`, `build_userland.py`, `build_micropython.py`, `gen_syscalls.py`, `mk_sdcard.py`, `pack_flash_kernel.py`) live in [`../fuzix/tools/README.md`](../fuzix/tools/README.md).