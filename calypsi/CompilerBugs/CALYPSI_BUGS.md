# Calypsi 5.18 (`cc65816`) Confirmed Compiler Bugs

- **Compiler:** Calypsi 65816 C Compiler (`cc65816`) 5.18
- **Target:** W65C816S (16-bit `int` / `int16_t`, 32-bit `long` / `int32_t`)
- **Flags:** `--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`

---

## Bug 1: Top-Level `volatile` Qualifier on Pointer Local (`T *volatile p`) Is Ignored

### Summary
When a local pointer variable has a top-level `volatile` qualifier (`int *volatile sp = base;`), `cc65816` at `-O1` ignores the `volatile` qualification unless `&sp` is explicitly taken. Instead of allocating `sp` in stack memory and emitting volatile loads/stores (ISO C99 6.7.3p6), `cc65816` places `sp` in callee-saved direct-page pseudo-registers (`_Dp+12..15`) or promotes it into SSA temporaries.

- With custom non-local return routines (e.g., MicroPython `nlr_push`/`nlr_jump`), restoring `_Dp+8..15` reverts `sp` to its pre-call value.
- Under higher register pressure (MicroPython `py/vm.c`, `mp_exc_stack_t *volatile exc_sp`), `cc65816` spills `exc_sp` to a shared scratch slot (`9,s..11,s`), reuses that slot inside the `if` branch, and emits an SSA phi-copy (`lda 9,s; sta 33,s`) on the `else` branch that overwrites `exc_sp` with clobbered scratch data.

### Minimal Reproduction (`bug1_volatile.c`)
```c
extern int custom_setjmp(void *buf);
extern void custom_longjmp(int v);

int test_volatile_local(int *base) {
    int *volatile sp = base;
    long buf[6];

    if (custom_setjmp(buf) == 0) {
        sp++;
        custom_longjmp(1);
        return 0;
    } else {
        return (sp > base) ? 1 : -1;
    }
}
```

Compile with:
```bash
cc65816 --core=65816 --code-model=large --data-model=large -O1 --no-cross-call \
    -o bug1_volatile.o --list-file=bug1_volatile.lst bug1_volatile.c
```

### Observed Assembly (`bug1_volatile.lst`)
```asm
; int *volatile sp = base;  --> allocated in callee-saved _Dp+12..15
lda     dp:.tiny (_Dp+8)
sta     dp:.tiny (_Dp+12)
lda     dp:.tiny (_Dp+10)
sta     dp:.tiny (_Dp+14)
; sp++;                     --> modifies _Dp+12 in register, not stack memory
inc     dp:.tiny (_Dp+12)
inc     dp:.tiny (_Dp+12)
```

### Workaround
Escape `&sp` to a `volatile const void *` local (`volatile const void *pin = (const void *)&sp;`) to force stack home allocation.

---

## Bug 2: Broken SSA Phi-Merge on Stack Slots Across `if`/`else` (`py/parse.c`)

### Summary
In MicroPython `py/parse.c` (`RULE_factor_2`, lines 805–815), `op` is assigned in two branches and merged before calling `mp_unary_op(op, arg0)`. At `-O1`, one branch leaves `op` in `A` without storing it, the other stores to `1,s`, and the merge block loads `op` from `3,s` after clobbering `A`.

### Observed Assembly (`Python/build/py/parse.lst`)
```asm
?L517:  lda     ##2                 ; branch 1: leaves op in A, never stored
        bra     ?L514
?L513:  lda     1,s
        sec
        sbc     ##62
        sta     1,s                 ; branch 2: stores op to 1,s
?L514:  lda     23,s
        sta     dp:.tiny (_Dp+2)
        lda     21,s
        sta     dp:.tiny _Dp
        lda     3,s                 ; BUG: loads op from 3,s (never written by either branch)
        jsl     long:mp_unary_op
```

### Workaround
Call `mp_unary_op(...)` directly inside each branch to avoid the phi-merge on `op`.

---

## Bug 3: `_Mod32` Runtime Helper Clobbers `_Dp+4..7` Across 32-bit Modulo (`int32_t % int32_t`)

### Summary
At `-O1`, `cc65816` keeps a live 32-bit parameter (`divisor`) in direct-page pseudo-registers `_Dp+4..7` across a 32-bit signed modulo operation (`dividend %= divisor`). However, the Calypsi runtime helper `_Mod32` overwrites `_Dp+4..7` during execution, so any subsequent read of `divisor` observes a corrupted value.

### Minimal Reproduction (`bug3_mod32.c`)
```c
#include <stdint.h>

int32_t py_modulo(int32_t dividend, int32_t divisor) {
    dividend %= divisor;
    if ((dividend < 0 && divisor > 0) || (dividend > 0 && divisor < 0)) {
        dividend += divisor;
    }
    return dividend;
}
```

