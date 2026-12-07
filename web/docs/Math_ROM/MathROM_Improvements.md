
### Triage

| Fix | Effort | Value for MicroPython | Verdict |
|---|---|---|---|
| Signed zero in `*_ret_zero` | ~1 hour, ~10 bytes | `print(-0.0)`, `1/-0.0` | **Do it** — `DP_FSGN` already holds the sign; replace `stz` with `lda DP_FSGN` / `sta DP_A32_HI` |
| NaN / Inf classify + propagate | ~1–2 days, ~200–300 B | `float('nan')`, `math.inf`, `inf-inf`, `0/0`, `isnan` | **Do it** |
| `neo_fcmpf` unordered semantics | ~1 hour | NaN must compare false against everything | **Do it** |
| Round-to-nearest-even (sticky bit) | ~2–3 days, touches normalize/round | Invisible to students; removes ~0.5 ULP bias | **Defer** — highest regression risk per unit of benefit |
| Gradual underflow (denormals) | ~1 week+, pervasive, slows hot path | None — 1e-38…1e-45 | **Don't.** Document FTZ |

# Math ROM — Checked Entry Layer

**Status:** proposal, not yet implemented
**Target:** `$25:1000` dispatch header + new entry stubs
**Audience:** Math ROM maintainer
**Affects:** `opt_fadd`, `opt_fsub`, `opt_fmul`, `opt_fdiv` (indirectly), and all
consumers of `libaim65neo.a` — MicroPython, FOR-NEO, Go VM, Python3

---

## 0. Summary

Add a thin classification stub in front of each tuned FP primitive, reached by
changing one word in the dispatch header. The primitives themselves are not
modified. The stub detects Inf/NaN operands and routes them to a special-case
handler; everything else falls through to the existing code unchanged.

**This is a correctness change, not an optimisation. It costs cycles.**

---

## 1. What this is NOT

Two claims are easy to conflate. Only the first is true:

| Claim | True? |
|---|---|
| Using the Math ROM instead of a C soft-float library is faster | Yes |
| Adding a checked entry layer is faster | **No — it adds ~27 cycles per call** |

The speed comes from the ROM existing at all. The checked layer spends a small
part of that speed to buy IEEE special-case handling. Please don't pitch it as
a speedup; the instruction count is right there and the claim won't survive
five seconds of review.

---

## 2. The problem

The primitives extract the exponent and branch on zero, but never test for
`$FF`. Inf and NaN are therefore processed as ordinary numbers with a very
large exponent.

Concrete failures from the current source:

```
Inf - Inf
  opt_fadd: expA = expB = $FF, diff = 0, mantissas unpacked with implicit 1
  → computes 1.0 + (-1.0)
  → returns +0.0                          IEEE: NaN

0.0 * Inf
  opt_fmul: expA extracted first, `beq fmul_ret_zero` fires immediately
  → returns +0.0                          IEEE: NaN

NaN * 2.0
  exp = $FF treated as a normal exponent, mantissa multiplied
  → returns a plausible-looking finite value
```

The third case is the dangerous one. No error, no visible oddity — just a
wrong number that a student will believe.

Also affected: `0.0 / 0.0` currently returns `+0.0` (the source comment
acknowledges this), and signed zero is discarded by every `*_ret_zero` path.

---

## 3. Why a wrapper rather than inline patches

The obvious objection: *"the exponent is already extracted — just add
`cmp #255 / bcs special` after it. Two instructions."*

That is correct about cost and wrong about correctness.

**The primitive's early-exit paths discard information before the second
operand is examined.**

Trace `0.0 * Inf` through `opt_fmul`:

```asm
        lda     dp:DP_A32_HI
        asl     a
        xba
        and     ##0x00FF
        beq     fmul_ret_zero      ; ← A is zero. EXIT HERE.
        sta     dp:DP_FEXP_A
        ; ... expB extraction never runs
```

An inline check placed after the expB extraction is **unreachable** for this
input. Fixing it inline means auditing and modifying every early-exit path in
all four primitives — `fmul_ret_zero`, `fadd_a_zero`, `fadd_ret_a`,
`fadd_ret_b`, `fdiv_ret_zero`, and both power-of-two fast paths — and reasoning
about which operand combinations can reach each one.

The wrapper classifies **both operands before any early exit can fire**. That
is the entire argument. It is not about elegance or leaving tuned code alone;
it is that the wrapper sees information the primitive throws away.

---

## 4. Mechanics

### 4.1 The checked entry

