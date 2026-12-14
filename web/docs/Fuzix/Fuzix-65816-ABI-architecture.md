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
| **Implementation effort** | Medium (kernel bank move + `MVN` swap) | Completed (loader + 80 syscalls + 59 apps) | External dependency (compiler team) |

## 4. Decision

**Selected Architecture: Option 2 (`--code-model=large --data-model=large` with 24-bit pointers and a relocatable loader).**

AIM-65 NEO is a workstation where running multi-bank applications (>64 KB) such as MicroPython, Go, Fortran, and CP/M is a primary goal. Option 2 provides a single unified ABI that solves the Bank 0 stack vs. Bank `N` data conflict and scales directly to multi-bank executables without moving the kernel out of Bank 0.

## 5. Completed Implementation (Milestones 1–4)

Option 2 has been implemented and verified end-to-end across the kernel, Flash Bank `$27` residency and autonomous cold boot (`Fuzix_ROM.raw`), `libc.a` (248 modules), `libreadline.a` (2 modules), all 59 userland binaries (+ 3 hard links), the 13-test kernel/boot suite (`tests/test_fuzix_boot.py`), the 4-part userland runtime suite (`tests/test_fuzix_userland.py`), and the 4-path hardware-reset Flash boot suite (`tests/test_fuzix_flash_boot.py`).

### 5.1 Non-Overlapping Address Map (`PROGLOAD = $1000`, `PROGTOP = $F000`, `PROGBASE = $0700`)

* **User image & heap region (`$1000..$EFFF`, 56 KiB):** User binaries load at `PROGLOAD = 0x1000` (`a_base = 0x10`, `a_size = 0xE0`, `PROGTOP = 0xF000`, `MAP_SIZE = 0xF000`) inside the process's allocated physical bank `udata.u_page`.
* **Isolated Bank 0 User Direct Page & Hardware Stack (`$00:0600..$00:0FFF`, 2,560 B):**
  * `lowlevel.s` sets `D = $0600` (`$0600..$06FF`, 256 B) and `S = $0FFF` (`$0700..$0FFF`, 2,304 B) in Bank 0 upon entering userspace.
  * Expanded from the initial 768-byte `$0700..$09FF` window after 513-byte `PATHLEN + 1` stack buffers in `execvp()` (`xargs`) and recursive `nftw()` (`tree`) overflowed 768 bytes into `$0600..$06FF`.
  * Because the user stack occupies `$0700..$0FFF` contiguously right up to `PROGLOAD = $1000`, there is no unmapped gap between `PROGBASE` and `PROGLOAD`, and every 16-bit offset uniquely identifies its bank (`< $1000` -> Bank 0, `>= $1000` -> `udata.u_page`).
* **Per-process saved context (`bank:$F100..$FFFF` in `fuzix/platform-neo/tricks.s`):**
  * `bank:$F100..$F1FF` (256 B) — saved Kernel Direct Page (`$00:0000..$00FF`)
  * `bank:$F200..$FBFF` (2,560 B) — saved User Direct Page (`$00:0600..$06FF`) + User Stack (`$00:0700..$0FFF`)
  * `bank:$FC00..$FDFF` (512 B) — saved `udata` (`$00:D000`)
  * `bank:$FE00..$FFFF` (512 B) — saved `KernelStack` (`$00:0200..$03FF`)
* **Kernel address validation (`fuzix/platform-neo/config.h`, `kernel.def`):** Setting `PROGBASE = 0x0700` allows `Kernel/usermem.c:valaddr()` to accept Bank 0 stack-allocated buffers (`struct _uzistat`, `pipe()` descriptors, `execve()` pointer arrays, and `PATHLEN` path buffers) as well as user bank buffers up to `udata.u_top` (`0xF000`).

### 5.2 Bank-Aware Kernel/User Copy (`fuzix/cpu-65c816-calypsi/usermem.s`)

* `_uget`, `_uput`, `_ugetc`, `_uputc`, `_ugetw`, `_uputw`, and `_uzero` route 16-bit user offsets `< 0x1000` to **Bank `0x00`** (user hardware stack) and offsets `>= 0x1000` to **`udata.u_page`** (user code/data/heap bank).
* The FUZIX kernel itself remains compiled in compact 16-bit `--code-model=small --data-model=small`.

### 5.3 24-Bit Large-Model Syscall ABI (`fuzix/tools/gen_syscalls.py`)

* Under Calypsi `--code-model=large --data-model=large`, functions use `JSL`/`RTL` (3-byte return address on stack) and pointers are 32-bit far values (`offset:16` + `bank:16`) passed via `_Dp` slots (`_Dp+0..3`, `_Dp+4..7`, or stack).
* `gen_syscalls.py` parses `syscall_name.h` and `Library/include/syscalls.h` to emit **80** typed C wrappers (`syscalls_c.c`) that truncate 32-bit pointers via `U16(ptr)` to 16-bit offsets and invoke five `JSL`/`RTL` assembly helpers (`__sys0`..`__sys4` in `syscalls_asm.s`) which place arguments into `X`, `Y`, and the hardware stack before executing `BRK` (`0x00, 0x00`).
* **Special-cased syscalls:**
  * `sbrk(intptr_t)`: Combines the kernel's 16-bit break return value with `__get_dbr()` (`((uint32_t)__get_dbr() << 16) | r`) so `malloc()` heap blocks carry full 24-bit far pointers.
  * `execve(path, argv, envp)`: Marshals arrays of 32-bit far `char *` pointers into Bank 0 stack-resident `uint16_t av[32], ev[32]` tables before trapping into `_execve`.
  * Variadic `open`, `ioctl`, `fcntl`: Unpacks `va_arg` parameters in C before invoking `__sys3`.

