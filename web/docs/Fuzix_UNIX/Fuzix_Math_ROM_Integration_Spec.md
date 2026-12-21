# FUZIX Shared Math ROM (`Math_ROM.raw`) Integration Specification — AIM-65 NEO

**Status:** Phases 1–3 **Implemented & Verified** (`tests/test_fuzix_math_rom.py`: 3/3 passed; Phase 1 full Math ROM + FUZIX regression: 63/63 passed). Phase 4 native `fcc` soft-float bridge remains a follow-up item.

## 1. Executive Summary & Motivation

Upstream FUZIX 0.5 for 6502/65C816 has historically been built with `cc65`, which provides neither IEEE-754 floating point (`float`/`double`) nor 64-bit integers, and its emerging self-hosting compiler (`fcc`) lacks 65C816 soft-float backend primitives. Meanwhile, the AIM-65 NEO already ships a 16 KiB, thoroughly verified, Flash-resident **Shared Math ROM (`Math_ROM.raw`, Bank `$25:0000-$25:3FFF`)** featuring:

* Hand-tuned 65C816 assembly core IEEE-754 single-precision primitives (`opt_fadd`, `opt_fsub`, `opt_fmul` quarter-square, `opt_fdiv`) delivering **1.41x–9.02x** speedups over baseline codegen.
* Table-driven 65C816 assembly `fsqrt` and transcendentals (`fsin`, `fcos`, `ftan`, `fexp`, `flog`, `flog10`, `fatan`, `fatan2`) delivering **3.57x–25.38x** speedups (<= 1 ULP for core ops/`fsqrt`, <= 2 ULP for transcendentals).
* Dual-mode **Teensy 4.1 NE hardware FPU** dispatch (`$00:A840-$00:A87F`, switched at runtime via `$00:105F` with zero recompilation) delivering **31–37 instructions per call** (up to **299x** faster than baseline).

Integrating `Math_ROM.raw` into FUZIX on the AIM-65 NEO achieves four goals simultaneously:

1. **Zero-duplication `<math.h>` and `libm.a` for Calypsi C userland:** Eliminates bulky per-binary software math libraries from each process's 56 KiB base bank and accelerates both explicit math functions (`sinf`, `sqrtf`, etc.) and native C `float` operators (`+`, `-`, `*`, `/`).
2. **Preemption-safe multitasking & hardware FPU sharing:** Makes `Math_ROM.raw` safe across up to 31 concurrent preemptively scheduled FUZIX processes and 100 Hz VIA timer interrupts—including Teensy 4.1 HW FPU mode.
3. **100% binary compatibility with Monitor / SD-DOS:** Preserves the exact Bank `$25:0000` jump table and `$00:1000-$00:105F` Math Direct Page layout so one unified `Math_ROM.raw` serves Monitor, SD-DOS, and FUZIX identically.
4. **Ready-made math backend for native FUZIX `fcc`/`cc`, `as`, and multi-bank runtimes:** Directly unblocks native on-target FUZIX C/assembly floating point as well as FUZIX ports of MicroPython v1.29.0, the Go VM, and FOR-NEO Fortran 77 (all of which already target `Math_ROM.raw`).

---

## 2. Critical Architectural Findings & Conflict Resolution

Direct inspection of `Math_ROM.raw` against the AIM-65 NEO FUZIX Bank `$00` memory map reveals **three non-trivial conflicts** that must be resolved in the kernel before any FUZIX user process can safely execute `JSL $25:00xx`:

### 2.1 Conflict 1: Bank `$00` RAM Collision at `$00:1000-$00:105F`

