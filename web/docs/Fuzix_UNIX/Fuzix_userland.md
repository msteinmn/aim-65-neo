# FUZIX 0.5 Userland on AIM-65 NEO (W65C816S)

## Overview

The AIM-65 NEO FUZIX userland is compiled with **Calypsi 65816** in 24-bit large model (`--code-model=large --data-model=large`) into relocatable `0x80A8` FUZIX binaries. Processes allocate 1–16 physical 64 KiB RAM banks from the full 2 MiB pool (`MAX_MAPS = 31`, 1,984 KiB available to processes out of 2,048 KiB physical RAM):

- **Base user bank (`udata.u_page`, `$1000..$EFFF`, 56 KiB) + optional extra banks (`$0000..$FFEF`):** Logical bank 0 holds entry code, base data/BSS, and the `sbrk()`/`malloc()` heap (`PROGLOAD = 0x1000`, `PROGTOP = 0xF000`), with multi-bank metadata/relocation cache at `u_page:$0000..$0FFF`, saved per-process Shared Math Direct Page (`$00:1000..$00:105E`, 95 B) at `u_page:$F000..$F05E`, and saved kernel/stack context at `u_page:$F100..$FFFF`. Multi-bank executables (>56 KiB) allocate additional 64 KiB code (`farcode`/`cfar`/`far`) and RAM (`zfar`) banks chained via `neo_bank_next[]`.
- **Bank 0 isolated user context (`$00:0600..$00:0FFF`, 2,560 B):** User Direct Page (`$0600..$06FF`, 256 B) and User Hardware Stack (`$0700..$0FFF`, 2,304 B, `S = $0FFF`). Kernel copy helpers (`usermem.s`) route user addresses `< $1000` to Bank 0 and `>= $1000` to `udata.u_page`.
- **Bank `$27` XIP Kernel & Shared Math ROM (Banks `$27` & `$25`):** `fuzix/tools/pack_flash_kernel.py` splits `fuzix/build/fuzix.hex` into **1,900 bytes** of Bank `$00` copy segments (`$00:1060..$00:17AF` for `bank0_tramp`/`cdata`/`switch` and `$00:FFE4..$00:FFFF` for vectors, reserving `$00:1000..$00:105F` for Flash Bank `$25` `Math_ROM.raw`) plus **54,497 bytes** of in-place Bank `$27` XIP `FlashCode` (`$27:1000..$27:E4E0`, 6,943 B free, compiled with `--code-model=compact --data-model=small`) inside the 64 KiB `build/rom/Fuzix_ROM.raw` image (`"FZ81"` header + CRC16-CCITT). Freeing Bank `$00` from executable kernel code enables a 48-block (24 KiB) disk buffer cache (`NBUFS = 48` in `KernelLowRam`), expanded tables (`ITABSIZE = 48`, `OFTSIZE = 64`, `NMOUNTS = 4`), and the Bank `$27`-resident `/dev/tty5` console (`neo_console.c`) and `/dev/sock0`–`/dev/sock3` networking (`devsock.c`) drivers. On cold reset, `FUZIX_AUTO_BOOT_ENTRY` in Bank `$20` SD-DOS probes LBA 0 for an MBR FUZIX partition (`$7F`/`$7E`), writes `"FZBT"` + `"hda<1..4>\0"` to `$00:04F0`, unlocks `MON_WP` (`CONFIG_REG_1 = $01`), `MVN`-unpacks the 1,914-byte Bank `$00` payload, and boots FUZIX straight to `/init` without a `bootdev:` prompt. No SD card, a FAT16 card, or holding any key (e.g. ESC) at reset stays in the AIM-65 Monitor.

