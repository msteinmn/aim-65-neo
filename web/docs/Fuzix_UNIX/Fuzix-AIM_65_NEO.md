# FUZIX on the AIM-65 NEO — Capabilities Reference

**Platform:** WDC 65C816 · 2 MB RAM · 512 KB shared Flash · DUART console (USB bridge) · VIA 65C22 timer · SD card
**Toolchain:** Calypsi 65816 (full IEEE-754 FP) · Flash Bank `$25` Math ROM · optional Teensy 4.1 HW FPU · native 65C816 `as`/`ld`/`ar`/`make`
**FUZIX reference:** v0.5 (2 May 2026), pinned upstream commit `901db6b0` (auto-fetched and patched by `fuzix/Makefile`) · upstream `codeberg.org/EtchedPixels/FUZIX`

This document describes *what FUZIX on the AIM-65 NEO gives you*—its architecture, installed commands, native development tools, storage model, and honest limits—rather than how to port it.

---

## Port Status at a Glance

| Subsystem | Implemented State on AIM-65 NEO |
|---|---|
| **Kernel & Cold Boot** | Flash-resident Bank `$27` XIP kernel (`build/rom/Fuzix_ROM.raw`, assembled into `build/rom/aim65_neo_flash_512k.bin` via `make flash-image`); autonomous SD MBR cold boot (`FUZIX_AUTO_BOOT_ENTRY`, `"FZ81"`/`"FZBT"` mailbox, CRC16-CCITT check, `$80` active-partition selection, DUART `ESC` escape hatch, and on-demand `SD> FUZIX [1-4]`). |
| **Memory & Processes** | Full 31-bank user RAM (`MAX_MAPS = 31`, 1,984 KiB), `NBUFS = 48` (24 KiB) disk buffer cache, Calypsi 24-bit large-model userland ABI (`libc.a` 250 modules, `libm.a`, `libreadline.a`, `libtermcap.a`, 80 far-pointer syscall wrappers), 24-bit `signal()` dispatch, single-bank (`0x5243`) & multi-bank (`MB81` >56 KiB) relocatable `execve()`/`fork()`, and 2,304-byte Bank 0 user stack. |
| **Floating Point & RTC** | Preemption-safe Flash Bank `$25` Shared Math ROM (`Math_ROM.raw`) with Math Direct Page context switching, runtime-switchable Teensy 4.1 HW FPU acceleration (`/bin/fpu`, `<math.h>`, `<neo_math.h>`), and DS3231M hardware RTC sync. |
| **Consoles & Multi-User** | Multi-user `init`/`getty`/`login` (`root` + `neo`), on-demand `SIGUSR1` TTY spawning, in-kernel **NEO-MUX v1** 4-TTY multiplexing over UART A (`/dev/tty1`–`/dev/tty4`), and standalone local console `/dev/tty5` (RP2040 80x24 LCD + CH9350 USB keyboard). |
| **Userland & Native Dev** | 92 userland binaries (+ 3 hard links): MicroPython v1.29.0 (`/bin/python`), native 65C816 toolchain (`as`, `ld`, `ar`, `make`, `nm`, `osize`, `dumprelocs`), V7 `/bin/sh`, line-editing `/bin/fsh`, `nano`, `vile`, `fleamacs`, `less`, `dosread`, `fpu`, and 162 on-target `man` pages. |
| **Storage & Verification** | Automated 32 MiB (`65,535`-block) single-OS (`build/fuzix_sd.img` via `make fuzix`) and 64 MiB macOS-mountable dual-boot (`build/dual_sd.img` via `make dual-sd`) SD images; **50 system tests + 11 native toolchain tests** passing across `test_fuzix_{boot,userland,flash_boot,hardening,milestone2,milestone3,math_rom,login,mux,asm_toolchain}.py`. |

---

## 1. Why the NEO is an unusually good FUZIX host

| NEO resource | What FUZIX does with it |
|---|---|
| 65C816 native mode | The CPU's own bank registers act as the MMU — each process gets a private 64 K map with no external mapper |
| 2 MB RAM | 32 x 64 K physical banks (`MAX_MAPS = 31` / 1,984 KiB user RAM available to processes), supporting both single-bank processes and multi-bank executables (>56 KiB, up to 16 logical banks). **Swapping is unnecessary** — the port's least-finished area simply does not apply |
| 512 KB shared Flash | Bank `$27` XIP FUZIX kernel (`build/rom/Fuzix_ROM.raw` at `$270000–$27FFFF`): 48.7 KiB (`49,820 B`) of 16-bit `--code-model=compact` kernel code executes directly in place from Flash (`$27:1000..$27:D29B`, `11,620 B` free, including the `/dev/tty5` CH9350 + RP2040 LCD driver), while only **1,914 bytes** of Bank `$00` trampolines, `cdata`, `switch`, and vectors (CRC16-CCITT verified) are unpacked via `MVN` on cold boot or `SD> FUZIX [1-4]` (hold ESC at reset to stay in Monitor) — freeing Bank `$00` SRAM for a 48-block (24 KiB) disk buffer cache (`NBUFS = 48`). Shared 16 KiB `Math_ROM.raw` lives in Bank `$25` (`$250000–$253FFF`); Bank `$26` remains free for `FLASHRAW` |
| SD card | Pre-populated 65,535-block (~32 MiB, maximum `blk512` volume size) FUZIX root filesystem (`build/fuzix_sd.img` via `make fuzix`, `hda1`), or 64 MiB macOS-mountable dual-boot card (`build/dual_sd.img` via `make dual-sd`: Partition 1 = FAT16 SD-DOS, Partition 2 = 32 MiB FUZIX `hda2`, preserved across `SD> INIT` and Monitor `8`) |
| DUART channel A | Primary serial console (`/dev/tty1`) + in-kernel **NEO-MUX v1** COBS multiplexer supporting 4 concurrent virtual terminals (`/dev/tty1`–`/dev/tty4`, `NEO_MUX_CHANS = 4`, with `tty2`–`tty4` spawned on demand via `SIGUSR1`) over the single USB bridge |
| DUART channel B | Committed to the SC18IM704 I2C bridge — shared atomically (`di()`/`irqrestore()`) between the DS3231M hardware RTC (`$68`) and the RP2040 80x24 VT100 SPI LCD display (`$42`), paired with the CH9350L USB keyboard (`$00:A080` / `IRQ4B`) as on-demand standalone console `/dev/tty5` (`NUM_DEV_TTY = 5`); not free for SLIP |
| VIA 65C22 | System tick (`100 Hz`, implemented) |
| Bank `$25` `Math_ROM.raw` + `libm.a` + Teensy 4.1 FPU | Live in FUZIX userland: preemption-safe IEEE-754 float32 + transcendentals with runtime SW/HW toggling via `/bin/fpu` and `<neo_math.h>` |

Most FUZIX machines are 64 K–512 K systems fighting for banks. The NEO is a **many-user, many-process** FUZIX box by 8-bit standards.

---

## 2. What FUZIX is

A Unix-like OS for 8/16/32-bit machines by Alan Cox. The kernel descends from **UZI** — Doug Braun's 1995 *Unix Z-80 Implementation*, a from-scratch V7-style Unix small enough to run on a 64 KB Z80 — merged with its forks (UZI180 for banked Z180, UZIX, UMZIX).

FUZIX keeps that tiny kernel but moves the API forward: from **V7** toward **System III / System V**, with selected **POSIX** interfaces, plus ideas and utilities from **ELKS** and **OMU**. The result is real `fork`/`exec`, pipes, signals, permissions, multi-user — and the authentic V7 Bourne shell.

*Motto: Because Small Is Beautiful.*

### Ancestry in one table

