# AIM-65 NEO FUZIX: Whole-Kernel Bank $27 XIP, On-Demand TTYs, Standalone Console, and User-Space Networking

## 1. Executive Summary & Verified Bank `$27` XIP Memory Map

Phase 0 (**On-Demand `tty2`–`tty5` Spawning**), Phase 1 (**Whole-Kernel Bank `$27` XIP + Bank `$00` Table Expansion**), Phase 2 (**Standalone Local Console `/dev/tty5`**), and Phase 3 (**User-Space Networking via `/dev/sock0`–`/dev/sock3` over NEO-MUX Channel 5**) are **completed and verified**. Prior to XIP, copying executable kernel code into Bank `$00` left only **380 bytes** of combined code/BSS headroom (`$1060..$9FFF` had 234 B free; `$DD00..$FFE3` had 146 B free). Compiling the kernel with Calypsi `--code-model=compact --data-model=small` (`clib-cc-sd.a`) executes 16-bit `JSR`/`RTS` kernel code (including `neo_console.c` and `devsock.c`) directly out of **Flash Bank `$27`** (`PBR = $27`, `DBR = $00`), shrinking the boot-time Bank `$00` unpack payload to **1,900 bytes** and reclaiming Bank `$00` SRAM for a 12x larger disk buffer cache (`NBUFS = 48`), expanded filesystem tables, TTY/MUX buffers (`tbuf1..tbuf5` + `mux_st`), and 4 concurrent socket slots (`sock_tab[4]`) in `KernelHighRam` while preserving Monitor's `$00:A400..$00:A61B` layout (measured from `fuzix/build/fuzix.lst` on upstream commit `901db6b0`):

| Memory Region | Address Range | Used | Capacity | Remaining Headroom |
| :--- | :--- | ---: | ---: | ---: |
| **Bank 0 `DirectPage` (`ztiny`)** | `$00:0000..$00:00FF` | 20 B | 256 B | **236 B** |
| **Bank 0 `KernelStack`** | `$00:0200..$00:03FF` | 512 B | 512 B | **0 B** (dedicated) |
| **Bank 0 `KernelBank0Const` (Tramp/RO)** | `$00:1060..$00:1FFF` | 1,872 B | 4,000 B | **2,128 B** |
| **Bank 0 `KernelLowRam` (`zbufpool`)** | `$00:2000..$00:9FFF` | 24,960 B | 32,768 B | **7,808 B** |
| **Bank 0 Shared Monitor/KBD SRAM** | `$00:A400..$00:A61B` | 540 B | 540 B | Shared (`MONRAM` + CH9350) |
| **Bank 0 `KernelHighRam` (`data`/`zdata`)** | `$00:B000..$00:FFE3` | 13,558 B | 20,452 B | **6,894 B** |
| **Bank 0 `Vectors` (Native + Emu)** | `$00:FFE4..$00:FFFF` | 28 B | 28 B | **0 B** (dedicated) |
| **Flash Bank `$27` Boot Table + Copy** | `$27:0000..$27:0FFF` | 1,932 B | 4,096 B | **2,164 B** |
| **Flash Bank `$27` `FlashCode` (XIP)** | `$27:1000..$27:FFFF` | 54,497 B | 61,440 B | **6,943 B** |
| **Userland RAM (`bank65c816`)** | 31 x 64 KiB banks | 64 KiB / proc | 1,984 KiB | **~1.6+ MiB** |

Fixed Bank 0 reservations:

