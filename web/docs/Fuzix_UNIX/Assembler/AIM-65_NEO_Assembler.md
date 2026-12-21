# AIM-65 NEO Assembler

**A native 65C816 assembler and linker under FUZIX — validated decision and implementation plan**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_Assembler.md |
| Revision | B |
| Date | 2026-12-21 |
| Target | AIM-65 NEO, W65C816 native mode, FUZIX (`cpu-65c816-calypsi`) |
| Decision | Fork and extend FUZIX `Applications/assembler` (`as` / `ld`); use `xa` 2.4.1 (`-w` flat mode only) as a host encoding oracle |
| Scope | Full 65C816 ISA, all addressing modes, logical banking, and direct single-pass emission of AIM-65 NEO FUZIX single-bank (`0x80A8` / `0x5243`) and multi-bank (`MB81` `0x424D`) executables |
| Out of scope | Replacing Calypsi for kernel / ROM / bare-metal builds or linking Calypsi `.o` libraries |

---

## 1. Decision

| Role | Tool | Rationale (Validated Empirically) |
|---|---|---|
| **Native assembler & linker** | **Fork + extend FUZIX `as` / `ld`** (`Applications/assembler`) | Designed for 16-bit `int` targets (~5,340 LOC total); 3-clause BSD (`COPYRIGHT.MWC`); both `as` (`34,274 B`, ~19 KB free heap) and `ld` (`29,108 B`, ~25 KB free heap) already compile and link with Calypsi 65816 in **1 bank**; `obj.h` supports 1–4 byte relocation sizes and 14 segments, enabling clean single-pass emission of NEO `0x80A8` and `MB81` executables |
| **Host encoding oracle** | **`xa` 2.4.1 on macOS (`xa -w` flat mode only)** | Complete 65C816 instruction encoding for byte-comparing flat test corpora against patched `as`. **Do not use `ldo65`** (infinite-loops on 65C816 `SEGADDR` `0xc0` relocations) and **do not port `xa` to FUZIX** (see Section 4) |
| **Kernel / C userland / ROM** | **Calypsi 65816** (`cc65816` / `as65816` / `ln65816`) | Unchanged; builds the FUZIX kernel, `libc.a`, `as`, `ld`, and C userland via `fuzix/tools/build_userland.py` |
| **Rejected for on-target FUZIX** | `xa` + `ldo65`, ACME, WLA DX, 64tass, ca65/ld65, vasm, naken_asm, ORCA/M | See Section 4 |

**Headline finding:** Upstream FUZIX `as` is a 6502 assembler with an unfinished, untested 65C816 layer (even `JMP` is broken in upstream `as1-6502.c` / `as6-6502.c`). However, empirical testing with Calypsi 65816 showed that `xa` 2.4.1 cannot run cleanly under a 16-bit `int` / 16-bit `size_t` ABI and `ldo65` cannot link 65C816 24-bit relocations. Extending FUZIX `as` + `ld` with full 65C816 addressing, 24-bit/bank relocations, and a direct NEO FUZIX output writer is smaller, cleaner, and fits the actual NEO FUZIX kernel relocation model with zero host-side diffing.

---

## 2. AIM-65 NEO FUZIX Architecture & Relocation Model

### 2.1 Process address space and banking

From `AIM65_CPLD.v` and `fuzix/tools/build_userland.py`:

- Bank `$00` holds I/O (`io_region`) and kernel/emulation overlays; banks `$01..$1F` are clean, hole-free 64 KB SRAM banks.
- Every FUZIX user process starts at **`PROGLOAD = $1000`** with a 16-byte `0x80A8` header (`$1000..$100F`) and entry point **`ENTRY_OFF = $1010`**.
- Bank 0 (`$1010..$EFFF`) holds primary code, data, BSS, and user stack/heap (Calypsi C programs place `DirectPage` at `$0600..$06FF`; native assembly programs may use DP `$0000..$00FF` or `$0600..$06FF` as long as kernel/CRT conventions are respected).
- **Multi-bank userland is already first-class on AIM-65 NEO FUZIX.** Large programs (such as `ubasic` at 67 KB / `multibank(code+1)` and MicroPython) occupy contiguous physical banks `base_bank + lb` for logical banks `lb = 0..N`:
  - Logical bank `0`: primary image (`$1010..b0_bss_start`), Bank 0 BSS, and heap/stack.
  - Logical banks `1..num_code_extra`: extra far code / far read-only / far initialized data banks (`$0000..$FFEF`), loaded from the binary.
  - Logical banks `num_code_extra+1..code_extra`: extra zero-initialized far BSS banks (0 bytes on disk, zeroed on `exec`).
  - Logical banks `code_extra+1..total_extra`: pure RAM heap/GC banks (0 bytes on disk, zeroed on `exec`).

