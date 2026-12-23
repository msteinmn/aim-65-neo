# AIM-65 NEO Shared Math ROM (`src/math_rom/`)

`src/math_rom/` contains the **hand-tuned 65C816 native assembly primitives, lookup tables, and Teensy 4.1 hardware FPU MMIO dispatch helpers** that power **`build/rom/Math_ROM.raw`** (16 KiB, mapped in Flash Bank `$25` at **`$25:0000–$25:3FFF`**).

`Math_ROM.raw` serves as the unified 32-bit signed integer (`int32_t`), IEEE-754 binary32 (`float` / `REAL*4`), and transcendental math backend across the entire AIM-65 NEO software stack—shared by **Monitor/SD-DOS** (`.PGZ` apps, Calypsi `libaim65neo.a`, FOR-NEO Fortran 77, Go-NEO VM, MicroPython `PYTHON.PGZ`) and **FUZIX 0.5** (`libm.a`, `/bin/fort`, `/bin/python`, `/bin/fpu`) with zero code duplication and zero recompilation when switching between 65C816 software execution and the optional **Teensy 4.1 NE (600 MHz ARM Cortex-M7) hardware FPU**.

---

## Source & Build Pipeline Inventory

| File | Location | Role |
|---|---|---|
| `fp_opt.s` | `src/math_rom/` | Hand-tuned 65C816 core IEEE-754 primitives (`opt_fadd`, `opt_fsub`, `opt_fmul`, `opt_fdiv`) and the 32-byte `math_opt_hdr` dispatch header at `$25:1000`. |
| `qsqr_tbl.inc` | `src/math_rom/` | Exact 8x8 quarter-square multiplication tables (`QSQR_SUM` at `$25:1800`, `QSQR_DIFF` at `$25:1C00`, 511 x 16-bit words each). |
| `fp_trans.s` | `src/math_rom/` | Table-driven 65C816 `opt_fsqrt` and transcendentals (`opt_fsin`, `opt_fcos`, `opt_ftan`, `opt_fexp`, `opt_flog`, `opt_fatan`) at `$25:2000`. |
| `trans_tbl.inc` | `src/math_rom/` | Auto-generated lookup tables at `$25:3000` (3,788 B total; generated deterministically by `tools/gen_trans_tables.py`). |
| `teensy_fpu.s` | `src/math_rom/` | Shared MMIO transport helpers (`$00:A840–$00:A850`) for dual-mode Teensy 4.1 hardware FPU execution (when assembled separately or merged into ROM trampolines). |
| `linker/math_opt.scm` | Repo root | Calypsi `ln65816` linker script pinning `MathOptROM` sections across `$25:1000–$25:3FFF` (`build/rom/math_opt.raw`). |
| `tools/build_math_rom.c` | Repo root | Host ROM builder merging `src/cmd/fort/cg_num32.c` baseline/wrappers (`int32`, `conv/cmp`, `fpow_i`, `flog10`, `fatan2`), `$25:0000` `JSL` jump table, `$25:0100` dual-mode trampolines, and `math_opt.raw` (`hooks=11/11`) into `build/rom/Math_ROM.raw` + `build/calypsi/math_syms.{h,inc}`. |

---

## Bank `$25` Memory Map (`$25:0000–$25:3FFF`, 16 KiB)

