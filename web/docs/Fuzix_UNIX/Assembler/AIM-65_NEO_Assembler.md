# AIM-65 NEO Assembler

**A native 65C816 assembler under FUZIX - decision and implementation plan**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_Assembler.md |
| Revision | A |
| Date | 2026-12-21 |
| Target | AIM-65 NEO, W65C816 native mode, FUZIX cpu-65c816 |
| Decision | Fork and patch FUZIX Applications/assembler; use xa as a test oracle |
| Out of scope | Replacing Calypsi for multi-bank / bare-metal work |

## 1. Decision

| Role | Tool | Rationale |
|---|---|---|
| **Native assembler** | **Fork + patch FUZIX `as` / `ld`** | Only candidate designed to run on the target; already in the 65c816 app set; `ld -b` emits exactly the flat image the NEO loader consumes |
| **Test oracle** | **xa 2.4.1 on the Mac** | Complete, tested 65816; generate golden binaries and byte-compare against patched output |
| Multi-bank / bare metal | Calypsi | Unchanged; 24-bit addressing, banks, memory models |
| Optional, monitor-adjacent | Forth assembler (fforth) | Tiny, native, interactive; suits the AIM-65 heritage |
| Rejected | ACME, WLA DX, 64tass, ca65/ld65, naken_asm, ORCA/M | See section 4 |

The headline finding: **FUZIX `as` is a 6502 assembler with a partial 65C816 veneer.** It cannot currently assemble real 65816 code. But the gap is bounded, and two properties of the NEO system shrink it dramatically.

## 2. Why this decision

### 2.1 A FUZIX process needs far less than Calypsi provides

From `AIM65_CPLD.v` Rev D.0:

- `io_region = bank_00 & A15 & ~A14 & A13 & ~A12`, and overlays are documented as Bank $00 / emulation only, **not mirrored to banks $01+**. A user process in banks $01-$1F therefore has a **clean, hole-free 64 KB**.
- `full_addr_hi = legacy_mode ? 8'h00 : addr_high_latch`, latched every cycle from D. PBR/DBR do the bank work; code and data may sit in different banks with no assembler-visible model. I/O simply needs DBR = $00.
- **There is no I/O in page zero anywhere.** Choosing DP = $0000 makes the existing hardcoded DP=0 assumption correct.

Consequence: a native assembler needs **16-bit addressing plus stack-relative only** - not 24-bit modes, not a bank model, not scatter placement.

### 2.2 Relocation by two-link diff removes the object-format requirement

The NEO loader links the same objects at two bases, diffs the images, and embeds the resulting fixup table for `fork()`. That means:

- No relocatable object format is needed.
- No relocating linker is needed - `ld -b` writes a flat raw image (`rawstream = 1` in `LD_ABSOLUTE`), which is what the loader wants.
- The 16-bit internals of `ld` stop being a blocker for this use case.

### 2.3 Other governing facts

| Fact | Source | Effect |
|---|---|---|
| phi2 tops out at 4 MHz (CKSEL=00 is /2, no /1 mode) | clock generation block | Modest performance budget; favours the small tool |
| `in_reset = rst_btn \| (prog_state != PROG_NORMAL)` | arbitration FSM | Any Teensy bus grant resets CPU and all CPLD config - no transparent offload |
| BRK trap halts on any $00 opcode fetch; NMI step fires in $0000-$9FFF | Config Reg 2 | Run FUZIX with BRK_TRAP_EN=0 and STEP_NMI_EN=0 |
| `CC=cc65c816 AS=as65c816 LINKER=ld65c816`, `-X -Os`, `-lc65c816` | Target/rules.65c816 | The assembler is also the ceiling on what the C compiler can emit |

### 2.4 FUZIX as/ld is target-resident by design

This is visible in the source, not the documentation:

- `obj.h`: `NAMELEN 16` by default, `OBJ_LONGNAME` (32) conditional, with the comment *In an 8bit environment longer names are just too expensive*
- `ld.h`: `NHASH 64`; `ld.c`: `iobuf[512]`; `as1-6502.c`: `reltab[1024]`
- `ld.c` TODO: *Use typedefs and the like to support 32bit as well as 16bit addresses when built on bigger machines* - i.e. the small case is the design target

