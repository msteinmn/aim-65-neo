# FUZIX Upstream Patch Queue (`fuzix/patches/`)

This directory contains the ordered patch set applied on top of upstream FUZIX (`https://codeberg.org/EtchedPixels/FUZIX.git`, commit `901db6b06e658af1be0a655f388117db3bbbf5af`, tag `0.5rc1-2366-g901db6b06e65`).

`fuzix/Makefile` (`$(PATCH_STAMP)`) resets `upstream/fuzix-65816/` to `UPSTREAM_COMMIT` and applies every `*.patch` file in lexical order (`01` → `17`) using `git apply --check` followed by `git apply`.

---

## Classification Summary

Each patch is categorized by whether it addresses a **general upstream bug** (worth submitting to `EtchedPixels/FUZIX`), a **Calypsi 65816 toolchain / pointer-model requirement**, or an **AIM-65 NEO–specific feature**:

| Patch | Touched Upstream Files | Scope | Upstream? |
|---|---|---|---|
| `01-kernel-bank65c816.patch` | `Kernel/mm/bank65c816.c` | **AIM-65 NEO** | No (`MB81` multi-bank allocator) |
| `02-libc-types.patch` | `Library/include/sys/types.h` | **Toolchain / Portability** | Yes (guarded `size_t`/`ssize_t` fallback) |
| `03-v7sh-large-model.patch` | `Applications/V7/cmd/sh/{args.c,defs.h,name.c,xec.c}` | **Mixed** (Upstream + Calypsi) | Partially (`intptr_t` fixes: **Yes**; split `return`: Calypsi workaround) |
| `04-v7ls-clean.patch` | `Applications/V7/cmd/ls.c` | **General Upstream Bug** | **Yes** (remove leftover debug `fputs`) |
| `05-libc-proc-h.patch` | `Library/include/proc.h` | **AIM-65 NEO / Calypsi** | No (split small-kernel / large-userland ABI) |
| `06-kernel-exec16-pname.patch` | `Kernel/syscall_exec16.c` | **General Upstream Bug** | **Yes** (safer `u_name`/`p_name` copy from `abuf`) |
| `07-libc-calypsi-execl-null.patch` | `Library/include/{stdio.h,stdlib.h}`, `Library/libs/execl.c` | **Mixed** (Upstream + Calypsi) | **Yes** (`NULL` as `(void *)0` + non-8bit `execl` guard) |
| `08-dosread-fat16-hd.patch` | `Applications/util/dosread.c` | **General Upstream Bug** | **Yes** (FAT16 root streaming, `NULL` deref, 16-bit FAT offset overflow) |
| `09-kernel-exec16-multibank.patch` | `Kernel/syscall_exec16.c` | **AIM-65 NEO** | No (`MB81` extra-bank loader hook) |
| `10-libc-sscanf-large-model.patch` | `Library/libs/{sscanf.c,vfscanf.c,vsscanf.c}` | **General Upstream Bug** | **Yes** (pointer sentinel cast + 16-bit `fp_scan` overflow) |
| `11-kernel-xip-syscall-dispatch.patch` | `Kernel/include/kdata.h`, `Kernel/kdata.c` | **AIM-65 NEO** | No (Flash Bank `$27` XIP / Bank `$00` `cdata` budget) |
| `12-kernel-bufpool-section.patch` | `Kernel/kdata.c` | **AIM-65 NEO** | No (split Bank `$00` RAM around `$A000–$AFFF` I/O) |
| `13-kernel-tty-sleep-race.patch` | `Kernel/tty.c` | **General Upstream Bug** | **Yes** (fixes upstream's own `FIXME` IRQ/sleep race) |
| `14-shell-wildcards-exit-tab-su.patch` | `Applications/V7/cmd/sh/{expand.c,xec.c}`, `Applications/util/su.c`, `Kernel/tty.c`, `Library/libs/readline.c` | **Mixed** (Upstream Bugs + NEO UX) | Partially (`expand.c`, `xec.c`, `su.c` fixes: **Yes**; `fsh`/BS-DEL/TAB: optional) |
| `15-man-marksman-neo.patch` | `Applications/man2/access.2`, `Applications/util/{man.c,marksman.c}` | **Mixed** (Upstream Typo + NEO Features) | Partially (`access.2` typo: **Yes**; `MANWIDTH`/format sniff/`whatis`: optional) |
| `16-util-umount-exit-code.patch` | `Applications/util/umount.c` | **General Upstream Bug** | **Yes** (`umount` always returned exit code `1`) |
| `17-util-more-marksman-fixes.patch` | `Applications/util/{more.c,marksman.c}` | **General Upstream Bugs** | **Yes** (`more` ANSI column tracking / `--More--` newline; `marksman` `[...]` recursion, intraword `_`, list bullet spacing, `parse_line` braces) |

---

## Detailed Patch Reference

### `01-kernel-bank65c816.patch`

* **File:** `Kernel/mm/bank65c816.c`
* **What it does:** Adds a per-bank linked list (`neo_bank_next[MAX_MAPS + 1]`) and extends `pagemap_prepare()`, `pagemap_alloc()`, `pagemap_realloc()`, and `pagemap_free()` to allocate, duplicate on `fork()`, reallocate on `execve()`, and free multiple 64 KiB RAM banks for a single process based on `hdr->a_hints` (`0x80 | extra_bank_count`). Also records `neo_exec_atext` and updates `p_size` to `60 + extra * 64` KiB.
* **Why we needed it:** Upstream `bank65c816.c` only supports one 60 KiB bank per process (its `pagemap_realloc()` is a stub with a `FIXME`). Large native tools on AIM-65 NEO (`fort`, `nano`, `python`, `ubasic`, `as`) exceed one bank for code, BSS, or file buffers.
* **Scope:** **AIM-65 NEO–specific.** Tied to the NEO `MB81` executable format and `a_hints` encoding, though it demonstrates a clean multi-bank approach for 65C816 FUZIX.

---

### `02-libc-types.patch`

* **File:** `Library/include/sys/types.h`
* **What it does:** Adds `#if !defined(__SIZE_T_DEFINED) && !defined(_SIZE_T_DEFINED)` guarded typedefs for `size_t` (`uint16_t`) and `ssize_t` (`int16_t`).
* **Why we needed it:** Upstream commit `901db6b0` refactored `<stddef.h>`/`<sys/types.h>` assuming the compiler toolchain provides `size_t`/`ssize_t` via `<sys/types.h>` or `<stddef.h>`. Under Calypsi 65816 with FUZIX's custom include tree, files including `<sys/types.h>` without `<stddef.h>` failed to compile.
* **Scope:** **Toolchain portability — Upstreamable.** Guarded fallback definitions are safe across toolchains.

---

### `03-v7sh-large-model.patch`

* **Files:** `Applications/V7/cmd/sh/defs.h`, `xec.c`, `args.c`, `name.c`
* **What it does:**
  1. Changes `round(a, b)` in `defs.h` from `(int)` arithmetic to `intptr_t`.
  2. Changes `execexp(char *s, UFD f)` to `execexp(char *s, intptr_t f)` so `SYSEVAL` (`execexp(a1, (intptr_t)&com[2])`) does not truncate pointers to 16-bit `int`.
  3. Splits `return (argfor = dolh);` (`args.c`) and `return (*prev = nscan);` (`name.c`) into separate assignment and `return` statements.
* **Why we needed it:** Under Calypsi `--data-model=large`, `int` is 16-bit while pointers are 24/32-bit. Casting pointers through `int`/`UFD` stripped the bank byte and crashed `/bin/sh` and `/bin/fsh` on `eval` and allocator rounding. The split `return` works around a Calypsi large-model codegen issue on chained pointer-assignment returns.
* **Scope:** **Mixed.** The `intptr_t` fixes in `defs.h` and `xec.c` resolve real **upstream bugs** (upstream even has `/* FIXME */` on `SYSEVAL`) on any target where `sizeof(void *) > sizeof(int)`. The `args.c`/`name.c` split is a **Calypsi workaround**.

---

### `04-v7ls-clean.patch`

* **File:** `Applications/V7/cmd/ls.c`
* **What it does:** Removes 7 stray `fputs(..., stderr)` debug trace statements (`"uidl\n"`, `"gidl\n"`, `"1sort\n"`, `"1write\n"`, `"read\n"`, `"sort\n"`, `"sort done\n"`).
* **Why we needed it:** Every invocation of `/bin/ls` polluted `stderr` with debug lines, breaking interactive usage and scripts/tests capturing output.
* **Scope:** **General upstream bug.** Should be merged upstream as-is.

---

### `05-libc-proc-h.patch`

* **File:** `Library/include/proc.h`
* **What it does:** Under `#ifdef __CALYPSI_TARGET_65816__`, changes `p_pptr` and `p_wait` inside userland's `struct p_tab` from pointer types to `uint16_t`.
* **Why we needed it:** The AIM-65 NEO kernel compiles in Calypsi `--data-model=small` (2-byte pointers), while userland compiles in `--data-model=large` (4-byte pointers). Without this adjustment, `getproc()` returns a kernel `struct p_tab` whose field offsets disagree with userland `ps`, corrupting `p_page`, `p_pid`, and `p_name`.
* **Scope:** **AIM-65 NEO / Calypsi split-model specific.** Only needed when kernel and userland use different pointer widths.

---

### `06-kernel-exec16-pname.patch`

* **File:** `Kernel/syscall_exec16.c`
* **What it does:** Populates `udata.u_name` and `udata.u_ptab->p_name` by zeroing `u_name` and copying up to 8 bytes from the kernel-resident `abuf.a_buf->bf_data` (already fetched from `argv[0]`) instead of calling `uget((void *)ugetp(nargv), udata.u_name, 8)`.
* **Why we needed it:** `ugetp(nargv)` assumed a 16-bit user pointer on the newly built `argv` array, which broke under Calypsi large-model 32-bit `argv` pointers and left uninitialized/garbage trailing bytes when `argv[0]` was shorter than 8 characters.
* **Scope:** **General upstream bug.** Reading `abuf.a_buf->bf_data` directly is shorter, faster, avoids an extra user-memory copy, and fixes short-name garbage on all 16-bit `exec` platforms.

---

### `07-libc-calypsi-execl-null.patch`

* **Files:** `Library/include/stdio.h`, `Library/include/stdlib.h`, `Library/libs/execl.c`
* **What it does:**
  1. Redefines `#define NULL (0)` to `#define NULL ((void *)0)` in `stdio.h` and `stdlib.h`.
  2. Adds `&& !defined(__CALYPSI__)` to the `#if` guard in `execl.c` so `execl()` uses portable `va_list` instead of taking `&arg0` as a contiguous stack array.
* **Why we needed it:** With 16-bit `int` and 24/32-bit pointers, passing `(0)` as the terminating `NULL` argument to variadic functions (`execl("/bin/sh", "sh", NULL)`) only passed 2 bytes, causing `execl` to read garbage for the upper pointer bytes and crash. Calypsi's register-passing calling convention also breaks the `&arg0` stack-walk shortcut.
* **Scope:** **General upstream bug + Calypsi ABI.** Defining `NULL` as `((void *)0)` fixes variadic pointer sentinels for every FUZIX target where `sizeof(int) != sizeof(void *)`; `execl.c` already has an upstream comment noting the shortcut should be disabled on non-8-bit/register-ABI targets.

---

### `08-dosread-fat16-hd.patch`

* **File:** `Applications/util/dosread.c`
* **What it does:**
  1. Reduces `COOKED_SIZE` from `8192` to `2048` so `dosread` fits easily in a single 65C816 bank.
  2. Removes the fatal error when a FAT16 root directory (`dirents * 32`, typically 16 KiB) exceeds `MAX_CLUSTER_SIZE`, and updates `directory()` to stream the root directory in `MAX_CLUSTER_SIZE` chunks.
  3. Fixes a `NULL` dereference (`dir->d_cluster` when `dir == NULL`), copies matched `ENTRY`/`LABEL`/root entries into `save_entry` before returning, and re-reads the right cluster (`last` instead of `cl_no`) or root chunk after recursive subdirectory listing.
  4. Aligns `fat_low` to `cache_size` boundaries in `read_fat()`, promotes `fat_low * 2` to `unsigned long` to prevent 16-bit overflow on large FAT16 tables, and clamps FAT I/O to `fat_size`.
* **Why we needed it:** Required for `/bin/dosread` to read AIM-65 NEO's dual-boot SD-DOS FAT16 partition (which has a standard 512-entry root directory and >32 KiB FAT).
* **Scope:** **General upstream bugs** (except the `COOKED_SIZE` shrink, which can be `#ifdef`-guarded). All the FAT16 streaming, `NULL` dereference, `read_cluster(last)`, and 16-bit overflow fixes belong upstream.

---

### `09-kernel-exec16-multibank.patch`

* **File:** `Kernel/syscall_exec16.c`
* **What it does:** Declares `extern int neo_exec_load_extra(inoptr ino, struct exec *hdr);` and calls it in `_execve()` immediately after zeroing Bank 0 BSS, aborting to `nogood4` on error.
* **Why we needed it:** Provides the kernel `execve()` hook that parses the `MB81` trailer at the end of multi-bank executables, loads extra code banks, zeroes extra BSS banks, maps extra RAM banks, and applies 24-bit cross-bank relocations (`platform-neo/main.c`).
* **Scope:** **AIM-65 NEO–specific.** Companion hook to `01-kernel-bank65c816.patch`.

---

### `10-libc-sscanf-large-model.patch`

* **Files:** `Library/libs/sscanf.c`, `vsscanf.c`, `vfscanf.c`
* **What it does:**
  1. Changes `(uchar *)(unsigned) -1` to `(uchar *) -1` in `sscanf.c` and `vsscanf.c`.
  2. Widens `fp_scan()` parameters (`n`, `frac`, `expo`) in `vfscanf.c` from `int` to `long`.
* **Why we needed it:** Casting `-1` through 16-bit `unsigned` produced `0x00FFFF` instead of full pointer `-1` in large-model, breaking `sscanf`/`vsscanf` end-of-buffer checks. In `vfscanf.c`, 16-bit `int` overflowed whenever parsing floats with >4 integer or fractional digits (e.g., `3.14159` -> `14159` OK, `3.141592` -> overflow).
* **Scope:** **General upstream bugs.** Both fixes apply to any 16-bit `int` or >16-bit pointer FUZIX target and should be upstreamed.

---

### `11-kernel-xip-syscall-dispatch.patch`

* **Files:** `Kernel/include/kdata.h`, `Kernel/kdata.c`
* **What it does:** Removes `const` from `syscall_dispatch[FUZIX_SYSCALL_COUNT]`.
* **Why we needed it:** Under Calypsi, `const` globals go into `cdata`, which on AIM-65 NEO must reside in the tight `KernelBank0Const` window (`$00:1060–$00:1FFF`) alongside trampolines and switch tables. Removing `const` moves `syscall_dispatch` into Bank `$00` `KernelHighRam` (`data`), preventing `KernelBank0Const` overflow while keeping fast `DBR = $00` lookup.
* **Scope:** **AIM-65 NEO–specific** (driven by Flash Bank `$27` XIP + Bank `$00` section budget).

---

### `12-kernel-bufpool-section.patch`

* **File:** `Kernel/kdata.c`
* **What it does:** Wraps `struct blkbuf bufpool[NBUFS];` in `#pragma clang section bss="zbufpool"` ... `#pragma clang section bss=""` under `#ifdef __CALYPSI_TARGET_65816__`.
* **Why we needed it:** AIM-65 NEO's I/O block at `$00:A000–$00:AFFF` splits Bank `$00` RAM into a 32 KiB low window (`$2000–$9FFF`) and a ~20 KiB high window (`$B000–$FFE3`). Placing `bufpool[]` into its own `zbufpool` section lets `neo_fuzix.scm` map the 32 KiB buffer pool cleanly into `KernelLowRam`.
* **Scope:** **AIM-65 NEO–specific.**

---

### `13-kernel-tty-sleep-race.patch`

* **File:** `Kernel/tty.c`
* **What it does:** Protects the condition-check + `psleep_flags_io()` sequence in both `tty_read()` and `tty_write()` with `irq = di(); ... irqrestore(irq);` (covering `TTYF_DEAD`, `remq()`, `VMIN`/`VTIME` timer insertion, and `TTYF_STOP`).
* **Why we needed it:** Without interrupts disabled between checking `remq()`/`TTYF_STOP` and calling `psleep_flags_io()`, an incoming UART/NEO-MUX interrupt or timer tick arriving in that window could wake a process that had not yet gone to sleep, causing permanent hangs in `tty_read()` / `tty_write()`.
* **Scope:** **General upstream bug.** Directly resolves upstream's own `/* FIXME: fix race of timer versus the ptimer_insert to psleep_flags_io */` comment and should be submitted upstream.

---

### `14-shell-wildcards-exit-tab-su.patch`

* **Files:** `Applications/V7/cmd/sh/expand.c`, `Applications/V7/cmd/sh/xec.c`, `Applications/util/su.c`, `Kernel/tty.c`, `Library/libs/readline.c`
* **What it does:**
  1. `sh/expand.c`: Fixes current-directory glob expansion (`fs = (*s == 0) ? "." : s;` instead of pointer comparison `s == nullstr`, and `open(fs, 0) >= 0` instead of `> 0`).
  2. `sh/xec.c`: Fixes `SYSEXIT` (`exit` builtin) to set `exitval` and call `done()` cleanly instead of `exitsh()`.
  3. `util/su.c`: Defaults primary shell to `/bin/fsh`, skips `crypt("", "")` check when `pw_passwd[0] == '\0'`, prefers `pwd->pw_shell`, exports `USER`/`LOGNAME`/`SHELL`/`HOME`, and `chdir()`s to `pw_dir` for login shells.
  4. `Kernel/tty.c`: Accepts both `0x08` (BS) and `0x7F` (DEL) as erase when `VERASE` is set to either one.
  5. `Library/libs/readline.c`: Adds `rl_tab_complete()` for interactive TAB completion of commands (`$PATH`/`/bin`) and file paths in `fsh`.
* **Why we needed it:** Fixes broken `ls *` wildcards, `exit` in interactive shells, `su` passwordless/environment handling, terminal backspace mismatches across macOS/Linux/VT100 emulators, and adds TAB completion to `fsh`.
* **Scope:** **Mixed.** Items (1), (2), and the empty-password/env fixes in (3) are **general upstream bugs** worth splitting out and submitting upstream. Items (4), (5), and `/bin/fsh` default are **NEO/UX enhancements**.

---

### `15-man-marksman-neo.patch`

* **Files:** `Applications/man2/access.2`, `Applications/util/man.c`, `Applications/util/marksman.c`
* **What it does:**
  1. `man2/access.2`: Fixes copy-pasted NAME summary (`open - ...` → `access - check user permissions for a file`).
  2. `util/man.c`: Adds `MANWIDTH` / `-w` width awareness (preferring pre-formatted `cat` pages on narrow `<80`-col displays), `MANFMT` & format sniffing (`cat`, Markdown, `roff`, `mdoc`) with automatic `marksman` rendering, and `-k` (`apropos`) / `-f` (`whatis`) lookup against `/usr/man/whatis`.
  3. `util/marksman.c`: Extends `marksman` formatting/width handling so the same Markdown man source renders cleanly on both 80-column serial terminals and 40-column/pre-rendered `cat1` pages.
* **Why we needed it:** Powers AIM-65 NEO's unified Markdown man-page corpus (`fuzix/man/src/`), `whatis`/`apropos`, and narrow-terminal readability.
* **Scope:** **Mixed.** The `access.2` typo is a clear **upstream bug**. The `man.c` and `marksman.c` enhancements are **NEO-driven features** (though generally useful upstream if broken into clean feature PRs).

---

### `16-util-umount-exit-code.patch`

* **File:** `Applications/util/umount.c`
* **What it does:** Fixes missing braces around the `else` branch in `umount` so `err = 1` is only set on error and `main()` returns `err` (`0` on success) instead of unconditionally executing `return 1;`.
* **Why we needed it:** Scripts and tests running `umount /mnt` always received exit status `1` even when the unmount succeeded cleanly.
* **Scope:** **General upstream bug.** Clear one-line fix that should be submitted upstream.

---

### `17-util-more-marksman-fixes.patch`

- **Files:** `Applications/util/more.c`, `Applications/util/marksman.c`
- **What it does:**
  1. `util/more.c`: Tracks ANSI escape sequences (`ESC` / CSI `ESC [ ...`) as zero-width and never pauses inside an escape sequence; fixes tab-stop column math (`(col | 7) + 1`), ignores non-printing control bytes, avoids double-counting 80-column lines followed by `\n`, and ensures `--More--` always starts on a new line.
  2. `util/marksman.c`: Fixes `[...]` inline link parsing (`e[1] == '('` with matching `')'`, preserving plain UNIX option brackets like `[-a]` and `[ugoa][+-=]` instead of exponentially duplicating text), preserves intraword underscores (`AI_PROXY`, `MATH_FPU_MODE`, `size_t`) and unmatched delimiters as literals, adds a space after list bullets in `unordered_list()` / `ordered_list()`, widens `wordbuf` to 128 bytes with bounds checks, and fixes misaligned list-closing braces in `parse_line()`.
- **Why we needed it:** `man` pages rendered through `marksman | more` exhibited mid-line `--More--` prompts (`ore--` when pausing mid-CSI), exponential `SYNOPSIS` duplication across 88 of 116 man pages, stripped underscores in API/config names, and glued option bullets (`--a`, `---plain`, `*/etc/Agent.md`).
- **Scope:** **General upstream bugs.** All fixes apply to upstream FUZIX `more` and `marksman` and should be submitted upstream.

---

## Rebasing / Updating `UPSTREAM_COMMIT`

When advancing `UPSTREAM_COMMIT` in `fuzix/Makefile`:

1. Check which upstream-bug patches (`04`, `06`, `07`, `08`, `10`, `13`, `16`, `17`, and parts of `03`/`14`/`15`) have been fixed upstream and drop them if superseded.
2. Run `make -C fuzix deps` to test every remaining patch with `git apply --check`.
3. Re-generate any conflicting patch cleanly from `git -C upstream/fuzix-65816 diff` and update this `README.md`.
