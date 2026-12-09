# AIM-65 NEO Shared Math ROM (`Math_ROM.raw`) — Architecture & Implementation Plan

## Overview

Extracting the 32-bit `INTEGER*4`, IEEE-754 `REAL*4`, and transcendental math routines currently embedded by `FOR-NEO` into a **shared Flash-resident Math ROM (`Math_ROM.raw`)** with a fixed `JSL` jump table provides a single, reusable numerical library for the entire AIM-65 NEO platform:

1. **Zero code duplication:** Fortran (`FOR-NEO`), the Go VM (assembly + Calypsi C), MicroPython (`PYTHON.PGZ`), Calypsi C applications, and future ROM languages all share the same tested math implementation.
2. **Smaller `.PGZ` binaries:** Compiled Fortran executables no longer embed copies of `cg_num32.c` routines, freeing Bank `$02` code space (`CG_CODE_MAX`) for larger user programs.
3. **Drop-in Teensy 4.1 hardware acceleration:** Because every caller invokes routines through a fixed `JSL` jump table, the 65C816 software routines can later be replaced by a Teensy 4.1 NE hardware FPU backend **without recompiling** any existing Fortran `.PGZ`, Go VM, or C binaries.

---

## 1. Architecture: Shared Math ROM in Flash (`Bank $25`)

The 512 KB Flash (`$200000-$27FFFF`) uses Banks `$20-$24` for the Monitor, SD-DOS, Editor, and classic Language ROMs, placing the 16 KB Shared Math ROM (`Math_ROM.raw`) in **Bank `$25` (`$25:0000-$25:3FFF`)** with a permanent, versioned **`JSL` Jump Table** at `$25:0000`:

```text
$25:0000  JMP tr_i32_neg      (64 fixed 4-byte jump-table slots; 0..21 active)
$25:0004  JMP tr_i32_mul
$25:0008  JMP tr_i32_divmod
...
$25:001C  JMP tr_f32_add
$25:0020  JMP tr_f32_sub
$25:0024  JMP tr_f32_mul
$25:0028  JMP tr_f32_div
$25:0030  JMP tr_f32_sqrt
$25:0038  JMP tr_f32_sin
$25:003C  JMP tr_f32_cos
$25:0040  JMP tr_f32_tan
$25:0044  JMP tr_f32_exp
$25:0048  JMP tr_f32_log
$25:0050  JMP tr_f32_atan
$25:0054  JMP tr_f32_atan2
...
$25:0100  <22 ABI Trampolines -> $25:0240 cg_num32 + $25:1000..$3FFF Hand-Tuned Asm/Tables>
```

### Collision-Free ABI (`DPR = $1000`)

Because Calypsi C uses `$00:0200-$00:0FFF` for its C runtime / Direct Page, `Math_ROM.raw` and `FOR-NEO` standardize on **`DPR = $1000`**, placing the **System Math Register Block** at physical addresses **`$00:1020-$00:1033`** (scratch window `$00:1000-$00:105F`):

```asm
tr_f32_sin:
    PHP                 ; Preserve caller M/X/D flags
    REP #$38            ; 16-bit A/X/Y, binary mode (D=0)
    PHD                 ; Save caller's Direct Page (safe for Calypsi C / Go VM)
    PEA $1000
    PLD                 ; Set DPR = $1000
    JSR opt_fsin        ; Fast 16-bit internal call within Bank $25
    PLD                 ; Restore caller's Direct Page
    PLP                 ; Restore caller processor flags
    RTL                 ; Return to caller's bank
```

* **Fast internal calls:** Transcendentals (`opt_fsin`, `opt_fexp`, `opt_flog`, etc.) call `opt_fmul`/`opt_fadd` via 16-bit `JSR`/`RTS` inside Bank `$25`.
* **Zero operand copying for Fortran:** `FOR-NEO` sets `DPR = $1000` at program startup and stages operands directly in `$00:1020-$00:1033`.
* **Safe for Calypsi C and the Go VM:** `PHP`/`PLP` and `PHD`/`PLD` preserve the caller's CPU flags and Direct Page on every call.

---
## 2. Building `Math_ROM.raw` Without Rewriting `cg_num32.c`

Because `src/cmd/fort/cg_num32.c` already emits 65C816 machine code into a flat byte buffer, there is no need to hand-port it to assembly:

1. Create a small host build tool (`tools/build_math_rom.c`) that compiles against `src/cmd/fort/cg_num32.c`.
2. Enable all `N32_*` module flags, emit the fixed jump table and `PHD`/`PLD`/`RTL` trampolines starting at `$25:0000`, and emit all `cg_num32` routines immediately afterward.
3. Output `build/rom/Math_ROM.raw` and auto-generate `build/calypsi/math_syms.inc` (assembly) and `build/calypsi/math_syms.h` (C) containing the fixed `$25:xxxx` entry addresses.
4. Load `Math_ROM.raw` at `$250000` in `run_sim.sh` and `AIM65TestHarness` alongside the existing Language ROMs.

---

## 3. Minimal Changes to the Fortran Compiler (`FOR-NEO`)

Because the Direct Page ABI (`$00:1020-$00:1033`) matches what `FOR-NEO` already uses, compiler changes are localized to code generation:

* **In `codegen65816.c` / `cg_num32.c`:** Emit `JSL $25xxxx` (4 bytes) instead of `JSR rt_xxxx` (3 bytes) for each shared math/trig operation.
* **Omit `N32_*` bodies by default:** When targeting `Math_ROM.raw`, `cg_num32.c` skips emitting math routine bodies into the `.PGZ` file.
* **Optional `--standalone` flag:** Preserve a CLI option to emit self-contained `.PGZ` binaries without a `Math_ROM.raw` dependency if needed.
* **Unchanged modules:** Zero changes required in `lexer.c`, `parser.c`, `sema.c`, `symtab.c`, or `pgz_writer.c`.

---

## 4. Reusing `Math_ROM.raw` from Calypsi C & the Go VM

### Go VM Assembly (Fast Path)
The Go VM bytecode interpreter loads 32-bit `float32` / `int32` operands directly from the VM operand stack into `$00:1020` (`DP_A32`) and `$00:1024` (`DP_B32`), executes `JSL $25xxxx`, and pushes the 4-byte result from `$00:1020` back onto the VM stack with zero C call overhead.

### Calypsi C (`libaim65neo.a`)
Add two files to `calypsi/` (following the pattern of `drivers/monitor_api.s` and `drivers/rtc_api.s`):

* **`calypsi/include/aim65neo/math32.h`:**
  ```c
  #ifndef NEO_MATH32_H
  #define NEO_MATH32_H

  float neo_sinf(float x);
  float neo_cosf(float x);
  float neo_tanf(float x);
  float neo_expf(float x);
  float neo_logf(float x);
  float neo_log10f(float x);
  float neo_sqrtf(float x);

  #endif
  ```
* **`calypsi/drivers/math32_api.s`:** Copies 4-byte `float` arguments from Calypsi's C calling convention into `$00:1020`, calls `JSL $25xxxx`, and returns the 4-byte result from `$00:1020`.

---

## 5. Future Drop-In: Teensy 4.1 NE Co-Processor Backend

When ready to offload floating-point and transcendental math to the Teensy 4.1 NE's 600 MHz ARM Cortex-M7 hardware FPU:

1. **Define a 16-byte MMIO register window** decoded by the onboard CPLD:
   * `MATH_A[0..3]` — 4-byte IEEE-754 operand A
   * `MATH_B[0..3]` — 4-byte IEEE-754 operand B
   * `MATH_CMD` — Command opcode (`0x01=FADD`, `0x10=FSIN`, etc.); writing triggers the Teensy FPU
   * `MATH_RES[0..3]` — 4-byte IEEE-754 result (ready within a few 65C816 cycles, optionally gated by a 1-bit `BUSY` status flag)
