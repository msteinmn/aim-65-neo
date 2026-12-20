# AIM-65 NEO UBasic

**Implementation plan for a forked ubasic on FUZIX/65C816**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_UBasic.md |
| Revision | B |
| Date | 2026-12-20 |
| Upstream | codeberg.org/EtchedPixels/ubasic (BSD-3) |
| Target | AIM-65 NEO, W65C816 native mode, FUZIX cpu-65c816 |
| Strategy | Standalone fork, built as a FUZIX application |

## 1. Goals and scope

One binary, two modes:

- **Batch** - `ubasic prog.bas` runs a file and exits (upstream behaviour preserved).
- **Interactive** - `ubasic` gives a `READY.` prompt with line editing, direct-mode execution and program management commands.

Numerics move from `int16_t` to **IEEE-754 binary32**, executed by the **NEO MathROM**, with the **Teensy 4.1 FPU** as an interchangeable accelerator using the same ABI.

A unified **stream layer** covers files and **TCP/IP over UART**, using the FUZIX libc socket API already present on NEO.

Non-goals for v1: graphics, sound, a full-screen editor, multi-user BASIC.

## 2. Upstream baseline and fork strategy

Fork point: `master` @ `fbc469a4fe` (2026-07-22, 2D array fix). Licence BSD-3 (Dunkels / Cox / Chia).

| File | Bytes | Role |
|---|---:|---|
| ubasic.c | 37,811 | Parser, evaluator, executor, variable store |
| tokenizer.c / .h | 9,372 / 5,295 | Runtime tokenizer (no pretokenisation) |
| ubx.c | 5,673 | Front end (file loader, optional termcap VISUAL) |
| use-ubasic.c / tests.c | 2,320 / 4,246 | Embedding demo, host test harness |
| ubasic.h | 2,443 | value_t, line_t, struct typevalue, host hooks |

**Why fork:** it is already a separate repo; the numeric core, program store and REPL are invasive; NEO-specific backends (MathROM, Teensy, LCD, UART networking) do not belong in generic FUZIX.

Properties we exploit:

- `ubasic_run()` executes **exactly one line** - already a stepper, ideal for a REPL.
- `tokenizer_goto/pos/push/pop` exist - position save/restore is free.
- **No pretokenised image** - `LIST` and `SAVE` are plain text operations.
- One numeric type tag (`I`) funnels all arithmetic through about six functions.

## 3. Target environment

### 3.1 Toolchain

From `Target/rules.65c816`:

```text
CC = cc65c816     AS = as65c816     LINKER = ld65c816
CFLAGS = -X -Os -D__STDC__ -I Library/include -I Library/include/65c816
CRT0 = crt0_65c816.o | crt0nostdio_65c816.o     LIB = -lc65c816
```

- Discard the upstream `CC=fcc` Makefile and its **`-Dstatic=`** hack (it un-statics every object and inflates the symbol table).
- FUZIX libc on NEO **supports `%f`** - no custom float formatter is required.
- FUZIX libc on NEO **provides TCP/IP sockets over UART** - no bespoke network stack is required.

### 3.2 NEO memory map (from AIM65_CPLD.v Rev D.0)

| Range | Device | Relevance |
|---|---|---|
| $000000-$1FFFFF | 2 MB SRAM | FUZIX kernel and user banks |
| $200000-$27FFFF | 512 KB Flash | MathROM lives here |
| $00A000-$00A03F | Config Reg 1 | RAM_EN_E000, MON_WP |
| $00A040-$00A07F | Config Reg 2 | FLASH_WR_EN, STEP_NMI_EN, BRK_TRAP_EN, SLOW_MODE_EN |
| $00A080-$00A0BF | CH9350 keyboard | Kernel driver |
| $00A0E0-$00A0E7 | SD SPI controller | Kernel driver - BASIC never touches this |
| $00A800-$00A83F | VIA 1 | Optional PEEK/POKE via driver |
| $00A840-$00A87F | Teensy 4.1 (T_CS_N) | FPU accelerator window |
| $00A900-$00A9FF | XR16M752 dual UART | Console + network link |

### 3.3 Hardware preconditions under FUZIX

