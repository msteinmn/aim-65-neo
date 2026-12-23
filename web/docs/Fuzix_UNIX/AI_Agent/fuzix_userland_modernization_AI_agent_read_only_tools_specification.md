# Implementation Specification: FUZIX Userland Modernization & `/bin/ai` Read-Only Tools

## 1. Purpose & Scope

This specification defines a three-phase engineering plan for the AIM-65 NEO FUZIX 0.5 ecosystem:

1. **Phase 1 — Modernize Core Userland Utilities (`LOCAL:` overrides):** Upgrade `/bin/grep`, `/bin/ls` (plus `/bin/la`), and `/bin/find` in `fuzix/userland/` without modifying `fuzix/upstream/fuzix-65816/`. Keep `/bin/sed` upstream.
2. **Phase 2 — Add Auto-Approved Read-Only Tools to `/bin/ai`:** Expose `grep`, `ls` (or upgraded `list_dir`), `find`, and read-only `sed` as first-class, auto-approved tools in `tools/ai_proxy.py` and `fuzix/userland/ai/ai_tools.c` via a shared `execv_capture()` runner—eliminating `[y/n/a/q]` friction and shell-quoting bugs while preserving `/bin/ai`'s single-bank `0x80A8` memory budget.
3. **Phase 3 — Follow-On Single-Bank `/bin/awk`:** Outline the clean hook for adding a C99, MathROM/Teensy-FPU-backed `awk` binary and wiring it into `/bin/ai` through the same `execv_capture()` path.

---

## 2. Current Baseline & Hardware Constraints

### 2.1 `/bin/ai` Single-Bank `0x80A8` Memory Budget
Measured from `fuzix/userland/bin/ai.bin`:

| Metric | Current Value | Constraint / Guard |
| :--- | :--- | :--- |
| Load base | `0x1000` | Fixed FUZIX 65C816 single-bank base |
| `a_text` (code + rodata) | `0xAC58` (44,120 B) | — |
| `a_data` | `0x0000` (0 B) | — |
| `a_bss` | `0x1F3B` (7,995 B) | **0 B new BSS allowed** |
| Top of image (`0x1000 + text + bss`) | `0xDB93` | Must stay `<= 0xE400` (`test_fuzix_ai_binary_header`) |
| Remaining growth headroom to `0xE400` | **2,157 B (2.11 KiB)** | Target **<= 800 B** net growth in Phase 2 |
| Remaining `execve()` stack/env headroom to `0xF000` | **5,229 B (5.11 KiB)** | Must stay `>= 3,072 B` (3 KiB) |

### 2.2 Current Userland Utility Baseline

| Utility | Current Source (`build_userland.py`) | Lines | Binary Size | Current Gaps |
| :--- | :--- | ---: | ---: | :--- |
| `grep` | `Applications/util/grep.c` (`-Dregerror=grep_regerror`) | 310 | 21,992 B | Only `-cilnsv`, `-e`. Missing `-r`/`-R`, `-F`, `-E`, `-q`, `-H`/`-h`, `-m N`. |
| `ls` | `Applications/V7/cmd/ls.c` | 408 | 27,302 B | 1979 V7 flag set (`-Radfiloru`). Missing `-A`, `-h`, `-t`, `-S`, `-1`, `-F`, and `la`. |
| `find` | `LOCAL:find.c` (`fuzix/userland/find.c`) | 123 | 11,462 B | Only `-name`, `-type`, `-print`. Missing `-maxdepth`, `-iname`. |
| `sed` | `Applications/util/sed.c` | 1,626 | 30,718 B | Functional V7/util `sed`; supports `w` file-write command (must be blocked in read-only AI mode). |

### 2.3 65C816 Portability Rules (All Phases)
* **Single-bank `0x80A8`** for all utilities and `/bin/ai` (no `MB81` multibank relocation overhead, `fork()`-safe).
* **Bank-0 hardware stack (`$0700..$0FFF`):** Never allocate buffers `>= 64 B` on the C stack; use static BSS arrays.
* **Zero `stdio` bloat in `/bin/ai`:** Continue using raw POSIX `read`/`write`/`open`/`close`/`pipe`/`fork`/`execve`.
* **Host-testable:** Support `-D<TOOL>_HOST_BUILD` (C99) so every utility can be compiled and unit-tested on macOS/Linux before running in the 65C816 FUZIX simulator.

---

## 3. Phase 1: Userland Modernization (`LOCAL:` Overrides)

All modernized utilities live under `fuzix/userland/` and are registered as `LOCAL:` entries in `fuzix/tools/build_userland.py`, keeping `fuzix/upstream/fuzix-65816/` completely unmodified.