| Term | What it is | What FUZIX takes from it |
|---|---|---|
| **V7** | Seventh Edition Unix, Bell Labs, 1979. The last widely distributed research Unix with source; common ancestor of BSD and AT&T's commercial line. Introduced the Bourne shell. | The syscall baseline, the command set, and the actual `sh` |
| **System III / System V** | AT&T's commercial Unix line, 1982 and 1983 onward. Reliable signals, richer file and process APIs, IPC. | Signal semantics, `fcntl`, 3-argument `open`, the modern syscall surface |
| **POSIX** | IEEE 1003.1 standard API, so Unix programs port between systems. | `termios`, `waitpid`, `setpgrp`, `O_CLOEXEC` and friends |
| **UZI** | Unix Z-80 Implementation, Doug Braun, 1995: a V7-like kernel for 64 KB Z80 machines. Forks: UZI180 (Harold Bower, banked Z180), UZIX, UMZIX. | The kernel skeleton, banking and swap strategies, many utilities |
| **ELKS** | Embeddable Linux Kernel Subset — Linux for 8086/80286 with 64 KB segments. | Tiny sh-utils (`basename`, `dirname`, `yes`, `xargs`, ...) and size-saving ideas |
| **OMU** | Another small-system Unix for Z80-class machines. | Syscall argument-passing tricks for `open`/`creat` |

**In short:** V7 is the 1979 original it aims to feel like, System III/V is the later commercial API it aims to compile against, and UZI is the 8-bit kernel it was built from. On the NEO this lineage is visible from both ends — the monitor-era 8-bit machine underneath, and a shell on top that behaves like a 1980s Unix workstation.

---

## 3. Kernel capabilities

- Pre-emptive multitasking with genuine `fork`, `exec`, `waitpid`, exit status and core dumps
- Pipes, FIFOs (`mkfifo`), redirection, background jobs, process groups
- Fixed-bank residency (`CONFIG_MULTI`, `CONFIG_BANK_65C816` / `CONFIG_BANK_FIXED` model) — many processes in memory at once
- Minix-style `chmem` to tune each binary's memory allocation
- System V signals; POSIX termios; carrier handling on terminals
- Modern syscall surface: 3-arg `open`, `mkdir`, `rmdir`, `rename`, `chroot`, `fchdir`, `fchmod`, `fchown`, `fstat`, `fcntl`, `waitpid`, `nice`, `setpgrp`, `O_CLOEXEC`, `O_NDELAY`, `F_SETFL`, `F_DUPFD`
- Sane `off_t`/`lseek`, `dev_t`, `time_t`; **30-character filenames**
- UZI-derived filesystem with mount/umount/remount, up to 32 MB per filesystem, 4 mount slots (`NMOUNTS = 4`), 48 in-core inodes (`ITABSIZE = 48`), 64 open file slots (`OFTSIZE = 64`), and 48 block cache buffers (`NBUFS = 48`, 24 KiB in Bank `$00` `KernelLowRam`)
- Address validation on every user/kernel copy
- Multi-user: users, groups, setuid, `init` runlevels, cron, process accounting
- Debug hooks a monitor author appreciates: `CONFIG_MONITOR` (Ctrl-A drops to the monitor), `CONFIG_IDUMP` (Ctrl-Z dumps the inode table)
- Self-hosting: native compiler, assembler, linker, archiver and make

---

## 4. Shell, scripting and automation

- **`sh` — the real V7 Bourne shell**, installed as `/bin/sh` with `/etc/profile` support: variables, quoting, globbing, `for`/`while`/`case`, functions, traps, here-documents, command substitution
- **`fsh` — Fuzix `sh` with interactive line editing**, installed as `/bin/fsh` (linked against `libreadline.a`)
- `ssh` — UZI's *Simple Shell* (not Secure Shell), tiny enough for rescue boots
- `cron` + `atrun`/`at` for scheduled and one-shot jobs
- `init` + `telinit` runlevels; `su`, `newgrp`, `passwd`, `makekey`, `crypt`
- `xargs`, `find`, `expr`, `m4`, `test`, `getopt`, `sleep`, `time`, `nice` for shell-level programming
- `uue`/`uud` and `rx`/`sx` (XMODEM) to move binaries over the DUART link

---

## 5. Command inventory

72 core V7, `util`, editor, and admin binaries (+ 3 hard links: `mv`, `ln`, `[`, including `/bin/fpu`) are already compiled with Calypsi 65816 in 24-bit large model, installed into `/bin` on `build/fuzix_sd.img`, and runtime-verified (see `Fuzix-userland.md` for the exact pre-installed list). Additional commands from the upstream inventory below—including multi-bank binaries exceeding 56 KiB—can be added directly to `fuzix/tools/build_userland.py`.

### Core file and text
`ls` `cat` `cp` `mv` `ln` `rm` `rmdir` `mkdir` `touch` `chmod` `chown` `chgrp` `dd` `tar` `cpio` `cmp` `diff` `diff3` `diffh` `comm` `grep` `fgrep` `sed` `cut` `tr` `sort` `uniq` `head` `tail` `wc` `tee` `rev` `join` `tsort` `ptx` `look` `split` `pr` `col` `colrm` `column` `expand` `deroff` `od`/`hd` `cksum` `sum` `xargs` `find` `expr` `m4` `basename` `dirname` `which` `seq` `yes` `echo` `env` `printenv` `true` `false` `test` `sleep` `time` `nice` `getopt` `mktemp` `tree`

### System and administration
`ps` `kill` `killall` `free` `uptime` `uname` `cpuinfo` `bogomips` `pagesize` `chmem` `size` `df` `du` `sync` `mount` `umount` `remount` `prtroot` `substroot` `swapon` `reboot`/`halt`/`shutdown` `init` `telinit` `su` `newgrp` `passwd` `id` `groups` `who`/`users` `whoami` `logname` `write` `wall` `mesg` `cron` `atrun`/`at` `accton`/`ac` `date` `setdate` `cal` `calendar` `almanac` `leave` `units` `factor` `dc` `banner`

### Disk, hardware and low-level
`mkfs` `fsck` `fsck-fuzix` `fdisk` `gptparse` `labelfs` `blkdiscard` `setboot` `nvtool` `dosread`/`dosdir`/`doswrite`/`dosdel` `fpu` (NEO Math ROM / Teensy FPU control, pre-installed) `stty` `kbdrate` `termcap` `tget` `tchelp` `mode` `gpiotool` `jstest` `gfxtest` `mouse` `peek`/`poke` `rx`/`sx` `cu` `flashrom` `decomp16`

**NEO relevance:** `peek`/`poke` are the shell-level equivalent of your monitor's memory commands; `nvtool` and `setdate` drive the RTC; `gpiotool` exercises CPLD/CPU pins; `cu` provides a serial console on whatever tty you can spare; `dosread`/`doswrite` read and write FAT volumes, which is the natural bridge to SD-DOS media; `flashrom` is the on-target path to rewriting a flash slot.

### Editors, pagers and documentation
`nano` (AIM-65 NEO native C screen editor with dynamic `ESC[6n]`/`TIOCGWINSZ` terminal sizing, live `Ctrl-L` resize, horizontal scrolling, 512 KiB `MB81` multi-bank buffer across 8 extra RAM banks, and Monitor/SD-DOS keybinding parity; pre-installed on NEO) · `ed` (V7 and MWC versions; pre-installed on NEO) · `levee` (vi clone) · `vile` / `vi` · `ue` (micro-Emacs style) · `fleamacs` · `less` `more` (pre-installed on NEO) `pg` `fview` · `man`, `marksman`, `apropos`, and `whatis` (pre-installed with `/usr/man` Sections 1, 2, 4, 7, 8, `/usr/man/whatis`, and 40-column pre-rendered `cat` pages)