* **Cause:** Every `Math_ROM.raw` trampoline at `$25:0100` sets `DPR = $1000` (`PEA $1000; PLD`) and uses `$00:1000-$00:105F` (96 bytes in Bank `$00` RAM) for operands (`$00:1020-$00:102B`), scratch (`$00:1000-$00:105E`), and `MATH_FPU_MODE` (`$00:105F`).
* **Collision:** In FUZIX today (`fuzix/neo_fuzix.scm`), `KernelLow` begins at **`$00:1000`** (`$001000-$009FFF`). Calling any `Math_ROM.raw` routine from FUZIX would immediately overwrite the first 96 bytes of live kernel code in Bank `$00`.
* **Resolution:** Reserve `$00:1000-$00:105F` exclusively for the Shared Math Direct Page by moving `KernelLow` start in `fuzix/neo_fuzix.scm` from `$001000` to **`$001060`** (`$001060-$009FFF`).
  * **Cost:** Exactly **96 bytes** in `KernelLow` (with `save_kcontext`/`restore_kcontext`, signal guard, and the Math ROM boot banner added, `Fuzix_ROM.raw` segment 0 packs `$00:1060..$9D27` = 36,040 B, leaving **728 bytes free** in `KernelLow` at `-O1`).
  * **Benefit:** `Math_ROM.raw` keeps `DPR = $1000` unchanged; Monitor, SD-DOS, FOR-NEO, Go VM, MicroPython, and FUZIX share the exact same Bank `$25` ROM image with zero ABI drift.
  * **Flash Unpacker Impact:** `fuzix/tools/pack_flash_kernel.py` derives segment load addresses directly from `fuzix/build/fuzix.hex`, so the `"FZ81"` Bank `$27` unpacker will automatically unpack segment 0 to `$00:1060..` without touching `$00:1000-$00:105F`.

### 2.2 Conflict 2: Preemptive Multitasking (100 Hz VIA Timer) & Reentrancy

* **Cause:** In Monitor/SD-DOS, only one single-threaded program uses `$00:1000-$00:105E`. Under FUZIX, a 100 Hz VIA timer IRQ (`plt_interrupt` -> `timer_interrupt` -> `switchout`) can preempt Process A either:
  1. Between staging operands in `MATH_REG_A`/`MATH_REG_B` and executing `JSL $25:00xx`, or
  2. Mid-execution inside a 1,400-instruction Bank `$25` transcendental routine (`PBR = $25`, `DPR = $1000`).
  If Process B is then scheduled and invokes `Math_ROM.raw`, it will clobber Process A's operands and intermediate scratchpad.
* **Resolution — Per-Process Math DP Context Switch in `u_page:$F000-$F05E`:**
  Every FUZIX user process bank currently has an **unused 256-byte gap at `u_page:$F000-$F0FF`** between `PROGTOP` (`$F000`) and the saved Kernel Direct Page (`u_page:$F100-$F1FF`):

    u_page:$1000 - $EFFF   User image, BSS, sbrk() heap (56 KiB; PROGTOP = $F000)
    u_page:$F000 - $F05E   NEW: Saved per-process Math Direct Page ($00:1000-$00:105E, 95 B)
    u_page:$F05F - $F0FF   Reserved (161 B free)
    u_page:$F100 - $F1FF   Saved Kernel Direct Page ($00:0000-$00:00FF, 256 B)
    u_page:$F200 - $FBFF   Saved User DP + User Stack ($00:0600-$00:0FFF, 2,560 B)
    u_page:$FC00 - $FDFF   Saved udata ($00:D000, 512 B)
    u_page:$FE00 - $FFFF   Saved Kernel Stack ($00:0200-$00:03FF, 512 B)

  * In `fuzix/platform-neo/tricks.s`:
    * `save_kcontext` executes one `MVN` transferring **95 bytes** (`$00:1000-$00:105E` -> `u_page:$F000-$F05E`, `mvn_count = 94`).
    * `restore_kcontext` executes one `MVN` transferring **95 bytes** (`u_page:$F000-$F05E` -> `$00:1000-$00:105E`, `mvn_count = 94`).
  * **Byte `$00:105F` (`MATH_FPU_MODE`) is intentionally excluded** from per-process save/restore because it is a global system-wide hardware backend selector (`$00` = SW, `$01` = Teensy HW FPU).
  * **Overhead:** 95 bytes via `MVN` = ~665 cycles (~83 us at 8 MHz), adding < 2.5% to the existing 3,840-byte context switch.
  * **Signal Delivery Safety (`neo_check_and_deliver_signal`):** If a timer IRQ preempts a process while `PBR == $25` (inside `Math_ROM.raw`) and a signal is pending, delivering the signal immediately could let a user signal handler re-enter `Math_ROM.raw` on the same process's Math DP. Guarding `neo_check_and_deliver_signal()` with a single check:

        if (frame[12] == 0x25U)
            return;

    defers signal delivery until the `RTL` completes (at most ~1,500 cycles / < 0.2 ms), guaranteeing zero signal reentrancy hazards with zero extra stack usage.

