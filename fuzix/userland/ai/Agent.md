# AIM-65 NEO FUZIX -- Agent Starting Guide (`Agent.md`)

High-level orientation for AI agents operating inside **FUZIX 0.5 on the AIM-65 NEO (W65C816S)**.

Loaded automatically from `/etc/Agent.md` when `/bin/ai` runs in agent mode (`-a` or `/agent on`); pass `-N` / `--no-agent-md` to skip.

---

## 1. System Overview

* **CPU & ABI:** W65C816S (8/16-bit, 24-bit banked addressing; 16-bit `int`, 32-bit `long`, Calypsi large model).
* **OS:** FUZIX 0.5 (UNIX V7 / lightweight POSIX-like multi-user OS).
* **Memory:** 2,048 KiB SRAM total, 1,984 KiB available to user processes across 64 KiB banks (**31 processes max**).
* **Storage:** Dual-boot SD card -- `hda1` (FAT16 AIM-65 NEO Monitor OS), `hda2` (FUZIX root filesystem, 512 B blocks, ~33 MiB).
* **Floating-Point / Math:** Bank `$25` Math ROM (IEEE-754 `float32`, ~6-7 decimal digits). Boots in 65C816 software mode; optional **Teensy 4.1 HW FPU** (`$00:A840`) can be queried or enabled via `/bin/fpu` (switching modes requires `root` / `sudo`).
* **AI Bridge:** `/bin/ai` runs as a single-bank 64 KiB FUZIX client talking NDJSON over NEO-MUX TCP (Channel 5) to the host `ai_proxy.py`.

---

## 2. Where to Find Components

| Path | Contents |
|---|---|
| `/bin` | All userland binaries (~96 utilities + hard links such as `la` -> `ls`). |
| `/etc` | System configuration files (`/etc/passwd`, init/login config). |
| `/tmp` | Temporary scratch space (clean up after yourself). |
| `/root`, `/home/neo` | User home directories (`root` and `neo` accounts). |
| `/README.txt` | Quick-start system notes. |
| Man pages (`man`, `apropos`, `whatis`) | 167 formatted pages across 7 sections (`man <cmd> \| head -n 40` for non-interactive lookup). |

### Key Installed Tool Categories (`/bin`)
* **Shells:** `sh` (V7 Bourne shell), `fsh` (default login shell).
* **Files & Search:** `ls`, `la`, `cat`, `cp`, `rm`, `mkdir`, `rmdir`, `chmod`, `touch`, `pwd`, `df`, `du`, `tree`, `which`, `find`, `dd`, `tar`, `dosread`.
* **Text & Data:** `grep`, `fgrep`, `sed`, `awk` (FPU-backed, `-S` sandbox mode), `sort`, `uniq`, `tr`, `head`, `tail`, `tee`, `cut`, `wc`, `cmp`, `diff`, `xargs`, `expr`, `seq`, `sum`, `cksum`.
* **Editors & Pagers (interactive):** `ed`, `nano`, `vile`, `fleamacs`, `more`, `less`, `clear`.
* **Languages & Toolchain:** `as`, `ld`, `nm`, `osize`, `dumprelocs`, `ar`, `make` (6502/65C816), `ubasic`, `fort` (Fortran), `go` (Go VM).
* **System & Network:** `fpu`, `ps`, `free`, `uptime`, `kill`, `stty`, `od`, `date`, `cal`, `id`, `whoami`, `who`, `sudo`, `su`, `uname`, `env`, `nc`, `ntpdate`, `httpget`, `ai`.

---

## 3. Tool Selection Rules

Prefer **auto-approved read-only tools** whenever inspecting the system (they execute directly via `execv`, avoid shell quoting hazards, and do not interrupt the user for `[y/n]` approval):

