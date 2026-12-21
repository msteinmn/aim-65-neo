# AIM-65 NEO Assembler Programmer's Guide

**Complete reference for native 65C816 assembly programming under FUZIX on the AIM-65 NEO**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_Assembler_Programmers_Guide.md |
| Revision | E |
| Date | 2026-12-21 |
| Tools | `/bin/as`, `/bin/ld`, `/bin/ar`, `/bin/make`, `/bin/nm`, `/bin/osize`, `/bin/dumprelocs` |
| Target | W65C816S native mode, FUZIX v0.5 (`0x80A8` single-bank & `MB81` multi-bank) |

---

## 1. Quick Start on FUZIX

Every AIM-65 NEO FUZIX SD image includes the native 65C816 toolchain in `/bin`:

```sh
as hello.s                  # produces hello.o (defaults to .65c816 and .smart)
ld -o hello hello.o         # produces runnable NEO 0x80A8 binary with 0x5243 relocs
./hello                     # executes directly under FUZIX
```

For multi-file projects:

```sh
as main.s
as util.s
ld -m app.map -o app main.o util.o
# Package a static library with ar, or partial-link with ld -r:
ar rc libutil.a util.o
ld -o app main.o libutil.a
```

Or automate builds natively with `/bin/make` (using `/usr/lib/makemacros` and `/usr/lib/makeactions` `.s.o` implicit rules):

```makefile
# Makefile
app: main.o libutil.a
	ld -o app main.o libutil.a
libutil.a: util.o
	ar rc libutil.a util.o
```

---


> **On-target docs & symbol length:** Run `man as`, `man ld`, `man ar`, `man make`, `man nm`, `man osize`, or `man dumprelocs` directly on FUZIX. Identifiers are significant to 16 characters; distinct names colliding in their first 16 characters fail assembly with a truncation collision error.

## 2. Command-Line Options

### 2.1 Assembler (`as`)

```text
as [-I dir]... [-o object.o] [-l listing.lst] source.s
```

| Option | Description |
|---|---|
| `-I dir` | Add `dir` to the search path for `.include` and `.incbin` (repeatable). |
| `-o file.o` | Output object file path (default: replaces input extension with `.o`). |
| `-l file.lst` | Write an assembly listing with segment, offset, emitted hex bytes, and source lines. |

### 2.2 Linker (`ld`)

```text
ld [options] file1.o [file2.o ...] [lib.a ...] [-lname ...]
```

| Option | Description |
|---|---|
| `-o file` | Output filename (default: `a.out`). Marked executable (`0755`) for binary outputs. |
| `-N` | **AIM-65 NEO mode (default):** Emits `0x80A8` + `0x5243` (single-bank) or `0x80A8` + `MB81` `0x424D` (multi-bank when `.bank 1..15` or `-R` is used). Bank 0 `CODE` defaults to `$011010`, `ZP` to `$0000`. |
| `-F` | Legacy flat FUZIX binary mode (`CODE` at `$0100`, `ZP` at `$0028`, no NEO header). |
| `-b` | Raw absolute flat binary (allows `.org` / `ABSOLUTE` segments; no header or trailer). |
| `-r` | Relocatable partial link — merges multiple `.o` files into a single `.o` file. |
| `-m file` | Write a 24-bit symbol map (`%06lX <seg> <name>`) plus Bank 0 headroom & `MB81` summary. |
| `-P dir` | Add `dir` to the library search path for `-l<name>` (repeatable; `-L` remains `LITERAL` base). |
| `-lname` | Link `lib<name>.a` found in `-P` dirs, `LDLIB` env var, `/usr/lib`, or `/lib` at this position. |
| `-C addr` | Override `CODE` segment base address (e.g. `-C 0x011010`). |
| `-D addr` | Override `DATA` segment base address. |
| `-B addr` | Override `BSS` segment base address. |
| `-L addr` | Override `LITERAL` segment base address. |
| `-Z addr` | Override `ZP` (Direct Page) base address (default `0x0000` in NEO mode; e.g. `-Z 0x0600` to match Calypsi DP). |
| `-R n` | Reserve `n` extra pure-RAM zero-initialized heap banks in an `MB81` multi-bank executable (`code_extra + n <= 15`). |
| `-A n` | Align consecutive segments to an `n`-byte boundary. |
| `-u sym` | Force `sym` to be treated as an undefined symbol (useful for pulling members from an `ar` archive). |
| `-s` | Strip symbol table (applicable in `-r` mode). |
| `-t` | Verbose link trace (objects loaded, segment bases, symbol resolution). |
| `-v` | Print linker version. |