### 2.3 Conflict 3: Teensy 4.1 HW FPU MMIO Atomicity Under Preemption

* **Cause:** When `MATH_FPU_MODE == $01`, `Math_ROM.raw` writes operands and opcode to the shared Teensy 4.1 MMIO register window (`$00:A840-$00:A87F`) and reads back the 32-bit result. A 100 Hz timer IRQ firing between the write and read could switch to another process that issues its own Teensy command, corrupting the first process's result.
* **Resolution:** In `tools/build_math_rom.c`, emit `SEI` immediately after `PHP` on the Teensy HW FPU fast path (before writing `$00:A840-$00:A87F`). Because the trampoline finishes with `PLP; RTL`, the caller's original `I` flag is automatically restored upon return.
  * **Latency Impact:** The entire Teensy HW FPU transaction takes 31–37 instructions (~15–20 us at 8 MHz, or < 0.2% of a 10 ms tick), well within DUART FIFO (64 B) and VIA timer tolerances.
  * **SW Path Unaffected:** The 65C816 software path (`MATH_FPU_MODE == $00`) keeps IRQs enabled so long transcendentals remain fully preemptible.

### 2.4 Verification of Relocator & `fork()` Compatibility (No Changes Needed)

`Math_ROM.raw` works cleanly with the existing AIM-65 NEO 24-bit relocation architecture:

* **Link-Diff Relocator (`fuzix/tools/build_userland.py`):** Every `JSL $25:00xx` embeds bank byte `$25`, and every operand access (`long:$001020`) embeds bank byte `$00`. Both bytes are identical across Bank 1 and Bank 2 (and shifted multi-bank) link passes, so `build_userland.py` records **zero** relocations for Math ROM calls or registers.
* **`neo_fork_reloc()` (`fuzix/platform-neo/main.c`):** Only remaps physical banks in `1..MAX_MAPS` (`$01..$1F`). Because `$25` (`37 > 31`) and `$00` are outside the remapped range, `fork()` never rewrites Math ROM pointers or registers.
* **Kernel `valaddr()`:** User processes call `JSL $25:00xx` directly in user mode without trapping through syscalls; `valaddr()` remains strictly limited to Bank 0 stack (`$0700-$0FFF`) and `u_page` (`$1000-u_top`).

---

## 3. Target Architecture & Memory Map

### 3.1 Updated FUZIX Bank `$00` Layout

| Address Range | Size | Owner | Notes |
|---|---|---|---|
| `$00:0000 - $00:00FF` | 256 B | Kernel Direct Page | Saved per process in `u_page:$F100-$F1FF` |
| `$00:0200 - $00:03FF` | 512 B | Kernel Stack | Saved per process in `u_page:$FE00-$FFFF` |
| `$00:04F0 - $00:04FF` | 16 B | Bootloader Mailbox | `"FZBT"` + `"hda<1..4> "` |
| `$00:0600 - $00:06FF` | 256 B | User Direct Page + Sig Tramp | Saved per process in `u_page:$F200-$F2FF` |
| `$00:0700 - $00:0FFF` | 2,304 B | User Hardware Stack | Saved per process in `u_page:$F300-$FBFF` |
| **`$00:1000 - $00:105E`** | **95 B** | **Shared Math Direct Page** | **Saved per process in `u_page:$F000-$F05E`** |
| **`$00:105F`** | **1 B** | **`MATH_FPU_MODE` (Global)** | **`$00` = 65C816 SW, `$01` = Teensy 4.1 HW FPU** |
| **`$00:1060 - $00:9FFF`** | **36,768 B** | **FUZIX `KernelLow`** | **Shifted +96 B; 728 B free at `-O1` (with boot banner)** |
| `$00:A000 - $00:AFFF` | 4,096 B | Hardware I/O | VIA, DUART, CPLD, Teensy FPU (`$A840-$A87F`) |
| `$00:B000 - $00:CF9F` | 8,096 B | FUZIX `KernelHighCode` | Unchanged |
| `$00:CFA0 - $00:FFE3` | 12,356 B | FUZIX `KernelHighBss` | Includes `udata` at `$D000` |
| `$00:FFE4 - $00:FFFF` | 28 B | 65C816 Vectors | Unchanged |

