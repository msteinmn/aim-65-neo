# AIM-65 NEO Shared Math ROM (`Math_ROM.raw`) — Developer Guide & API Specification

## 1. Overview

`Math_ROM.raw` is a shared, Flash-resident 16 KB 32-bit integer, IEEE-754 single-precision (`float` / `REAL*4`), and table-driven transcendental math library for the AIM-65 NEO 65C816 platform. It provides a single, tested numerical backend shared by:

* **65C816 Assembly** (including custom VMs such as the Go bytecode VM)
* **Calypsi C** applications linked against `libaim65neo.a`
* **FOR-NEO Fortran 77** compiled `.PGZ` executables
* **MicroPython** (`PYTHON.PGZ`, via `<math.h>` overrides in `Python/port/mphalport.c` and `_Float32Add`/`Sub`/`Mul`/`Div` shims in `Python/port/float32_mathrom.s`)

Because all callers invoke routines through a fixed **24-bit `JSL` jump table** at Bank `$25:0000`, the underlying 65C816 implementation can be upgraded in place (such as the Phase 4-5 pure-assembly FP primitives and table-driven transcendentals, or a future **Teensy 4.1 NE hardware FPU co-processor**) with zero recompilation of user binaries.

### Flash & RAM Memory Map (16 KB Bank `$25` Image)

| Region | Address Range | Size | Purpose |
|---|---|---|---|
| **Jump Table** | `$25:0000 - $25:00FF` | 256 B | 64 fixed 4-byte `JSL` entry slots (slots 0-23 active; 24-63 safe `RTL`) |
| **ABI Trampolines** | `$25:0100 - $25:023F` | 320 B | `PHP` / `REP #$38` / `PHD` / `PEA $1000` / `PLD` / `JSR` / `PLD` / `PLP` / `RTL` |
| **Baseline & Wrappers** | `$25:0240 - $25:0FFF` | 3,520 B | `cg_num32.c`-emitted routines (`int32`, `conv/cmp`, `fpow_i`, `flog10`/`fatan2` wrappers; 810 B code / 1,386 B image prefix, 2,710 B free to `$25:0FFF`) |
| **Opt Dispatch Header** | `$25:1000 - $25:101F` | 32 B | `math_opt_hdr`: 16-slot dispatch header (11 active vectors + 5 reserved `0` slots) |
| **Core FP Primitives** | `$25:1020 - $25:1755` | 1,846 B | `math_opt_code` (`fp_opt.s`): hand-tuned `opt_fmul`, `opt_fadd`, `opt_fsub`, `opt_fdiv` (170 B free to `$25:17FF`) |
| **Quarter-Square Tables** | `$25:1800 - $25:1FFD` | 2,046 B | `math_opt_tbl` (`qsqr_tbl.inc`): `QSQR_SUM` (`$25:1800`) & `QSQR_DIFF` (`$25:1C00`), 511 words each |
| **Transcendental Code** | `$25:2000 - $25:2CC4` | 3,269 B | `math_trans_code` (`fp_trans.s`): `opt_fsqrt`, `opt_fsin`, `opt_fcos`, `opt_ftan`, `opt_fexp`, `opt_flog`, `opt_fatan` (827 B free to `$25:2FFF`) |
| **Transcendental Tables** | `$25:3000 - $25:3ECB` | 3,788 B | `math_trans_tbl` (`trans_tbl.inc`): `SQRT_SEED_TBL`, `SIN_QUAD_TBL`, `EXP2_FRAC_TBL`, `LOG_RCP/VAL_TBL`, `ATAN_BP_TBL` (308 B free to `$25:3FFF`) |
| **Math Direct Page** | `$00:1000 - $00:105F` | 96 B | Dedicated Bank `$00` RAM scratch & operand register block (collision-free with Monitor `$0000-$01FF` and Calypsi `$0200-$0FFF`) |

## 2. ABI Contract & System Math Register Block

All `Math_ROM.raw` routines use a standardized **System Math Register Block** in Bank `$00` RAM (`$00:1020 – $00:1033`), accessed internally with `DPR = $1000`.

### Operand & Result Registers

| Symbol (`math_syms.inc`) | 24-bit Address | Size | Role |
| ----- | ----- | ----- | ----- |
| `MATH_REG_A_LO` | `$00:1020` | 16-bit | Operand A (bits 0–15) & primary 32-bit result (bits 0–15) |
| `MATH_REG_A_HI` | `$00:1022` | 16-bit | Operand A (bits 16–31) & primary 32-bit result (bits 16–31) |
| `MATH_REG_B_LO` | `$00:1024` | 16-bit | Operand B (bits 0–15) |
| `MATH_REG_B_HI` | `$00:1026` | 16-bit | Operand B (bits 16–31) |
| `MATH_REG_R_LO` | `$00:1028` | 16-bit | Secondary result: remainder (bits 0–15) for `MATH_I32_DIVMOD` |
| `MATH_REG_R_HI` | `$00:102A` | 16-bit | Secondary result: remainder (bits 16–31) for `MATH_I32_DIVMOD` |
| `MATH_REG_C_LO..D_HI` | `$00:102C – $00:1033` | 8 B | Internal scratch (preserved by `FADD`/`FSUB`/`FMUL`/`FDIV`; used by `SQRT` & transcendentals) |
| `MATH_FPU_MODE` | `$00:105F` | 8-bit | Active backend flag: `$00` = 65C816 SW (default), `$01` = Teensy 4.1 NE HW FPU |