| Address Range | Size | Section / Producer | Contents |
|---|---:|---|---|
| `$25:0000–$25:00FF` | 256 B | `build_math_rom.c` | Fixed 64-slot 4-byte `JSL` jump table (slots `0..23` active; `24..63` safe `RTL`). |
| `$25:0100–$25:023F` | 320 B | `build_math_rom.c` | ABI trampolines (`PHP`/`REP #$38`/`PHD`/`PEA $1000`/`PLD`, `$00:105F` SW/HW FPU branch, `PLD`/`PLP`/`RTL`). |
| `$25:0240–$25:0FFF` | 3,520 B | `cg_num32.c` + MMIO | `int32` ops, `i32<->f32` conversions, `fcmp`, `fpow_i`, `flog10`/`fatan2` wrappers, and Teensy MMIO helpers (~2.5 KiB free headroom). |
| `$25:1000–$25:101F` | 32 B | `math_opt_hdr` | 16-entry 16-bit internal dispatch vector table (`11` active hooks + `5` reserved `0x0000` slots). |
| `$25:1020–$25:17FF` | 2,016 B | `math_opt_code` (`fp_opt.s`) | Core IEEE-754 primitives (`opt_fmul`, `opt_fadd`, `opt_fsub`, `opt_fdiv`; ~1,846 B used). |
| `$25:1800–$25:1FFF` | 2,048 B | `math_opt_tbl` (`qsqr_tbl.inc`) | `QSQR_SUM` (`$25:1800`) and `QSQR_DIFF` (`$25:1C00`) quarter-square tables (2,046 B used). |
| `$25:2000–$25:2FFF` | 4,096 B | `math_trans_code` (`fp_trans.s`) | `opt_fsqrt`, `opt_fsin`, `opt_fcos`, `opt_ftan`, `opt_fexp`, `opt_flog`, `opt_fatan` (~3,269 B used, ~827 B free). |
| `$25:3000–$25:3FFF` | 4,096 B | `math_trans_tbl` (`trans_tbl.inc`) | `SQRT_SEED_TBL`, `SIN_QUAD_TBL`, `EXP2_FRAC_TBL`, `LOG_RCP_TBL`, `LOG_VAL_TBL`, `ATAN_BP_TBL` (3,788 B used, 308 B free). |

---

## System Math Register Block & ABI Contract (`DPR = $1000`)

All public entry points are called via 24-bit `JSL $2500xx` in **65C816 Native Mode (`E = 0`)**. Entry trampolines preserve the caller's `P` (`M`/`X`/`D` widths) and `DPR`, internally switch to `REP #$38` (`M = 0, X = 0, D = 0`) with **`DPR = $1000`**, and restore `DPR` and `P` before `RTL`.

### Bank `$00` Direct Page Window (`$00:1000–$00:105F`)

| Address | DP Offset | Symbol (`math_syms.inc`) | Width | Role & Preservation Rules |
|---|---|---|---|---|
| `$00:1000–$1009` | `$00–$09` | `DP_T0`..`DP_PTR` | 10 B | Volatile 16-bit scratch (clobbered). |
| `$00:100A–$100B` | `$0A–$0B` | `DP_NEG` | 16-bit | **Preserved** across `opt_fadd`, `opt_fsub`, `opt_fmul`, `opt_fdiv`. |
| `$00:1020–$1023` | `$20–$23` | `MATH_REG_A_LO` / `HI` | 32-bit | **Operand A** (in) and **Primary 32-bit Result** (out), little-endian. |
| `$00:1024–$1027` | `$24–$27` | `MATH_REG_B_LO` / `HI` | 32-bit | **Operand B** (in; clobbered internally). |
| `$00:1028–$102B` | `$28–$2B` | `MATH_REG_R_LO` / `HI` | 32-bit | **Secondary Result** (`DIVMOD` remainder; FUZIX `CMP` scratch). |
| `$00:102C–$1033` | `$2C–$33` | `DP_C32` / `DP_D32` | 2x32-bit | **Preserved** by core FP primitives (`fadd`/`fsub`/`fmul`/`fdiv`); used by `fsqrt`, `fpow_i`, transcendentals, and I/O formatters. |
| `$00:1034–$105E` | `$34–$5E` | `DP_FSGN`..scratch | 43 B | Internal IEEE-754 unpack/mantissa/polynomial workspace (clobbered). |
| `$00:105F` | `$5F` | `MATH_FPU_MODE` | 8-bit | **Global runtime FPU switch:** `$00` = 65C816 SW, `$01` = Teensy 4.1 HW FPU. |

