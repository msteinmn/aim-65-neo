# FUZIX Screen Editor (`nano`) — Architecture, Design & Implementation Specification

**Target Document:** `./web/docs/Fuzix_UNIX/Editor/Fuzix-Nano_Editor_Spec.md`
**User Documentation:** `./web/docs/Fuzix_UNIX/Editor/Fuzix-Nano_User_Guide.md`
**Target Binary:** `/bin/nano` (FUZIX userland on AIM-65 NEO, `MB81` multi-bank executable)
**Source Location:** `fuzix/userland/nano/` (C89/C99, Calypsi 65816 24-bit large model)
**Status:** **Implemented & Verified** (Phases 1–5 + Performance/UX Polish + v2 features)
**Terminal Targets:** Standard ANSI/VT100 serial terminals (`/dev/tty1`), Web Terminal Concentrator (`xterm.js` over NEO-MUX v1 `/dev/tty1`–`/dev/tty4`), and standalone RP2040 80x24 LCD + CH9350 keyboard (`/dev/tty5`)
**Design Lineage:** Keybindings, prompts, and 5-level incremental redraw semantics carried over from the AIM-65 NEO Monitor/SD-DOS 65C816 screen editor, re-architected around POSIX `termios`, dynamic terminal sizing, VT100 hardware scroll regions (`DECSTBM`), and a 512 KiB bank-paged gap buffer.

---

## 1. Executive Overview & Goals

Upstream FUZIX ships `ed`, `vile` (`/bin/vi`), and `fleamacs` (`/bin/ue`), but provides no modeless `nano`-style screen editor. The AIM-65 NEO Monitor/SD-DOS already includes a custom 65C816 assembly `nano` clone, but that implementation owns physical RAM banks `$07`–`$1F` directly, uses fixed `$204000` Flash entry points, assumes a static 24x80 geometry, and calls Bank `$00` Monitor/SD-DOS I/O trampolines.

`/bin/nano` is a native FUZIX screen editor written in portable Calypsi C that preserves identical muscle memory from the Monitor editor while operating as a clean, multi-user POSIX process with 512 KiB large-file capacity.

### Primary Goals

* **Dynamic Terminal Geometry:** Automatically discovers the active terminal's exact row and column count (both in regular serial terminals and in the Web Terminal Concentrator) and adapts the viewport, status bar, and help bars accordingly, with live re-detection on redraw (`^L`) and `SIGWINCH`.
* **Zero External UI Dependencies:** Pure POSIX `termios` + direct VT100/ANSI escape sequences—no `ncurses` or `libtermcap` runtime overhead.
* **Fast Incremental Rendering & Hardware Scrolling:** Retains the Monitor editor's 5-level redraw strategy paired with a 512-byte batched output buffer, **1-line VT100 hardware scroll regions (`DECSTBM`)** (~15x less I/O on single-line scrolling), and a **64-key paste-batching input drain** so typing and pasting stay responsive over 115200-baud UART, NEO-MUX COBS framing, and the `/dev/tty5` I2C LCD.
* **Familiar Nano UX:** Matches the Monitor editor's keybindings (`^O`, `^R`, `^W`, `^\`, `^K`, `M-6`, `^U`, `^_`, `^A`, `^E`, `^Y`, `^V`, `^L`, `^D`, `^X`) while adding Unix CLI conventions (`nano [-T] [-i] [-D] [+line] [file]`), horizontal scrolling, `^C` cursor/buffer info, `^G` help overlay, `M-w` repeat search, `M-i` auto-indent, and `M-d` DOS CRLF save preservation.
* **Zero Allocator Churn & 512 KiB Multi-Bank Capacity:** Uses a 32 KiB bank-paged gap buffer with 32-bit offsets across **8 extra 64 KiB `MB81` RAM banks (512 KiB)**, with automatic fallback to a 10 KiB Bank-0 heap buffer if linked single-bank (`0x5243`).

### Explicit Non-Goals

