# FUZIX 0.5 for AIM-65 NEO (WDC 65C816S)

This directory contains the **AIM-65 NEO port of FUZIX 0.5**, a Unix System V / V7–style multitasking operating system running natively on the **WDC 65C816** (16-bit native mode) and built with the **Calypsi 65816** toolchain.

Rather than forking upstream FUZIX, this port checks out a pinned upstream commit sparsely into `upstream/fuzix-65816/`, applies a small, ordered patch queue (`patches/`), and builds the AIM-65 NEO platform drivers, Calypsi 65C816 runtime, libraries, userland, and man-page corpus cleanly around it.

---

## Upstream Source & Version Pinning

| Field | Value |
|---|---|
| **Upstream Repository** | `https://codeberg.org/EtchedPixels/FUZIX.git` |
| **Pinned Commit** | `901db6b06e658af1be0a655f388117db3bbbf5af` (2026-12-16) |
| **Upstream Tag / Describe** | `0.5rc1-2366-g901db6b06e65` |
| **Commit Subject** | *library; rationalize and clean up the stddef/types bits* |
| **Checkout Method** | Sparse Git checkout managed by `fuzix/Makefile` (`$(CHECKOUT_STAMP)`) |
| **Patch Queue** | 16 ordered patches in [`patches/`](patches/README.md) (`01`–`16`), applied via `$(PATCH_STAMP)` |

---

## Licensing

FUZIX on AIM-65 NEO combines upstream FUZIX components, third-party tools, and AIM-65 NEO platform code under their respective licenses:

| Component | Location | License |
|---|---|---|
| **FUZIX Kernel** | `upstream/fuzix-65816/Kernel/`, `platform-neo/`, `cpu-65c816-calypsi/` (kernel objects) | **GNU GPL v2** (upstream FUZIX kernel license) |
| **FUZIX C Library (`libc.a`, `libreadline.a`)** | `upstream/fuzix-65816/Library/` | **GNU LGPL v2 / GPL v2** per upstream FUZIX `Library/` headers |
| **Upstream FUZIX Applications** | `upstream/fuzix-65816/Applications/` | Mixed **GPL v2, BSD, MIT, and Public Domain** (see individual source headers) |
| **uBASIC (`/bin/ubasic`)** | `userland/ubasic/` | **BSD-3-Clause** (Copyright © 2006 Adam Dunkels — see `userland/ubasic/LICENSE`) |
| **6502/65C816 Assembler & Linker (`as`, `ld`, `nm`, `osize`, `dumprelocs`)** | `userland/asm/` | **Mark Williams Company License** (Copyright © 1977–1995 Robert Swartz — see `userland/asm/COPYRIGHT.MWC`) |
| **MicroPython (`/bin/python`)** | `../Python/port-fuzix/` | **MIT License** (MicroPython v1.29.0) |
| **AIM-65 NEO Platform, Tools, `libsocket`, `libm`, `nano`, `fort`, `go`, Man Pages** | `fuzix/`, `../src/cmd/fort/`, `../go_neo/vm/` | AIM-65 NEO repository license (kernel-linked code is GPL v2 compatible) |

---

## Key Features & Platform Capabilities

* **Flash Bank `$27` XIP Kernel & 2 MiB Banking (`neo_fuzix.scm`, `pack_flash_kernel.py`)**
  * The 60 KiB kernel executes in place (XIP) from Flash Bank `$27` (`$27:1000–$27:FFFF`), with `$27:0000–$27:0FFF` carrying the `FZ81` boot header and Bank `$00` copy payload.
  * Manages **2048 KiB total SRAM** (**1984 KiB available to user processes**, 31 user banks / up to 31 concurrent processes) with split Bank `$00` kernel RAM accommodating AIM-65 NEO's `$A000–$AFFF` I/O window.
* **Calypsi 65C816 Split Memory Model (`cpu-65c816-calypsi/`)**
  * Kernel builds in `--code-model=compact --data-model=small -O1` (16-bit data pointers, 24-bit `JSL`/`RTL` kernel code).
  * Userland builds in `--code-model=large --data-model=large -O1` (full 24-bit pointers) with custom `crt0_libc.s`, `setjmp_calypsi.s`, and `libc.a` / `libreadline.a` / `libm.a` / `libsocket.a`.