* `$00:0000..$00:00FF` — Kernel Direct Page (`ztiny` / virtual registers).
* `$00:0200..$00:03FF` — Kernel Stack (512 B).
* `$00:0400..$00:05FF` — Boot handoff area (`$04F0` boot command-line magic `0x54425A46`, `$04F4` command-line string).
* `$00:0600..$00:0FFF` — Active process User Direct Page (`$0600`) and User Stack (`$0700..$0FFF`, 2,560 B; context-switched to `bank:$F200..$FBFF`).
* `$00:1000..$00:105F` — Shared Math ROM Direct Page (`$105F = MATH_FPU_MODE`).
* `$00:A000..$00:AFFF` — Hardware I/O (`$A000` CPLD config, `$A080` CH9350L keyboard `IRQ4B`, `$A0E0..$A0E4` SD SPI, `$A800..$A80F` 65C22 VIA Timer 1 at 100 Hz, `$A84E` Teensy co-processor, `$A900`/`$A908` XR68M752 DUART A/B) plus shared Monitor/CH9350 SRAM (`$A400..$A4FF` `MONRAM` / `$A4EE` `DISP_EN`; `$A500..$A61B` 256-byte CH9350 raw ring + parser state). All FUZIX TTY rings (`tbuf1..tbuf5`) and NEO-MUX state (`mux_st`) live cleanly in `KernelHighRam` `zdata`.

### Core Architectural Principles

1. **Execute 16-bit kernel code in place from Flash Bank `$27` (`PBR = $27`, `DBR = $00`) — Implemented.** Using Calypsi `--code-model=compact --data-model=small`, kernel functions remain pure 16-bit `JSR .kbank`/`RTS` with 2-byte function pointers, while Bank `$00` retains only `bank0_tramp`, `cdata`, `switch`, hardware vectors, and mutable RAM/buffers.
2. **Use zero additional Flash — Implemented.** `Fuzix_ROM.raw` stays a single 64 KiB Bank `$27` image with a 1,900-byte packed Bank `$00` payload at `$27:0020..$27:078B` and uncompressed XIP `FlashCode` at `$27:1000..$27:E4E0` (`VMA = LMA`, 54,497 B used, 6,943 B free), compatible with the unmodified Monitor/SD-DOS `"FZ81"` loader.
3. **Scale Bank `$00` kernel buffers while keeping ~14.4 KiB of RAM free — Implemented.** Tightening `KernelBank0Const` to `$00:1060..$00:1FFF` provides a contiguous 32 KiB `KernelLowRam` (`$00:2000..$00:9FFF`) hosting `bufpool[48]` (24,960 B in `zbufpool`), alongside expanded `i_tab[48]`, `of_tab[64]`, `fs_tab[4]`, `tbuf1..tbuf5`, `mux_st`, and `sock_tab[4]` (`devsock.c`) in `KernelHighRam` (`$00:B000..$00:FFE3`), still leaving 14,702 B free across `KernelLowRam` + `KernelHighRam`.
4. **Avoid wasting 64 KiB user banks on idle terminals — Implemented.** Secondary TTY sessions (`tty2`–`tty4` over NEO-MUX and `/dev/tty5` standalone local console) spawn lazily on demand via `SIGUSR1` + `NEO_TIOC_CARRIER` and reclaim their 64 KiB banks upon logout/close.

---

## 2. Whole-Kernel Bank `$27` XIP Architecture (Implemented, Zero Extra Flash)

On the 65C816, instruction fetches use **PBR** while 16-bit data accesses (`LDA abs`, `LDA abs,X`, `LDA (dp),Y`) use **DBR**. Because Calypsi's `small` code model restricts 16-bit code relocations to Bank `$00`, the XIP kernel compiles with **`--code-model=compact --data-model=small`** (`clib-cc-sd.a`). Every C and assembly function emits 16-bit `JSR .kbank`/`RTS` in `compactcode` inside **Bank `$27`** (`PBR = $27`), while 16-bit data and `$00:A000..$00:AFFF` I/O accesses resolve through **`DBR = $00`** with **no `__far` rewrite of FUZIX C code** and unchanged `udata`/`p_tab` struct offsets.

### Clean Flash vs. Bank 0 RAM Separation