> **Critical Maintainer Invariants (Intra-Bank `.s` Edits):**
> 1. **CPU state on internal `JSR`/`RTS`:** `E = 0, M = 0, X = 0, D = 0`, `PBR = $25`, `DPR = $1000`, net-zero stack balance.
> 2. **Preserve `DBR`:** FOR-NEO runs with `DBR = $02`, Calypsi SD-DOS runs with `DBR = $01`, and FUZIX userland runs with `DBR = u_page`. Any routine switching `DBR = $25` (`PHB ; PHK ; PLB`) for 16-bit indexed table lookups (`QSQR_*`) **must** restore `PLB` on every exit path. Prefer 24-bit `LDA long:TABLE,X` for 4-byte float tables so `DBR` stays untouched.
> 3. **Preserve `DP_NEG`, `DP_C32`, `DP_D32` in core FP ops:** Higher-level wrappers (`rt_fpow_i`, `rt_flog10`, `rt_fatan2`, and FOR-NEO numeric formatters) keep live values in `$0A` and `$2C–$33` across `JSR opt_fmul` / `opt_fadd` / `opt_fdiv`.
> 4. **Interrupt & FUZIX Preemption Safety:**
>    * On **SD-DOS**, any asynchronous ISR firing while a Math ROM call is in flight (`DPR = $1000`) must either avoid Direct Page writes (pure assembly like MicroPython's `via_irq_isr.s`) or save/restore `DPR`.
>    * On **FUZIX 0.5**, `fuzix/platform-neo/tricks.s` saves and restores `$00:1000–$00:105E` per process on every context switch (leaving `$00:105F` global), and Teensy HW FPU MMIO transactions execute atomically so concurrent preempted processes cannot interleave writes to `$00:A840–$00:A84C`.

---

## Fixed Jump Table (`$25:0000–$25:005C`)

Auto-exported to `build/calypsi/math_syms.inc` (assembly) and `build/calypsi/math_syms.h` (C):

| Slot | Vector | Symbol | Inputs | Output | Implementation |
|---:|---|---|---|---|---|
| 0 | `$250000` | `MATH_I32_NEG` | `A32` | `A32 = -A32` | `cg_num32.c` (kept in SW even in HW mode) |
| 1 | `$250004` | `MATH_I32_MUL` | `A32, B32` | `A32 = A32 * B32` | `cg_num32.c` / Teensy op `1` |
| 2 | `$250008` | `MATH_I32_DIVMOD` | `A32, B32` | `A32 = A/B`, `R32 = A%B` (trunc toward 0; `/0 -> 0,0`) | `cg_num32.c` / Teensy op `2` |
| 3 | `$25000C` | `MATH_I32_POW` | `A32, B32` | `A32 = A32 ** B32` (`B<0 -> 0`) | `cg_num32.c` / Teensy op `3` |
| 4 | `$250010` | `MATH_I32_CMP` | `A32, B32` | `Acc = $FFFF` (`-1`), `$0000` (`0`), `$0001` (`+1`) | `cg_num32.c` (kept in SW) |
| 5 | `$250014` | `MATH_I32_TO_F32` | `A32` (`i32`) | `A32` (`f32`) | `cg_num32.c` / Teensy op `5` |
| 6 | `$250018` | `MATH_F32_TO_I32` | `A32` (`f32`) | `A32` (`i32`, trunc toward 0) | `cg_num32.c` / Teensy op `6` |
| 7 | `$25001C` | `MATH_F32_ADD` | `A32, B32` | `A32 = A + B` | `fp_opt.s` (`opt_fadd`) / Teensy op `7` |
| 8 | `$250020` | `MATH_F32_SUB` | `A32, B32` | `A32 = A - B` | `fp_opt.s` (`opt_fsub`) / Teensy op `8` |
| 9 | `$250024` | `MATH_F32_MUL` | `A32, B32` | `A32 = A * B` | `fp_opt.s` (`opt_fmul`) / Teensy op `9` |
| 10 | `$250028` | `MATH_F32_DIV` | `A32, B32` | `A32 = A / B` | `fp_opt.s` (`opt_fdiv`) / Teensy op `10` |
| 11 | `$25002C` | `MATH_F32_CMP` | `A32, B32` | `Acc = $FFFF / $0000 / $0001` (`-0.0 == +0.0`) | `cg_num32.c` / Teensy op `11` |
| 12 | `$250030` | `MATH_F32_SQRT` | `A32` | `A32 = sqrt(A)` | `fp_trans.s` (`opt_fsqrt`) / Teensy op `12` |
| 13 | `$250034` | `MATH_F32_POW_I` | `A32` (`f32`), `B32` (`i32`) | `A32 = A ** B` | `cg_num32.c` (`rt_fpow_i`) / Teensy op `13` |
| 14 | `$250038` | `MATH_F32_SIN` | `A32` (rad) | `A32 = sin(A)` | `fp_trans.s` (`opt_fsin`) / Teensy op `14` |
| 15 | `$25003C` | `MATH_F32_COS` | `A32` (rad) | `A32 = cos(A)` | `fp_trans.s` (`opt_fcos`) / Teensy op `15` |
| 16 | `$250040` | `MATH_F32_TAN` | `A32` (rad) | `A32 = tan(A)` | `fp_trans.s` (`opt_ftan`) / Teensy op `16` |
| 17 | `$250044` | `MATH_F32_EXP` | `A32` | `A32 = exp(A)` | `fp_trans.s` (`opt_fexp`) / Teensy op `17` |
| 18 | `$250048` | `MATH_F32_LOG` | `A32` | `A32 = ln(A)` | `fp_trans.s` (`opt_flog`) / Teensy op `18` |
| 19 | `$25004C` | `MATH_F32_LOG10` | `A32` | `A32 = log10(A)` | Wrapper (`opt_flog * log10(e)`) / Teensy op `19` |
| 20 | `$250050` | `MATH_F32_ATAN` | `A32` | `A32 = atan(A)` | `fp_trans.s` (`opt_fatan`) / Teensy op `20` |
| 21 | `$250054` | `MATH_F32_ATAN2` | `A32` (`y`), `B32` (`x`) | `A32 = atan2(y, x)` | Wrapper (`opt_fdiv` + `opt_fatan`) / Teensy op `21` |
| 22 | `$250058` | `MATH_FPU_SET_MODE` | `Acc` (`0`=SW, `1`=HW) | `Acc` = active mode (`0` or `1`) | Probes `$00:A84E == $54`; falls back to `0` if absent |
| 23 | `$25005C` | `MATH_FPU_GET_MODE` | — | `Acc` = active mode (`0` or `1`) | Zero-extends `$00:105F` |

---

## IEEE-754 Compliance & Documented Deviations

Both the 65C816 assembly routines and the Teensy 4.1 hardware FPU (`FPSCR.FZ = 1`) implement matching IEEE-754 binary32 special-value semantics so programs produce consistent results across SW and HW modes:

* **Special Values & Domain Guards (Implemented):**
  * Canonical quiet NaN: **`$7FC00000`** (`qNaN`).
  * `NaN` and `±Inf` propagate across `+`, `-`, `*`, `/`; indeterminate forms (`0/0`, `Inf - Inf`, `0 * Inf`, `Inf / Inf`) return `qNaN`.
  * Finite `x / ±0.0` (`x != 0`) returns signed `±Inf` (`$7F800000` / `$FF800000`).
  * Signed zero (`±0.0`) is preserved across `+` (`-0.0 + -0.0 = -0.0`), `-`, `*`, `/`, `sqrt`, `sin`, `tan`, and `atan`; `MATH_F32_CMP` treats `-0.0 == +0.0`.
  * Domain errors: `sqrt(x < 0)`, `log(x < 0)`, `log10(x < 0)`, and `sin`/`cos`/`tan(±Inf)` return `qNaN`; `log(±0.0)` and `log10(±0.0)` return `-Inf`; `exp(x > 88.72)` saturates to `+Inf` and `exp(x < -88)` flushes to `+0.0`.
* **Documented Deviations from Strict IEEE-754:**
  1. **Flush-To-Zero (FTZ) on subnormals:** Denormal inputs (`exp == 0, mant != 0`) and underflowing results flush to signed zero (`±0.0`) rather than gradual underflow.
  2. **Round-to-nearest without sticky bit (SW mode):** 65C816 assembly rounds on the guard/round bit without accumulating a full sticky bit (not strict ties-to-even). Verified error bounds across 2,500+ random & edge-case vectors: **`<= 1 ULP`** for `fadd`, `fsub`, `fmul`, `fdiv`, and `fsqrt`; **`<= 2 ULP`** for `fsin`, `fcos`, `ftan`, `fexp`, `flog`, `flog10`, `fatan`, and `fatan2`.

---

## 65C816 Assembly Optimization Overview

* **`opt_fmul` (`fp_opt.s`):** Unpacks exponents via `XBA` shifts and computes the 24x24-bit mantissa product using 8x8 quarter-square table lookups ($a \cdot b = \lfloor(a+b)^2/4\rfloor - \lfloor(a-b)^2/4\rfloor$) from `QSQR_SUM`/`QSQR_DIFF`, automatically skipping zero limbs on sparse constants (`0.5`, `10.0`, powers of two).
* **`opt_fadd` / `opt_fsub` (`fp_opt.s`):** Uses byte-granular 16-bit and 8-bit shifts plus an unrolled 0–7 bit shift ladder for both mantissa alignment (`diff >= 25` early exit) and opposite-sign cancellation normalization.
* **`opt_fdiv` (`fp_opt.s`):** Includes an exponent-only power-of-two divisor fast path (`53` instructions), a streamlined 8-bit divisor loop (`3.0`, `7.0`, `10.0`) with exact-remainder early exit, and an unrolled 24-bit restoring division.
* **Table-Driven Transcendentals (`fp_trans.s` + `trans_tbl.inc`):**
  * `opt_fsqrt`: 258-word `Q0.15` seed table + 8x8 `QSQR` linear interpolation (~15.5-bit seed) + 1 Newton-Raphson iteration (`399` instr, **7.7x** over baseline).
  * `opt_fsin` / `opt_fcos` / `opt_ftan`: Single-pass 24x32 `QSQR` reduction by $4/\pi$ (Cody-Waite pre-reduction for $|x| \ge 256$) + shared 257-entry float32 quadrant table (`SIN_QUAD_TBL`) + 2nd-order Horner / $(S + \delta C)/(C - \delta S)$ rational evaluation (**3.7x–6.5x** speedup).
  * `opt_fexp`: 24x32 `QSQR` reduction by $64/\ln 2$ + 64-entry $2^{j/64}$ table (`EXP2_FRAC_TBL`) + quadratic residual (**5.25x** speedup).
  * `opt_flog`: Centers mantissa in $[0.75, 1.5)$ with Sterbenz-exact $d = m' - c_i$ and zero-low-byte reciprocals (`LOG_RCP_TBL` + `LOG_VAL_TBL`, zero divisions, **4.3x** speedup).
  * `opt_fatan`: 241-entry breakpoint table (`ATAN_BP_TBL`) + Sterbenz-exact addition identity $u = (y - x_k)/(1 + y x_k)$ (**4.4x** general / **25.4x** on grid values like `1.0`).

---

## Optional Teensy 4.1 Hardware FPU Backend (`$00:A840–$00:A87F`)

When `MATH_FPU_MODE` (`$00:105F`) is `$01`, Bank `$25` trampolines offload operations to the memory-mapped Teensy 4.1 NE co-processor (CPLD `T_CS_N`, Bank `$00`-only I/O window `$00:A840–$00:A87F`):

| Address | Register | Width | Access | Description |
|---|---|---|---|---|
| `$00:A840–$A843` | `FPU_A_LO` / `HI` | 32-bit | R/W | Operand A (in) / Primary Result (out) |
| `$00:A844–$A847` | `FPU_B_LO` / `HI` | 32-bit | R/W | Operand B (in) |
| `$00:A848–$A84B` | `FPU_R_LO` / `HI` | 32-bit | R | Secondary Result (`DIVMOD` remainder or signed 16-bit `CMP` `-1/0/+1`) |
| `$00:A84C` | `FPU_CMD` | 8-bit | W | Write slot opcode `0..21` to execute (`$FF` = soft reset) |
| `$00:A84D` | `FPU_STAT` | 8-bit | R | Bit 7 = `BUSY` (polled via `LDA` + `BMI`), Bit 1 = `FTZ_ACTIVE`, Bit 0 = `ERR` |
| `$00:A84E` | `FPU_MAGIC` | 8-bit | R | Presence signature: **`$54`** (`'T'`); unpopulated bus reads `$FF` |
| `$00:A84F` | `FPU_VER` | 8-bit | R | Protocol version (`$10` = v1.0) |
| `$00:A850` | `FPU_CTRL` | 8-bit | R/W | Bit 0 = `FTZ_EN` (default `1`), Bit 1 = `CLEAR_ERR` |

### Measured Instruction Counts (`tests/bench_math_rom.py --compare-fpu`)

| Operation | Baseline (`--no-opt`) | Phase 5 Assembly SW | Teensy 4.1 HW FPU | HW vs. SW |
|---|---:|---:|---:|---:|
| `fadd` (aligned) | 145 | 108 | **37** | **2.9x** |
| `fmul` ($\pi \cdot e$) | 376 | 222 | **37** | **6.0x** |
| `fdiv` ($\pi / e$) | 469 | 297 | **37** | **8.0x** |
| `fsqrt` ($2.0$) | 3,077 | 411 | **31** | **13.3x** |
| `fsin` ($1.0$) | 4,487 | 1,183 | **31** | **38.2x** |
| `ftan` ($1.0$) | 9,282 | 1,454 | **31** | **46.9x** |
| `fexp` ($1.0$) | 5,173 | 1,012 | **31** | **32.6x** |
| `flog` ($e$) | 3,945 | 948 | **31** | **30.6x** |
| `fatan` ($0.7$) | 3,817 | 897 | **31** | **28.9x** |

---

## Building, Benchmarking & Verification

Run all commands from the **AIM-65-NEO repository root**:

```bash
# 1. Regenerate lookup tables (if tools/gen_trans_tables.py changed), assemble math_opt.raw,
#    and link build/rom/Math_ROM.raw + build/calypsi/math_syms.{h,inc}
make math-rom

# 2. Optional: build a pure cg_num32.c baseline ROM (hooks=0/11) for A/B bisection
./build/build_math_rom --no-opt /tmp/Math_ROM_base.raw /tmp/math_syms.inc /tmp/math_syms.h

# 3. Run Math ROM + Teensy HW FPU + FUZIX preemption accuracy & ABI stress suites
.venv/bin/pytest -p no:sugar -v \
  tests/test_math_rom_phase1.py \
  tests/test_math_rom_phase2.py \
  tests/test_math_rom_phase3.py \
  tests/test_math_rom_phase4_fp.py \
  tests/test_math_rom_phase5_trans.py \
  tests/test_teensy_fpu_device.py \
  tests/test_fuzix_math_rom.py

# 4. Run deterministic 65C816 instruction-count benchmarks (Baseline vs. Asm SW vs. Teensy HW FPU)
.venv/bin/python3 tests/bench_math_rom.py --compare
.venv/bin/python3 tests/bench_math_rom.py --compare-fpu
```