Upstream sources are sparse-cloned automatically by `fuzix/Makefile` at pinned commit `901db6b06e658af1be0a655f388117db3bbbf5af` into `fuzix/upstream/fuzix-65816/` (`make clean` removes `fuzix/upstream/`) and patched reproducibly from `fuzix/patches/`:
- `01-kernel-bank65c816.patch` — kernel bank allocation / DP isolation fixes (`Kernel/mm/bank65c816.c`)
- `02-libc-types.patch` — `Library/include/sys/types.h` adjustments for Calypsi
- `03-v7sh-large-model.patch` — V7 Bourne shell 24-bit pointer fixes (`intptr_t` for `execexp` / `eval` across `args.c`, `defs.h`, `name.c`, `xec.c`)
- `04-v7ls-clean.patch` — `Applications/V7/cmd/ls.c` cleanup
- `05-libc-proc-h.patch` — match `struct p_tab` pointer widths in `Library/include/proc.h` to the 16-bit small-model kernel
- `06-kernel-exec16-pname.patch` — copy `argv[0]` from `abuf` in `Kernel/syscall_exec16.c` so short command names don't hit `valaddr_r()` at `u_top`
- `07-libc-calypsi-execl-null.patch` — select the `stdarg.h` `va_list` implementation in `Library/libs/execl.c` under `__CALYPSI__` (`arg0` is passed in `_Dp`, not adjacent to stack varargs) and define `NULL` as `((void *)0)` in `stdio.h` and `stdlib.h` so 24-bit variadic pointer sentinels carry full width
- `08-dosread-fat16-hd.patch` — FAT16 partition / hard-disk support for `dosread` on dual-boot SD images
- `09-kernel-exec16-multibank.patch` — hook `neo_exec_load_extra()` into `Kernel/syscall_exec16.c:_execve()` to load extra banks and apply 3-byte multi-bank relocations
- `10-libc-sscanf-large-model.patch` — fix `(uchar*)(unsigned)-1` pointer truncation in `sscanf.c`/`vsscanf.c` under 24-bit large model and widen `fp_scan()` accumulators to `long` in `vfscanf.c`
- `11-kernel-xip-syscall-dispatch.patch` — move `syscall_dispatch` out of Bank `$00` `cdata` into Bank `$00` `data` initialized from Bank `$27` `idata` to satisfy `.kbank` relocation checks under `--code-model=compact`
- `12-kernel-bufpool-section.patch` — place `bufpool[NBUFS]` (`NBUFS = 48`, 24,960 B) into dedicated `zbufpool` BSS in Bank `$00` `KernelLowRam` (`$00:2000..$00:9FFF`)
- `13-kernel-tty-sleep-race.patch` — hold `di()`/`irqrestore()` across condition-to-`psleep_flags_io()` transitions in `Kernel/tty.c` (`tty_read` and `tty_write`) to prevent lost wakeups

## Verified Commands (80 Binaries + 3 Hard Links)

All commands below are built against `libc.a` (250 modules, 80 far-pointer-aware syscall wrappers with 24-bit multi-bank `signal()` dispatch), `libm.a` (6 modules backed by Flash Bank `$25` `Math_ROM.raw` + optional Teensy 4.1 HW FPU, including float32 `%f`/`%e`/`%g` `printf`/`scanf` support), `libsocket.a` (BSD socket + TLS client API over `/dev/sock0`–`/dev/sock3`), `libreadline.a` (2 modules), and `libtermcap.a` (2 modules) by `fuzix/tools/build_userland.py --batch` and runtime-verified by `tests/test_fuzix_userland.py`, `tests/test_fuzix_milestone2.py`, `tests/test_fuzix_math_rom.py`, `tests/test_fuzix_login.py`, and `tests/test_fuzix_net.py`.

### Shells
| Command | Binary | Notes |
| :--- | :--- | :--- |
| `sh` | `/bin/sh` | V7 Bourne shell; launched as login shell (`-sh`) by `/init`, sources `/etc/profile`, supports pipelines, redirection, subshells, functions, background jobs (`&`), and `eval`. |
| `fsh` | `/bin/fsh` | Interactive V7 Bourne shell built with `-DBUILD_FSH` and `libreadline` line editing. |

### Filesystem & Disk
`ls`, `cat`, `cp`, `mv` (link to `cp`), `ln` (link to `cp`), `rm`, `mkdir`, `rmdir`, `chmod`, `touch`, `pwd`, `df`, `du`, `sync`, `dd`, `tar`, `tree`, `find`, `mount`, `umount`, `mkfs`, `fsck`, `fsck-fuzix`, `dosread`

### Editors, Pagers & Text Utilities
`nano`, `ed`, `vile`, `fleamacs`, `more`, `less`, `clear`, `diff`, `echo`, `wc`, `grep`, `fgrep`, `sed`, `sort`, `uniq`, `tr`, `head`, `tail`, `tee`, `cut`, `cmp`, `od`, `sum`, `cksum`, `seq`, `cal`

### Shell, Auth & System Utilities
`test`, `[` (link to `test`), `true`, `false`, `expr`, `fpu`, `sleep`, `uname`, `env`, `basename`, `dirname`, `which`, `xargs`, `ps`, `kill`, `free`, `uptime`, `stty`, `chmem`, `date`, `setdate`, `reboot`, `id`, `whoami`, `who`, `passwd`, `su`, `sudo`