### 2.2 Bank-byte-only relocation (actual kernel format)

Verified directly in `fuzix/tools/build_userland.py` and `fuzix/platform-neo/main.c` / `fuzix/platform-neo/tricks.s`:

**AIM-65 NEO FUZIX never relocates 16-bit offsets.** Every logical bank `lb` is always loaded at the exact same 16-bit addresses inside physical bank `base_bank + lb`. Only **bank bytes** (`JSL`, `JML`, 24-bit `LDA/STA long`, `long,X`, `.long` far pointers, `#^sym` bank immediates, and `MVN`/`MVP` bank operands) change when a process loads at a different `base_bank` or is duplicated by `fork()`.

The kernel loader (`neo_reloc_user`) and fork path (`neo_fork_reloc`) consume two binary formats:

1. **Single-bank `0x80A8` binary (`0x5243` trailer):**
   - 16-byte `0x80A8` header at `$1000..$100F`.
   - Bank 0 code + data payload (`$1010..`), padded up to `bss_start`.
   - Relocation trailer placed immediately before `bss_start`:
     ```text
     uint16_t reloc_off[count]   /* Bank 0 offsets ($1010..$EFFF) of bank bytes */
     uint16_t data_start         /* Start of DATA in Bank 0 */
     uint16_t count              /* Number of bank-byte relocations */
     uint16_t magic = 0x5243     /* 'CR' */
     ```
   - Every listed byte is linked assuming Bank 0 = logical bank `0` (or `base_bank = 1` as in `build_userland.py`) and patched to the assigned physical `base_bank` at `exec()` and `fork()`.

2. **Multi-bank `0x80A8` + `MB81` binary (`0x424D` extension trailer):**
   - 16-byte `0x80A8` header + Bank 0 payload (`$1010..b0_bss_start`).
   - 8-byte `MB81` header (`<HBBHH`):
     ```text
     uint16_t magic         = 0x424D   /* 'MB' */
     uint8_t  code_extra               /* extra loaded code/data banks + extra BSS banks */
     uint8_t  num_ram_extra            /* extra pure-RAM heap banks */
     uint16_t reloc_count              /* total 3-byte bank relocation entries */
     uint16_t reserved      = 0
     ```
   - `code_extra` x 8-byte bank descriptors (`<HHHH`):
     `(load_off, payload_len, bss_start, bss_len)` for logical banks `1..code_extra`.
   - Concatenated raw payloads for populated extra banks (`1..num_code_extra`).
   - `reloc_count` x 3-byte relocation records (`<BH`):
     ```text
     uint8_t  banks   = ((src_lb & 0x0F) << 4) | (dst_lb & 0x0F)
     uint16_t offset  /* 16-bit offset of bank byte inside logical bank src_lb */
     ```
   - On `exec()`, `fuzix/platform-neo/main.c` patches each byte at `(base_bank + src_lb):offset` to `base_bank + dst_lb`, and caches up to `NEO_MB_RELOC_CAP = 1344` entries (4,032 B in `u_page:$0040..$0FFF`) so `neo_fork_reloc` patches child processes directly in RAM without re-reading disk.

### 2.3 Why single-pass linker emission replaces two-link diffing

`build_userland.py` uses two-link diffing (Bank 1 vs. Bank 2, or Base Bank `0x01` vs. `0x11`) **only** because Calypsi's host linker (`ln65816`) does not expose a relocation table in Intel HEX output.