1. **BRK_TRAP_EN = 0** - the CPLD halts SYS_PH2 on any $00 opcode fetch. If FUZIX uses BRK as a syscall trap, leaving this set stops the machine on the first syscall.
2. **STEP_NMI_EN = 0** - NMI fires on every opcode fetch in $0000-$9FFF; BASIC code there would single-step forever.
3. **SLOW_MODE_EN** is emulation-mode only; irrelevant in native FUZIX.
4. **MathROM reachability** - with RAM_EN_E000=1 the $E000 boot overlay is SRAM, so a user process cannot call flash directly. Reuse the existing MicroPython MathROM entry path (kernel trap or mapped bank).
5. **Teensy arbitration** - `in_reset = rst_btn | (prog_state != PROG_NORMAL)`. Any Teensy bus-master grant resets the CPU and all CPLD config, and T_CS_N is forced high during the grant. The FPU backend must be quiesced first (see 5.5).

## 4. Language specification

### 4.1 Already implemented upstream

| Category | Items |
|---|---|
| Statements | LET (implicit), PRINT (?, comma, semicolon, TAB(), AT), IF...THEN (statement or line number), FOR/TO/STEP/NEXT, GOTO, GOSUB, RETURN, INPUT (prompt and multi-var), DIM (1-2D), OPTION BASE, REM, STOP/END, CLS, DATA (skipped), RESTORE, RANDOMIZE, POKE, colon separator |
| Numeric fns | ABS, INT, SGN, LEN, CODE, VAL, PEEK |
| String fns | LEFT$, RIGHT$, MID$, CHR$ |
| Operators | + - * / MOD, ampersand and pipe, AND OR, = <> < > <= >=, string concat and comparison |

### 4.2 Added by this project

| Priority | Items |
|---|---|
| P0 | READ (makes DATA/RESTORE useful), RND (makes RANDOMIZE useful), line-buffered output, error recovery, Ctrl-C |
| P1 | SQR SIN COS TAN ATN EXP LOG, DEF FN / FN, NOT, XOR, STR$, ON...GOTO/GOSUB, ELSE, INKEY$ |
| P1 REPL | RUN LIST NEW LOAD SAVE CONT CLEAR BYE |
| P2 streams | OPEN CLOSE PRINT# INPUT# GET PUT EOF(), file and TCP device syntax |
| P2 other | PRINT USING, WHILE/WEND, SWAP, DELETE, HEX$, BIN$, USR() |
| P3 | UDP datagrams, HTTPGET$, RENUM, DO/UNTIL, implicit DIM(10), more than 2D arrays, CHAIN |

### 4.3 Interactive command reference

```text
RUN [line]              clear variables, execute from line (default: first)
LIST [a][-b]            list program text, optional range
NEW                     erase program and variables
LOAD "file"             replace program from file
SAVE "file"             write program text to file
CONT                    resume after STOP or Ctrl-C (invalid after any edit)
CLEAR                   zero variables, keep program
DELETE a-b              delete line range
BYE | SYSTEM | EXIT     return to the FUZIX shell
```

A line beginning with a digit is stored, replaced, or (number alone) deleted. Anything else executes immediately in direct mode.

### 4.4 Command line

```text
ubasic                  interactive, empty program
ubasic prog.bas         batch: run and exit
ubasic -i prog.bas      load, then interactive
ubasic -                read program from stdin
ubasic -b prog.bas      force batch (for shebang use)
```

## 5. Numeric model and MathROM integration

### 5.1 Representation

IEEE-754 binary32 carried as an **opaque 32-bit handle**:

```c
typedef uint32_t fp_t;      /* IEEE-754 binary32 bit pattern */
typedef fp_t     value_t;   /* replaces int16_t in ubasic.h */
/* line_t and var_t stay uint16_t - line numbers are NOT floats */
```

Keeping the core free of compiler float arithmetic guarantees **no soft-float library is ever linked**. Every operation goes through the shim; float/double appear only at the shim and the printf boundary. If cc65c816 has first-class float, value_t may be typedef'd to it for readability, but the all-arithmetic-behind-the-shim rule stays.

### 5.2 Backend facade