### Networking Utilities (NEO-MUX Channel 5 via `libsocket.a` + `tools/neo_term.py`)
`nc` (TCP/UDP netcat), `ntpdate` (NTP clock query & RTC/system time sync), `httpget` (HTTP & host-offloaded HTTPS/TLS fetcher)

- **Where networking utilities run:** Available from any `tools/neo_term.py` terminal (`tty1`–`tty4`) and from standalone `/dev/tty5` (RP2040 LCD + CH9350 keyboard) whenever `neo_term.py` is connected on UART A in NEO-MUX mode to proxy Channel 5. Plain raw serial terminals (`screen`, `minicom`, `picocom`) do not proxy Channel 5.

- **`fpu` (`/bin/fpu`):** Queries or toggles Bank `$25` `Math_ROM.raw` / Teensy 4.1 NE hardware FPU acceleration (`fpu [status | on | off | hw | sw | check | run <hw|sw> <cmd> [args...]]`). FUZIX boots in 65C816 SW mode (`0`); requesting HW mode falls back cleanly to SW if the Teensy FPU is not installed.

### Languages & Runtimes
| Command | Binary | Notes |
| :--- | :--- | :--- |
| `python` | `/bin/python` | **MicroPython v1.29.0** multi-bank executable (10 logical 64 KiB banks: 6 code + 4 x 64 KiB = **256 KiB GC heap**, ~363 KiB on disk). Supports interactive raw-`termios` REPL with `SIGINT` (`Ctrl-C`), scripts, `-c`, stdin/stdout pipes, POSIX `open()`/`os`/`time`, `socket` (TCP/UDP/DNS/TLS via `/dev/sock0`–`/dev/sock3`), Bank `$25` `Math_ROM.raw` + Teensy FPU (`math`/`neo`), root-gated `machine` HAL (`RTC` via `/dev/rtc`, VIA `Pin`/`Signal`/`SoftSPI`, guarded `mem8/16/32`), and two concurrent instances in disjoint RAM banks. |

## Multi-Bank Executables (>56 KiB)

Large applications exceeding the 56 KiB single-bank window (MicroPython v1.29.0, `/bin/nano` with 512 KiB / 8-bank RAM buffer, Go VM, Fortran, `cpm`) are supported by the multi-bank `0x80A8` loader and relocator (`a_hints` bit 7 set, `"MB"` header `0x424D`, 3-byte `(src_lb, dst_lb, offset)` relocation records):

- **Kernel relocation:** `neo_exec_load_extra()` allocates up to 16 logical 64 KiB banks, loads/zeroes extra code and RAM banks, patches all relocations on load, and caches up to 1,344 entries in `u_page:$0040..$0FFF` for `fork()`. `neo_fork_reloc()` copies all banks and rewrites static relocations plus dynamic far pointers / `JSL` returns in base BSS/heap, User DP, and Bank 0 stack (`vfork()` uses standard `fork()` semantics).
- **Far-pointer syscalls:** `gen_syscalls.py` wraps POSIX syscalls so paths and `read`/`write` buffers located in extra banks bounce transparently through Bank 0 stack buffers.
- **Key limits:** Up to 16 logical banks per binary (31 physical banks system-wide), `sbrk()` heap stays in logical bank 0 (`$1000..$EFFF`), `fork()` static relocations are capped at 1,344 cached entries, and dynamically created pointers stored inside extra RAM banks (`lb > 0`) are not scanned on `fork()`. See `Fuzix-65816-ABI-architecture.md` (Section 5.9) for the complete wire format and relocation details.

## Multi-User Login, Accounts, Passwords & Permissions

FUZIX on the AIM-65 NEO boots into a standard Unix multi-user login stack driven by `/init` (`fuzix/userland/init_login.c`, multi-call `init`/`getty`/`login`) and `/etc/inittab`.

### Login Procedure