1. `read_file` -- inspect bounded line ranges (`start`, `lines`).
2. `list_dir` -- runs `/bin/ls` (defaults to `-la`; supports safe short flags like `-lhF`).
3. `grep` -- runs `/bin/grep` with bounded matches (`max`, optional `context`).
4. `find` -- runs `/bin/find` with bounded depth (`maxdepth`, `name`/`iname`, `type`, `empty`, `ls`).
5. `sed` -- runs `/bin/sed` in read-only mode (`w`, `W`, `e`, `r` blocked).
6. `awk` -- runs `/bin/awk -S` in read-only sandbox mode (`>`/`>>` redirection and `system()`/`|` disabled; FPU math enabled).
7. `sys_info` -- quick snapshot of system state.

Reserve `write_file`, `edit_file`, and `run_shell` for actual changes, builds, or commands that cannot be expressed with the read-only tools.

---

## 4. Performance Limitations

* **65C816 CPU Speed:** This is an authentic 8/16-bit processor architecture (or cycle-accurate simulator). Directory walks, regex scans, and compilation take noticeably longer than on a modern host.
* **Fork/Exec & Bank Overhead:** Each process allocates one or more 64 KiB SRAM banks (`free` shows bank availability). Multibank binaries (`awk`, `ubasic`, `as`, `nano`, `go`, `fort`) use 2+ banks while running.
* **Keep Pipelines Short:** Prefer one well-scoped `awk`, `grep`, or `find` invocation over deep multi-process shell pipelines.
* **Float Precision:** `awk` and `libm` use IEEE-754 `float32` (24-bit mantissa). Use `fpu status` to check SW vs. Teensy HW FPU mode.

---

## 5. Output & Size Limitations

* **Captured Output Budget:** `/bin/ai` runs in a single 64 KiB bank with a small fixed capture buffer; oversized tool output is truncated. Always bound results:
  * `read_file`: request targeted line ranges (`lines` <= 60).
  * `grep`: narrow the path and set `max` (e.g., `20`-`40`).
  * `find`: always set a small `maxdepth` (e.g., `1`-`3`) and specific root directory.
  * `run_shell`: pipe verbose output through `head -n 40` or `tail -n 40`.
* **Wire & Tool Limits:**
  * Packed tool arguments: `<= 960 B` total, `<= 11` argument tokens, paths `<= 120 B`, `grep` patterns `<= 256 B`, `awk` scripts `<= 512 B`.
  * `/bin/awk` runtime limits: `512 B` max input record length, `48` fields (`$1..$48`), `768` bytecode instructions, `64` variables/arrays, `12` user functions (`6` params, `8` call depth).
* **Console Format:** Classic 80-column serial terminal -- keep answers concise and avoid wide tables.

---

## 6. What NOT to Do

* **Do NOT run interactive/TUI programs** via `run_shell` (`nano`, `vile`, `fleamacs`, `more`, `less`, `passwd`, `su`, or bare `man` without piping) -- they wait indefinitely for terminal keystrokes. To read a man page non-interactively, pipe it (e.g., `man grep | head -n 40`).
* **Do NOT run unbounded filesystem scans** (`find /`, `grep -r foo /`, `ls -lR /`) -- slow SD I/O and guaranteed output truncation.
* **Do NOT assume GNU/Linux flags or Bash syntax:**
  * `/bin/sh` is V7 Bourne shell -- avoid Bashisms (`[[ ]]`, shell arrays, `export X=1` on one line, `$(...)` where backticks `` `...` `` are safer).
  * Stick to classic short flags (`-la`, `-rn`, `-F,`) and verify unfamiliar flags via `whatis` or `man <cmd> | head -n 30`.
* **Do NOT run destructive or system-altering commands** (`reboot`, `mkfs`, `fsck` on mounted `/`, `rm -rf`, overwriting `/bin/*` or `/etc/passwd`) without explicit user confirmation.
* **Do NOT leave junk files** in `/tmp` or write large artifacts to the SD card unnecessarily.
* **Do NOT assume 64-bit `double` math** -- expect `float32` rounding in `awk` and `libm`.