* Syntax highlighting, regex search, mouse reporting, multiple simultaneous file buffers, or UTF-8 wide-character grapheme clustering (7-bit ASCII / 8-bit byte-per-cell model).
* Soft line wrapping (horizontal scrolling with reverse-video `<` / `$` overflow markers keeps line numbering exact for assembly, C, and Python source files).

---

## 2. Architecture Overview

The editor is organized into five strict layers so buffer mechanics, escape parsing, file I/O, and terminal rendering can be compiled and unit-tested on the host (macOS/Linux `cc` with ASAN+UBSAN) as well as cross-compiled for FUZIX with Calypsi 65816.

    +---------------------------------------------------------------+
    |                 main.c  (CLI, Main Loop, Dispatch)            |
    |  - MB81 NeoMbInfo bank discovery ($0000) + 64-key paste drain |
    +-------------------------------+-------------------------------+
    |       view.c (UI Layer)       |      file_io.c (POSIX I/O)    |
    |  - Dynamic layout (R x C)     |  - Bank-0 staged 512 B I/O    |
    |  - 5-level incremental redraw |  - CRLF/LF load & DOS save    |
    |  - DECSTBM 1-line HW scroll   |  - ^O WriteOut / ^R ReadFile  |
    |  - Prompts & ^G Help overlay  |                               |
    +---------------+---------------+---------------+---------------+
    |  term.c (VT100 & Input)       |   gapbuf.c (Text Buffer)      |
    |  - termios raw mode & restore |  - 32 KiB bank-paged gap buf  |
    |  - CPR (ESC[6n) size probe    |  - uint32_t cursor/gap math   |
    |  - CSI/SS3/Meta key decoder   |  - Cut/Copy ring buffer       |
    |  - 512 B buffered stdout      |  - Search, replace, indent    |
    +---------------+---------------+---------------+---------------+
    |            FUZIX libc.a / Kernel Syscalls (Bank $27 XIP)      |
    +---------------------------------------------------------------+

### Source Tree

    fuzix/userland/nano/
      nano.h                Shared constants, structs, keycodes, module prototypes
      main.c                CLI parsing (-T, -i, -D, +line, file), MB81 init, main loop, key dispatch
      gapbuf.c              32 KiB bank-paged gap buffer, navigation, auto-indent, cut/paste, search/replace
      term.c                termios raw mode, terminal size probe, key parser, buffered VT100
      view.c                Viewport management, DECSTBM 1-line scroll, incremental redraw, prompts, ^G help
      file_io.c             Bank-0 staged POSIX file load/insert/save, CRLF preservation
      test_gapbuf.c         Host C unit suite (8 test groups, including 300 KiB across 16 non-contiguous pages)
      test_term_view.c      Host C unit suite (3 test groups: CPR, escape keys, dynamic layouts & DECSTBM)
      test_file_prompts.c   Host C unit suite (2 test groups: POSIX I/O, CRLF round-trip, interactive prompts)
    fuzix/man/src/man1/
      nano.1                On-target manual page (built into /usr/man by man/tools/build_corpus.py)
    tests/
      test_fuzix_nano.py    8-test battery (4 fast host C tests + 4 @pytest.mark.slow FUZIX simulator tests)

---

## 3. Memory & Bank-Paged Gap Buffer Design (`gapbuf.c`)

### 3.1 Why a Bank-Paged Gap Buffer

The Monitor editor's packed per-bank line table (`[len][chars...]`, capped at 250 bytes/line) required cross-bank `MVN`/`MVP` trampolines and shifting a 3-byte table across up to 8,192 rows on every split or join. Meanwhile, `kilo`-style per-line `malloc`/`realloc` causes heap fragmentation inside a 64 KiB FUZIX bank, and a single flat pointer cannot index past 64 KiB on Calypsi 65816 (nor span non-contiguous physical RAM banks allocated by FUZIX's `MB81` loader).