```c
/* neo_fp.h - one API, three backends */
fp_t fp_from_int(int16_t);
int16_t fp_trunc(fp_t);        /* toward zero: subscripts, MOD, bit ops */
int16_t fp_floor(fp_t);        /* BASIC INT semantics (floor!) */
fp_t fp_from_cstr(const char *);
int  fp_to_cstr(fp_t, char *, int len, int digits);

fp_t fp_add(fp_t, fp_t);  fp_t fp_sub(fp_t, fp_t);
fp_t fp_mul(fp_t, fp_t);  fp_t fp_div(fp_t, fp_t);
fp_t fp_neg(fp_t);        fp_t fp_abs(fp_t);
int  fp_cmp(fp_t, fp_t);       /* -1 / 0 / +1 */

fp_t fp_sqr(fp_t);  fp_t fp_sin(fp_t);  fp_t fp_cos(fp_t);
fp_t fp_tan(fp_t);  fp_t fp_atn(fp_t);  fp_t fp_exp(fp_t);  fp_t fp_log(fp_t);
fp_t fp_rnd(void);  void fp_seed(uint16_t);

uint8_t fp_status(void);       /* sticky: DIV0 | OVERFLOW | DOMAIN */
void    fp_clear_status(void);
int     fp_select(int backend);/* FP_ROM | FP_TEENSY | FP_HOST */
```

| Backend | Transport | Use |
|---|---|---|
| neo_fp_mathrom.c | Existing MathROM ABI (same entry path MicroPython uses) | Default on NEO |
| neo_fp_teensy.c | Memory-mapped $00A840-$00A87F | Accelerator / benchmark |
| neo_fp_host.c | Native float | Host regression build (make tests) |

Because the ABI is identical, `fp_select()` is a cheap runtime switch - useful for A/B benchmarking and for falling back to ROM when the Teensy is busy.

### 5.3 Call-site inventory

| Location | Current | Replacement |
|---|---|---|
| term() | *= /= %= | fp_mul, fp_div; MOD via trunc(div) then subtract |
| mathexpr() | += -= bit-ops | fp_add, fp_sub; bit ops via fp_trunc then fp_from_int |
| relation() | 6 inline comparisons | single fp_cmp |
| expr() | AND/OR on 0/1 | unchanged (logical, on truth values) |
| factor() | ABS, INT, SGN inline | fp_abs, fp_floor, sign via fp_cmp(x,0) |
| factor() | TOKENIZER_NUMBER | fp_from_cstr in tokenizer_num() |
| string_val() | hand-rolled VAL | fp_from_cstr |
| intout() | _itoa | fp_to_cstr / printf %f |
| range_check(), subscripts | int compare | fp_trunc then int compare |
| for/next_statement | int to/step | fp_t; fractional STEP now correct |
| dim_statement() | calloc(n, sizeof(uint8_t*)) | calloc(n, sizeof(value_t)) + NULL and overflow checks |
| randomize_statement() | srand() | fp_seed() |

### 5.4 Token allocation

The existing bit-range encoding leaves ample room - **no dispatch restructuring needed**.

| Class | Macro | Range | Used | Free |
|---|---|---|---|---|
| Numeric | NUMEXP(x) = ((x)&0xE0)==0xC0 | 192-223 | 192-200 | 201-223 (23) |
| String | STRINGEXP(x) = ((x)&0xE0)==0xE0 | 224-255 | 224-230 | 231-255 (25) |
| Statement | - | 128-191 | 128-161 | 162-191 (30) |

Proposed: 201 RND, 202 SQR, 203 SIN, 204 COS, 205 TAN, 206 ATN, 207 EXP, 208 LOG, 209 FN, 210 USR; 231 STR$, 232 INKEY$, 233 HEX$, 234 BIN$; 162 READ, 163 DEF, 164 ON, 165 OPEN, 166 CLOSE, 167 GET, 168 PUT, 169 SAVE, 170 LOAD, 171 LIST, 172 RUN, 173 NEW, 174 CLEAR, 175 CONT, 176 BYE, 177 WHILE, 178 WEND, 179 NOT, 180 XOR, 181 SWAP, 182 DELETE.

Already reserved but unused upstream: ELSE (134), CALL (142), POWER (caret), HASH (hash) - reuse rather than renumber.

### 5.5 Teensy backend safety rules