### 3.2 Shared Flash Residency (Bank `$25`)

* `Math_ROM.raw` (16 KiB) is already mapped permanently at Flash **`$25:0000-$25:3FFF`** in `build/rom/aim65_neo_flash_512k.bin` (`make flash-image`) and loaded by `run_sim.sh`.
* FUZIX kernel boot zeroes `$00:1000-$00:105F` in `pagemap_init()` (`main.c`, always booting in SW mode `0`), and `device_init()` (`devices.c`) probes Bank `$25` (`neo_fpeek(0x0000, 0x25) == 0x4C && neo_fpeek(0x0058, 0x25) == 0x4C`) and `$00:A84E == 0x54` (`'T'`) to print:

    Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: present)
    Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: absent)

---

## 4. Software Integration Across All FUZIX Consumers

To serve every programming model on FUZIX, Math ROM integration is organized into **four layered libraries/interfaces**:

### 4.1 Layer 1: Kernel Context Switch, Boot Init & FPU Control (`/bin/fpu`)

1. **Linker script (`fuzix/neo_fuzix.scm`):**
   * Change `KernelLow` range from `(#x001000 . #x009fff)` to `(#x001060 . #x009fff)`.
2. **Context switch (`fuzix/platform-neo/tricks.s`):**
   * In `save_kcontext`: add 95-byte `MVN` from `$00:1000` to `u_page:$F000`.
   * In `restore_kcontext`: add 95-byte `MVN` from `u_page:$F000` to `$00:1000`.
3. **Process init & signal guard (`fuzix/platform-neo/main.c`):**
   * Zero `$00:1000-$00:105F` during `pagemap_init()` / boot init.
   * Zero `u_page:$F000-$F05E` on `execve()` (in `neo_reloc_user()` / `neo_exec_load_extra()`).
   * Defer signal delivery while `frame[12] == 0x25U` in `neo_check_and_deliver_signal()`.
4. **Teensy IRQ atomicity (`tools/build_math_rom.c`):**
   * Add `SEI` inside the Teensy HW FPU branch of the `$25:0100` trampolines (restored automatically by `PLP; RTL`).
5. **Userland FPU control utility (`/bin/fpu`):**
   * Calypsi C utility (`fuzix/userland/fpu.c`, 12,792 B, root-gated for mode switches):
     * `fpu` / `fpu status` — prints Bank `$25` Math ROM presence, Teensy 4.1 HW FPU probe (`$00:A84E == $54`), and active mode (`SW` or `HW`).
     * `fpu on` / `fpu hw` / `fpu 1` — calls `neo_fpu_set_mode(NEO_FPU_HW)`; if Teensy is absent, stays in SW mode and exits `1`.
     * `fpu off` / `fpu sw` / `fpu 0` — calls `neo_fpu_set_mode(NEO_FPU_SW)` and exits `0`.
     * `fpu check` — silent probe for shell scripts (exits `0` if Teensy present, `1` if absent).
     * `fpu run <hw|sw> <cmd> [args...]` — runs `<cmd>` under the requested mode (falling back cleanly to SW if Teensy absent) and restores the prior mode on exit.
