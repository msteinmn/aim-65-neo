# AIM-65 NEO UBasic

**Implementation plan for a forked ubasic on FUZIX/65C816**

| Field | Value |
|---|---|
| Document | AIM-65_NEO_UBasic.md |
| Revision | C |
| Date | 2026-12-20 |
| Upstream | codeberg.org/EtchedPixels/ubasic (BSD-3) |
| Target | AIM-65 NEO, W65C816 native mode, FUZIX 0.5 (Calypsi 65816) |
| Strategy | Standalone fork in `fuzix/userland/ubasic/`, built via `build_userland.py` |

## 1. Goals and scope

One binary (`/bin/ubasic`), two modes:

- **Batch** - `ubasic prog.bas` runs a file and exits (upstream behaviour preserved).
- **Interactive** - `ubasic` gives a `READY.` prompt with line editing, direct-mode execution, and program management commands.

Numerics move from `int16_t` to **IEEE-754 binary32 (`float`)**, executed directly through **FUZIX `libm.a`** and **Flash Bank `$25` `Math_ROM.raw`**, with the **Teensy 4.1 HW FPU** as a transparent, runtime-switchable accelerator via `<neo_math.h>` and `/bin/fpu`.

A unified **stream layer** covers POSIX files and **TCP/UDP/TLS sockets** using FUZIX `libsocket.a` over `/dev/sock0`–`/dev/sock3` (NEO-MUX v1 Channel 5).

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

**Why fork:** The numeric core (`int16_t` -> `float`), contiguous program store, REPL, and NEO stream/FPU extensions are invasive and specific to AIM-65 NEO.

Properties we exploit:

- `ubasic_run()` executes **exactly one line** - already a stepper, ideal for a REPL.
- `tokenizer_goto/pos/push/pop` exist - position save/restore is free.
- **No pretokenised image** - `LIST` and `SAVE` are plain text operations.
- One numeric type tag (`I`) funnels all arithmetic through about six functions.

## 3. Target environment

### 3.1 Toolchain & Build Integration

AIM-65 NEO builds FUZIX userland with **Calypsi 65816** in 24-bit large model via `fuzix/tools/build_userland.py`:

```text
CC = cc65816  --core=65816 --code-model=large --data-model=large -O1
Libraries: fuzix/build/libc/libm.a, libsocket.a, libc.a
Output:    fuzix/userland/bin/ubasic.bin (relocatable 0x80A8)
Staging:   fuzix/tools/mk_sdcard.py -> /bin/ubasic on build/fuzix_sd.img
```

- **No `-O2`:** Stay on `-O1` (Calypsi 5.19 `-O2` has a known stack-byte load-elimination bug).
- **No `-Dstatic=` hack:** Discard the upstream `fcc` Makefile completely.
- **Float `%f`/`%e`/`%g` included:** Linking `libm.a` (`--lm`) provides float32-safe `printf`/`scanf` and Bank `$25` `_Float32*` operator overrides.
- **Sockets included:** Linking `libsocket.a` provides BSD TCP/UDP/DNS + `neo_tls_connect()` over `/dev/sock0`–`/dev/sock3`.
- **Large-model rules:** Always terminate variadic pointer lists with `(char *)NULL` (never bare `0`), and never cast pointers through `int` or `uint16_t`.

### 3.2 Process Address Space & Hardware Context

| Resource | AIM-65 NEO FUZIX 0.5 Reality |
|---|---|
| User RAM | 31 x 64 KiB banks (`MAX_MAPS = 31`, 1,984 KiB); single-bank binary budget is **56 KiB** (`$1010..$EFFF`, `PROGTOP = $F000`) |
| Hardware stack | **2,304 bytes** in Bank `$00` (`$00:0700..$00:0FFF`) - keep line/socket buffers `static` or `malloc`'d and cap expression recursion depth |
| Math ROM & FPU | Flash Bank `$25` `Math_ROM.raw` (`$25:0000..$25:3FFF`); 95-byte Math DP (`$00:1000..$00:105E`) context-switched by kernel; `$00:105F` toggles SW/Teensy HW FPU atomically |
| UART Channel A | Console (`/dev/tty1`–`/dev/tty4` via NEO-MUX v1) + **Channel 5 networking** (`/dev/sock0`–`/dev/sock3` via `tools/neo_term.py`) |
| UART Channel B | Committed to SC18IM704 I2C bridge (DS3231M RTC + RP2040 80x24 LCD `/dev/tty5`); **not** used for SLIP |
| CPLD flags | `BRK_TRAP_EN = 0` and `STEP_NMI_EN = 0` are enforced by the FUZIX kernel |