A full-screen editor over the DUART is a different experience from the AIM-65 line editor: `termcap`/`tget` adapt to your LCD or terminal emulator, and `chmem` lets you give the editor a bigger buffer allocation than the default.

---

## 6. Software development on the NEO itself

- **`python` (`/bin/python`) — MicroPython v1.29.0 shipped out of the box** as a 10-bank FUZIX executable (256 KiB GC heap, Bank `$25` IEEE-754 `math` + Teensy FPU via `neo`, POSIX `open()`/`os`/`time`, pipes, raw-`termios` REPL with `Ctrl-C`, root-gated `machine` HAL for `/dev/rtc` + VIA `Pin`/`Signal`/`SoftSPI`, and concurrent multi-process execution)
- **Native 65C816 assembler & build toolchain (`/bin/as`, `/bin/ld`, `/bin/ar`, `/bin/make`, `/bin/nm`, `/bin/osize`, `/bin/dumprelocs`) — shipped out of the box:** Full W65C816S ISA + smart `REP`/`SEP` tracking, scoped (`.name:`) & numeric (`0:`..`9:`, `0b`/`0f`) local labels, `.macro`/`.endm` macros (`\1`..`\9`, named params, `\@`), `.if`/`.ifdef`/`.ifndef`/`.else`/`.endif`, `.asciiz`, `.incbin`, `.rept`/`.endr`, `-I` include paths, `.include`/`.align`/`.bank 0..15`, `-l`/`-P`/`LDLIB` library lookup, direct `.a` inspection in `nm`/`osize`, `make` `lib.a(member.o)` archive timestamps, single-pass NEO `0x80A8`/`0x5243` and multi-bank `MB81` (`0x424D`) executable emission, full BSD POSIX `ar` (replacing upstream's read-only `util/ar.c` stub), and MWC `make` pre-wired with `/usr/lib/makemacros` and `/usr/lib/makeactions` (fixing 22 upstream `Applications/assembler` + `make` bugs along the way; see [AIM-65 NEO Assembler](Assembler/AIM-65_NEO_Assembler.md) and [Programmer's Guide](Assembler/AIM-65_NEO_Assembler_Programmers_Guide.md))
- **`cc`** — the Fuzix C compiler running natively (optional upstream package); plus `cpp`, `copt`, `lorder`, `v7yacc`
- Languages: **C, BASIC, BCPL, Forth (`fforth`), Tcl (`picol`), PILOT (`rpilot`)**, assembler, yacc
- 6809 cross tools (`as09`, `ld09`, `dasm09`) if you want the NEO to build for other retro targets
- `size`, `chmem`, `decomp16`, `od` for binary inspection

Compared with your bank-switched language ROMs, these are **disk-loaded processes under a shell**: you can pipe a Forth program's output into `grep`, run two BASIC jobs concurrently, or edit and compile without leaving the machine.

---

## 7. Networking on the AIM-65 NEO (Implemented: Host-Offloaded `/dev/sock` + NEO-MUX Channel 5)

Rather than using upstream FUZIX's `CONFIG_NET_NATIVE` / `netd-slip` (uIP) daemon—which monopolizes UART A, requires host TUN/TAP + NAT plumbing on macOS/Linux/Windows, and cannot do modern TLS/HTTPS on an 8/16-bit CPU—the AIM-65 NEO implements **Host-Offloaded User-Space Networking (Option B)** over the existing USB-UART A link:

- **Kernel (`fuzix/platform-neo/devsock.c` in Bank `$27` XIP):** Thin `/dev/sock0`–`/dev/sock3` character device (major 5, minors 0..3) multiplexing up to 4 concurrent sockets over **NEO-MUX v1 Channel 5** alongside virtual terminals `/dev/tty1`–`/dev/tty4`.
- **Host (`NetProxy` in `tools/neo_term.py`):** Terminates TCP, UDP, DNS, and TLS (`ssl`) using the host OS's native network stack with zero root/TUN/NAT configuration.
- **Userland (`libsocket.a` & Pre-Installed Apps):** BSD-style C library (`socket`, `connect`, `bind`, `listen`, `accept`, `send`, `recv`, `sendto`, `recvfrom`, `gethostbyname`, `neo_tls_connect`) with standard `<sys/socket.h>`, `<netinet/in.h>`, `<arpa/inet.h>`, and `<netdb.h>` headers, powering pre-installed `/bin/nc`, `/bin/ntpdate`, `/bin/httpget` (HTTP + HTTPS), and MicroPython's `socket` module (`import socket` in `/bin/python`).
- **Where networking tools run:**
  - **Any `tools/neo_term.py` pane (`tty1`–`tty4`):** Yes — Channel 5 is shared system-wide across all processes.
  - **Standalone `/dev/tty5` (RP2040 LCD + CH9350 keyboard):** Yes, whenever `tools/neo_term.py` is connected on UART A in NEO-MUX mode to proxy Channel 5.
  - **Plain serial terminals (`screen`, `minicom`, `picocom`):** No — raw serial terminals do not speak NEO-MUX Channel 5. Untethered standalone hardware networking (Section 8) can plug into the same `/dev/sock` boundary later without changing userland binaries.

---

## 8. Future Untethered Hardware Transports vs. Upstream `netd`

The NEO has no Ethernet port, UART channel B is committed to the I2C bridge, the EPM570 sits at 555/570 LEs, and the RP2040 is nearly pin-exhausted. FUZIX's stack is transport-agnostic, so the real question is not *can it network* but *over what, and at what cost*.

### 8.1 What TCP/IP actually buys you

Ranked by how much each changes your workflow, not by novelty:

| Use case | Mechanism | Why it matters here |
|---|---|---|
| Deploy without the SD card | `htget` from a Mac `python3 -m http.server` | faster iteration than `make fuzix` / `make os-sd` plus a card swap; fits a `make deploy-net` target |
| Hardware tests over sockets | pytest against a TCP endpoint | replaces the paced `--hw-char-delay 0.002` serial drive in `test-hw`; parallel sessions, no port contention |
| RTC time sync | `ntpdate` then `setdate` | correct timestamps on the SD directory instead of arbitrary values |
| More sessions than UARTs | `telnet` in from the Mac | several shells over one cable; the multitasking becomes visible from outside |
| Outbound logging | pipe output to a Mac listener | no screen-scraping; easier to assert against in pytest |
| Status page | `httpd` serving the process table and SD listing | board health at a glance, and a good demo |

`tinyirc`, outbound `telnet` and `dig` are period-appropriate fun, but they are not the justification.

**What you do not need TCP/IP for:** plain file transfer. `rx`/`sx` (XMODEM), `uue`/`uud` and `cu` already move files over the existing serial link with no stack, no daemon and no new hardware.

### 8.2 Physical layers, ranked by suitability

Constraints: no Ethernet port; UART B taken by the I2C bridge; EPM570 full (no room for an SPI master or chip-select decode); VIA 65C22 available for bit-banged SPI; 3.3 V CMOS-only design; SD card already on the board.

| Layer | New hardware | CPLD cost | FUZIX driver | Throughput | Verdict |
|---|---|---|---|---|---|
| W5500 direct on 65C816 SPI | ~$5 USR-ES1 / WIZ850io | none — VIA bit-bang, shares the SD lines plus one CS | existing W5500 support | best; hardware TCP offload | **recommended** |
| SLIP on UART channel A | none | none | existing `slip.c` | ~11 KB/s at 115200 | cheapest validation; loses the local console |
| Add a UART, then SLIP | SC16IS750/752 over I2C | none | existing `slip.c` | ~11 KB/s | keeps the console; tunnels serial through the I2C bridge |
| W5500 behind the RP2040 | Nano-form W5500 module | none | not used — needs a bridge | capped at UART B baud | CPU offload only, not throughput |
| ESP8266/ESP32 SLIP modem | ESP module | none | `slip.c` | WiFi, serial-capped | only if you specifically want wireless |
| Teensy 4.1 MAC + PHY | PJRC Ethernet kit | none | not used | decent | contends with the FPU role |