1. Probe the T_CS_N window before use; reads returning $FF with no valid status means the Teensy is absent or the bus is granted - **fall back to MathROM**.
2. Never issue an FPU transaction while a Teensy bus-master operation is pending; the CPLD will assert in_reset and wipe the process.
3. Provide `fp_quiesce()` so the display/SD subsystem can force FP_ROM for the duration of a grant.
4. Both backends must return bit-identical results; add a cross-check test.

### 5.6 Precision, printing, errors

- binary32 gives about 7 significant digits. Default PRINT to 6-7 significant digits to avoid visible rounding artefacts; PRINT USING later for fixed formats.
- Confirm whether libc %f consumes binary64 or promoted binary32; isolate this in `fp_to_printf_arg()`.
- Map sticky FP status to BASIC errors: Division by zero, Overflow, Illegal quantity. Check status once per statement, not per operation.
- Optional fast path: if both operands are small integers, do native 16-bit arithmetic and skip the trap. Measure before committing.

## 6. Dual-mode architecture

### 6.1 Program store (new store.c)

```c
static char     *prog_text;   /* contiguous, newline-separated, NUL-terminated */
static uint16_t  prog_len, prog_cap;
struct line_ent { uint16_t num, off; };
static struct line_ent *lidx; /* sorted by num, rebuilt on edit */
static uint16_t  lidx_n, lidx_cap;
```

- Text stays contiguous so `tokenizer_init()` can walk newline to newline unchanged.
- `jump_linenum()` becomes a binary search over lidx, then `tokenizer_goto(prog_text + off)`.
- This deletes index_find, index_add, index_free, jump_linenum_slow and the per-line malloc - removing the O(n^2) warm-up and O(n) GOTO in one move.
- Editing: binary search, memmove, rebuild index (O(n), edit-time only).

### 6.2 REPL loop (new repl.c)

```c
for (;;) {
    if (setjmp(err_jmp)) { /* message already printed */ }
    fputs("READY.\n", stdout);
    if (!fgets(buf, sizeof buf, stdin)) break;   /* EOF -> exit */
    if (isdigit(buf[0])) store_line(buf);        /* edit */
    else                 direct(buf);          /* command or statement */
}
```

- Line editing is free: the FUZIX canonical tty already provides echo, ERASE and KILL. No screen editor is required, which suits a 40-column display.
- `direct()` dispatches command keywords, otherwise calls a new `ubasic_direct(const char *)` that runs the existing static `statements()` on a scratch buffer. Suppress index updates in direct mode.

### 6.3 Error recovery - the main structural change

`ubasic_error()` and `accept_tok()` currently call `exit(1)`. Both must route through one failure path:

```c
static jmp_buf err_jmp;
void ubasic_error(const char *e) {
    /* print "line N: <e> error." to stderr, flush */
    if (interactive) longjmp(err_jmp, 1);
    exit(1);
}
```

### 6.4 Break handling

`signal(SIGINT, ...)` sets a `volatile sig_atomic_t brk_flag`, polled at the top of `statement()` (one-statement granularity). On break print BREAK IN line and leave the tokenizer position intact so CONT works. Stream reads must also be interruptible (see 7.3).

### 6.5 State invalidation

| Event | Action |
|---|---|
| Any program edit | rebuild index; clear GOSUB and FOR stacks; cont_valid = 0 |
| RUN | clear variables, stacks, RESTORE pointer; ended = 0 |
| NEW | clear program, index, variables, stacks |
| CLEAR | variables only |
| STOP or Ctrl-C | ended = 1; cont_valid = 1 |

### 6.6 Batch mode

Unchanged semantics. main() installs the same setjmp at top level, runs the stepper loop, exits non-zero on error. ubx.c keeps its --nostdio build.

## 7. Streams: files and TCP/IP

### 7.1 Unified stream layer

One small table of stream handles backs both files and sockets, so BASIC syntax does not change between them.

```c
struct stream {
    uint8_t used;
    uint8_t kind;      /* S_FILE, S_TCP, S_TCP_LISTEN, S_UDP */
    int     fd;
    uint8_t eof;
};
```

### 7.2 Syntax