## 4. Language specification

### 4.1 Already implemented upstream

| Category | Items |
|---|---|
| Statements | LET (implicit), PRINT (?, comma, semicolon, TAB(), AT), IF...THEN (statement or line number), FOR/TO/STEP/NEXT, GOTO, GOSUB, RETURN, INPUT (prompt and multi-var), DIM (1-2D), OPTION BASE, REM, STOP/END, CLS, DATA (skipped), RESTORE, RANDOMIZE, POKE, colon separator |
| Numeric fns | ABS, INT, SGN, LEN, CODE, VAL, PEEK |
| String fns | LEFT$, RIGHT$, MID$, CHR$ |
| Operators | + - * / MOD, & and \|, AND OR, = <> < > <= >=, string concat and comparison |

### 4.2 Added by this project

| Priority | Items |
|---|---|
| P0 | READ (makes DATA/RESTORE useful), RND (makes RANDOMIZE useful), line-buffered output, error recovery (`setjmp`/`longjmp`), `SIGINT` Ctrl-C |
| P1 | SQR SIN COS TAN ATN EXP LOG, DEF FN / FN, NOT, XOR, STR$, ON...GOTO/GOSUB, ELSE, INKEY$ |
| P1 REPL | RUN LIST NEW LOAD SAVE CONT CLEAR DELETE BYE |
| P2 streams | OPEN CLOSE PRINT# INPUT# GET PUT EOF(), file and TCP/TLS device syntax |
| P2 other | PRINT USING, WHILE/WEND, SWAP, HEX$, BIN$ |
| P3 | UDP datagrams, HTTPGET$, RENUM, DO/UNTIL, implicit DIM(10), CHAIN |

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

## 5. Numeric model & Bank `$25` Math ROM integration

### 5.1 Representation

Use C99 IEEE-754 single-precision `float` directly:

```c
typedef float    value_t;   /* replaces int16_t in ubasic.h */
/* line_t and var_t stay uint16_t - line numbers are NOT floats */
```

Because Calypsi 65816 + `libm.a` (`--lm`) overrides `_Float32Add`/`Sub`/`Mul`/`Div` and provides `<math.h>` backed by Bank `$25` `Math_ROM.raw`, **the exact same C code compiles natively on host (`cc -lm`) and on AIM-65 NEO (`cc65816 --lm`)** with zero custom assembly shims and zero direct Teensy MMIO code.

### 5.2 Thin Helper Layer (`neo_fp.h`)

A small inline/static wrapper keeps BASIC semantics clean across host and NEO:

- `fp_floor(x)` -> `floorf(x)` (BASIC `INT()` semantics)
- `fp_trunc(x)` -> `(int16_t)x` (array subscripts, `MOD`, bitwise ops)
- `fp_sqr/sin/cos/tan/atn/exp/log` -> `sqrtf/sinf/cosf/tanf/atanf/expf/logf`
- `fp_from_cstr(s)` -> `(float)strtod(s, &end)`
- `fp_to_cstr(x, buf, len)` -> `snprintf(buf, len, "%.6g", (double)x)` (via `libm.a` `fnum_neo.c`)
- **FPU acceleration:** Controlled system-wide by `/bin/fpu on|off` or programmatically via `<neo_math.h>` (`neo_fpu_available()`, `neo_fpu_enable()`, `neo_fpu_disable()`), which handles Teensy presence probing, `SEI`/`PLP` atomicity, and automatic SW fallback inside `Math_ROM.raw`.

### 5.3 Call-site inventory