### 5.4 Large-Model C Runtime, `libc.a` & Calypsi Boundary Patches

* `fuzix/tools/build_libc.py` compiles **248** object modules into `libc.a` (~600 KB) and **2** modules into `libreadline.a` (~20 KB) with `--code-model=large --data-model=large` (`-D__STDC__ -D__SIZE_T_DEFINED -D__NO_INLINE_ASM`).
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

* **Bank `$27` Flash packer (`fuzix/tools/pack_flash_kernel.py` -> `build/rom/Fuzix_ROM.raw`):** Parses `fuzix/build/fuzix.hex` into contiguous Bank 0 segments (`$2600..$9CAE`, `$B000..$D3FF`, `$FFE4..$FFFF`; 39,627 bytes total), validates no overlap with Bank 0 I/O (`$A000..$AFFF`), writes a 16-byte `"FZ81"` header (version, segment count, `$FFFC` entry address, CRC16-CCITT, payload byte count) plus an 8-byte-per-segment `MVN` table (`flash_off`, `ram_dst`, `length`, `mvn_count = length - 1`), and pads to 65,536 bytes with `0xFF`. Bank `$26` stays erased (`0xFF`) for user/`FLASHRAW` use.
* **Unified 512 KiB SST39VF040 image (`tools/build_flash_image.py`, `make flash-image`):** Combines Banks `$20–$25` (Monitor, SD-DOS, Editor, Language ROMs, Math ROM) and Bank `$27` (`Fuzix_ROM.raw`) into `build/rom/aim65_neo_flash_512k.bin`.
* **Autonomous MBR detection & `MVN` unpacker (`FUZIX_AUTO_BOOT_ENTRY` in `src/AIM-65-SD-DOS.s`, invoked from `RSET` in `src/AIM-65-Monitor-RevB.s`):**
  1. Returns immediately via `RTL` to the Monitor if Flash Bank `$27` lacks `"FZ81"`, if no SD card is inserted (`SD_CARD_PRESENT == 0`), or if any key is waiting in DUART Channel A (`$00:A905` bit 0, rescue escape hatch).
  2. Initializes the SD card and reads LBA 0 into `FAT_DIR_SEC_BUF`, skipping FAT VBR superfloppies and scanning the 4 MBR partition entries for a FUZIX partition (`$7F` / `$7E`).
  3. On match, writes `"FZBT"` + `"hda<1..4>\0"` into the Bank 0 bootloader mailbox at `$00:04F0`, disables VIA interrupts, clears `MON_WP` (`CONFIG_REG_1 = $01` so `$00:E000..$00:FFFF` SRAM is writable), unpacks every segment from Bank `$27` into Bank `$00` via `MVN #0x00, #0x27`, and transfers control to FUZIX's Bank 0 entry point via `RTL`.
* **Zero-prompt root mount (`fuzix/platform-neo/devices.c`):** `device_init()` checks `$00:04F0` for `"FZBT"`, clears the magic, and sets `cmdline = (char *)0x04F4` so `get_root_dev()` mounts `/` automatically without stopping at `bootdev: `. Legacy `--fuzix-hex` side-loading leaves `$00:04F0` empty and retains the interactive `bootdev: ` prompt.
* **Simulator & regression verification (`run_sim.sh`, `tests/test_fuzix_flash_boot.py`):** `./run_sim.sh --sd-image build/fuzix_sd.img` loads `Fuzix_ROM.raw` at `$270000` and cold-boots from hardware reset (`$FFFC`); `tests/test_fuzix_flash_boot.py` verifies all four paths (no SD -> Monitor, FAT SD-DOS -> Monitor, FUZIX SD + ESC -> Monitor, FUZIX SD -> autonomous boot to `# `).

## 6. Next Steps (Future Milestones)

### 6.1 User-Space Signal Trampoline & Interactive `SIGINT` (`^C`) Recovery

* Verify and harden the `lowlevel.s` signal delivery trampoline for 24-bit large-model handlers so asynchronous signals (`SIGINT` / `^C`, `SIGQUIT`, `SIGTERM`) preserve `PBR`, `DBR`, `D`, and `_Dp` across handler invocation and cleanly unwind via `longjmp` (`setjmp_calypsi.s`) back to the interactive `sh` / `fsh` prompt.

### 6.2 Multi-Bank Executables (>56 KiB) for MicroPython, Go VM & Fortran

* Extend the `0x80A8` / `neo_reloc_user()` loader and `bank65c816.c` page allocator to allocate 2–4 physical 64 KiB banks per process for multi-bank Calypsi large-model binaries, allowing the existing AIM-65 NEO MicroPython (`v1.29.0`), Go VM, and Fortran runtimes to execute natively as FUZIX processes.

### 6.3 Scaling `MAX_MAPS` & Adding Optional Upstream Packages

* Raise `MAX_MAPS` in `fuzix/platform-neo/config.h` from `16` (1024 KiB) toward the full 2 MiB (32-bank) hardware capacity.
* Add screen editors (`levee` / `ue`), developer/admin utilities (`find`, `diff`, `expr`, `mkfs`, `chmem`, `dosread`/`dosdir`/`doswrite`), and an SD-DOS volume reader to `build_userland.py`.

### 6.4 Networking (`select`/`poll` + `netd`) & Hardware FPU Integration

* Track/finish `select`/`poll` and bring up `netd` over SLIP or a VIA-attached WizNet W5500, plus optional `/dev/fpu` / Math ROM acceleration.