Compile with:
```bash
cc65816 --core=65816 --code-model=large --data-model=large -O1 --no-cross-call \
    -o bug3_mod32.o --list-file=bug3_mod32.lst bug3_mod32.c
```

### Observed Assembly (`bug3_mod32.lst`)
```asm
py_modulo:
    ldy     dp:.tiny _Dp
    sty     dp:.tiny (_Dp+4)        ; divisor kept in _Dp+4..7
    ldy     dp:.tiny (_Dp+2)
    sty     dp:.tiny (_Dp+6)
    stx     dp:.tiny (_Dp+2)
    sta     dp:.tiny _Dp
    jsl     long:_Mod32             ; _Mod32 clobbers _Dp+4..7
    stx     dp:.tiny (_Dp+2)
    sta     dp:.tiny _Dp
    ...
    cmp     dp:.tiny (_Dp+4)        ; BUG: reads clobbered _Dp+4..7
    ...
    sbc     dp:.tiny (_Dp+6)
    ...
    lda     dp:.tiny (_Dp+4)        ; BUG: adds clobbered _Dp+4..7
    adc     dp:.tiny _Dp
```

### Root Cause
Calling-convention / clobber-set mismatch between the register allocator and `_Mod32`: `cc65816` assumes `_Dp+4..7` is preserved across `jsl long:_Mod32`, while `_Mod32` uses `_Dp+4..7` as scratch.

### Workaround
Spill `divisor` to a stack-pinned `volatile` local before `%` and reload it afterward.

---

## Bug 4: Signed 16-bit Arithmetic Right Shifts (`int16_t >> 7` and `int16_t >> 9`) Emit Wrong Sign-Extension and Missing `xba`

### Summary
`cc65816` miscompiles signed 16-bit constant right shifts by 7 and by 9:
1. **`int16_t >> 7`:** Shifts right by 7, then applies the sign-extension mask for a **7-bit** result (`eor ##64; and ##127; sbc ##64`) instead of a **9-bit** result (`eor ##256; and ##0x1ff; sbc ##256`). Values in `0x2000..0x7FFF` are sign-extended as negative.
2. **`int16_t >> 9`:** Emits only a single `lsr a` (omitting `xba` to shift by 8), then applies the **9-bit** sign-extension mask (`eor ##256; and ##0x1ff; sbc ##256`) that belonged to `>> 7`.

### Minimal Reproduction (`bug4_shift.c`)
```c
#include <stdint.h>

uint8_t shift_right_7(int16_t x) {
    return (uint8_t)(x >> 7);
}

uint8_t shift_right_9(int16_t x) {
    return (uint8_t)(x >> 9);
}
```

Compile with:
```bash
cc65816 --core=65816 --code-model=large --data-model=large -O1 --no-cross-call \
    -o bug4_shift.o --list-file=bug4_shift.lst bug4_shift.c
```

### Observed Assembly (`bug4_shift.lst`)
```asm
shift_right_7:
    lsr     a
    lsr     a
    lsr     a
    lsr     a
    lsr     a
    lsr     a
    lsr     a
    eor     ##64                    ; BUG: bit 6 (0x40) instead of bit 8 (0x100)
    and     ##127                   ; BUG: 0x7F instead of 0x1FF
    sec
    sbc     ##64                    ; 0x3FBF >> 7 yields 0xFFFF (-1) instead of 0x007F
    rtl

shift_right_9:
    lsr     a                       ; BUG: missing xba (only shifted by 1, not 9)
    eor     ##256                   ; BUG: bit 8 (0x100) instead of bit 6 (0x40)
    and     ##0x1ff                 ; BUG: 0x1FF instead of 0x7F
    sec
    sbc     ##256                   ; 0x5800 >> 9 yields 0x0000 instead of 0x002C
    rtl
```

### Impact
- `int16_t >> 7` broke 2-byte signed jump encoding in MicroPython (`py/emitbc.c:279`), turning backward `while` loop jumps into large forward jumps into unmapped memory.
- `int16_t >> 9` broke `PF_FLAG_SEP_POS` unpacking in MicroPython (`py/mpprint.c:280`), silently dropping `,` and `_` number grouping separators.

### Workaround
Cast non-negative values to an unsigned 16-bit type (`unsigned int` / `size_t`) before shifting so `cc65816` emits a logical shift (`lsr a` / `xba`) without sign-extension.

---

## Bug 5: 32-bit bitfield `+=` shifts 16-bit RHS in 16-bit `A` (corrupts upper bitfields)

- **Toolchain:** Calypsi 65816 15.8.6
- **Flags:** `--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`
- **Observed in:** MicroPython `py/parsenum.c` (`mp_decimal_exp`: `res.p.exp += dec_exp;`)