```asm
              .section math_opt_code
              .public  fmul_checked

; Entry contract identical to opt_fmul:
;   E=0, M=0, X=0, PBR=$25, DPR=$1000
;   A32 @ dp:$20 ($00:1020), B32 @ dp:$24 ($00:1024)
;
; Uses A and flags only. Writes no DP scratch. Touches neither DBR, D,
; the stack, nor the preserved slots DP_NEG ($0A), DP_C32 ($2C/$2E),
; DP_D32 ($30/$32) — by not referencing them at all.

fmul_checked:
              lda     dp:DP_A32_HI
              and     ##0x7F80
              cmp     ##0x7F80          ; exponent all ones => Inf or NaN
              beq     fmul_special
              lda     dp:DP_B32_HI
              and     ##0x7F80
              cmp     ##0x7F80
              beq     fmul_special
              jmp     abs:.word0 opt_fmul
```

**Tail jump, not `JSR`.** `opt_fmul` exits with `RTS` (intra-bank, per the ABI
contract). A `JMP` lets that `RTS` return directly to the dispatcher. A `JSR`
would add an unnecessary `RTS` and roughly double the overhead.

Note the mask test is `(HI & $7F80) == $7F80`, not a full exponent extraction —
three instructions instead of four, and it does not disturb the sign bit.

### 4.2 The dispatch header change

```asm
math_opt_header:
              .word   .word0 opt_fadd       ; unchanged for now
              .word   .word0 opt_fsub
              .word   .word0 fmul_checked   ; was opt_fmul
              .word   .word0 opt_fdiv
              ; ... remaining entries unchanged
```

`opt_fmul` is **byte-for-byte unchanged**. Rollback is reverting one `.word`.
The existing `0x0000 = fallback to cg_num32.c` mechanism is unaffected, so
per-op A/B against the C reference still works.

### 4.3 The special-case handler

Reached only when an operand is actually Inf or NaN, so its cost is irrelevant
to normal arithmetic. See §6 for required semantics.

---

## 5. Per-operation trigger conditions

The check is **not** identical across the four operations:

| Op | Trigger |
|---|---|
| `fmul` | `expA == $FF` or `expB == $FF` |
| `fadd` / `fsub` | same (catches `Inf − Inf`) |
| `fdiv` | same, **plus `expB == 0`** |

`fdiv` needs the extra test because `0.0 / 0.0` has no `$FF` operand and must
still produce NaN. Route the zero-divisor case to the special handler and let
it distinguish `0/0 → NaN` from `x/0 → signed Inf`.

---

## 6. Required special-case semantics

### 6.1 Multiply

| A | B | Result |
|---|---|---|
| NaN | any | quieted A |
| any | NaN | quieted B |
| Inf | zero *(incl. FTZ subnormal)* | canonical qNaN |
| zero | Inf | canonical qNaN |
| Inf | finite or Inf | Inf, sign = `sA ^ sB` |
| finite | Inf | Inf, sign = `sA ^ sB` |

### 6.2 Add / subtract

Additional cases beyond NaN propagation:

- `Inf + (−Inf)` → canonical qNaN
- `Inf + finite` → Inf, sign of the Inf operand

### 6.3 Divide

- `Inf / Inf` → canonical qNaN
- `0 / 0` → canonical qNaN
- `finite / 0` → signed Inf (already correct in `opt_fdiv`)
- `Inf / finite` → signed Inf

### 6.4 NaN representation — decide before implementing

Two defensible options:

- **Canonical qNaN** `$7FC00000` — simpler, adequate for this system
- **Payload propagation** — return the NaN operand with bit 22 forced set;
  IEEE-754 recommended

Either is fine. Write the choice down so tests can assert against it.

### 6.5 Classification helper

Mantissa-nonzero test (distinguishes NaN from Inf), for operand A:

```asm
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_A32_LO
              bne     is_nan            ; nonzero mantissa => NaN
                                        ; else Inf
```

---

## 7. Cost

Approximate, `M=0`, `D` page-aligned. **Verify against the W65C816S timing
tables before committing to these numbers.**

| Instruction | Cycles |
|---|---|
| `lda dp` | 4 |
| `and #imm16` | 3 |
| `cmp #imm16` | 3 |
| `beq` not taken | 2 |
| × 2 operands | 24 |
| `jmp abs` | 3 |
| **Total** | **~27** |

Nine instructions. Where that lands:

| Path | Baseline | Overhead |
|---|---|---|
| General multiply (9 × `QMUL`, unpack/normalize/pack) | several hundred cycles | ~5% |
| Power-of-two fast path (`B` mantissa == 0) | tens of cycles | ~30%+ |
| `fadd` early exit (exponent difference ≥ 25) | tens of cycles | ~30%+ |

The overhead is **fixed**, so it is proportionally worst on exactly the paths
that were optimised hardest. This is a real trade-off and should be decided
with the numbers in view, not discovered later.

It cannot be moved after the power-of-two fast path: Inf has a zero mantissa,
so `Inf × 2.0` would take that branch and be mishandled.

