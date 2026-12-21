# AIM-65 NEO Native `make` (`fuzix/userland/make/`)

This directory is a maintained fork of FUZIX's MWC `make` utility, adapted and fixed for the **AIM-65 NEO (W65C816S)** FUZIX port.

## Upstream Provenance

| Field | Value |
|---|---|
| Upstream Repository | <https://codeberg.org/EtchedPixels/FUZIX.git> |
| Upstream Subdirectory | `Applications/MWC/cmd/make.c` (and `make.h`) |
| Checkout Tag / Describe | `0.5rc1-2366-g901db6b0` |
| Upstream Commit | `901db6b06e658af1be0a655f388117db3bbbf5af` (2026-12-16) |
| Documentation | `web/docs/Fuzix_UNIX/Assembler/AIM-65_NEO_Assembler.md` (Rev G) and `fuzix/man/src/man1/make.1` |

---

## Bug Fixes & Enhancements (`make.c`, `make.h`)

* **Calypsi 65C816 large-model ABI & varargs audit:**
  * Audited all variadic functions (`die`, `doerr`, `inpath`), cast `(long)moddate` for `-d` debug `%ld` formatting under 64-bit `time_t`, and added explicit `#include <fcntl.h>` and `#include <unistd.h>` so variadic `open()` uses the correct stack-based calling convention under Calypsi C's large model.
* **Archive-member timestamp resolution (`getmdate()`):**
  * Upstream `getmdate()` was gated behind `#if _I386`, had an inverted `!strcmp(magic, ARMAG)` check, truncated Unix timestamps/sizes via 16-bit `atoi()`, leaked file descriptors, lacked odd-byte archive padding, and did not decode BSD `#1/<len>` extended member names.
  * Rewritten unconditionally for FUZIX using `memcmp()`, `atol()`, odd-byte alignment, `close(fd)`, and BSD `#1/<len>` + space/`/`-trimmed member matching so `lib.a(member.o)` rules and `make -q` work natively with `/bin/ar`.
* **Default rules & macros (`/usr/lib/makemacros`, `/usr/lib/makeactions`):**
  * Pre-configured in `fuzix/tools/mk_sdcard.py` with `SHELL = /bin/sh`, `RM = rm -f`, `AR = ar`, `ARFLAGS = rc`, `AS = as`, `ASFLAGS =`, `LD = ld`, `LDFLAGS =`, and `.s.o` (`$(AS) $(ASFLAGS) -o $@ $<`) / `.c.o` suffix rules.
