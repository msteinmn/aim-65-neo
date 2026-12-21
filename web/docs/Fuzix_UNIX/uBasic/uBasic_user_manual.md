# uBASIC User's Manual (FUZIX on AIM-65 NEO)

**uBASIC** is an interactive, extended Dartmouth/Microsoft-style BASIC interpreter for FUZIX on the AIM-65 NEO (W65C816S). It runs as a multi-bank (`MB81`) 65816 executable featuring single-precision IEEE-754 floating-point math (accelerated by the AIM-65 NEO Math ROM and optional Teensy FPU), a full interactive REPL (Read–Eval–Print Loop), buffered file I/O, and built-in TCP, TLS, and UDP networking over the NEO-MUX socket stack.

---

## 1. Starting uBASIC

You can launch `ubasic` from the FUZIX shell in four ways:

    # 1. Start the interactive REPL (READY. prompt)
    ubasic

    # 2. Run a BASIC program file non-interactively
    ubasic /tmp/hello.bas

    # 3. Preload a program file and enter the interactive REPL
    ubasic -i /tmp/hello.bas

    # 4. Evaluate a single immediate statement and exit
    ubasic -e 'PRINT "SQRT(2) = "; SQRT(2); "  PI = "; PI'

You can also consult the built-in manual page at any time from FUZIX:

    man ubasic

---

## 2. The Interactive REPL (Read–Eval–Print Loop)

When started interactively, uBASIC displays `READY.` and accepts either **numbered program lines** (stored in memory) or **immediate statements** (executed right away).

### Editing & Managing Programs

- **`<line> <statement>`** — Insert or replace a program line (line numbers `1` through `65534`).
- **`<line>`** — Entering a bare line number deletes that line.
- **`LIST [first][-last]`** — Display stored program lines in sorted order (e.g., `LIST`, `LIST 100`, `LIST 10-50`, `LIST 100-`, `LIST -50`).
- **`DELETE first[-last]`** (alias **`DEL`**) — Delete a single line or an inclusive range of lines.
- **`RUN [line]`** — Reset variables, close open I/O channels, and execute from the first line or from `line`.
- **`CONT`** — Resume execution after `STOP` or `Ctrl-C` (`BREAK`). Editing the program or running `NEW`/`CLEAR` invalidates `CONT`.
- **`NEW`** — Erase the stored program and reset all variables, arrays, and open channels.
- **`CLEAR`** — Reset variables, arrays, and open channels while keeping the stored program.
- **`SAVE ["filename"]`** — Save the current program as plain ASCII text. If omitted, reuses the last loaded or saved filename.
- **`LOAD ["filename"]`** — Load an ASCII BASIC program from disk. If omitted, reuses the last filename.
- **`MEM`** — Display the number of stored lines and program text bytes used.
- **`BYE`** (aliases **`QUIT`**, **`EXIT`**, **`SYSTEM`**) — Close all open channels and return to the FUZIX shell.

### Quick REPL Session

    # ubasic
    READY.
    10 A = 10 : B = 20
    20 PRINT "SUM ="; A + B
    LIST
    10 A = 10 : B = 20
    20 PRINT "SUM ="; A + B
    READY.
    RUN
    SUM =30
    READY.
    SAVE "/tmp/sum.bas"
    READY.
    BYE

---

## 3. Language Reference

### Variables and Arrays

- **Numeric variables:** `A` through `Z` and `A0` through `Z9` (IEEE-754 single-precision floating point).
- **String variables:** `A$` through `Z$` (single letter followed by `$`, up to 255 characters each).
- **Arrays:** Allocated with `DIM` for 1D or 2D numeric or string arrays (up to 8,192 elements total), respecting `OPTION BASE 0` (default) or `OPTION BASE 1`.

    10 OPTION BASE 1
    20 DIM X(10), M(4, 4), N$(5)

### Operators (Highest to Lowest Precedence)

1. `^` — Exponentiation (right-associative: `2 ^ 3 ^ 2` evaluates to `512`)
2. Unary `+`, `-`
3. `*`, `/`, `MOD`
4. `+`, `-` (and `+` for string concatenation)
5. `=`, `<>`, `<`, `<=`, `>`, `>=`
6. `NOT`, `AND`, `OR`, `XOR`
7. Bitwise `&`, `|`

### Built-in Functions