| Component | Resident Location | Why |
| :--- | :--- | :--- |
| **Kernel `compactcode`, `idata`, `data_init_table`** (49,820 B at `$27:1000..$27:D29B`) | **Flash Bank `$27` XIP** (`FlashCode`, `VMA = LMA`, not copied by Monitor) | Executes directly at `PBR = $27` with `DBR = $00` (including `neo_console.c`). `__initialize_sections` reads `data_init_table` and `idata` from Bank `$27` via 24-bit `__memcpy_far` and zeroes `zdata` + `zbufpool` in Bank `$00`. |
| **Read-only near data & jump tables** (`cdata`, `switch`, 1,828 B in `KernelBank0Const`) | **Bank `$00` RAM** (`$00:1060..$00:17BD`, copied from Bank `$27` at boot) | 65C816 has no PBR-relative data load; C string literals, CH9350 HID symbol tables, `const` scalars, and `switch` offset tables are read via `DBR = $00`. |
| **Function-pointer tables** (`syscall_dispatch`, `dev_tab`) | **Bank `$00` `data`** (initialized from Bank `$27` `idata` at boot) | `ln65816` enforces `.kbank` bank matching on function pointers; dropping `const` on `syscall_dispatch` (`patches/11-kernel-xip-syscall-dispatch.patch`) moves its initializer to Bank `$27` `idata` and copies 136 B into Bank `$00` RAM at boot. |
| **Hardware vectors & `bank0_tramp`** (`$00:FFE4..$00:FFFF` + 58 B in `crt0.s`, `__program_start` at `_b0_reset`) | **Bank `$00` RAM** (copied at boot) | 65C816 vectors force `PBR = $00`; 4-byte `jmp long:` stubs enter Bank `$27` (`_start`, `interrupt_handler`, `unix_syscall_handler`, `nmi_handler`, `plt_monitor`), while `_b0_hard_reset` sets `DBR = $00`, clears VIA IER/IFR (`$A80E`/`$A80D`), drains CH9350 `$A080` (`IRQ4B`), and re-enables the `$E000` Flash overlay before `jmp (0xFFFC)`. |
| **Self-modifying `mvn_tramp`** (`tricks.s`: `MVN dst,src; RTL` (`0x6B`)) | **Bank `$00` `KernelHighRam`** (invoked via `jsl long:mvn_tramp`) | Patches bank operands at runtime in RAM and returns across banks to `PBR = $27` via `RTL`. |
| **Expanded kernel tables, TTY/MUX rings & block cache** (`zbufpool` in `KernelLowRam`; `zdata`/`data` in `KernelHighRam`) | **Bank `$00` RAM** (zeroed / initialized at boot) | `bufpool[48]` (24,960 B at `$00:2000..$00:817F`, via `#pragma clang section bss="zbufpool"` in `patches/12-kernel-bufpool-section.patch`) + `i_tab[48]` (3,600 B), `of_tab[64]` (512 B), `fs_tab[4]` (908 B), `ptab[31]` (2,325 B), `tbuf1..tbuf5` (1,280 B), and `mux_st` (~550 B), leaving **16,936 B** free across `KernelLowRam` + `KernelHighRam`. |

### Single-Bank `$27` Split-Link Layout

`Fuzix_ROM.raw` remains a single 64 KiB image in Bank `$27` (`$27:0000..$27:FFFF`) compatible with the existing Monitor/SD-DOS `"FZ81"` loader:

| Bank `$27` Region | Address Range | Boot Behavior | Contents |
| :--- | :--- | :--- | :--- |
| **Header & Segment Table** | `$27:0000..$27:001F` (32 B) | Read by SD-DOS `FUZIX_BOOT_PART` | 16 B `"FZ81"` header (`seg_count = 2`, `entry = $11C1`, CRC16-CCITT, `total_bytes = 1914`) + two 8 B `MVN` descriptors |
| **Packed Bank `$00` Payload** | `$27:0020..$27:0799` (1,914 B) | **Copied to Bank `$00`** via `MVN` | `[0]` `$00:1060..$17BD` (1,886 B `cdata`/`bank0_tramp`/`switch`); `[1]` `$00:FFE4..$FFFF` (28 B vectors) |
| **Safety Gap** | `$27:079A..$27:0FFF` (2,150 B) | Unused (`0xFF`) | Guard band between packed Bank `$00` payload and `$27:1000` XIP base |
| **`FlashCode` XIP Image** | `$27:1000..$27:D29B` (49,820 B) | **Executed in place** (`VMA = LMA`) | `compactcode` (incl. `neo_console.c`), `idata`, `data_init_table` (`11,620 B` free at `$27:D29C..$27:FFFF` for Phase 3 networking) |

---

## 3. On-Demand TTY Spawning (`tty2`–`tty4` and `tty5`)

### Problem

Under FUZIX `bank65c816`, every active process reserves at least one 64 KiB bank. Spawning four `/bin/getty` instances (`tty1`–`tty4`) at boot consumes **256 KiB of user RAM** (4 banks) plus 4 process table slots and extra SD load time—even when only `tty1` is active. Adding a persistent `tty5` `getty` would raise idle overhead to 320 KiB.

### Implemented Architecture

1. **Always spawn `tty1` at boot (`respawn` in `/etc/inittab`).** The primary console immediately displays `login:`, preserving standalone serial boot expectations and full compatibility with all existing automated tests.
2. **Leave `tty2`–`tty4` (NEO-MUX) and `tty5` (Local RP2040 LCD + CH9350) unspawned at boot (`ondemand` in `/etc/inittab`).**
3. **Trigger spawn on first activity (`SIGUSR1` + `NEO_TIOC_CARRIER` `0x004E`):**
   * **NEO-MUX (`tty2`–`tty4`):** Opening a pane in `tools/neo_term.py` sends `MUX_OPEN` (`0x04`). `devtty.c` raises carrier on the requested channel and signals PID 1 (`/init`) via `SIGUSR1`.
   * **Local Console (`tty5`):** The first CH9350 keypress after `/init` starts sets `neo_tty5_active = 1`, sets `80x24` `winsize`, raises carrier on minor `5`, and signals PID 1 via `SIGUSR1`.
   * **Supervisor (`/init`):** `init_login.c` queries `ioctl(fd, NEO_TIOC_CARRIER, 0)` on `SIGUSR1` and spawns `getty -h /dev/ttyN` only for active `ondemand` TTYs.
4. **Reclaim on logout / close:** Closing a MUX pane (`MUX_CLOSE`) or logging out on `/dev/tty5` (where `neo_tty_close(5)` flushes the LCD, clears `neo_tty5_active = 0`, and drops carrier) causes `/init` to reap the child without respawning `getty`, immediately returning the 64 KiB physical bank to the free pool until reopened or another key is pressed.

### Expected Impact

* **192 KiB of user RAM reclaimed** at boot (idle `tty2`–`tty4`).
* **Faster FUZIX boot** (1 `getty` loaded from SD instead of 4).
* **Zero idle RAM cost** for `/dev/tty5` when operating purely over USB.

---

## 4. Candidate 1: Standalone Console (RP2040 SPI LCD + CH9350 Keyboard)

### Hardware Path

* **Output:** UART B -> I2C -> RP2040 -> SPI small LCD display.
* **Input:** USB keyboard -> CH9350 -> CPLD -> 65C816 bus.
* **Existing Reference:** Monitor ROM and SD-DOS currently drive UART B and CH9350 in parallel with UART A.

### Options Assessed

