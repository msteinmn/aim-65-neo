# FUZIX Build & Packaging Tools (`fuzix/tools/`)

This directory contains the Python build, cross-compilation, ROM-packing, and SD-image generation scripts invoked by `fuzix/Makefile` and the pytest suites. All scripts target the **Calypsi 65816** toolchain (`cc65816`, `as65816`, `ln65816`, `nlib`).

---

## Script Inventory

| Script | Lines | Makefile Target | Purpose |
|---|---:|---|---|
| `gen_syscalls.py` | 504 | `libc` (called by `build_libc.py`) | Parses upstream `Kernel/include/syscall_name.h` and generates Calypsi `--data-model=large` `BRK #$00` syscall assembly stubs for `libc.a`. |
| `build_libc.py` | 191 | `libc` | Builds `build/libc/libc.a`, `libreadline.a`, `libm.a` (Bank `$25` Math ROM + `fnum_neo.c` float32 `printf`/`scanf`), and `libsocket.a`, and stages public headers into `build/libc/include/`. |
| `build_userland.py` | 695 | `userland` | Compiles and links all 93+ userland C applications from `CORE_MANIFEST` into `userland/bin/<name>.bin`, supporting both single-bank `0x80A8` and multi-bank `MB81` executables with cross-bank relocations. |
| `build_micropython.py` | 294 | `micropython` | Cross-compiles MicroPython v1.29.0 (`../Python/port-fuzix/`) using `build_userland.build_app_multibank()` into `userland/bin/python.bin`. |
| `pack_flash_kernel.py` | 232 | `rom` | Converts `build/fuzix.hex` into the 64 KiB Flash Bank `$27` XIP ROM (`../build/rom/Fuzix_ROM.raw`) with the `FZ81` header, CRC16, and Bank `$00` RAM/const initialization payload at `$27:0000–$27:0FFF`. |
| `mk_sdcard.py` | 704 | `sd` | Builds `init` (and minimal bring-up tools for test images), formats a FUZIX `blk512` filesystem, populates `/bin`, `/usr/man`, `/etc`, `/dev`, `/tmp`, `/home`, and writes `../build/fuzix_sd.img`. |

---

## Common CLI Invocations

Run from the `AIM-65-NEO` repository root using `.venv/bin/python3`:

```bash
# 1. Rebuild libc.a, libreadline.a, libm.a, libsocket.a
.venv/bin/python3 fuzix/tools/build_libc.py

# 2. Build one or more specific userland binaries (fast iteration)
.venv/bin/python3 fuzix/tools/build_userland.py --batch fort
.venv/bin/python3 fuzix/tools/build_userland.py --batch nano fpu sh

# 3. Build all 93 userland binaries in CORE_MANIFEST
.venv/bin/python3 fuzix/tools/build_userland.py --batch

# 4. Build MicroPython (/bin/python)
.venv/bin/python3 fuzix/tools/build_micropython.py

# 5. Pack Flash Bank $27 XIP kernel ROM
.venv/bin/python3 fuzix/tools/pack_flash_kernel.py   --in fuzix/build/fuzix.hex --out build/rom/Fuzix_ROM.raw

# 6. Build bootable 32 MiB FUZIX SD card image (default: 65535 x 512 B blocks)
.venv/bin/python3 fuzix/tools/mk_sdcard.py   -o build/fuzix_sd.img --blocks 65535
```

---

## Key Implementation Notes for Developers

### `build_userland.py` (`CORE_MANIFEST` & `MB81` Builder)
* **Source path prefixes:**
  * Bare `Applications/...` resolves under `fuzix/upstream/fuzix-65816/`.
  * `LOCAL:` resolves under `fuzix/userland/`.
  * Relative `../../../...` references shared top-level trees (e.g., `src/cmd/fort/`).
* **Multi-bank (`MB81`) helper:** `build_app_multibank(name, srcs, out_bin, num_code_extra, num_bss_extra, num_ram_extra, extra_objs=...)` generates a temporary Calypsi multi-bank linker `.scm`, links the executable, extracts 24-bit cross-bank relocation tables, sets `a_hints = 0x80 | total_extra_banks`, and appends the `MB81` trailer parsed by `platform-neo/main.c`.
* **Single-bank `zfar` constraint:** Calypsi's `ln65816` places all `zfar` fragments contiguously into a single `BssBank` (`<= 65,520` B). Multi-bank apps with large BSS must keep total `zfar` within one `BssBank` or split buffers into dedicated `ram_extra` banks (as `/bin/nano` does).

### `mk_sdcard.py` (Programmatic Reuse in Tests)
* Besides building `build/fuzix_sd.img` from the CLI, `mk_sdcard.py` exports `build_sd_image(out_path, fs_blocks=..., extra_bins=..., extra_files=..., include_man=...)`, which the pytest suites (`test_fuzix_fort.py`, `test_fuzix_fort_suite.py`, `test_fuzix_math_rom.py`, etc.) call to build fast, minimal test SD images in `tmp_path`.
* In normal CLI builds, `mk_sdcard.py` automatically globs every `fuzix/userland/bin/*.bin` and installs it into `/bin/<stem>` (`0755`), so newly added tools in `CORE_MANIFEST` appear on the SD image automatically.