| Location | Current | Replacement |
|---|---|---|
| term() | *= /= %= | `*`, `/` (with zero-div check); `MOD` via `fmodf()` |
| mathexpr() | += -= bit-ops | `+`, `-`; bit ops via `(int16_t)` cast |
| relation() | 6 inline comparisons | `float` relational ops |
| factor() | ABS, INT, SGN | `fabsf()`, `floorf()`, sign compare |
| factor() / VAL | integer literal / hand-rolled VAL | float literal + `strtod()` |
| intout() | `_itoa` | `snprintf("%.6g")` |
| for/next_statement | int to/step | `value_t` (fractional `STEP` supported) |
| dim_statement() | `calloc(n, sizeof(uint8_t*))` | `calloc(n, sizeof(value_t))` + NULL & overflow checks |

### 5.4 Token allocation

The existing bit-range encoding leaves ample room - no dispatch restructuring needed:

| Class | Macro | Range | Used | Free |
|---|---|---|---|---|
| Numeric | `NUMEXP(x) = ((x)&0xE0)==0xC0` | 192-223 | 192-200 | 201-223 (23) |
| String | `STRINGEXP(x) = ((x)&0xE0)==0xE0` | 224-255 | 224-230 | 231-255 (25) |
| Statement | - | 128-191 | 128-161 | 162-191 (30) |

Reuse upstream reserved tokens `ELSE` (134), `CALL` (142), `POWER` (`^`), and `HASH` (`#`).

## 6. Dual-mode architecture

- **Program store (`store.c`):** Contiguous newline-separated `prog_text` buffer + sorted `struct line_ent { uint16_t num, off; }` index. Replaces upstream's O(n) linear `jump_linenum` and per-line `malloc` with O(log n) binary search.
- **REPL (`repl.c`):** `setjmp(err_jmp)` top-level loop printing `READY.` and reading lines from `stdin` (relying on FUZIX canonical `termios` for echo/erase/kill, or optional `libreadline.a`).
- **Error recovery:** `ubasic_error()` and `accept_tok()` print `line N: <msg> error.` and `longjmp(err_jmp, 1)` in interactive mode (or `exit(1)` in batch mode).
- **Break handling:** `signal(SIGINT, ...)` sets `volatile sig_atomic_t brk_flag`, polled at the top of `statement()` and during stream waits; prints `BREAK IN line` and preserves state for `CONT`.

## 7. Streams: files and TCP/TLS sockets

One small table of 8 stream handles backs both POSIX files and `libsocket.a` sockets:

```basic
OPEN #1, "data.txt"            rem POSIX file
OPEN #2, "TCP:host:80"         rem TCP client via /dev/sock + NEO-MUX Ch 5
OPEN #3, "TLS:example.com:443" rem Host-terminated TLS via neo_tls_connect()
OPEN #4, "TCP*:8080"           rem TCP listen; accept on first use
PRINT #1, A$; ","; B
INPUT #1, A$, B
GET #2, A$
PUT #2, A$
IF EOF(2) THEN ...
CLOSE #2
```

**FUZIX socket implementation notes:**
- **No `select()`/`poll()`:** FUZIX 0.5 does not yet implement `select()`. Use `O_NDELAY` polling (with a short yield/sleep) or `SIGINT`-interruptible `recv()` (`EINTR`) so `Ctrl-C` always returns to `READY.`.
- **Availability:** Socket streams work in any `tools/neo_term.py` pane (`tty1`–`tty4`) and on `/dev/tty5` when `neo_term.py` is attached on UART A.
- **Line assembly:** `INPUT#` over a socket accumulates bytes into a `static` 256-byte line buffer until `\n` or EOF.

## 8. Upstream defects to fix in Phase 1

1. `CHR$` uses `string_temp(2)` for 1 char - change to `string_temp(1)`.
2. `DIM` allocates with `sizeof(uint8_t*)` and lacks NULL/overflow checks.
3. `FOR` stack overflow is silently ignored - raise an error.
4. `ubasic_find_variable()` uses `varnum <= MAX_VARNUM` (off-by-one).
5. `INPUT` calls `atoi()` on an un-NUL-terminated `read()` buffer.
6. `NEXT` does not unwind nested frames.
7. `charout()` calls `write(1, &c, 1)` per byte - line-buffer it.
8. `DATA` rejects empty items (`4,,5`).