A **32 KiB bank-paged gap buffer** solves all three:

    pages[idx >> 15][(uint16_t)(idx & 0x7FFF)]

    |<---- pre-gap text ---->|<---- free gap ---->|<---- post-gap text ---->|
    0                    gap_start              gap_end                  buf_cap

    Logical length  = gap_start + (buf_cap - gap_end)
    Free bytes      = gap_end - gap_start
    Cursor position = gap_start  (always sits immediately before the gap)

* **O(1) Typing, Backspace & `^K` Cut:** Inserting a character writes into `pages[gap_start >> 15]`; Backspace decrements `gap_start--`; Delete increments `gap_end++`; `gb_cut_line()` only rescans `top_off` if `top_row >= line_count`.
* **Signed 16-bit Safe Intra-Page Offsets:** Splitting each 64 KiB physical `MB81` bank into two 32 KiB pages (`bank:$0000` and `bank:$8000`) keeps every intra-page offset strictly within `0..32767`.
* **Overlap-Safe Cross-Bank Moves:** `gb_raw_move()` splits multi-bank `memmove()` operations at 32 KiB page boundaries in `<= 16 KiB` chunks.
* **Page-Direct Scanning:** `gb_sync_cursor_coords()` and `gb_next_line_off()` scan directly inside each 32 KiB page pointer rather than calling `gb_char_at()` per byte.
* **Zero Dynamic Allocation During Editing:** Under `MB81`, `init_multibank_buffer()` in `main.c` reads `struct neo_mb_info` (`magic == 0x424D`) written at `base_bank:$0000` by `neo_exec_load_extra()` and maps all `ram_banks` (`phys_bank[code_banks .. total_banks - 1]`) with zero Bank-0 heap allocation.

### 3.2 Calypsi 65816 16-bit `int` vs. 24-bit Pointer Invariants

On Calypsi 65816 in large data model, pointers are 24-bit while `int` (and `size_t`) is 16-bit:

* Every buffer index, length, and byte count uses explicit **`uint32_t`** (`gap_start`, `gap_end`, `cap`, `top_off`, `cur_line_off`).
* Every row and column counter uses **`uint16_t`** (supporting up to 65,535 lines and arbitrarily wide lines).
* Internally, all line breaks are stored as a single Unix LF (`\n`, `0x0A`).

### 3.3 Core Buffer State

    typedef struct {
        char     *pages[NANO_MAX_PAGES]; /* 32 KiB backing pages (up to 32 = 1 MiB) */
        uint8_t   num_pages;             /* Active page slots in pages[] */
        uint32_t  cap;                   /* Total allocated capacity in bytes */
        uint32_t  gap_start;             /* Byte offset of cursor & start of gap */
        uint32_t  gap_end;               /* Byte offset of first byte after gap */

        uint16_t  line_count;            /* Total lines (>= 1) */
        uint16_t  cur_row;               /* 0-based cursor line */
        uint16_t  cur_col;               /* 0-based byte column within current line */
        uint16_t  pref_col;              /* Preferred visual column across Up/Down */
        uint32_t  cur_line_off;          /* Logical offset of start of cur_row */
        uint32_t  top_off;               /* Logical offset of start of top_row */
        uint16_t  top_row;               /* 0-based first visible line */
        uint16_t  col_offset;            /* Horizontal scroll offset in visual columns */

        uint8_t   tab_width;             /* Tab stop width (default 4) */
        uint8_t   dirty;                 /* Non-zero if modified since last load/save */
        uint8_t   crlf_source;           /* 1 if loaded file used CRLF endings */
        uint8_t   truncated;             /* 1 if load hit capacity limit */
        uint8_t   binary_stripped;       /* 1 if NUL bytes were stripped on load */
        /* Cut/Copy ring & Search/Replace buffers ... */
    } GapBuf;

Maintaining `cur_line_off` and `top_off` incrementally during `Up`/`Down`/`PgUp`/`PgDn`/`Enter`/`Backspace` avoids rescanning from offset 0 on every keypress, keeping single-line edits and scrolling O(line length) rather than O(file size).