Key points:

- **The W5500 is the standout.** The chip owns TCP, UDP, ARP, checksums and retransmission, so the 65C816 only moves payload bytes. It is 3.3 V, SPI, 8 sockets, 32 KB of buffers. Bit-bang SPI from the VIA and share the SD card's clock/data lines plus one extra chip select, and it needs zero CPLD logic.
- **SPI is a bus.** If the W5500 shares a bus with another SPI device it needs only one dedicated chip select; SCK/MOSI/MISO are shared. The one real risk is a co-tenant that does not tri-state MISO.
- **SLIP is the zero-hardware path**, but at 115200 it tops out around 11 KB/s before escaping and uIP overhead, and it needs a serial line you currently use for the console or the I2C bridge.
- **Putting the W5500 on the RP2040** gives the RP2040 Ethernet, not the 65C816 — traffic then crosses I2C and UART B, so bandwidth is capped by UART B regardless of link speed. It is a CPU-offload play, not a throughput play, and the RP2040 is already driving the display, JTAG and the I2C bridge.

### 8.3 The FUZIX network stack (netd)

FUZIX does not run TCP/IP in the kernel. The design is a thin kernel glue plus a user-space daemon:

    65C816 process
        |  BSD socket calls
        v
    kernel socket glue (syscall_net.c / network.c)
        |  packet exchange
        v
    netd — user-space uIP TCP/IP daemon
        |  device driver
        v
    slip.c | WizNet W5500 | platform NIC

What this gives you:

- **BSD socket API** — `socket`, `bind`, `connect`, `send`, `recv`, `close`, `gethostbyname`, with `resolv.conf` for DNS
- **Tools** — `ifconfig`, `ping`, `echoping`, `telnet`, `htget`, `httpd`, `dig`, `ntpdate`, `tinyirc`
- **Transports** — `slip.c` over any tty (the tty device is a command-line argument), WizNet W5500 hardware sockets, and platform NIC drivers
- **DHCP client** — landed in `netd` in December 2026

What it does not give you, and why:

- **No kernel-resident stack** — uIP runs in user space, so throughput is bounded by the 65C816 moving bytes, not by the link. Expect kilobytes per second, not megabits.
- **No TLS** — `htget` is plain HTTP; fine on a LAN, not for the open internet.
- **No zero-copy paths** — `sendfile`/`splice` are Linux facilities FUZIX does not have.
- **Small MTU** — uIP buffer sizing keeps per-packet overhead meaningful; large transfers are many small packets.
- **`select`/`poll` in progress** — `netd`, `cu`, `httpd` and the editors all want one place to wait on keyboard-or-serial-or-socket; this is upstream work worth tracking or contributing to.

### 8.4 Suggested order

1. **Validate with SLIP** on channel A, or a temporarily added UART. Zero or minimal hardware; it proves the socket API, your driver glue and a socket-based test harness.
2. **Move to a W5500** wired directly to the 65C816's SPI for real use — it frees the console, removes the serial bottleneck as far as the CPU is concerned, and uses FUZIX's existing driver.
3. **Add `make deploy-net`** and migrate `test-hw` to sockets once the link is up — those two changes pay back the fastest.

---

## 9. Storage and file handling

- **Filesystem limits:** UZI-derived v1 filesystem with **30-character filenames**, hard links, permissions, 16-bit block numbers (**up to 65,535 blocks / 32 MiB per filesystem** at 512 B/block), **4 concurrent mounts** (`NMOUNTS = 4`), and a **48-buffer (24 KiB) block cache** (`NBUFS = 48` in Bank `$00`, enabled by Bank `$27` kernel XIP)
- **Partition table & device nodes:** `fuzix/tools/mk_sdcard.py` pre-creates `/dev/hda` (whole disk, major 0 minor 0), `/dev/hda1`–`/dev/hda15` (minors 1–15, covering primary MBR slots `hda1`–`hda4` and EBR logical partitions `hda5`–`hda15`), and `/dev/dosA`–`/dev/dosB` (aliases to `hda1`/`hda2` for the FAT16 `dos*` tools). `Kernel/dev/mbr.c` parses up to `MAX_PARTITIONS = 15`, while `fuzix/platform-neo/config.h` sets `SD_DRIVE_COUNT = 1` and `MAX_BLKDEV = 1`
- **On-target & FAT interop utilities:** `mkfs` (`mkfs device isize fsize`), `fsck`, `fsck-fuzix`, `mount`, `umount`, `sync`, `df`, `du`, `dd`, and full FAT16 read/write/list/delete access via `dosdir`, `dosread`, `doswrite`, and `dosdel` (drive letters `A` -> `/dev/dosA` = `hda1`, `B` -> `/dev/dosB` = `hda2`)
- **Build-time card population & host inspection:** `make fuzix` invokes `fuzix/tools/mk_sdcard.py` (default `--blocks 65535`, ~32 MiB `hda1` at LBA 2048) to write `/init`, `/bin` (92 binaries + 3 hard links), `/dev`, `/etc`, `/tmp`, `/usr/include` (`math.h`, `neo_math.h`, `math_syms.inc`), `/usr/lib` (`makemacros`, `makeactions`, `python`), and `/usr/man` (`161` manual pages + `whatis` index) into `build/fuzix_sd.img`; `make dual-sd` (`tools/build_dual_sd.py`) builds a 64 MiB dual-boot MBR image with Partition 1 = FAT16 (SD-DOS / macOS Finder) and Partition 2 = 32 MiB FUZIX (`/dev/hda2`). On the host, `tools/SD-Card_explorer.py` opens images read-only and decodes FAT16, all 4 primary FUZIX partitions (`hda1`–`hda4`), and chained EBR logical partitions (`hda5`+)

### Partition limits and card layouts (why each limit exists)

Three independent limits govern how much storage you can put on one SD card:

1. **Single-filesystem ceiling — 65,535 blocks (~32 MiB):** FUZIX `blk512` stores `s_fsize` and `blkno_t` as 16-bit unsigned integers (`uint16_t`) with `NULLBLK = 0xFFFF`, so valid block indices are `0..65534` (`65,535 × 512 B = 32,767.5 KiB`).
2. **MBR primary slots — 4 (`hda1`–`hda4`):** Standard MBR partition tables hold 4 primary entries. On a dual-boot card, `hda1` (FAT16) leaves 3 primary slots (`hda2`–`hda4`) for FUZIX; a FUZIX-only card can use all 4 (`hda1`–`hda4`).
3. **Total partitions vs. concurrent mounts — 15 (`MAX_PARTITIONS`) vs. 4 (`NMOUNTS`):** Placing an extended container (`0x05`/`0x0F`) in MBR slot 4 unlocks logical partitions `hda5`–`hda15` via chained Extended Boot Records (EBRs). Up to **4 FUZIX filesystems** can be mounted simultaneously (`NMOUNTS = 4`); additional partitions are swapped in and out with `umount`/`mount`. Because FAT16 is accessed with `dosdir`/`dosread` rather than `mount`, a FAT16 partition does **not** consume any of the 4 mount slots.