```basic
OPEN #1, "data.txt"            rem file, read/write
OPEN #2, "TCP:host:80"         rem TCP client connect
OPEN #3, "TCP*:8080"           rem TCP listen; accept on first use
PRINT #1, A$; ","; B
INPUT #1, A$, B
GET #2, A$                     rem single character
PUT #2, A$
IF EOF(2) THEN ...
CLOSE #2
```

Optional convenience wrappers at P3: `HTTPGET$(url)`, `UDP` datagram forms.

### 7.3 Implementation notes

- Use the FUZIX libc socket API directly (socket / connect / bind / listen / accept / send / recv / close). No changes to netd or the UART driver are needed.
- **Bandwidth is UART-bound.** At 115200 baud the link is roughly 11 KB/s before SLIP/PPP framing overhead. Design for telnet-style interaction and small requests, not bulk transfer.
- The XR16M752 is dual-channel: one channel is the console, the other is the network link. Confirm the split in the NEO board config.
- **Never block uninterruptibly.** Use non-blocking sockets plus select() with a short timeout, polling brk_flag between waits, so Ctrl-C always works.
- INPUT# over a socket must handle partial lines: accumulate into a line buffer until LF or timeout.
- Map socket errors onto BASIC errors: Connection refused, Host unreachable, Timeout, Not open.
- A useful deployment: run `ubasic -i` under a getty on the second UART for a dial-in BASIC service.

## 8. Source modification inventory