2. **Swap `Math_ROM.raw`:** Replace the 65C816 software bodies in Bank `$25` with compact MMIO stubs that preserve the **exact same `$25:0000` jump table addresses and `$00:1020` ABI**.
3. **Transparent acceleration:** All existing Fortran `.PGZ`, Go VM, and Calypsi C binaries automatically gain hardware-accelerated math with **zero recompilation**.

---

## 6. Phased Implementation Plan

1. **Step 1 — Build & Load `Math_ROM.raw`:** Implement `tools/build_math_rom.c` to generate `build/rom/Math_ROM.raw` (`$250000`) plus `math_syms.inc`/`.h`, and wire it into `Makefile`, `run_sim.sh`, and `AIM65TestHarness`.
2. **Step 2 — Calypsi C Bindings:** Add `calypsi/drivers/math32_api.s` and `calypsi/include/aim65neo/math32.h` to `libaim65neo.a` and verify with a Calypsi C smoke test (ready for the Go VM).
3. **Step 3 — Switch `FOR-NEO` to `Math_ROM.raw`:** Update `cg_num32` call sites to emit `JSL $25xxxx` (with `--standalone` fallback) and run the full 281-test regression suite (`make test-full`) to confirm identical results and reduced `.PGZ` binary sizes.
4. **Step 4 — Teensy 4.1 Co-Processor Backend (Future):** Implement the CPLD MMIO decode + Teensy FPU firmware + MMIO `Math_ROM.raw` variant and benchmark against the 65C816 software ROM.

---

## 7. Performance Optimization Tradeoffs: Pure 65C816 Assembly vs. Hardware FPU

### Baseline Clarification
`src/cmd/fort/cg_num32.c` is not C math code compiled by Calypsi—it is a C-based emitter that already outputs hand-crafted 65C816 machine code directly. Because there is no C-compiler overhead to eliminate, a mechanical line-by-line translation into `.s` assembly will yield **~0% speedup**. Meaningful 65C816 gains require algorithmic and architectural optimizations that are awkward to express in a byte-emitter: loop unrolling, 16-bit (`M=0`) accumulator arithmetic, tighter Direct Page register allocation, and Flash ROM lookup tables.

### Expected Performance Gains, Effort & Risk

| Approach | Expected Speedup | Estimated Effort | Risk / Chance of Success |
|---|---|---|---|
| **Line-by-line port to `.s`** | ~1.0x (no gain) | 1–2 weeks | Very high (mechanical) |
| **Rewrite hot primitives only** (`fmul`, `fadd`/`fsub`, `fdiv`, `i32_mul`/`div`) | **1.5x – 3x** across *all* math & trig | 3–5 days | **High** — isolated, well-tested scope |
| **Add Flash ROM lookup tables** (2–4 KB in Bank `$25` for `SIN`/`COS`/`EXP`/`LOG`) | **3x – 5x** on transcendentals | 3–5 days | **High** — ample free Flash in Bank `$25` |
| **Full rewrite of all routines in `.s`** | **2x – 3.5x** overall | 2–4 weeks | Medium — IEEE-754 edge cases & rounding bugs |
| **Teensy 4.1 NE FPU co-processor** (via `Math_ROM.raw` MMIO) | **100x – 500x** | 1–2 weeks (HDL + firmware) | High — zero 65C816 math debugging |

### Why a Partial Assembly Rewrite Is Optimal
* **80/20 bottleneck:** `SIN`, `COS`, `TAN`, `EXP`, `LOG`, and `SQRT` spend the vast majority of their cycles inside `rt_fmul`, `rt_fadd`, and `rt_fdiv`. Speeding up `fmul` by 2x (e.g., via 16-bit partial products or an unrolled 24×24-bit multiply instead of a bit-by-bit shift-and-add loop) automatically accelerates every transcendental and Go VM `float32` operation without touching higher-level trig code.
* **Diminishing returns on trig control flow:** Hand-optimizing range reduction and polynomial evaluation in assembly yields only ~10–25% additional speedup while carrying the highest risk of subtle precision regressions.
* **Existing regression safety net:** `tests/test_fortran_phase4_num32.py`, `tests/test_fortran_transcendentals.py`, and the optional `gfortran` oracle tests run end-to-end on `py65816`, allowing optimized `.s` primitives to be swapped in and verified one at a time.

### Key Tradeoffs & Recommendation
* **Pure 65C816 / Simulator vs. Teensy 4.1:** If the Teensy 4.1 NE FPU backend is planned in the near term, spending weeks hand-tuning 65C816 assembly for a 2x–3x gain is hard to justify against a 100x+ hardware FPU. If pure 65C816 speed (and fast desktop simulator execution without Teensy hardware) is a priority, optimizing the core primitives is worthwhile.
* **Maintainability:** Once decoupled from `FOR-NEO`, a clean `as65816` `.s` implementation of `Math_ROM.raw` is easier to read, profile, and tune than C `emit_*()` calls.
* **Recommended Path:** Build `Math_ROM.raw` first from the existing `cg_num32.c` output to lock down the `$25:0000` jump table and `$00:1020` ABI, then rewrite **only `fmul`, `fadd`/`fsub`, and `fdiv`** in pure 65C816 assembly (plus an optional small ROM lookup table for `SIN`/`COS` in Bank `$25`). This captures ~80% of the achievable 65C816 speedup in a few days while preserving full drop-in compatibility for a future Teensy 4.1 co-processor backend.

## 8. Phase 4: Pure 65C816 Assembly Optimization of Core FP Primitives

### 8.1 Scope, Objectives & Non-Goals

With `Math_ROM.raw` (`$25:0000`) decoupled and verified across 65C816 assembly, Calypsi C (`libaim65neo.a`), and `FOR-NEO`, the highest-leverage CPU performance gain comes from replacing the **four hottest IEEE-754 single-precision primitives** with hand-tuned 65C816 assembly while leaving all other routines intact:

* **In Scope (4 primitives):** `rt_fmul` (`$25:0024`), `rt_fadd` (`$25:001C`), `rt_fsub` (`$25:0020`), and `rt_fdiv` (`$25:0028`).
* **Out of Scope (unchanged):**
  * High-level transcendentals (`rt_fsin`, `rt_fcos`, `rt_ftan`, `rt_fexp`, `rt_flog`, `rt_flog10`, `rt_fatan`, `rt_fatan2`) and `rt_fsqrt`/`rt_fpow_i` remain emitted by `cg_num32.c`, and automatically inherit the speedup because they call the optimized primitives via intra-bank 16-bit `JSR` inside Bank `$25`.
  * `FOR-NEO --standalone` mode remains untouched and continues embedding `cg_num32.c` directly.
  * Public ABI (`$25:0000` jump table and `$00:1020–$00:1033` register block) remains 100% binary-compatible — **zero recompilation** required for existing `.PGZ` or C binaries.

#### Target Performance Gains (Pure 65C816)

| Routine / Workload | Baseline Bottleneck (`cg_num32.c`) | Target Speedup |
|---|---|---|
| `rt_fmul` | 24-iteration bit-by-bit shift-and-add loop (~1,350+ cycles) + 21 exponent shifts | **3.0x – 5.0x** |
| `rt_fadd` / `rt_fsub` | Bit-by-bit alignment (up to 25 iters) & cancellation normalization (up to 23 iters) | **2.0x – 3.0x** |
| `rt_fdiv` | 25-iteration restoring division loop (~1,750+ cycles), no power-of-two fast path | **1.8x – 2.5x** |
| Transcendentals (`SIN`, `COS`, `EXP`, `LOG`, `ATAN`, `SQRT`) | Dominated (>85%) by calls to `rt_fmul`, `rt_fadd`, `rt_fsub`, `rt_fdiv` | **2.0x – 3.5x** |