| Card layout | Partition slots | Max FUZIX partitions | Max FUZIX capacity | Max mounted at once |
|---|---|---|---|---|
| **Dual-boot (primary only)** | `hda1` FAT16 + `hda2`–`hda4` FUZIX | 3 | 96 MiB | 3 |
| **FUZIX-only (primary only)** | `hda1`–`hda4` FUZIX | 4 | 128 MiB | 4 |
| **Dual-boot + Extended (EBR)** | `hda1` FAT16 + `hda2`–`hda3` FUZIX + `hda4` Ext (`hda5`–`hda15`) | 13 | 416 MiB | 4 (swap via `mount`/`umount`) |
| **FUZIX-only + Extended (EBR)** | `hda1`–`hda3` FUZIX + `hda4` Ext (`hda5`–`hda15`) | 14 | 448 MiB | 4 (swap via `mount`/`umount`) |

### 9.1 Default 32 MiB `hda1` sizing and custom partition sizes

Because FUZIX `blk512` stores `s_fsize` and `blkno_t` as 16-bit unsigned integers (`uint16_t`, with `NULLBLK = 0xFFFF`), **65,535 blocks (`32,767.5 KiB` ≈ 32 MiB)** is the hard single-filesystem ceiling (valid block indices `0..65534`; `65536` overflows 16 bits):

1. `make fuzix` and `fuzix/tools/mk_sdcard.py` now default to **`--blocks 65535`** (~32 MiB, leaving ~29.6 MiB / ~60,580 blocks free after staging userland and man pages). Override `--blocks` if you want a smaller image:
   ```sh
   .venv/bin/python3 fuzix/tools/mk_sdcard.py                  # default: 65535 blocks (~32 MiB)
   .venv/bin/python3 fuzix/tools/mk_sdcard.py --blocks 16384   # custom: 8 MiB rootfs
   ```
2. Boot or flash `build/fuzix_sd.img` (`./run_sim.sh --sd-image build/fuzix_sd.img`) and verify free space and metadata integrity on target:
   ```sh
   df
   echo n | fsck -a /dev/hda1
   ```
3. For dual-boot cards (`make dual-sd`), Partition 1 stays FAT16 (`0x06`) for SD-DOS/macOS Finder while Partition 2 (`0x7F`, mounted as `/dev/hda2`) inherits the 65,535-block (~32 MiB) FUZIX image, giving a 64 MiB dual-boot image (`build/dual_sd.img`).

### 9.2 Adding, formatting, and mounting primary partitions (`hda2`–`hda4`) or additional disks

To grow total FUZIX storage past 32 MiB on a single SD card, add primary MBR partitions (`hda2`–`hda4`, up to 32 MiB each, up to 128 MiB across 4 primary slots, within the `NMOUNTS = 4` concurrent mount limit):

1. **Allocate MBR partition entries** (`0x7F` for FUZIX, `0x06` for FAT16) after the end of `hda1` (aligned to 2,048-sector boundaries) using host `fdisk`/`sfdisk` or a Python MBR packer.
2. **Format, verify, mount, and unmount on FUZIX** (note `mkfs` takes `isize` inode blocks *before* `fsize` total 512-byte blocks — e.g. `1024` inode blocks = 8,174 inodes on a `65535`-block / 32 MiB partition):
   ```sh
   mkfs /dev/hda2 1024 65535
   fsck -a /dev/hda2
   mkdir /mnt
   mount /dev/hda2 /mnt
   df

   # Flush dirty buffers and unmount cleanly before swapping volumes or powering off
   cd /
   sync
   umount /dev/hda2          # or: umount /mnt
   ```
3. **Auto-mount or inspect:** Add `/dev/hda2 /mnt fuzix rw 0 0` to `/etc/fstab` for persistent mounts, see Section 9.4 for accessing FAT16 partitions with `dosdir`/`dosread`, or inspect all primary partitions read-only on the host with `.venv/bin/python3 tools/SD-Card_explorer.py <image>`.
4. **Additional physical disks (`hdb`):** Because `SD_DRIVE_COUNT = 1` and `MAX_BLKDEV = 1` in `fuzix/platform-neo/config.h` (and the CPLD exposes one hardware SPI SD chip-select), adding a second physical drive is not a runtime `mount` step alone—it requires a second chip-select path (e.g. VIA bit-banged SPI CS), raising `SD_DRIVE_COUNT`/`MAX_BLKDEV`, creating `/dev/hdb*` nodes (`mknod`), and rebuilding the Bank `$27` kernel.

### 9.3 Creating and using logical partitions (`hda5`–`hda15`) via Extended Boot Records (EBR)

If you need more than 4 partitions on a single SD card (for example, FAT16 SD-DOS + FUZIX root + several 32 MiB data/project volumes), `Kernel/dev/mbr.c` supports **one MBR extended partition** (`0x05` or `0x0F`, typically in MBR slot 4) containing a linked chain of **logical partitions numbered `hda5` through `hda15`** (`MAX_PARTITIONS = 15`, up to 32 MiB each):

* **Boot numbering:** When `mbr.c` enters the extended partition chain, logical partition numbering always starts at **`hda5`** (even if primary slots `hda2`–`hda3` are unused) and prints each discovered partition (`hda1 hda2 ... hda5 hda6`) during kernel boot.
* **Concurrent mount limit:** Up to 4 filesystems can be mounted at the same time (`NMOUNTS = 4` — e.g. `/` plus 3 extra volumes); additional logical partitions remain available to `mount`/`umount` on demand.

#### Step 1: Create the extended + logical partitions on the host

Extend the SD image file (or partition a physical SD card) so there is room after the existing partitions, then add an extended container (`type 0x05`) in MBR slot 4 plus one or more logical partitions (`type 0x7F`, each `<= 65535` sectors).

On Linux (or Docker) with `sfdisk` appending to an existing image (example: `hda1` FAT16 + `hda2` FUZIX root ending at LBA 131070, adding an extended container at LBA 133120 with two 32 MiB logical partitions `hda5` and `hda6`):

```sh
# Grow dual_sd.img from 64 MiB to 132 MiB (enough for two extra 32 MiB logical volumes)
truncate -s 132M build/dual_sd.img

# Inspect existing primary table, then append MBR slot 4 (extended) + logical hda5 & hda6
sfdisk --append build/dual_sd.img <<'EOF'
133120,135168,5
135168,65535,7f
202752,65535,7f
EOF
```

On macOS (where `sfdisk` is not installed by default), you can write the MBR slot 4 extended entry and EBR chain directly with Python: each EBR sector ends with `0x55AA`, its first 16-byte entry (`+0x1BE`) gives the logical partition's **offset relative to that EBR sector** (e.g. `2048` sectors) and size (`<= 65535`), and its second entry (`+0x1CE`, type `0x05`) gives the next EBR's **offset relative to the start of the extended container** (`0` on the last EBR).

#### Step 2: Format, mount, and swap `/dev/hda5`–`/dev/hda15` in FUZIX

`mk_sdcard.py` pre-creates `/dev/hda` and `/dev/hda1`–`/dev/hda15` (block major `0`, minors `0..15`), so logical partitions discovered by `mbr.c` at boot are ready to format and mount immediately:

```sh
# Verify logical partition device nodes exist
ls -l /dev/hda5 /dev/hda6

# Format (isize=1024 inode blocks, fsize=65535 total blocks = ~32 MiB), check, and mount
mkfs /dev/hda5 1024 65535
fsck -a /dev/hda5
mkdir /data
mount /dev/hda5 /data
df

# Swap to another logical partition without exceeding NMOUNTS = 4
cd /
sync
umount /dev/hda5
mount /dev/hda6 /data
```

To inspect primary (`hda1`–`hda4`) and logical (`hda5`+) partitions together on the host without booting FUZIX, open the image in `tools/SD-Card_explorer.py`:

```sh
.venv/bin/python3 tools/SD-Card_explorer.py build/dual_sd.img
```

### 9.4 Accessing FAT16 partitions from FUZIX (`dosdir` / `dosread` / `doswrite` / `dosdel`)

FUZIX does not mount FAT16 into the VFS tree with `mount`; instead, FAT16 volumes (such as Partition 1 `/dev/hda1` on `build/dual_sd.img`, shared with SD-DOS and macOS Finder) are accessed via the pre-installed `dos*` utilities using drive letters mapped to `/dev/dosA` (`hda1`) and `/dev/dosB` (`hda2`). Because FAT16 volumes are never mounted by the kernel, **they do not consume any of the 4 `NMOUNTS` slots**:

```sh
# List the root directory and a subdirectory on Drive A (/dev/dosA -> /dev/hda1)
dosdir A
dosdir A EXAMPLES

# Copy a file from FAT16 into FUZIX
dosread A EXAMPLES/GAUSS.FOR > /tmp/gauss.for

# Write a FUZIX file to FAT16 and delete it again
echo hello > /tmp/hello.txt
doswrite A HELLO.TXT /tmp/hello.txt
dosread A HELLO.TXT
dosdel A HELLO.TXT
```

* **Drive letter mapping:** `mk_sdcard.py` creates `/dev/dosA` (major 0, minor 1 = `hda1`, the default dual-boot FAT16 partition) and `/dev/dosB` (major 0, minor 2 = `hda2`). All four tools (`dosdir`, `dosread`, `doswrite`, `dosdel`) are hard-linked to `/bin/dosread` and pre-installed on `build/fuzix_sd.img`.

---

## 10. Floating point on the NEO

Upstream builds 6502/65C816 with cc65, which has **no float and no 64-bit long long**. On the AIM-65 NEO, this gap is now **closed end-to-end** by integrating the 16 KiB Flash-resident **Shared Math ROM (`Math_ROM.raw`, Bank `$25`)** directly into FUZIX:

1. **Preemption-safe Bank `$25` kernel integration (implemented):** `KernelBank0Const` starts at `$00:1060` (`$00:1060..$00:1FFF`) so `$00:1000..$00:105F` is reserved exclusively for `Math_ROM.raw` (`D = $1000`). `tricks.s` context-switches the 95-byte per-process Math Direct Page (`$00:1000..$00:105E` <-> `u_page:$F000..$F05E`) across 100 Hz VIA preemption, `main.c` defers signal delivery while `PBR == $25`, and `Math_ROM.raw` protects Teensy 4.1 HW FPU MMIO (`$00:A840..$00:A87F`) with `SEI`/`PLP`. On boot, FUZIX defaults to SW mode (`$00:105F = 0`) and prints `Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: present|absent)`.
2. **Calypsi `libm.a`, `<math.h>`, `<neo_math.h>`, and `_Float32*` operator overrides (implemented):** Linking `fuzix/build/libc/libm.a` (`build_userland.py --lm`) routes standard `<math.h>` functions (`sqrtf`, `sinf`, `cosf`, `tanf`, `expf`, `logf`, `atan2f`, `powf`, etc.) and plain C `float` `+`/`-`/`*`/`/` expressions straight to Bank `$25` (while enabling float32 `%f`/`%e`/`%g` `printf`/`scanf` I/O), shrinking binaries and delivering 3.6x–25x SW speedups or up to 299x with the Teensy 4.1 HW FPU—with zero syscall overhead.
3. **MicroPython `math` & `neo` integration plus console/C HW/SW toggling (implemented):** `/bin/python` links directly against `libm.a` / Bank `$25` `Math_ROM.raw` and exposes `neo.fpu_available()` / `neo.fpu_mode()` alongside `/bin/fpu` and `<neo_math.h>`.  `/bin/fpu` (`status`, `on`/`hw`, `off`/`sw`, `check`, `run <hw|sw> <cmd>`) and `<neo_math.h>` (`neo_fpu_available()`, `neo_fpu_enable()`, `neo_fpu_disable()`, `neo_fpu_set_mode()`, `neo_fpu_get_mode()`) switch between 65C816 SW and Teensy 4.1 HW FPU at runtime, falling back automatically to SW mode if the Teensy is not installed.
4. **Native `fcc` soft-float bridge (planned follow-up):** Once on-target `cc`/`fcc` is brought up, its float helper symbols can map directly onto Bank `$25` `JSL` stubs using the `/usr/include/math_syms.inc` symbols already installed on `build/fuzix_sd.img`.

---

## 11. What makes FUZIX special — especially here

- **Real Unix on a 6502-family CPU.** `fork`, pipes, setuid, cron and the authentic Bourne shell on hardware the world assumes is CP/M-only.
- **No MMU required.** On the 65C816 the bank registers *are* the memory manager. The NEO's flat 2 MB is directly usable as 32 banks.
- **It turns your ROM collection into a multitasking system.** BASIC, Forth and the rest stop being mutually exclusive boot personalities and become concurrent processes with pipes between them.
- **One source tree, ~20 CPU families, 130+ platforms, no per-machine forks.** Your port joins a maintained mainstream rather than becoming a private fork.
- **Its own C compiler.** `fcc` was written for CPUs GCC and SDCC handle badly, and cross-builds itself to run natively — the NEO can compile its own utilities.
- **Built from legally freed ancient Unix:** real V7 commands, Mark Williams Coherent utilities, ELKS sh-utils, UZI/UZIX/UMZIX lineage.
- **Emulation as a user process.** CP/M or a ZX81 inside a Unix process, on your own hardware.
- **TCP/IP on 8-bit**, including an HTTP *server*, IRC client, NTP and DNS lookup.
- **Enormous scale range.** The same OS boots on a $4 RP2040 Pico, an ESP8266, a ZX Spectrum +3, a CoCo, an MSX2 and a 68020 — the NEO sits at the generous end.
- **Anti-bloat as an explicit value**, with an honest published list of what it cannot do.
- **Very much alive:** daily commits, CI boot tests under emulators, and heavy 6502-family activity right now (Apple IIe, C64/REU, Atari 8-bit, Agon, Amstrad CPC).

---

## 12. FUZIX API vs Linux API

**Rule of thumb:** if a C program runs on a strict POSIX-1990 system (classic BSD, MINIX 2, SysV), it runs on FUZIX. If it *requires* Linux, it does not — you rewrite the Linux-specific parts, not the POSIX parts.

FUZIX deliberately implements the 1979–1990 Unix surface. Linux implements that same surface plus thirty years of accretion. The gap is a design choice, not a defect.

### 12.1 Identical or near-identical

| Area | Shared surface |
|---|---|
| Process | `fork`, `exec`/`execve`, `_exit`, `wait`/`waitpid`, `kill`, `getpid`/`getppid`, `getuid`/`setuid`, `setpgid`/`setsid`, `nice` |
| Files | `open` (3-arg), `read`, `write`, `close`, `lseek`, `creat`, `unlink`, `link`, `rename`, `mkdir`, `rmdir`, `chdir`, `fchdir`, `chmod`/`chown` and f-variants, `stat`/`fstat`, `fcntl`, `chroot` |
| Flags | `O_NDELAY`, `O_CLOEXEC`, `F_DUPFD`, `F_SETFL` |
| Signals | System V reliable signals: `sigaction`, `sigprocmask`, `sighold`/`sigrelse` |
| Terminal | POSIX `termios`, carrier blocking, `stty` |
| Types | sane `time_t`, `off_t`, `dev_t`, `mode_t`; 30-character filenames |
| Users | `/etc/passwd`, `/etc/group`, setuid binaries, `su`/`newgrp`/`passwd` |
| Environment | `getenv`/`setenv`/`unsetenv`, `environ` |
| IPC | `pipe`, `dup`/`dup2`, FIFOs |
| Sockets | BSD socket API via `netd`: `socket`, `bind`, `connect`, `send`, `recv` |