### 3.1 Modernized `grep` (`fuzix/userland/grep.c`)
* **Regex engine:** Continue linking FUZIX's Henry Spencer `<regexp.h>` (`-Dregerror=grep_regerror`), which already supports ERE-style `+`, `?`, `|`, `(...)`.
* **Supported flags:**
  * Existing: `-c` (count), `-i` (ignore case), `-l` (files with matches), `-n` (line numbers), `-s` (suppress errors), `-v` (invert match), `-e <pattern>`.
  * New:
    * `-r` / `-R` — Recursive directory traversal (bounded depth, e.g. max 16 levels, using static path buffer to protect Bank-0 stack; skips `.` and `..`).
    * `-F` — Fixed-string literal search (bypasses regex compilation; fast and safe for code symbols like `a[0]->b`).
    * `-E` — Accepted as a compatibility no-op (Spencer `<regexp.h>` is already ERE-like).
    * `-q` — Quiet mode (exit `0` on first match, `1` if none, `2` on error).
    * `-H` / `-h` — Force or suppress filename prefix.
    * `-m <N>` — Stop after `N` matching lines per file (critical for `/bin/ai`'s ~1 KiB output budget).
* **Exit status:** `0` match found, `1` no match, `2` usage/I/O/regex error.
* **Target binary size:** `<= 28 KiB` single-bank `0x80A8`.

### 3.2 Modernized `ls` & `la` (`fuzix/userland/ls.c`)
* **Supported flags:**
  * Core: `-l` (long format: mode, links, uid/gid, size, mtime, name), `-a` (all including `.` and `..`), `-A` (almost all, omit `.` and `..`), `-R` (recursive, bounded depth), `-d` (list directories themselves).
  * Sorting & formatting: `-t` (sort by mtime newest first), `-S` (sort by size largest first), `-r` (reverse sort), `-h` (human-readable sizes: `B`, `K`, `M`), `-1` (one entry per line), `-F` (classify: `/` dir, `*` exec, `@` symlink), `-i` (inode number).
* **`la` support:**
  * Check `argv[0]` basename: if invoked as `la`, automatically default to `-la` (while still honoring any additional flags or paths).
  * Install `/bin/la` on the SD image as a hard link (or tiny wrapper) to `/bin/ls` in `tools/mk_sdcard.py`.
* **Target binary size:** `<= 30 KiB` single-bank `0x80A8`.

### 3.3 Topped-Up `find` (`fuzix/userland/find.c`)
* **Existing:** `-name <glob>`, `-type f|d`, `-print`.
* **Additions:**
  * `-iname <glob>` — Case-insensitive glob match.
  * `-maxdepth <N>` — Cap directory recursion depth (default bounded to 16 for Bank-0 stack safety).
  * `-type c|b|p` — Optional extra POSIX file types.
* **Explicitly omitted:** `-exec`, `-ok`, `-delete` (keeps `/bin/find` strictly read-only and small).
* **Target binary size:** `<= 16 KiB` single-bank `0x80A8`.

### 3.4 `sed` (`Applications/util/sed.c`)
* **No C changes required** in Phase 1. Upstream `sed` already handles `-n`, `-e`, address ranges (`10,25p`), and `s///g`. Read-only safety is enforced in `tools/ai_proxy.py`.

---

## 4. Phase 2: `/bin/ai` Read-Only Tool Integration

### 4.1 Wire Protocol Mapping (`NEO-AI v1` — Zero New Struct Fields)
Reuse existing `ai_msg_t` fields in `fuzix/userland/ai/ai.h` so `sizeof(ai_msg_t)` and BSS stay **unchanged (0 B growth)**:

| Tool Name | `msg->path` (`AI_MAX_CWD=128`) | `msg->s` (`AI_MAX_TEXT=1024`) | `msg->s2` (`AI_MAX_TEXT2=512`) | `msg->max_lines` |
| :--- | :--- | :--- | :--- | :--- |
| `grep` | Target file or directory path | Pattern (`-e <pattern>`) | Sanitized flags (e.g. `-rnFi`) | Optional `-m N` cap (default `30`) |
| `list_dir` *(upgraded)* | Target directory/file (default `.`) | — | Sanitized `ls` flags (default `-la`) | — |
| `find` | Starting directory (default `.`) | `-name` / `-iname` pattern | Flags/type (e.g. `f`, `d`, `i` for `-iname`) | Optional `-maxdepth N` |
| `sed` | Target file path | Read-only `sed` script (`-e <script>`) | Optional `-n` flag | — |

*(Note: Upgrading `list_dir` to invoke `/bin/ls` with optional `flags`—defaulting to `-la`—keeps the total `AGENT_TOOLS` count at 9 instead of 10, saving prompt tokens and reducing tool-selection errors on 1B–3B local Ollama models.)*

### 4.2 Shared `execv_capture()` Helper (`fuzix/userland/ai/ai_tools.c`)
Refactor `exec_shell_capture()` into a generic direct-`execve()` runner:

```c
static int execv_capture(const char *prog, char *const argv[],
                         char *out, size_t out_cap,
                         int *rc_out, int *interrupted_out);
```

* **Behavior:** Creates a pipe, `fork()`s, redirects `stdin` to `/dev/null` and `stdout`/`stderr` to the pipe, calls `execve(prog, argv, environ)` directly (no `/bin/sh -c`), captures output into `out` using the existing head+tail ring-buffer truncation, and forwards `SIGINT` to the child.
* **`run_shell`:** Becomes a 4-line wrapper calling `execv_capture("/bin/sh", sh_argv, ...)`.
* **Read-only tool dispatchers (`tool_grep`, `tool_list_dir`, `tool_find`, `tool_sed`):**
  * Build a small local `char *argv[12]` array pointing directly into `req->path`, `req->s`, `req->s2`, and static flag strings.
  * Call `execv_capture("/bin/grep", argv, ...)` (or `/bin/ls`, `/bin/find`, `/bin/sed`).
  * **Auto-approved:** Bypass `confirm_tool()` (`[y/n/a/q]`), printing only a concise dim/cyan `[TOOL] grep: ...` status line to `stderr`.
* **Net code impact:** Replacing the custom `opendir`/`readdir`/`stat` loop in `tool_list_dir` with `execv_capture("/bin/ls", ...)` offsets much of the new dispatch code, keeping net growth well under **~500 B** (leaving `> 1.6 KiB` below `0xE400` for future `awk`).

### 4.3 Proxy-Side Validation & Guardrails (`tools/ai_proxy.py`)
All argument validation and security filtering happen in Python inside `flatten_tool_call()`:

* **`grep`:**
  * Require non-empty `pattern` and `path`.
  * Whitelist flag characters strictly to `c, i, l, n, s, v, r, R, F, E, H, h, q`. Reject unknown GNU flags with a clear error message so the model self-corrects.
  * Clamp `max_matches` (`-m`) to `1..100` (default `30`) to keep output within ~1 KiB.
* **`list_dir`:**
  * Default `path` to `.` and `flags` to `la`.
  * Whitelist flag characters strictly to `l, a, A, R, t, r, S, h, 1, F, d, i`.
* **`find`:**
  * Default `path` to `.`.
  * Allow optional `name` (glob), `case_insensitive` (bool), `type` (`"f"` or `"d"`), and `maxdepth` (`1..16`).
  * No arbitrary predicate passthrough (impossible to inject `-exec` or `-delete`).
* **`sed` (strictly read-only):**
  * Require non-empty `script` and `path`.
  * Allow optional `quiet` (`-n`, bool).
  * **Reject** any script containing `-i` or `sed` file-write / shell-escape commands (`w`, `W`, `e` as a command or `s/.../.../w` flag) via a strict Python parser check before emitting the NDJSON frame. Direct the model to use `edit_file` for file modifications.
* **System prompt update (`SYSTEM_PROMPT_AGENT`):** Briefly note that `grep`, `list_dir`, `find`, and read-only `sed` are auto-approved tools, while `write_file`, `edit_file`, and `run_shell` require user confirmation.

---

## 5. Verification & Test Plan

### 5.1 Phase 1 Tests (Userland Utilities)
* Compile `grep.c`, `ls.c`, and `find.c` natively on the host (`cc -std=c99 -Wall -Wextra -Werror`) and verify flags (`grep -rnFm 2`, `ls -lahtS`, `la`, `find -maxdepth 2 -iname`).
* Cross-compile with Calypsi (`fuzix/tools/build_userland.py --batch grep ls find`), verify all binaries are single-bank `0x80A8` with comfortable headroom below `0xF000`, and rebuild `build/fuzix_sd.img` + `dual_sd.img`.

### 5.2 Phase 2 Tests (`/bin/ai` & `tools/ai_proxy.py`)
* **`tests/test_ai_proxy.py`:**
  * Unit-test `flatten_tool_call()` for `grep`, `list_dir` (with flags), `find`, and `sed`.
  * Verify rejection of unsupported `grep`/`ls` flags and rejection of mutating `sed` scripts (`w /tmp/x`, `s/a/b/w /tmp/x`, `-i`).
* **`tests/test_fuzix_ai.py`:**
  * Verify `test_fuzix_ai_binary_header` still passes (`0x1000 + a_text + bss_size <= 0xE400`, `>= 3 KiB` headroom below `0xF000`).
  * Extend `__MOCK_FULL_TOOLS__` in `tools/ai_proxy.py` to execute `grep`, `list_dir` (`-la`), `find`, and read-only `sed` inside the 65C816 FUZIX simulator with zero `[y/n/a/q]` prompts and zero SRAM bank leaks.

### 5.3 Documentation Sync
* Update `fuzix/man/src/man1/{grep,ls,find,ai}.1` and rebuild the `marksman` man corpus.
* Update `fuzix/userland/ai/README.md` and `AIM-65_NEO_AI_Agent_User_Manual.md` with the new read-only tools.

---

## 6. Phase 3 (Follow-On): Single-Bank `/bin/awk`

Once Phases 1–2 are green and verified:
1. Implement `fuzix/userland/awk/` (C99 bytecode VM + Thompson-NFA regex + associative arrays + native `double` math backed by AIM-65 NEO's MathROM / Teensy FPU C runtime) as a single-bank `0x80A8` binary.
2. Add read-only `awk` to `tools/ai_proxy.py` (rejecting `system()`, `|`, `>`, `>>` in read-only mode) and wire `/bin/awk` into `ai_tools.c` via `execv_capture()` in ~10 lines of C.