Every external candidate is a cross-assembler that happens to be portable C. Compiling with cc65c816 is necessary but not sufficient; it must also fit in one 64 KB process alongside its symbol table.

## 3. Assessment of FUZIX Applications/assembler

### 3.1 What it is

A retargettable multi-pass assembler (`as0/as2/as3/as4` common, `as1-<cpu>` executor, `as6-<cpu>` tables) with its own `ld`, `nm`, `osize`, `dumprelocs`. MWC / Coherent lineage (`COPYRIGHT.MWC`).

`Makefile.65c816` in full:

```text
ASRC = as1-6502.c as6-6502.c
TARGET_DEF = -DTARGET_6502
include Makefile.common
```

So `as65c816` is **bit-identical to `as6502`**. CPU selection is a source directive (`.6502`, `.65c02`, `.65c816`), and `passbegin()` resets `cputype = CPU_6502`, `idx_size = 1`, `acc_size = 1` on every pass. There is no command-line CPU flag, so every file must open with `.65c816`.

`README.6502` still lists *maybe 65C816* under To Add and calls the 6502 support *minimally tested*.

### 3.2 65C816 coverage

**Works** - the implied, block-move and misc set is essentially complete and correctly encoded:

```text
brl cop mvn mvp pea pei per phb phd phk plb pld rep rtl sep stp
tcd/tad tcs/tas tdc tsc txy tyx wait wdm xba/swa xce
```

Plus 65C02: `bra phx phy plx ply stz trb tsb`, `inc a` / `dec a`, `bit #imm`, `bit dp,x` / `abs,x`, `jmp (abs,x)`, `jsr (abs,x)`, `(dp)`.

**Hard-fails - parsed, then deliberately errored:**

```c
case TJML:  require_cpu(CPU_65C816); qerr(BADMODE);   /* JML */
case TLONG: require_cpu(CPU_65C816); qerr(BADMODE);   /* JSL */
```

```c
/* TODO: size == 3 cases */
if (size == 3) aerr(BADMODE);   /* FIXME */
```

So **`JML`, `JSL`, absolute-long and long,X are unusable** - no far calls, no 24-bit data access.

**Unreachable dead code:** `as1-6502.c` has executor cases for `TZP_INDL` `[dp]`, `TZPYL_IND` `[dp],y`, `TSR` `sr,s`, `TSRY_IND` `(sr,s),y`, `TABSL`, `TALX_IND`. But `getaddr()` only recognises `#imm`, `(zp),y`, `(zp,x)`, `(zp)`, `addr,x`, `addr,y`, accumulator, and plain zp/absolute. **There is no `[` parsing, no `,s` parsing and no long-address syntax**, so those cases can never be selected.

Missing stack-relative addressing matters most - that is what C compilers use for locals and parameter frames.

Also `TCLASS1` folds `dp,y` into `abs,y` with the comment *FIXME: this is only safe on the classic 6502*.

### 3.3 Width and direct-page handling

| Aspect | Current behaviour |
|---|---|
| M/X width | `.a8 .a16 .i8 .i16`, manual only |
| `rep` / `sep` | emits opcode + byte, does **not** update `acc_size` / `idx_size` |
| DP location | `make_zp()` coerces to ZP on value <= 255; `segment_incompatible()` hardcodes DP=0 |
| Force DP | `@` prefix |
| Force absolute | none (only by defining the symbol in `.code` / `.absolute`) |
| Force long | none |

`make_zp()` carries its own TODO: *deal with non zero DP via some kind of option*. On NEO the fix is trivial - keep DP at $0000 - but a no-coercion mode is still needed for diff stability (section 7).

### 3.4 Object format and linker limits