| Rank | Option | Bank 0 RAM Cost | Assessment |
| :---: | :--- | :--- | :--- |
| **1 (Selected)** | **Dedicated `/dev/tty5` + Boot-Time Tee + Flash-Resident Driver** | **~256 B** (RX ring buffer only; code & HID tables in Bank `$27` Flash) | Native FUZIX multi-TTY design. Independent LCD geometry (`stty rows/cols`, `TERM`), no interference with NEO-MUX on UART A, supports simultaneous standalone + laptop operation, and lazy-spawns `getty` on first keypress. |
| **2** | Switchable `/dev/tty1` backend | ~256 B | Prevents simultaneous local + `tty1` use; live geometry changes break full-screen editors (`vile`, `fleamacs`, `less`). |
| **3** | Monitor-style parallel mirror on `tty1` | ~128 B | Incompatible with NEO-MUX framing on UART A; slow UART B/I2C/SPI backpressure stalls fast USB output; 80x24 laptop escape sequences mangle small LCD layout. |
| **4** | Raw `/dev/lcd` + `/dev/kbd` + userland PTY bridge | ~1.5 KiB | Requires `CONFIG_PTY_DEV` and leaves the LCD blind during early kernel boot and panics. |

### Implemented Architecture for `/dev/tty5` (`fuzix/platform-neo/neo_console.c`)

1. **Flash-Resident XIP C Driver (`neo_console.c` in Bank `$27` `FlashCode`, +3,298 B XIP):**
   * Compiles automatically into Bank `$27` `FlashCode` under `--code-model=compact --data-model=small` (only ~64 B of HID symbol tables in `KernelBank0Const` `cdata`).
   * Shares the exact Monitor/SD-DOS CH9350 buffer layout at **`$00:A500..$00:A61B`** (`raw_buf[256]`, `raw_head`/`tail`, `mods`, `flags`, `prev_keys[6]`, `ascii_q[4]`, `report_buf[8]`) and caches display presence in **`$00:A4EE` (`MON_DISP_EN`)**, avoiding cross-OS corruption when transitioning between SD-DOS and FUZIX (preserving CapsLock on boot).
   * Supports both CH9350 State 2/3/4 fixed 11-byte frames (`57 AB 01 ...`) and State 0/1 variable frames (`0x88`/`0x83`) + heartbeats (`0x82`), plus VT100 arrow sequences (`ESC [ A/B/C/D`), Ctrl keys, and CapsLock/Shift.
2. **IRQ4B Storm Prevention & Clean OS Transitions:**
   * `device_init()` clears VIA IER/IFR (`$A80E`/`$A80D = $7F`) and runs `neo_console_init()` (draining `$00:A080` until `0xFF` and probing RP2040 `$42`) **before `ei()`**.
   * `plt_interrupt()` calls `neo_kbd_irq_drain()` first on every IRQ (even when `/dev/tty5` is unspawned) to deassert level-sensitive `IRQ4B` immediately.
   * `plt_reboot()` calls `neo_console_shutdown()` and `_b0_hard_reset` (`crt0.s`) sets `DBR = $00`, clears VIA IER/IFR, and drains `$00:A080` before re-enabling the Monitor Flash overlay.
3. **Atomic UART B / SC18IM704 Bus Sharing (RP2040 LCD `$42` + DS3231M RTC `$68`):**
   * `neo_console_init()` sends one bounded `'S', $84, 1, $0C, 'P'` + `'R', $0A, 'P'` probe; `I2CSTAT == $F0` enables output and prints `Console: /dev/tty5 (RP2040 80x24 LCD + CH9350 kbd)`, while `$F1` NACK disables LCD output with zero runtime overhead.
   * `neo_lcd_putc()` coalesces up to 16 bytes per `'S', $84, len, ..., 'P'` burst (fitting in the XR68M752 64-byte TX FIFO) under `di()`/`irqrestore()`, so RTC frames (`$D0`/`$D1`) and LCD frames never interleave.