### 2.3 Archiver (`ar`), Build Tool (`make`) & Inspection Utilities

| Command | Purpose |
|---|---|
| `ar rc libfoo.a a.o b.o` | Create or update a BSD POSIX `!<arch>` static library (`ar tv` list, `ar x` extract, `ar d` delete; handles >15-char names via `#1/len`, no `-s` flag). |
| `make [-nqrs] [-f file] [target]` | Rebuild targets using `Makefile`, `lib.a(member.o)` archive-member timestamps, `/usr/lib/makemacros` (`SHELL`, `RM`, `AR`, `ARFLAGS`, `AS`, `LD`), and `/usr/lib/makeactions` (`.s.o` rule). |
| `osize file.o\|lib.a [...]` | Prints hex sizes of all 25 segments in `.o` files or directly inside `.a` archives (decoding BSD `#1/len` names): `A`, `T`, `D`, `B`, `Z`, `X`, `S`, `L`, `s`, `b`, and `1..9`, `E..J` (extra banks 1–15, shown when non-zero). |
| `nm file.o\|lib.a [...]` | Lists symbols (`<val> <seg> <name>`) from `.o` files or directly inside `.a` archives (`A/C/D/B/Z/L/1..9/E..J/U`). |
| `dumprelocs file.o` | Disassembles raw bytes and every relocation record (`O` = overflow-ok, `H` = high byte, `B` = bank byte `REL_BANK`, `R` = PC-relative, `1/2/3` = byte width). |

---

## 3. Assembler Directives

### 3.1 CPU Mode & Register Width Tracking

| Directive | Alias | Effect |
|---|---|---|
| `.65c816` | — | Select W65C816S instruction set **(default on AIM-65 NEO)**. |
| `.65c02` | — | Restrict to 65C02 instruction set. |
| `.6502` | — | Restrict to NMOS 6502 instruction set. |
| `.smart` | — | Automatically update immediate widths when assembling `REP #const` / `SEP #const` **(default)**. |
| `.nosmart` | — | Disable automatic `REP`/`SEP` width tracking (use explicit `.a8`/`.a16`/`.i8`/`.i16`). |
| `.a8` | `.as` | Assemble accumulator immediates as 8-bit (`M=1`). |
| `.a16` | `.al` | Assemble accumulator immediates as 16-bit (`M=0`). |
| `.i8` | `.xs` | Assemble X/Y index immediates as 8-bit (`X=1`). |
| `.i16` | `.xl` | Assemble X/Y index immediates as 16-bit (`X=0`). |

> **Tip:** On FUZIX `execve()` entry at `$1010`, the CPU starts in native 16-bit mode (`M=0, X=0`). Put `rep #$30` (or `.a16` / `.i16`) at entry points and subroutines if you enter with 16-bit registers, since `as` starts each pass with 8-bit immediate defaults until `rep`/`sep` or `.a16`/`.i16` is seen.

### 3.2 Segments & Multi-Bank Directives