```c
/* ld.h */
struct symbol { ... uint16_t value; ... };
struct object { ... uint16_t base[15]; ... };

/* ld.c */
static uint16_t base[OSEG], size[OSEG], dot;

/* obj.h */
uint32_t o_segbase[OSEG];   /* file offsets - 32 bit */
uint16_t o_size[OSEG];      /* segment SIZE - 16 bit */
```

| Capability | Status |
|---|---|
| Symbol / segment addresses | 16-bit; map prints %04X, symbols written as 2 bytes |
| Max segment size | 64 KB (`o_size` uint16, overflow-checked) |
| 24-bit relocations | format allows 1-4 bytes, but `relocate_stream()` rejects `size > 2`; `target_get/put` handle only 1-2 |
| Segment count | 14 fixed (`OSEG`): CODE DATA BSS ZP DISCARD COMMON LITERAL COMMONDATA BUFFERS |
| Placement | `-C -D -B -Z -S -X` **only in `-b` absolute mode**; otherwise linear concatenation, order via `-f CLDBX` |
| Alignment | one global `-A` |
| Banks / overlays | unimplemented; `TODO.Linker` says *65C816 - TBD (tricky to compact it)* |
| CPU flags | `OA_6502_65C816`, `OA_6502_65C816_16`, `OA_6502_ZPAT0` declared but unused |
| `REL_MOD` | *Not yet implemented* |

FUZIX output mode hardcodes another board's assumptions:

```c
base[CODE] = 0x0100;
base[ZP]   = 0x28;   /* Skip I/O space */
```

On NEO there is no I/O in page zero, so `base[ZP]` should be 0. Confirm `base[CODE]` against the NEO loader.

### 3.5 Other gaps

- **No macros, no `.include`, no conditional assembly, no `.align`.** Directives are `defb/defw/defs/defm/org/equ/export` plus dot-prefixed synonyms and the segment selectors. Mitigation: FUZIX ships `Applications/cpp`.
- **No 3-byte data directive** - cannot emit a table of 24-bit pointers.
- **Symbol names truncated to 16 chars** unless `OBJ_LONGNAME`.
- **Branch relaxation is 6502-only**: out-of-range `Bcc` becomes inverse-`Bcc` + `JMP` (5 bytes); never `BRL`. `BRL`/`PER` require the target in the same segment, no range check, marked *Check this is right TODO*.
- **Library rescan disabled**: `} while(0 && progress);` - link order is load-bearing. `ranlib` is `#if 0`.
- `-L` (LITERAL base) is handled in the switch but **missing from the getopt string**, so unreachable.
- `reltab[1024]` caps resizable branches at 8192 per module (`TOO_MANY_BRA`).
- **Verify JMP encoding first.** `TJMP` emits `outab(0x60)` for `jmp (abs)` and `outab(opcode)` with table value `0x40` - those are RTS and RTI, not $6C / $4C. Read twice from the same file, but surprising enough to confirm by disassembly before trusting either way.

## 4. Alternatives considered

| Candidate | Language | 65816 | Verdict |
|---|---|---|---|
| **xa 2.4.1** | portable ANSI C | yes | **Keep as test oracle.** GPLv2, Floodgap/Cameron Kaiser, March 2024. Born on an Atari ST, compiled on an Amiga, validated on NetBSD/mac68k. o65 objects + `ldo65` + `reloc65`; macros, C-like preprocessor, `.include`, `.align`, `.proc`, `.zeropage`, cheap local labels, CA65/MASM modes, `-P`/`-F` listings |
| ACME | C | limited | Drop. Flat `!to` binary only, no linker; third-party reports describe 65816 support as limited |
| WLA DX | ANSI C | yes | Drop for this role. `wla-65816` + `wlalink`, `.BANK`/`.SECTION`/`.ORG`, WDC syntax mode - the best bank model if bare-metal native assembly ever becomes a goal |
| 64tass | portable C | most complete | Drop. Large and allocation-hungry; likely exceeds a FUZIX user space |
| ca65 / ld65 | C | yes | Drop. Heavy; assumes a 32-bit host |
| naken_asm | **C++** | yes | **Ruled out.** `asm/65816.cpp` (20,771 bytes) - cc65c816 cannot compile it |
| Merlin32 | check | yes | Not pursued |
| ORCA/M, APW, Merlin 128 | 65816 asm | native | **Source not released.** Byte Works published ORCALib, Linker, SysLib, SysFloat, SysFPEFloat, PasLib, Shell, ORCA-C/Pascal/Modula-2, DumpObj - but no assembler |
| llvm-mos | C++ | no | No 65816 target |