* **Byte Order:** Little-endian (standard 65C816). A 32-bit `float` or `int32_t` stores its low 16-bit word at `*_LO` and its high 16-bit word (including sign and IEEE-754 exponent) at `*_HI`.
* **Scratch RAM:** `$00:1000 – $00:105F` is owned by `Math_ROM.raw` during any call. Do not store persistent caller state in this 96-byte window.

### CPU Register & Processor State Guarantees

| State | Behavior Across `JSL $25xxxx` |
| ----- | ----- |
| **CPU Mode** | Caller must be in **65C816 Native Mode** (`E = 0`). |
| **`P` (M, X, D flags)** | **Preserved** (`PHP` / `PLP`). Callers may invoke `JSL` with 8-bit or 16-bit `M`/`X`; the ROM internally switches to 16-bit binary mode (`REP #$38`) and restores `P` before `RTL`. |
| **`DPR` (Direct Page)** | **Preserved** (`PHD` / `PLD`). Safe for Calypsi C (`DPR = $0200`) and custom VMs. |
| **`DBR` (Data Bank)** | **Preserved** (`PHB` / `PLB` around Bank `$25` table reads). |
| **`A` (Accumulator)** | **Clobbered** on all calls, except `MATH_I32_CMP` and `MATH_F32_CMP`, which return a 16-bit signed comparison result (`$FFFF` = $-1$, `$0000` = $0$, `$0001` = $+1$) in `A`. |
| **`X`, `Y`** | **Clobbered.** Caller must save `X`/`Y` if needed across a `JSL`. |
| **Stack (`SP`)** | **Balanced.** Transcendentals (`SIN`, `COS`, `TAN`, `EXP`, `LOG`, `ATAN`, `ATAN2`) use up to ~32 bytes of hardware stack during execution. |

## 3. Jump Table Reference (`$25:0000`)

All 24 active vectors (slots 0–23) are permanent 24-bit `JSL` targets defined in `build/calypsi/math_syms.inc` (assembly) and `build/calypsi/math_syms.h` (C).

### 32-Bit Signed Integer (`int32_t`)

| Slot | Vector | Symbol | Inputs | Outputs | Notes |
| ----- | ----- | ----- | ----- | ----- | ----- |
| 0 | `$250000` | `MATH_I32_NEG` | `A` | `A = -A` | Two's complement negation |
| 1 | `$250004` | `MATH_I32_MUL` | `A`, `B` | `A = A * B` | Low 32 bits of signed/unsigned product |
| 2 | `$250008` | `MATH_I32_DIVMOD` | `A`, `B` | `A = A / B`, `R = A % B` | Truncates toward zero; if `B == 0`, returns `A = 0, R = 0` |
| 3 | `$25000C` | `MATH_I32_POW` | `A`, `B` | `A = A ** B` | Integer exponentiation ($A^B$); returns `0` if $B < 0$ |
| 4 | `$250010` | `MATH_I32_CMP` | `A`, `B` | `Acc = -1, 0, +1` | Signed 32-bit compare in 16-bit `A` (`$FFFF`, `$0000`, `$0001`) |

### IEEE-754 Single-Precision (`float`) Conversions & Core Arithmetic

| Slot | Vector | Symbol | Inputs | Outputs | Notes |
| ----- | ----- | ----- | ----- | ----- | ----- |
| 5 | `$250014` | `MATH_I32_TO_F32` | `A` (`int32`) | `A` (`float`) | Signed 32-bit integer to IEEE-754 `float` |
| 6 | `$250018` | `MATH_F32_TO_I32` | `A` (`float`) | `A` (`int32`) | Truncates toward zero |
| 7 | `$25001C` | `MATH_F32_ADD` | `A`, `B` | `A = A + B` | Hand-tuned 65C816 asm (`opt_fadd`); byte-granular align/normalize |
| 8 | `$250020` | `MATH_F32_SUB` | `A`, `B` | `A = A - B` | Hand-tuned 65C816 asm (`opt_fsub`); flips sign of `B` into `opt_fadd` |
| 9 | `$250024` | `MATH_F32_MUL` | `A`, `B` | `A = A * B` | Hand-tuned 65C816 asm (`opt_fmul`); 24$\times$24-bit quarter-square multiply |
| 10 | `$250028` | `MATH_F32_DIV` | `A`, `B` | `A = A / B` | Hand-tuned 65C816 asm (`opt_fdiv`); pow2, 8-bit, and unrolled 24-bit paths; `0/0 -> qNaN`, `x/0 -> ±Inf` |
| 11 | `$25002C` | `MATH_F32_CMP` | `A`, `B` | `Acc = -1, 0, +1` | Normalizes `-0.0` to `+0.0`; returns 16-bit result in `A` |