### 12.2 Linux-only facilities — what they're for, and how hard they'd be to add

Effort: **S** = days, **M** = weeks, **L** = months/architectural, **XL** = effectively out of scope. "→ poll" means it mostly waits on `select`/`poll`, which is already moving upstream.

| Facility | What it's for | What makes it hard in FUZIX | Effort |
|---|---|---|---|
| **Symbolic links** | Pathname aliases; scripts and package layouts depend on them | Already a listed TODO; needs a new inode type, `readlink`, and cycle-detection threaded through every `namei` lookup. Plumbing, not research | M |
| **`ulimit`** | Per-process resource caps (max file size, open fds, processes) | Fields mostly exist conceptually in the uarea; need `getrlimit`/`setrlimit` and enforcement points. Half-stubbed already | S |
| **Minimal `/proc`** | Machine-readable process/system state (`/proc/uptime`, `meminfo`, `<pid>/status`) | Needs a synthetic filesystem type; FUZIX VFS assumes disk-backed inodes. But a *few* files is quite doable | M |
| **Full `/proc`** | Per-process `maps`, `exe`, `fd`, `cmdline` | Cross-bank memory inspection + VFS plumbing; much bigger than the minimal version | L |
| **`/sys`** | Device/kernel object tree | Same synthetic-fs mechanism as `/proc`, little real value on FUZIX | M |
| **`timerfd`** | A file descriptor that becomes readable when a timer fires | Small kernel object + waitqueue, **→ poll** to be useful | M |
| **`eventfd`** | A counter fd for event signalling between processes/threads | Tiny object + waitqueue, **→ poll** | S–M |
| **`signalfd`** | Deliver signals as readable fd records instead of handlers | Reroutes signal delivery; interacts with the existing System V signal path, **→ poll** | M |
| **`epoll`** | Scalable readiness notification (interest list + ready list) | Mostly a data structure **on top of** a working `poll`; useless without it | M |
| **`select`/`poll`** | Wait on multiple fds at once | In progress upstream; per-device wait queues mostly exist | M |
| **`sendfile`** | Kernel-side file→socket copy, no userland round trip | Simple in principle, but FUZIX TCP/IP is user-space (`netd`), so the classic zero-copy win is partly lost; still saves one copy | S–M |
| **`splice`/`tee`** | Move data between pipe/fd without copying to userspace | Needs pipe-to-pipe plumbing; pipes exist, glue is the work | M |
| **`io_uring`** | Async submission/completion rings | Needs deep kernel async infrastructure, rings, and completions | XL |
| **`inotify`** | Watch filesystem objects for changes | Must hook every mutation point (create/unlink/rename/write) + event queue, **→ poll** | M–L |
| **`fanotify`** | Like inotify but with permission/decision events | All of inotify plus interception semantics | L |
| **`ptrace`** | Debugger attach: stop process, peek/poke its memory, single-step | Listed TODO; process-stop + register save is moderate, but cross-bank peek/poke and single-step are the hard bits — your CPLD single-step would genuinely help here | M–L |
| **`mmap`, `mprotect`, `msync`** | Map files/memory into the address space with page granularity | **Architecture-blocked:** no page-granularity MMU; memory is 64 KB banks. Can fake anonymous mmap by handing out a bank, but not real mmap | L / blocked |
| **`clone`, pthreads** | Lightweight threads sharing an address space | **Architecture-blocked:** fork is copy/bank-switch; the kernel has no notion of shared-map threads | L / blocked |
| **Namespaces** | Isolated mount/PID/net views | Needs VFS and process-table virtualization | XL |
| **cgroups** | Hierarchical resource accounting | Needs accounting hooks everywhere | L |
| **capabilities** | Fine-grained privilege bits instead of root | Requires reworking the whole permission model (currently uid/gid only) | L |
| **seccomp** | Syscall filtering sandbox | Needs a filter engine on every syscall + security review | L–XL |
| **Kernel TCP/IP** | TCP/IP inside the kernel | Very large for an 8-bit kernel; user-space uIP is a deliberate design choice | XL |
| **Extended attributes** | Name/value metadata on files | Needs a filesystem format change (inodes have no spare room) | M |
| **ACLs** | Per-user/group permission lists | Requires reworking `chmod`/permission checks | M–L |

The honest grouping:

- **Tractable now:** `ulimit`, symlinks, a minimal `/proc`, `eventfd`, `sendfile` — plumbing, not research; `ulimit` is already half-stubbed.
- **Blocked only on `select`/`poll`:** `timerfd`, `eventfd`, `signalfd`, `epoll`, `inotify` — small-to-medium once poll lands upstream.
- **Architecture-blocked:** `mmap` and `clone`/pthreads fight the 64 KB bank model itself.
- **Deliberately out of scope:** kernel TCP/IP, namespaces, seccomp — wrong trade for an 8-bit Unix.

### 12.3 Practical consequences on the NEO

- **Portable C89/C99 plus POSIX.1-1990** builds with a matching crt0 and libc. This is the sweet spot for Calypsi-generated code.
- **Event loops using `select`** — track the upstream work; until it lands, poll with `O_NDELAY`.
- **`/proc` parsers** — rewrite against `ps`/`free`/`uptime` or `/dev/proc` ioctls.
- **Threaded designs** — refactor into forked processes plus pipes. With 2 MB RAM (`MAX_MAPS = 31`, 1,984 KiB user RAM) this is idiomatic, not a compromise.
- **`mmap`-heavy designs** — `open`/`read` into buffers.
- **Socket code** — works, but throughput is bounded by user-space uIP and there are no zero-copy paths.

### 12.4 What would be most valuable to add

Ranked by value **to the NEO specifically**, not by generality.

| # | Addition | Why it matters here | Effort | Lands |
|---|---|---|---|---|
| 1 | Soft-float primitives in upstream `fcc` libc from the in-house IEEE library | Turns upstream `fcc` "no FP" into "FP" (Calypsi userland already has FP locally); reuses tested work | medium | upstream |
| 2 | Finish `select`/`poll` | Unblocks `netd`, `cu`, `httpd`, editors, a live second session once a link exists | medium | upstream |
| 3 | `ptrace` plus CPLD single-step integration | Hardware NMI-per-instruction stepping under a Unix debugger — unique to NEO | large | local + upstream |
| 4 | Multi-bank (>56 KB) user executables *(implemented locally on NEO)* | Kernel/loader/relocator/`fork()`/far-syscall support for up to 16 logical 64 K banks per process is live; unblocks MicroPython, Go VM, Fortran, and `cpm` | done locally | local (+ upstream Split-I/D optional) |
| 5 | Shared text segments (V7-style) | Many resident copies of `sh`/`ls` currently allocate separate banks | medium | upstream |
| 6 | Symbolic links | Cheap quality-of-life; long-standing TODO | small | upstream |
| 7 | 64-bit `long long` / `time_t` in upstream `fcc` | Removes the cc65 type limitation upstream (Calypsi userland already supports `long long`) | medium | upstream |
| 8 | Existing language runtimes as FUZIX processes | MicroPython, Go VM and Fortran already build in this tree | medium | local |
| 9 | Bank `$25` `Math_ROM.raw` + Teensy 4.1 HW FPU *(implemented locally on NEO)* | Preemption-safe IEEE-754 float32, `<math.h>`, `libm.a`, and `/bin/fpu` with zero syscall overhead and automatic SW fallback | done locally | local |
| 10 | SD-DOS volume reader alongside `dosread` | Native interop with your own disk format, not just FAT | small | local |