### Symptom
When performing a compound assignment (`+=`) on a bitfield located in the upper 16 bits of a 32-bit integer (e.g., an IEEE-754 `float` exponent field `uint32_t exp : 8` at bit offset 23) with a 16-bit `int` right-hand side, the compiler shifts the 16-bit RHS left by 23 in the 16-bit accumulator (`A`), which always produces `0`. It then adds that `0` to the **low** 16 bits of the 32-bit value, sign-extends bit 15 of the low word into `X` (`0x0000` or `0xFFFF`), masks `X` with `0x7f80`, and writes that back as the exponent—clobbering the exponent to `0` (subnormal) or `0xFF` (`inf`/`nan`).

### Minimal Reproducer (`bug5_bitfield.c`)
```c
#include <stdint.h>

typedef union {
    float f;
    struct {
        uint32_t frc : 23;
        uint32_t exp : 8;
        uint32_t sgn : 1;
    } p;
    uint32_t i;
} float_union_t;

float adjust_exp(float num, int dec_exp) {
    float_union_t res = { num };
    res.p.exp += dec_exp;
    return res.f;
}
```

### Buggy Assembly (`cc65816 ... --list-file=bug5_bitfield.lst bug5_bitfield.c`)
```asm
; res.p.exp += dec_exp;
    lda     5,s           ; load 16-bit dec_exp into A
    ldy     ##23          ; shift count = 23
    iny
    dey
    beq     `?L2`
`?L1`:
    asl     a             ; shifts 16-bit A left 23 times -> ALWAYS 0
    dey
    bne     `?L1`
`?L2`:
    clc
    adc     1,s           ; adds 0 to LOW 16 bits of res.i
    ldx     ##0
    tay
    bpl     `?L3`
    dex                   ; sign-extends bit 15 of mantissa into X (0x0000 or 0xFFFF)
`?L3`:
    stx     dp:.tiny (_Dp+6)
    sta     dp:.tiny (_Dp+4)
    lda     dp:.tiny (_Dp+6)
    and     ##0x7f80      ; exponent becomes 0x00 or 0xFF depending on mantissa bit 15
```

### Expected Behavior
`dec_exp` should be added to the extracted 8-bit exponent field `(res.i >> 23) & 0xff` (or promoted to 32-bit before shifting by 23), masked to 8 bits, and inserted back into bits 23..30 of `res.i`.

### Workaround
Replace the bitfield compound assignment with explicit 32-bit shift/mask arithmetic on the underlying `uint32_t`:
```c
uint32_t exp_mask = ((uint32_t)1 << 8) - 1;
uint32_t new_exp = ((res.i >> 23) + (uint32_t)dec_exp) & exp_mask;
res.i = (res.i & ~(exp_mask << 23)) | (new_exp << 23);
```

## Bug 6: Double Cast `(uint32_t)(int32_t)float` Illegally Folds Away Signed Conversion

- **Compiler**: Calypsi ISO C compiler for 65816 version 5.18
- **Flags**: `--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`
- **Severity**: Critical (wrong runtime code generation; violates ISO C99/C11 §6.3.1.4)

### Description
When a `float` expression is cast to a signed 32-bit integer (`int32_t` / `intptr_t`) and immediately cast to an unsigned 32-bit integer (`uint32_t` / `uintptr_t`), Calypsi's optimizer collapses the two casts into a direct `float` -> `uint32_t` conversion (`jsl long:_Float32ToUInt32`) instead of calling `_Float32ToSInt32`.

Per ISO C11 §6.3.1.4, converting a negative floating-point value (e.g., `-3.9f`) to `int32_t` yields `-3` (`0xFFFFFFFD`), and converting that `int32_t` to `uint32_t` (§6.3.1.3) preserves the two's-complement bit pattern `0xFFFFFFFD`. Calling `_Float32ToUInt32` directly invokes undefined behavior for negative inputs and clamps all negative floats to `0`.

In MicroPython (`py/objint.c`, `mp_obj_new_int_from_float`), `MP_OBJ_NEW_SMALL_INT((mp_int_t)val)` expands to `(((uintptr_t)((intptr_t)val)) << 2) | 1`, causing `int(-3.9)`, `math.floor(-1.5)`, and `math.trunc(-100.0)` to all return `0`.