- **Math:** `ABS(x)`, `SGN(x)`, `INT(x)`, `SQR(x)` / `SQRT(x)`, `SIN(x)`, `COS(x)`, `TAN(x)`, `ATN(x)`, `EXP(x)`, `LOG(x)`, `RND[(x)]`, `PI`
- **User-defined functions:** `DEF FNx(v) = expr` (for example, `DEF FNC(F) = (F - 32) * 5 / 9`)
- **Strings:** `LEN(s$)`, `ASC(s$)` / `CODE(s$)`, `VAL(s$)`, `CHR$(n)`, `STR$(n)`, `HEX$(n)`, `LEFT$(s$, n)`, `RIGHT$(s$, n)`, `MID$(s$, start, len)`, `INSTR([start,] s$, sub$)`
- **System & I/O:** `PEEK(addr)`, `POKE addr, val`, `EOF(ch)`

### Core Statements

- **Output & Screen:** `PRINT` (or `?`), `TAB(n)`, `AT row, col`, `CLS`
- **Input:** `INPUT ["prompt";] var [, var ...]`, `LINE INPUT ["prompt";] s$`
- **Flow Control:** `IF cond THEN stmt [ELSE stmt]`, `FOR v = start TO stop [STEP s] ... NEXT [v]`, `GOTO line`, `GOSUB line ... RETURN`, `ON expr GOTO|GOSUB l1, l2, ...`
- **Data:** `DATA v1, v2, ...`, `READ var [, ...]`, `RESTORE [line]`
- **Misc:** `LET`, `REM`, `RANDOMIZE`, `STOP`, `END`

Multiple statements may be placed on a single line separated by colons (`:`).

---

## 4. File and Network Stream I/O

uBASIC provides **8 buffered I/O channels (`#1` through `#8`)** that work identically for local FUZIX files and network sockets.

