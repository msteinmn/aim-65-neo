# Calypsi 65C816 CPU & ABI Glue (`fuzix/cpu-65c816-calypsi/`)

This directory provides the **WDC 65C816 low-level assembly and ABI bridge** for building both the FUZIX kernel and userland libraries with the **Calypsi 65816** toolchain (`cc65816`, `as65816`, `ln65816`).

Because AIM-65 NEO uses a **split memory model**, files in this directory serve two distinct build contexts:

* **Kernel objects** (`--code-model=compact --data-model=small -O1`): 16-bit Bank `$00` data pointers, 24-bit `JSL`/`RTL` Flash Bank `$27` XIP kernel code.
* **Userland library objects** (`--code-model=large --data-model=large -O1`): 24-bit pointers, linked into `build/libc/libc.a` and `build/libc/libm.a`.

---

## File Inventory

### Kernel-Side Files (compiled by `fuzix/Makefile`)

| File | Lines | Exported Symbols / Purpose |
|---|---:|---|
| `crt0.s` | 130 | `__program_root_section`, `__program_start`, `_b0_reset`, `_start`, `neo_hard_reset` — Bank `$00` hardware vector/reset trampolines and Flash Bank `$27` XIP startup sequence. |
| `lowlevel.s` | 404 | `__hard_di`, `__hard_ei`, `__hard_irqrestore`, `__cpu_di`, `__cpu_irqrestore`, kernel `udata` block, `BRK #$00` syscall entry, and IRQ/NMI stubs adapted to Calypsi's register/DP ABI. |
| `usermem.s` | 310 | `_uget`, `_ugetc`, `_ugetw`, `_uput`, `_uputc`, `_uputw`, `_uzero` — bank-aware user-space memory copies (`MVN`/long addressing; handles Bank `$00` user stack/DP `< $1000` vs. process bank `u_page` `>= $1000`). |
| `cpu.h` | 39 | Architecture macros (`uputp`/`ugetp`/`uputi`/`ugeti` mapped to `uputw`/`ugetw`, Calypsi calling-convention helpers). |
| `types.h` | 25 | Fixed-width kernel integer types (`uint8_t`..`uint32_t`, `int8_t`..`int32_t`, `irqflags_t`, `uarg_t`, `usize_t`). |
| `stdbool.h` | 6 | Minimal `bool` / `true` / `false` definitions for kernel compilation. |

### Userland Library Files (compiled by `fuzix/tools/build_libc.py`)

| File | Lines | Exported Symbols / Purpose |
|---|---:|---|
| `mathrom_api.s` | 233 | `neo_i32_*`, `neo_f*`, `neo_sqrtf`, `neo_sinf`..`neo_atan2f`, `neo_math_rom_available`, `neo_fpu_*` — Calypsi large-model C bindings for Flash Bank `$25` (`Math_ROM.raw`, `$25:0000–$25:005C`), packed into `libm.a`. |
| `float32_mathrom_fuzix.s` | 81 | `_Float32Add`, `_Float32Sub`, `_Float32Mul`, `_Float32Div` — overrides Calypsi's software float helpers so plain C `float` `+`, `-`, `*`, `/` execute in Bank `$25` (and Teensy HW FPU when enabled). |
| `weak_vfprintf.s` | 17 | Weak stdio `vfprintf`/`_vfnprintf` redirectors in `libc.a` that seamlessly link to float-enabled versions when `libm.a` is linked ahead of `libc.a`. |
| `weak_vfscanf.s` | 12 | Weak stdio `vfscanf` redirector in `libc.a`, overridden by `libm.a` when float `scanf` support is linked. |

---

## Calypsi 65816 ABI Reference (Important for Maintainers)

### Large-Model Userland C Calling Convention (`mathrom_api.s`, `float32_mathrom_fuzix.s`)
* **32-bit `arg1` (`int32_t` / `float`):** `A` = low 16 bits, `X` = high 16 bits.
* **32-bit `arg2`:** `dp:.tiny(_Dp + 0)` = low 16 bits, `dp:.tiny(_Dp + 2)` = high 16 bits.
* **32-bit return value:** `A` = low 16 bits, `X` = high 16 bits.
* **16-bit return value:** `A`.
* **System Math Register Block (`$00:1020–$00:102B`):** Written via 24-bit long stores (`sta long:0x001020`, etc.) before `jsl long:0x2500xx` so userland's Direct Page (`$0600`) is untouched.

### Bank-Aware User Memory (`usermem.s`)
* User addresses `< $1000` (process hardware stack and Direct Page `$0600`) reside in **Bank `$00`**, whereas addresses `>= $1000` reside in the process's assigned bank (`u_page`).
* `usermem.s` checks the address boundary automatically so kernel `uget`/`uput`/`uzero` work transparently on both stack-allocated buffers and heap/static buffers.

### Link Order for Float-Enabled Apps
* Always link `libm.a` **before** `libc.a` (handled automatically by `build_userland.py` and `build_micropython.py`) so `_Float32Add`/`Sub`/`Mul`/`Div` and float-capable `vfprintf`/`vfscanf` override the weak/default symbols in `libc.a`.