When we control `as` and `ld` natively on FUZIX:

- **Two-link diffing is unnecessary and brittle:** A 16-bit `ld -b` cannot express a `$010000` bank delta, and byte-diffing cannot reliably distinguish `#>sym`, `#^sym`, carry-affected bytes, or `MVN`/`MVP` operands.
- **Direct typed relocations in `ld` are exact:** `as` records every 24-bit address (`REL_SIZE=3`) and explicit bank-byte reference (`REL_BANK` for `#^sym` and symbolic `MVN`/`MVP` operands). During a single link pass, `ld` resolves all 16-bit intra-bank offsets statically and emits the exact `(src_lb, dst_lb, offset)` bank-byte table directly into the `0x5243` or `0x424D` trailer.

---

## 3. Verified Assessment of Upstream FUZIX `Applications/assembler`

Source inspected directly from upstream `FUZIX/Applications/assembler` (commit snapshot fetched in `/tmp/asm_eval/fuzix-asm`):

### 3.1 Codebase & build baseline (Calypsi 65816)

| Component | Source LOC | Calypsi 65816 (`--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`) |
|---|---|---|
| `as` (`as0/1/2/3/4/6-6502.c`, `as.h`) | 3,770 | **Compiles and links in 1 bank** (renaming `err()` -> `as_err()` to avoid `libc` `err.o`): `34,274 B` on disk, `img_end = 38,370`, `bss = 3,706 B`, `brk_init = 42,076`, `1,115` relocs (~19 KB free heap in Bank 0). |
| `ld` (`ld.c`, `ld.h`, `obj.h`) | 1,570 | **Compiles and links unmodified in 1 bank:** `29,108 B` on disk, `img_end = 33,204`, `bss = 2,600 B`, `brk_init = 35,804`, `1,006` relocs (~25 KB free heap in Bank 0). |
| Utilities (`nm.c`, `osize.c`, `dumprelocs.c`) | ~600 | Small single-bank utilities sharing `obj.h`. |

`Makefile.65c816` builds `as1-6502.c` + `as6-6502.c` with `-DTARGET_6502`; CPU defaults to `CPU_6502` on each pass unless `.65c816` is specified (for AIM-65 NEO, default to `CPU_65C816` or add `-m65816` / default `cputype = CPU_65C816`).

### 3.2 Confirmed upstream bugs and 65C816 gaps

| Category | Verified Finding in Upstream Source |
|---|---|
| **Confirmed `JMP` bug** | `as6-6502.c` L60 defines `"jmp"` with base opcode **`0x40`** (`RTI`, should be **`0x4C`**), and `as1-6502.c` L526 emits **`0x60`** (`RTS`, should be **`0x6C`**) for `jmp (abs)`. `jmp (abs,x)` correctly emits `0x7C`. |
| **Hard-errored far jumps/calls** | `as1-6502.c` L849–854: `case TJML:` (`0x5C`) and `case TLONG:` (`0x22`, `jsl`) call `qerr(BADMODE)`. `JML [abs]` (`0xDC`) is also unimplemented. |
| **Missing 24-bit operand path** | `size == 3` triggers `aerr(BADMODE)`. No 3-byte output helper, no 24-bit address syntax, no `#^sym` bank-byte operator, and no `.long` / `defl` 3-byte data directive. |
| **Unreachable addressing modes** | `as1-6502.c` already has executor cases for `TZP_INDL` (`[dp]`), `TZPYL_IND` (`[dp],y`), `TSR` (`sr,s`), `TSRY_IND` (`(sr,s),y`), `TABSL` (`long`), and `TALX_IND` (`long,x`), **but `getaddr()` never parses `[` or `,s` or 24-bit prefixes**, and `as6-6502.c` has no `s` register symbol. |
| **`dp,y` folding hazard** | `TCLASS1` folds `dp,y` into `abs,y` (only valid on 6502/65816 for `LDX`/`STX`, not ALU ops). |
| **Width tracking** | `.a8`/`.a16`/`.i8`/`.i16` exist, but `REP`/`SEP` do not automatically update `acc_size`/`idx_size`. |
| **Branch relaxation & `BRL`/`PER`** | Out-of-range `Bcc` relaxes via 6502 `B!cc + JMP` (5 B) rather than `BRL`; `BRL`/`PER` lack range validation. |
| **Object & linker limits** | `obj.h` has `REL_SIZE` (1–4 bytes) and `OSEG = 14` (slots `0..9` used, `10..13` unused), **but** `struct symbol.value` and `ld.c`'s `base[]`/`dot` are `uint16_t`, `relocate_stream()` rejects `size > 2`, and there is no `REL_BANK` relocation type or NEO `0x80A8`/`MB81` output mode. |
| **Linker rough edges** | `base[CODE] = 0x0100` / `base[ZP] = 0x28` are hardcoded for another board (NEO uses `ENTRY_OFF = 0x1010`, `ZP = 0x0000` or `0x0600`); `-L` is missing from `getopt`; library rescan is disabled (`while (0 && progress)`). |
| **Missing convenience directives** | No `.align`, `.include`, or macros. (FUZIX `cpp` can preprocess macros/includes, and lightweight `.align` + `.include` can be added directly to `as`.) |