## 9. Memory & stack budget

- **Static / BSS:** ~2.5 KB (`variables[286]` = 1,144 B, array tables = 624 B, `stringblob` = 512 B, stream table + line buffers = ~640 B).
- **Text:** Estimated 28–36 KiB with `libm.a` and `libsocket.a` — comfortably inside the **56 KiB** single-bank limit (`PROGTOP = $F000`), leaving ~18–24 KiB for the `sbrk()` heap (program text + `DIM` arrays).
- **Stack guard:** Cap expression recursion depth (e.g., 16 levels) to stay safely inside the 2,304-byte Bank `$00` stack.

## 10. Phased implementation plan

| Phase | Deliverable | Acceptance criteria | Est. |
|---|---|---|---|
| 0 Fork & baseline | Import upstream into `fuzix/userland/ubasic/`, wire into `build_userland.py` (`--lm` + `libsocket.a`) | `/bin/ubasic hello.bas` runs on FUZIX simulator; host `make tests` passes | 0.5 d |
| 1 I/O & robustness | Line-buffered output, `setjmp` error recovery, `SIGINT`, fix 8 upstream defects | Ctrl-C returns cleanly; malformed input never crashes | 1 d |
| 2 Float core | `typedef float value_t`, `<math.h>`/`libm.a` call sites, float literals, `%.6g` printing, recursion cap | `PRINT 1/3` and `SQR(2)` match host; `/bin/fpu on` accelerates seamlessly | 1-2 d |
| 3 Language completion | `READ`, `RND`, transcendentals, `DEF FN`, `NOT`, `XOR`, `ON...GOTO`, `ELSE`, `STR$` | Classic type-in BASIC programs run unmodified | 2 d |
| 4 Store & REPL | `store.c`, sorted line index, direct mode, `RUN`/`LIST`/`NEW`/`LOAD`/`SAVE`/`CONT`/`CLEAR`/`DELETE`/`BYE` | Interactive session works; `LIST`/`SAVE`/`LOAD` round-trip; `GOTO` fast after edits | 2-3 d |
| 5 Streams | `stream.c`: POSIX files + `TCP:`/`TLS:`/`TCP*:` via `libsocket.a`, `EOF()`, `SIGINT`-safe reads | File I/O and TCP/HTTPS fetch work over NEO-MUX Ch 5; Ctrl-C interrupts reads | 2 d |
| 6 Polish, man & tests | `PRINT USING`, `INKEY$`, `WHILE`/`WEND`; `fuzix/man/src/man1/ubasic.1`; `tests/test_fuzix_ubasic.py` | `man ubasic` renders at 40 & 80 cols; pytest suite passes end-to-end | 1-2 d |

*Removed from Rev B:* Separate Teensy FPU backend phase (already handled transparently by Bank `$25` `Math_ROM.raw` + `libm.a` + `/bin/fpu`).

## 11. Resolved open questions (from Rev B)

1. **MathROM ABI & Teensy FPU:** Already abstracted by `fuzix/build/libc/libm.a` and `<neo_math.h>`.
2. **Compiler `float` & `%f`:** Calypsi 65816 supports first-class `float`; `libm.a` provides float32 `%f`/`%g`.
3. **User-space & stack size:** 56 KiB single-bank (`$1010..$EFFF`); 2,304-byte Bank `$00` stack.
4. **Network channel & socket API:** NEO-MUX Channel 5 on UART A via `libsocket.a` (`/dev/sock0`–`/dev/sock3`); no `select()`, use `O_NDELAY` / `EINTR`.
5. **`PEEK`/`POKE`:** Operates on the process's own address space; hardware I/O in Bank `$00` is kernel-protected.

## 12. Licensing

Upstream BSD-3 (Dunkels / Cox / Chia) - retain all notices. NEO additions may be BSD-3 or GPLv3; if linking against GPLv3 FUZIX library code, distribute the combined work under GPLv3 while preserving the upstream BSD notices.