6. **24-bit multi-bank signal dispatch (`fuzix/tools/gen_syscalls.py`):**
   * During Phase 3 multi-bank testing, `signal()` handlers placed in extra `farcode` banks failed because the kernel's 16-bit `u_sigvec[]` defaulted `hbank` to base Bank 0. `gen_syscalls.py` now stores full 24-bit handler pointers in Bank 0 `zdata` BSS (`__sig_vec[32]`, automatically remapped on `fork()`) and registers a base-bank `code` trampoline (`__sig_dispatch`) that tail-jumps via `RTL` to the full 24-bit handler address.

### 4.2 Layer 2: Calypsi C Userland (`libm.a`, `<math.h>` & Transparent `float` Intrinsics)

Built automatically by `fuzix/tools/build_libc.py` into `fuzix/build/libc/libm.a` (and headers under `fuzix/include/` or `fuzix/build/libc/include/`):

#### A. Low-Level Bank `$25` Assembly Bindings (`fuzix/cpu-65c816-calypsi/mathrom_api.s`)
Large-model (`--code-model=large --data-model=large`, `JSL`/`RTL`) bindings directly adapted from `calypsi/drivers/math32_api.s` and `Python/port/float32_mathrom.s`:

* **Direct `neo_*` API (`<neo_math.h>`):**
  * 32-bit integer: `neo_i32_neg`, `neo_i32_mul`, `neo_i32_div`, `neo_i32_mod`, `neo_i32_pow`, `neo_i32_cmp`
  * Single-precision core: `neo_i32_to_f32`, `neo_f32_to_i32`, `neo_faddf`, `neo_fsubf`, `neo_fmulf`, `neo_fdivf`, `neo_fcmpf`
  * Transcendentals: `neo_sqrtf`, `neo_fpowif`, `neo_sinf`, `neo_cosf`, `neo_tanf`, `neo_expf`, `neo_logf`, `neo_log10f`, `neo_atanf`, `neo_atan2f`
  * FPU control: `NEO_FPU_SW` (`0U`), `NEO_FPU_HW` (`1U`), `neo_math_rom_available`, `neo_fpu_available`, `neo_fpu_set_mode`, `neo_fpu_get_mode`, `neo_fpu_enable`, `neo_fpu_disable` (with Bank `$25` presence guards in `mathrom_api.s`)