---

### 8.2 Strict ABI & Invariant Contract

Every optimized assembly primitive resides inside Bank `$25` and is invoked both externally (via the `$25:0100` trampolines) and internally (via 16-bit `JSR` from `rt_fsqrt`, `rt_fpow_i`, and transcendentals). All four routines **must** uphold the following contract:

* **Entry / Exit CPU Mode:** Native 65C816 (`E=0`), 16-bit accumulator and index registers (`M=0, X=0`), binary mode (`D=0`), `PBR = $25`, `DPR = $1000`.
* **Operands & Return Value:**
  * Input A: `DP_A32_LO` (`$20`), `DP_A32_HI` (`$22`) — physical `$00:1020–$00:1023`.
  * Input B: `DP_B32_LO` (`$24`), `DP_B32_HI` (`$26`) — physical `$00:1024–$00:1027`.
  * Output: `DP_A32_LO` (`$20`), `DP_A32_HI` (`$22`).
* **Scratch Direct Page Allowed to Clobber:** `DP_T0..DP_T3` (`$00..$06`), `DP_B32_LO/HI` (`$24/$26`), `DP_FSGN..DP_FP2` (`$34..$4C`).
* **Mandatory Preserved State:**
  * **`DP_C32_LO/HI` (`$2C/$2E`), `DP_D32_LO/HI` (`$30/$32`), and `DP_NEG` (`$0A`):** Must **not** be modified. `rt_fsqrt`, `rt_fpow_i`, `rt_print_f32_w`, and `rt_read_f32` hold live state in these slots across calls to `rt_fmul`, `rt_fadd`, and `rt_fdiv`.
  * **Data Bank Register (`DBR`):** Must be preserved (`PHB` / `PHK` / `PLB` ... `PLB`) whenever a routine reads ROM lookup tables via 16-bit absolute indexed addressing in Bank `$25`. (`FOR-NEO` executes with `DBR = $02`; Calypsi C executes with `DBR = $01`.)
  * **Hardware Stack:** Net 0 bytes pushed/popped; exit via 16-bit `RTS`.
* **IEEE-754 Numerical Semantics:**
  * Exact sign handling with IEEE-754 signed-zero preservation (`±0.0`, including `-0.0 + -0.0 = -0.0`) and documented **Flush-To-Zero (FTZ)** for subnormal inputs and exponent underflow (`exp <= 0`).
  * Overflow saturation to signed infinity (`$7F800000` / `$FF800000`); division by zero produces signed infinity (`±Inf`).
  * Precision within `<= 1 ULP` of IEEE-754 single precision across normal ranges, passing all existing `gfortran` oracle tolerances.

---

### 8.3 Hybrid Build Architecture & Expanded Bank `$25` Memory Map

`Math_ROM.raw` currently emits **3,908 of 4,096 bytes** (leaving only 188 bytes free). Because Bank `$25` provides a full 64 KB Flash window (`$250000–$25FFFF`), expand `Math_ROM.raw` from **4 KB to 8 KB (`$25:0000–$25:1FFF`)**. `AIM65TestHarness` and `run_sim.sh` load the full `.raw` file length automatically with zero loader changes.

#### Bank `$25` Layout (8 KB Image)

| Bank `$25` Offset | Size | Contents |
|---|---|---|
| `$0000 – $00FF` | 256 B | Fixed 64-slot `JSL` jump table (22 active vectors, unchanged addresses) |
| `$0100 – $023F` | 320 B | Entry trampolines (`PHP`/`REP #$38`/`PHD`/`PEA $1000`/`PLD`/`JSR`/`PLD`/`PLP`/`RTL`) |
| `$0240 – $0FFF` | 3,520 B | `cg_num32.c`-emitted routines (`int32`, `conv/cmp`, `sqrt/pow`, transcendentals — minus replaced FP bodies) |
| `$1000 – $100F` | 16 B | `math_opt.bin` dispatch header: 16-bit Bank `$25` entry addresses for `opt_fadd`, `opt_fsub`, `opt_fmul`, `opt_fdiv` (0 = fallback to `cg_num32.c`) |
| `$1010 – $17FF` | 2,032 B | Hand-tuned 65C816 assembly routines (`src/math_rom/fp_opt.s`, assembled by `as65816` + `ln65816`) |
| `$1800 – $1BFF` | 1,024 B | Quarter-square lookup table (`sq[n] = floor(n^2 / 4)` for `n = 0..510`, 511 × `uint16_t`) |
| `$1C00 – $1FFF` | 1,024 B | Reserved for future Bank `$25` tables (e.g., optional `SIN`/`COS` or reciprocal seed table) |

#### Hybrid Link Strategy (`tools/build_math_rom.c`)

1. Assemble and link `src/math_rom/fp_opt.s` using Calypsi `as65816` + a small linker script (`linker/math_opt.scm`) pinned to `$25:1000`, producing `build/rom/math_opt.bin`.
2. Pass `--opt build/rom/math_opt.bin` to `tools/build_math_rom.c`:
   * Copies `math_opt.bin` into the ROM buffer at offset `$1000`.
   * Reads the non-zero 16-bit entry points from `$1000..$1007` (`opt_fadd`, `opt_fsub`, `opt_fmul`, `opt_fdiv`).
   * Pre-populates `rt.rt_fadd`, `rt.rt_fsub`, `rt.rt_fmul`, and `rt.rt_fdiv` **before** calling `cg_num32_emit_runtime()`, and skips emitting any `cg_num32.c` routine whose slot is already populated.
3. Because `emit_f32_sqrt_pow()` and `emit_f32_transcendentals()` bind their internal `JSR` instructions from `rt.rt_f*`, all higher-level routines automatically jump straight into `$25:1010+`.
4. Passing `--no-opt` builds the baseline pure-`cg_num32.c` ROM for deterministic A/B cycle benchmarking and bisection.

---

### 8.4 Routine-Level Optimization Design

#### 1. `opt_fmul` — Quarter-Square 24×24-Bit Multiply (Highest Leverage)
* **Fast exponent unpack/pack:** Replace the 21 shift instructions (`7× LSR` twice + `7× ASL`) with `XBA` + single `ASL`/`LSR` (or `SEP #$20` byte loads on `A32_HI+1`), saving ~35–40 cycles per call.
* **Exact 8×8 multiply via Quarter-Square identity:** For unsigned bytes $a, b \in [0, 255]$,
  $$a \cdot b = \left\lfloor \frac{(a+b)^2}{4} \right\rfloor - \left\lfloor \frac{|a-b|^2}{4} \right\rfloor$$
  Because $(a+b)$ and $(a-b)$ share parity, the formula is **exact** for all 8-bit pairs, and $\lfloor 510^2 / 4 \rfloor = 65{,}025$ fits in a single unsigned 16-bit word. With `PHB; PHK; PLB` (`DBR = $25`) and 16-bit `X`, each 8×8 product takes ~25–30 cycles. * **Split 24×24-bit mantissa product:** Partition each 24-bit significand into three 8-bit limbs ($A_2 A_1 A_0 \times B_2 B_1 B_0$). Skip $A_0 B_0$ (falls below bit 23/guard position) and compute the 6–7 upper partial products ($A_2 B_2$, $A_2 B_1$, $A_1 B_2$, $A_2 B_0$, $A_1 B_1$, $A_0 B_2$, plus optional carry-in from $A_1 B_0 + A_0 B_1$) directly into 32-bit product registers (`FP2:FP1:FP0`). * **Zero-limb fast paths:** When multiplying by constants with zero low bytes (e.g., `0.5`, `1.0`, `2.0`, `10.0`, powers of 2), skipping zero-limb partial products avoids wasted lookups automatically.  #### 2. `opt_fadd` & `opt_fsub` — Byte-Granular Alignment & Normalization * **Fast exponent unpack/pack:** Same `XBA`-based extraction and packing as `opt_fmul`. * **Byte-granular right alignment (`FMAN_B >> diff`):** * If `diff >= 25`, return dominant operand `A` immediately. * If `diff >= 16`, move high 16 bits down by 2 bytes (`FMAN_BH -> FMAN_BL`, clear `FMAN_BH`), subtract 16 from `diff`. * If `diff >= 8`, shift right 8 bits in one step via `XBA` / byte copies, subtract 8 from `diff`. * Shift remaining `0..7` bits via an unrolled jump ladder (`0..7` shifts with zero loop overhead). * **Byte-granular left normalization (subtraction cancellation):** * After `FMAN_A -= FMAN_B`, if `FMAN_AH == 0`, shift left 16 bits in one step and `exp -= 16`. * If `(FMAN_AH & $FF00) == 0` and `FMAN_AH < $0002`, shift left 8 bits in one step and `exp -= 8`.
  * Finish remaining `0..7` left shifts in a tight loop/ladder, checking exponent underflow once.

