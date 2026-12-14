# FUZIX 0.5 Userland on AIM-65 NEO (W65C816S)

## Overview

The AIM-65 NEO FUZIX userland is compiled with **Calypsi 65816** in 24-bit large model (`--code-model=large --data-model=large`) into relocatable `0x80A8` FUZIX binaries. Each process runs in its own 64 KiB RAM bank (`MAX_MAPS = 16`, 1024 KiB available to processes out of 1088 KiB configured / 2 MiB physical RAM):

- **User bank (`udata.u_page`, `$1000..$EFFF`, 56 KiB):** Program code, read-only data, relocation table, BSS, and `sbrk()`/`malloc()` heap (`PROGLOAD = 0x1000`, `PROGTOP = 0xF000`, `a_base = 0x10`, `a_size = 0xE0`), with per-process saved kernel/stack context at `bank:$F100..$FFFF`.
- **Bank 0 isolated user context (`$00:0600..$00:0FFF`, 2,560 B):** User Direct Page (`$0600..$06FF`, 256 B) and User Hardware Stack (`$0700..$0FFF`, 2,304 B, `S = $0FFF`). Kernel copy helpers (`usermem.s`) route user addresses `< $1000` to Bank 0 and `>= $1000` to `udata.u_page`.
- **Flash-resident kernel & autonomous boot (Bank `$27`, `$270000..$27FFFF`):** `fuzix/tools/pack_flash_kernel.py` packs `fuzix/build/fuzix.hex` (39.6 KiB across 3 segments) into a 64 KiB Bank `$27` Flash image (`build/rom/Fuzix_ROM.raw`, `"FZ81"` header + CRC16-CCITT). On cold reset, `FUZIX_AUTO_BOOT_ENTRY` in Bank `$20` SD-DOS probes LBA 0 for an MBR FUZIX partition (`$7F`/`$7E`), writes `"FZBT"` + `"hda<1..4>\0"` to `$00:04F0`, unlocks `MON_WP` (`CONFIG_REG_1 = $01`), `MVN`-unpacks Bank `$27` into Bank 0 SRAM, and boots FUZIX straight to `/init` without a `bootdev:` prompt. No SD card, a FAT16 card, or holding any key (e.g. ESC) at reset stays in the AIM-65 Monitor.

Upstream sources are sparse-cloned automatically by `fuzix/Makefile` at pinned commit `f469e587e686d85bc3bbfb417f064305c1969189` into `fuzix/upstream/fuzix-65816/` (`make clean` removes `fuzix/upstream/`) and patched reproducibly from `fuzix/patches/`:
- `01-kernel-bank65c816.patch` — kernel bank allocation / DP isolation fixes (`Kernel/mm/bank65c816.c`)
- `02-libc-types.patch` — `Library/include/sys/types.h` adjustments for Calypsi
- `03-v7sh-large-model.patch` — V7 Bourne shell 24-bit pointer fixes (`intptr_t` for `execexp` / `eval` across `args.c`, `defs.h`, `name.c`, `xec.c`)
- `04-v7ls-clean.patch` — `Applications/V7/cmd/ls.c` cleanup
- `05-libc-proc-h.patch` — match `struct p_tab` pointer widths in `Library/include/proc.h` to the 16-bit small-model kernel
- `06-kernel-exec16-pname.patch` — copy `argv[0]` from `abuf` in `Kernel/syscall_exec16.c` so short command names don't hit `valaddr_r()` at `u_top`
- `07-libc-calypsi-execl-null.patch` — select the `stdarg.h` `va_list` implementation in `Library/libs/execl.c` under `__CALYPSI__` (`arg0` is passed in `_Dp`, not adjacent to stack varargs) and define `NULL` as `((void *)0)` in `stdio.h` and `stdlib.h` so 24-bit variadic pointer sentinels carry full width

## Verified Commands (59 Binaries + 3 Hard Links)

All commands below are built against `libc.a` (248 modules, 80 syscall wrappers) and `libreadline.a` (2 modules) by `fuzix/tools/build_userland.py --batch` and runtime-verified by `tests/test_fuzix_userland.py`.

### Shells
| Command | Binary | Notes |
| :--- | :--- | :--- |
| `sh` | `/bin/sh` | V7 Bourne shell; launched as login shell (`-sh`) by `/init`, sources `/etc/profile`, supports pipelines, redirection, subshells, functions, background jobs (`&`), and `eval`. |
| `fsh` | `/bin/fsh` | Interactive V7 Bourne shell built with `-DBUILD_FSH` and `libreadline` line editing. |