xa notes if you use it as an oracle: 2.4.x removed the old 16-bit `mvn/mvp` argument syntax and `-S` / `-x`, so older sources may need touching. Its companion disassembler `dxa` is alpha and does not yet understand 65816.

## 5. Implementation strategy

### 5.1 Fork layout

```text
neo-as/
  as0.c as2.c as3.c as4.c as.h        # common passes, unchanged
  as1-6502.c as6-6502.c              # patched 65816 backend
  ld.c ld.h obj.h                    # patched placement / DP base
  nm.c osize.c dumprelocs.c
  Makefile.65c816                    # includes Target/rules.65c816
  tests/                             # .s corpus + golden binaries from xa
  tools/differ.py                    # two-link diff -> fixup table
  doc/assembler.md                   # markdown man page for marksman
```

Keep the fork outside the FUZIX tree initially, exactly as with ubasic. Upstream the addressing-mode fixes once the oracle tests pass.

### 5.2 Patch list

**P0 - unblocks FUZIX userland**

| # | File / site | Change |
|---|---|---|
| 1 | `as6-6502.c` `sym[]` | Add `s` as a register symbol (`TBR`, new `S` value). Only `a`, `x`, `y` exist today, and `requirexy()` rejects anything else |
| 2 | `as1-6502.c` `getaddr()` | Parse `sr,s` and `(sr,s),y` -> `TSR` / `TSRY_IND`. Executor cases already exist |
| 3 | `as1-6502.c` `getaddr()` | Parse `[dp]` and `[dp],y` -> `TZP_INDL` / `TZPYL_IND`. Executor cases already exist |
| 4 | `as1-6502.c` `TJMP` | Verify / correct the emitted opcode bytes against a disassembly |
| 5 | `ld.c` FUZIX mode | `base[ZP] = 0`; confirm `base[CODE]` for the NEO loader |
| 6 | driver / docs | Make `.65c816` reachable without a per-file directive, or mandate the directive |

Sketch for the new parsing (illustrative, not compilable as-is):

```c
/* new branch, before the existing '(' handling */
if (c == '[') {                    /* [dp] or [dp],y */
    expr1_zp(ap);
    if (getnb() != ']') qerr(BRACKET_EXPECTED);
    c = getnb();
    if (c == ',') {
        expr1(&tmp, LOPRI, 0);
        if (require_s_or_y(&tmp) != Y) aerr(INVALID_REG);
        ap->a_type = TZPYL_IND;
    } else {
        unget(c);
        ap->a_type = TZP_INDL;
    }
    return;
}

/* inside the existing '(' branch: accept ',s' as well as ',x' */
/*   (expr,s)      -> stack relative, then optional '),y' -> TSRY_IND */
/* after expr1_maybe_zp: ',s' -> TSR */
```

**P1 - quality**

7. Make `rep` / `sep` update `acc_size` / `idx_size` so `.a16` / `.i16` become automatic.
8. Add `.align`.
9. Add a no-ZP-coercion mode (already on the upstream TODO list) - required for diff stability.
10. Fix the `-L` getopt omission; re-enable the library rescan if link order bites.

**P2 - only if emitting far code natively**

11. Implement the `size == 3` emit path; add a 3-byte output helper alongside `outrab` / `outraw`.
12. Implement `TJML` / `TLONG`.
13. Add a long-address syntax. Proposal: `!` prefix to force 24-bit (symmetric with the existing `@` for DP), plus auto-promotion when the value exceeds $FFFF. Optionally accept ca65-style `f:` / `a:` for source portability.
14. Add a `.long` / `defl` 3-byte data directive for far-pointer tables.
15. Widen `relocate_stream()`'s `size > 2` rejection and `target_get/put`.