* **Calypsi Compiler `float` Operator Overrides (`float32_mathrom_fuzix.s`):**
  * Overrides Calypsi's internal single-precision runtime symbols (`_Float32Add`, `_Float32Sub`, `_Float32Mul`, `_Float32Div`, plus optional `_Float32Compare` / conversions — exact symbol names verified against `cc65816 --list-file` output on Calypsi 5.19).
  * When linked with `libm.a` (before Calypsi's default runtime), **plain C expressions `a + b`, `a - b`, `a * b`, `a / b` on `float` execute in Bank `$25`** with zero source changes and shrink userland binaries by ~2 KiB.
  * **Preemption safety for Calypsi bindings:** Because `$00:1000-$00:105E` is context-switched per process, userland bindings do **not** need `SEI`/`CLI` around operand loads or `JSL $25:00xx`!

#### B. Standard C99/POSIX `<math.h>` & `libm.a` (`fuzix/libm/mathrom_libm.c`)
Provides standard single-precision (`*f`) and classic C (`double`) math entry points backed by `Math_ROM.raw`:

| Category | Direct Bank `$25` `JSL` | Derived C Wrappers in `libm.a` |
|---|---|---|
| **Roots & Powers** | `sqrtf` (`$250030`), `neo_fpowif` (`$250034`) | `powf(x, y)` (fast integer-exp path via `$250034`, general `expf(y * logf(x))`), `cbrtf`, `hypotf`, `ldexpf`, `frexpf` |
| **Trigonometric** | `sinf` (`$250038`), `cosf` (`$25003C`), `tanf` (`$250040`), `atanf` (`$250050`), `atan2f` (`$250054`) | `asinf(x) = atan2f(x, sqrtf(1 - x*x))`, `acosf(x) = atan2f(sqrtf(1 - x*x), x)` |
| **Exponential & Log** | `expf` (`$250044`), `logf` (`$250048`), `log10f` (`$25004C`) | `log2f(x) = logf(x) * 1.44269504f`, `exp2f`, `expm1f`, `log1pf` |
| **Hyperbolic** | — | `sinhf`, `coshf`, `tanhf` (built on `expf`) |
| **Rounding & Bit Ops** | — | `fabsf`, `copysignf`, `floorf`, `ceilf`, `truncf`, `roundf`, `fmodf`, `isnan`, `isinf`, `isfinite` (pure IEEE-754 bit manipulation) |
| **`double` Aliases** | — | `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `exp`, `log`, `log10`, `sqrt`, `pow`, `fabs`, `floor`, `ceil`, `fmod` delegating to `*f` (24-bit mantissa precision, clearly documented in `<math.h>`) |

#### C. `printf` / `scanf` / `strtod` / `atof` Floating-Point Support
Upstream FUZIX gates `%e`/`%f`/`%g` in `vfprintf.c` and `vfscanf.c` behind `#ifdef BUILD_LIBM` and uses a 64-bit-oriented `ecvt.c` (`1e+-256` tables) that does not fit Calypsi's 32-bit `double` (`DBL_MAX_10_EXP == 38`). To keep non-math binaries bloat-free while enabling full FP I/O for `--lm` binaries:
* `libc.a` compiles integer-only `__vfprintf_int`/`__vfnprintf_int` and `__vfscanf_int` with tiny `.pubweak` redirectors (`weak_vfprintf.s`, `weak_vfscanf.s`).
* `libm.a` provides a float32-safe `_fnum()` (`fuzix/libm/fnum_neo.c` supporting `%f`, `%e`, `%E`, `%g`, `%G`, `-0.0`, `nan`/`NAN`, `inf`/`-INF`) plus `-DBUILD_LIBM` `vfprintf_m.o` and `vfscanf_m.o`.
* `fuzix/patches/10-libc-sscanf-large-model.patch` fixes `(uchar*)(unsigned)-1` (`$00:FFFF` truncation) in `sscanf.c`/`vsscanf.c` under 24-bit large model and widens `fp_scan()`'s `n`, `frac`, and `expo` parameters from `int` to `long` in `vfscanf.c`.

#### D. Build Tool Integration (`fuzix/tools/build_userland.py`)
Add `-lm` / `libm.a` support to `build_userland.py` (analogous to `libreadline.a` and `libtermcap.a`), linking `fuzix/build/libc/libm.a` before `libc.a` so `float32_mathrom` symbols take precedence over Calypsi's generic software FP helpers.

### 4.3 Layer 3: Native FUZIX Compiler (`fcc` / `cc`) & On-Target Assembler (`as`)

Upstream FUZIX's native C compiler (`fcc` / `cc` in `Applications/CC/`) does not use `cc65`; instead, it lowers C `float` operations to fixed runtime helper calls in `Library/libs/fplib/`. Because `Math_ROM.raw` uses the exact IEEE-754 single-precision (`float32`) format expected by `fcc`:

1. **On-target `fcc` soft-float backend (`fuzix/fplib-mathrom/`):**
   * Map `fcc`'s 65C816 float helper symbols (`_fadd`, `_fsub`, `_fmul`, `_fdiv`, `_fcmp`, `_itof`, `_ftoi`, `_ltof`, `_ftol`, `_utof`, `_ftou`) to ~12-byte stubs that move operands into `$00:1020-$00:1027`, execute `JSL $25:00xx`, and return `$00:1020`.
   * Install matching `/usr/include/math.h` and `/usr/lib/libm.a` on `build/fuzix_sd.img` when `fcc` is brought up in Chapter 2.
   * **Result:** Native on-target `cc -o trig trig.c -lm` gains full IEEE-754 `float`, `<math.h>`, and automatic Teensy 4.1 HW FPU acceleration with ~300 bytes of stub code instead of a 10+ KiB soft-float library.
2. **On-target 65C816 assembly:**
   * Ship `/usr/include/math_syms.inc` on the FUZIX root filesystem (`mk_sdcard.py`) so native assembly programs can invoke `JSL $25:00xx` directly with zero relocations.

### 4.4 Layer 4: Multi-Bank Language Runtimes on FUZIX (Zero ABI Changes)

Because FUZIX preserves Bank `$25:0000` and `$00:1000-$00:105F` identically (now safely per-process context-switched):

* **MicroPython v1.29.0:** Existing `Python/port/float32_mathrom.s` and `<math.h>` overrides in `mphalport.c` work unmodified under FUZIX.
* **Go VM:** Existing assembly fast-path `op_f32_*` bytecode handlers calling `JSL $25:00xx` work unmodified under FUZIX.
* **FOR-NEO Fortran 77:** Compiled Fortran code emitting `JSL $25:00xx` works under FUZIX (provided `DPR` is restored to `$0600` before calling FUZIX `libc`/syscalls, or operands are written via `STA long:$001020`).

---

## 5. Phased Implementation Plan

### Phase 1: Kernel Memory Reservation, Context Switch & Simulator Parity — COMPLETED
* Shift `KernelLow` to `$001060-$009FFF` in `fuzix/neo_fuzix.scm`; verify `pack_flash_kernel.py` and `Fuzix_ROM.raw` unpack cleanly with >= 900 B free in `KernelLow`.
* Add 95-byte `$00:1000-$00:105E` <-> `u_page:$F000-$F05E` `MVN` save/restore to `save_kcontext` and `restore_kcontext` in `fuzix/platform-neo/tricks.s`.
* Add boot-time Math DP zeroing/probe, per-`execve` Math DP zeroing, and `if (frame[12] == 0x25U) return;` signal guard in `fuzix/platform-neo/main.c`.
* Add `SEI` protection around the Teensy HW FPU MMIO sequence in `tools/build_math_rom.c` and rebuild `build/rom/Math_ROM.raw`.
* Ensure FUZIX simulator test fixtures (`tests/test_fuzix_*.py`) load `build/rom/Math_ROM.raw` into Bank `$25` (`$250000`).
* **Exit Gate:** All 46 existing FUZIX pytest tests pass with `KernelLow` at `$001060`, and `make flash-image` builds cleanly.

### Phase 2: Calypsi `libm.a`, `<math.h>`, `float32` Shims & `/bin/fpu` — COMPLETED
* Add `fuzix/cpu-65c816-calypsi/mathrom_api.s` (24 active Bank `$25` slots) and `float32_mathrom_fuzix.s` (Calypsi `_Float32*` operator overrides verified via `cc65816 --list-file`).
* Added `fuzix/libm/neo_math.h`, `fuzix/libm/math.h`, `fuzix/libm/mathrom_libm.c`, and `fuzix/libm/fnum_neo.c` (overlaid into `fuzix/build/libc/include/` by `build_libc.py` and installed into `/usr/include/` by `mk_sdcard.py`; `libm.a` = 6 objs, 79,272 B including `-DBUILD_LIBM` `vfprintf_m.o` and `vfscanf_m.o`).
* Update `fuzix/tools/build_libc.py` to build `fuzix/build/libc/libm.a` and update `fuzix/tools/build_userland.py` to support optional `libm.a` linking.
* Add `/bin/fpu` utility (`fuzix/userland/fpu.c`) and install `/usr/include/math_syms.inc` via `fuzix/tools/mk_sdcard.py`.
* Enabled `%f`/`%e`/`%E`/`%g`/`%G` `printf`/`sprintf` and `sscanf` via `fnum_neo.c` + `.pubweak` overrides in `libm.a`, and fixed large-model `sscanf`/`vsscanf`/`vfscanf` via `10-libc-sscanf-large-model.patch` (verified alongside `strtod`/`atof` in `tests/test_fuzix_math_rom.py`).
* **Exit Gate:** Standalone C test binary linked with `libm.a` compiles cleanly, shrinks vs. Calypsi software FP, and executes `float` operators and `<math.h>` functions on FUZIX.

### Phase 3: Multitasking Preemption, Signal, `fork()` & Dual-Mode FPU Verification — COMPLETED
* Create `tests/test_fuzix_math_rom.py` covering:
  1. **Accuracy & Edge Cases under FUZIX:** `fadd`, `fsub`, `fmul`, `fdiv`, `sqrtf`, `sinf`, `cosf`, `tanf`, `expf`, `logf`, `log10f`, `atanf`, `atan2f`, `powf`, `asinf`, `acosf`, `floorf`, `ceilf`, `fmodf`, plus `±0.0`, `±Inf`, `qNaN` domain checks (`<= 2 ULP`).
  2. **100 Hz Concurrent Preemption Stress:** Spawn 4 concurrent FUZIX processes in tight loops executing `sinf`/`cosf`/`expf`/`logf`/`sqrtf` (`sin^2(x) + cos^2(x) == 1.0`, `exp(log(x)) == x`) simultaneously under 100 Hz VIA timer preemption; assert **zero** cross-process Math DP corruption across hundreds of context switches.
  3. **`fork()` & Multi-Bank Compatibility:** Verify a parent and forked child (including a multi-bank executable) both call `Math_ROM.raw` before and after `fork()` with zero relocation corruption (`$25` untouched).
  4. **Async Signal Safety (`SIGINT` / `SIGALRM`):** Send signals while a process runs continuous transcendental loops; verify the `frame[12] == 0x25U` guard prevents mid-call corruption and the process resumes with exact numerical results.
  5. **Teensy 4.1 HW FPU Runtime Toggle (`/bin/fpu`):** Run `fpu status`, `fpu on`, re-run concurrent math stress in HW FPU mode (in simulator with Teensy FPU enabled), then `fpu off`, verifying identical numerical results and zero Teensy MMIO races.
* **Exit Gate:** 100% pass on `tests/test_fuzix_math_rom.py` plus full FUZIX regression suite (`tests/test_fuzix_*.py`) and full AIM-65 NEO Monitor/SD-DOS/Math ROM regression suite (`make test-full`).

### Phase 4: Native `fcc` Soft-Float Bridge & Documentation (Follow-Up)
* Wire `fcc` 65C816 float helper symbols to Bank `$25` `JSL` stubs when bringing up on-target `cc`/`fcc`.
* Document `<math.h>`, `-lm`, `libm.a`, and `/bin/fpu` in `web/docs/Fuzix-Programmers-Manual.md` (Chapter 1 & Chapter 2), `web/docs/fuzix/Fuzix-AIM-65-NEO.md`, and `web/docs/fuzix/Fuzix-userland.md`.

---

## 6. Acceptance Criteria

| Criterion | Verification Method | Requirement |
|---|---|---|
| **No Bank `$00` Kernel Corruption** | `fuzix/build/fuzix.lst` + full boot/hardening tests | **PASS:** `KernelLow` starts at `$001060` (728 B free incl. boot banner); `$00:1000-$00:105F` strictly reserved |
| **Preemption Isolation** | `test_fuzix_math_rom.py` (4 concurrent processes @ 100 Hz) | **PASS:** 0 corrupted results across 4-way SW & HW worker stress |
| **Teensy HW FPU Atomicity** | `test_fuzix_math_rom.py` (`fpu status/check/run/on/off` + OpenBus fallback) | **PASS:** Identical results to SW mode; zero MMIO races; clean SW fallback when Teensy absent |
| **IEEE-754 Accuracy** | `test_fuzix_math_rom.py` | **PASS:** <= 1 ULP core/`sqrtf`; <= 2 ULP transcendentals; exact `NaN`/`±Inf`/`-0.0`; `_Float32*` shims shrink binary |
| **Signal & `fork()` Safety** | Multi-bank `fork()` + async `SIGINT` via `__sig_dispatch` | **PASS:** `PBR == $25` deferral + 24-bit multi-bank signal dispatch verified (`errs=0`, `sigs>=2`) |
| **Monitor/SD-DOS Parity** | `pytest tests/test_math_rom*.py tests/test_fuzix_*.py` | **PASS:** 63/63 Phase 1 regression + 3/3 `test_fuzix_math_rom.py`; unified `Math_ROM.raw` in Bank `$25` |