| File | Work | Est. LOC |
|---|---|---:|
| ubasic.h | value_t to fp_t; REPL and error API | 40 |
| ubasic.c | shim call sites; READ; DEF FN; new functions; error path; break poll; drop line index | 400 |
| tokenizer.c/.h | float literals; new keywords; token table | 180 |
| neo_fp.h + 3 backends | new | 250 |
| store.c | new - program store and sorted index | 250 |
| repl.c | new - prompt, commands, setjmp | 350 |
| stream.c | new - files plus TCP/IP, non-blocking, line assembly | 300 |
| ubx.c | NEO front end, CLI; remove termcap/fork/tchelp | 150 |
| Makefile, Makefile.65c816 | rules-based build | 60 |
| tests.c, tests/*.bas | extend | 200 |
| **Total** | | **~2,200** |

### 8.1 Upstream defects to fix while we are in there

1. CHR$ uses string_temp(2) but stores one character - should be string_temp(1).
2. DIM integer arrays allocated with sizeof(uint8_t*); no NULL check; no overflow check on s1*s2.
3. FOR stack overflow silently ignored - must raise an error.
4. ubasic_find_variable() uses varnum <= MAX_VARNUM (off by one).
5. INPUT calls atoi() on a buffer that read() never NUL-terminated.
6. NEXT does not unwind nested frames (upstream FIXME).
7. charout() does write(1,&c,1) per character - line-buffer it (largest single speed win on NEO).
8. DATA rejects empty items such as 4,,5.

## 9. Memory budget (estimates - verify with size)

| Item | int16 today | binary32 target |
|---|---:|---:|
| variables[286] | 572 | 1,144 |
| array/string dim and subs tables | 312 | 624 |
| stringblob[512] | 512 | 512 |
| stacks and misc | ~150 | ~200 |
| **Static total** | **~1.6 KB** | **~2.5 KB** |

Plus: program store 8 KB growable, line index about 2 KB for 512 lines, stream table under 128 bytes, socket line buffers 2 x 256 bytes. Text estimate rises from roughly 15-22 KB to **26-34 KB** with floats, REPL and streams.

Target: at most 34 KB text and 4 KB static, leaving headroom in a 48 KB user space. Use FUZIX chmem to raise the heap for large DIM.

**Watch item:** expression recursion is expr -> relation -> mathexpr -> term -> factor, about 5 frames per nesting level, and struct typevalue grows 4 to 6 bytes (arg[3] 12 to 18). Re-measure maximum safe nesting depth after Phase 2.

## 10. Phased implementation plan

| Phase | Deliverable | Acceptance criteria | Est. |
|---|---|---|---|
| 0 Fork and baseline | Repo fork, Makefile.65c816 from Target/rules.65c816, -Dstatic= removed | ubx hello.bas runs on NEO; host make tests passes | 0.5 d |
| 1 I/O and robustness | Line-buffered output; NEO front end; error longjmp; SIGINT; defects 8.1 | Ctrl-C returns cleanly; malformed input never crashes; no per-char syscalls | 1-2 d |
| 2 Float core | neo_fp facade, MathROM and host backends; value_t to fp_t; all call sites; float literals; %f printing | PRINT 1/3 and SQR(2) correct to 6 digits; host tests pass; no soft-float symbols linked | 2-4 d |
| 3 Language completion | READ, RND, transcendentals, DEF FN/FN, NOT, XOR, ON...GOTO, ELSE, STR$ | Corpus of classic type-in programs runs unmodified | 2-3 d |
| 4 Store and REPL | store.c, sorted index, direct mode, commands, CONT, edit invalidation | Interactive session works; LIST/SAVE/LOAD round-trip; GOTO correct after edits | 3-5 d |
| 5 Teensy backend | neo_fp_teensy.c, runtime select, arbitration guards, benchmark | Bit-identical results vs ROM; graceful fallback during bus grant | 1-2 d |
| 6 Streams | stream.c: files then TCP client, then listen/accept; EOF(); interruptible waits | File programs work; TCP fetch over UART works; Ctrl-C during a blocking read returns to READY | 2-4 d |
| 7 Polish and docs | PRINT USING, INKEY$, WHILE/WEND, DELETE; markdown man page; examples; install rule; size report | man ubasic renders at 40 columns; size.report within budget | 1-2 d |

Critical path: 0 -> 1 -> 2 -> 4. Phases 3, 5 and 6 can interleave. Rough total: **3-4 weeks part-time**.

## 11. Build and test

### 11.1 Repository layout

```text
ubasic-neo/
  ubasic.c/.h  tokenizer.c/.h  ubx.c
  store.c  repl.c  stream.c
  neo_fp.h  neo_fp_mathrom.c  neo_fp_teensy.c  neo_fp_host.c
  Makefile            # host build, FP_HOST
  Makefile.65c816     # includes Target/rules.65c816
  tests/              # .bas corpus and golden outputs
  doc/ubasic.md       # markdown man page for marksman
  examples/
```

### 11.2 Test strategy

- Host regression with FP_HOST and native float; every .bas has a golden output file.
- Cross-target diff: same corpus on NEO, diff against golden.
- Numeric cross-check: MathROM vs Teensy vs host, tolerance 1 ULP.
- Streams: loopback TCP test, partial-line INPUT#, EOF behaviour, Ctrl-C during a blocking read.
- Stress: deep expression nesting, maximum DIM, 1000-line program GOTO timing, edit-then-CONT rejection.
- Memory: size, free, chmem before and after.

### 11.3 Example session

```text
READY.
10 FOR I = 1 TO 5
20 PRINT I, SQR(I)
30 NEXT I
40 END
RUN
1             1
2             1.41421
3             1.73205
4             2
5             2.23607
READY.
PRINT SQR(2) * SQR(2)
 2
READY.
SAVE "SQUARES.BAS"
READY.
BYE
$
```

## 12. Open questions

| # | Question | Resolution path |
|---|---|---|
| 1 | Exact MathROM ABI: entry vector, argument registers, opcode numbering | Lift from the MicroPython glue layer |
| 2 | Does libc %f take binary64 or promoted binary32? | Inspect Library printf; isolate in fp_to_printf_arg() |
| 3 | Does cc65c816 support float as a first-class type? | Determines value_t typedef style (5.1) |
| 4 | FUZIX/65c816 user-space and stack size | Sets max expression nesting and DIM ceiling |
| 5 | Teensy FPU register layout within $A840-$A87F | Teensy firmware contract |
| 6 | PEEK/POKE semantics under FUZIX | Default to process address space; hardware access needs a driver or ioctl since bank $00 I/O is not mapped into user space |
| 7 | Which XR16M752 channel carries the network link? | NEO board config; confirm before Phase 6 |
| 8 | Socket API surface available in libc on NEO | Confirm select() and non-blocking support before Phase 6 |

## 13. Licensing

Upstream BSD-3 (Dunkels / Cox / Chia) - retain all notices. NEO additions may be BSD-3 or GPLv3; if linking against GPLv3 FUZIX library code, distribute the combined work under GPLv3 while preserving the upstream BSD notices.

