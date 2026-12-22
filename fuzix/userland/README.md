# FUZIX Userland (`fuzix/userland/`)

This directory holds **AIM-65 NEO–specific userland programs, Calypsi 65C816 C runtime plumbing, and local overrides/ports** for FUZIX 0.5.

---

## Why Some Utilities Are Here and the Rest Are Upstream

FUZIX userland on AIM-65 NEO is intentionally split across **three locations** to keep upstream synchronization clean while supporting 65C816/NEO-specific features:

1. **Upstream FUZIX (`fuzix/upstream/fuzix-65816/Applications/...`)**
   * Standard Unix commands (`ls`, `cat`, `cp`, `rm`, `sh`, `fsh`, `ed`, `vile`, `fleamacs`, `less`, `sed`, `grep`, `tar`, `dd`, `fsck`, `dosread`, `man`, `marksman`, `passwd`, `who`, etc.) live in the sparse-checked-out upstream repository (pinned by `UPSTREAM_COMMIT` in `fuzix/Makefile`) with minimal deltas maintained as patches in `fuzix/patches/`.
   * Keeping standard tools upstream avoids fork drift and makes upgrading FUZIX straightforward.
2. **Local FUZIX Userland (`fuzix/userland/` — this directory)**
   * Code lives here when it falls into one of four categories:
     * **Calypsi 65C816 runtime & boot plumbing** not present in upstream FUZIX (`crt0_libc.s`, `setjmp_calypsi.s`, `init_login.c`, minimal bring-up binaries).
     * **AIM-65 NEO hardware-specific tools** (`fpu.c` for Bank `$25` Math ROM / Teensy 4.1 HW FPU; `nc.c`, `ntpdate.c`, `httpget.c` for `libsocket.a` / `devsock.c`).
     * **Custom 65C816 / `MB81` multi-bank ports or tools absent upstream** (`nano/`, `ubasic/`, `asm/`, `find.c`, `expr.c`, `sudo.c`, `apropos.c`, `whatis.c`).
     * **Targeted 65C816 overrides** of upstream tools that need deeper changes than a small patch (`make/`, `ar/archive.c`).
3. **Shared Dual-OS / External Repo Projects**
   * Tools shared across operating systems or maintained in their own top-level tree stay outside `fuzix/userland/` and are compiled into `fuzix/userland/bin/` by the FUZIX build scripts:
     * `src/cmd/fort/` → `/bin/fort` (`MB81(3, 1, 0)`, FOR-NEO Fortran 77 compiler shared with Monitor/SD-DOS `FORT.PGZ` and host `fort_host`).
     * `Python/port-fuzix/` → `/bin/python` (MicroPython port built by `fuzix/tools/build_micropython.py`).

---

## Directory Inventory

### C Runtime, Linker Scripts & Minimal Bring-Up Plumbing

| File(s) | Purpose |
|---|---|
| `crt0_libc.s`, `setjmp_calypsi.s`, `user_libc.scm` | Calypsi 65C816 `--code-model=large --data-model=large` startup and `setjmp`/`longjmp` support for all `libc.a`-linked userland applications. |
| `crt0.s`, `syscalls.s`, `fuzix_sys.h`, `user.scm`, `build_bin.py` | Lightweight direct-syscall runtime (no `libc.a`) used to build tiny bring-up binaries (`init.c`, `init_test.c`, minimal `sh.c`, `ls.c`, `cat.c`, `echo.c`) for fast/minimal test SD images. |
| `init_login.c` | Full AIM-65 NEO `/init` (`init.bin`) with `inittab`, `NEO-MUX` terminal handshake, and `login` handling. |

### Local Subprojects (`LOCAL:` or relative paths in `CORE_MANIFEST`)