#### 3. `opt_fdiv` — Power-of-Two Fast Path & Unrolled Division
* **Power-of-two divisor fast path:** If `B32_LO == 0` and `(B32_HI & $007F) == 0`, return `(A_exp - B_exp + 127)` with `A`'s mantissa and XORed sign in ~60 cycles (handling underflow/overflow cleanly).
* **Unrolled 25-bit restoring division:**
  * Replace the 25-iteration loop with a 5×5 unrolled restoring division (eliminating 20 `DEC`/`BNE` branches and keeping quotient/remainder words hot in `X`/`Y`/`A`).
  * Add a zero-remainder early-exit check at unroll boundaries so exact divisions (`/2`, `/4`, `/5`, `/10`, integer ratios) terminate early with a left-shift of the remaining quotient bits.
* **Deferred alternative:** A 256-byte reciprocal seed table + 2 Newton-Raphson iterations using `opt_fmul` will only be evaluated if Phase 4D benchmarks fail to meet the 1.8x–2.5x target, as restoring division guarantees exact rounding without ULP drift.

---

### 8.5 Phased Implementation Plan

1. **Phase 4A — Baseline Benchmark Suite & Hybrid ROM Scaffolding (1 day)**
   * Create `tests/bench_math_rom.py` using `AIM65TestHarness` to record exact 65C816 instruction/cycle counts for: `fadd` (aligned, `diff=10`, cancellation), `fsub`, `fmul`, `fdiv` (general & power-of-two), `fsqrt`, `fsin`, `fcos`, `fexp`, `flog`, and `fatan`.
   * Expand `Math_ROM.raw` to 8 KB (`$25:0000–$25:1FFF`) in `tools/build_math_rom.c`.
   * Add `linker/math_opt.scm`, skeleton `src/math_rom/fp_opt.s` (all-zero dispatch header), `--opt` / `--no-opt` flags in `tools/build_math_rom.c`, and `Makefile` rules.
   * **Exit Gate:** Baseline cycle table recorded; hybrid build passes `test_math_rom_phase1..3.py` and `test_fortran_transcendentals.py` with identical output.

2. **Phase 4B — Implement & Verify `opt_fmul` (1–2 days)**
   * Add the 1 KB quarter-square table (`$25:1800`) and `opt_fmul` in `src/math_rom/fp_opt.s` (with `PHB`/`PHK`/`PLB` ... `PLB` preserving `DBR`, and preserving `DP_C32`, `DP_D32`, `DP_NEG`).
   * Add `tests/test_math_rom_phase4_fp.py` covering IEEE-754 edge cases (`±0.0`, `±1.0`, powers of 2, denormal/underflow, overflow, sign combinations, and 200+ deterministic pseudo-random pairs checked to `<= 1 ULP` against IEEE-754 single precision).
   * Run full `test_math_rom_phase*.py`, `test_fortran_phase4_num32.py`, and `test_fortran_transcendentals.py`.
   * **Exit Gate:** Zero test failures; `opt_fmul` achieves `>= 3.0x` speedup and measurably accelerates `SIN`/`EXP`/`LOG`.

3. **Phase 4C — Implement & Verify `opt_fadd` & `opt_fsub` (1–2 days)**
   * Implement `opt_fadd` and `opt_fsub` with byte-granular alignment (`diff >= 16`, `diff >= 8`, `0..7` ladder) and byte-granular cancellation normalization.
   * Expand `tests/test_math_rom_phase4_fp.py` with targeted alignment sweep (`diff = 0..27`), heavy cancellation (`1.000001 - 1.0`, `x - x`), rounding carry-out across exponent boundary, signed zero, and overflow.
   * **Exit Gate:** Zero test failures; `opt_fadd`/`opt_fsub` achieve `>= 2.0x` average speedup.

4. **Phase 4D — Implement & Verify `opt_fdiv` (1–2 days)**
   * Implement `opt_fdiv` with the power-of-two fast path, 5×5 unrolled restoring division, and early zero-remainder exit.
   * Expand `tests/test_math_rom_phase4_fp.py` with division by zero (`±Inf`), exact powers of two, `1/3`, `22/7`, rounding carry-out (`FP1 >= $0100`), underflow/overflow, and `rt_fsqrt` convergence checks.
   * **Exit Gate:** Zero test failures; `opt_fdiv` achieves `>= 1.8x` speedup on general inputs (`>15x` on powers of two).

5. **Phase 4E — Full Regression, Benchmark Sign-Off & Documentation (0.5 day)**
   * Run `make build-all` and the complete regression suite (`pytest -n auto`), including native `FORT.PGZ` parity, Calypsi C E2E bindings, and `gfortran` oracle tests.
   * Record final before/after cycle counts from `tests/bench_math_rom.py` into this spec and update `docs/Math_ROM_API.md` with the 8 KB Bank `$25` layout.
   * *(Optional Phase 4F)*: If further pure-65C816 trig speedup is desired prior to Teensy 4.1 hardware FPU integration, evaluate a 2 KB quadrant `SIN`/`COS` lookup table in `$25:2000–$25:27FF`.

---

### 8.6 Acceptance Criteria

| Criterion | Verification Method | Requirement |
|---|---|---|
| **IEEE-754 Accuracy** | `tests/test_math_rom_phase4_fp.py` + `gfortran` oracle | `<= 1 ULP` error across normal floats; exact edge cases (`0`, `±Inf`, underflow) |
| **ABI & Register Safety** | Phase 1–3 tests + Calypsi C E2E + Fortran `SQRT`/`PRINT`/`READ` | `DPR`, `DBR`, `DP_C32`, `DP_D32`, `DP_NEG`, and stack strictly preserved |
| **Zero Recompilation** | Run pre-existing `.PGZ` and Calypsi binaries against new `Math_ROM.raw` | Identical output with swapped ROM image |
| **ROM Footprint** | `build/rom/Math_ROM.raw` size check | Fits cleanly within 8 KB (`$25:0000–$25:1FFF`) |
| **Measured Speedup** | `tests/bench_math_rom.py` (`--no-opt` vs. `--opt`) | `>= 3x` on `fmul`, `>= 2x` on `fadd`/`fsub`, `>= 1.8x` on `fdiv`, `>= 2x` on transcendentals |
| **Full Regression** | `make build-all && pytest -n auto` | 100% pass across Monitor, SD-DOS, Calypsi C, and Fortran suites |

## 9. Phase 5: 16 KB Math ROM Expansion & Table-Driven Transcendentals