### Minimal Reproducer (`bug6_flt_cast.c`)
```c
#include <stdint.h>

uintptr_t bad_small_int(float val) {
    return (((uintptr_t)((intptr_t)val)) << 2) | 1;
}

uintptr_t fixed_small_int(float val) {
    volatile intptr_t ival = (intptr_t)val;
    return (((uintptr_t)ival) << 2) | 1;
}

Actual Assembly Output (bad_small_int)

bad_small_int:
    jsl     long:_Float32ToUInt32   ; <-- BUG: should be _Float32ToSInt32
    stx     dp:.tiny _Dp
    asl     a
    rol     dp:.tiny _Dp
    asl     a
    rol     dp:.tiny _Dp
    ldx     dp:.tiny _Dp
    ...
    ora     ##1
    rtl

Expected Behavior / Workaround
bad_small_int must emit jsl long:_Float32ToSInt32, matching fixed_small_int. Assigning the intermediate (intptr_t)val to a volatile local variable prevents the cast folding with zero code-size or cycle penalty.

---

## Bug 7: Internal Compiler Error (`Translator/Compiler/EBK/Support.hs:67`) at `-O1`/`-O2` When Inlining Small `static` Helper Across Call Chain

### Summary
In Calypsi `cc65816` 5.19, compiling valid ISO C99 code with `-O1` or `-O2` crashes with an internal compiler error (unhandled empty list pattern match in the optimizer/EBK pass):

```text
internal error: Translator/Compiler/EBK/Support.hs:67:9-34: Irrefutable pattern failed for pattern hd : _
```

The crash occurs in both `--code-model=large` and `--code-model=small` (with or without `--no-cross-call`) when a small `static` wrapper function (`advance()`) that calls an `extern` function with the address of a `static` struct (`&g_tok`) is called across multiple branches of a `static` call chain (`parse_program` -> `parse_expr` -> `parse_primary` -> `resolve_var`/`advance`). Compiling at `-O0` succeeds, and replacing `static void advance(void)` with a macro avoids the crash at `-O1`.

### Environment
* **Compiler:** Calypsi ISO C compiler for 65816 version 5.19 (`cc65816 --version`)
* **Target:** W65C816S (`--core=65816`)
* **Reproduces with:**
  * `--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`
  * `--core=65816 --code-model=large --data-model=large -O1`
  * `--core=65816 --code-model=large --data-model=large -O2 --no-cross-call`
  * `--core=65816 --code-model=small --data-model=small -O1`
* **Does NOT reproduce with:**
  * `--core=65816 --code-model=large --data-model=large -O0 --no-cross-call`
  * Host `cc -std=c99 -Wall -Wextra -Werror -pedantic -c` (0 warnings, 0 errors)

### Minimal Reproducer (`bug7_ebk_ice.c`)
```c
#include <stddef.h>

typedef struct {
    int    kind;
    char   text[256];
    size_t len;
} tok_t;

typedef struct {
    char name[20];
    int  addr;
    int  nparams;
    char params[6][20];
} fn_t;

extern fn_t g_funcs[12];
extern void lex_next(tok_t *out);
extern int  emit_op(int op, int a, int b);
extern int  add_str(const char *s, size_t len);
extern int  is_assign(int k);

static tok_t g_tok;
static int   g_cur_func = -1;

static void advance(void)
{
    lex_next(&g_tok);
}

static int resolve_var(const char *n)
{
    (void)n;
    if (g_cur_func >= 0) {
        const fn_t *f = &g_funcs[g_cur_func];
        return f->nparams;
    }
    return 0;
}

static void parse_primary(void)
{
    if (g_tok.kind == 3) {
        emit_op(5, add_str(g_tok.text, g_tok.len), 0);
        advance();
        return;
    }
    if (g_tok.kind == 24) {
        advance();
        if (g_tok.kind == 6) {
            (void)resolve_var(g_tok.text);
            advance();
        }
        return;
    }
    if (g_tok.kind == 6) {
        char name[20];
        name[0] = g_tok.text[0];
        if (g_tok.kind == 25) {
            (void)resolve_var(name);
        }
    }
}

static void parse_expr(void)
{
    parse_primary();
    if (is_assign(g_tok.kind)) {
        emit_op(1, 0, 0);
    }
}

void parse_program(void)
{
    while (g_tok.kind != 0) {
        if (g_tok.kind == 7 || g_tok.kind == 8) {
            advance();
            if (g_tok.kind == 31) {
                parse_expr();
            }
        }
    }
}
```

### Command & Observed Output
```bash
cc65816 --core=65816 --code-model=large --data-model=large -O1 -c bug7_ebk_ice.c -o bug7_ebk_ice.o
```
Output:
```text
internal error: Translator/Compiler/EBK/Support.hs:67:9-34: Irrefutable pattern failed for pattern hd : _
```

### Expected Behavior
`cc65816` compiles `bug7_ebk_ice.c` cleanly into an object file at `-O1` and `-O2`, matching `-O0`.

### Workaround
Replace the 1-line `static` wrapper function with a preprocessor macro so the optimizer does not inline/transform `advance()` across the call graph:
```c
#define advance() lex_next(&g_tok)
```
Applied in `fuzix/userland/awk/awk_parse.c` (`#define advance() awk_lex_next(&g_tok)`).
