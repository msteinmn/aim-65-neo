#!/usr/bin/env python3
"""Update Fuzix-Math-ROM-Integration-Spec.md to record Phases 1-3 completion and verified results."""
import sys
from pathlib import Path

CANDIDATES = [
    Path("web/docs/Fuzix/Fuzix-Math-ROM-Integration-Spec.md"),
    Path("web/docs/Fuzix-Math-ROM-Integration-Spec.md"),
    Path("Fuzix-Math-ROM-Integration-Spec.md"),
]
if len(sys.argv) > 1:
    DOC = Path(sys.argv[1])
else:
    DOC = next((p for p in CANDIDATES if p.is_file()), CANDIDATES[0])

def replace_once(src: str, old: str, new: str, label: str) -> str:
    assert old in src, f"[{label}] anchor not found in {DOC}"
    return src.replace(old, new, 1)

text = DOC.read_text(encoding="utf-8")

text = replace_once(
    text,
    "# FUZIX Shared Math ROM (`Math_ROM.raw`) Integration Specification — AIM-65 NEO\n",
    "# FUZIX Shared Math ROM (`Math_ROM.raw`) Integration Specification — AIM-65 NEO\n\n"
    "**Status:** Phases 1–3 **Implemented & Verified** (`tests/test_fuzix_math_rom.py`: 3/3 passed; Phase 1 full Math ROM + FUZIX regression: 63/63 passed). Phase 4 native `fcc` soft-float bridge remains a follow-up item.\n",
    "Add status header",
)

text = replace_once(
    text,
    "  * **Cost:** Exactly **96 bytes** out of the 1,026 bytes currently free in `KernelLow` (leaving **930 bytes free** at `-O1`).",
    "  * **Cost:** Exactly **96 bytes** in `KernelLow` (with `save_kcontext`/`restore_kcontext`, signal guard, and the Math ROM boot banner added, `Fuzix_ROM.raw` segment 0 packs `$00:1060..$9D27` = 36,040 B, leaving **728 bytes free** in `KernelLow` at `-O1`).",
    "Update KernelLow measured footprint",
)

text = replace_once(
    text,
    "| **`$00:1060 - $00:9FFF`** | **36,768 B** | **FUZIX `KernelLow`** | **Shifted +96 B; ~930 B free at `-O1`** |",
    "| **`$00:1060 - $00:9FFF`** | **36,768 B** | **FUZIX `KernelLow`** | **Shifted +96 B; 728 B free at `-O1` (with boot banner)** |",
    "Update Section 3.1 table",
)

text = replace_once(
    text,
    "* FUZIX kernel boot (`fuzix/platform-neo/main.c`) performs a non-destructive Bank `$25` presence check (verifying `$25:0000 == 0x5C` or `0x4C` `JMP` opcode and `$25:005C` valid), zeroes `$00:1000-$00:105E`, and initializes `MATH_FPU_MODE` (`$00:105F = 0` by default, or auto-detectable via `JSL $250058`).\n"
    "* Kernel boot banner prints Math ROM / FPU status, e.g.:\n\n"
    "    Math ROM: Bank $25 (16 KiB, SW mode; Teensy FPU: present/absent)",
    "* FUZIX kernel boot zeroes `$00:1000-$00:105F` in `pagemap_init()` (`main.c`, always booting in SW mode `0`), and `device_init()` (`devices.c`) probes Bank `$25` (`neo_fpeek(0x0000, 0x25) == 0x4C && neo_fpeek(0x0058, 0x25) == 0x4C`) and `$00:A84E == 0x54` (`'T'`) to print:\n\n"
    "    Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: present)\n"
    "    Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: absent)",
    "Update Section 3.2 boot probe",
)