* **`MB81` Multi-Bank Userland Executables**
  * Extends FUZIX `0x80A8` with an `MB81` trailer (`patches/01`, `patches/09`, `platform-neo/main.c`, `tools/build_userland.py`) allowing programs larger than 56 KiB to allocate extra code, BSS, and data RAM banks with cross-bank relocations:
    * `/bin/fort` (`MB81(code+3, bss+1, ram+0)`) — FOR-NEO Fortran 77 compiler.
    * `/bin/go` (`MB81(code+1, bss+0, ram+6)`) — Go-NEO `.GOZ` bytecode VM with 65C816 ASM fast path (`vm_asm_fuzix.s`), 256 KiB non-contiguous BiBOP GC heap, goroutines, channels, and POSIX `"os"` I/O.
    * `/bin/nano` (`MB81(code+0, bss+0, ram+8)`) — full-screen bank-paged text editor (up to 512 KiB buffers).
    * `/bin/python` — MicroPython v1.29.0 interpreter.
    * `/bin/ubasic` (`MB81(code+1, bss+0, ram+0)`) — uBASIC interpreter with networking.
    * `/bin/as` (`MB81(code+1, bss+0, ram+0)`) — native 6502/65C816 assembler.
* **Shared Bank `$25` Math ROM & Teensy 4.1 HW FPU (`libm/`, `/bin/fpu`)**
  * Preemption-safe integration: `platform-neo/tricks.s` saves and restores `$00:1000–$00:105E` per process, and Teensy HW FPU calls execute atomically under `SEI`/`PLP`.
  * `libm.a` (`mathrom_api.s`, `float32_mathrom_fuzix.s`, `mathrom_libm.c`, `fnum_neo.c`) routes C `float` arithmetic, `<math.h>`, MicroPython, Go-NEO (`/bin/go`), and compiled FOR-NEO Fortran binaries through Bank `$25` (`$25:0000–$25:3FFF`), dynamically toggled between SW and Teensy HW FPU via `/bin/fpu`.
* **NEO-MUX v1, Multi-TTY & Standalone Console (`platform-neo/devtty.c`, `neo_console.c`)**
  * COBS-framed NEO-MUX v1 protocol (`HELLO`, `PING`/`PONG`, flow-control `CREDIT`, multi-TTY demux, `SIGHUP`).
  * Standalone `/dev/tty5` console driver supporting the RP2040 80×24 VT100 I2C LCD and keyboard.
* **User-Space Networking (`platform-neo/devsock.c`, `libsocket/`)**
  * `/dev/sock0..3` kernel device bridged over NEO-MUX channel 5 with POSIX-style socket API (`sys/socket.h`, `netinet/in.h`, `arpa/inet.h`, `netdb.h`, `neo_tls.h`) supporting TCP, TLS, and UDP for `/bin/nc`, `/bin/ntpdate`, `/bin/httpget`, and `/bin/ubasic`.
* **SD Storage, Partitions & Dual-Boot (`platform-neo/neosd.c`, `tools/mk_sdcard.py`)**
  * 32 MiB FUZIX filesystem (`65535` × 512 B blocks), MBR/EBR multi-partition support, `NMOUNTS=4`, FAT16 bridge (`dosread`), and dual-boot SD images shared with AIM-65 NEO Monitor/SD-DOS.
* **Userland & Documentation Corpus (`userland/`, `man/`)**
  * 93+ compiled userland utilities plus MicroPython, multi-user `init`/`login`/`passwd`/`su`/`sudo`, interactive `fsh` with TAB completion, native assembler/linker/make toolchain, and a 163-page `man`/`marksman`/`whatis`/`apropos` corpus (112 curated pages in `man/src/` plus auto-generated stubs).

---

## Directory Structure