---

## 8. Constraints to verify before starting

### 8.1 Space — check this first

The section comments place the quarter-square tables at `$25:1800`
(2,046 bytes, running to `$1FFE`). Code begins around `$25:1020`, giving
roughly 2 KB of headroom.

The macro expansions are large:

| Macro | Bytes/expansion | Count | Total |
|---|---|---|---|
| `QMUL` | ~16 | 9 | ~144 |
| `FDIV_FAST_BIT` | ~11 | 23 | ~253 |
| `FDIV_GEN_BIT` | ~27 | 23 | ~621 |
| | | | **~1,018** |

Plus non-macro code, headroom may be only a few hundred bytes. The checked
entries plus special-case blocks are estimated at 200–300 bytes.

**Read the link map and confirm actual free space before writing code**, or
the tables get displaced.

### 8.2 ABI contract

The wrapper and special handler run under the same entry conditions as the
primitive: `D = $1000` already set, `PBR = $25`, `M=0`, `X=0`. They must leave
`DP_NEG ($0A)`, `DP_C32 ($2C/$2E)`, `DP_D32 ($30/$32)`, `DBR` and the stack
untouched, and exit via `RTS` within bank `$25`.

The wrapper in §4.1 qualifies by using only `A`. The special handler will write
the `DP_A32` return slot and may use `DP_T0`-class scratch — nothing in the
preserved set.

### 8.3 Consumers

FOR-NEO, the Go VM and Python3 all link against this ROM. The wrapper approach
minimises the blast radius, but any change to NaN semantics is still a
coordinated change. Announce it.

---

## 9. Test plan

The change is only defensible with a corpus. Minimum coverage:

- `±0`, `±Inf`, qNaN, sNaN
- max/min normal, largest subnormal
- powers of two (exercises the fast paths)
- exact ties (exercises rounding)
- several thousand random bit patterns

Run every vector through both the ROM and `cg_num32.c`, compared bit-exact
against a host C `float` reference.

**Classify the existing FTZ and round-half-up behaviour as *specified*
deviations up front.** Otherwise the first run produces hundreds of expected
diffs and the real bugs drown in them.

Known, deliberate deviations in the current implementation:

| Deviation | Evidence in source |
|---|---|
| Subnormals flushed to zero | `; flush zero/subnormal to +0.0` |
| Round-half-up, not ties-to-even | round bit only, no sticky bit |
| Signed zero discarded | `*_ret_zero` unconditionally `stz` both words |

This proposal fixes NaN/Inf handling only. FTZ and rounding stay as they are.

---

## 10. Alternative: shim in `libaim65neo.a`

If touching the ROM is unacceptable, the same classification can live in the C
wrappers.

| | ROM checked entry | C shim |
|---|---|---|
| ROM risk | one `.word` + new stub | none |
| Cost per call | ~27 cycles | more (C-generated class test) |
| Benefits all consumers | yes | each must opt in |
| Coordination needed | yes | no |
| Removable when HW co-proc arrives | revert one `.word` | delete shim |

A legitimate choice — just make it deliberately.

---

## 11. Recommendation

1. Check the link map for space (§8.1). If there is no room, stop here.
2. Write down the NaN representation choice (§6.4).
3. Build the test corpus (§9) **before** changing any code.
4. Implement `fmul_checked` + `fmul_special` only. Measure. Review.
5. Roll out to `fadd`/`fsub`/`fdiv` one at a time, each independently
   revertible via a single dispatch word.

Estimated effort: ~1 day for the corpus, ~1 day for mul, ~1 day for the
remaining three. Denormals and exact round-to-nearest-even are explicitly out
of scope and would be a much larger job.

---

## Appendix A — documentation inconsistencies found while reviewing

These are unrelated to the proposal but worth correcting:

1. **`math32.h` header comment** says the register block is at `$00:0220`.
   The ABI contract and every `DP_*` offset resolve to **`$00:1000`**
   (`DPR=$1000`). The comment is stale and has already misled one reader.

2. **Dispatch header comment** says "16-byte Dispatch Header" but lists
   `+$00..+$1F` — 16 *entries*, 32 bytes.

3. **Section address comments may conflict.** The header is described at
   `$25:1000` spanning 32 bytes (to `$101F`), while the code section is
   described at `$25:1010` — which would overlap. Actual placement is
   linker-determined; confirm against the map and fix whichever comment is
   wrong.

4. **`sddos.h`**: `_sd_seek_raw` is documented as "Returns 0..255 on success,
   or -1 on EOF". The C runtime stubs use `if (_sd_seek_raw(buf) == 0)` as the
   success test, and the buffer carries the new position. The comment appears
   to be copy-pasted from `sd_read_byte`.
