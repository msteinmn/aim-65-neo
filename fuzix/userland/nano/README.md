# FUZIX `/bin/nano` — Bank-Paged Text Editor for AIM-65 NEO

`/bin/nano` is a native full-screen text editor written in C99 for **FUZIX 0.5** on the **AIM-65 NEO** (W65C816S, Calypsi 65816 `--code-model=large --data-model=large`). It uses FUZIX's **`MB81` multi-bank executable format** to edit large files (up to 512 KiB across 8 extra RAM banks) while keeping the editor code and stack within Bank 0.

---

## Key Features

* **Bank-Paged Gap Buffer (`gapbuf.c`)**
  * Logical contiguous gap buffer backed by **32 KiB pages** (`GB_PAGE_SHIFT = 15`, `GB_PAGE_SIZE = 32768`, `GB_PAGE_MASK = 0x7FFF`).
  * Keeping every intra-page offset in `0..32767` guarantees signed 16-bit safety under Calypsi's 16-bit `int` ABI while `uint32_t` buffer offsets span arbitrary non-contiguous `MB81` RAM banks.
  * Default capacity on FUZIX (`MB81(0, 0, 8)`): **512 KiB** (16 × 32 KiB pages across 8 extra 64 KiB banks), expandable up to **1 MiB** (`NANO_MAX_PAGES = 32` / 16 banks). Falls back to `10 KiB` (`NANO_BUF_CAP = 10240UL`) if linked single-bank without `MB81`.
* **5-Level Incremental Redraw Engine (`view.c`)**
  * Carried over from the AIM-65 NEO Monitor `view.s` design to minimize serial/UART traffic:
    * `REDRAW_NONE` (0) — hardware cursor move only.
    * `REDRAW_NAV` (1) — status bar + cursor.
    * `REDRAW_LINE` (2) — active screen row + status bar.
    * `REDRAW_FULL` (3) — all text rows + status + help bar.
    * `REDRAW_FROM_CUR` (4) — cursor row downward + status bar.
  * Supports horizontal scrolling and dynamic viewport geometry (`24×80` default; clamped to `6..200` rows × `20..255` cols) with a `512 B` batched stdout buffer (`NANO_OUTBUF_CAP`).
* **Dynamic Terminal & Raw Input Handling (`term.c`)**
  * POSIX `termios` raw mode with dynamic terminal size probing (`ESC[6n` CPR + `TIOCGWINSZ`), escape-sequence decoding into virtual keycodes (`KEY_*`), and a 16-byte startup type-ahead pushback queue (`NANO_PUSHBACK_CAP`).
* **Editing & File I/O (`main.c`, `file_io.c`)**
  * Classic nano-style control bindings including POSIX file load, file insert (`^R`), save/write-out (`^O`), search/replace prompts (`NANO_PROMPT_MAX = 80`), and a `2048 B` multi-line cut/copy ring (`NANO_CUT_CAP`).

---

## Source Layout

| File | Lines | Responsibility |
|---|---:|---|
| `nano.h` | 310 | Compile-time limits, redraw levels, virtual keycodes (`KEY_*`), shared structs, and prototypes. |
| `main.c` | 653 | Entry point, CLI argument parsing, main event loop, and key dispatch. |
| `gapbuf.c` | 1286 | Bank-paged contiguous-logical gap-buffer text engine. |
| `term.c` | 800 | POSIX `termios` raw mode, dynamic terminal size probing (`ESC[6n]` / `TIOCGWINSZ`), and key decoder. |
| `view.c` | 795 | Dynamic viewport renderer, 5-level incremental redraw engine, horizontal scrolling, and status/prompt bars. |
| `file_io.c` | 354 | POSIX file load, insert (`^R`), and save (`^O`). |
| `test_gapbuf.c` | 490 | Host C99 unit tests for Phase 1 (`gapbuf.c`). |
| `test_term_view.c` | 269 | Host C99 unit tests for Phase 2 (`term.c` + `view.c`). |
| `test_file_prompts.c` | 229 | Host C99 unit tests for Phase 3 (`file_io.c` + view prompts). |

---

## Developer Notes & Gotchas

1. **16-bit `int` vs. 24-bit pointers (Calypsi 65816):** Never store buffer positions, lengths, or line byte counts in `int` or `size_t` when arithmetic can exceed 32 KiB. Use `uint32_t` for logical offsets and keep intra-page indexing strictly below `GB_PAGE_SIZE` (`32768`).
2. **`MB81` bank configuration:** `nano` is registered in `fuzix/tools/build_userland.py` (`CORE_MANIFEST`) with `MB81(code+0, bss+0, ram+8)` (`~50 KiB` binary, `1,035` relocations). If you increase `NANO_MAX_PAGES` or add RAM banks, update the `(0, 0, 8)` tuple in `build_userland.py` to match.
3. **Do not link `test_*.c` into the FUZIX binary:** Only `main.c`, `gapbuf.c`, `term.c`, `view.c`, and `file_io.c` belong in `CORE_MANIFEST`. The `test_*.c` files are standalone host C99 harnesses (host default `NANO_BUF_CAP = 524288UL` mirrors the 8-bank target).
4. **FUZIX path limits:** `NANO_PATH_MAX = 128` accommodates FUZIX's 30-character filename limit with nested directories.
5. **Man page:** Curated documentation lives at `fuzix/man/src/man1/nano.1` and is rendered by `make -C fuzix man`.

---

## Building & Testing

Run from the `AIM-65-NEO` repository root:

```bash
# Build /bin/nano (fuzix/userland/bin/nano.bin)
.venv/bin/python3 fuzix/tools/build_userland.py --batch nano

# Rebuild FUZIX SD image with updated /bin/nano
make -C fuzix sd

# Run host C99 unit tests
cc -std=c99 -Wall -Wextra -Ifuzix/userland/nano -o /tmp/test_gapbuf   fuzix/userland/nano/test_gapbuf.c fuzix/userland/nano/gapbuf.c && /tmp/test_gapbuf

cc -std=c99 -Wall -Wextra -Ifuzix/userland/nano -o /tmp/test_term_view   fuzix/userland/nano/test_term_view.c fuzix/userland/nano/gapbuf.c   fuzix/userland/nano/term.c fuzix/userland/nano/view.c && /tmp/test_term_view

cc -std=c99 -Wall -Wextra -Ifuzix/userland/nano -o /tmp/test_file_prompts   fuzix/userland/nano/test_file_prompts.c fuzix/userland/nano/gapbuf.c   fuzix/userland/nano/term.c fuzix/userland/nano/view.c fuzix/userland/nano/file_io.c && /tmp/test_file_prompts
```