| Path | Description |
|---|---|
| `Makefile` | Master FUZIX build orchestration (`kernel`, `rom`, `libc`, `userland`, `micropython`, `man`, `sd`, `clean`). |
| `neo_fuzix.scm` | Calypsi `ln65816` linker script defining Bank `$00` RAM/IO/DP layout and Bank `$27` XIP Flash kernel. |
| [`platform-neo/`](platform-neo/README.md) | AIM-65 NEO kernel platform port: `main.c` (`MB81` loader & init), `devices.c`, `devtty.c` (NEO-MUX & TTYs), `neo_console.c` (`/dev/tty5`), `devsock.c` (`/dev/sock0..3`), `neosd.c` (SD block driver), `tricks.s` (65C816 context switch + Math ROM DP save/restore), `config.h`. |
| [`cpu-65c816-calypsi/`](cpu-65c816-calypsi/README.md) | Calypsi 65C816 kernel/ABI glue: `crt0.s`, `lowlevel.s`, `usermem.s`, `cpu.h`, `types.h`, `stdbool.h`, plus userland Math ROM bindings (`mathrom_api.s`, `float32_mathrom_fuzix.s`) and weak float printf/scanf hooks (`weak_vfprintf.s`, `weak_vfscanf.s`). |
| [`libm/`](libm/README.md) | Bank `$25` Math ROM C library (`math.h`, `neo_math.h`, `mathrom_libm.c`, `fnum_neo.c`) linked into `build/libc/libm.a`. |
| [`libsocket/`](libsocket/README.md) | Userland socket & TLS library (`neo_socket.c` and POSIX-like headers under `include/`) linked into `build/libc/libsocket.a`. |
| [`userland/`](userland/README.md) | AIM-65 NEO–specific userland tools, Calypsi runtime (`crt0_libc.s`, `setjmp_calypsi.s`), `init_login.c`, and local subprojects (`nano/`, `ubasic/`, `asm/`, `make/`, `ar/`). See [`userland/README.md`](userland/README.md) and [`userland/nano/README.md`](userland/nano/README.md). |
| [`man/`](man/README.md) | Curated `marksman` man pages (`man/src/man{1..8}/`) and corpus/whatis builder (`man/tools/build_corpus.py`). |
| [`patches/`](patches/README.md) | Ordered upstream patch queue (`01`–`16`). See [`patches/README.md`](patches/README.md) for a patch-by-patch breakdown. |
| [`tools/`](tools/README.md) | Python build & image scripts: `build_libc.py`, `gen_syscalls.py`, `build_userland.py`, `build_micropython.py`, `mk_sdcard.py`, `pack_flash_kernel.py`. |
| `upstream/fuzix-65816/` | *(Generated)* Sparse Git checkout of upstream FUZIX at pinned commit `901db6b0`. Do not edit directly—capture changes in `patches/`. |
| `build/` | *(Generated)* Kernel objects, `fuzix.hex`/`fuzix.lst`, `libc/`, `apps/`, `man/`, and stamps. |

External repository trees also built into FUZIX `/bin/`:
* `../src/cmd/fort/` → `/bin/fort` (see [`../src/cmd/fort/README.md`](../src/cmd/fort/README.md))
* `../go_neo/vm/` → `/bin/go` (see [`../go_neo/README.md`](../go_neo/README.md))
* `../Python/port-fuzix/` → `/bin/python`

---

## Kernel Memory Map (`neo_fuzix.scm`)

| Address Range | Bank | Region / Sections | Purpose |
|---|---|---|---|
| `$00:0000–$00:00FF` | `$00` | `DirectPage` (`registers`, `ztiny`) | Kernel direct page (`_DirectPageStart`) |
| `$00:0200–$00:03FF` | `$00` | `KernelStack` (`stack`, 512 B) | Kernel hardware stack |
| `$00:1000–$00:105F` | `$00` | *(Reserved)* | Shared Bank `$25` Math ROM DP (`$00:105F` = `MATH_FPU_MODE`), saved/restored per process |
| `$00:1060–$00:1FFF` | `$00` | `KernelBank0Const` (`bank0_tramp`, `cdata`, `switch`) | Bank 0 trampolines, constants, and jump tables (`DBR = $00`) |
| `$00:2000–$00:9FFF` | `$00` | `KernelLowRam` (`zbufpool`, 32 KiB) | Contiguous block buffer pool (`bufpool[NBUFS]`, placed via `patches/12`) |
| `$00:A000–$00:AFFF` | `$00` | *(Hardware I/O + SRAM)* | AIM-65 NEO I/O (`$A840` Teensy FPU) + `$A100–$A7FF` `devtty.c` MUX/TTY rings |
| `$00:B000–$00:FFE3` | `$00` | `KernelHighRam` (`data`, `zdata`, `bss`, `zbss`, `common`) | Kernel RAM variables, `ptab`, `i_tab`, `fs_tab`, `syscall_dispatch` (~20 KiB) |
| `$00:FFE4–$00:FFFF` | `$00` | `Vectors` (`native_vectors`, `emu_vectors`) | 65C816 hardware interrupt/exception vectors |
| `$27:0000–$27:0FFF` | `$27` | *(Packaged by `pack_flash_kernel.py`)* | `FZ81` Flash boot header + Bank `$00` RAM/const initialization payload |
| `$27:1000–$27:FFFF` | `$27` | `FlashCode` (`compactcode`, `code`, `idata`, `data_init_table`) | 60 KiB XIP kernel code in Flash Bank `$27` |

---

## Building FUZIX

Run from the **repository root** (recommended, ensures `Math_ROM.raw` is up to date):

```bash
# Build complete FUZIX kernel ROM (build/rom/Fuzix_ROM.raw) + SD image (build/fuzix_sd.img)
make fuzix

# Build only the Flash Bank $27 kernel ROM
make fuzix-rom
```

Or run granular targets directly inside `fuzix/`:

