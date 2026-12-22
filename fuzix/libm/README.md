# FUZIX Math Library (`fuzix/libm/`)

`fuzix/libm/` provides **IEEE-754 single-precision `<math.h>`**, direct **Bank `$25` Math ROM / Teensy 4.1 HW FPU controls (`<neo_math.h>`)**, and **float32-safe `printf` formatting** for FUZIX userland on the AIM-65 NEO.

`fuzix/tools/build_libc.py` compiles this directory together with `cpu-65c816-calypsi/mathrom_api.s` and `cpu-65c816-calypsi/float32_mathrom_fuzix.s` into **`fuzix/build/libc/libm.a`**, and installs `math.h` and `neo_math.h` into `fuzix/build/libc/include/`.

---

## Source Inventory

| File | Lines | Purpose |
|---|---:|---|
| `neo_math.h` | 56 | Low-level AIM-65 NEO Math ROM & Teensy 4.1 HW FPU API (`neo_i32_*`, `neo_f*`, `neo_fpu_*`). |
| `math.h` | 111 | Standard C99 `<math.h>` constants (`M_E`..`M_SQRT1_2`), `INFINITY`/`NAN`/`HUGE_VAL*`, classification macros (`isnan`, `isinf`, `isfinite`, `signbit`), and `float` + `double` math declarations. |
| `mathrom_libm.c` | 358 | C99 `<math.h>` implementation built on Bank `$25` primitives (`sqrtf`, `cbrtf`, `hypotf`, `powf`, `ldexpf`, `frexpf`, `sinf`/`cosf`/`tanf`, `asinf`/`acosf`/`atanf`/`atan2f`, `expf`/`exp2f`/`expm1f`, `logf`/`log10f`/`log2f`/`log1pf`, `sinhf`/`coshf`/`tanhf`, `fabsf`, `copysignf`, `floorf`, `ceilf`, `truncf`, `roundf`, `fmodf`, `modff`, plus `double` wrappers). |
| `fnum_neo.c` | 245 | Float32-safe `_fnum()` formatter matching upstream `vfprintf.c` for Calypsi's 4-byte `double`. |

---

## Key Architecture Details

### 1. Shared Flash Bank `$25` + Teensy 4.1 HW FPU
* All core 32-bit integer (`neo_i32_*`), IEEE-754 arithmetic (`_Float32Add`/`Sub`/`Mul`/`Div`), and primary transcendentals (`SQRT`, `SIN`, `COS`, `TAN`, `EXP`, `LOG`, `LOG10`, `ATAN`, `ATAN2`) dispatch through the 22-vector jump table in Flash Bank `$25` (`$25:0000–$25:005C`).
* Derived C99 functions not in the ROM jump table (`asinf`, `acosf`, `sinhf`, `coshf`, `tanhf`, `powf`, `cbrtf`, `hypotf`, `expm1f`, `log1pf`, etc.) are implemented in `mathrom_libm.c` on top of those ROM primitives so they automatically gain HW FPU speedup too.
* Preemption safety is guaranteed by the kernel (`platform-neo/tricks.s` saves/restores `$00:1000–$00:105E` per process, and Teensy HW FPU trampolines run under `SEI`/`PLP`).

### 2. Runtime FPU Mode Switching (`<neo_math.h>`)
* `neo_math_rom_available()` — returns non-zero if Bank `$25` `Math_ROM.raw` is mapped.
* `neo_fpu_available()` — probes the Teensy 4.1 HW FPU at `$00:A840`.
* `neo_fpu_get_mode()` / `neo_fpu_set_mode(NEO_FPU_SW | NEO_FPU_HW)` — reads or updates `$00:105F` (`MATH_FPU_MODE`), with inline helpers `neo_fpu_enable()` and `neo_fpu_disable()`. Used by `/bin/fpu` (`userland/fpu.c`).

### 3. `sizeof(double) == 4` and `fnum_neo.c`
* Calypsi 65816 uses **32-bit IEEE-754 for both `float` and `double`**.
* Upstream FUZIX's default `_fnum()` assumes 64-bit `double` layout and breaks under Calypsi; `fnum_neo.c` replaces `_fnum()` with a float32-safe implementation and pairs with `weak_vfprintf.s`/`weak_vfscanf.s` so any binary linked with `libm.a` before `libc.a` gets working `%f`/`%e`/`%g` formatting and scanning without bloating integer-only utilities.

---

## Building & Testing

```bash
# Rebuild libc.a, libm.a, libreadline.a, and libsocket.a
make -C fuzix PYTHON=.venv/bin/python3 libc

# Run Bank $25 Math ROM preemption & Teensy 4.1 HW FPU tests in the simulator
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_math_rom.py
```