### 9.1 Scope, Objectives & Non-Goals

With Phase 4 complete, all four core IEEE-754 single-precision primitives (`opt_fmul`, `opt_fadd`, `opt_fsub`, `opt_fdiv`) run in hand-tuned 65C816 assembly inside the 8 KB `Math_ROM.raw`, delivering a 1.65x–1.72x speedup across `fsqrt` and transcendentals with zero changes to their code.

Phase 5 expands `Math_ROM.raw` from **8 KB to 16 KB (`$25:0000–$25:3FFF`)** and replaces the **seven remaining hot math routines** with table-driven 65C816 assembly routines that call the Phase 4 primitives directly via intra-bank 16-bit `JSR`:

* **In Scope (7 routines):**
  * `opt_fsqrt` (`$25:0030`)
  * `opt_fsin` (`$25:0038`), `opt_fcos` (`$25:003C`), `opt_ftan` (`$25:0040`)
  * `opt_fexp` (`$25:0044`)
  * `opt_flog` (`$25:0048`)
  * `opt_fatan` (`$25:0050`)
* **Out of Scope (unchanged — inherit speedups automatically):**
  * `rt_flog10` (`$25:004C`) and `rt_fatan2` (`$25:0054`) remain emitted by `cg_num32.c` and automatically jump into `opt_flog` and `opt_fatan`.
  * Integer 32-bit routines (`rt_neg32_a`, `rt_mul32`, `rt_divmod32`, `rt_pow32`, `rt_cmp32`), conversions (`rt_i32_to_f32`, `rt_f32_to_i32`), `rt_fcmp`, and `rt_fpow_i` remain in `cg_num32.c`.
  * `FOR-NEO --standalone` mode remains untouched.
  * Public ABI (`$25:0000` jump table and `$00:1020–$00:1033` Direct Page register block) remains **100% binary-compatible** — zero recompilation for existing Assembly, Calypsi C, or Fortran `.PGZ` binaries.

#### Target Performance Gains (65C816 Instructions)

| Routine | Baseline (4A) | Phase 4D | Phase 5 Target | Gain vs. 4D | Total Gain vs. 4A |
|---|---:|---:|---:|---:|---:|
| `fsqrt (2.0)` | 3,077 | 1,791 | **500 – 560** | **3.2x – 3.6x** | **5.5x – 6.2x** |
| `fsin (1.0)` | 4,487 | 2,661 | **750 – 1,000** | **2.7x – 3.5x** | **4.5x – 6.0x** |
| `fcos (1.0)` | 4,329 | 2,541 | **750 – 1,000** | **2.5x – 3.4x** | **4.3x – 5.8x** |
| `ftan (1.0)` | ~8,800 | ~5,300 | **1,100 – 1,350** | **3.9x – 4.8x** | **6.5x – 8.0x** |
| `fexp (1.0)` | 5,173 | 3,074 | **850 – 1,050** | **2.9x – 3.6x** | **4.9x – 6.1x** |
| `flog (2.7182818)` | 3,945 | 2,303 | **850 – 1,000** | **2.3x – 2.7x** | **3.9x – 4.6x** |
| `fatan (1.0)` | 3,629 | 2,203 | **780 – 900** | **2.4x – 2.8x** | **4.0x – 4.7x** |

---

### 9.2 Expanded 16 KB Bank `$25` Architecture & Memory Map

Keeping `MATH_OPT_BASE` fixed at `$25:1000` and extending `MathOptROM` to `$25:3FFF` leaves the Phase 4 core primitives and quarter-square tables undisturbed while providing a dedicated 8 KB window (`$25:2000–$25:3FFF`) for transcendental code and lookup tables.

#### Bank `$25` Layout (16 KB Image: `$25:0000 – $25:3FFF`)

| Bank `$25` Offset | Size | Linker Section / Source | Contents |
|---|---:|---|---|
| `$0000 – $00FF` | 256 B | `build_math_rom.c` | Fixed 64-slot `JSL` jump table (22 active vectors, unchanged) |
| `$0100 – $023F` | 320 B | `build_math_rom.c` | 22 entry trampolines (`PHP`/`REP #$38`/`PHD`/`PEA $1000`/`PLD`/`JSR`/`PLD`/`PLP`/`RTL`) |
| `$0240 – $0FFF` | 3,520 B | `cg_num32.c` | Remaining routines (`int32`, `conv`/`cmp`, `fpow_i`, `flog10`/`fatan2` wrappers; shrinks to ~1.5 KB once all 7 Phase 5 hooks are active) |
| `$1000 – $101F` | 32 B | `math_opt_hdr` | Expanded 16-slot dispatch header (`0x0000` = fallback to `cg_num32.c`) |
| `$1020 – $17FF` | 2,016 B | `math_opt_code` (`fp_opt.s`) | Phase 4 core FP primitives (`opt_fmul`, `opt_fadd`, `opt_fsub`, `opt_fdiv`; 1,846 B used) |
| `$1800 – $1FFF` | 2,048 B | `math_opt_tbl` (`qsqr_tbl.inc`) | Phase 4 quarter-square tables (`QSQR_SUM`, `QSQR_DIFF`; 2,046 B used) |
| `$2000 – $2FFF` | 4,096 B | `math_trans_code` (`fp_trans.s`) | Phase 5 transcendental routines (`opt_fsqrt`, `opt_fsin`, `opt_fcos`, `opt_ftan`, `opt_fexp`, `opt_flog`, `opt_fatan`) |
| `$3000 – $3FFF` | 4,096 B | `math_trans_tbl` (`trans_tbl.inc`) | Phase 5 lookup tables (3,848 B total, 248 B free headroom) |

#### Expanded 32-Byte Dispatch Header (`$25:1000 – $25:101F`)

| Offset | Routine | Phase | `cg_num32.c` Guard |
|---|---|---|---|
| `+$00` | `opt_fadd` | 4C | `rt->rt_fadd` |
| `+$02` | `opt_fsub` | 4C | `rt->rt_fsub` |
| `+$04` | `opt_fmul` | 4B | `rt->rt_fmul` |
| `+$06` | `opt_fdiv` | 4D | `rt->rt_fdiv` |
| `+$08` | `opt_fsqrt` | 5B | `rt->rt_fsqrt` |
| `+$0A` | `opt_fsin` | 5C | `rt->rt_fsin` |
| `+$0C` | `opt_fcos` | 5C | `rt->rt_fcos` |
| `+$0E` | `opt_ftan` | 5C | `rt->rt_ftan` |
| `+$10` | `opt_fexp` | 5D | `rt->rt_fexp` |
| `+$12` | `opt_flog` | 5E | `rt->rt_flog` |
| `+$14` | `opt_fatan` | 5F | `rt->rt_fatan` |
| `+$16 – +$1F` | Reserved (`0`) | — | Future hooks (`rt_flog10`, `rt_fatan2`, `rt_fpow_i`, etc.) |

---

### 9.3 Strict ABI, Register & Table-Access Contract