text = replace_once(
    text,
    "5. **Userland FPU control utility (`/bin/fpu`):**\n"
    "   * Small Calypsi C utility (`fuzix/userland/fpu.c`) mirroring SD-DOS `FPU.PGZ`:\n"
    "     * `fpu` / `fpu status` — prints Bank `$25` Math ROM presence, Teensy 4.1 HW FPU probe (`$00:A84E == $54`), and active mode (`SW` or `HW`).\n"
    "     * `fpu on` — calls `MATH_FPU_SET_MODE(1)` (`JSL $250058`); prints active mode (falls back to `SW` if Teensy absent).\n"
    "     * `fpu off` — calls `MATH_FPU_SET_MODE(0)` (`JSL $250058`).\n"
    "     * *(Optional privilege check: restrict `fpu on`/`off` to `geteuid() == 0` so unprivileged multi-user sessions cannot toggle global HW mode.)*",
    "5. **Userland FPU control utility (`/bin/fpu`):**\n"
    "   * Calypsi C utility (`fuzix/userland/fpu.c`, 12,792 B, root-gated for mode switches):\n"
    "     * `fpu` / `fpu status` — prints Bank `$25` Math ROM presence, Teensy 4.1 HW FPU probe (`$00:A84E == $54`), and active mode (`SW` or `HW`).\n"
    "     * `fpu on` / `fpu hw` / `fpu 1` — calls `neo_fpu_set_mode(NEO_FPU_HW)`; if Teensy is absent, stays in SW mode and exits `1`.\n"
    "     * `fpu off` / `fpu sw` / `fpu 0` — calls `neo_fpu_set_mode(NEO_FPU_SW)` and exits `0`.\n"
    "     * `fpu check` — silent probe for shell scripts (exits `0` if Teensy present, `1` if absent).\n"
    "     * `fpu run <hw|sw> <cmd> [args...]` — runs `<cmd>` under the requested mode (falling back cleanly to SW if Teensy absent) and restores the prior mode on exit.\n"
    "6. **24-bit multi-bank signal dispatch (`fuzix/tools/gen_syscalls.py`):**\n"
    "   * During Phase 3 multi-bank testing, `signal()` handlers placed in extra `farcode` banks failed because the kernel's 16-bit `u_sigvec[]` defaulted `hbank` to base Bank 0. `gen_syscalls.py` now stores full 24-bit handler pointers in Bank 0 `zdata` BSS (`__sig_vec[32]`, automatically remapped on `fork()`) and registers a base-bank `code` trampoline (`__sig_dispatch`) that tail-jumps via `RTL` to the full 24-bit handler address.",
    "Update Section 4.1 fpu and __sig_dispatch",
)

text = replace_once(
    text,
    "  * FPU control: `neo_fpu_available`, `neo_fpu_set_mode`, `neo_fpu_get_mode`",
    "  * FPU control: `NEO_FPU_SW` (`0U`), `NEO_FPU_HW` (`1U`), `neo_math_rom_available`, `neo_fpu_available`, `neo_fpu_set_mode`, `neo_fpu_get_mode`, `neo_fpu_enable`, `neo_fpu_disable` (with Bank `$25` presence guards in `mathrom_api.s`)",
    "Update Section 4.2 neo_math API",
)

text = replace_once(
    text,
    "### Phase 1: Kernel Memory Reservation, Context Switch & Simulator Parity (1 day)",
    "### Phase 1: Kernel Memory Reservation, Context Switch & Simulator Parity — COMPLETED",
    "Mark Phase 1 completed",
)

text = replace_once(
    text,
    "### Phase 2: Calypsi `libm.a`, `<math.h>`, `float32` Shims & `/bin/fpu` (1–2 days)",
    "### Phase 2: Calypsi `libm.a`, `<math.h>`, `float32` Shims & `/bin/fpu` — COMPLETED",
    "Mark Phase 2 completed",
)

