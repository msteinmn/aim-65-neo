# AIM-65 NEO Native `ar` Patch (`fuzix/userland/ar/`)

This directory holds a minimal local override of `archive.c` from FUZIX's BSD `Applications/ar` archiver for the **AIM-65 NEO (W65C816S)** FUZIX port. The other 10 modules of `/bin/ar` are compiled directly from upstream.

## Upstream Provenance

| Field | Value |
|---|---|
| Upstream Repository | <https://codeberg.org/EtchedPixels/FUZIX.git> |
| Upstream Subdirectory | `Applications/ar/archive.c` |
| Checkout Tag / Describe | `0.5rc1-2366-g901db6b0` |
| Upstream Commit | `901db6b06e658af1be0a655f388117db3bbbf5af` (2026-12-16) |
| Documentation | `web/docs/Fuzix_UNIX/Assembler/AIM-65_NEO_Assembler.md` (Rev G) and `fuzix/man/src/man1/ar.1` |

---

## Bug Fix (`archive.c`)

* **64-bit `time_t` vs. `%-12ld` header formatting (`put_arobj()`):**
  * Under Calypsi `cc65816`, userland `time_t` is 64-bit (`int64_t`) while `HDR1`/`HDR2`/`HDR3` format `ar_date` with `%-12ld` (32-bit `long`). Passing `sb->st_mtime` uncast wrote corrupted timestamps (e.g. `4032`) into archive member headers, breaking `make` `lib.a(member.o)` up-to-date checks.
  * Cast `sb->st_mtime` to `(long)sb->st_mtime` in all three `snprintf()` header calls (`HDR1`, `HDR2`, `HDR3`).