| Directive | Alias | Target Bank & Purpose |
|---|---|---|
| `.code` | `code` | Bank 0 primary executable code (starts at `$1010` in NEO mode). |
| `.data` | `data` | Bank 0 initialized read/write data (placed immediately after `CODE`/`LITERAL`). |
| `.bss` | `bss` | Bank 0 zero-initialized RAM (occupies 0 bytes on disk; zeroed by kernel). |
| `.zp` | `zp` | Bank 0 Direct Page variables (default base `$0000`, override with `ld -Z`). Excluded from bank-byte relocation. |
| `.literal` | `literal` | Bank 0 read-only literal pool (placed between `CODE` and `DATA`). |
| `.bank N` | `.bank1`..`.bank15` | Switch to logical bank `N` (`0` = `.code`; `1..15` = extra loaded banks `$0000..$FFEF` in `MB81` executables). |
| `.org addr` | `org` | Set absolute address in `ABSOLUTE` segment (requires `ld -b` raw binary mode). |

### 3.3 Data, Layout, Symbols & Includes

| Directive | Alias | Description |
|---|---|---|
| `.byte e1, e2, ...` | `defb` | Emit 8-bit byte(s). Accepts `#<`/`#>`/`#^` or `^sym` bank bytes. |
| `.word e1, e2, ...` | `defw` | Emit 16-bit little-endian word(s). |
| `.long e1, e2, ...` | `defl` | Emit 24-bit little-endian far address(es) (auto-recorded for NEO bank relocation). |
| `.ascii "text"` | `defm` | Emit raw ASCII string bytes (no automatic NUL terminator). |
| `.asciiz "text"` | `.asciz`, `asciiz` | Emit ASCII string bytes followed automatically by a `0x00` NUL terminator. |
| `.ds count` | `defs`, `.blkb` | Reserve `count` zero bytes (or uninitialized bytes in `.bss` / `.zp`). |
| `.align N` | `align` | Pad current segment with `0x00` bytes up to the next multiple of `N`. |
| `sym .equ expr` | `sym equ expr` | Define a constant or symbol alias. Preserves `.export` if exported before or after `.equ`. |
| `.export sym` | `export` | Export `sym` to the object's public symbol table for cross-module linking. |
| `.include "file"` | `include` | Include another assembly source file (nested up to 8 levels deep; searches current dir, file dir, and `-I` dirs). |
| `.incbin "file"[, off[, cnt]]` | `incbin` | Embed raw binary bytes from `file` (searches `-I` dirs), with optional byte offset and count. |
| `.rept count` / `.endr` | `rept` / `endr` | Repeat the enclosed lines `count` times (nestable and usable inside macros; `.rept 0` skips). |
| `.macro name [p1, ...]` | `macro` | Begin a macro definition with up to 9 named/positional parameters (terminated by `.endm` / `endm`). |
| `.endm` | `endm` | End the current `.macro` definition. |
| `.if expr` | `if` | Assemble following block only if constant `expr != 0` (up to 16 nested levels). |
| `.ifdef sym` / `.ifndef sym` | `ifdef` / `ifndef` | Test whether symbol or macro `sym` was defined earlier in the current pass. |
| `.else` / `.endif` | `else` / `endif` | Alternate branch / end of conditional assembly block. |

### 3.4 Local Labels & Macros

**Scoped local labels (`.name:`):** Any label starting with `.` is scoped to the most recent non-local (global) label outside macros (significant to 10 characters after `.`, with truncation collision checking). Different subroutines can freely reuse `.loop`, `.skip`, or `.done`—even across macro calls that emit internal labels—and referencing an undefined `.label` fails immediately during assembly.

**Numeric reusable local labels (`0:`..`9:`):** Single-digit labels `0:` through `9:` can be defined any number of times. Reference the nearest preceding definition with `0b`..`9b` (backward) and the nearest following definition with `0f`..`9f` (forward). Multi-digit binary constants such as `1010b` or `01b` remain binary literals.

**Macros (`.macro` / `.endm`):** Macros accept up to 9 comma-separated arguments and nest up to 8 levels deep:

| Escape | Expansion inside `.macro` body |
|---|---|
| `\name` | Named parameter declared on the `.macro` header line |
| `\1` .. `\9` | Positional argument 1..9 (`\0` expands to the macro name) |
| `\@` | Unique decimal invocation counter (`1`, `2`, ...) for collision-free macro-internal labels |
| `\()` | Empty token-pasting separator (e.g. `\prefix\()_handler:`) |