```bash
# Kernel ELF/Intel-HEX and Flash ROM
make -C fuzix PYTHON=.venv/bin/python3 kernel rom

# Rebuild libc.a, libm.a, libreadline.a, libsocket.a
make -C fuzix PYTHON=.venv/bin/python3 libc

# Rebuild all 93 userland binaries (or a single binary for fast iteration)
make -C fuzix PYTHON=.venv/bin/python3 userland
.venv/bin/python3 fuzix/tools/build_userland.py --batch nano
.venv/bin/python3 fuzix/tools/build_userland.py --batch fort
.venv/bin/python3 fuzix/tools/build_userland.py --batch go

# Rebuild MicroPython (/bin/python), man corpus, and SD image
make -C fuzix PYTHON=.venv/bin/python3 micropython man sd
```

**Outputs:**
* `../build/rom/Fuzix_ROM.raw` — 64 KiB Flash Bank `$27` XIP kernel image.
* `../build/fuzix_sd.img` — 32 MiB bootable FUZIX filesystem SD image.

---

## Verification & Test Suite

The FUZIX port is covered by 22 automated pytest suites running on the AIM-65 NEO 65C816 simulator (`make test-fuzix` from the repository root):

| Test Suite | Coverage |
|---|---|
| `test_fuzix_boot.py`, `test_fuzix_flash_boot.py` | Kernel boot, syscalls, `fork`/context switch, Bank `$27` Flash auto-boot, dual-boot SD, CRC16 |
| `test_fuzix_milestone2.py`, `test_fuzix_milestone3.py` | 2 MiB / 31 banks, RTC, double-indirect files, `MB81` multi-bank executables, far-pointer ABI |
| `test_fuzix_hardening.py` | Kernel hardening, memory pressure, and stress tests |
| `test_fuzix_partitions.py` | 32 MiB superblock, MBR/EBR multi-partition, `NMOUNTS=4`, FAT16 bridge (`dosread`) |
| `test_fuzix_login.py`, `test_fuzix_su_reboot.py`, `test_fuzix_shell.py` | Multi-user login, `/etc/passwd`, setuid `su`/`sudo`/`reboot`, `fsh` wildcards/TAB/BS-DEL/exit |
| `test_fuzix_mux.py`, `test_fuzix_tty5.py`, `test_fuzix_net.py` | NEO-MUX v1 framing/multi-TTY, `/dev/tty5` RP2040 LCD console, `/dev/sock0..3` TCP/TLS/UDP |
| `test_fuzix_math_rom.py` | Bank `$25` Math ROM preemption safety & Teensy 4.1 HW FPU (`/bin/fpu`) |
| `test_fuzix_userland.py`, `test_fuzix_man.py` | Coreutils runtime checks, `man`/`marksman`/`whatis`/`apropos` |
| `test_fuzix_asm_toolchain.py`, `test_fuzix_nano.py` | Native `as`/`ld`/`nm`/`osize`/`dumprelocs`/`ar`/`make`, `/bin/nano` host + simulator tests |
| `test_fuzix_fort.py`, `test_fuzix_fort_suite.py` | FOR-NEO Fortran 77 (Phases 1–4, POSIX I/O, native `/bin/fort`, reused SD-DOS fixtures, SW/HW FPU) |
| `test_fuzix_go.py`, `test_fuzix_go_phase2.py`, `test_fuzix_go_suite.py` | Go-NEO `/bin/go` (`MB81(1,0,6)`, 58-fixture 3-way parity, concurrency/GC/quantum preemption, POSIX I/O, pipes, SW/HW FPU, ASM fast-path bench) |
| `test_fuzix_micropython.py` | MicroPython v1.29.0 multi-bank `/bin/python` runtime & Math ROM integration |
| `test_fuzix_ubasic.py`, `test_fuzix_ubasic_net.py` | Multi-bank `/bin/ubasic` execution and TCP/TLS/UDP networking |

---

## Working with Upstream Patches

Never keep permanent edits inside `upstream/fuzix-65816/`—`make` resets the checkout to `UPSTREAM_COMMIT` whenever any `patches/*.patch` changes.

To add a new patch:

```bash
# 1. Edit files inside fuzix/upstream/fuzix-65816/ and test your build
# 2. Export a clean numbered patch
git -C fuzix/upstream/fuzix-65816 diff > fuzix/patches/17-my-change.patch

# 3. Verify clean re-application from scratch
rm -f fuzix/upstream/fuzix-65816/.patched
make -C fuzix PYTHON=.venv/bin/python3 deps
```

Document the new patch in [`patches/README.md`](patches/README.md) with its purpose and upstreamability classification.