### Roots, Powers & Transcendentals (Radians)

| Slot | Vector | Symbol | Inputs | Outputs | Notes |
|---|---|---|---|---|---|
| 12 | `$250030` | `MATH_F32_SQRT` | `A` | `A = sqrt(A)` | Hand-tuned asm (`opt_fsqrt`): 258-word Q0.15 seed + 8x8 QSQR interp + 1 NR step; `±0.0 -> ±0.0`, `qNaN` for $A < 0$ or `NaN`, `+Inf -> +Inf` |
| 13 | `$250034` | `MATH_F32_POW_I` | `A` (`float`), `B` (`int32`) | `A = A ** B` | Binary exponentiation via `opt_fmul` / `opt_fdiv`; supports negative integer exponents |
| 14 | `$250038` | `MATH_F32_SIN` | `A` (rad) | `A = sin(A)` | Hand-tuned asm (`opt_fsin`): 24x32 QSQR reduction + 257-entry quadrant table + 2nd-order Horner; preserves `-0.0`; `±Inf`/`NaN` $\to$ `qNaN` |
| 15 | `$25003C` | `MATH_F32_COS` | `A` (rad) | `A = cos(A)` | Hand-tuned asm (`opt_fcos`): shared 24x32 QSQR reduction + `SIN_QUAD_TBL` quadrant shift; `±Inf`/`NaN` $\to$ `qNaN` |
| 16 | `$250040` | `MATH_F32_TAN` | `A` (rad) | `A = tan(A)` | Hand-tuned asm (`opt_ftan`): single-lookup $(S + \delta C) / (C - \delta S)$ rational evaluation; preserves `-0.0`; `±Inf`/`NaN` $\to$ `qNaN` |
| 17 | `$250044` | `MATH_F32_EXP` | `A` | `A = e^A` | Hand-tuned asm (`opt_fexp`): 64-entry $2^{j/64}$ table + sparse quadratic; $<-88 \to +0.0$, $>88.72 \to +\infty$, `NaN` $\to$ `qNaN` |
| 18 | `$250048` | `MATH_F32_LOG` | `A` | `A = ln(A)` | Hand-tuned asm (`opt_flog`): Sterbenz-exact $(m' - c_i)/c_i$ + 128-entry tables; `±0.0 -> -Inf`, `qNaN` for $A < 0$ or `NaN`, `+Inf -> +Inf` |
| 19 | `$25004C` | `MATH_F32_LOG10` | `A` | `A = log10(A)` | Wrapper calling `opt_flog` $\times \log_{10}(e)$ via `opt_fmul` |
| 20 | `$250050` | `MATH_F32_ATAN` | `A` | `A = atan(A)` | Hand-tuned asm (`opt_fatan`): 241-entry breakpoint table + $(y - x_k)/(1 + y x_k)$ in $[-\pi/2, +\pi/2]$; preserves `-0.0`; `NaN` $\to$ `qNaN` |
| 21 | `$250054` | `MATH_F32_ATAN2` | `A` (`y`), `B` (`x`) | `A = atan2(y, x)` | Four-quadrant wrapper calling `opt_fdiv` + `opt_fatan` in $[-\pi, +\pi]$ |

### IEEE-754 Compliance & Semantics

* **Signed Zero (`±0.0`):** Preserved across `opt_fmul`, `opt_fdiv`, `opt_fadd`/`opt_fsub` (`-0.0 + -0.0 = -0.0`), `opt_fsqrt`, `opt_fsin`, `opt_ftan`, and `opt_fatan`.
* **Domain, Overflow & `Inf`/`NaN` Semantics:** `NaN` and `±Inf` propagate across `+`, `-`, `*`, `/` (`0/0`, `Inf - Inf`, `0 * Inf`, `Inf / Inf` $\to$ `qNaN`); domain errors (`sqrt(x < 0)`, `log(x < 0)`, `sin`/`cos`/`tan(±Inf)`) return quiet `NaN` (`$7FC00000`); `log(±0.0)` returns `-Inf` (`$FF800000`); `exp` overflow returns `+Inf` (`$7F800000`).
* **Flush-To-Zero (FTZ):** Subnormal inputs (`exp == 0`, mantissa $\ne 0$) and underflowing results are flushed to signed zero rather than implementing gradual underflow.
* **Rounding:** Round-to-nearest (no sticky bit), bounded within $\le 1$ ULP for core ops & `fsqrt` and $\le 2$ ULP for transcendentals.

## 4. 65C816 Assembly Developer Guide

### Including the Auto-Generated Symbols

Run `make math-rom` to generate `build/calypsi/math_syms.inc`, then include it in your `as65816` source (passing `-Ibuild/calypsi`):

```asm
#include "math_syms.inc"
```

### Example 1: Binary Floating-Point Operation (`2.5f + 1.5f`)

```asm
              rep     #0x30             ; 16-bit A/X/Y
              ; Load A = 2.5f (IEEE-754: 0x40200000)
              lda     ##0x0000
              sta     long:MATH_REG_A_LO
              lda     ##0x4020
              sta     long:MATH_REG_A_HI

              ; Load B = 1.5f (IEEE-754: 0x3FC00000)
              lda     ##0x0000
              sta     long:MATH_REG_B_LO
              lda     ##0x3FC0
              sta     long:MATH_REG_B_HI

              jsl     long:MATH_F32_ADD ; Result 4.0f (0x40800000) in MATH_REG_A_LO/HI

              lda     long:MATH_REG_A_LO
              ldx     long:MATH_REG_A_HI
```

### Example 2: Comparing Two Floats (`A < B`)

```asm
              ; Assume MATH_REG_A and MATH_REG_B are already loaded
              jsl     long:MATH_F32_CMP ; A = -1 ($FFFF), 0 ($0000), or +1 ($0001)
              bmi     is_less_than      ; Branch if A < B
```

### Example 3: Fast-Path Go VM Bytecode Handler (`OP_F32_MUL`)

Because `Math_ROM.raw` preserves `DPR`, `DBR`, and `P`, a VM interpreter can invoke it directly from assembly without a C trampoline:

```asm
; Assumes Y points to top of VM operand stack in current Data Bank
op_f32_mul:
              lda     0,y               ; Pop RHS (B) low/high
              sta     long:MATH_REG_B_LO
              lda     2,y
              sta     long:MATH_REG_B_HI
              lda     4,y               ; Pop LHS (A) low/high
              sta     long:MATH_REG_A_LO
              lda     6,y
              sta     long:MATH_REG_A_HI
              phy                       ; Save VM stack pointer (Y is clobbered)
              jsl     long:MATH_F32_MUL
              ply
              iny
              iny
              iny
              iny                       ; Adjust stack pointer (popped 2, pushing 1)
              lda     long:MATH_REG_A_LO
              sta     0,y
              lda     long:MATH_REG_A_HI
              sta     2,y
              rts
```

## 5. Calypsi C Developer Guide

### Header & Library

Include `<aim65neo.h>` (which automatically pulls in `<aim65neo/math32.h>`) or include `<aim65neo/math32.h>` directly, and link with `build/calypsi/lib/libaim65neo.a`.

```c
#include <aim65neo.h>
/* or: #include <aim65neo/math32.h> */
```

### Complete C API Reference

```c
/* 32-bit signed integer math */
int32_t neo_i32_neg(int32_t a);
int32_t neo_i32_mul(int32_t a, int32_t b);
int32_t neo_i32_div(int32_t a, int32_t b);
int32_t neo_i32_mod(int32_t a, int32_t b);
int32_t neo_i32_pow(int32_t base, int32_t exp);
int     neo_i32_cmp(int32_t a, int32_t b);   /* returns -1, 0, or +1 */

/* IEEE-754 single-precision conversions & core arithmetic */
float   neo_i32_to_f32(int32_t a);
int32_t neo_f32_to_i32(float a);
float   neo_faddf(float a, float b);
float   neo_fsubf(float a, float b);
float   neo_fmulf(float a, float b);
float   neo_fdivf(float a, float b);
int     neo_fcmpf(float a, float b);         /* returns -1, 0, or +1 */

/* IEEE-754 single-precision roots, powers & transcendentals */
float   neo_sqrtf(float x);
float   neo_fpowif(float base, int32_t exp);
float   neo_sinf(float x);
float   neo_cosf(float x);
float   neo_tanf(float x);
float   neo_expf(float x);
float   neo_logf(float x);
float   neo_log10f(float x);
float   neo_atanf(float x);
float   neo_atan2f(float y, float x);

/* Runtime Teensy 4.1 NE Hardware FPU control */
uint8_t neo_fpu_available(void);           /* 1 if $00:A84E == $54 ('T'), else 0 */
uint8_t neo_fpu_set_mode(uint8_t mode);  /* 0=SW, 1=HW (falls back to 0 if absent) */
uint8_t neo_fpu_get_mode(void);          /* returns active mode (0 or 1) */
```

### Example Calypsi C Program

```c
#include <stdio.h>
#include <stdint.h>
#include <aim65neo.h>

int main(void) {
    float angle = 0.5f;
    float s = neo_sinf(angle);
    float c = neo_cosf(angle);
    float mag = neo_sqrtf(neo_faddf(neo_fmulf(s, s), neo_fmulf(c, c)));

    /* Convert scaled result to int32 for lightweight integer printing */
    int32_t mag_milli = neo_f32_to_i32(neo_fmulf(mag, 1000.0f));
    printf("sqrt(sin^2 + cos^2) * 1000 = %ld\n", (long)mag_milli);
    return 0;
}
```

### Compiling & Linking with Calypsi

```bash
# Ensure Math_ROM.raw and libaim65neo.a are up to date
make math-rom && make -C calypsi lib

# Compile and link a C application
cc65816 --core=65816 --code-model=large --data-model=large -O1 \
    -Icalypsi/include -o myapp.o myapp.c

ln65816 --hosted --cstartup=aim65neo --output-format=intel-hex \
    -o myapp.hex myapp.o build/calypsi/lib/libaim65neo.a calypsi/linker/aim65-neo.scm
```

## 6. Fortran (`FOR-NEO`) Integration

`FOR-NEO` targets `Math_ROM.raw` **by default**:

* All 22 32-bit integer, IEEE-754 float, and transcendental intrinsics emit 4-byte `JSL $25xxxx` calls, reducing trig-heavy `.PGZ` binaries by **$>3$ KB**.
* `FOR-NEO` sets `DPR = $1000` at startup so operands live directly in `$00:1020–$00:1033` with zero copying.
* To emit a self-contained `.PGZ` binary that does not require `Math_ROM.raw` in Flash, pass `--standalone`:

```bash
FORT --standalone MYPROG.FOR MYPROG.PGZ
```

## 7. Future Hardware Acceleration (Teensy 4.1 NE Co-Processor)

Because every assembly, C, and Fortran caller depends **only** on:

1. The fixed 24-bit `JSL` jump table at `$25:0000 – $25:0054`, and
2. The System Math Register Block at `$00:1020 – $00:102B`,

a future Teensy 4.1 NE FPU co-processor can be deployed by flashing an MMIO-backed `Math_ROM.raw` into Bank `$25`. All existing `.PGZ` executables, Calypsi C binaries, and Go VM images will automatically gain hardware-accelerated floating-point and transcendental math with **zero recompilation**.

## 8. Hybrid 65C816 Assembly Build Architecture

`Math_ROM.raw` uses a deterministic hybrid build pipeline managed by `Makefile` and `tools/build_math_rom.c`:

1. **Deterministic Table Generation (`tools/gen_trans_tables.py` -> `src/math_rom/trans_tbl.inc`):**
   Generates all Phase 5 transcendental lookup tables and exact IEEE-754 constants (3,788 B total at `$25:3000`).
2. **Hand-Tuned Assembly Overlay (`src/math_rom/fp_opt.s` + `src/math_rom/fp_trans.s`):**
   Assembled with `as65816` and linked with `ln65816` using `linker/math_opt.scm` pinned to `$25:1000 - $25:3FFF`, emitting `build/rom/math_opt.raw` (11,980 B, 89.4% of the 12 KB `MathOptROM` window).
3. **ROM Merge & Selective Hook Binding (`tools/build_math_rom.c`):**
   * Loads `math_opt.raw` into the 16 KB ROM image at offset `$1000` and reads all 11 active 16-bit entry points from the 32-byte dispatch header (`$25:1000 - $25:101F`: `opt_fadd`, `opt_fsub`, `opt_fmul`, `opt_fdiv`, `opt_fsqrt`, `opt_fsin`, `opt_fcos`, `opt_ftan`, `opt_fexp`, `opt_flog`, `opt_fatan`).
   * Pre-populates `rt.rt_*` (`hooks=11/11`) before running `cg_num32_emit_runtime()`, omitting the replaced C-emitted bodies (`cg_num32` shrinks from 3,908 B down to 1,386 B) while binding remaining wrappers (`rt_fpow_i`, `rt_flog10`, `rt_fatan2`) directly to the hand-tuned assembly routines via intra-bank 16-bit `JSR`.
   * Supports `--no-opt` to emit a pure `cg_num32.c` baseline ROM for deterministic A/B benchmarking and regression bisection (`python3 tests/bench_math_rom.py --compare`).

## 9. Phase 4 Optimization Summary & Benchmark Comparison

### What Was Accomplished

Phase 4 replaced the four hottest IEEE-754 single-precision primitives in Bank `$25` with hand-tuned native 65C816 assembly while maintaining 100% binary compatibility with the existing `$25:0000` jump table and `$00:1020–$00:1033` ABI (zero recompilation for Assembly, Calypsi C, or `FOR-NEO` binaries):

* **`opt_fmul` (`$25:0024`) — Quarter-Square 24$\times$24-Bit Multiply:**
  Replaced the 24-iteration bit-by-bit shift-and-add loop with exact 8$\times$8-bit quarter-square table lookups (`QSQR_SUM` at `$25:1800` and `QSQR_DIFF` at `$25:1C00`, implementing $a \cdot b = \lfloor (a+b)^2/4 \rfloor - \lfloor (a-b)^2/4 \rfloor$), fast `XBA` exponent unpack/pack, power-of-two fast path, and automatic zero-limb skipping for constants (`10.0`, `0.5`, etc.) while strictly preserving `DBR`.
* **`opt_fadd` & `opt_fsub` (`$25:001C`, `$25:0020`) — Byte-Granular Alignment & Normalization:**
  Replaced bit-by-bit mantissa shifting with contiguous 48-bit scratch alignment (`16`-bit and `8`-bit byte-granular shifts plus an unrolled 1–7 bit PBR jump ladder), fast `diff >= 25` and `±0.0` short-circuits, and byte-granular 16-bit/8-bit left normalization on opposite-sign cancellation.
* **`opt_fdiv` (`$25:0028`) — Multi-Tier Fast Paths & Unrolled Restoring Division:**
  Added an exponent-only power-of-two divisor fast path (`B_LO == 0`, `B_HI & $7F == 0`), a streamlined 8-bit divisor loop (`B_LO == 0` for `3.0`, `7.0`, `10.0`, etc.) with early exact-quotient exit, and an unrolled 24-bit restoring division keeping `Rem_HI` hot in `A` (`0.0 / 0.0 -> qNaN`, `x / 0.0 -> ±Inf`).
* **Transcendentals & `fsqrt` (Zero Code Changes):**
  `rt_fsqrt`, `rt_fpow_i`, `rt_fsin`, `rt_fcos`, `rt_ftan`, `rt_fexp`, `rt_flog`, `rt_flog10`, `rt_fatan`, and `rt_fatan2` automatically inherited a **1.65x – 1.72x** speedup solely by calling the optimized primitives.

### Verification & Footprint

* **Accuracy & ABI Stress Testing (`tests/test_math_rom_phase4_fp.py`):** Verified `<= 1 ULP` IEEE-754 accuracy across targeted edge cases (`±0.0`, `0/0`, `±x/0`, full `diff = 0..27` alignment sweeps, 1–24 bit cancellation, rounding carry-out across exponent boundaries, overflow to `±Inf`, underflow flush-to-zero) plus **1,000 deterministic random pairs** (250 each for `fmul`, `fadd`, `fsub`, `fdiv`) with per-call sentinel checks on `DPR`, `DBR`, `DP_NEG`, `DP_C32`, and `DP_D32`.
* **Full System Regression:** **296 / 296 tests passing** (`make build-all && pytest -n auto`), including Monitor, SD-DOS, Calypsi C E2E bindings, `FOR-NEO` `--standalone` and native `FORT.PGZ` parity, and `gfortran` oracle tests.
* **Bank `$25` Footprint:** 8,192 B total (`cg_num32` = 3,064 B; `math_opt_hdr` = 16 B; `math_opt_code` = 1,846 B; `math_opt_tbl` = 2,046 B; 186 B unallocated in `MathOptROM`, 456 B free below `$25:1000`).

### Final A/B Benchmark Results (`--no-opt` vs. `--opt`)

Measured via `python3 tests/bench_math_rom.py --compare` using exact 65C816 instruction counts (`AIM65TestHarness`, excluding call-stub overhead, including the full `$25:0100` `JSL`/trampoline ABI wrapper):

| Workload | Baseline (instr) | Optimized (instr) | Speedup |
| ----- | -----: | -----: | -----: |
| `fadd (aligned, diff=0)` | 145 | 100 | **1.45x** |
| `fadd (shifted, diff=10)` | 171 | 100 | **1.71x** |
| `fadd (cancel, diff=0)` | 264 | 138 | **1.91x** |
| `fsub (general)` | 155 | 110 | **1.41x** |
| `fmul (general pi*e)` | 376 | 214 | **1.76x** |
| `fmul (const *10.0)` | 309 | 140 | **2.21x** |
| `fdiv (24-bit pi/e)` | 469 | 289 | **1.62x** |
| `fdiv (8-bit 22/7)` | 460 | 218 | **2.11x** |
| `fdiv (pow2 /4.0)` | 478 | 53 | **9.02x** |
| `fsqrt (2.0)` | 3,077 | 1,791 | **1.72x** |
| `fsin (1.0)` | 4,487 | 2,661 | **1.69x** |
| `fcos (1.0)` | 4,329 | 2,541 | **1.70x** |
| `fexp (1.0)` | 5,173 | 3,074 | **1.68x** |
| `flog (2.7182818)` | 3,945 | 2,303 | **1.71x** |
| `fatan (1.0)` | 3,629 | 2,203 | **1.65x** |

## 10. Phase 5 Optimization Summary & Final Benchmark Comparison

### What Was Accomplished

Phase 5 expanded `Math_ROM.raw` from **8 KB to 16 KB (`$25:0000 - $25:3FFF`)** and replaced `rt_fsqrt` plus the six core transcendental routines (`rt_fsin`, `rt_fcos`, `rt_ftan`, `rt_fexp`, `rt_flog`, `rt_fatan`) with table-driven native 65C816 assembly (`src/math_rom/fp_trans.s` + `src/math_rom/trans_tbl.inc`), achieving **3.57x - 25.38x** end-to-end speedups with zero recompilation of existing binaries:

* **`opt_fsqrt` (`$25:0030`) — 7.71x Speedup (399 instr):**
  258-word `Q0.15` seed table (`SQRT_SEED_TBL`, 516 B covering $[2, 4)$ and $[1, 2)$) with an exact 8x8 quarter-square linear interpolation step (~15.5-bit seed) followed by a single Newton-Raphson refinement ($\le 1$ ULP across all normal floats).
* **`opt_fsin`, `opt_fcos`, `opt_ftan` (`$25:0038-$0040`) — 3.68x / 3.87x / 6.51x Speedups:**
  Single-pass 24x32 fixed-point `QSQR` multiply by $4/\pi$ extracts both the 16-bit quadrant/grid index and 32-bit signed fractional residual in one pass (with Cody-Waite mod-$2\pi$ pre-reduction for $|x| \ge 256$). A shared 257-entry float32 quadrant table (`SIN_QUAD_TBL`, 1,028 B) feeds unified 2nd-order Horner evaluation for `sin`/`cos` and the quadratic-canceling $(S + \delta C)/(C - \delta S)$ formula for `tan`.
* **`opt_fexp` (`$25:0044`) — 5.25x Speedup (986 instr):**
  24x32 fixed-point `QSQR` reduction by $1/\ln 2$ splits $k = 64N + j$ directly without float/int conversions, combining a 64-entry $2^{j/64}$ table (`EXP2_FRAC_TBL`, 256 B) with a sparse-constant quadratic polynomial and direct exponent scaling.
* **`opt_flog` & `rt_flog10` (`$25:0048`, `$25:004C`) — 4.29x / 3.57x Speedups:**
  Centers the mantissa into $[0.75, 1.5)$ and constructs exact 8-bit centers $c_i$ inline so $d = m' - c_i$ is **exact by Sterbenz's Lemma** (eliminating near-$1.0$ cancellation), followed by $r = d \cdot \text{LOG\_RCP\_TBL}[i]$ (`LOG_RCP_TBL` + `LOG_VAL_TBL`, 1,024 B total, zero divisions).
* **`opt_fatan` & `rt_fatan2` (`$25:0050`, `$25:0054`) — 4.37x General / 25.38x Grid Speedups:**
  241-entry breakpoint table (`ATAN_BP_TBL`, 964 B for $x_k = k/256$) using the addition identity $u = (y - x_k)/(1 + y x_k)$ where $y - x_k$ is Sterbenz-exact and $y \cdot x_k$ hits `opt_fmul`'s fastest 1-byte sparse path ($< 0.5$ ULP with zero polynomial terms).

### Verification & Final 16 KB Footprint

* **Accuracy & ABI Stress Suite (`tests/test_math_rom_phase5_trans.py`):** Verified `<= 1 ULP` (`fsqrt`) and `<= 2 ULP` (`fsin`, `fcos`, `ftan`, `fexp`, `flog`, `fatan`) across domain boundaries, near-$1.0$ cancellation, poles/overflow/underflow, identities ($\sin^2 x + \cos^2 x = 1$), and **1,500+ deterministic random inputs** with strict `DPR`/`DBR` preservation checks.
* **Full System Regression:** **301 / 301 tests passing** (`make build-all && python3 -m pytest -n auto`).
* **16 KB Bank `$25` Footprint:** `cg_num32` prefix = 1,386 B (2,710 B free below `$25:1000`); `MathOptROM` = 10,947 / 12,288 B used (**89.4%**: `hdr` = 32 B, `opt_code` = 1,846 B, `opt_tbl` = 2,046 B, `trans_code` = 3,269 B, `trans_tbl` = 3,788 B).

### Complete Phase 4 + Phase 5 A/B Benchmark Results (`--no-opt` vs. `--opt`)

Measured via `python3 tests/bench_math_rom.py --compare` (`hooks=0/11` pure `cg_num32.c` baseline vs. `hooks=11/11` full Phase 4 + Phase 5 assembly ROM):

| Workload | Baseline (instr) | Phase 4 (instr) | Phase 5 Final (instr) | Total Speedup |
|---|---:|---:|---:|---:|
| `fadd (aligned, diff=0)` | 145 | 100 | **100** | **1.45x** |
| `fadd (shifted, diff=10)` | 171 | 100 | **100** | **1.71x** |
| `fadd (cancel, diff=0)` | 264 | 138 | **138** | **1.91x** |
| `fsub (general)` | 155 | 110 | **110** | **1.41x** |
| `fmul (general pi*e)` | 376 | 214 | **214** | **1.76x** |
| `fmul (const *10.0)` | 309 | 140 | **140** | **2.21x** |
| `fdiv (24-bit pi/e)` | 469 | 289 | **289** | **1.62x** |
| `fdiv (8-bit 22/7)` | 460 | 218 | **218** | **2.11x** |
| `fdiv (pow2 /4.0)` | 478 | 53 | **53** | **9.02x** |
| `fsqrt (2.0)` | 3,077 | 1,791 | **399** | **7.71x** |
| `fsin (1.0)` | 4,487 | 2,661 | **1,159** | **3.87x** |
| `fcos (1.0)` | 4,329 | 2,541 | **1,176** | **3.68x** |
| `ftan (1.0)` | 9,282 | 5,480 | **1,426** | **6.51x** |
| `fexp (1.0)` | 5,173 | 3,074 | **986** | **5.25x** |
| `flog (2.7182818)` | 3,945 | 2,303 | **920** | **4.29x** |
| `flog10 (1000.0)` | 4,394 | 2,567 | **1,232** | **3.57x** |
| `fatan (0.7)` *(general)* | 3,817 | ~2,315 | **873** | **4.37x** |
| `fatan (1.0)` *(grid)* | 3,629 | 2,203 | **143** | **25.38x** |
| `fatan2 (2.0, 3.0)` *(general)* | 4,180 | ~2,370 | **1,013** | **4.13x** |
| `fatan2 (3.0, 4.0)` *(grid)* | 4,351 | ~2,390 | **226** | **19.25x** |
| `fatan2 (1.0, 1.0)` *(grid)* | 4,066 | 2,260 | **200** | **20.33x** |

## 11. Teensy 4.1 NE Hardware FPU Backend & Runtime Switching

`Math_ROM.raw` supports **dual-mode execution** in Bank `$25`: every trampoline (`$25:0100`) checks the 1-byte `MATH_FPU_MODE` flag at `$00:105F` (`$00` = 65C816 SW, `$01` = Teensy 4.1 NE HW FPU mapped at `$00:A840–$00:A87F`). Existing Fortran `.PGZ`, Go VM, MicroPython, and Calypsi C binaries switch backends with **zero recompilation**.

### FPU Control Jump Table Slots

| Slot | Vector | Symbol | Inputs | Outputs | Notes |
|---|---|---|---|---|---|
| 22 | `$250058` | `MATH_FPU_SET_MODE` | `A` (low byte: `0`=SW, `1`=HW) | `A` = active mode (`0` or `1`) | Probes `$00:A84E == $54`; falls back to `0` if Teensy absent |
| 23 | `$25005C` | `MATH_FPU_GET_MODE` | — | `A` = active mode (`0` or `1`) | Reads `$00:105F` |

### Switching Modes at Runtime (No Recompilation)

1. **SD-DOS `FPU` Command (`/BIN/FPU.PGZ`):**
   ```text
   SD> FPU           ; Display Teensy presence, firmware version, and active mode
   SD> FPU ON        ; Enable Teensy 4.1 HW FPU (falls back to SW if hardware absent)
   SD> FPU OFF       ; Switch back to 65C816 software math
   ```
2. **AIM-65 NEO Monitor (`M` and `/` Commands):**
   Inspect or toggle `$00:105F` directly from the Monitor prompt:
   ```text
   <M 00105F
   00105F 00 ...
   </ 01             ; Enable HW FPU (use / 00 to return to SW mode)
   ```
3. **Programmatically from Calypsi C or Assembly:**
   Call `neo_fpu_set_mode(1)` / `neo_fpu_set_mode(0)` (or `JSL $250058`).

### Simulation Benchmark Comparison (`--compare-fpu`)

Measured via `python3 tests/bench_math_rom.py --compare-fpu` (exact 65C816 instruction counts via `AIM65TestHarness`, excluding call-stub overhead, including the full `$25:0100` `JSL`/trampoline ABI wrapper):

| Workload | Baseline (`--no-opt`) | Phase 5 SW | Teensy HW FPU | HW vs. SW | HW vs. Base |
|---|---:|---:|---:|---:|---:|
| `fadd (aligned, diff=0)` | 145 | 108 | **37** | **2.9x** | **3.9x** |
| `fadd (shifted, diff=10)` | 171 | 108 | **37** | **2.9x** | **4.6x** |
| `fadd (cancel, diff=0)` | 264 | 146 | **37** | **3.9x** | **7.1x** |
| `fsub (general)` | 155 | 118 | **37** | **3.2x** | **4.2x** |
| `fmul (general pi*e)` | 376 | 222 | **37** | **6.0x** | **10.2x** |
| `fmul (const *10.0)` | 309 | 148 | **37** | **4.0x** | **8.4x** |
| `fdiv (24-bit pi/e)` | 469 | 297 | **37** | **8.0x** | **12.7x** |
| `fdiv (8-bit 22/7)` | 460 | 226 | **37** | **6.1x** | **12.4x** |
| `fdiv (pow2 /4.0)` | 478 | 61 | **37** | **1.6x** | **12.9x** |
| `fsqrt (2.0)` | 3,077 | 411 | **31** | **13.3x** | **99.3x** |
| `fsin (1.0)` | 4,487 | 1,183 | **31** | **38.2x** | **144.7x** |
| `fcos (1.0)` | 4,329 | 1,200 | **31** | **38.7x** | **139.6x** |
| `ftan (1.0)` | 9,282 | 1,454 | **31** | **46.9x** | **299.4x** |
| `fexp (1.0)` | 5,173 | 1,012 | **31** | **32.6x** | **166.9x** |
| `flog (2.7182818)` | 3,945 | 948 | **31** | **30.6x** | **127.3x** |
| `flog10 (1000.0)` | 4,394 | 1,268 | **31** | **40.9x** | **141.7x** |
| `fatan (0.7)` | 3,817 | 897 | **31** | **28.9x** | **123.1x** |
| `fatan (1.0)` | 3,629 | 151 | **31** | **4.9x** | **117.1x** |
| `fatan2 (2.0, 3.0)` | 4,180 | 1,041 | **37** | **28.1x** | **113.0x** |
| `fatan2 (3.0, 4.0)` | 4,351 | 238 | **37** | **6.4x** | **117.6x** |
| `fatan2 (1.0, 1.0)` | 4,066 | 212 | **37** | **5.7x** | **109.9x** |