```asm
        .macro  sys_write buf, len
        rep     #$30
        lda     #\len
        pha
        ldy     #\buf
        ldx     #$0001
        lda     #$0008
        brk     #$00
        plx
        .endm
```

### 3.5 Conditional Assembly & Include Guards

Use `.if expr`, `.ifdef sym`, `.ifndef sym`, `.else`, and `.endif` (nested up to 16 levels) for build toggles and header include guards:

```asm
        .ifndef DEFS_INC
DEFS_INC .equ   1
SYS_EXIT .equ   0
        .endif
```

---

## 4. Addressing Modes, Width Prefixes & Byte Extractors

### 4.1 Explicit Width Prefixes & Byte Extractors

| Syntax | Meaning | Example |
|---|---|---|
| `@expr` | Force 8-bit Direct Page addressing | `lda @dp_var` |
| `\|expr` | Force 16-bit Absolute addressing (suppresses ZP coercion) | `lda \|$0040` |
| `f:expr` | Force 24-bit Absolute Long addressing (auto-records NEO bank reloc) | `lda f:table,x` |
| `#<sym` | Low byte (bits 7..0) of `sym` | `lda #<msg` |
| `#>sym` | High byte (bits 15..8) of `sym` | `lda #>msg` |
| `#^sym` / `^sym` | Bank byte (bits 23..16) of `sym` (emits `REL_BANK`; patched by NEO kernel) | `lda #^far_fn` |

### 4.2 Full 65C816 Addressing Mode Syntax

| Mode | Syntax | Example |
|---|---|---|
| Immediate | `#expr` | `lda #$1234` (width follows `.a8`/`.a16` or `REP`/`SEP`) |
| Direct Page / Indexed | `dp`, `dp,x`, `dp,y` | `lda dp_slot`, `ldx dp_slot,y` |
| Direct Page Indirect | `(dp)`, `(dp,x)`, `(dp),y` | `lda (ptr),y` |
| Direct Page Indirect Long | `[dp]`, `[dp],y` | `lda [far_ptr],y` |
| Stack Relative | `sr,s`, `(sr,s),y` | `lda 3,s`, `lda (1,s),y` |
| Absolute / Indexed | `abs`, `abs,x`, `abs,y` | `lda table,x` |
| Absolute Indirect / Indexed | `(abs)`, `(abs,x)`, `[abs]` | `jmp (vec)`, `jsr (jt,x)`, `jml [far_vec]` |
| Absolute Long / Long,X | `f:sym`, `f:sym,x`, `$BBAAAA` | `lda f:buf,x`, `sta f:out` |
| Far Call / Far Jump | `jsl sym`, `jml sym` | `jsl helper`, `jml entry` |
| 16-bit PC-Relative | `brl label`, `per label` | `brl far_loop`, `per msg` |
| Block Move | `mvn src, dst` / `mvp src, dst` | `mvn ^src_buf, ^dst_buf` *(WDC order: source first, destination second; encoded opcode bytes are `dst, src`)* |

---

## 5. AIM-65 NEO FUZIX Runtime & Syscall ABI

When FUZIX executes a native binary:
- **Entry address:** `$1010` (`PROGLOAD = $1000` + 16-byte `0x80A8` header).
- **Initial CPU state:** Native 65C816 mode (`E=0`), 16-bit `A/X/Y` (`M=0, X=0`), `PBR = DBR = user_bank` (typically Bank `03` or higher when launched from `/bin/sh`).
- **Bank relocation rule:** Only bank bytes of non-Bank-0 segments (`CODE`, `DATA`, `LITERAL`, `BSS`, `BANK1..4`) are patched at `execve()` and `fork()`. Symbols in `.zp` and `ABSOLUTE` constants (such as `$00A900` hardware I/O) remain Bank `00` and are never altered.
- **Syscall convention:** Load arguments into registers/stack, load the syscall number into 16-bit `A`, execute `brk #$00`, and pop any pushed stack arguments:

| Syscall | # (`A`) | Arguments | Return |
|---|---:|---|---|
| `_exit(status)` | `0` | `X = status` | Does not return |
| `open(path, flags, mode)` | `1` | `X = path16`, `Y = flags`, stack = `mode` | `A = fd` (or `-1`), pop 1 word |
| `close(fd)` | `2` | `X = fd` | `A = 0` or `-1` |
| `read(fd, buf, len)` | `7` | `X = fd`, `Y = buf16`, stack = `len` | `A = bytes read`, pop 1 word |
| `write(fd, buf, len)` | `8` | `X = fd`, `Y = buf16`, stack = `len` | `A = bytes written`, pop 1 word |
| `fork(flags)` | `32` | `X = flags` (`0` for standard fork) | `A = 0` in child, `child_pid` in parent |
| `waitpid(pid, status, opts)` | `55` | `X = pid`, `Y = status16`, stack = `opts` | `A = child_pid` (or `-1`), pop 1 word |

---

## 6. Complete Examples

### Example 1: 16-Bit Native Single-Bank Program (`.include`, `.align`, 16-bit ALU)

**`fuzix_sys.inc`**
```asm
SYS_EXIT  .equ 0
SYS_WRITE .equ 8
STDOUT    .equ 1
```

**`sum16.s`** — Sums an aligned table of 16-bit integers using 16-bit accumulator/index mode, formats a message, and writes it to `stdout`:
```asm
        .include "fuzix_sys.inc"
        .export _start

        .code
_start:
        rep     #$30            ; 16-bit A, X, Y (auto-tracked by .smart)
        lda     #$0000
        ldx     #$0000
sum_loop:
        clc
        adc     values,x        ; 16-bit indexed add in current DBR
        inx
        inx
        cpx     #values_end-values
        bne     sum_loop
        sta     dp_sum          ; save 16-bit result in Bank 0 Direct Page

        ; Convert low nibble of sum (0x000A -> 'A') into msg[10]
        sep     #$20            ; 8-bit A (auto-tracked)
        lda     dp_sum
        and     #$0f
        cmp     #$0a
        bcc     is_digit
        clc
        adc     #$37            ; 'A' - 10
        bra     store_ch
is_digit:
        clc
        adc     #$30            ; '0'
store_ch:
        sta     msg+10

        ; write(STDOUT, msg, 13)
        rep     #$30
        lda     #$000d
        pha
        ldy     #msg
        ldx     #STDOUT
        lda     #SYS_WRITE
        brk     #$00
        plx

        ; _exit(0)
        ldx     #$0000
        lda     #SYS_EXIT
        brk     #$00

        .data
        .align  16
values:
        .word   $0001, $0002, $0003, $0004
values_end:
msg:
        .ascii  "SUM_HEX=0x? "
        .byte   10

        .zp
dp_sum:
        .ds     2
```

Build and run on FUZIX:
```sh
as sum16.s && ld -o sum16 sum16.o && ./sum16
```

---

### Example 2: 24-Bit Multi-Module Program (`JSL`, `f:long`, `.long`, `[dp],y`, `#^sym`)

**`main24.s`**
```asm
        .include "fuzix_sys.inc"
        .export _start
        .export outbuf

        .code
_start:
        sep     #$30
        ldx     #$00
copy_hdr:
        lda     f:hdr_str,x     ; 24-bit absolute long indexed (relocated)
        beq     call_far
        sta     f:outbuf,x
        inx
        bra     copy_hdr
call_far:
        jsl     append_tag      ; 24-bit JSL across modules (relocated)
        rep     #$30
        lda     #$0014
        pha
        ldy     #outbuf
        ldx     #STDOUT
        lda     #SYS_WRITE
        brk     #$00
        plx
        ldx     #$0000
        lda     #SYS_EXIT
        brk     #$00

        .data
hdr_str:
        .ascii  "24-BIT: "
        .byte   0

        .bss
outbuf:
        .ds     32
```