---

## 4. Alternatives Evaluated (Measured Results)

| Candidate | Language | 65816 / Banking | Empirical Result & Verdict |
|---|---|---|---|
| **FUZIX `as` + `ld`** | C89 (3-clause BSD) | Partial in upstream; clean to extend | **Selected.** 16-bit `int` clean, `ld` links in 1 bank (`29,108 B`), direct NEO `0x80A8`/`MB81` emitter replaces diffing. |
| **`xa` 2.4.1 + `ldo65`** | ANSI C (GPLv2) | `xa -w` complete; `ldo65` broken for 65816 | **Host encoding oracle only (`xa -w` flat mode).** Rejected for on-target FUZIX after Calypsi build testing: (1) widespread `>> 16` / `<< 16` shifts on 16-bit `int` break 24-bit addresses; (2) `malloc(TMPMEM)` (`2000000L`) truncates to `33,920 B` on 16-bit `size_t`; (3) `xa` overflowed 2 banks (`multibank(code+1)`) by `0x5BE8` (~23.5 KB -> ~116 KB+ before heap); (4) **`ldo65` hangs in an infinite loop** on `SEGADDR` (`0xc0`) relocations (`ldo65.c:1315`) and only supports 4 fixed `o65` segments (`text`/`data`/`bss`/`zero`), not multi-bank NEO layout. |
| **WLA DX** (`wla-65816` + `wlalink`) | ANSI C (GPLv2) | Strong `.BANK`/`.SECTION` model | **Rejected for on-target FUZIX.** Significantly heavier runtime memory and codebase complexity than `xa` (which already overflowed 2 banks); keep only as a host-side option if bare-metal ROM assembly is ever wanted. |
| **vasm** | ANSI C | Complete 65816 | **Rejected on licensing.** Non-commercial / forbids distributing modified versions. |
| **64tass** | C (GPLv2) | Most complete | **Rejected.** Heavy host-oriented dynamic memory usage and 32-bit `int` assumptions. |
| **ca65 / ld65** | C (zlib) | Complete | **Rejected.** Heavy 32-bit host assumptions; large linker runtime. |
| **ACME** | C | Limited 65816 | **Rejected.** Flat binary only, no linker, incomplete 65816 support. |
| **naken_asm** | C++ | Complete | **Rejected.** `asm/65816.cpp` is C++ — Calypsi `cc65816` is C-only. |
| **ORCA/M, APW, Merlin 128** | 65816 asm | Native | **Rejected.** Assembler source code not publicly released. |

---

## 5. Architecture & Technical Design

### 5.1 Repository layout & build integration

Vendor the forked assembler directly in the FUZIX userland tree (matching `fuzix/userland/ubasic/`):