| Subdirectory | Installed Binaries | Notes |
|---|---|---|
| `nano/` | `/bin/nano` | Custom `MB81(0, 0, 8)` bank-paged text editor (up to 512 KiB files across 8 RAM banks). See `nano/README.md`. |
| `ubasic/` | `/bin/ubasic` | `MB81(1, 0, 0)` uBASIC interpreter. See `ubasic/README.md`. |
| `asm/` | `/bin/as`, `/bin/ld`, `/bin/nm`, `/bin/osize`, `/bin/dumprelocs` | Native 6502/65C816 assembler & linker toolchain (`as` uses `MB81(1, 0, 0)`). See `asm/README.md`. |
| `make/` | `/bin/make` | Local 65C816-adapted `make`. See `make/README.md`. |
| `ar/` | `/bin/ar` (`archive.c` override) | Local `archive.c` linked with upstream `Applications/ar/*.c`. See `ar/README.md`. |

### Standalone Local Utilities

| File | Installed Binary | Notes |
|---|---|---|
| `fpu.c` | `/bin/fpu` | Queries Flash Bank `$25` `Math_ROM.raw` and toggles Teensy 4.1 HW FPU mode (`$00:105F` / `$00:A840`), linked against `libm.a`. |
| `nc.c`, `ntpdate.c`, `httpget.c` | `/bin/nc`, `/bin/ntpdate`, `/bin/httpget` | Networking utilities linked against AIM-65 NEO `libsocket.a`. |
| `find.c`, `expr.c` | `/bin/find`, `/bin/expr` | Compact POSIX-style utilities sized for 65C816 FUZIX. |
| `sudo.c` | `/bin/sudo` | Minimal privilege elevation helper. |
| `apropos.c`, `whatis.c` | `/bin/apropos`, `/bin/whatis` | Lightweight wrappers invoking `man` / `whatis` lookup. |

---

## How Building & Packaging Work

1. **Manifest (`fuzix/tools/build_userland.py`):**
   * `CORE_MANIFEST` lists every userland target (currently 93 binaries).
   * Source paths prefixed with `LOCAL:` resolve under `fuzix/userland/`; bare `Applications/...` paths resolve under `fuzix/upstream/fuzix-65816/`; relative `../../../...` paths reference shared repo trees (e.g., `src/cmd/fort/`).
   * Single-bank applications build as standard FUZIX `0x80A8` executables; larger applications pass an optional 5th tuple `(num_code_extra, num_bss_extra, num_ram_extra)` to emit a multi-bank `MB81` executable with cross-bank relocations.
   * All compiled binaries are written to `fuzix/userland/bin/<name>.bin` (build output, not committed source).
2. **SD Card Packaging (`fuzix/tools/mk_sdcard.py`):**
   * Automatically copies every `fuzix/userland/bin/*.bin` into `/bin/<name>` (mode `0755`) on `build/fuzix_sd.img` — no second manifest to update.
3. **Dependency Tracking (`fuzix/Makefile`):**
   * `USER_SRCS` tracks `userland/*.c`, `userland/*.h`, `userland/{ubasic,asm,nano}/*.[ch]`, and `../src/cmd/fort/*.[ch]`. When adding a new multi-file subdirectory here, add its wildcard to `USER_SRCS` in `fuzix/Makefile`.
4. **Man Pages (`fuzix/man/src/man1/`):**
   * Curated `marksman` pages (e.g., `fpu.1`, `nano.1`, `fort.1`) live in `fuzix/man/src/man1/` and take precedence over auto-synthesized stubs during `make -C fuzix man`.

---

## Common Developer Commands

Run from the `AIM-65-NEO` repository root:

```bash
# Build a single userland tool (fast iteration)
.venv/bin/python3 fuzix/tools/build_userland.py --batch nano
.venv/bin/python3 fuzix/tools/build_userland.py --batch fort

# Rebuild all 93 userland binaries
.venv/bin/python3 fuzix/tools/build_userland.py --batch

# Rebuild man pages and build/fuzix_sd.img
make -C fuzix PYTHON=.venv/bin/python3 man sd
```