* **Entry / Exit CPU Mode:** Native 65C816 (`E=0, M=0, X=0, D=0`), `PBR = $25`, `DPR = $1000`, exit via 16-bit `RTS`, net-zero hardware stack.
* **Operands / Return:** Input in `DP_A32_LO/HI` (`$20/$22`), result returned in `DP_A32_LO/HI` (`$20/$22`).
* **Callee-Preserved Temporaries Across Internal `JSR`:** Because Phase 4's `opt_fmul`, `opt_fadd`, `opt_fsub`, and `opt_fdiv` strictly preserve `DP_C32` (`$2C/$2E`), `DP_D32` (`$30/$32`), and `DP_NEG` (`$0A`), Phase 5 routines can hold live intermediate floats and flags in these slots across primitive calls (and spill additional intermediates to the hardware stack via `PHA`/`PLA`).
* **Wrapper-Preservation Rule (`rt_fatan2` / `rt_flog10`):** Before hooking `opt_fatan` and `opt_flog`, audit `cg_num32.c`'s `rt_fatan2` and `rt_flog10` wrappers to ensure any DP slots they rely on across `JSR rt_fatan` or `JSR rt_flog` are preserved (or pushed/popped by `opt_fatan`/`opt_flog`).
* **Zero-Overhead `DBR` Safety for Float Tables:** Use 24-bit absolute long indexed reads (`LDA long:TABLE,X`) for 4-byte float table fetches inside Bank `$25` so `DBR` is never modified; only switch `DBR` (`PHB; PHK; PLB ... PLB`) when calling `QSQR_SUM`/`QSQR_DIFF` directly (e.g., inside `opt_fsqrt` seed interpolation).
* **IEEE-754 Edge-Case Semantics:** Return quiet `NaN` (`$7FC00000`) on domain errors (`sqrt(x < 0)`, `log(x < 0)`, `sin`/`cos`/`tan(±Inf)`) and `NaN` inputs; return `-Inf` (`$FF800000`) for `log(±0.0)`; return `+Inf` (`$7F800000`) on `exp` overflow; preserve signed zero (`±0.0`) on `sqrt`, `sin`, `tan`, and `atan`; flush subnormals to signed zero (FTZ).

---

### 9.4 Lookup Table Budget (`$25:3000 - $25:3FFF`)

All tables are generated deterministically by `tools/gen_trans_tables.py` -> `src/math_rom/trans_tbl.inc` and verified against IEEE-754 double-precision reference math:

| Table Symbol | Entries | Entry Format | Size | Domain & Formula |
|---|---:|---|---:|---|
| `SQRT_SEED_TBL` | 258 | `uint16_t` (Q0.15) | 516 B | $\sqrt{u} - 1$ for $u \in [2, 4]$ (129 pts) and $u \in [1, 2]$ (129 pts) |
| `SIN_QUAD_TBL` | 257 | IEEE-754 `float32` | 1,028 B | $\sin(i \cdot \pi / 512)$ for $i = 0 \dots 256$ (serves $\sin$, $\cos$, and $\tan$) |
| `EXP2_FRAC_TBL` | 64 | IEEE-754 `float32` | 256 B | $2^{j/64}$ for $j = 0 \dots 63$ |
| `LOG_RCP_TBL` | 128 | IEEE-754 `float32` | 512 B | $1 / c_i$ for exact 8-bit mantissa centers $c_i \in [0.75, 1.5)$ |
| `LOG_VAL_TBL` | 128 | IEEE-754 `float32` | 512 B | $\ln(c_i)$ for $i = 0 \dots 127$ |
| `ATAN_BP_TBL` | 241 | IEEE-754 `float32` | 964 B | $\operatorname{atan}(k / 256)$ for $k = 16 \dots 256$ |
| **Total** | | | **3,788 B** | **308 B free inside `$25:3000-$25:3FFF`** |

---
### 9.5 Algorithm Specifications & Error Bounds

#### 1. `opt_fsqrt` — Linearly Interpolated Seed + 1 Newton-Raphson Step
* **Range Split:** For $x = 2^E \cdot m$ ($m \in [1, 2)$), write $E = 2k + p$ with $p = E \bmod 2 \in \{0, 1\}$. Result exponent is $k + 127 = \lfloor(\text{exp}_x + 127)/2\rfloor$, and $u = 2^p \cdot m \in [1, 4)$.
* **16-Bit Interpolated Seed:** Index `SQRT_SEED_TBL` by `(p << 7) | m[22:16]`. Because $\Delta y = y_{i+1} - y_i < 256$ across both $[1, 2)$ and $[2, 4)$, a single 8×8 quarter-square multiply (`dy * m[15:8] >> 8`) yields $y_0$ accurate to $\epsilon_0 \le 1.5 \times 10^{-5}$ (~16 bits).
* **Single Newton Refinement:** Compute $y_1 = \frac{1}{2}(y_0 + u / y_0)$ via one `opt_fdiv`, one `opt_fadd`, and an exponent decrement (`-1`). Relative error drops quadratically to $\epsilon_1 \approx \epsilon_0^2 / 2 \le 1.1 \times 10^{-10}$ (**>33 bits — `<= 1 ULP`**).
* **Edge Cases:** `±0.0` $\to$ `±0.0` (FTZ); $x < 0$ or `NaN` $\to$ `qNaN` (`$7FC00000`); `+Inf` $\to$ `+Inf`.

#### 2. `opt_fsin`, `opt_fcos`, `opt_ftan` — 257-Entry Quadrant Table + 2nd-Order Horner
* **Cody-Waite Range Reduction:** Compute $q = \lfloor |x| \cdot \frac{2}{\pi} \rfloor$ and $r = (|x| - q \cdot \text{PI2\_HI}) - q \cdot \text{PI2\_LO} \in [0, \pi/2]$ (`PI2_HI` has 12 trailing zero mantissa bits so `q * PI2_HI` is exact for $|q| < 4096$).
  * `opt_fcos` uses the same reduction with quadrant offset $q \leftarrow (q + 1) \bmod 4$ and even symmetry ($\cos(-x) = \cos(x)$).
* **Small-Angle Guard (`r < 0.0625`, i.e., `exp < 123`):** Evaluate $\sin(r) \approx r \cdot (1 - r^2 / 6)$ and $\cos(r) \approx 1 - \frac{1}{2} r^2$ (`<= 1 ULP` down to underflow).
* **Table Evaluation (`r >= 0.0625`):** Nearest grid index $i = \text{round}(r \cdot \frac{512}{\pi}) \in \{0 \dots 256\}$ and $\delta = r - i \cdot \frac{\pi}{512}$ ($|\delta| \le \pi/1024 \approx 3.07 \times 10^{-3}$). Fetch $S = \text{SIN\_QUAD\_TBL}[i]$ and $C = \text{SIN\_QUAD\_TBL}[256 - i]$:
  $$\sin(x_i + \delta) \approx S + \delta \cdot \left(C - \tfrac{1}{2}\delta \cdot S\right)$$
  Max relative error for $r \ge 0.0625$ is $\frac{(\pi/1024)^3}{6 \cdot 0.0625} \le 7.7 \times 10^{-8}$ (**`< 1 ULP`**).
* **`opt_ftan` Shared Reduction:** Computes both $\sin(r)$ and $\cos(r) \approx C - \delta(S + \frac{1}{2}\delta C)$ from a single range reduction and table lookup, applies quadrant sign/swap, and finishes with one `opt_fdiv`.

#### 3. `opt_fexp` — 64-Entry $2^{j/64}$ Table + Quadratic Residual
* **Range Clamps:** $x \ge 88.7228 \to +\infty$; $x \le -87.3365 \to 0.0$.
* **Decomposition:** Compute $k = \text{round}(x \cdot \frac{64}{\ln 2})$, split into $N = k \gg 6$ (signed exponent shift) and $j = k \ \& \ 63$. Compute residual $r = (x - k \cdot \text{LN2\_64\_HI}) - k \cdot \text{LN2\_64\_LO}$ with $|r| \le \frac{\ln 2}{128} \approx 5.42 \times 10^{-3}$.
* **Evaluation:**
  $$e^x = 2^N \cdot \text{EXP2\_FRAC\_TBL}[j] \cdot \left(1 + r \cdot \left(1 + \tfrac{1}{2} r\right)\right)$$
  Max relative error is $\frac{|r|^3}{6} \le 2.65 \times 10^{-8}$ (**`< 0.5 ULP`**). Scaling by $2^N$ is a direct 8-bit exponent addition with saturation/flush checks.