4. **TTY Integration, Boot-Time Tee & Lazy 80x24 Login (`devtty.c`, `devices.c`, `mk_sdcard.py`):**
   * `NUM_DEV_TTY = 5` while `NEO_MUX_CHANS = 4` keeps UART A NEO-MUX strictly scoped to `tty1`..`tty4`; `tbuf1..tbuf5` (256 B each) and `mux_st` live in `KernelHighRam` `zdata`.
   * `kputchar()` tees early boot messages to the RP2040 LCD until `neo_tty5_active != 0`, and pre-`/init` CH9350 keystrokes feed `tty1` (`bootdev:`).
   * `/etc/inittab` configures `05:123:ondemand:getty -h /dev/tty5` (`80x24` `vt100` matching `Vt100Grid<80, 24>`); `neo_tty_close(5)` drops carrier on logout so the 64 KiB user bank returns to the free pool.

---

## 5. Candidate 2: User-Space Networking Without Onboard Ethernet

### Hardware Reality

* **AIM-65 NEO** has no onboard Ethernet port.
* **UART A (USB via NEO-MUX):** Already fast, bidirectional, COBS-framed, and connected to `tools/neo_term.py` on a host with full TCP/IP, DNS, and TLS—and identically available in the Python simulator for automated testing.
* **RP2040 Co-Processor:** Has a USB host port, but its path to the 65C816 (UART B -> I2C) is slow and shared with the LCD.
* **Teensy Co-Processor:** Fast bus to the 65C816; could host an Ethernet PHY on a future add-on PCB, making it a strong future standalone hardware transport.

### Options Assessed

| Rank | Option | Bank 0 RAM Cost (with XIP) | Assessment |
| :---: | :--- | :--- | :--- |
| **1 (Selected)** | **Option B: Thin `/dev/sock` Char Device over NEO-MUX Channel + Userland `libsocket.a` + `neo_term.py` Host Proxy** | **~0.5–1.0 KiB** (socket state & ring buffers in Bank 0; driver code in Bank `$27` Flash) | Best balance of real POSIX-style sockets (`socket`, `connect`, `bind`, `listen`, `accept`, `send`, `recv`, `gethostbyname`), host-terminated TLS/HTTPS, zero OS root/TUN setup on macOS/Linux/Windows, full `pytest` simulator support, and clean hardware abstraction for a future Teensy Ethernet PCB. |
| **2** | Option A: Raw NEO-MUX binary channel + bespoke userland RPC tools | ~0.3 KiB | Lowest complexity, but lacks a standard socket abstraction for MicroPython `socket` and ported Unix utilities. |
| **3** | Future Transport: Teensy Ethernet PCB behind the same `/dev/sock` boundary | ~0.5–1.0 KiB | Enables untethered standalone Ethernet once hardware PCB exists; reuses the exact same userland `libsocket.a` and apps. |
| **4 (Rejected)** | Option C: Upstream `CONFIG_NET_NATIVE` + `netd-slip` (uIP on 65816) | ~1.5–2.5 KiB RAM + Flash | Even with XIP freeing Bank 0, SLIP requires awkward host NAT/TUN plumbing on macOS and cannot support modern TLS/HTTPS. |

### Implemented Architecture for Option B (`/dev/sock0`–`/dev/sock3` over NEO-MUX Channel 5)