### 3.4 Cut/Copy Buffer & Search State

* **Cut Buffer:** Fixed `2,048`-byte static buffer (`cut_buf`, `cut_len`) supporting both single-line copy (`M-6`) and consecutive multi-line `^K` cuts (resetting `cut_len` as soon as any non-`^K` command runs, matching GNU `nano`).
* **Search & Replace Buffers:** `search_buf[81]` and `replace_buf[81]` (remembered across invocations so pressing `^W` + `Enter` or `M-w` repeats the previous search immediately).

### 3.5 Memory Sizing: Single-Bank Fallback (`0x5243`) vs. Shipped Multi-Bank (`MB81`)

| Build Target | Binary Size | Bank Layout | Gap Buffer Size | Max Editable File | Notes |
|---|---|---|---|---|---|
| **Shipped: Multi-Bank (`MB81`)** | ~50 KiB (`a_hints = 0x88`) | `code+0, bss+0, ram+8` (9 banks total) | **512 KiB** (16 x 32 KiB pages) | 512 KiB / 65,535 lines | Uses 9 of 31 RAM banks (`MAX_MAPS = 31`); configurable up to 14 extra banks (896 KiB) via `build_userland.py`. |
| **Single-Bank Fallback (`0x5243`)** | ~50 KiB | 1 bank (`u_page`) | 10 KiB (`malloc` with 2 KiB stack guard) | 10 KiB | Automatic fallback if linked without `MB81` trailer. |

---

## 4. Terminal I/O, Dynamic Sizing & Performance (`term.c`)

### 4.1 Raw Mode & Safe Teardown

On startup, `term_init()` verifies `isatty(STDIN_FILENO)` and `isatty(STDOUT_FILENO)`, saves the original `struct termios`, registers an `atexit()` cleanup hook plus signal handlers (`SIGTERM`, `SIGHUP`, `SIGWINCH`), and enables raw mode:

* **Input flags (`c_iflag`):** Clear `ICRNL`, `IXON`, `BRKINT`, `INPCK`, `ISTRIP`.
* **Output flags (`c_oflag`):** Clear `OPOST`.
* **Local flags (`c_lflag`):** Clear `ECHO`, `ICANON`, `ISIG`, `IEXTEN`.
* **Control chars (`c_cc`):** Default `VMIN = 1, VTIME = 0` for blocking idle waits; temporarily switched to `VMIN = 0, VTIME = 1` for non-blocking escape-sequence disambiguation, CPR probing, and paste-batching.

On exit (normal `^X` or fatal signal), `term_exit()` resets the VT100 scroll region (`ESC[r`), resets attributes (`ESC[0m`), shows the cursor (`ESC[?25h`), moves to the bottom row, emits `\r\n`, flushes stdout, and restores the saved `termios`.

### 4.2 Dynamic Rows & Columns Detection Protocol

#### Priority & Fallback Chain (`term_detect_size()`)

1. **Primary: ANSI Cursor Position Report (CPR) Probe**
   * Flush stale output and write `ESC 7` + `ESC[999;999H` + `ESC[6n`.
   * Read from `STDIN_FILENO` with a bounded timeout of **300 ms**, scanning for `ESC [ <rows> ; <cols> R`.
   * Any non-CPR type-ahead bytes are preserved in a 16-byte pushback ring (`pb_buf`).
   * Immediately restore cursor position (`ESC 8`).
2. **Fallback 1: `ioctl(STDOUT_FILENO, TIOCGWINSZ, &ws)`** (`ws_row > 0 && ws_col > 0`).
3. **Fallback 2: Environment Variables (`$LINES`, `$COLUMNS`)**.
4. **Fallback 3: Safe Default (`24` rows x `80` columns)** (matches standalone RP2040 LCD).

Dimensions are clamped to `rows in [6 .. 200]` and `cols in [20 .. 255]`. Pressing `^L` or receiving `SIGWINCH` re-runs `term_detect_size()` and performs `REDRAW_FULL`.