### 5.3 Explicitly out of scope

- 32-bit linker internals
- Bank / overlay model, `REL_BANK`, `.block` / `.endblock`
- Scatter / placement scripts
- A relocatable object format
- A DP-relocation fixup class (DP is fixed at $0000)

These are all made unnecessary by the single-bank process model plus diff-based relocation. Multi-bank work stays in Calypsi.

## 6. Build and integration

### 6.1 Toolchain

```text
CC = cc65c816     AS = as65c816     LINKER = ld65c816
CFLAGS = -X -Os -D__STDC__ -I Library/include -I Library/include/65c816
CRT0 = crt0_65c816.o | crt0nostdio_65c816.o     LIB = -lc65c816
```

Build with the existing `Makefile.common`, which produces `as`, `ld`, `nm`, `osize`, `dumprelocs`. `fuzix-assembler.pkg` installs them under `/usr/bin`.

### 6.2 Macros via cpp

FUZIX ships `Applications/cpp`, so the preprocessor comes for free:

```sh
cpp prog.s > prog.i
as prog.i
ld -b -C 0100 prog.o -o imgA -m mapA
ld -b -C 0201 prog.o -o imgB
differ imgA imgB > prog.fix
```

Practical notes:

- **Normalise before diffing.** `ld -b` places segments with `xfseek(op, dot)`, so the two images have different leading padding and lengths. Extract the payload at a common origin first.
- `-b` forces `strip = 1`, but `-m` still produces a map file for debugging.
- `-C/-D/-B/-Z` are rejected outside `-b`, so the two-base link must use absolute mode.

## 7. Relocation interface

### 7.1 Delta visibility

| Delta between the two links | What differs | Use |
|---|---|---|
| $0001 | low bytes only (high bytes only where lo = $FF) | partial, unusable alone |
| $0100 | high bytes only | partial |
| **$0101** | both bytes of every 16-bit operand | full intra-bank fixups |
| **$010000** | bank bytes only; 16-bit operands identical | tiny table: exactly the bank constants |
| $010101 | all three bytes of a 24-bit value | far-pointer fixups |

### 7.2 Bank-granular placement is nearly free

Because the CPLD is a straight linear decode with no remapping, a copy placed at the **same 16-bit offset in a different bank** needs no 16-bit fixups at all - PBR/DBR change and everything else is invariant. Only explicit bank constants (`MVN`/`MVP` operands, `LDA #^label` + `PHA` + `PLB`, `JSL` targets, far-pointer bank bytes) need attention.

Design: **two tables, two classes.** A bank-fixup table from delta $010000, and an offset-fixup table from delta $0101. `fork()` prefers bank-granular placement and applies only the small table.

### 7.3 Correctness requirements

1. **Instruction sizes must be identical between the two links.** If they differ, the images desynchronise and the table is garbage. Two hazards: `make_zp()` value-based coercion, and branch relaxation keying off `segment_incompatible()`. Hence patch 9 (no-coercion mode) is a prerequisite, not a nicety. Keep all segment bases except the diffed one fixed, and use `@` explicitly for DP operands.
2. **Fixup class is not recoverable from a single diff.** A differing byte may be a low half, a high half, a standalone `#<sym` / `#>sym`, a `.byte >lbl` table entry, a bank byte, or a DP offset. A plain add-delta-to-word model corrupts high-byte operands. Magnitude does not disambiguate either - under delta $0101 a high half changes by 1 or 2 depending on carry.
3. **Prefer the linker's own records where available.** `ld -r` preserves the relocation stream (`REL_ESC` $DA with `REL_SIMPLE|seg|size`, `REL_SYMBOL`, `REL_PCREL`, `REL_HIGH`, `REL_OVERFLOW`), and `dumprelocs.c` already walks it. A small converter gives typed fixups with no false positives. Use the diff only where records are unavailable.

### 7.4 Table encoding and fork()