```text
fuzix/userland/asm/
  as.h obj.h ld.h                    # widened 24-bit/bank object & linker definitions
  as0.c as2.c as3.c as4.c            # common passes (err -> as_err, .align, .include, .bank)
  as1-6502.c as6-6502.c              # full 65C816 parser, width tracker & 24-bit emitter
  ld.c                               # widened 24-bit linker + direct NEO 0x80A8 / MB81 writer
  nm.c osize.c dumprelocs.c          # object inspection tools
fuzix/man/src/man1/
  as.1 ld.1                          # marksman man pages (80x24 NEO-MUX TTY)
tests/
  test_fuzix_asm.py                  # host xa oracle + 65816 FUZIX exec/multibank/fork tests
```

Build integration (matching existing FUZIX userland):

- Register `as`, `ld`, `nm`, `osize` in `fuzix/tools/build_userland.py` (single-bank if they fit comfortably with >= 20 KB heap headroom, or `multibank(code+1)` if `as` needs extra code/heap room).
- Add `$(wildcard userland/asm/*.c userland/asm/*.h)` to `USER_SRCS` in `fuzix/Makefile`.
- Install into `/bin` via `fuzix/tools/mk_sdcard.py`.
- Compile man pages via `fuzix/man/tools/build_corpus.py --marksman-bin build/host_marksman`.

### 5.2 Complete 65C816 ISA, addressing modes, and syntax

1. **Bug fixes & register table (`as6-6502.c`, `as1-6502.c`):**
   - Fix `jmp` base opcode (`0x40` -> `0x4C`) and `jmp (abs)` (`0x60` -> `0x6C`); verify `jmp (abs,x)` (`0x7C`).
   - Add `s` register token (`TBR`, value `S`) alongside `a`, `x`, `y`.
   - Fix `TCLASS1` so `dp,y` is not silently folded into `abs,y` for non-`LDX`/`STX` instructions.
   - Default CPU mode to `CPU_65C816` (preserving `.6502` / `.65c02` / `.65c816` directives).

2. **Full 65C816 addressing modes in `getaddr()` (`as1-6502.c`):**
   - Stack-relative: `sr,s` (`TSR`) and `(sr,s),y` (`TSRY_IND`).
   - Direct-page indirect long: `[dp]` (`TZP_INDL`) and `[dp],y` (`TZPYL_IND`).
   - Absolute long: `long` (`TABSL`) and `long,x` (`TALX_IND`), plus 24-bit `JSL long` (`0x22`), `JML long` (`0x5C`), and `JML [abs]` (`0xDC`).
   - Explicit operand-width prefixes (avoiding any ambiguity between 8/16/24-bit modes):
     - `@expr` or `<expr` (in operand position): force 8-bit direct page.
     - `|expr` (or `!expr`): force 16-bit absolute (suppresses ZP coercion).
     - `f:expr` (or auto-promote when target is in a different logical bank or absolute value > `$FFFF`): force 24-bit long.
   - Unary byte-extraction operators (for immediates and data directives):
     - `#<sym` — low byte (bits 0..7)
     - `#>sym` — high byte (bits 8..15)
     - `#^sym` — **bank byte (bits 16..23)**, emitting a `REL_BANK` relocation when `sym` is relocatable.

3. **M/X width tracking, directives, and `MVN`/`MVP`:**
   - Track `REP #imm` / `SEP #imm` automatically when `#imm` is a known constant (updating `acc_size` for bit `$20` and `idx_size` for bit `$10`), while keeping `.a8`, `.a16`, `.i8`, `.i16` as explicit overrides (needed at subroutine entry points and jump targets).
   - Add `.long` / `defl` (3-byte little-endian far address emitting `REL_SIZE=3`), `.align N`, and `.include "file"`.
   - Support symbolic bank arguments in `MVN` and `MVP` (emitting `REL_BANK` relocations for symbolic operands, or raw literal bytes for constants; document source vs. opcode byte order clearly and verify against `xa -w`).
   - Validate `BRL` / `PER` 16-bit signed PC-relative displacements and allow `BRL` relaxation in `.65c816` mode.

### 5.3 Multi-bank object format (`obj.h`) and linker (`ld.c`)

To support AIM-65 NEO banking cleanly without bloating `as` or `ld`:

1. **Logical bank model in assembly source:**
   - Bank 0 (default): `.code` (loaded at `$1010`), `.data`, `.bss`, `.zp` (default base `$0000`, configurable via `-Z`), `.literal`.
   - Extra logical banks `1..7` (expandable up to 15):
     - `.bank N` (or `.code1`..`.code7` / `.far1`..`.far7`) switches code/far-data emission to logical bank `N` (loaded at `$0000..$FFEF`).
     - `.farbss N` declares zero-initialized BSS in extra logical bank `N` (0 bytes on disk, zeroed by `exec()`).
     - Linker option `-R n` reserves `n` pure-RAM heap banks (`num_ram_extra`) in the `MB81` header.

2. **Widened NEO 24-bit object format (`MAGIC_OBJ_816 = 0x3D1C`):**
   - Widen `struct symbol.value` and `ld`'s segment `base[]` / `dot` from `uint16_t` to `uint32_t` (storing `(logical_bank << 16) | offset_16`).
   - Add `uint8_t o_bank[OSEG]` in `struct objhdr` so every segment carries its logical bank ID `0..15`.
   - Extend `REL_SPECIAL` in `obj.h` with **`REL_BANK` (`0x60`)**: emits 1 byte containing the target symbol/segment's logical bank and instructs `ld` to record a NEO bank relocation `(src_lb, dst_lb, offset)`.
   - Enable **`size == 3` (`REL_SIZE = 2 << 4`)** in `as` and `ld.c`'s `relocate_stream()` / `target_get()` / `target_put()`:
     - Writes resolved 16-bit offset into bytes `[off, off+1]`.
     - Writes logical bank `dst_lb` into byte `[off+2]`.
     - Records a NEO bank relocation `(src_lb, dst_lb, off + 2)` when target is non-`ABSOLUTE`.

3. **Direct single-pass NEO executable writer in `ld` (default on NEO):**
   - **Pass 1 (size & placement):** Computes Bank 0 `CODE` (`$1010..`), `DATA`, `LITERAL`, `BSS`, `ZP`, plus every used extra bank `1..code_extra` (`$0000..`). Verifies no segment overflows `$EFFF` (Bank 0) or `$FFEF` (extra banks).
   - **Pass 2 (relocate & collect bank fixups):** Resolves all intra-bank 8/16-bit relocations statically; collects every `REL_BANK` and `size==3` bank byte into a flat list of `(src_lb, dst_lb, off)`.
   - **Output selection:**
     - If `code_extra == 0 && num_ram_extra == 0`: emits a **single-bank `0x80A8` binary** with the `0x5243` trailer (verifying `src_lb == 0 && dst_lb == 0` for all relocs).
     - Otherwise: emits a **multi-bank `0x80A8` + `MB81` (`0x424D`) binary** with bank descriptors, extra payloads, and 3-byte `((src_lb << 4) | dst_lb, off)` records. Warns if `reloc_count > 1344` (`NEO_MB_RELOC_CAP`) so authors know when `fork()` falls back to disk re-read.
   - **Linker cleanups:** Fix `-L` in `getopt`, re-enable archive library rescan (`while (progress)`), and emit a diagnostic on 16-char symbol truncation collisions rather than silently merging symbols.

---

## 6. Test & Verification Strategy

### 6.1 Host `xa` 2.4.1 encoding oracle (flat mode only)

Assemble a comprehensive 65C816 instruction corpus with both host-compiled `as` and `xa -w` (flat binary output — never `ldo65`), and byte-compare:

- Every 65C816 opcode and addressing mode (`sr,s`, `(sr,s),y`, `[dp]`, `[dp],y`, `long`, `long,x`, `JSL`, `JML`, `JML [abs]`, `JMP abs`, `JMP (abs)`, `JMP (abs,x)`, `BRL`, `PER`, `PEA`, `PEI`, `MVN`, `MVP`).
- 8-bit vs. 16-bit accumulator/index immediates driven by both `.a8/.a16/.i8/.i16` and `REP`/`SEP` tracking.
- Explicit width prefixes (`@dp`, `|abs`, `f:long`) and byte extractors (`#<sym`, `#>sym`, `#^sym`).