**1. Floating point — the highest-leverage upstream contribution.** Upstream's notes state the 6803 port lacks FP only because nobody has written the base soft-FP routines, and the 6502/65C816 side is blocked by cc65's lack of float. Locally on the NEO, Calypsi large-model userland already gives you full FP, and the repo also has a complete, tested single-precision IEEE-754 assembler library (`fp_opt.s`, `fp_trans.s`), a Math ROM with exported symbols (`math_syms.inc` / `math_syms.h`), and a Fortran code generator emitting 32-bit numeric calls (`cg_num32.c`). Wrapping those primitives in the `fcc` FP helper ABI closes the gap for an entire upstream CPU family.

**2. `select`/`poll` — the unblocker.** `netd`, `cu`, `httpd`, the editors and any terminal multiplexer all want one place to wait for "keyboard or serial or socket". It is already in progress upstream, so this is joining a moving train rather than starting one. On the NEO it is what makes a network link a live second session rather than a polling curiosity — see section 8 for transports, since channel B is already the I2C bridge.

**3. `ptrace` plus CPLD single-step — the unique one.** No other FUZIX platform can offer hardware single-step under CPLD control with an NMI per instruction. A `ptrace` layer plus a debugger that can drop from process context into hardware stepping and back would be a genuinely novel capability: a Unix-hosted debugger on a 65C816 with instruction-accurate control. It is also the natural bridge between the Monitor heritage and the Unix side.

**What not to add:** `/proc`, `epoll`, `io_uring`, `mmap`, namespaces, cgroups, kernel threads. These are Linux answers to Linux-scale problems. At 2 MB the RAM is better spent on resident processes than on kernel plumbing, and the fixed-bank model already substitutes for `mmap`.

**Strategic split:** contribute upward the things FUZIX already wants — FP primitives, `select`/`poll`, symlinks, banked/split-I/D binaries, shared text. Keep the NEO-specific specialties — CPLD stepping, Teensy FPU, SD-DOS interop — as local platform code.

---

## 13. Honest limits

- No `ptrace`, most of `ulimit`, no symbolic links
- Multi-bank executables are capped at 16 logical banks per binary (31 physical banks system-wide), `sbrk()` heap grows only within logical bank 0 (`$1000..$EFFF`), `fork()` caches up to 1,344 static relocations and does not scan dynamically written far pointers inside extra RAM banks (`lb > 0`)
- `select`/`poll` still in progress; filesystems larger than 32 MB unsupported
- Split-I/D user programs (64 K code + 64 K data) and shared text segments not implemented
- No `awk`, no `bc` in the tree
- No FP and no `long long` on cc65-built targets (closed locally on NEO via Calypsi large-model userland; see section 10)
- Swap is unimplemented on the 65C816 port — immaterial at 2 MB, but there is no overflow safety net

---

## 14. First session quick reference

### Building and cold-booting from Flash Bank `$27`

    make fuzix                                  # kernel + Fuzix_ROM.raw + libc/libm + 73 apps (incl. /bin/python) + build/fuzix_sd.img
    make fuzix-python                           # rebuild libc/libm + /bin/python + build/fuzix_sd.img
    make flash-image                            # 512 KiB SST39VF040 image -> build/rom/aim65_neo_flash_512k.bin
    ./run_sim.sh --sd-image build/fuzix_sd.img  # cold-boot hda1 from $FFFC via Bank $27 (hold ESC to stay in Monitor)
    make dual-sd && ./run_sim.sh --sd-image build/dual_sd.img  # dual-boot: Monitor/SD-DOS default, run SD> FUZIX for hda2
    make dual-sd DUAL_ACTIVE=fuzix && ./run_sim.sh --sd-image build/dual_sd.img  # dual-boot: auto-boot FUZIX hda2
    ./run_sim.sh --web                          # browser Web Terminal Concentrator (4 concurrent NEO-MUX TTYs)

At the `login: ` prompt, sign in as `root` (UID 0, full hardware/system access) or `neo` (UID 100, unprivileged user in `/home/neo`); press `Ctrl-D` on an empty line to log out (`tty1` respawns `getty`, while on-demand `tty2`–`tty5` reclaim their 64 KiB user banks until reopened or a CH9350 key is pressed on `/dev/tty5`).

### Ready out of the box on `build/fuzix_sd.img` today

    uname -a
    free
    ps
    df
    uptime
    ls -l /bin
    fsh                              # interactive Bourne shell with line editing
    tree /etc
    tar -cf /tmp/etc.tar /etc
    tar -tf /tmp/etc.tar
    echo /etc/profile | xargs fgrep PATH
    cal 12 2026
    fpu status                       # Bank $25 Math ROM & Teensy 4.1 HW FPU status (SW default)
    fpu on && fpu status && fpu off  # toggle Teensy HW FPU (falls back to SW if absent)
    python -c 'import math, neo; print(math.sqrt(2), neo.mem_info()["heap_total"])'
    echo 'print(6 * 7)' | /bin/python
    python                           # interactive MicroPython v1.29.0 REPL (Ctrl-D to exit)
    ntpdate pool.ntp.org             # sync FUZIX clock via NEO-MUX Channel 5 (when neo_term.py active)
    httpget -o /tmp/index.html https://example.com  # HTTPS/TLS fetch to disk via host NetProxy
    python -c 'import socket; print(socket.getaddrinfo("example.com", 80))'
    echo n | fsck -a /dev/hda1       # non-destructive superblock check on live root
    man 4 neosd                      # AIM-65 NEO hardware manual page (Markdown via marksman)
    MANWIDTH=40 TERM=dumb man 2 fchmod  # 40-column raw reflow + #CHMOD(2) redirect
    apropos sd                       # keyword search across /usr/man/whatis
    whatis access                    # one-line summary lookup
    as -o hello.o hello.s && ld -o hello hello.o && ./hello  # native 65C816 assemble + link
    ar rc libfoo.a foo.o && make     # native static library archive + Makefile build
    mkfs /dev/hda2 1024 65535 && mount /dev/hda2 /mnt  # format & mount extra 32 MiB FUZIX partition

### Once optional upstream packages (`cc`, `vi`/`levee`, `dosread`, `netd`) are added

    vi hello.c
    cc -o hello hello.c
    ./hello &
    dosdir /dev/hda2
    netd &
    ifconfig eth0 192.168.1.50
    ping 192.168.1.1

---

## 15. Package sets

FUZIX ships selectable package manifests so a target takes only what it needs:

| Package | Contents |
|---|---|
| `util-mini` | minimum bootable command set |
| `util` | the full utility set |
| `V7-cmd` | V7 commands: diff, dc, cron, crypt, join, look, sort helpers |
| `MWC` | Mark Williams Coherent commands: find, expr, m4, make, units, calendar |
| `netd` | TCP/IP daemon and clients |
| `games`, `cursesgames` | adventures, interpreters, board and arcade games |
| `V7-cmd-man` | manual pages (droppable on storage-limited targets) |

With 2 MB of RAM and an SD card, the NEO has no reason to trim: take the full sets.

---

## 16. Sources

- `ReleaseNotes-0.5.md`, `README.md` — FUZIX 0.5 status, processor and platform lists
- `Kernel/cpu-65c816/README` — bank-register MMU model and application-space rules
- `Applications/util/fuzix-util.pkg`, `Applications/V7/cmd/fuzix-cmd.pkg` — exact installed command lists
- `Applications/netd`, `Applications/games`, `Applications/cursesgames`, `Applications/emulators`
- `fuzix.org` — prebuilt images and per-platform notes
- Background: The Register, *ELKS and Fuzix: Linux and Unix, writ very, very small* (Oct 2023)