#### Behavior Across All Three AIM-65 NEO Terminal Environments

| Environment | Transport | CPR (`ESC[6n`) Reply? | Expected Size Behavior |
|---|---|---|---|
| **Regular Terminal** (macOS Terminal, iTerm2, `screen`, `minicom`, `picocom`, PuTTY) | USB-UART A (`/dev/tty1`) | Yes (all VT100/ANSI emulators) | Exact live window rows & cols on launch and on `^L`. |
| **Web Terminal Concentrator** (`./run_sim.sh --web` / `tools/neo_term.py`) | NEO-MUX v1 COBS (`/dev/tty1`–`/dev/tty4`, `xterm.js`) | Yes (`xterm.js` responds natively to `ESC[6n`) | Exact browser pane rows & cols per virtual terminal, including resized panes on `^L`. |
| **Standalone Local Console** (`/dev/tty5`) | RP2040 SPI LCD + CH9350 USB kbd | Fallback if RP2040 does not echo CPR | Cleanly falls back after 300 ms to `24x80` with zero hangs or garbage output. |

### 4.3 Input Escape Sequence Decoder & Paste-Batching

* **Standalone `ESC` Disambiguation:** 50 ms timeout distinguishes bare `Esc` (`KEY_ESC`) from CSI/SS3/Meta sequences.
* **CSI (`ESC [`):** `A`/`B`/`C`/`D` (arrows), `H`/`F` and `1~`/`4~`/`7~`/`8~` (Home/End), `3~` (`KEY_DEL`), `5~`/`6~` (PgUp/PgDn); modified CSI sequences (`ESC[1;5C`) are drained cleanly to the final byte (`0x40..0x7E`).
* **SS3 (`ESC O`):** `A`/`B`/`C`/`D`/`H`/`F`.
* **Meta / Alt (`ESC <char>`):** `ESC 6` (`KEY_META_6`), `ESC g`/`G` (`KEY_META_G`), `ESC <`/`>` (`KEY_META_LT`/`GT`), `ESC w`/`W` (`KEY_META_W`), `ESC i`/`I` (`KEY_META_I`), `ESC d`/`D` (`KEY_META_D`).
* **Paste-Batching (`main.c` + `term.c`):** After each blocking keypress, `main()` drains up to 64 already-queued keys via `term_read_key_nonblock()` before calling `view_refresh()` once. Paired with NEO-MUX v1 `MUX_CREDIT` backpressure in `fuzix/platform-neo/devtty.c` and raw-mode paste pacing in `tools/neo_term.py`, pasted multi-line blocks do not overflow FUZIX's 256-byte kernel TTY RX ring.

### 4.4 Buffered VT100 Output & Kernel TX Bursting

* Every screen refresh appends VT100 commands and text bytes into a static `512`-byte output buffer (`out_buf`) and flushes with `write(STDOUT_FILENO, out_buf, out_len)` only when full or at the end of `view_refresh()`.
* Multi-row refreshes are wrapped in `ESC[?25l` (hide cursor) ... `ESC[?25h` (show cursor) and use minimal decimal ANSI coordinates (`ESC[%d;%dH`).
* In `fuzix/platform-neo/devtty.c`, `uart_tx_burst()` bursts up to 64 bytes into the XR68M752 TX FIFO per `LSR & 0x20` check inside `mux_send_frame()`, accelerating screen redraws system-wide.

---

## 5. User Interface & Keybinding Specification (`view.c`)

### 5.1 Dynamic Screen Layout (`R` rows x `C` columns)

    Row 0                  : Text line (top_row + 0)          [width = C]
    ...
    Row R - 4              : Text line (top_row + R - 4)      [width = C]
    Row R - 3 (STATUS_ROW) : Reverse-video status / prompt    [width = C]
    Row R - 2 (HELP_ROW_1) : Shortcut bar row 1               [width = C]
    Row R - 1 (HELP_ROW_2) : Shortcut bar row 2               [width = C]

    text_rows = R - 3  (minimum 3 text rows when R = 6)