1. **Bootstrap:** `/init` opens `/dev/tty1`, remounts `/` read-write, syncs the kernel clock from `/dev/rtc` (DS3231M), initializes `/var/run/utmp`, and emits the invisible ECMA-48 APC beacon `ESC _ NEO-MUX 1 ESC \` (ignored by plain serial terminals; detected by `tools/neo_term.py` to activate 4-channel NEO-MUX v1).
2. **On-Demand TTY Supervision (`/etc/inittab`):** `/init` always spawns `getty -L -h /dev/tty1` (`respawn`), while `/dev/tty2`–`/dev/tty4` (NEO-MUX) and `/dev/tty5` (standalone RP2040 80x24 LCD + CH9350 keyboard) use `ondemand` entries — spawning zero idle `getty` processes or 64 KiB banks at boot until `MUX_OPEN` or a CH9350 keypress triggers `SIGUSR1` + `NEO_TIOC_CARRIER`.
3. **Authentication:** `getty` prints `/etc/issue` and prompts `login: `. If the account has a non-empty password hash in `/etc/passwd`, `login` disables terminal echo, prompts `Password: `, and verifies via `crypt()`.
4. **Session Startup:** On success, `login` records the session in `/var/run/utmp`, sets `gid`/`uid` (`initgroups`, `setgid`, `setuid`), changes to the user's home directory (`chdir(pw_dir)`, falling back to `/`), displays `/etc/motd`, sets `PATH`, `TERM`, `HOME`, `USER`, `LOGNAME`, and `SHELL`, and `exec`s the login shell (`-sh`).
5. **Logout & Bank Reclamation:** Press `Ctrl-D` on an empty prompt (or close a NEO-MUX browser pane, which sends `MUX_CLOSE` -> `SIGHUP`) to terminate the session. `/init` automatically respawns `getty` on `/dev/tty1`, while `ondemand` terminals (`tty2`–`tty5`) are reaped without auto-respawning — returning their 64 KiB user banks immediately to the free pool until reopened or another CH9350 key is pressed.

### Default Accounts (`/etc/passwd` & `/etc/group`)

| Username | UID / GID | Home Directory | Default Shell | Default Password | Role |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `root` | `0` / `0` | `/root` | `/bin/sh` | *(empty — press Enter at `login: root`)* | Superuser; unrestricted filesystem & hardware access |
| `neo` | `100` / `100` | `/home/neo` | `/bin/sh` | *(empty — press Enter at `login: neo`)* | Standard unprivileged user for everyday sessions & demos |

### Managing Passwords & Switching Users

* **`passwd`:** Set or change the password for the current user (or `passwd neo` as `root`), writing the `crypt()` hash to `/etc/passwd`.
* **`su [user]`:** Switch to `root` (or another user) within an existing terminal session.
* **`id`, `whoami`, `who`:** Inspect active UID/GID (`uid=0(root)` / `uid=100(neo)`) and list all logged-in TTY sessions across `/dev/tty1`–`/dev/tty5`.

### Permissions & Hardware Privilege Boundaries

* **Filesystem Permissions:** Standard Unix `rwx` owner/group/other bits are enforced by the kernel. `/home/neo` is owned by `100:100` (`0755`), `/root` is owned by `0:0` (`0755`), `/tmp` is world-writable (`0777`), and system binaries/config under `/bin` and `/etc` are owned by `root` (`0755` / `0644`).
* **Root-Gated Hardware Access:** Non-root users (`neo`) can run compilers, editors, pipes, and `/bin/python` (including Bank `$25` `math`), but kernel/userland guards return `EPERM` when non-root processes attempt privileged hardware operations:
  * `/bin/fpu on` / `/bin/fpu off` (switching global `$00:105F` Teensy 4.1 HW FPU mode)
  * `/bin/python` `machine.Pin`, `machine.Signal`, `machine.SoftSPI`, and `machine.mem8`/`mem16`/`mem32` VIA GPIO writes

## Root Filesystem Layout (`build/fuzix_sd.img`)

Formatted as a 17,408 KiB MBR-partitioned SD image with a 32,768-block (16 MiB @ 512 B/block) FUZIX root filesystem at LBA 2048 (120 inodes used, ~29,305 free blocks):

- `/init` — multi-user PID 1 (`init_login.c`, hard-linked to `/bin/getty` and `/bin/login`): opens `/dev/tty1`, remounts `/` read-write, syncs system time from the DS3231M RTC, emits the `NEO-MUX 1` APC beacon, and supervises `/etc/inittab` across `/dev/tty1` (`respawn`) and `/dev/tty2`–`/dev/tty5` (`ondemand`).
- `/bin/` — all 80 compiled large-model binaries (including `/bin/fpu`, `/bin/python`, `/bin/nc`, `/bin/ntpdate`, `/bin/httpget`) plus hard links `mv` → `cp`, `ln` → `cp`, and `[` → `test`.
- `/dev/` — `tty` (2,0), `tty1`–`tty5` (2,1..5), `sock0`–`sock3` (5,0..3), `hda`/`hda1`–`hda4`, `null` (4,0), `zero` (4,2), `proc` (4,3), `rtc` (4,5).
- `/etc/` — `inittab`, `issue`, `motd`, `passwd` (`root` UID 0 `/root`, `neo` UID 100 `/home/neo`), `group`, `profile` (`PATH=/bin:/usr/bin:.`, `CTTY=/dev/tty1`, `TERM=vt100`), `termcap`, `mtab` (`/dev/hda1 / fuzix rw 0 0`).
- `/root/` & `/home/neo/` — home directories for `root` (`0:0`, `0755`) and `neo` (`100:100`, `0755`).
- `/tmp/` — world-writable (`0777`) temporary directory.
- `/usr/include/` — `math.h`, `neo_math.h`, and `math_syms.inc` (Bank `$25` `Math_ROM.raw` C headers and 65C816 assembly jump-table symbols).

## Build & Verification Commands

```bash
# Unified build (clones & patches upstream if missing, builds kernel + Fuzix_ROM.raw + libc/libm + 73 binaries + build/fuzix_sd.img)
make fuzix
# Build just the Bank $27 Flash kernel image or the full 512 KiB SST39VF040 Flash image:
make fuzix-rom         # -> build/rom/Fuzix_ROM.raw (64 KiB, Bank $27)
make fuzix-python      # -> rebuild libc/libm + /bin/python + build/fuzix_sd.img
make flash-image       # -> build/rom/aim65_neo_flash_512k.bin (Banks $20-$25 & $27; Bank $26 erased 0xFF)

# Or directly inside fuzix/:
make -C fuzix          # runs: kernel rom libc userland sd
make -C fuzix clean    # removes build/, upstream/, userland/bin/, userland/*.bin, ../build/fuzix_sd.img, ../build/rom/Fuzix_ROM.raw

# Hardware-parity cold boot in the simulator (unpacks Bank $27 Fuzix_ROM.raw automatically):
./run_sim.sh --sd-image build/fuzix_sd.img

# Individual userland / SD image scripts (when upstream is already checked out & patched)
python3 fuzix/tools/build_libc.py
python3 fuzix/tools/build_userland.py --batch
python3 fuzix/tools/build_micropython.py
python3 fuzix/tools/mk_sdcard.py

# Run all 50 FUZIX tests across boot, userland, Flash cold-boot, hardening, Milestone 2, Milestone 3, Math ROM, login, and NEO-MUX:
make test-fuzix
# or run pytest suites individually:
pytest tests/test_fuzix_boot.py -s
pytest tests/test_fuzix_userland.py -s
pytest tests/test_fuzix_flash_boot.py -s
pytest tests/test_fuzix_hardening.py -s
pytest tests/test_fuzix_milestone2.py -s
pytest tests/test_fuzix_milestone3.py -s
pytest tests/test_fuzix_math_rom.py -s
pytest tests/test_fuzix_micropython.py -m "not slow" -v
pytest tests/test_fuzix_login.py tests/test_fuzix_mux.py tests/test_fuzix_tty5.py tests/test_fuzix_net.py
```

## Known Quirks & V7 Syntax Notes

- **`tar`**: Uses `getopt()` option parsing and requires a leading dash on flags: `tar -cf /tmp/a.tar /etc/motd` and `tar -tf /tmp/a.tar` (not bare `tar cf`).
- **`more`**: When reading from a pipe (`cmd | more`), opens `$CTTY` to read interactive paging keys; `/etc/profile` exports `CTTY=/dev/tty1` automatically for login shells.
- **`fsck` / `fsck-fuzix`**: Checking `/dev/hda1` while `/` is mounted read-write detects the active dirty mount flag and prompts `Continue? ` on `stdin`; use `echo n | fsck -a /dev/hda1` for non-destructive live superblock checks.
- **`tr`**: Uses classic bracketed range syntax: `tr '[a-z]' '[A-Z]'` (not `tr a-z A-Z`).
- **`head`**: Uses classic V7 `-N` syntax: `head -2 file` (not `head -n 2`).
- **`fsh -c`**: Non-login invocations do not source `/etc/profile`; pass full paths or set `PATH` when invoking non-interactively.
