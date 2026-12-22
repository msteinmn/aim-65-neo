# FUZIX Platform Port: AIM-65 NEO (`fuzix/platform-neo/`)

This directory implements the **AIM-65 NEO hardware platform layer** for FUZIX 0.5 on the WDC 65C816S. All C files here compile in Calypsi `--code-model=compact --data-model=small -O1` and link into the Flash Bank `$27` XIP kernel (`build/rom/Fuzix_ROM.raw`).

---

## Source Inventory

| File | Lines | Responsibility |
|---|---:|---|
| `config.h` | 58 | Kernel configuration constants (`MAX_MAPS`, `PTABSIZE`, `NBUFS`, `NMOUNTS`, `PROGLOAD`, `NUM_DEV_TTY`, RTC/SD/blkdev toggles). |
| `kernel.def` | 11 | Assembly memory-map constants (`KERNEL_DP`, `IRQ_DP`, `KSTACK_TOP`, `IRQ_SP`, `STACK_BANKOFF`, `PROGLOAD`, `PROGBASE`). |
| `device.h` | 4 | Platform device-header placeholder required by upstream kernel includes. |
| `main.c` | 801 | Platform initialization (`plt_init`, `pagemap_init`), RTC hooks, idle/shutdown, and the **`MB81` multi-bank executable loader** (`neo_exec_load_extra()`). |
| `tricks.s` | 296 | 65C816 process context switch (`switchout`/`switchin`), `fork()` bank duplication (`dofork`), and preemption-safe Bank `$25` Math ROM DP (`$00:1000–$00:105E`) save/restore. |
| `devices.c` | 65 | FUZIX device switch table (`dev_tab[]`, `sw_tab[]`) wiring `/dev/tty*`, `/dev/hd*`, `/dev/sock*`, and `/dev/null`/`/dev/zero`/`/dev/mem`. |
| `devtty.c`, `devtty.h` | 581 / 26 | 5-channel TTY driver, COBS-framed **NEO-MUX v1** protocol (`HELLO`, `PING`/`PONG`, `CREDIT`, multi-TTY demux, `SIGHUP`), timer/UART IRQ dispatch (`plt_interrupt`), and `NEO_TIOC_CARRIER` (`0x004E`). |
| `neo_console.c` | 536 | Standalone console driver for `/dev/tty5`: RP2040 80×24 VT100 I2C LCD output (`neo_lcd_putc`, `neo_lcd_flush`) and matrix/PS2 keyboard polling/IRQ drain (`neo_kbd_irq_drain`, `neo_kbd_poll_fast`). |
| `devsock.c`, `devsock.h` | 384 / 58 | Character device driver for `/dev/sock0..3` bridging TCP, host-terminated TLS, UDP, and DNS over NEO-MUX channel 5 (`MUX_NET_CHAN = 5`). |
| `neosd.c` | 152 | SPI/SD card block driver implementing FUZIX `CONFIG_SD` / `blkdev` (`hd#`). |

---

## Key Kernel Configuration (`config.h` & `kernel.def`)

| Parameter | Value | Notes |
|---|---|---|
| `MAX_MAPS` / `PTABSIZE` | `31` / `31` | 2048 KiB total SRAM → 1984 KiB available to user processes (31 × 64 KiB banks, up to 31 concurrent processes). |
| `MAPBASE` / `PROGBASE` / `PROGLOAD` / `PROGTOP` | `$0000` / `$0700` / `$1000` / `$F000` | User bank layout (`MAP_SIZE = $F000`; `$F000–$FFFF` reserved for `u_data`/kernel common). |
| `KERNEL_DP` / `IRQ_DP` | `$0000` / `$0100` | Dedicated 256-byte Direct Pages in Bank `$00` for kernel and IRQ handlers. |
| `KSTACK_TOP` / `IRQ_SP` | `$03FF` / `$05FF` | Separate 512-byte hardware stacks for kernel (`$0200–$03FF`) and IRQs (`$0400–$05FF`). |
| `STACK_BANKOFF` | `0x04` | Bank `$00` user stack + DP layout (`$0600–$25FF`: 16 × 512 B pairs). |
| `NBUFS` / `NMOUNTS` / `OFTSIZE` / `ITABSIZE` | `48` / `4` / `64` / `48` | 48 × 512 B block buffers (placed in `zbufpool` at `$00:2000–$00:9FFF`), 4 simultaneous mounts, 64 open files, 48 in-core inodes. |
| `TICKSPERSEC` / `CONFIG_RTC_INTERVAL` | `100` / `100` | 100 Hz system tick with full RTC support (`CONFIG_RTC`, `CONFIG_RTC_FULL`). |
| `NUM_DEV_TTY` / `BOOT_TTY` | `5` / `513` | 5 TTY minors (`/dev/tty1..tty4` over UART/NEO-MUX, `/dev/tty5` standalone LCD/keyboard; `513` = major 2, minor 1). |

---

## Subsystem Notes for Developers

### 1. Context Switching & Bank `$25` Math ROM Preemption (`tricks.s`)
* `tricks.s` maintains verified structure offsets matching Calypsi's small-model `struct p_tab` and `struct u_data` (`U_DATA__TOTALSIZE = 0x0200`). If you modify `struct u_data` or `struct p_tab`, re-verify the offsets documented at the top of `tricks.s`.
* Because Bank `$25` (`Math_ROM.raw`) uses fixed Bank `$00` registers `$00:1000–$00:105E`, `tricks.s` saves and restores that window per process across context switches, while `$00:105F` (`MATH_FPU_MODE`) remains the global SW/HW FPU mode flag.

### 2. Multi-Bank `MB81` Loader (`main.c`)
* Called from `Kernel/syscall_exec16.c` via `patches/09-kernel-exec16-multibank.patch` (`neo_exec_load_extra(ino, &hdr)`), working together with the linked extra-bank allocator in `patches/01-kernel-bank65c816.patch`.
* Parses the `MB81` trailer appended to multi-bank executables, reads extra code banks, zeroes extra BSS banks, maps extra data RAM banks, and applies 24-bit cross-bank relocation fixups.

### 3. `/dev/sock0..3` Network Protocol (`devsock.c`, `devsock.h`)
* Provides 4 concurrent socket slots (`NEO_SOCK_SLOTS = 4`, 256-byte RX ring per slot, `NEO_SOCK_MAX_CHUNK = 60` bytes) multiplexed over NEO-MUX channel 5 (`MUX_NET_CHAN = 5`).
* Userland `libsocket.a` drives the device via `ioctl()` commands in the `0x1300` range (`SOCK_IOC_OPEN` `0x1301`, `CONNECT` `0x1302`, `TLS_CONN` `0x1303`, `BIND` `0x1304`, `LISTEN` `0x1305`, `ACCEPT` `0x1306`, `SENDTO` `0x1307`, `RESOLVE` `0x1309`), which translate to NEO-MUX opcodes `NET_OP_*` (`0x01–0x0B`) and handle asynchronous host replies `NET_EV_*` (`0x81–0x86`).

### 4. Standalone Console & MUX Rings (`devtty.c`, `neo_console.c`)
* `devtty.c` places MUX/TTY ring buffers in Bank `$00` SRAM at `$A100–$A7FF` (inside the `$A000–$AFFF` I/O window) to preserve Bank `$00` `KernelHighRam` (`$B000–$FFE3`).
* `neo_console.c` probes hardware presence at boot (`neo_disp_present`, `neo_kbd_present`) and activates `/dev/tty5` (`neo_tty5_active`) cleanly without blocking headless/UART-only systems.