### Syntax

    OPEN #ch, target$ [, mode$]
    OPEN mode$, #ch, target$
    PRINT #ch, expr [; expr ...]
    INPUT #ch, var [, var ...]
    LINE INPUT #ch, s$
    EOF(ch)
    CLOSE [#ch [, #ch ...]]

### File Modes

- `"r"` — Read existing file (default if mode is omitted)
- `"w"` — Create or truncate file for writing
- `"a"` — Append to file (creates if missing)
- `"r+"` — Read and write existing file

### Network Endpoints

Pass a URI as `target$` to open a network socket through FUZIX `/dev/sock0..3` (NEO-MUX):

- **`"tcp://host:port"`** — Plain TCP stream (supports both IPv4 addresses and DNS hostnames)
- **`"tls://host:port"`** — Encrypted TLS/SSL stream with SNI (via `neo_tls_connect`)
- **`"udp://host:port"`** — UDP datagram channel (up to 53 bytes per datagram on FUZIX NEO-MUX)

Pressing **`Ctrl-C`** cleanly interrupts blocking `INPUT #` or `LINE INPUT #` calls and returns to the `READY.` prompt. Calling `CLOSE` with no arguments flushes and closes all open channels.

---

## 5. Fun Examples

### Example 1: ASCII Sine Wave Plotter (IEEE-754 Math)

Plots a smooth sine wave across the terminal using `PI`, `SIN`, and `TAB`:

    10 REM --- ASCII Sine Wave Plotter ---
    20 CLS
    30 PRINT "AIM-65 NEO IEEE-754 SINE WAVE"
    40 FOR A = 0 TO 360 STEP 15
    50   R = A * PI / 180
    60   X = INT(20 + 18 * SIN(R))
    70   PRINT TAB(X); "*"
    80 NEXT A
    90 END

---

### Example 2: High-Score Logbook (Local File I/O)

Writes structured records to `/tmp/scores.txt`, appends a new entry, and reads them back with `INPUT #` and `EOF()`:

    10 REM --- Write & Append High Scores ---
    20 OPEN #1, "/tmp/scores.txt", "w"
    30 PRINT #1, "1000, "; CHR$(34); "ADA"; CHR$(34)
    40 PRINT #1, "850, "; CHR$(34); "GRACE"; CHR$(34)
    50 CLOSE #1
    60 OPEN "a", #1, "/tmp/scores.txt"
    70 PRINT #1, "1250, "; CHR$(34); "NEO"; CHR$(34)
    80 CLOSE #1
    90 REM --- Read Back Until EOF ---
    100 OPEN #1, "/tmp/scores.txt", "r"
    110 PRINT "=== HIGH SCORES ==="
    120 IF EOF(1) THEN GOTO 160
    130 INPUT #1, S, N$
    140 PRINT N$; TAB(12); S
    150 GOTO 120
    160 CLOSE #1
    170 END

---

### Example 3: Live Weather Report from BASIC (TCP)

Connects to `wttr.in` over plain TCP port 80, sends an HTTP/1.0 request, skips the response headers, and prints the live weather for any city you type:

    10 REM --- Live Weather Report via TCP ---
    20 LINE INPUT "City (e.g. Thun, Zurich, London): "; C$
    30 IF LEN(C$) = 0 THEN C$ = "Thun"
    40 PRINT "Fetching weather for "; C$; "..."
    50 OPEN #1, "tcp://wttr.in:80"
    60 PRINT #1, "GET /"; C$; "?format=3 HTTP/1.0"
    70 PRINT #1, "Host: wttr.in"
    80 PRINT #1, "User-Agent: curl/7.0"
    90 PRINT #1, ""
    100 REM --- Skip HTTP headers until blank line ---
    110 IF EOF(1) THEN GOTO 180
    120 LINE INPUT #1, L$
    130 IF LEN(L$) > 0 THEN GOTO 110
    140 REM --- Print response body ---
    150 IF EOF(1) THEN GOTO 180
    160 LINE INPUT #1, L$
    170 IF LEN(L$) > 0 THEN PRINT L$ : GOTO 150
    180 CLOSE #1
    190 END

---

### Example 4: Encrypted HTTPS Fetch (TLS)

Fetches a web page over **TLS** (`tls://`) directly from BASIC on the 65816, displaying the HTTP status line and the first 15 lines of the response:

    10 REM --- HTTPS (TLS) Page Reader ---
    20 OPEN #1, "tls://example.com:443"
    30 PRINT #1, "GET / HTTP/1.0"
    40 PRINT #1, "Host: example.com"
    50 PRINT #1, "Connection: close"
    60 PRINT #1, ""
    70 N = 0
    80 IF EOF(1) THEN GOTO 130
    90 LINE INPUT #1, L$
    100 PRINT L$
    110 N = N + 1
    120 IF N < 15 THEN GOTO 80
    130 CLOSE #1
    140 PRINT "--- Done ("; N; " lines) ---"
    150 END

---

### Example 5: Interactive TCP Chat / Echo Client

Connects to any TCP echo server or netcat listener (for example, `nc -l 9000` on your host machine) and lets you send lines interactively until you type `quit`:

    10 REM --- Interactive TCP Client ---
    20 LINE INPUT "Server (host:port): "; H$
    30 OPEN #1, "tcp://" + H$
    40 PRINT "Connected! Type a message (or 'quit' to exit)."
    50 LINE INPUT "> "; M$
    60 IF M$ = "quit" THEN GOTO 100
    70 PRINT #1, M$
    80 IF NOT EOF(1) THEN LINE INPUT #1, R$ : PRINT "< "; R$
    90 GOTO 50
    100 CLOSE #1
    110 PRINT "Disconnected."
    120 END

---

### Example 6: UDP Ping / Sensor Messenger (UDP)

Sends a short UDP datagram (keep messages under 53 bytes on FUZIX NEO-MUX) and prints the reply. You can test it against a tiny Python UDP echo server on your host:

    10 REM --- UDP Ping Client ---
    20 LINE INPUT "UDP target (host:port): "; T$
    30 OPEN #2, "udp://" + T$
    40 FOR I = 1 TO 3
    50   PRINT #2, "PING #" + STR$(I) + " FROM AIM-65 NEO"
    60   LINE INPUT #2, R$
    70   PRINT "Reply "; I; ": "; R$
    80 NEXT I
    90 CLOSE #2
    100 END

---

## 6. Tips & Troubleshooting

- **String variable names:** Remember that string variables are single-letter (`A$`–`Z$`), whereas numeric variables can be `A`–`Z` or `A0`–`Z9`.
- **Stopping a runaway loop or blocked socket:** Press `Ctrl-C` to break cleanly back to `READY.`. You can inspect variables with `PRINT X` and resume with `CONT`.
- **UDP payload size:** On FUZIX NEO-MUX, each `udp://` datagram is limited to 53 payload bytes; longer writes are automatically split into 53-byte chunks.
- **Socket slot limit:** FUZIX provides 4 simultaneous network sockets (`/dev/sock0`–`/dev/sock3`). Always `CLOSE #ch` when finished so slots are returned to the system.