- Naive 2-byte offsets cost roughly 3 KB on a 32 KB image with ~1500 references (~9%). Use **Atari TOS-style delta encoding**: first offset absolute, then one byte per gap, escape for gaps > 254, 0 as terminator. 6502 fixups cluster, so average gaps are ~10-20 bytes - roughly halves the table.
- Sort ascending; coalesce adjacent lo/hi into one word entry.
- **Fold relocation into the copy pass** in `fork()`: merge-walk the sorted table against the copy loop and adjust before storing. One pass instead of two; memory traffic is the bottleneck.
- Order of magnitude at 4 MHz phi2: ~100-300 cycles per fixup via the bank-crossing `uget`/`uputc` path, so ~1500 fixups is ~0.1-0.5 s on top of the copy. Bank-granular placement drops this to near zero.

## 8. Test strategy

### 8.1 xa as encoding oracle

Same source through xa on the Mac and through the patched `as` on NEO; byte-compare. This catches every encoding error - including the JMP question - without hand-checking opcode tables. Build the corpus to cover all addressing modes, both accumulator/index widths, and every 65816 mnemonic in section 3.2.

### 8.2 Relocation round-trip

1. Link at A, B, C (three bases; C in a **different bank**).
2. Build the table from A, B.
3. Apply A -> C using the table.
4. **Byte-compare against the real C image. Must be identical.**

This single check catches misclassified fixups, false positives, missed bank bytes and size desync. Corpus must include `#<sym`, `#>sym`, a high-byte jump table, a 16-bit immediate at an odd offset, `MVN`/`MVP`, a far pointer, `.word sym` in data, and a symbol exactly on the 256 boundary.

### 8.3 Initial smoke test

Run this against the unpatched assembler to confirm the work list:

```text
        .65c816
        .a16
        .i16
        jsl $201234      ; expect: bad addressing mode
        jml $201000      ; expect: bad addressing mode
        lda $201234      ; expect: wrong size / bad mode
        lda [$80]        ; expect: syntax error
        lda [$80],y      ; expect: syntax error
        lda 4,s          ; expect: syntax error
        lda ($80,x)      ; works
        rep #$30         ; works, but does not set .a16/.i16
        rtl              ; works
```

### 8.4 Other tests

- `nm` / `osize` / map-file sanity on every build.
- Symbol truncation: two labels sharing the first 16 characters must be detected, not silently merged.
- Branch relaxation at the 8192-entry `reltab` limit.
- Library link order, given the disabled rescan.
- Ctrl-C and out-of-memory behaviour inside a FUZIX process.

## 9. Phased plan

| Phase | Deliverable | Acceptance criteria | Est. |
|---|---|---|---|
| 0 Baseline | Build `as`/`ld` for 65c816; measure with `osize`/`size`; check headroom with `chmem`; run the smoke test | Tool runs; footprint known; failures match section 8.3 | 0.5-1 d |
| 1 Encoding trust | Verify/correct JMP; stand up the xa oracle harness | Golden comparison runs end to end; JMP question settled | 1 d |
| 2 P0 modes | `s` register symbol; `[dp]`, `[dp],y`, `sr,s`, `(sr,s),y` | Stack-frame and indirect-long code assembles and matches xa | 2-3 d |
| 3 Width / DP hygiene | rep/sep tracking; no-coercion mode; `base[ZP]=0` | Operand widths follow M/X; identical sizes at two bases | 1-2 d |
| 4 Relocation | Normalise `-b` images; differ; typed fixup table; A,B->C test | Round-trip byte-identical, including across banks | 2-3 d |
| 5 P1 quality | `.align`; `-L` getopt; library rescan | Alignment honoured; link order no longer load-bearing | 1 d |
| 6 P2 far code (optional) | 3-byte emit; JML/JSL; `.long`; widen relocs | Far-call and far-pointer corpus matches xa | 2-4 d |
| 7 Docs / packaging | Markdown man page for marksman; examples; install rule | `man as` renders at 40 columns; package installs | 1 d |

Critical path 0 -> 1 -> 2 -> 4. Roughly **two weeks part-time** for P0 + P1; phase 6 is optional while multi-bank work stays in Calypsi.