1. **Host-Offloaded Stack vs. Upstream `CONFIG_NET_NATIVE` (`netd-slip`):**
   * Rather than running upstream FUZIX's uIP `netd-slip` stack (which requires host TUN/TAP + NAT setup and cannot terminate modern TLS/HTTPS on a 65C816), networking uses **Option B** across three clean layers:
   * **Kernel (`fuzix/platform-neo/devsock.c` in Bank `$27` Flash XIP):** Exposes `/dev/sock0`–`/dev/sock3` (major 5, minors 0..3), tunneling binary socket RPCs and payload slices over **NEO-MUX Channel 5** alongside TTY Channels `1..4`. All four blocking `psleep_flags()` loops (`sock_rpc_wait`, `sock_read`, `sock_write`, `SOCK_IOC_ACCEPT`) and `Kernel/tty.c` (`patches/13-kernel-tty-sleep-race.patch`) guard condition-to-sleep transitions with `di()`/`irqrestore()` to prevent lost wakeups.
   * **Host (`NetProxy` in `tools/neo_term.py`):** Terminates TCP, UDP, DNS, and TLS (`ssl`) using the host OS's native network stack with zero root/TUN/NAT configuration.
   * **Userland (`fuzix/build/libc/libsocket.a`):** Exposes standard BSD headers (`<sys/socket.h>`, `<netinet/in.h>`, `<arpa/inet.h>`, `<netdb.h>`) and functions (`socket`, `connect`, `bind`, `listen`, `accept`, `send`, `recv`, `sendto`, `recvfrom`, `gethostbyname`, plus `neo_tls_connect`).
2. **Shipped Network Utilities & MicroPython Integration:**
   * **CLI Utilities (`/bin/nc`, `/bin/ntpdate`, `/bin/httpget`):** Built specifically against `libsocket.a` and `/dev/sock0..3` for bidirectional TCP/UDP piping, NTP RTC/system clock sync, and HTTP/HTTPS file downloads to SD card. Standard BSD headers also allow upstream FUZIX socket apps to link against `libsocket.a`.
   * **MicroPython (`Python/port-fuzix/modsocket_fuzix.c`):** Built-in `import socket` module supporting TCP, UDP, DNS (`getaddrinfo`), and host-offloaded TLS in `/bin/python`.
3. **Where Network Utilities Can Run:**
   * **Any tab/pane in `tools/neo_term.py` (`tty1`–`tty4`):** Supported—Channel 5 is shared across the FUZIX kernel, allowing concurrent socket sessions from any shell or MicroPython pane.
   * **Standalone `/dev/tty5` (RP2040 LCD + CH9350 keyboard):** Supported whenever `tools/neo_term.py` is connected on UART A in NEO-MUX mode to proxy Channel 5.
   * **Plain serial terminals (`screen`, `minicom`, `picocom`):** Not supported—raw serial emulators do not speak NEO-MUX v1 Channel 5. Untethered networking without `neo_term.py` is addressed by Phase 4 (Teensy Ethernet backend behind the same `/dev/sock` interface).

---

## 6. Phased Implementation Plan

### Phase 0: On-Demand `tty2`–`tty4` Spawning (**Completed**)
* **Files:** `fuzix/userland/init_login.c`, `fuzix/platform-neo/devtty.c`, `fuzix/tools/mk_sdcard.py` (`/etc/inittab`), `tests/test_fuzix_mux.py`.
* **Delivered:** Only `tty1` spawns `getty` at boot (`respawn`); `tty2`–`tty4` use `ondemand` in `/etc/inittab` triggered by `MUX_OPEN` -> `SIGUSR1` + `NEO_TIOC_CARRIER`, reclaiming 192 KiB (3 x 64 KiB banks) at idle.

### Phase 1: Whole-Kernel Bank `$27` XIP Split-Link & Bank `$00` Table Expansion (**Completed**)
* **Files:** `fuzix/Makefile`, `fuzix/neo_fuzix.scm`, `fuzix/platform-neo/config.h`, `fuzix/cpu-65c816-calypsi/{crt0.s,lowlevel.s,usermem.s}`, `fuzix/platform-neo/tricks.s`, `fuzix/patches/{11-kernel-xip-syscall-dispatch.patch,12-kernel-bufpool-section.patch}`, `fuzix/tools/pack_flash_kernel.py`.
* **Delivered:** Kernel compiled with `--code-model=compact --data-model=small` into `FlashCode` (`$27:1000..$27:FFFF`); `KernelBank0Const` tightened to `$00:1060..$00:1FFF`; `bufpool` expanded 12x to `NBUFS = 48` (24,960 B in `KernelLowRam` `zbufpool`, 7,808 B free) alongside `ITABSIZE = 48`, `OFTSIZE = 64`, `NMOUNTS = 4` in `KernelHighRam`.
* **Verified:** 50/50 FUZIX regression tests pass (`test_fuzix_boot.py` through `test_fuzix_mux.py`).