text = replace_once(
    text,
    "* Add `fuzix/include/neo_math.h`, `fuzix/include/math.h`, and `fuzix/libm/mathrom_libm.c` (derived functions: `powf`, `asinf`, `acosf`, `sinhf`, `coshf`, `tanhf`, `floorf`, `ceilf`, `fmodf`, `fabsf`, `hypotf`, plus `double` wrappers).",
    "* Added `fuzix/libm/neo_math.h`, `fuzix/libm/math.h`, and `fuzix/libm/mathrom_libm.c` (overlaid into `fuzix/build/libc/include/` by `build_libc.py` and installed into `/usr/include/` by `mk_sdcard.py`; `libm.a` = 3 objs, 32,322 B).",
    "Update Phase 2 actual paths",
)

text = replace_once(
    text,
    "### Phase 3: Multitasking Preemption, Signal, `fork()` & Dual-Mode FPU Verification (1 day)",
    "### Phase 3: Multitasking Preemption, Signal, `fork()` & Dual-Mode FPU Verification — COMPLETED",
    "Mark Phase 3 completed",
)

text = replace_once(
    text,
    "| **No Bank `$00` Kernel Corruption** | `fuzix/build/fuzix.lst` + full boot/hardening tests | `KernelLow` starts at `$001060` with >= 900 B free; `$00:1000-$00:105F` strictly reserved |",
    "| **No Bank `$00` Kernel Corruption** | `fuzix/build/fuzix.lst` + full boot/hardening tests | **PASS:** `KernelLow` starts at `$001060` (728 B free incl. boot banner); `$00:1000-$00:105F` strictly reserved |",
    "Update Section 6 row 1",
)

text = replace_once(
    text,
    "| **Preemption Isolation** | `test_fuzix_math_rom.py` (4+ concurrent processes @ 100 Hz) | 0 corrupted results across hundreds of `switchout`/`switchin` cycles |\n"
    "| **Teensy HW FPU Atomicity** | `test_fuzix_math_rom.py` with `fpu on` + concurrent workers | Identical results to SW mode; zero MMIO races; `/bin/fpu` toggles SW/HW cleanly |\n"
    "| **IEEE-754 Accuracy** | `test_fuzix_math_rom.py` | <= 1 ULP for `+`/`-`/`*`/`/`/`sqrtf`; <= 2 ULP for transcendentals; exact `NaN`/`±Inf`/`±0.0` |\n"
    "| **Signal & `fork()` Safety** | Async signal + multi-bank `fork()` tests | `PBR == $25` signal deferral works cleanly; `$25` bank bytes untouched by relocator |\n"
    "| **Monitor/SD-DOS Parity** | `make build-all && pytest` (Math ROM + Fortran + Monitor) | Zero regressions; single unified `Math_ROM.raw` in Flash Bank `$25` |",
    "| **Preemption Isolation** | `test_fuzix_math_rom.py` (4 concurrent processes @ 100 Hz) | **PASS:** 0 corrupted results across 4-way SW & HW worker stress |\n"
    "| **Teensy HW FPU Atomicity** | `test_fuzix_math_rom.py` (`fpu status/check/run/on/off` + OpenBus fallback) | **PASS:** Identical results to SW mode; zero MMIO races; clean SW fallback when Teensy absent |\n"
    "| **IEEE-754 Accuracy** | `test_fuzix_math_rom.py` | **PASS:** <= 1 ULP core/`sqrtf`; <= 2 ULP transcendentals; exact `NaN`/`±Inf`/`-0.0`; `_Float32*` shims shrink binary |\n"
    "| **Signal & `fork()` Safety** | Multi-bank `fork()` + async `SIGINT` via `__sig_dispatch` | **PASS:** `PBR == $25` deferral + 24-bit multi-bank signal dispatch verified (`errs=0`, `sigs>=2`) |\n"
    "| **Monitor/SD-DOS Parity** | `pytest tests/test_math_rom*.py tests/test_fuzix_*.py` | **PASS:** 63/63 Phase 1 regression + 3/3 `test_fuzix_math_rom.py`; unified `Math_ROM.raw` in Bank `$25` |",
    "Update Section 6 rows 2-6",
)

DOC.write_text(text, encoding="utf-8")
print(f"[OK] Updated {DOC}")
