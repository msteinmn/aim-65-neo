# AIM-65 NEO uBASIC (`fuzix/userland/ubasic/`)

This directory is a maintained fork of `EtchedPixels/ubasic`, extended into an interactive IEEE-754 floating-point BASIC interpreter with buffered file and network I/O for the **AIM-65 NEO (W65C816S)** FUZIX port.

## Upstream Provenance

| Field | Value |
|---|---|
| Upstream Repository | <https://codeberg.org/EtchedPixels/ubasic> |
| Fork Point / Checkout ID | `master` @ `fbc469a4fe` (2026-07-22, 2D array fix) |
| Upstream License | BSD-3-Clause (Adam Dunkels / Alan Cox / Chia) |
| Build Integration | `fuzix/tools/build_userland.py` (`cc65816` large model `-O1`, `libm.a`, `libsocket.a`) -> `/bin/ubasic` (`MB81` multi-bank executable) |
| Documentation | `web/docs/Fuzix_UNIX/ubasic/uBasic_user_manual.md`, `web/docs/Fuzix_UNIX/ubasic/AIM-65_NEO_UBasic.md`, and `man ubasic` |

---

## Bugs Fixed (from Upstream)

* **`CHR$` string allocation:** Fixed `CHR$` allocating `string_temp(2)` for a 1-character string (changed to `string_temp(1)`).
* **`DIM` allocation & bounds safety:** Fixed `DIM` allocating elements with `sizeof(uint8_t *)` instead of `sizeof(value_t)`, and added `NULL` and overflow checks.
* **`FOR` stack overflow:** Replaced silent `FOR` stack overflow with an explicit runtime error.
* **`NEXT` nested-frame unwinding:** Fixed `NEXT` so nested `FOR` frames unwind properly.
* **Variable table bounds:** Fixed off-by-one `varnum <= MAX_VARNUM` check in `ubasic_find_variable()`.
* **`INPUT` buffer termination:** Fixed `INPUT` calling `atoi()` on an un-NUL-terminated `read()` buffer.
* **Empty `DATA` items:** Fixed `DATA` parsing so empty items (e.g. `4,,5`) are accepted.
* **Per-byte `write()` overhead:** Replaced single-byte `write(1, &c, 1)` calls in `charout()` with line-buffered output.
* **Calypsi 65C816 large-model & stack safety:** Enforced `(char *)NULL` varargs sentinels, kept line/socket buffers `static` or heap-allocated, and capped expression recursion depth for the 2,304-byte Bank `$00` hardware stack.

---

## Enhancements Made

### Floating-Point & Math Acceleration
* **IEEE-754 `float` numeric core:** Replaced `int16_t` `value_t` with single-precision `float` (including fractional `FOR ... STEP`), backed by FUZIX `libm.a` and Flash Bank `$25` `Math_ROM.raw`, with transparent runtime acceleration on the Teensy 4.1 HW FPU via `/bin/fpu` and `<neo_math.h>`.
* **Math functions & constants:** Added `SQR`/`SQRT`, `SIN`, `COS`, `TAN`, `ATN`, `EXP`, `LOG`, `RND[(x)]`, `RANDOMIZE`, `PI`, and right-associative `^` exponentiation.

### Interactive REPL, Store & CLI
* **Interactive REPL (`READY.` prompt):** Added numbered line entry/deletion (`1`–`65534`), immediate direct-mode execution, and commands `LIST`, `DELETE`/`DEL`, `RUN [line]`, `CONT`, `NEW`, `CLEAR`, `SAVE`, `LOAD`, `MEM`, and `BYE`/`QUIT`/`EXIT`/`SYSTEM`.
* **Indexed program store:** Replaced upstream's O(n) line scan with a contiguous program text buffer and sorted line index for O(log n) `GOTO`/`GOSUB` lookups.
* **Error recovery & `Ctrl-C` break:** Added `setjmp`/`longjmp` error recovery in interactive mode and `SIGINT` (`Ctrl-C`) `BREAK` handling with `CONT` resume.
* **CLI modes:** Supports `ubasic` (REPL), `ubasic file.bas` (batch), `ubasic -i file.bas` (preload + REPL), and `ubasic -e '<stmt>'` (single-statement evaluation).

### Language & String Extensions
* **Statements & operators:** Added `READ` (completing `DATA`/`RESTORE [line]`), `LINE INPUT`, `IF ... THEN ... ELSE`, `ON expr GOTO|GOSUB`, `DEF FNx(v) = expr`, `NOT`, `XOR`, and `END`.
* **String functions:** Added `ASC` (alias for `CODE`), `STR$`, `HEX$`, and `INSTR([start,] s$, sub$)`.

### Unified File & Network Stream I/O (`#1`–`#8`)
* **Buffered channels:** Added 8 I/O channels supporting `OPEN #ch, target$ [, mode$]` and `OPEN mode$, #ch, target$`, `PRINT #`, `INPUT #`, `LINE INPUT #`, `EOF(ch)`, and `CLOSE`.
* **Local files:** Supports `"r"`, `"w"`, `"a"`, and `"r+"` modes on FUZIX filesystems.
* **NEO-MUX networking:** Supports `"tcp://host:port"`, `"tls://host:port"` (with SNI via `neo_tls_connect()`), and `"udp://host:port"` (up to 53-byte datagrams) over `/dev/sock0`–`/dev/sock3`, with `Ctrl-C`-interruptible reads.

---

## Licensing

Upstream `ubasic` code is BSD-3-Clause (retain all original notices). AIM-65 NEO additions linked with GPLv3 FUZIX library components are distributed under GPLv3 while preserving the upstream BSD-3 notices.