### Phase 2: Standalone Local Console (`/dev/tty5`) (**Completed & Verified**)
* **Files:** `fuzix/platform-neo/neo_console.c`, `fuzix/platform-neo/{devtty.h,devtty.c,devices.c,main.c,neosd.c,tricks.s,config.h}`, `fuzix/cpu-65c816-calypsi/{crt0.s,lowlevel.s}`, `fuzix/Makefile`, `fuzix/tools/mk_sdcard.py`, `tests/test_fuzix_tty5.py`.
* **Delivered:** Bank `$27` XIP CH9350 + RP2040 80x24 VT100 LCD driver (`51,214 B` XIP, `10,226 B` free; `1,882 B` Bank `$00` unpack); 1024-byte `KernelHighRam` CH9350 RX ring (`8,050 B` free) + shared `$00:A400..$00:A61B` Monitor/CH9350 state; two-level soft-masked `di()` (`neo_kern_masked` + VIA T1 mask with `I=0` 31-cycle fast-path ISR) and atomic UART B RTC/LCD arbitration; boot-time LCD tee + dual `bootdev:` input (`!init_process->p_pgrp`); `IRQ4B` probe/drain in `pagemap_init()`, `lowlevel.s`, and `_b0_hard_reset`; `/dev/tty5` `ondemand` `/etc/inittab` entry with bank reclamation on `neo_tty_close(5)`.
* **Verified:** All 5 tests in `tests/test_fuzix_tty5.py` + full FUZIX regression suite pass (including cycle-accurate 1-byte CPLD latch timing and dual `bootdev:` CH9350 input).

### Phase 3: User-Space Networking (`Option B` — `/dev/sock0`–`/dev/sock3` over NEO-MUX Channel 5) (**Completed & Verified**)
* **Files:** Bank `$27` XIP MUX-net handler + thin `/dev/sock0`–`/dev/sock3` char driver (`fuzix/platform-neo/devsock.c`, `devtty.c`), `fuzix/patches/13-kernel-tty-sleep-race.patch`, `fuzix/tools/build_libc.py` (`libsocket.a` + `<sys/socket.h>`, `<netinet/in.h>`, `<arpa/inet.h>`, `<netdb.h>`), `tools/neo_term.py` (`NetProxy` Channel 5 host socket/TLS proxy), userland utilities (`nc`, `ntpdate`, `httpget`), MicroPython `socket` binding (`Python/port-fuzix/modsocket_fuzix.c`), `fuzix/tools/mk_sdcard.py`, `tests/test_fuzix_net.py`.
* **Delivered:** Working TCP/UDP/DNS/TLS networking from FUZIX shells (`tty1`–`tty4` and tethered `tty5`) and MicroPython over USB UART A (`54,497 B` XIP, `6,943 B` free in Bank `$27`; `1,900 B` Bank `$00` unpack); NTP clock sync (`ntpdate`), HTTP/HTTPS fetch (`httpget`), TCP/UDP netcat (`nc`), and `import socket` in `/bin/python`.
* **Verified:** Automated `tests/test_fuzix_net.py` loopback mock TCP/UDP/HTTP/TLS/NTP suite + `tests/test_fuzix_mux.py` and `tests/test_fuzix_hardening.py` pass with zero regression on TTY MUX traffic.

### Phase 4: Optional Standalone Teensy Ethernet Transport (Future Hardware)
* **Deliverables:** Teensy Ethernet PCB firmware implementing the same compact socket RPC protocol + alternate `/dev/sock` transport backend, giving untethered standalone networking with zero changes to FUZIX userland binaries or MicroPython scripts.