### Filesystem & Disk
`ls`, `cat`, `cp`, `mv` (link to `cp`), `ln` (link to `cp`), `rm`, `mkdir`, `rmdir`, `chmod`, `touch`, `pwd`, `df`, `du`, `sync`, `dd`, `tar`, `tree`, `mount`, `umount`, `fsck`, `fsck-fuzix`

### Text & Pipeline Utilities
`echo`, `wc`, `grep`, `fgrep`, `sed`, `ed`, `more`, `sort`, `uniq`, `tr`, `head`, `tail`, `tee`, `cut`, `cmp`, `od`, `sum`, `cksum`, `seq`, `cal`

### Shell & System Utilities
`test`, `[` (link to `test`), `true`, `false`, `sleep`, `uname`, `env`, `basename`, `dirname`, `which`, `xargs`, `ps`, `kill`, `free`, `uptime`, `stty`, `date`, `id`, `whoami`

## Root Filesystem Layout (`build/fuzix_sd.img`)

Formatted as a 3072 KiB MBR-partitioned SD image with a 4096-block (2 MiB @ 512 B/block) FUZIX root filesystem at LBA 2048 (78 inodes used, ~2603 free blocks):

- `/init` — minimal Calypsi small-model PID 1 (`583` bytes): opens `/dev/tty1`, remounts `/` read-write, and spawns `/bin/sh` as `-sh` (respawning on exit).
- `/bin/` — all 59 compiled large-model binaries plus hard links `mv` → `cp`, `ln` → `cp`, and `[` → `test`.
- `/dev/` — `tty1` (2,1), `hda1` (0,1), `null` (4,0), `zero` (4,2), `proc` (4,3).
- `/etc/` — `motd`, `passwd` (`root:x:0:0:root:/:/bin/sh`), `group`, `profile` (`PATH=/bin:/usr/bin:.` and `CTTY=/dev/tty1`, exported), `mtab` (`/dev/hda1 / fuzix rw 0 0`).
- `/tmp/` — world-writable (`0777`) temporary directory.

## Build & Verification Commands

```bash
# Unified build (clones & patches upstream if missing, builds kernel + Fuzix_ROM.raw + libc + 59 binaries + build/fuzix_sd.img)
make fuzix
# Build just the Bank $27 Flash kernel image or the full 512 KiB SST39VF040 Flash image:
make fuzix-rom         # -> build/rom/Fuzix_ROM.raw (64 KiB, Bank $27)
make flash-image       # -> build/rom/aim65_neo_flash_512k.bin (Banks $20-$25 & $27; Bank $26 erased 0xFF)

# Or directly inside fuzix/:
make -C fuzix          # runs: kernel rom libc userland sd
make -C fuzix clean    # removes build/, upstream/, userland/bin/, userland/*.bin, ../build/fuzix_sd.img, ../build/rom/Fuzix_ROM.raw

# Hardware-parity cold boot in the simulator (unpacks Bank $27 Fuzix_ROM.raw automatically):
./run_sim.sh --sd-image build/fuzix_sd.img

# Individual userland / SD image scripts (when upstream is already checked out & patched)
python3 fuzix/tools/build_libc.py
python3 fuzix/tools/build_userland.py --batch
python3 fuzix/tools/mk_sdcard.py

# Run all FUZIX tests: kernel/boot (13), userland runtime (4), and Flash Bank $27 cold-boot (4)
make test-fuzix
# or run pytest suites individually:
pytest tests/test_fuzix_boot.py -s
pytest tests/test_fuzix_userland.py -s
pytest tests/test_fuzix_flash_boot.py -s
```

## Known Quirks & V7 Syntax Notes

- **`tar`**: Uses `getopt()` option parsing and requires a leading dash on flags: `tar -cf /tmp/a.tar /etc/motd` and `tar -tf /tmp/a.tar` (not bare `tar cf`).
- **`more`**: When reading from a pipe (`cmd | more`), opens `$CTTY` to read interactive paging keys; `/etc/profile` exports `CTTY=/dev/tty1` automatically for login shells.
- **`fsck` / `fsck-fuzix`**: Checking `/dev/hda1` while `/` is mounted read-write detects the active dirty mount flag and prompts `Continue? ` on `stdin`; use `echo n | fsck -a /dev/hda1` for non-destructive live superblock checks.
- **`tr`**: Uses classic bracketed range syntax: `tr '[a-z]' '[A-Z]'` (not `tr a-z A-Z`).
- **`head`**: Uses classic V7 `-N` syntax: `head -2 file` (not `head -n 2`).
- **`fsh -c`**: Non-login invocations do not source `/etc/profile`; pass full paths or set `PATH` when invoking non-interactively.