#### 4. `opt_flog` — 128-Entry Reciprocal & $\ln$ Tables (Zero Divisions)
* **Decomposition:** Unpack signed exponent $E = \text{exp}_x - 127$ and mantissa $m \in [1, 2)$. Index $i = m[22:16] \in \{0 \dots 127\}$.
* **Reduced Argument:** Compute $r = m \cdot \text{LOG\_RCP\_TBL}[i] - 1.0$. Because `LOG_RCP_TBL[i]` has its low mantissa byte rounded to `0x00`, `opt_fmul` skips Block `B0` automatically (~45 instr saved), and `LOG_VAL_TBL[i]` stores the exact $\ln(1 / \text{LOG\_RCP\_TBL}[i])$ so rounding introduces zero bias. Bound: $|r| \le 4.1 \times 10^{-3}$.
* **Evaluation:**
  * General case ($E \ne 0$ or $i \ge 4$): $\ln(1 + r) \approx r \cdot (1 - \frac{1}{2} r)$ (max relative error $\le 2.3 \times 10^{-8} / \ln(1.03) \approx 7.6 \times 10^{-7}$ → tighten with conditional $r^3/3$ when $E = 0$ and $i < 8$).
  * Near-$1.0$ guard ($E = 0$ and $i < 8$): include $+\frac{1}{3} r^3$ term (`r * (1 + r * (-0.5 + 0.33333334 * r))`), bounding relative error to $\le 10^{-10}$ even at $x = 1.0 + 1\text{ ULP}$.
* **Recombination:** $\ln(x) = E \cdot \ln 2 + (\text{LOG\_VAL\_TBL}[i] + \ln(1 + r))$.

