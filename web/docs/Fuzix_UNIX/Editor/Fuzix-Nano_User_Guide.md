# FUZIX `nano` Editor — User Guide

`/bin/nano` is the native modeless full-screen text editor for FUZIX 0.5 on the AIM-65 NEO. It shares keybindings with the AIM-65 NEO Monitor/SD-DOS screen editor, automatically adapts to any terminal window size, and supports files up to **512 KiB** (65,535 lines).

---

## Quick Start

```sh
nano file.txt              # Open existing file or create a new one
nano +42 main.s            # Open and jump directly to line 42 (centered)
nano -i script.py          # Open with auto-indent enabled
nano -T Makefile           # Insert literal Tab characters instead of spaces
nano -D notes.txt          # Save with DOS (CRLF) line endings
```

### Editing a Large File from the FAT16 `dosA` Partition

When booted from the dual-boot SD image (`build/dual_sd.img`), copy a file such as `MONITOR.S` from `dosA` into `/tmp` and open it directly in `nano`:

```sh
dosread A MONITOR.S > /tmp/monitor.s && nano /tmp/monitor.s
```

`nano` automatically detects `CRLF` line endings on load, displays `[DOS]` in the status bar, and preserves `CRLF` when you save (toggle with `Alt-d` if you want Unix `LF` instead).

---

## Command-Line Options

| Option | Effect |
|---|---|
| `-T` | Insert literal `\t` tabs instead of expanding to 4-column spaces |
| `-i` | Enable auto-indent (preserves leading spaces/tabs on `Enter`; toggle with `Alt-i`) |
| `-D` | Save in DOS `CRLF` format (auto-enabled on CRLF load; toggle with `Alt-d`) |
| `+line` | Start with the cursor centered on 1-based `line` |

---

## Keyboard Shortcuts

In the table below, `^` means **Ctrl** and `M-` means **Alt** (or press **Esc** followed by the key).

### Navigation

| Key | Action |
|---|---|
| `Arrow keys` or `^B` `^F` `^P` `^N` | Move Left / Right / Up / Down |
| `^A` / `Home` | Jump to beginning of line |
| `^E` / `End` | Jump to end of line |
| `^Y` / `PgUp` | Scroll up one page |
| `^V` / `PgDn` | Scroll down one page |
| `M-<` / `M->` | Jump to start / end of file |
| `^_` / `M-g` | Go to line number (centers viewport) |

### Editing, Cut & Paste

| Key | Action |
|---|---|
| `Enter` | Split line (preserves indentation when auto-indent is ON) |
| `Backspace` | Delete character before cursor (joins lines at column 1) |
| `^D` / `Delete` | Delete character under cursor (joins next line at end of line) |
| `Tab` | Insert spaces to next 4-column stop (or literal `\t` with `-T`) |
| `^K` | Cut current line (press `^K` repeatedly to cut multiple lines together) |
| `M-6` | Copy current line to cut buffer |
| `^U` | Paste (uncut) cut buffer at current line |

### Search & Replace

| Key | Action |
|---|---|
| `^W` | Search forward (press `Enter` to repeat last search; wraps around) |
| `M-w` | Repeat last search immediately |
| `^\` | Search and replace (`Y` yes, `N` no, `A` replace all, `Esc` cancel) |

### Files, Display & Help

| Key | Action |
|---|---|
| `^O` | **WriteOut** — save file to disk (prompts for filename) |
| `^R` | **Read File** — insert another file at cursor (or load into empty buffer) |
| `^C` | Show current line, column, byte offset, and buffer capacity |
| `^G` | Show built-in keybinding reference overlay |
| `M-i` | Toggle auto-indent ON / OFF |
| `M-d` | Toggle DOS (`CRLF`) / Unix (`LF`) save format |
| `^L` | Re-detect terminal rows/columns and redraw screen |
| `^X` | **Exit** — prompts `Save modified buffer? (Y/N/^C)` if modified |

---

## Screen Layout & Dynamic Resizing

* **Status Bar (3rd line from bottom):** Shows `Ln`, `Col`, `[Modified]` / `[DOS]`, active filename, and memory usage (`Mem: 080/512kB`).
* **Long Lines:** Lines wider than your terminal scroll horizontally without wrapping. Reverse-video `<` (left edge) and `$` (right edge) indicate off-screen text.
* **Resizing Your Terminal:** Whenever you resize a serial terminal window or drag a Web Terminal Concentrator (`xterm.js`) pane, press **`Ctrl-L`** to re-query the terminal dimensions and immediately reflow the screen.
* **On-Target Manual:** Run `man nano` at any FUZIX shell prompt for a quick reference.
