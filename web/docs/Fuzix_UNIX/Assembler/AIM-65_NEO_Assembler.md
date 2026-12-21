# AIM-65 NEO Assembler

**Native 65C816 assembler, linker, archiver, make, and object-inspection toolchain under FUZIX**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_Assembler.md |
| Revision | G |
| Date | 2026-12-21 |
| Target | AIM-65 NEO, W65C816 native mode, FUZIX v0.5 (`cpu-65c816-calypsi`) |
| Status | **Complete & Verified On-Target** (Phases 0–9 complete; `as`, `ld`, `ar`, `make`, `nm`, `osize`, `dumprelocs` + man pages installed) |
| Companion Doc | [AIM-65 NEO Assembler Programmer's Guide](AIM-65_NEO_Assembler_Programmers_Guide.md) |
| Scope | Full 65C816 ISA, all addressing modes, scoped & numeric local labels, `.macro`/`.endm` expansion with macro error context & opcode-shadow warning, `.rept`/`.endr`, conditional assembly (`.if`/`.ifdef`/`.ifndef`/`.else`/`.endif`), `.asciiz`, `.incbin`, `-I` include paths, logical banking (`.bank 0..15`), `.align`/`.include`, truncation collision & duplicate-symbol diagnostics, Bank 0 headroom reporting, `-l`/`-P`/`LDLIB` library resolution, direct `.a` inspection in `nm`/`osize`, native BSD `ar` & MWC `make` with `lib.a(member.o)` timestamps, FUZIX man pages, and single-pass NEO `0x80A8`/`0x5243` & `MB81` (`0x424D`) executable emission |
| Out of scope | Replacing Calypsi for kernel / ROM / bare-metal builds or linking Calypsi `.o` libraries |

---

## 1. Architecture & Final Measured Footprints

The native assembly toolchain lives in `fuzix/userland/asm/` (forked from FUZIX `Applications/assembler`, 3-clause BSD), paired with upstream BSD `Applications/ar/` and our patched Mark Williams Coherent `fuzix/userland/make/make.c`. All seven tools are built for AIM-65 NEO with Calypsi 65816 (`--core=65816 --code-model=large --data-model=large -O1 --no-cross-call`) via `fuzix/tools/build_userland.py`, with `/bin/as` promoted to a 2-bank `MB81` binary (giving it generous Bank 0 `malloc()` heap for large symbol tables, macros, and `.rept` blocks) and all other six tools fitting in a single 64 KiB user bank:

| Tool | Source Files | Native Binary Size | BSS | Bank Relocs | Man Page | Role |
|---|---|---:|---:|---:|---|---|
| `/bin/as` | `as0.c`, `as1-6502.c`, `as2.c`, `as3.c`, `as4.c`, `as6-6502.c` | 57,194 B (`MB81` +1 bank) | 0 B | 1,850 | `as(1)` | Native 65C816 assembler (`.65c816`, `.smart`, local labels, `.macro`, `.rept`, `.if`, `.asciiz`, `.incbin`, `-I`, `.bank 0..15`) |
| `/bin/ld` | `ld.c` | 39,440 B | 3,057 B | 1,402 | `ld(1)` | 24-bit linker (`0x80A8`/`0x5243`, `MB81` 0..15 banks, `-r`, `-l`/`-P`/`LDLIB`, BSD `#1/` `ar`, dup-sym check, headroom) |
| `/bin/ar` | `Applications/ar/*.c` (11 BSD modules) | 31,654 B | 9,902 B | 1,069 | `ar(1)` | Full BSD POSIX `!<arch>` static library archiver (`r`, `c`, `t`, `x`, `d`, `m`, `p`, `q`, `u`, `v`) |
| `/bin/make` | `fuzix/userland/make/make.c` (forked from MWC `make.c`) | 30,646 B | 3,803 B | 911 | `make(1)` | MWC `make` with `/usr/lib/makemacros`, `/usr/lib/makeactions`, and `lib.a(member.o)` archive timestamps |
| `/bin/nm` | `nm.c` | 16,348 B | 1,762 B | 402 | `nm(1)` | Object & `.a` archive symbol inspector (supports Banks 1–15 & BSD `#1/` members) |
| `/bin/osize` | `osize.c` | 14,196 B | 1,750 B | 304 | `osize(1)` | Object & `.a` archive segment size inspector (`A/T/D/B/Z/X/S/L/s/b/1..9/E..J`) |
| `/bin/dumprelocs` | `dumprelocs.c` | 13,450 B | 1,766 B | 398 | `dumprelocs(1)` | Relocation stream disassembler (3-byte, `REL_BANK`, and 5-bit Bank 1–15 relocs) |

---

## 2. Upstream Bugs Found, Compiler Workarounds & Integration Fixes

During bring-up, partial-link parity testing, archive/make integration, and Calypsi 16-bit `int` / 24-bit large-model compilation, 22 upstream bugs and integration hazards across FUZIX `Applications/assembler`, `Applications/util`, `Applications/ar`, `Applications/MWC/cmd`, and Calypsi `-O1` were identified and resolved:

| # | Component | Upstream Bug / Integration Issue | Fix Applied |
|---|---|---|---|
| 1 | `as6-6502.c` / `as1-6502.c` | **`JMP` opcodes corrupted:** `"jmp"` had base opcode `0x40` (`RTI` instead of `0x4C`), and `jmp (abs)` emitted `0x60` (`RTS` instead of `0x6C`). | Corrected `TJMP` base to `0x4C` and indirect `jmp (abs)` to `0x6C`; verified `jmp (abs,x)` (`0x7C`). |
| 2 | `as1-6502.c` | **`TCLASS1` `dp,y` folding hazard:** `dp,y` was silently folded into `abs,y` for ALU ops. | Restricted `dp,y` handling strictly to `TCLASS2Y` (`LDX`/`STX`). |
| 3 | `as1-6502.c` | **`.equ` stripped `.export` (`TPUBLIC`):** `sp->s_type &= ~(TMMODE|TPUBLIC)` cleared `TPUBLIC` whenever `.export sym` preceded `sym .equ val`, hiding exported constants from `ld`. | Changed to `sp->s_type &= ~TMMODE;` so `.export` is preserved across `.equ` / `=`. |
| 4 | `as0.c` / `as.h` | **Symbol clash with FUZIX `libc`:** Assembler error function `err()` collided with BSD `err()` in `libc.a`. | Renamed internal `err()` to `as_err()` across all assembler passes. |
| 5 | `ld.c` | **`io_read()` buffer offset corruption:** Incremented `iopos += len` instead of `iopos += n` on partial block reads spanning 512-byte boundaries. | Fixed to `iopos += n`. |
| 6 | `ld.c` | **`ld -r` (partial link) `o_segbase[]` corruption:** Only `o_segbase[0]` and `o_segbase[1]` were written (with `DATA`'s offset stored in `o_segbase[1]`), leaving `o_segbase[2..13] == 0`. | Emit all non-BSS segment streams (`0..OSEG-1`) in `!rawstream` mode with exact `hdr.o_segbase[i]` and `hdr.o_size[i]`. |
| 7 | `ld.c` | **`ld -r` segment base double-shifting & `ABSOLUTE` reloc corruption:** `order_segments()` concatenated `DATA`/`BSS` onto `CODE` during `-r`, and resolved `ABSOLUTE` symbols emitted illegal `REL_SIMPLE|0` records. | Skip `order_segments()` in `LD_RFLAG`; emit resolved `ABSOLUTE`/`REL_PCREL` values as quoted literal bytes (`target_put_quoted`). |
| 8 | `ld.c` | **`S_UNKNOWN` double-write & `S_PUBLIC` loss:** `relocate_stream()` fell through to `target_put()` after copying `S_UNKNOWN` payload bytes, and `find_alloc_symbol()` dropped `S_PUBLIC` when an earlier `S_UNKNOWN` ref was later defined. | Added `break;` after copying `S_UNKNOWN` bytes; propagated `(type & S_PUBLIC)` in `find_alloc_symbol()`; filtered local symbols in `write_symbols()` for `LD_RFLAG`. |
| 9 | `ld.c` | **16-bit `int` overflow & CLI/archive bugs:** `int nsym` compared against `65535` (tautological on 16-bit `int`), `-L` was missing from `getopt()`, and archive rescan was disabled (`while (0 && progress)`). | Widened `nsym` to `int32_t` (`<= 32767L`), added `L:` to `getopt()`, and enabled `while (progress)`. |
| 10 | `dumprelocs.c` | **Endianness & uninitialized variable bugs:** `reloc_symvalue()` hardcoded big-endian byte order and `reloc_word()` could return uninitialized `n` on `size == 3`. | Fixed `reloc_symvalue()` to use `reloc_word()` (respecting `bigendian`) and added 3-byte + `REL_BANK` decoding. |
| 11 | `osize.c` | **Missing segment labels & loop limit:** Printed `?` for `ZP` and higher segments (`"ATDB???????????U"`) and stopped at segment 8. | Updated segment table to `"ATDBZXSLsb1234?U"` and printed segments `8..OSEG-1` when non-zero. |
| 12 | `Applications/util/ar.c` vs `Applications/ar/` | **`util/ar.c` is a read-only `ar t` stub:** Upstream `Applications/util/ar.c` only implements `ar t` / `ar tv` listing and cannot create or modify `.a` archives. | Expanded `fuzix/Makefile` sparse-checkout to pull full 11-module BSD `Applications/ar/` and compiled `/bin/ar` (`ar rc`, `x`, `d`, `t`, `m`, `p`, `q`, `u`). |
| 13 | `make.c` (`path()`) | **Broken colon-list search & heap double-free in `path()`:** `MAKEPATH` is `"/opt/fcc/lib:/lib:/usr/lib"`, yet `path()` concatenated the entire colon-separated string as a single directory (`"/opt/fcc/lib:/lib:/usr/lib/makemacros"`) and failed to set `static char *pv = NULL` after `free(pv)`, causing both `cannot open makemacros` and a heap double-free. | Vendored `fuzix/userland/make/make.c` (`LOCAL:make/make.c`), split `p1` across `:` segments, nulled `pv` after `free()`, and populated NEO-tuned `/usr/lib/makemacros` + `/usr/lib/makeactions` in `mk_sdcard.py`. |
| 14 | `make.c` (`inpath()`) | **Skipped `"makefile"` argument, infinite varargs loop, `vp++` corruption & 24-bit sentinel width:** `inpath("makefile", "Makefile", NULL)` discarded its first fixed argument (`file`), looped forever (`for (vp = va_arg(...); vp != NULL;)`) when `Makefile` was absent, incremented `char *vp` (`vp++`) in its `SRCPATH` fallback loop, and passed an uncast 16-bit `NULL` sentinel to a Calypsi large-model variadic far-pointer parameter. | Rewrote `inpath()` to test `file` first, advance properly via `while ((vp = va_arg(ap, char *)) != NULL)`, and pass `(char *)NULL` as the variadic sentinel. |
| 15 | `make.c` (`die()`) | **Corrupt program-name prefix via `verrx()`:** `die()` called `verrx()`, printing uninitialized bytes before error messages under large-model `libc`. | Replaced `verrx()` in `die()` with `fprintf(stderr, "make: "); vfprintf(...);` matching `doerr()`. |
| 16 | `as0.c` (`cc65816 -O1`) | **Calypsi 5.19 `-O1` ICE (`ControlFlowOptimize.hs`):** Nested compound loop-exit conditions in `macro_invoke()` triggered a Haskell pattern-match crash in Calypsi's control-flow optimizer. | Factored `macro_scan_arg()`, `macro_trim_len()`, `macro_skip_ws()`, and `macro_read_pname()` into single-exit loops so `as0.c` compiles cleanly at `-O1`. |
| 17 | `ld.c` (`process_library()`) | **BSD `ar` extended member names (`#1/<len>`) & symbol-table entries unhandled:** BSD `Applications/ar` emits `#1/<len>` headers (followed by inline `<len>`-byte filenames) for `.o` names >15 chars (FUZIX allows 30-char names), and host `ar` tools may emit `__.SYMDEF` or `/` symbol tables; upstream `ld.c` fed those raw bytes into `load_object()`. | Decoded `#1/<len>` headers (advancing member payload offset by `extlen`) and skipped `__.SYMDEF`, `/`, `//`, and `.RANLIB` archive members in `process_library()`. |
| 18 | `as1-6502.c` / `as0.c` / `as2.c` | **Macro-generated labels clobbered `.local:` scope, >10-char local labels silently collided, and comments were macro-expanded:** Labels emitted inside macros bumped `local_scope_id`, breaking caller `.loop` references; `.XXXX.<name>` truncation bypassed `check_trunc_collision()`; `;` comments underwent `\1` substitution. | Guarded `local_scope_id++` with `if (!cur_line_is_macro)`, checked >10-char scoped local-label collisions via `check_trunc_collision()`, and halted macro substitution at unquoted `;` comments. |
| 19 | `Applications/ar/ar.c` | **BSD `ar` CLI audit (`getopt("abcdilmopqrTtuvx")`):** Unlike GNU `ar`, FUZIX's BSD `ar` does not accept `-s` (ranlib symbol index) because `ld(1)` scans members directly. | Audited `ar` options, documented `ar rc` (not `ar rcs`) in `ar(1)` and Programmer's Guide, and set `ARFLAGS = rc` in `/usr/lib/makemacros`. |
| 20 | `ld.c` (`find_alloc_symbol`) | **Duplicate global symbols printed a message but exited `0`:** Upstream `ld.c` printed `multiply defined.` to `stderr` without setting `err |= 1`, silently emitting a corrupt executable. | Added `err |= 1` and reported both defining object filenames (`first in X, again in Y`). |
| 21 | `ld.h` / `obj.h` | **Hardcoded `base[15]` & odd `OSEG` struct padding:** `struct object` hardcoded `uint32_t base[15]` instead of `base[OSEG]`, overflowing into `o->path` when `OSEG` expanded to 25; odd `uint16_t o_size[25]` risked host/target alignment skew before `o_symbase`. | Changed `ld.h` to `base[OSEG]` and added explicit `uint16_t o_pad` after `o_size[OSEG]` in `obj.h`. |
| 22 | `make.c` (`getmdate`) | **Archive-member timestamps disabled (`#if _I386`) and broken:** Upstream `getmdate()` had inverted `!strcmp(magic, ARMAG)`, 16-bit `atoi()` truncating Unix timestamps and sizes, missing `close(fd)`, no odd-byte padding, and no BSD `#1/<len>` / space-padded member names. | Rewrote `getmdate()` unconditionally for FUZIX using `memcmp`, `atol()`, odd-byte alignment, `close(fd)`, and BSD `#1/<len>` + space/`/`-trimmed member matching. |

---

## 3. Enhancements Implemented

### 3.1 Full 65C816 Assembler (`as`)
- **Default 65C816 + smart width tracking:** Defaults to `.65c816` (`OA_6502_65C02 | OA_6502_65C816` in `o_cpuflags`) and `.smart` mode, automatically tracking `REP #imm` / `SEP #imm` M/X flag changes (use `.6502`, `.65c02`, `.nosmart`, or explicit `.a8`/`.a16`/`.i8`/`.i16` as needed).
- **Complete 65C816 addressing modes:** Added `S` register, stack-relative (`sr,s`, `(sr,s),y`), direct-page indirect long (`[dp]`, `[dp],y`), 24-bit absolute long (`long`, `long,x`), `JSL long` (`0x22`), `JML long` (`0x5C`), `JML [abs]` (`0xDC`), `BRL`/`PER` 16-bit PC-relative range validation, and symbolic `MVN`/`MVP` bank operands.
- **Explicit operand-width prefixes & byte extractors:** `@expr` (DP 8-bit), `|expr` (abs 16-bit), `f:expr` (long 24-bit); `#<sym` (lo8), `#>sym` (hi8), `#^sym` / `^sym` (bank8 via `REL_BANK` `0x60`); `.long` / `defl` 3-byte far addresses; `.asciiz` / `.asciz` NUL-terminated strings.
- **Scoped & numeric local labels:**
  - *Scoped local labels (`.name:` / `.name`):* Mangled internally as `.<scope_hex>.<name>` where `<scope_hex>` increments at every non-local label outside macros, keeping `.loop` / `.done` private to each subroutine, preserving scope across macro invocations, catching undefined local labels on Pass 3, and rejecting >10-character intra-scope truncation collisions.
  - *Numeric reusable local labels (`0:`..`9:` with `0b`..`9b` / `0f`..`9f`):* Checked ahead of constant parsing only when followed by a single `b`/`B` or `f`/`F` token boundary—preserving multi-digit binary constants like `1010b` and `01b` while allowing arbitrary backward/forward short-branch targets.
- **Assembler macros (`.macro` / `.endm`) & macro error context:**
  - Supports named parameters (`\param`), positional parameters (`\1`..`\9`), macro name (`\0`), unique per-invocation serial IDs (`\@`), token-pasting separators (`\()`), quote/parenthesis/bracket-aware argument splitting, comment-safe expansion, and 8-level nesting (`MAX_MAC_DEPTH = 8`).
  - Errors triggered inside expanded macro lines report `file: line (in macro 'name'): ...` via `as_err()`.
- **Conditional assembly (`.if` / `.ifdef` / `.ifndef` / `.else` / `.endif`):**
  - Up to 16 nesting levels (`MAX_COND_DEPTH = 16`). Tracks per-pass symbol and macro definitions (`s_defpass` / `m->defpass`) so header include guards (`.ifndef FOO_INC` / `FOO_INC .equ 1` / `.endif`) behave identically across all four assembler passes.
- **Ergonomics, diagnostics & banking directives:** Widened `NINPUT` line buffer to 256 bytes, `-I <dir>` repeatable include search paths, `.align N`, nested `.include "file"` (up to 8 levels deep), `.incbin "file"[, offset[, count]]`, `.rept count`/`.endr` (nestable and usable inside macros), macro-shadows-opcode warnings, `.bank 0..15` / `.bank1`..`.bank15` using 5-bit `OSEG` slots `10..24` (`REL_SEG_HI = 0x40`), and 16-character global symbol truncation collision detection in `as2.c`.

### 3.2 24-Bit Linker & Direct NEO Executable Emitter (`ld`)
- **24-bit address space & library search:** Widened symbol values, segment bases, and `dot` to `uint32_t`, supporting 3-byte (`REL_SIZE = 3`) and `REL_BANK` (`0x60`) relocations across direct links, `ld -r` partial links, multi-pass `ar` archives (including BSD `#1/<len>` long member names and skipping `__.SYMDEF` / `/`), and Unix-style `-l<name>` library lookup searched across `-P <dir>`, colon-separated `LDLIB`, `/usr/lib`, and `/lib` (keeping `-L addr` for `LITERAL` segment placement).
- **Single-pass NEO `0x80A8` + `0x5243` output (default on AIM-65 NEO):** Links Bank 0 at `ENTRY_OFF = $011010` (`PROGLOAD = $1000` + 16-byte header) and `ZP = $0000` (overridable via `-C`, `-D`, `-B`, `-L`, `-Z`). Records every non-Bank-0 (`!= ABSOLUTE && != ZP`) bank byte into the `0x5243` trailer for `neo_reloc_user()` and `neo_fork_reloc()`.
- **Single-pass Multi-Bank `MB81` (`0x424D`) output, headroom & kernel cap parity:** Automatically engaged whenever `.bank 1..15` has content or `-R n` reserves pure-RAM heap banks. Sets `a_hints = 0x80 | (code_extra + ram_extra)`, emits the 8-byte `0x424D` header, `code_extra` x 8-byte bank descriptors, concatenated extra bank payloads, and 3-byte `((src_lb << 4) | dst_lb, off16)` relocation records. Verified directly against `fuzix/platform-neo/main.c` (`NEO_MB_RELOC_CAP = 1344U`, `4,032 B` in `u_page:$0040..$0FFF`): `execve()` applies every relocation while `fork()` replays up to 1,344 cached records; `ld -t` reports the exact count and warns with the exact missed-record delta if >1,344. Both `-m <mapfile>` and `-t` emit a `; NEO Bank 0:` size & headroom summary (bytes free to `$F000`) plus `; NEO MB81:` bank/relocation counts. Duplicate global definitions fail with `err |= 1` naming both `.o` files.
- **Legacy & raw modes preserved:** `-F` (legacy flat FUZIX), `-b` (raw absolute binary), `-r` (relocatable `.o`), `-N` (explicit NEO mode).

### 3.3 Native Archiver (`ar`) & Build Automation (`make`)
- **`/bin/ar`:** Full BSD POSIX `!<arch>` archiver built from upstream `Applications/ar/` supporting `ar rc`, `tv`, `x`, `d`, `m`, `p`, `q`, `u` and BSD `#1/<len>` filenames longer than 15 characters.
- **`/bin/make` + `/usr/lib/make{macros,actions}`:** Patched MWC `make` (audited for all varargs/large-model sites) with working `lib.a(member.o)` archive-member timestamp resolution (including BSD `#1/<len>` names), pre-configured with `SHELL = /bin/sh`, `RM = rm -f`, `AR = ar`, `ARFLAGS = rc`, `AS = as`, `LD = ld`, and `.s.o` (`$(AS) $(ASFLAGS)`) / `.c.o` suffix rules.
- **`/bin/nm` & `/bin/osize`:** Support direct inspection of POSIX/BSD `!<arch>` `.a` libraries (decoding `#1/<len>` member names and skipping `__.SYMDEF`) as well as all 15 extra logical banks (`1..9`, `E..J`).

---

## 4. Phased Implementation Plan (Completed)

| Phase | Deliverable | Acceptance Criteria | Status |
|---|---|---|---|
| **0. Baseline bring-up** | Vendor `as`/`ld`/`nm`/`osize`/`dumprelocs` into `fuzix/userland/asm/`; rename `err` -> `as_err`; wire into `build_userland.py` & `fuzix/Makefile` | All binaries compile and link in 1 bank with Calypsi 65816; exact footprints recorded | **Complete** |
| **1. Encoding trust** | Fix `TJMP` (`0x4C`/`0x6C`) and `TCLASS1` `dp,y`; eliminate third-party assembler build dependencies | 6502/65C02 baseline and `JMP` modes verified byte-for-byte in automated host tests | **Complete** |
| **2. Full 65C816 addressing & ISA** | Add `S` register; parse `sr,s`, `(sr,s),y`, `[dp]`, `[dp],y`, `long`, `long,x`; implement `JSL`, `JML`, `JML [abs]`, `#^sym`, `.long`, width prefixes, `REP`/`SEP` `.smart` tracking, `BRL`/`PER`/`PEA`/`PEI`/`MVN`/`MVP` | Complete 65C816 encoding corpus verified automatically in `test_host_65c816_isa_and_addressing_modes` | **Complete** |
| **3. 24-bit `obj.h` & multi-bank `as`/`ld`** | Widen `VALUE` / `base[]` / `dot` to `uint32_t`; add `.bank 0..4` (`OSEG` 10–13), `REL_BANK` (`0x60`), `size==3` relocs; fix `ld -r`, `-L`, archive rescan, `nm`/`osize`/`dumprelocs` | Multi-module `.o` files pass `nm`/`osize`/`dumprelocs`, `ld -r` matches direct link byte-for-byte, out-of-order `ar` archives link cleanly | **Complete** |
| **4. Direct NEO `0x80A8` / `MB81` emitter** | Single-pass `0x5243` (single-bank) and `0x424D` (`MB81` + `-R n`) emitters in `ld.c` | Host binary-format checks pass; single-bank and multi-bank programs assembled on FUZIX execute and survive `fork()` + `waitpid()` | **Complete** |
| **5. Polish & ergonomics** | Add `.align` and nested `.include`; default `as` to `.65c816` + `.smart`; NEO defaults (`ENTRY_OFF = $1010`, `ZP = $0000`); standalone Programmer's Guide | Self-contained multi-file assembly works on FUZIX; all 3 Programmer's Guide examples extract and execute on FUZIX | **Complete** |
| **6. Docs, diagnostics, man pages & packaging** | Add 16-char symbol truncation collision check in `as2.c`; write `as.1`, `ld.1`, `nm.1`, `osize.1`, `dumprelocs.1`; build FUZIX man corpus; add fast host + `@pytest.mark.slow` emulator tests | Fast host tests run in `make test`; `man` & `whatis` render on FUZIX; `make test-asm` passes | **Complete** |
| **7. Local labels, macros, native `ar` & `make`** | Add scoped (`.name:`) & numeric (`0:`..`9:`, `0b`/`0f`) local labels and `.macro`/`.endm` (`\1`..`\9`, named args, `\@`, `\()`) to `as`; build native BSD `/bin/ar` + patched MWC `/bin/make` + `/usr/lib/make{macros,actions}` + `ar.1`/`make.1` | Host + on-target FUZIX tests verify `make` + `ar` + `.macro` + local labels + `ld` end-to-end | **Complete** |
| **8. Conditional assembly, `.asciiz`, `-l`/`-P` & hardening** | Fix macro-label scope clobbering, >10-char local collisions, and `;` comment macro expansion; add `(in macro 'name')` diagnostics, `.asciiz`, `.if`/`.ifdef`/`.ifndef`/`.else`/`.endif`, `ld -l`/`-P`/`LDLIB`, BSD `#1/<len>` & `__.SYMDEF` archive support, verified `MB81` 1,344 cap, and `SHELL`/`RM`/`ARFLAGS` defaults | All 10 host + on-target FUZIX tests pass (`make test-asm`); man pages & docs regenerated | **Complete** |
| **9. `.incbin`, `.rept`, `-I`, `.bank 0..15`, archive tools & `make` timestamps** | Promote `as` to 2-bank `MB81`; add `-I`, `.incbin`, `.rept`/`.endr`, macro-shadow warning; expand `.bank 0..15` (`OSEG=25`, 5-bit `REL_SEG_HI`) across `as`/`ld`/`nm`/`osize`/`dumprelocs`; add `ld` dup-symbol error & Bank 0 headroom; add direct `.a` inspection to `nm`/`osize`; enable `lib.a(member.o)` timestamps in `make` | All 11 host + on-target FUZIX tests pass (`make test-asm`); man pages & docs regenerated | **Complete** |

---

## 5. Verification & Test Coverage

All 11 automated tests live in `tests/test_fuzix_asm_toolchain.py` (with zero external third-party assembler dependencies):

1. **Fast host suite (6 tests, runs under `make test` / `-m "not slow"`, < 5 s):**
  - `test_host_65c816_isa_and_addressing_modes`: byte-for-byte verification of 49 W65C816S instructions, addressing modes, prefixes, `REP`/`SEP` `.smart` tracking, `MVN`/`MVP`, `#<`/`#>`/`#^`, `.long`, and `.align`.
  - `test_host_0x5243_mb81_and_partial_link`: verifies `ld -r` parity, `0x80A8` + `0x5243` Bank-0 (`ZP`/`ABSOLUTE`) exclusion, `nm`/`osize`/`dumprelocs`, and `MB81` (`0x424D`) + `-R 1` + symbolic `MVN` 3-byte relocation records.
  - `test_host_archive_library_rescan`: verifies multi-pass POSIX `ar` archive resolution (`while (progress)`), BSD `#1/<len>` extended member names (>15 chars), `__.SYMDEF` skipping, `-P <dir> -l<name>`, and `LDLIB` lookup.
  - `test_host_local_labels_and_macros`: byte-for-byte verification of numeric local labels (`1:`/`1b`/`1f` alongside `1010b` binary literals), scoped `.loop:`/`.done:` isolation across functions and across macro-generated labels, comment-safe `.macro`/`.endm` expansion, `.asciiz`, and `.if`/`.ifdef`/`.ifndef`/`.else`/`.endif` (including header guards and nested conditionals).
  - `test_host_error_paths`: verifies 16-char global and >10-char scoped local truncation collisions, `sta #$12` invalid mode, `.6502` rejecting `jsl`, undefined linker symbol, `-l` missing library, Bank 0/extra bank overflows, undefined local labels (`.missing`, `9f`, `9b`), `(in macro 'name')` error context, duplicate/unterminated `.macro`, stray `.endm`, macro recursion overflow, and stray/duplicate/unterminated `.if`/`.else`/`.endif`.
  - `test_host_advanced_directives_and_15banks`: verifies `-I` search paths, `.incbin` (full and offset/count), nested `.rept`/`.endr` and `.rept 0`, macro-shadows-opcode warning, `.bank 10`/`.bank 15` 5-bit relocations across `as`/`ld -N`/`ld -r`/`nm`/`osize`/`dumprelocs`, duplicate global symbol link errors, `-m`/`-t` Bank 0 headroom, and `nm`/`osize` directly on BSD `#1/<len>` `.a` archives.
2. **On-target FUZIX emulator suite (5 `@pytest.mark.slow` tests, runs under `make test-asm` and `make test-full`):**
  - `test_native_65c816_asm_link_and_exec_on_fuzix`: runs `/bin/as`, `/bin/osize`, `/bin/nm`, `/bin/dumprelocs`, `/bin/ld -r`, `/bin/ld`, and `/bin/cmp` on the emulated W65C816S, executes in relocated Bank `03`, and verifies `REL_BANK` + `.long` + `[dp],y` + `write`/`_exit`.
  - `test_native_mb81_multibank_and_fork_on_fuzix`: assembles and links a `.include` + `.align` + `.bank 1` program natively on FUZIX, executes across Bank 0 and Bank 1, and verifies `fork()` + `waitpid()` with live `neo_exec_load_extra()` and `neo_fork_reloc()`.
  - `test_programmers_guide_examples_on_fuzix`: extracts all three examples directly from `AIM-65_NEO_Assembler_Programmers_Guide.md` and builds/runs them on FUZIX.
  - `test_fuzix_asm_man_pages_on_fuzix`: verifies `man as`, `man ld`, `man nm`, `man osize`, `man dumprelocs`, `man ar`, `man make`, and `whatis` render cleanly on FUZIX.
  - `test_native_make_ar_macros_and_local_labels_on_fuzix`: builds a multi-module static-library project on FUZIX via `/bin/make` (`libneo.a(long_string_helper.o)` archive-member timestamp rules, `.s.o` with `$(ASFLAGS)`, `$(ARFLAGS)`, `$(RM)`), `/bin/ar rc` with a >15-char `.o` member (BSD `#1/<len>`), 2-bank `MB81` `/bin/as -I inc` (`.ifndef` include guard, `.incbin`, `.asciiz`, `.rept`/`.endr`, `.macro`/`.endm`), `/bin/nm` & `/bin/osize` directly on `libneo.a`, and `/bin/ld -m map.txt -t -P . -lneo`, runs the linked binary, and verifies both `make -q` (`UTD=0`) and stale archive-member detection (`STALE=2`) after `touch`.