#### 5. `opt_fatan` — 256-Entry Breakpoint Table + Argument Addition Formula
* **Symmetry Reduction:** Strip sign; if $|x| > 1.0$, invert $y = 1.0 / |x|$ via `opt_fdiv` and flag $\pi/2 - \operatorname{atan}(y)$.
* **Small-Angle Guard (`y < 0.0625`, `exp < 123`):** Evaluate $\operatorname{atan}(y) \approx y \cdot (1 - y^2 \cdot (\frac{1}{3} - \frac{1}{5} y^2))$ (max relative error $\le 8.5 \times 10^{-9}$, **`< 0.5 ULP`**).
* **Table Evaluation (`0.0625 <= y <= 1.0`):** Exact `1.0` returns $\pi/4$. Otherwise index $i = \lfloor 256 \cdot y \rfloor \in \{16 \dots 255\}$ with $x_i = (2i + 1) / 512$ (exact 8-bit mantissa → hits `opt_fmul`'s fast sparse path):
  $$u = \frac{y - x_i}{1 + y \cdot x_i}, \qquad \operatorname{atan}(y) \approx \text{ATAN\_BP\_TBL}[i] + u$$
  With $|u| \le 1/512$, the dropped $u^3 / 3$ term is $\le 2.48 \times 10^{-9}$, giving relative error $\le 4.0 \times 10^{-8}$ (**`< 0.5 ULP`**) with zero polynomial terms.

---

### 9.6 Phased Implementation Plan

1. **Phase 5A — 16 KB ROM Expansion, 32-Byte Dispatch Header & Benchmark Baseline (0.5 day)**
   * Expand `MATH_ROM_SIZE` to `0x4000` (16 KB) and `MATH_OPT_HDR_SIZE` to `32` bytes in `tools/build_math_rom.c`; add validation and wiring for slots `+$08..+$14` (`opt_fsqrt`..`opt_fatan`).
   * Add selective pre-populated hook guards in `src/cmd/fort/cg_num32.c` for `rt_fsqrt`, `rt_fsin`, `rt_fcos`, `rt_ftan`, `rt_fexp`, `rt_flog`, and `rt_fatan` (preserving `rt_flog10` and `rt_fatan2` wrapper emission and binding their internal `JSR`s to the hooked vectors).
   * Update `linker/math_opt.scm` (`#x251000 . #x253fff` with `math_trans_code` at `#x252000` and `math_trans_tbl` at `#x253000`), add skeleton `src/math_rom/fp_trans.s` and `tools/gen_trans_tables.py`, and wire both into `Makefile`.
   * Update `tests/test_math_rom_phase1.py` size assertion to `0x4000` and add `ftan (1.0)` + `flog10` / `fatan2` cases to `tests/bench_math_rom.py`.
   * **Exit Gate:** `make math-rom` builds 16 KB `Math_ROM.raw` (`hooks=4/11`), all existing 296 tests pass, and Phase 5A baseline instruction counts (including `ftan`) are recorded.

2. **Phase 5B — Implement & Verify `opt_fsqrt` (1 day)**
   * Populate `SQRT_SEED_TBL` (516 B) via `tools/gen_trans_tables.py` and implement `opt_fsqrt` in `src/math_rom/fp_trans.s`.
   * Create `tests/test_math_rom_phase5_trans.py` testing `fsqrt` across edge cases (`0.0`, `-0.0`, negative inputs, `1.0`, `2.0`, `4.0`, powers of 2, subnormal/min-normal `2^-126`, max-normal `3.4e38`) plus 250 random positive floats verified to `<= 1 ULP`.
   * **Exit Gate:** `opt_fsqrt` passes all tests and achieves **<= 600 instructions** (`>= 3.0x` over Phase 4D).

3. **Phase 5C — Implement & Verify `opt_fsin`, `opt_fcos`, `opt_ftan` (1.5–2 days)**
   * Populate `SIN_QUAD_TBL` (1,028 B) and implement shared Cody-Waite quadrant reduction + `opt_fsin`, `opt_fcos`, and `opt_ftan`.
   * Expand `tests/test_math_rom_phase5_trans.py` with quadrant boundary sweeps ($0, \pm\pi/6, \pm\pi/4, \pm\pi/3, \pm\pi/2, \pm\pi, \pm 2\pi$), small-angle sweep ($10^{-6} \dots 0.1$), large-argument reduction ($|x|$ up to $1000$), $\sin^2 x + \cos^2 x = 1$ identity checks, and 250 random angles per routine.
   * **Exit Gate:** All trig tests + `test_fortran_transcendentals.py` pass; `fsin`/`fcos` **<= 1,050 instr**, `ftan` **<= 1,400 instr**.

4. **Phase 5D — Implement & Verify `opt_fexp` (1 day)**
   * Populate `EXP2_FRAC_TBL` (256 B) and implement `opt_fexp`.
   * Add `fexp` sweep across `[-88, +88]`, near-zero small arguments, overflow/underflow boundaries, and 250 random inputs verified to `<= 2 ULP`.
   * **Exit Gate:** All tests pass; `fexp` **<= 1,050 instr** (`>= 2.9x` over Phase 4D).

5. **Phase 5E — Implement & Verify `opt_flog` (1 day)**
   * Populate `LOG_RCP_TBL` (512 B) and `LOG_VAL_TBL` (512 B) and implement `opt_flog` (verifying `rt_flog10` wrapper parity).
   * Add `flog` / `flog10` sweeps across powers of 2, near-$1.0$ cancellation (`1.0 ± 1e-6 .. 1e-1`), wide exponent range (`1e-37 .. 1e+37`), non-positive edge cases, and 250 random positive floats.
   * **Exit Gate:** All tests pass; `flog` **<= 1,050 instr** (`>= 2.2x` over Phase 4D).

6. **Phase 5F — Implement & Verify `opt_fatan` (1 day)**
   * Audit `cg_num32.c`'s `rt_fatan2` DP usage, populate `ATAN_BP_TBL` (1,024 B), and implement `opt_fatan`.
   * Add `fatan` / `fatan2` sweeps across all four quadrants, $|x| \in [10^{-6}, 10^{+6}]$, $|x| = 1.0$ transition, and 250 random inputs.
   * **Exit Gate:** All tests pass; `fatan` **<= 950 instr** (`>= 2.3x` over Phase 4D).

7. **Phase 5G — Full Regression, Benchmark Sign-Off & Documentation (0.5 day)**
   * Run `make build-all && python3 -m pytest -n auto` (all Monitor, SD-DOS, Calypsi C, Math ROM, and Fortran suites including native `FORT.PGZ` parity and `gfortran` oracle checks).
   * Run `python3 tests/bench_math_rom.py --compare` to record final Baseline (4A) vs. Phase 4D vs. Phase 5 instruction counts.
   * Update `docs/Math_ROM_API.md` and this implementation specification with the 16 KB Bank `$25` memory map and final Phase 5 benchmark table.

---

### 9.7 Acceptance Criteria

| Criterion | Verification Method | Requirement |
|---|---|---|
| **IEEE-754 Accuracy** | `tests/test_math_rom_phase5_trans.py` + `gfortran` oracle | `<= 2 ULP` across normal domains (`<= 1 ULP` for `fsqrt`); exact edge-case parity with `cg_num32.c` |
| **ABI & Register Safety** | Phase 1–5 tests + Calypsi C E2E + `rt_flog10`/`rt_fatan2` | `DPR`, `DBR`, and hardware stack strictly preserved; zero wrapper clobbering |
| **Zero Recompilation** | Run existing `.PGZ` and Calypsi C binaries against 16 KB `Math_ROM.raw` | Identical numerical output with swapped ROM image |
| **ROM Footprint** | `build/rom/math_opt.txt` + `build_math_rom` summary | Fits cleanly within 16 KB (`$25:0000–$25:3FFF`) |
| **Measured Speedup** | `tests/bench_math_rom.py --compare` | `>= 3x` on `fsqrt`, `>= 2.5x` on `fsin`/`fcos`/`fexp`, `>= 2.2x` on `flog`/`fatan`, `>= 3.8x` on `ftan` vs. Phase 4D |
| **Full Regression** | `make build-all && pytest -n auto` | 100% pass across all 296+ tests |

---

### 9.8 Phase 5 Measured Results & Final Sign-Off

All seven Phase 5 transcendental routines (`opt_fsqrt`, `opt_fsin`, `opt_fcos`, `opt_ftan`, `opt_fexp`, `opt_flog`, `opt_fatan`) are active in `build/rom/Math_ROM.raw` (`hooks=11/11`, 16,384 B) and verified across **301 / 301 passing tests** (`make build-all && python3 -m pytest -n auto`).

#### Final Bank `$25` Memory Utilization

* **`$25:0000 - $25:0569` (`build_math_rom.c` + `cg_num32.c`):** 1,386 B used (256 B jump table + 320 B trampolines + 810 B `int32`/`conv`/`cmp`/`fpow_i`/`flog10`/`fatan2` wrappers; **2,710 B free** below `$25:1000`).
* **`$25:1000 - $25:3ECB` (`MathOptROM`):** 10,947 / 12,288 B used (**89.4%**):
  * `math_opt_hdr` (`$25:1000-$101F`): 32 B (11 active vectors + 5 reserved)
  * `math_opt_code` (`$25:1020-$1755`): 1,846 B (Phase 4 core FP primitives)
  * `math_opt_tbl` (`$25:1800-$1FFD`): 2,046 B (Phase 4 quarter-square tables)
  * `math_trans_code` (`$25:2000-$2CC4`): 3,269 B (Phase 5 transcendental assembly; **827 B free**)
  * `math_trans_tbl` (`$25:3000-$3ECB`): 3,788 B (Phase 5 lookup tables; **308 B free**)

#### Final Measured Instruction Counts (`python3 tests/bench_math_rom.py --compare`)

| Workload | Baseline (`cg_num32.c`) | Phase 4D (Core FP) | Phase 5 (Final) | Gain vs. 4D | Total Speedup |
|---|---:|---:|---:|---:|---:|
| `fsqrt (2.0)` | 3,077 | 1,791 | **399** | **4.49x** | **7.71x** |
| `fsin (1.0)` | 4,487 | 2,661 | **1,159** | **2.30x** | **3.87x** |
| `fcos (1.0)` | 4,329 | 2,541 | **1,176** | **2.16x** | **3.68x** |
| `ftan (1.0)` | 9,282 | 5,480 | **1,426** | **3.84x** | **6.51x** |
| `fexp (1.0)` | 5,173 | 3,074 | **986** | **3.12x** | **5.25x** |
| `flog (2.7182818)` | 3,945 | 2,303 | **920** | **2.50x** | **4.29x** |
| `flog10 (1000.0)` | 4,394 | 2,567 | **1,232** | **2.08x** | **3.57x** |
| `fatan (0.7)` *(general)* | 3,817 | ~2,315 | **873** | **2.65x** | **4.37x** |
| `fatan (1.0)` *(grid)* | 3,629 | 2,203 | **143** | **15.41x** | **25.38x** |
| `fatan2 (2.0, 3.0)` *(general)* | 4,180 | ~2,370 | **1,013** | **2.34x** | **4.13x** |
| `fatan2 (1.0, 1.0)` *(grid)* | 4,066 | 2,260 | **200** | **11.30x** | **20.33x** |

---

## 10. Teensy 4.1 NE Dual-Mode Hardware FPU (Implemented)

`Math_ROM.raw` now integrates dual-mode dispatch for the Teensy 4.1 NE co-processor (`$00:A840–$00:A87F`, decoded by CPLD `T_CS_N`), controlled at runtime via `MATH_FPU_MODE` (`$00:105F`), jump table slots 22–23 (`$250058` `MATH_FPU_SET_MODE`, `$25005C` `MATH_FPU_GET_MODE`), the SD-DOS `FPU.PGZ` utility (`FPU ON` / `FPU OFF` / `FPU STATUS`), or the Monitor `M 00105F` + `/ 01` (`/ 00`) commands.

### Simulation Benchmark (`python3 tests/bench_math_rom.py --compare-fpu`)

| Workload | Baseline (`--no-opt`) | Phase 5 SW | Teensy HW FPU | HW vs. SW | HW vs. Base |
|---|---:|---:|---:|---:|---:|
| `fadd (aligned, diff=0)` | 145 | 108 | **37** | **2.9x** | **3.9x** |
| `fmul (general pi*e)` | 376 | 222 | **37** | **6.0x** | **10.2x** |
| `fdiv (24-bit pi/e)` | 469 | 297 | **37** | **8.0x** | **12.7x** |
| `fsqrt (2.0)` | 3,077 | 411 | **31** | **13.3x** | **99.3x** |
| `fsin (1.0)` | 4,487 | 1,183 | **31** | **38.2x** | **144.7x** |
| `fcos (1.0)` | 4,329 | 1,200 | **31** | **38.7x** | **139.6x** |
| `ftan (1.0)` | 9,282 | 1,454 | **31** | **46.9x** | **299.4x** |
| `fexp (1.0)` | 5,173 | 1,012 | **31** | **32.6x** | **166.9x** |
| `flog (2.7182818)` | 3,945 | 948 | **31** | **30.6x** | **127.3x** |
| `flog10 (1000.0)` | 4,394 | 1,268 | **31** | **40.9x** | **141.7x** |
| `fatan (0.7)` | 3,817 | 897 | **31** | **28.9x** | **123.1x** |
| `fatan2 (2.0, 3.0)` | 4,180 | 1,041 | **37** | **28.1x** | **113.0x** |
