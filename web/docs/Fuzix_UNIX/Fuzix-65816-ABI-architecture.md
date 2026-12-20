# FUZIX 0.5 on AIM-65 NEO: 65C816 Userland ABI & Memory Model Decision

## 1. Context & Root Cause

While bringing up upstream Unix V7 `ls` (`v7ls`) compiled with Calypsi 65816 (`--code-model=small --data-model=small`) against FUZIX `libc.a`, execution failed during `stat("/", &st)` and trapped into `plt_monitor`.

Instruction tracing revealed a fundamental W65C816S hardware and compiler ABI conflict:

* **65C816 hardware constraint:** The CPU hardware stack (`S`) and Direct Page (`D`) are permanently fixed in **Bank 0**, regardless of `PBR` (Program Bank) or `DBR` (Data Bank).
* **Calypsi small-model ABI:** Calypsi places C stack frames and address-taken local variables (`struct stat st;`, `char buf[64];`) on the hardware stack in Bank 0 (`$00:0700..$00:0FFF`, initially `$00:0700..$00:09FF` during early bring-up), while emitting **16-bit pointers** that dereference through `DBR`.
* **FUZIX single-bank layout:** User processes execute in a non-zero physical bank (`PBR = DBR = u_page`, e.g., Bank 3). Taking the address of a stack local (`&st` = `0x095E`) and passing it to `stat()` or `memcpy()` resolves to **`$03:095E`** (inside the program's own bank) instead of **`$00:095E`**, corrupting memory instead of reading/writing the Bank 0 stack frame.
* **Why upstream FUZIX 65816 doesn't hit this:** Upstream FUZIX targets `cc65`, which maintains a software C parameter/local stack inside the user's `DBR` bank and uses the Bank 0 hardware stack strictly for return addresses and temporaries.
* **AIM-65 NEO hardware constraint:** Bank 0 maps hardware I/O at `$00:A000..$00:AFFF`, preventing a contiguous 64 KB user process from living entirely in Bank 0.

## 2. Architectural Options

### Option 1: Split I/D (Code in Bank `N`, Data + Stack in Bank 0)

Move the FUZIX kernel out of Bank 0 (e.g., into Bank 1, leaving only interrupt vectors and tiny trampoline stubs in Bank 0). The active user process executes with `PBR = u_page` (code stays fixed in its own bank) and `DBR = 0` (initialized data, BSS, heap, and hardware stack all live in `$00:0100..$00:9FFF`, ~39 KB).

* **Context switching:** On task switch, the kernel uses `MVN` to save/restore only the active process's used data+stack slice (`0x0100..u_break` plus active stack) between Bank 0 and its backing bank. Code never moves.
* **Compiler model:** Calypsi `--code-model=small --data-model=small` works unmodified. Because `DBR == 0`, stack locals and globals/heap share the exact same 16-bit address space.
* **Multitasking & `fork()`:** 100% bank-relocatable with full native Unix `fork()`, pipes, and preemption.
* **Multi-bank future (Python, Go, Fortran):** Requires a separate loader and 24-bit ABI later.

### Option 2: 24-Bit Data & Code Pointers (`--code-model=large --data-model=large`) with Relocatable Loader

Keep the FUZIX kernel in Bank 0 as-is. User code and data remain in Bank `N` (`PBR = DBR = u_page`), and the isolated user hardware stack remains in Bank 0 (`$00:0700..$00:0FFF`, above User Direct Page `$00:0600..$00:06FF`). Compile userland and `libc.a` with Calypsi `--code-model=large --data-model=large`.

* **Pointer interoperability:** All C data pointers are 32-bit far values (`offset:16` + `bank:16`, e.g., `$00:0D5E` for Bank 0 stack locals and `$NN:xxxx` for Bank `N` globals/heap), and all functions use 24-bit `JSL`/`RTL` calls. Stack locals and heap/globals interoperate natively without moving user data into Bank 0.
* **Relocation & process creation:** Because 24-bit pointers embed the physical bank byte, `execve()` patches bank bytes once at load time using a link-diff relocation table appended to the binary, and `fork()` rewrites parent-to-child bank bytes across static relocations, BSS/heap, User DP, and the child stack.
* **Multi-bank future (Python, Go, Fortran):** Unified ABI—the same 24-bit model and relocatable loader scale directly to multi-bank applications exceeding 64 KB.

### Option 3: Calypsi Compiler Feature Request (Software C Stack in `DBR`)

Request a Calypsi 65816 compiler option to place address-taken C locals on a software stack in `DBR` (leaving hardware `S` for return addresses, matching `cc65`).

* **Pros:** Keeps kernel in Bank 0, avoids `MVN` swapping, and preserves 16-bit small-model relocatability and native `fork()`.
* **Cons:** Major compiler backend/ABI change; timeline is uncertain and should not block AIM-65 NEO FUZIX development.

## 3. Comparison Summary

| Criterion | Option 1: Split I/D (`DBR = 0`) | Option 2: 24-bit Large Model | Option 3: Calypsi Software Stack |
|---|---|---|---|
| **Kernel in Bank 0?** | No (moves to Bank 1) | Yes (unchanged) | Yes (unchanged) |
| **User data `MVN` swap?** | Yes (39 KB data + stack slice) | No (only 2.5 KB Bank 0 DP + stack) | No |
| **Native `fork()`?** | Yes (full Unix `fork()`) | Yes (reloc-aware `fork()` implemented) | Yes (full Unix `fork()`) |
| **Max single-process size** | ~64 KB code + ~39 KB data | 56 KB single-bank; arbitrary multi-bank | 64 KB (small model) |
| **Path to Python / Go / Fortran** | Separate ABI/loader later | Direct, unified ABI | Separate ABI/loader later |
| **Implementation effort** | Medium (kernel bank move + `MVN` swap) | Completed (single- & multi-bank loader + 80 syscalls + `libm.a` + 72 apps) | External dependency (compiler team) |

## 4. Decision

**Selected Architecture: Option 2 (`--code-model=large --data-model=large` with 24-bit pointers and a relocatable loader).**

AIM-65 NEO is a workstation where running multi-bank applications (>64 KB) such as MicroPython, Go, Fortran, and CP/M is a primary goal. Option 2 provides a single unified ABI that solves the Bank 0 stack vs. Bank `N` data conflict and scales directly to multi-bank executables without moving the kernel out of Bank 0.

## 5. Completed Implementation (Milestones 1–6)

Option 2 has been implemented and verified end-to-end across the kernel, Flash Bank `$27` residency and autonomous cold boot (`Fuzix_ROM.raw`), `MAX_MAPS = 31` (1,984 KiB user RAM), 24-bit signal delivery, DS3231M hardware RTC sync, multi-bank (>56 KiB) executable loading/relocation/`fork()`, `libc.a` (250 modules), `libm.a` (6 modules backed by Flash Bank `$25` `Math_ROM.raw`, including float32 `%f`/`%e`/`%g` `printf`/`scanf` overrides), `libreadline.a` (2 modules), `libtermcap.a` (2 modules), all 72 userland binaries (+ 3 hard links, including `/bin/fpu`), and the 50-test FUZIX pytest suite (`test_fuzix_boot.py`, `test_fuzix_userland.py`, `test_fuzix_flash_boot.py`, `test_fuzix_hardening.py`, `test_fuzix_milestone2.py`, `test_fuzix_milestone3.py`, `test_fuzix_math_rom.py`, `test_fuzix_login.py`, and `test_fuzix_mux.py`), plus Bank `$27` whole-kernel XIP, on-demand `tty2`–`tty5` spawning, and standalone local console `/dev/tty5`.

### 5.1 Non-Overlapping Address Map (`PROGLOAD = $1000`, `PROGTOP = $F000`, `PROGBASE = $0700`)

* **User image & heap region (`$1000..$EFFF`, 56 KiB):** User binaries load at `PROGLOAD = 0x1000` (`a_base = 0x10`, `a_size = 0xE0`, `PROGTOP = 0xF000`, `MAP_SIZE = 0xF000`) inside the process's allocated physical bank `udata.u_page`.
* **Isolated Bank 0 User Direct Page & Hardware Stack (`$00:0600..$00:0FFF`, 2,560 B):**
  * `lowlevel.s` sets `D = $0600` (`$0600..$06FF`, 256 B) and `S = $0FFF` (`$0700..$0FFF`, 2,304 B) in Bank 0 upon entering userspace.
  * Expanded from the initial 768-byte `$0700..$09FF` window after 513-byte `PATHLEN + 1` stack buffers in `execvp()` (`xargs`) and recursive `nftw()` (`tree`) overflowed 768 bytes into `$0600..$06FF`.
  * Because the user stack occupies `$0700..$0FFF` contiguously right up to `PROGLOAD = $1000`, there is no unmapped gap between `PROGBASE` and `PROGLOAD`, and every 16-bit offset uniquely identifies its bank (`< $1000` -> Bank 0, `>= $1000` -> `udata.u_page`).
* **Reserved Bank 0 Shared Math Direct Page (`$00:1000..$00:105F`, 96 B) & Bank `$27` XIP Partitioning (`fuzix/neo_fuzix.scm`):**
  * `KernelBank0Const` (`$00:1060..$00:1FFF`, 4,000 B; 1,886 B used, 2,114 B free) starts at `$00:1060` so Bank `$25` `Math_ROM.raw` keeps `D = $1000` collision-free, holding only `bank0_tramp` (vector/reset trampolines including hardened `_b0_hard_reset`), `cdata` (including CH9350 HID symbol tables), and `switch`.
  * `KernelLowRam` (`$00:2000..$00:9FFF`, 32,768 B) holds the dedicated `zbufpool` section (`bufpool[48]`, 24,960 B at `$00:2000..$00:817F`, 7,808 B free).
  * Shared Monitor/Keyboard SRAM (`$00:A400..$00:A61B`): preserved untouched by FUZIX TTY/MUX rings (`$00:A4EE` `DISP_EN`, `$00:A500..$00:A61B` shared CH9350 raw ring + parser state).
  * `KernelHighRam` (`$00:B000..$00:FFE3`, 20,452 B; 11,324 B used, 9,128 B free) holds `udata`, `fs_tab[4]`, `i_tab[48]`, `of_tab[64]`, `ptab[31]`, `sd_bounce`, `syscall_dispatch`, `dev_tab`, the 4-byte `RTL`-terminated `mvn_tramp`, plus relocated `tbuf1..tbuf5` (1,280 B) and `neo_mux_state`.
  * `FlashCode` (`$27:1000..$27:FFFF`, 61,440 B; 49,820 B used, 11,620 B free) executes kernel `compactcode` in place (`PBR = $27`, `DBR = $00`, including `neo_console.c`) and stores `idata` + `data_init_table`.
* **Per-process saved context (`bank:$F000..$FFFF` in `fuzix/platform-neo/tricks.s`):**
  * `bank:$F000..$F05E` (95 B) — saved Shared Math Direct Page (`$00:1000..$00:105E`; excludes global `$00:105F`)
  * `bank:$F100..$F1FF` (256 B) — saved Kernel Direct Page (`$00:0000..$00FF`)
  * `bank:$F200..$FBFF` (2,560 B) — saved User Direct Page (`$00:0600..$06FF`) + User Stack (`$00:0700..$0FFF`)
  * `bank:$FC00..$FDFF` (512 B) — saved `udata` (from Bank `$00` `KernelHighRam`)
  * `bank:$FE00..$FFFF` (512 B) — saved `KernelStack` (`$00:0200..$03FF`)
* **Kernel address validation (`fuzix/platform-neo/config.h`, `kernel.def`):** Setting `PROGBASE = 0x0700` allows `Kernel/usermem.c:valaddr()` to accept Bank 0 stack-allocated buffers (`struct _uzistat`, `pipe()` descriptors, `execve()` pointer arrays, and `PATHLEN` path buffers) as well as user bank buffers up to `udata.u_top` (`0xF000`).

### 5.2 Bank-Aware Kernel/User Copy (`fuzix/cpu-65c816-calypsi/usermem.s`)

* `_uget`, `_uput`, `_ugetc`, `_uputc`, `_ugetw`, `_uputw`, and `_uzero` route 16-bit user offsets `< 0x1000` to **Bank `0x00`** (user hardware stack) and offsets `>= 0x1000` to **`udata.u_page`** (user code/data/heap bank).
* The FUZIX kernel itself remains 100% 16-bit (`JSR`/`RTS`, 2-byte function pointers, 16-bit `DBR = $00` data pointers) compiled with Calypsi `--code-model=compact --data-model=small` (`clib-cc-sd.a`) so `compactcode` executes directly in place from Flash Bank `$27` (`PBR = $27`).

### 5.3 24-Bit Large-Model Syscall ABI (`fuzix/tools/gen_syscalls.py`)

* Under Calypsi `--code-model=large --data-model=large`, functions use `JSL`/`RTL` (3-byte return address on stack) and pointers are 32-bit far values (`offset:16` + `bank:16`) passed via `_Dp` slots (`_Dp+0..3`, `_Dp+4..7`, or stack).
* `gen_syscalls.py` parses `syscall_name.h` and `Library/include/syscalls.h` to emit **80** typed C wrappers (`syscalls_c.c`) that truncate 32-bit pointers via `U16(ptr)` to 16-bit offsets and invoke five `JSL`/`RTL` assembly helpers (`__sys0`..`__sys4` in `syscalls_asm.s`) which place arguments into `X`, `Y`, and the hardware stack before executing `BRK` (`0x00, 0x00`).
* **Special-cased syscalls:**
  * `sbrk(intptr_t)`: Combines the kernel's 16-bit break return value with `__get_dbr()` (`((uint32_t)__get_dbr() << 16) | r`) so `malloc()` heap blocks carry full 24-bit far pointers.
  * `execve(path, argv, envp)`: Marshals arrays of 32-bit far `char *` pointers into Bank 0 stack-resident `uint16_t av[32], ev[32]` tables before trapping into `_execve`.
  * Variadic `open`, `ioctl`, `fcntl`: Unpacks `va_arg` parameters in C before invoking `__sys3`.
  * `signal(signum, handler)`: Stores the full 24-bit handler pointer in Bank 0 `zdata` BSS (`__sig_vec[32]`, automatically relocated across `fork()` by `neo_fork_reloc()`) and registers the base-bank `code` trampoline `__sig_dispatch` with the kernel, which tail-dispatches via `RTL` to the full 24-bit address so handlers in extra `farcode` banks work cleanly on multi-bank binaries.

### 5.4 Large-Model C Runtime, `libc.a` & Calypsi Boundary Patches

* `fuzix/tools/build_libc.py` compiles **250** object modules into `libc.a` (~600 KB) and **2** modules into `libreadline.a` (~20 KB) with `--code-model=large --data-model=large` (`-D__STDC__ -D__SIZE_T_DEFINED -D__NO_INLINE_ASM`).
* **`crt0_libc.s` startup sequence:**
  1. Reads `argc` and 16-bit `argv`/`envp` from `u_isp` (`X`).
  2. Widens every 16-bit `argv` and `envp` entry into 32-bit far pointers (`offset:16, DBR:16`) in `__far_argv[]` and `environ`.
  3. Calls `jsl __stdio_init_vars` so `stdout` switches from `_IOFBF` to `_IOLBF` when attached to a TTY and registers `__stdio_close_all` via `atexit()`.
  4. Invokes `jsl main` followed by `jsl exit`.
* **`setjmp_calypsi.s`:** Saves and restores the 24-bit `RTL` return address (`PC-1` + `PBR`), caller stack pointer `S`, and callee-saved Direct Page registers `_Dp+8.._Dp+22`.
* **16-bit kernel / 24-bit userland boundary fixes (`fuzix/patches/05`–`07`):**
  * `05-libc-proc-h.patch`: Keeps kernel-internal pointers inside `struct p_tab` (`Library/include/proc.h`) at 16-bit width to match the small-model kernel layout read via `/dev/proc` by `ps` and `uptime`.
  * `06-kernel-exec16-pname.patch`: Copies `udata.u_name` directly from kernel `abuf` in `Kernel/syscall_exec16.c` so short `argv[0]` strings placed near `u_top` never fail `valaddr_r()`.
  * `07-libc-calypsi-execl-null.patch`: Disables the 8-bit `(void *)&arg0` stack shortcut in `Library/libs/execl.c` under `__CALYPSI__` (`arg0` is passed in `_Dp`, so `execl()`/`execlp()` must use `stdarg.h`) and defines `NULL` as `((void *)0)` instead of `(0)` in `stdio.h` and `stdlib.h` so variadic pointer sentinels (`execl(..., NULL)` in `fsck`) push a full 32-bit far `NULL`.

### 5.5 Two-Bank Link Diff Relocator & Load-Time Bank Patching (`fuzix/tools/build_userland.py`)

* `build_userland.py` links each large-model binary twice with `ln65816`—once at Bank 1 (`0x011010`) and once at Bank 2 (`0x021010`)—diffs the resulting images to record every embedded bank byte (`0x01` -> `0x02`), and appends `[offsets..., count, 0x5242]` to the FUZIX `0x80A8` executable.
* During `execve()`, `neo_reloc_user()` (`fuzix/platform-neo/main.c`) validates the `0x5242` trailer and patches each recorded offset in `[0x1000, 0xF000)` to `udata.u_page` before jumping to `0x1010`.

### 5.6 `fork()` Relocation, Kernel DP Isolation & Fast SD I/O (Milestone 2)

* **Large-model `fork()` bank relocation (`tricks.s`, `main.c`):** `dofork()` copies `0x0000..0xFBFF` from parent bank to child bank and calls `neo_fork_reloc()` to rewrite `parent_page` -> `child_page` across static relocation table offsets (`0x1000..0xEFFF`), BSS/heap 32-bit far pointers (`end..u_break`, `< 0xEFFC`), Bank 0 User DP (`0x0600..0x06FC`), and 32-bit far pointers / 24-bit `JSL` return addresses on the Bank 0 child stack (`user_sp + 14..0x0FFD`).
* **Kernel Direct Page & IRQ/syscall hardening (`lowlevel.s`, `tricks.s`, `main.c`):**
  * `save_kcontext()` / `restore_kcontext()` save and restore Kernel Direct Page (`$00:0000..$00FF` <-> `bank:$F100..$F1FF`) per process so sleeping processes preserve Calypsi callee-saved DP registers across context switches.
  * `interrupt_handler` (`_irq_on_kstack`) saves and restores `_Dp` (32 bytes) and `_Vfp` around `neo_irq_dispatch()`.
  * `neo_syscall_dispatch()` keeps `udata.u_insys = 1` through frame writeback and masks IRQs (`__hard_di()`) before clearing `u_insys` prior to `rti`.
* **Fast user-space SD sector I/O (`neosd.c`):** `sd_spi_rx_sector()` and `sd_spi_tx_sector()` use a 512-byte kernel bounce buffer with `SD_STREAM` + `uput()` / `uget()`.
* **Boot & kernel regression suite:** All **13** tests in `tests/test_fuzix_boot.py` pass, including `test_fuzix_v7ls_large_model` and `test_fuzix_v7sh_bourne_shell`.

### 5.7 Full 59-Binary Userland, Rootfs & Reproducible Build Pipeline (Milestone 3)

* **59 large-model utilities (+ 3 hard links):**
  * Shells & filesystem: `sh`, `fsh`, `ls`, `cat`, `cp`/`mv`/`ln`, `rm`, `mkdir`, `rmdir`, `chmod`, `touch`, `pwd`, `df`, `du`, `sync`, `dd`, `tar`, `tree`, `mount`, `umount`, `fsck`, `fsck-fuzix`
  * Text & filters: `echo`, `wc`, `grep`, `fgrep`, `sed`, `ed`, `more`, `sort`, `uniq`, `tr`, `head`, `tail`, `tee`, `cut`, `cmp`, `od`, `sum`, `cksum`, `seq`, `cal`
  * System & scripting: `test`/`[`, `true`, `false`, `sleep`, `uname`, `env`, `basename`, `dirname`, `which`, `xargs`, `ps`, `kill`, `free`, `uptime`, `stty`, `date`, `id`, `whoami`
* **4096-block bootable SD image (`fuzix/tools/mk_sdcard.py` -> `build/fuzix_sd.img`):** Populates `/init`, `/bin`, `/dev` (`tty1`, `hda1`, `null`, `zero`, `proc`), `/etc` (`motd`, `passwd`, `group`, `mtab`, and `profile` exporting `PATH=/bin:/usr/bin:.` and `CTTY=/dev/tty1`), and `/tmp`.
* **Automated upstream checkout & patching (`fuzix/Makefile`, root `Makefile`):** `make fuzix` (included in top-level `make build-all`) automatically sparse-clones upstream commit `f469e587e686d85bc3bbfb417f064305c1969189`, applies `fuzix/patches/01`–`07` via `.checked_out`/`.patched` stamps, and builds `kernel`, `libc`, `userland`, and `sd`; `make clean` removes `fuzix/upstream` and `Python/micropython` for clean-room reproducibility.
* **End-to-end runtime verification:** All 4 grouped sessions in `tests/test_fuzix_userland.py` verify file operations, multi-stage text pipelines, Bourne shell control flow/subshells/background jobs, and extended utilities (`ed`, `more`, `dd`, `tar`, `which`, `xargs`, `tree`, `date`, `cal`, `id`, `whoami`, `seq`, `sum`, `cksum`, `mount`, `umount`, `fsck`/`fsck-fuzix`).

### 5.8 Flash-Resident Kernel (Bank `$27`) & Autonomous Cold Boot (Milestone 4)

* **Bank `$27` XIP Flash packer (`fuzix/tools/pack_flash_kernel.py` -> `build/rom/Fuzix_ROM.raw`):** Splits `fuzix/build/fuzix.hex` into Bank `$00` copy segments (`$00:1060..$17BD` for `bank0_tramp`/`cdata`/`switch` and `$00:FFE4..$FFFF` for vectors — **1,914 bytes** total across 2 segments, reserving `$00:1000..$00:105F` for `Math_ROM.raw` and validating no overlap with `$A000..$AFFF` I/O) and in-place Bank `$27` XIP `FlashCode` (`$27:1000..$27:D29B`, 49,820 bytes). Writes the 16-byte `"FZ81"` header + 8-byte-per-segment `MVN` table + packed Bank `$00` payload at `$27:0000..$27:0799`, verifies `packed_end <= xip_min` (`$079A <= $1000`, 2,150 B guard gap), places XIP bytes verbatim at `$27:1000+`, and pads unused gaps to 65,536 bytes with `0xFF`. Bank `$26` stays erased (`0xFF`) for user/`FLASHRAW` use.
* **Unified 512 KiB SST39VF040 image (`tools/build_flash_image.py`, `make flash-image`):** Combines Banks `$20–$25` (Monitor, SD-DOS, Editor, Language ROMs, Math ROM) and Bank `$27` (`Fuzix_ROM.raw`) into `build/rom/aim65_neo_flash_512k.bin`.
* **Autonomous MBR detection & `MVN` unpacker (`FUZIX_AUTO_BOOT_ENTRY` in `src/AIM-65-SD-DOS.s`, invoked from `RSET` in `src/AIM-65-Monitor-RevB.s`):**
  1. Returns immediately via `RTL` to the Monitor if Flash Bank `$27` lacks `"FZ81"`, if no SD card is inserted (`SD_CARD_PRESENT == 0`), or if any key is waiting in DUART Channel A (`$00:A905` bit 0, rescue escape hatch).
  2. Initializes the SD card and reads LBA 0 into `FAT_DIR_SEC_BUF`, skipping FAT VBR superfloppies and scanning the 4 MBR partition entries for a FUZIX partition (`$7F` / `$7E`).
  3. On match, writes `"FZBT"` + `"hda<1..4>\0"` into the Bank 0 bootloader mailbox at `$00:04F0`, disables VIA interrupts, clears `MON_WP` (`CONFIG_REG_1 = $01` so `$00:E000..$00:FFFF` SRAM is writable), unpacks every segment from Bank `$27` into Bank `$00` via `MVN #0x00, #0x27`, and transfers control to FUZIX's Bank 0 entry point via `RTL`.
* **Zero-prompt root mount (`fuzix/platform-neo/devices.c`):** `device_init()` checks `$00:04F0` for `"FZBT"`, clears the magic, and sets `cmdline = (char *)0x04F4` so `get_root_dev()` mounts `/` automatically without stopping at `bootdev: `. Legacy `--fuzix-hex` side-loading leaves `$00:04F0` empty and retains the interactive `bootdev: ` prompt.
* **Simulator & regression verification (`run_sim.sh`, `tests/test_fuzix_flash_boot.py`):** `./run_sim.sh --sd-image build/fuzix_sd.img` loads `Fuzix_ROM.raw` at `$270000` and cold-boots from hardware reset (`$FFFC`); `tests/test_fuzix_flash_boot.py` verifies all four paths (no SD -> Monitor, FAT SD-DOS -> Monitor, FUZIX SD + ESC -> Monitor, FUZIX SD -> autonomous boot to `# `).

### 5.9 Multi-Bank Executables (>56 KiB), Relocation Architecture & Far-Pointer Syscalls

With the 24-bit large-model ABI in place, user processes are no longer restricted to a single 56 KiB bank (`$1000..$EFFF`). The build toolchain, kernel loader, `bank65c816.c` allocator, `fork()` path, and `libc` syscall wrappers now support multi-bank executables spanning **up to 16 logical 64 KiB banks** per process—enabling large runtimes such as MicroPython v1.29.0, the Go VM, Fortran, and upstream's `cpm` emulator to execute natively as multitasking FUZIX processes.

#### Binary Format & Link-Diff Creation (`fuzix/tools/build_userland.py`)

Both single-bank and multi-bank binaries are FUZIX `0x80A8` executables containing embedded relocation metadata generated by a **link-diff** pass over `ln65816` (requiring no linker modifications):

* **Single-bank executables (`a_hints & 0x80 == 0`):** Linked twice—at Bank 1 (`$01:1010`) and Bank 2 (`$02:1010`). Every byte that increments `0x01 -> 0x02` is recorded as a 16-bit offset, and `[uint16_t offsets..., uint16_t count, 0x5242]` (`"BR"`) is appended to the base image.
* **Multi-bank executables (`a_hints & 0x80 != 0`):** `hdr.a_hints` sets bit 7 (`0x80`) and encodes the extra bank count `neo_exec_extra = code_extra + ram_extra` in its low bits. `_write_mb_scm()` / `_link_multibank()` link the binary across contiguous logical banks `0..N-1`:
  * **Logical bank `0` (`UserImage0` + `UserBss0`):** `$1010..$EFFF` (entry point, base `code`/`data`/`bss`, and `sbrk()` heap).
  * **Logical banks `1..code_extra` (`CodeBank1..K`):** `$0000..$FFEF` (`farcode`, `cfar`, `far`, `cdata`, `switch`).
  * **Logical banks `code_extra+1..N-1` (`BssBank`):** `$0000..$FFEF` (`zfar`, zero-filled at load time; occupies no file payload).

  By linking at shifted base-bank assignments and diffing the Intel HEX output across all logical banks (`_parse_ihex_multibank()`), `build_userland.py` maps every embedded bank byte to its exact `(src_lb, dst_lb, offset)` triple and appends the following multi-bank payload immediately after the logical bank 0 image (`file offset = hdr.a_text`):

  | Offset / Order | Structure | Description |
  |---|---|---|
  | `hdr.a_text` (8 B) | `struct neo_mb_file_hdr` | `magic = 0x424D` (`"MB"`), `code_extra`, `ram_extra`, `reloc_count`, `reserved` |
  | Next `code_extra * 8` B | Segment descriptors | Per extra code bank: `uint16_t dst_off, file_len, bss_off, bss_len` |
  | Next `sum(file_len)` B | Extra code payloads | Raw initialized image bytes for logical banks `1..code_extra` |
  | Tail `reloc_count * 3` B | Packed relocation records | `byte 0 = (src_lb << 4) | dst_lb`; `bytes 1..2 = uint16_t offset` |

#### How Relocation Works & Who Performs It (`execve()`, `fork()`, `vfork()`)

All relocation is performed **inside the FUZIX kernel**—userland binaries carry no self-relocating startup code:

1. **Load-time static relocation during `execve()`** (`fuzix/patches/01-kernel-bank65c816.patch`, `09-kernel-exec16-multibank.patch`, `fuzix/platform-neo/main.c`):
   * `bank65c816.c` allocates `1 + neo_exec_extra` physical banks from the 31-bank pool (`MAX_MAPS = 31`, 1,984 KiB) and links them via `neo_bank_next[bank]`.
   * After `_execve()` reads logical bank 0 into `udata.u_page:$1000..` and zeroes base BSS, it calls `neo_exec_load_extra(ino, &hdr)`:
     * Streams each extra code bank into `phys_bank[lb]:dst_off` in 512-byte chunks via `neo_mvn_xfer()` and zeroes its BSS (`neo_zero_far()`).
     * Zeroes every extra RAM bank (`$0000..$FFFF`) in two 32 KiB halves.
     * Streams all `reloc_count` 3-byte records, patching `phys_bank[src_lb]:offset = phys_bank[dst_lb]`.
     * Caches up to **`NEO_MB_RELOC_CAP = 1,344`** relocation records (`4,032` bytes) in `u_page:$0040..$0FFF` (`NEO_MB_RELOC_OFF`), writes `struct neo_mb_info` (28 bytes: `magic = 0x424D`, `total_banks`, `code_banks`, `ram_banks`, `flags`, `reloc_cached`, `phys_bank[16]`) to `u_page:$0000`, and stores `hdr.a_text` at `u_page:$003E` (`NEO_ATEXT_OFF`).
   * For single-bank binaries, `neo_exec_load_extra()` clears `u_page:$0000` and `neo_reloc_user()` patches every offset in the `0x5242` trailer to `udata.u_page`.
2. **Process-duplication relocation during `fork()`** (`fuzix/platform-neo/tricks.s`, `main.c`):
   * `bank65c816.c` allocates a matching chain of physical banks for the child process.
   * `dofork()` (`tricks.s`) copies the parent's base bank (`$0000..$FBFF`) to the child via `do_mvn` and calls `neo_fork_reloc((child_bank << 8) | parent_bank)`.
   * `neo_fork_reloc()` builds a `bmap[parent_phys] -> child_phys` table (bit 7 tags extra code banks), updates the child's `phys_bank[]` array, copies every extra bank (`k > 0`) in two 32 KiB `neo_mvn_xfer()` passes (`$0000..$7FFF`, `$8000..$FFFF`), and replays all cached static relocations (or the single-bank `0x5242` trailer) wherever the target byte still equals the parent bank.
   * It then rewrites dynamically created 32-bit far pointers and 24-bit `JSL` return addresses across three runtime regions:
     * **Base-bank BSS & `sbrk()` heap** (`end..udata.u_break`, via `neo_scan_far_ptrs()`).
     * **Bank 0 User Direct Page** (`$00:0600..$00:06CC`).
     * **Bank 0 child hardware stack** (`user_sp + 14..$00:0FFD`), rewriting both 32-bit far pointers (`hi == parent_bank`) and 24-bit `JSL` return addresses into base or extra code banks.
3. **`vfork()` semantics:** FUZIX on 65C816 has no shared-address-space `vfork()` kernel primitive (no shared-map threads or copy-on-write). Any `vfork()` executes through standard `fork()` (`dofork()` + `neo_fork_reloc()`), and a subsequent `execve()` releases the child's bank chain and allocates fresh banks for the new program.

#### Far-Pointer Syscall Marshaling (`fuzix/tools/gen_syscalls.py`)

Because the small-model kernel's `usermem.s` routes 16-bit offsets only to Bank 0 (`< $1000`) or the process's base bank `udata.u_page` (`>= $1000`), generated large-model `libc` syscall wrappers detect pointers targeting extra banks via `__is_far_other(ptr)` (`bank != 0 && bank != __get_dbr()`):

* **Path and string arguments** (`open`, `execve`, `stat`, etc.) are bounced into Bank 0 stack buffers (`__far_path` 128 B; `__far_str_pool` 512 B for `execve` `argv`/`envp`) before trapping into `BRK`.
* **Bulk I/O buffers** (`read`, `write`, etc.) are automatically chunked through a 256-byte Bank 0 stack bounce buffer so user code can pass `cfar`/`far`/`zfar` addresses from extra banks directly to POSIX syscalls.

#### Architectural & Practical Limitations

* **Bank count ceilings:** Relocation records encode `src_lb` and `dst_lb` in 4-bit nibbles, capping a single executable at **16 logical banks** (~1 MiB). System-wide, `MAX_MAPS = 31` physical banks (1,984 KiB) are shared among all processes; with no swap or copy-on-write, `fork()`ing an `N`-bank process requires `N` free physical banks immediately.
* **`fork()` static relocation cache cap (`NEO_MB_RELOC_CAP = 1,344`):** `execve()` streams arbitrarily many relocation records from disk, but only the first 1,344 entries fit in `u_page:$0040..$0FFF` (`4,032` bytes). If `reloc_count > 1344` (`info.flags = 1`), the program runs normally after `execve()`, but `fork()` cannot re-patch static relocations past entry 1,344.
* **No dynamic pointer scan inside extra RAM banks (`lb > 0`) on `fork()`:** Static relocations are patched across all banks, and dynamic pointers are scanned in base BSS/heap, User DP, and Bank 0 stack, but dynamically written far pointers stored inside extra RAM banks (`zfar`/`far`) are not rewritten on `fork()`. Large runtimes with live pointer graphs in extra RAM banks should avoid `fork()` after populating them or `execve()` immediately in the child.
* **`sbrk()` heap is confined to logical bank 0:** `sbrk()` only extends `udata.u_break` within `$1000..$EFFF` (`PROGTOP = $F000`). Extra RAM banks (`ram_extra`) are fixed 64 KiB allocations reserved at link/load time.
* **Heuristic dynamic pointer rewriting on `fork()`:** Scanning base BSS/heap, User DP, and Bank 0 stack identifies 32-bit far pointers and 24-bit `JSL` return addresses by address range and bank-byte match; non-pointer data matching those patterns could theoretically be rewritten.
* **No shared text / copy-on-write:** Each running instance or forked child owns private copies of all its code and RAM banks.
* **Fixed 2,304-byte Bank 0 hardware stack (`$00:0700..$00:0FFF`):** Shared across all bank counts; far-pointer syscall bounce buffers (`execve` `sbuf[512]`, `read`/`write` `tmp[256]`) draw from this stack while a syscall is active.
* **Kernel compiler optimization level (`-O1`):** The small-model kernel stays on Calypsi `-O1 --no-cross-call` because Calypsi 5.19 `-O2` miscompiles 8-bit `(x & 0x80)` bit-7 tests followed by a merge store (breaking `Kernel/dev/devsd.c:sd_send_command`).


### 5.10 Shared Math ROM (Bank `$25`), `libm.a` & Dual-Mode Teensy 4.1 HW FPU

FUZIX shares the exact 16 KiB Flash-resident `Math_ROM.raw` image at Bank `$25:0000..$25:3FFF` with Monitor, SD-DOS, FOR-NEO, Go VM, and MicroPython—requiring zero recompilation or Bank `$25` relocations (`$25` and `$00` are invariant across link-diff passes and untouched by `neo_fork_reloc()`):

* **Bank 0 reservation & boot banner (`neo_fuzix.scm`, `main.c`, `devices.c`):** `KernelBank0Const` begins at `$00:1060` (`$00:1060..$00:1FFF`, 2,114 B free under Bank `$27` XIP). `pagemap_init()` zeroes `$00:1000..$00:105F` (booting in SW mode `0`), `neo_exec_load_extra()` zeroes `$00:1000..$00:105E` on `execve()`, and `device_init()` probes Bank `$25` and `$00:A84E == $54` (`'T'`) to log `Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: present|absent)`.
* **Preemption, signal & Teensy MMIO safety (`tricks.s`, `main.c`, `tools/build_math_rom.c`):** `save_kcontext()` / `restore_kcontext()` `MVN`-copy 95 bytes (`$00:1000..$00:105E` <-> `u_page:$F000..$F05E`) per process while leaving `$00:105F` (`MATH_FPU_MODE`) global. `neo_check_and_deliver_signal()` defers signal delivery whenever `frame[12] == 0x25U` (`PBR == $25`), and `tools/build_math_rom.c` emits `SEI` on the Teensy HW FPU trampoline path (restored by `PLP; RTL`) so `$00:A840..$00:A87F` MMIO transactions are atomic under 100 Hz preemption.
* **Calypsi `libm.a`, `<math.h>`, `<neo_math.h>`, and `/bin/fpu`:** `build_libc.py` archives `mathrom_api.s` (all 24 Bank `$25` slots + Bank `$25` presence guards), `float32_mathrom_fuzix.s` (`_Float32Add`/`Sub`/`Mul`/`Div` compiler overrides), `mathrom_libm.c` (derived C99 `<math.h>` functions + `double` aliases), and `fnum_neo.c` + `-DBUILD_LIBM` `vfprintf_m`/`vfscanf_m` (overriding `.pubweak` integer stdio shims in `libc.a`) into `fuzix/build/libc/libm.a`, while `mk_sdcard.py` installs `/usr/include/{math.h,neo_math.h,math_syms.inc}` and `/bin/fpu` (`status`, `on`/`hw`, `off`/`sw`, `check`, `run <hw|sw> <cmd>`). Verified end-to-end by `tests/test_fuzix_math_rom.py`.

## 6. Next Steps (Future Milestones)

### Completed Since Initial Bring-Up

* **24-bit signal delivery trampoline & `SIGINT` (`^C`) recovery:** Implemented in `main.c` (`neo_check_and_deliver_signal`, trampoline at `$00:06D0`) and verified with `longjmp()`, `SIGPIPE`, `sh` traps, and `ed` async `^C` (`tests/test_fuzix_hardening.py`).
* **31-bank RAM scaling, 16 MiB rootfs, DS3231M RTC & 71-binary userland:** Raised `MAX_MAPS` to `31` (1,984 KiB user RAM), expanded `build/fuzix_sd.img` to 32,768 blocks (16 MiB), added DS3231M RTC sync via DUART Ch B -> SC18IM704 I2C, and added `vile`, `fleamacs`, `less`, `clear`, `diff`, `mkfs`, `chmem`, `reboot`, `setdate`, `dosread`, `find`, and `expr` (`tests/test_fuzix_milestone2.py`).
* **Multi-bank (>56 KiB) loader, relocator, far-pointer syscalls & multi-bank `fork()`:** Implemented and verified end-to-end including double-indirect SD file reads (`tests/test_fuzix_milestone3.py`) and 24-bit multi-bank signal dispatch (`__sig_dispatch` + Bank 0 `zdata` `__sig_vec[32]`).
* **Shared Math ROM (Bank `$25`), `libm.a` & Teensy 4.1 HW FPU integration:** Reserved `$00:1000..$00:105F`, added 95-byte per-process Math DP context switching (`u_page:$F000..$F05E`), `PBR == $25` signal deferral, `SEI`-atomic Teensy FPU trampolines, kernel boot status banner, `libm.a` (`<math.h>`, `<neo_math.h>`, `_Float32*` overrides), `/bin/fpu`, and `/usr/include/{math.h,neo_math.h,math_syms.inc}` (`tests/test_fuzix_math_rom.py`).

* **MicroPython v1.29.0 multi-bank port (`/bin/python`) & Host-Offloaded Networking (`/dev/sock0`–`/dev/sock3`):** Shipped 10-bank `/bin/python` (256 KiB GC heap, Bank `$25` FP, root-gated `machine` HAL, `socket` module) and Bank `$27` XIP `devsock.c` + `libsocket.a` + `tools/neo_term.py` Channel 5 `NetProxy` (TCP/UDP/DNS/TLS, `nc`, `ntpdate`, `httpget`), verified by `tests/test_fuzix_micropython.py` and `tests/test_fuzix_net.py`.

### Remaining Milestones

1. **Port additional multi-bank runtimes onto FUZIX:** Package the existing AIM-65 NEO Go VM, Fortran runtime, and upstream `cpm` emulator as multi-bank FUZIX `0x80A8` binaries alongside `/bin/python`.
2. **Native `fcc` soft-float bridge & untethered Ethernet:** Map on-target `fcc` float helpers to Bank `$25` `JSL` stubs, and add an optional Teensy Ethernet backend behind `/dev/sock` for untethered networking without `neo_term.py`.
3. **Storage interop & hardware debugging:** Add an SD-DOS native volume reader alongside `dosread`, and optional `ptrace` + CPLD single-step integration.