### 6.2 Relocation & binary-format unit tests (host)

- Verify single-bank `0x80A8` (`0x5243`) header, `data_start`, relocation offset list, and padding match `build_userland.py` byte-for-byte.
- Verify multi-bank `0x80A8` + `MB81` (`0x424D`) header, bank descriptors, extra payloads, and `(src_lb, dst_lb, off)` records across:
  - Bank 0 `JSL` -> Bank 1 (`src_lb=0, dst_lb=1`)
  - Bank 1 `JML` -> Bank 0 (`src_lb=1, dst_lb=0`)
  - Bank 0 `LDA long` / `LDA long,x` -> Bank 1 far table
  - `.long far_sym` pointer table + `[dp],y` indirect-long read
  - `LDA #^far_sym` + `PHA` + `PLB`
  - `MVN`/`MVP` with symbolic bank operands
  - `ABSOLUTE` 24-bit hardware addresses (e.g., `$00A000` I/O) producing **zero** bank relocations.

### 6.3 End-to-end 65816 FUZIX emulator tests (`tests/test_fuzix_asm.py`)

Run inside the real 65816 FUZIX emulator (like `tests/test_fuzix_ubasic.py`):

1. **Single-bank native workflow:** On FUZIX, assemble a program with `/bin/as`, link with `/bin/ld`, run it, and verify FUZIX syscalls (`write`/`_exit`) and stdout.
2. **Multi-bank native workflow + `fork()` relocation test:** On FUZIX, assemble and link a 2-bank (`Bank 0` + `Bank 1`) program that calls `JSL` into Bank 1, reads far data via `LDA long,x` and `[dp],y`, copies a string across banks with `MVN`, and calls `fork()` so both parent and child execute the relocated Bank 1 code (`neo_reloc_user` + `neo_fork_reloc`) and print distinct verified outputs.
3. **Diagnostic & robustness checks:** Symbol truncation collision error, invalid addressing mode error, `nm` / `osize` output sanity, and `Ctrl-C` clean exit.

---

## 7. Phased Implementation Plan

| Phase | Deliverable | Acceptance Criteria | Est. |
|---|---|---|---|
| **0. Baseline bring-up** | Vendor `as`/`ld`/`nm`/`osize`/`dumprelocs` into `fuzix/userland/asm/`; rename `err` -> `as_err`; wire into `build_userland.py` & `fuzix/Makefile` | All binaries compile, link, and boot-run on 65816 FUZIX; exact Bank 0 / multibank footprints recorded | 0.5–1 d |
| **1. Encoding trust & `xa` oracle** | Fix `TJMP` (`0x4C`/`0x6C`); fix `TCLASS1` `dp,y`; stand up host `xa -w` byte-compare test harness | 6502/65C02 baseline and `JMP` modes match `xa -w` byte-for-byte | 1 d |
| **2. Full 65C816 addressing & ISA** | Add `S` register; parse `sr,s`, `(sr,s),y`, `[dp]`, `[dp],y`, `long`, `long,x`; implement `JSL`, `JML`, `JML [abs]`, `#^sym`, `.long`, width prefixes, `REP`/`SEP` tracking, `BRL` range/relaxation | Complete 65C816 corpus matches `xa -w` byte-for-byte on host and 65816 | 3–4 d |
| **3. 24-bit `obj.h` & multi-bank `as`/`ld`** | Widen `obj.h`/`ld.h`/`ld.c` values to `uint32_t` (`bank<<16 \| off`); add `.bank N` / `.farbss N`, `REL_BANK`, `size==3` relocs; fix `-L` & library rescan; add truncation collision check | Multi-module, multi-bank `.o` files assemble, inspect cleanly with `nm`/`dumprelocs`, and link without error | 2–3 d |
| **4. Direct NEO `0x80A8` / `MB81` emitter** | Implement single-pass `0x5243` (single-bank) and `0x424D` (`MB81`) output writer in `ld.c` | Host binary-format tests pass; single-bank and multi-bank programs assembled on FUZIX execute and survive `fork()` in `tests/test_fuzix_asm.py` | 2–3 d |
| **5. Polish & ergonomics** | Add `.align` and `.include`; default `as` to `.65c816` with NEO defaults (`ENTRY_OFF = $1010`, `ZP = $0000`) | Self-contained multi-file assembly works on FUZIX without needing `cpp` for simple includes | 1–2 d |
| **6. Docs, examples & packaging** | Write `fuzix/man/src/man1/as.1` and `ld.1`; add runnable single-bank & multi-bank examples; wire `test-asm` target in `Makefile` | `man as` / `man ld` render cleanly at 80x24; `make fuzix` and `pytest tests/test_fuzix_asm.py` pass | 1 d |