* **Horizontal Scrolling:** Tab-aware (`TAB_WIDTH = 4`) horizontal panning with reverse-video `<` (left) and `$` (right) overflow indicators.
* **Adaptive Status Bar:** Full layout on `>= 76` columns:
  ` Ln 0001/0120  Col 001  [Modified]  File: main.s       Mem: 012/512kB`
  Shows `[DOS]` / `[Mod][DOS]` when DOS CRLF save format is active; drops `Mem:` below 72 cols and truncates `File:` from the left (`...name`) on narrow panes.
* **1-Line VT100 Hardware Scrolling (`DECSTBM`):** When stepping 1 line past the viewport edge with unchanged `col_offset`, `view_refresh()` sets `ESC[1;<text_rows>r`, emits `\n` (scroll up) or `ESC M` (reverse index), draws only the 1 newly exposed row, restores `ESC[r`, and updates the status bar (~15x less I/O than `REDRAW_FULL`).
* **Viewport Centering:** `+line`, `^_` / `M-g` GoTo, and `^W` / `M-w` Search center the target line vertically via `view_center_cursor()`.

### 5.2 5-Level Incremental Redraw Modes

| Mode | Name | Work Performed | Triggered By |
|---|---|---|---|
| `0` | `REDRAW_NONE` | Move hardware cursor only | Unhandled keys / no-op |
| `1` | `REDRAW_NAV` | Update status bar + move cursor (uses `DECSTBM` for 1-line vertical scroll; upgrades to `3` on larger jumps or `col_offset` change) | Arrows, `^A`, `^E`, `^B`, `^F`, `^Y`, `^V`, `^C`, `M-i`, `M-d` |
| `2` | `REDRAW_LINE` | Redraw active screen row (`cur_row - top_row`) + status bar + move cursor | Printable char, `Tab`, in-line `BS`/`^D` |
| `3` | `REDRAW_FULL` | Redraw all `text_rows`, status bar, and help bars + move cursor | Startup, `^L`, page scroll, `^O`, `^R`, `^G`, `^_`, `^W`, replace |
| `4` | `REDRAW_FROM_CUR` | Redraw from `max(0, cur_row - top_row - 1)` down to `text_rows - 1` + status bar | `Enter` split, EOL `^D`/`BS` join, `^K` cut, `^U` paste |

### 5.3 Complete Keybinding Table