## 10. Footprint and performance

Known static allocations, from the source:

| Item | Size |
|---|---|
| `as1-6502.c` `reltab[1024]` | 1 KB |
| `ld.c` `iobuf[512]` | 512 B |
| `ld.h` `symhash[NHASH=64]` | 128 B on a 16-bit target |
| `struct symbol` (ld) | ~26 B each on a 16-bit target (2 ptrs + name[16] + value + number + type + flags) |

**The symbol table is the memory risk.** 1000 symbols is roughly 26 KB before allocator overhead, which is significant in a 48 KB user space. Mitigations: keep `NAMELEN` at 16 (do not enable `OBJ_LONGNAME`), strip debug symbols (`-s`), and if necessary stream symbols rather than holding them all.

Text size is **to be measured in phase 0** - do not assume. The design targets 8-bit hosts, so it should fit, but confirm before committing. `cpp` must also fit if used as the macro front end.

Performance context: phi2 is 4 MHz maximum, and `in_reset` is asserted during any Teensy bus grant, so there is no transparent accelerator path. Assembly is file-based, which suits the FUZIX filesystem and the SD path.

## 11. Risks and open questions

| # | Item | Resolution |
|---|---|---|
| 1 | Does `ld -b` at two bases produce identical instruction sizes? | Phase 4 round-trip test proves it empirically |
| 2 | Actual text/data footprint of `as`, `ld`, `cpp` | Measure in phase 0; `chmem` to raise the heap |
| 3 | Symbol-table memory on large programs | Measure; strip, shorten names, or stream |
| 4 | JMP encoding - real bug or misreading? | Disassemble a two-instruction test in phase 1 |
| 5 | Does cc65c816 build `as`/`ld` unmodified? | Phase 0; expect C89-compatible source |
| 6 | NEO FUZIX process base and DP choice | Confirm `base[CODE]`; DP fixed at $0000 |
| 7 | 16-char symbol collisions | Add a diagnostic rather than silent truncation |
| 8 | Whether to accept ca65 `f:` / `a:` prefixes | Decide in phase 6; affects source portability |
| 9 | `COPYRIGHT.MWC` terms | Verify before publishing a fork |
| 10 | Branch relaxation not BRL-aware | Acceptable for single-bank code; revisit in phase 6 |

## 12. Licensing

| Component | Licence |
|---|---|
| FUZIX assembler / linker | carries `COPYRIGHT.MWC` (Mark Williams Company) - verify terms before redistributing a fork |
| Surrounding FUZIX tree | follows the FUZIX licence |
| xa (test oracle only) | GPLv2 - used as a separate host tool, not linked |
| NEO-original additions | choose to match the surrounding tree |

Using xa purely to generate golden binaries on the host does not impose its licence on the assembler.

## 13. Quick reference

### 13.1 Directives available today

```text
defb / .byte      defw / .word      defs / .blkb / .ds
defm / .ascii     org  / .org       equ  / .equ      export / .export
.code .data .bss .zp .discard .common .literal .commondata .buffers
.6502 .65c02 .65c816
.a8 .a16 .i8 .i16
@expr   force zero page / direct page
#<expr  low byte        #>expr  high byte
```

### 13.2 Linker options

```text
-b            absolute flat image (required for the two-base diff)
-r            keep relocation records (typed-fixup alternative)
-o name       output          -m name   map file
-C -D -B -Z   CODE / DATA / BSS / ZP base   (-b only)
-S -X         COMMON / DISCARD base        (-b only)
-f CLDBX      segment order    -A n      alignment
-s            strip            -t        verbose
-u sym        force undefined  -i        split I/D (not with -b)
```

### 13.3 Segment map

```text
0 ABSOLUTE   1 CODE   2 DATA   3 BSS    4 ZP
5 DISCARD    6 COMMON 7 LITERAL 8 COMMONDATA 9 BUFFERS
14 PCREL (pseudo)   15 UNKNOWN/any    OSEG = 14
```