**Total estimate:** ~10–14 days part-time for the complete, banked, native 65C816 toolchain.

---

## 8. Risks & Mitigations

| # | Risk | Mitigation |
|---|---|---|
| 1 | **`as` binary size + symbol-table heap in Bank 0** | Measure exact footprint in Phase 0; if `as` leaves < 20 KB heap in Bank 0, link `as` as `multibank(code+1)` (already supported by `build_userland.py`), freeing almost all of Bank 0 for symbols and buffers. Keep `NAMELEN = 16` by default. |
| 2 | **16-bit `int` arithmetic bugs when adding 24-bit addresses to `as`/`ld`** | Use explicit `uint32_t` / `int32_t` for every address, displacement, and relocation calculation (`#include <stdint.h>`); compile host tests with `-Wall -Wextra` and verify Calypsi emits zero `-Wshift-count-overflow` warnings. |
| 3 | **Exceeding `NEO_MB_RELOC_CAP` (1,344) in large multi-bank binaries** | `ld` prints relocation count (and warns if > 1,344); `fuzix/platform-neo/main.c` handles overflow safely, and keeping most code intra-bank keeps bank-byte relocations very small (only far calls/pointers/tables). |
| 4 | **`MVN`/`MVP` operand order confusion** | Hardware opcode encodes `dst_bank, src_bank`, whereas WDC syntax writes `src_bank, dst_bank`. Document the exact convention clearly in `as.1` and test byte-for-byte against `xa -w`. |
| 5 | **Silent 16-char symbol truncation** | Emit an error or warning in `as` when two distinct identifiers collide in their first `NAMELEN` characters. |
| 6 | **16-bit `o_size` overflow if a single bank exceeds 64 KB** | Keep strict per-bank bounds check (`$1010..$EFFF` in Bank 0, `$0000..$FFEF` in extra banks) in `ld` with clear overflow diagnostics. |

---

## 9. Quick Reference (Target NEO Syntax & Linker Options)

### 9.1 Directives & addressing syntax (post-Phase 5)

```text
CPU & widths:     .65c816 (default)  .65c02  .6502  .a8  .a16  .i8  .i16
                  (REP/SEP with constant immediate auto-tracks M/X)
Segments/banks:   .code  .data  .bss  .zp  .literal  .bank N  .farbss N
Data & layout:    .byte/defb  .word/defw  .long/defl  .ascii/defm  .ds/defs  .align  .org
Symbols & files:  .equ/equ  .export/export  .include "file"
Width prefixes:   @expr (DP 8-bit)   |expr (abs 16-bit)   f:expr (long 24-bit)
Byte extractors:  #<expr (lo8)       #>expr (hi8)         #^expr (bank8 -> REL_BANK)
65C816 modes:     sr,s   (sr,s),y   [dp]   [dp],y   long   long,x   (abs,x)   [abs]
```

### 9.2 Target `ld` options

```text
-o file       output binary (default: NEO 0x80A8 single-bank or MB81 multi-bank)
-b            raw flat binary output (no NEO header/reloc trailer)
-r            relocatable object output
-m file       link map (prints bank:offset %02X:%04X)
-C / -D / -B / -Z addr   override Bank 0 CODE/DATA/BSS/ZP base
-R n          reserve n extra pure-RAM heap banks in MB81 header
-s            strip symbol table
-t            verbose diagnostics (prints bank layout and relocation count)
```