| Key | Action | Parity with Monitor Editor |
|---|---|---|
| Arrows / `^B` `^F` `^P` `^N` | Move cursor Left/Right/Up/Down | Monitor + adds `^P`/`^N` |
| `^A` / `Home`, `^E` / `End` | Beginning / end of line | Monitor + adds `Home`/`End` |
| `^Y` / `PgUp`, `^V` / `PgDn` | Page up / down (`text_rows` lines) | Monitor exact |
| `M-<` / `M->` | Jump to start / end of file | New Unix convenience |
| `^_` / `M-g` | Go to line number (centers viewport) | Monitor exact + centering |
| Printable (`0x20`–`0x7E`) | Insert character at cursor | Monitor exact |
| `Enter` (`\r` / `\n`) | Split line at cursor (preserves indent when `-i`/`M-i` active) | Monitor + auto-indent |
| `BS` (`0x08`) / `DEL` (`0x7F`) | Backspace (joins previous line at col 0) | Monitor exact |
| `^D` / `Delete` (`ESC[3~`) | Delete char under cursor (joins next line at EOL) | Monitor exact |
| `Tab` (`0x09`) | Expand to 4-col spaces (or literal `\t` with `-T`) | Monitor default (4 spaces) |
| `^K` | Cut current line (consecutive `^K` appends to cut buffer) | Monitor + multi-line cut |
| `M-6` (`ESC 6`) | Copy current line to cut buffer | Monitor exact |
| `^U` | Paste (uncut) cut buffer | Monitor exact |
| `^W` / `M-w` | Forward search (with wrap-around) / repeat last search | Monitor + wrap + `M-w` |
| `^\` | Search & Replace (`[Y]es [N]o [A]ll [Esc] Cancel`) | Monitor exact |
| `^O` | WriteOut (prompt filename, save to disk) | Monitor UX -> POSIX file |
| `^R` | Read File (insert file at cursor, or load into empty buffer) | Monitor UX -> POSIX file |
| `^C` | Show cursor line/column/byte position and buffer capacity | New Unix `nano` parity |
| `^G` | Show built-in keybinding reference overlay | New Unix `nano` parity |
| `M-i` / `M-d` | Toggle auto-indent / DOS (`CRLF`) save format | New v2 convenience |
| `^L` | Re-detect terminal rows/cols and full redraw | Monitor + dynamic resize |
| `^X` | Exit (prompts `Save modified buffer? (Y/N/^C)` if dirty) | Monitor exact |

---

## 6. POSIX File I/O & CLI Specification (`file_io.c`)

### 6.1 Command-Line Interface

    nano [-T] [-i] [-D] [+line] [filename]

* `filename`: Loads existing file or opens a clean `[ New File ]` buffer bound to `filename`.
* `+line`: Optional 1-based starting line number (centered on screen).
* `-T`: Insert literal `\t` tab characters instead of 4-column space expansion.
* `-i`: Enable auto-indent on `Enter` (toggle at runtime with `Alt-i`).
* `-D`: Save in DOS `CRLF` format (auto-enabled when loading a CRLF file; toggle with `Alt-d`).

### 6.2 Loading (`file_load()`) & Bank-0 Staged Saving (`file_save()`)

* Reads in `512`-byte Bank-0 stack chunks (`FILE_IO_CHUNK = 512`), normalizing `\r\n` to `\n`, stripping NUL bytes, and auto-enabling `save_crlf = 1` when CRLF is detected.
* Saves by streaming logical text through a `512`-byte Bank-0 stack buffer via `gb_copy_range()` so FUZIX `write()` syscalls always read from Bank 0 regardless of which extra `MB81` RAM banks hold the text. When `save_crlf` is set, `\n` is expanded back to `\r\n`.

---

## 7. Build System, Packaging & Docs Integration

1. **`fuzix/tools/build_userland.py`:** Builds `nano` as `multibank(code+0, bss+0, ram+8)` (~50 KiB `nano.bin`, `a_hints = 0x88`, 512 KiB RAM buffer).
2. **`fuzix/tools/mk_sdcard.py`:** Stages `fuzix/userland/bin/nano.bin` into `/bin/nano` on `build/fuzix_sd.img` and `build/dual_sd.img`.
3. **`fuzix/man/src/man1/nano.1`:** Marksman manual page built into `/usr/man` and `/usr/man/whatis` by `make -C fuzix man`.
4. **Web Documentation:** Listed in `Fuzix-AIM_65_NEO.md` and `Fuzix_userland.md`, with this engineering spec and `Fuzix-Nano_User_Guide.md` published under `./web/docs/Fuzix_UNIX/Editor/` via `tools/gen_docs_manifest.py`.

---

## 8. Implementation Phases (All Completed)

* **Phase 1 — Core Gap Buffer & Host Unit Harness:** `nano.h`, `gapbuf.c`, `test_gapbuf.c` (8/8 groups passing under ASAN+UBSAN).
* **Phase 2 — Terminal Engine, Dynamic Size Probe & Buffered VT100:** `term.c`, `view.c`, `test_term_view.c`, CPR/TIOCGWINSZ/ENV/24x80 fallback, `DECSTBM` 1-line scroll.
* **Phase 3 — POSIX File I/O, Prompts & Full Nano Parity:** `file_io.c`, `test_file_prompts.c`, `^O`, `^R`, `^W`, `^\`, `^_`, `^X` dirty guard.
* **Phase 4 — Web Terminal Concentrator & Man Page:** End-to-end NEO-MUX v1 `/dev/tty2` CPR + `MUX_RESIZE` + `^L` test and `man 1 nano`.
* **Phase 5 — 512 KiB `MB81` Multi-Bank & v2 Polish:** 32 KiB page-table gap buffer across 8 extra RAM banks, Bank-0 staged saves, 80 KiB cross-bank simulator test, paste-batching, `^C`, `^G`, `M-w`, auto-indent (`-i`/`M-i`), and DOS CRLF save (`-D`/`M-d`).

---

## 9. Verification & Test Strategy (`tests/test_fuzix_nano.py`)

All 8 tests pass (4 fast host C tests + 4 `@pytest.mark.slow` FUZIX simulator tests):

1. `test_nano_gapbuf_host_c_unit_suite` — 8/8 host groups including 300 KiB edits across 16 non-contiguous 32 KiB pages.
2. `test_nano_term_and_view_host_c_unit_suite` — 3/3 host groups covering CPR parsing, type-ahead preservation, escape decoding, dynamic layouts, horizontal scroll markers, and `DECSTBM` 1-line hardware scrolling.
3. `test_nano_file_io_and_prompts_host_c_unit_suite` — 2/2 host groups covering POSIX load/insert/save, CRLF round-trip preservation, and interactive prompts.
4. `test_nano_host_binary_compiles_cleanly` — Full host binary compilation + non-TTY guard.
5. `test_nano_fuzix_dynamic_sizing_and_editing` (`slow`) — CPR `40x120` -> `^L` `18x50` live resize -> `^X` discard -> `24x80` fallback.
6. `test_nano_fuzix_full_edit_save_search_replace_and_prompts` (`slow`) — Full create, `^\` replace-all, `^_` goto, `^K`/`^U`, `^O` save, `+line`, `^X` dirty guard, and `^R` insert.
7. `test_nano_over_neo_mux_v1_and_man_page` (`slow`) — `man 1 nano` + `/bin/nano` CPR & `MUX_RESIZE` + `^L` reflow over NEO-MUX v1 (`/dev/tty2` as `neo`).
8. `test_nano_fuzix_multibank_80k_large_file` (`slow`) — Verifies `MB81` `a_hints = 0x88` header, loads an 80 KiB (81,920 B, 1,280-line) file spanning Bank 1 + Bank 2, edits head & tail (`Alt->`), saves, and verifies exact byte count (`81934`) on disk.

---

## 10. Key Risks & Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| **Terminal ignores `ESC[6n` (e.g., `/dev/tty5` LCD)** | Editor could block forever waiting for `R` | Strict 300 ms non-blocking timeout before falling back to `TIOCGWINSZ` -> `$LINES`/`$COLUMNS` -> `24x80`. |
| **User types during `ESC[6n` startup probe** | Lost keystrokes or corrupted CPR parse | Buffer non-CPR bytes into a 16-byte pushback ring consumed by `term_read_key()` before reading stdin. |
| **Slow serial / I2C LCD redraw lag** | Visible cursor flicker or dropped keystrokes on rapid scroll/paste | 5-level incremental redraw, `DECSTBM` 1-line hardware scroll, 512 B batched stdout, 64-byte kernel TX FIFO burst, and 64-key paste-batching drain. |
| **Calypsi 16-bit `int` overflow & 64 KiB bank wrap** | Corrupt offsets in large files | Explicit `uint32_t` offsets and 32 KiB page table (`pages[idx >> 15][idx & 0x7FFF]`) across 8 `MB81` RAM banks. |
| **Crash or `SIGKILL` leaves TTY in raw mode** | Shell prompt lacks echo/CR-LF after exit | `atexit()` + `SIGTERM`/`SIGHUP` restoration handlers (including `ESC[r` scroll-region reset); `stty sane` recovers after `SIGKILL`. |