**`helper24.s`**
```asm
        .export append_tag

        .code
append_tag:
        sep     #$30
        ; Copy 24-bit relocated pointer from .data into Bank-0 Direct Page
        lda     f:tag_ptr
        sta     dp_far
        lda     f:tag_ptr+1
        sta     dp_far+1
        lda     f:tag_ptr+2
        sta     dp_far+2
        ; Read string through 24-bit [dp],y indirect long pointer
        ldy     #$00
loop_tag:
        lda     [dp_far],y
        beq     done_tag
        tyx
        sta     f:outbuf+8,x
        iny
        bra     loop_tag
done_tag:
        rtl

        .data
tag_text:
        .ascii  "FAR-PTR-OK!"
        .byte   10, 0
tag_ptr:
        .long   tag_text        ; 24-bit address; bank byte patched by neo_reloc_user()

        .zp
dp_far:
        .ds     3
```

Build and run on FUZIX:
```sh
as main24.s
as helper24.s
ld -m demo24.map -o demo24 main24.o helper24.o
./demo24
```

---

### Example 3: 24-Bit Multi-Bank `MB81` Program (`.bank 1`, `MVN`, `fork()`, `-R`)

Placing code or data in `.bank 1`..`.bank 15` automatically causes `ld` to emit an AIM-65 NEO **`MB81` (`0x424D`)** multi-bank executable. Both `execve()` and `fork()` relocate all Bank 0 $\leftrightarrow$ Bank 1..15 references automatically:

**`multibank.s`**
```asm
        .include "fuzix_sys.inc"
SYS_FORK .equ   32
SYS_WAIT .equ   55
        .export _start
        .export print_b0
        .export outbuf

        .code
_start:
        rep     #$30
        ldx     #$0000          ; flags = 0 (required by FUZIX SYS_FORK)
        lda     #SYS_FORK
        brk     #$00
        cmp     #$0000
        beq     child_path
        pha                     ; save child_pid
        jsl     run_in_bank1    ; Bank 0 -> Bank 1 far call
        ; waitpid(child_pid, &status, 0)
        rep     #$30
        plx                     ; X = child_pid
        lda     #$0000
        pha                     ; options = 0
        ldy     #status
        lda     #SYS_WAIT
        brk     #$00
        plx
        bra     finish
child_path:
        jsl     run_in_bank1    ; Relocated to child's Bank 1 by neo_fork_reloc()
finish:
        rep     #$30
        ldx     #$0000
        lda     #SYS_EXIT
        brk     #$00

print_b0:
        rep     #$30
        lda     #$0011
        pha
        ldy     #outbuf
        ldx     #STDOUT
        lda     #SYS_WRITE
        brk     #$00
        plx
        rtl

        .bss
outbuf:
        .ds     32
status:
        .ds     2

        ; ---- Logical Bank 1 (loaded at $0000 in physical base_bank + 1) ----
        .bank   1
        .export run_in_bank1
run_in_bank1:
        ; Copy 17 bytes from Bank 1 msg_b1 -> Bank 0 outbuf using 16-bit MVN!
        rep     #$30
        lda     #$0010          ; count - 1 (17 bytes)
        ldx     #msg_b1         ; source offset in Bank 1
        ldy     #outbuf         ; destination offset in Bank 0
        phb
        mvn     ^msg_b1, ^outbuf ; symbolic bank bytes patched for Bank 1 -> Bank 0
        plb
        jsl     print_b0        ; Bank 1 -> Bank 0 far call
        rtl

msg_b1:
        .ascii  "HELLO FROM BANK1"
        .byte   10
```

Build with an optional extra pure-RAM heap bank (`-R 1`) and run on FUZIX:
```sh
as multibank.s
ld -R 1 -o multibank multibank.o
./multibank
```
