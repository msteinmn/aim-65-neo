# FUZIX Programmer's Manual — AIM-65 NEO

## Introduction

This manual is a practical guide to writing, compiling, assembling, relocating, and running programs under **FUZIX 0.5** on the **AIM-65 NEO** (WDC W65C816S, 2 MiB SRAM, 512 KiB Flash).

On the AIM-65 NEO, FUZIX runs as a full multitasking Unix-like operating system with real `fork()`, `execve()`, pipes, System V signals, POSIX `termios`, 5 TTYs (`/dev/tty1`–`/dev/tty4` via NEO-MUX v1 plus `/dev/tty5` standalone RP2040 80x24 LCD + CH9350 USB keyboard, with on-demand `SIGUSR1` spawning for `tty2`–`tty5`), and a 32-bit-clean filesystem on SD card. Kernel executable code (49.8 KiB) runs **in place from Flash Bank `$27`** (`PBR = $27`, `DBR = $00`, Calypsi 16-bit `--code-model=compact --data-model=small`), unpacking only **1,914 bytes** of vector trampolines and near constants to Bank `$00` SRAM so Bank `$00` can host a 48-block (24 KiB) disk cache (`NBUFS = 48`) and expanded kernel tables (`ITABSIZE = 48`, `OFTSIZE = 64`, `NMOUNTS = 4`), while the remaining **31 physical 64 KiB RAM banks** (`MAX_MAPS = 31`, 1,984 KiB) host concurrent user processes.

### Two Ways to Build Software for FUZIX

As this manual grows, it covers both development workflows available on the AIM-65 NEO:

1. **Host Cross-Development with Calypsi 65816 (Chapter 1 — this edition):**
   Compile C and 65C816 assembly on macOS/Linux/Windows using the **Calypsi 65816** toolchain against the AIM-65 NEO FUZIX C runtime (`crt0_libc.s`, `libc.a`, `libm.a`, `libreadline.a`, `libtermcap.a`), then link-diff the output into a relocatable FUZIX `0x80A8` binary (single-bank up to 56 KiB, or multi-bank up to 16 logical 64 KiB banks). Calypsi gives you full C99, 64-bit `long long`, and hardware-accelerated IEEE-754 floating point backed by Flash Bank `$25` `Math_ROM.raw` and the optional Teensy 4.1 NE FPU.
2. **Native On-Target Runtimes & Compilers (Chapter 3 available now; Chapter 2 upcoming):**
   Write and build programs directly inside FUZIX on the AIM-65 NEO using native tools (`cc`/`fcc`, `as`, `ld`, `make`) and multi-bank language runtimes ported to FUZIX.

### Manual Roadmap

| Chapter | Topic | Status |
| :--- | :--- | :--- |
| **Chapter 1** | **Cross-Developing in C and Assembly with Calypsi 65816** | **Available now** |
| Chapter 2 | Native C & Assembly on FUZIX (`cc`, `as`, `ld`, `make`) | Planned |
| **Chapter 3** | **MicroPython v1.29.0 on FUZIX (Multi-Bank Runtime)** | **Available now** |
| Chapter 4 | Fortran 77 & Go VM on FUZIX | Planned |
| Chapter 5 | Classic Languages & Emulation (BASIC, Forth, BCPL, CP/M) | Planned |

### Quick Overview of the Process Address Space

Every FUZIX user process on the AIM-65 NEO executes in W65C816S native mode (`E = 0`, 16-bit `A`/`X`/`Y` via `rep #$30`) with a split Bank 0 / User Bank layout:

| Address Range | Bank | Size | Purpose |
| :--- | :--- | :--- | :--- |
| `$00:0600..$00:06FF` | Bank `$00` | 256 B | Isolated User Direct Page (`D = $0600`; Calypsi `_Dp` pseudo-registers) |
| `$00:0700..$00:0FFF` | Bank `$00` | 2,304 B | Isolated User Hardware Stack (`S = $0FFF`, grows downward) |
| `$00:1000..$00:105E` | Bank `$00` | 95 B | Shared Math Direct Page (`D = $1000` inside `Math_ROM.raw`, context-switched per process) |
| `$00:105F` | Bank `$00` | 1 B | Global `MATH_FPU_MODE` (`$00` = 65C816 SW default, `$01` = Teensy 4.1 HW FPU) |
| `u_page:$0000..$0FFF` | Base Bank | 4,096 B | Multi-bank metadata (`$0000`), `a_text` (`$003E`), and `fork()` reloc cache (`$0040..$0FFF`) |
| `u_page:$1000..$100F` | Base Bank | 16 B | FUZIX `0x80A8` executable header (`PROGLOAD = $1000`) |
| `u_page:$1010..$EFFF` | Base Bank | ~56 KiB | Program entry (`$1010`), base code, data, BSS, and `sbrk()`/`malloc()` heap (`PROGTOP = $F000`) |
| `u_page:$F000..$F05E` | Base Bank | 95 B | Kernel-saved per-process Shared Math Direct Page (`$00:1000..$00:105E`) |
| `u_page:$F100..$FFFF` | Base Bank | 3,840 B | Kernel-saved process context (Kernel DP, User DP + Stack, `udata`, Kernel Stack) |
| `extra:$0000..$FFEF` | Banks `1..15` | ~64 KiB each | Optional multi-bank extra code (`farcode`/`cfar`/`far`) and RAM (`zfar`) banks |

Because the W65C816S locks the hardware stack (`S`) and Direct Page (`D`) to **Bank 0** while user code and globals live in a non-zero physical bank (`PBR = DBR = u_page`), Calypsi userland programs use **24-bit far pointers** (`--code-model=large --data-model=large`). A pointer to a stack local carries bank `$00` (`$00:0E40`), while a pointer to a global or `malloc()` buffer carries the process's bank (`$05:2400`), so both interoperate seamlessly without copying user data into Bank 0.

---

## Chapter 1: Developing for FUZIX with Calypsi 65816

### 1.1 Creating a C Program for FUZIX under Calypsi

Any portable C89 or C99 program written against the classic POSIX.1-1990 / Unix V7 / System V API can be compiled with Calypsi 65816 and run under FUZIX on the AIM-65 NEO.

#### Supported API Surface
* **Standard C & Math:** `<stdio.h>`, `<stdlib.h>`, `<string.h>`, `<stdint.h>`, `<ctype.h>`, `<stdarg.h>`, `<errno.h>`, `<time.h>`, `<setjmp.h>`, `<math.h>`, `<neo_math.h>` (linked via `libm.a`, backed by Bank `$25` `Math_ROM.raw` + optional Teensy 4.1 HW FPU), plus 64-bit `long long`.
* **Files & Directories:** `open()`, `read()`, `write()`, `close()`, `lseek()`, `stat()`, `fstat()`, `mkdir()`, `rmdir()`, `unlink()`, `rename()`, `chdir()`, `chmod()`, `fcntl()`, `opendir()`/`readdir()`.
* **Processes & IPC:** `fork()`, `execve()`/`execl()`/`execvp()`, `wait()`/`waitpid()`, `_exit()`, `getpid()`, `getppid()`, `kill()`, `pipe()`, `dup()`/`dup2()`, `sbrk()`, `signal()`/`sigaction()`.
* **Terminal & Timing:** POSIX `termios` (`tcgetattr`/`tcsetattr`), `ioctl()`, `sleep()`, `time()`, `gettimeofday()`.
* **Networking (`libsocket.a`):** `<sys/socket.h>`, `<netinet/in.h>`, `<arpa/inet.h>`, `<netdb.h>` (`socket()`, `connect()`, `bind()`, `listen()`, `accept()`, `send()`, `recv()`, `sendto()`, `recvfrom()`, `gethostbyname()`, plus `neo_tls_connect()` for host-terminated TLS/HTTPS over `/dev/sock0`–`/dev/sock3` and NEO-MUX Channel 5).

#### Practical Rules for AIM-65 NEO C Programs
1. **Keep stack frames small:** The Bank 0 hardware stack (`$00:0700..$00:0FFF`) is **2,304 bytes** total. Place buffers larger than ~256 bytes in `static`/global storage or allocate them with `malloc()`.
2. **Always use `NULL` for variadic pointer sentinels:** In 24-bit large model, pointers are 32 bits wide while `int` is 16 bits. Passing bare `0` to `execl("/bin/ls", "ls", 0)` only pushes 16 bits and corrupts the argument list. Always write `execl("/bin/ls", "ls", (char *)NULL)` (the NEO-patched `stdio.h` and `stdlib.h` define `NULL` as `((void *)0)`).
3. **Avoid `int`-to-pointer casts:** Use `uintptr_t` / `intptr_t` (32-bit in large model) if you ever convert between pointers and integers, never `int` or `uint16_t`.
4. **Stay within POSIX-1990:** FUZIX has no `mmap()`, no `pthreads`/`clone()`, and no symbolic links. Use `fork()` + `pipe()` for concurrency and `open()`/`read()` for file I/O. Filenames are limited to **30 characters**.

---

### 1.2 The FUZIX C Runtime on AIM-65 NEO

When a Calypsi C program runs on FUZIX, four runtime layers work together:

1. **Startup Object (`fuzix/build/libc/crt0_libc.o`, built from `crt0_libc.s`):**
   * Placed at the fixed entry address `$1010` (immediately after the 16-byte `0x80A8` FUZIX header).
   * Receives `u_isp` in `X`, pointing to `argc` and the kernel's 16-bit `argv[]`/`envp[]` offset tables.
   * Widens every 16-bit `argv` and `envp` entry into full 32-bit far pointers (`offset:16, DBR:16`) in `__far_argv[]` and `environ`.
   * Calls `jsl __stdio_init_vars` so `stdout` automatically switches from block-buffered (`_IOFBF`) to line-buffered (`_IOLBF`) on a TTY and registers `__stdio_close_all` via `atexit()`.
   * Calls `jsl main` and passes its return value to `jsl exit`.
2. **FUZIX C Library (`fuzix/build/libc/libc.a`, 248 modules):**
   * Built from upstream FUZIX `Library/libs/` with Calypsi `--code-model=large --data-model=large` and NEO boundary patches (`fuzix/patches/02`, `05`, `07`).
   * Includes `setjmp_calypsi.s`, which saves and restores the 24-bit `RTL` return address (`PC-1` + `PBR`), hardware stack pointer `S`, and Calypsi callee-saved Direct Page registers (`_Dp+8.._Dp+22`).
   * Optional libraries built alongside `libc.a`:
     * `fuzix/build/libc/libm.a` (6 modules — `<math.h>`, `<neo_math.h>`, Bank `$25` `Math_ROM.raw` bindings, Calypsi `_Float32Add`/`Sub`/`Mul`/`Div` operator overrides, and float32-safe `%f`/`%e`/`%g` `printf`/`scanf` overrides via `fnum_neo.c` + `vfprintf_m`/`vfscanf_m`).
     * `fuzix/build/libc/libreadline.a` (2 modules — interactive line editing, used by `fsh`).
     * `fuzix/build/libc/libtermcap.a` (2 modules — terminal capability lookup, used by `less` and `vile`).
     * `fuzix/build/libc/libsocket.a` (BSD-style TCP/UDP/DNS/TLS client & server socket wrapper over `/dev/sock0`–`/dev/sock3`, used by `nc`, `ntpdate`, `httpget`, and `/bin/python`).
3. **80-Syscall Large-Model Bridge (`syscalls_c.c` + `syscalls_asm.s`):**
   * Auto-generated into `libc.a` by `fuzix/tools/gen_syscalls.py` from `Kernel/include/syscall_name.h` and `Library/include/syscalls.h`.
   * C wrappers convert 32-bit far pointers to 16-bit offsets (`U16(ptr)`) and call five `JSL`/`RTL` assembly helpers (`__sys0`..`__sys4`), which load arguments into `X`, `Y`, and the stack and trap into the kernel via `BRK` (`$00, $00`).
   * **Special wrappers:**
     * `sbrk()` ORs `((uint32_t)__get_dbr() << 16)` onto the kernel's 16-bit break so `malloc()` returns full 24-bit far pointers.
     * `execve()` marshals far `argv[]`/`envp[]` arrays into Bank 0 stack tables (`uint16_t av[32], ev[32]`).
     * Variadic `open()`, `ioctl()`, and `fcntl()` unpack `va_arg` before calling `__sys3`.
     * **24-bit multi-bank `signal()` dispatch:** `signal()` stores the full 24-bit handler pointer in Bank 0 `zdata` BSS (`__sig_vec[32]`, automatically relocated across `fork()` by `neo_fork_reloc()`) and registers a base-bank `code` trampoline (`__sig_dispatch`) with the kernel, allowing signal handlers in extra `farcode` banks to run cleanly across all 16 logical banks.
     * **Multi-bank far-pointer marshaling:** Because kernel `usermem.s` routes 16-bit offsets only to Bank 0 (`< $1000`) or `udata.u_page` (`>= $1000`), syscall wrappers detect pointers targeting extra banks via `__is_far_other(ptr)` (`bank != 0 && bank != __get_dbr()`) and bounce paths (`__far_path`, `__far_str_pool`) and `read()`/`write()` buffers (256-byte chunks) transparently through Bank 0 stack buffers.
4. **Calypsi Compiler Support Library & `libm.a` Overrides:**
   * Automatically linked by `ln65816` to supply 16/32/64-bit integer helpers and `double` software fallback. When `fuzix/build/libc/libm.a` is linked before `libc.a` (via `--lm` in `build_userland.py`), its `_Float32Add`/`Sub`/`Mul`/`Div` shims override Calypsi's generic single-precision helpers so plain C `float` expressions execute directly in Bank `$25` `Math_ROM.raw` (shrinking binaries and enabling runtime Teensy 4.1 HW FPU acceleration).

---

### 1.3 Compiling Against the FUZIX Runtime

#### Step 1: Build the Kernel and Runtime Once

From the repository root, run:

```bash
make fuzix
```

This checks out and patches upstream FUZIX, compiles the kernel (`build/rom/Fuzix_ROM.raw`), builds `crt0_libc.o`, `libc.a`, `libm.a`, `libreadline.a`, and `libtermcap.a` under `fuzix/build/libc/`, compiles all 72 standard userland utilities (including `/bin/fpu`), and writes `build/fuzix_sd.img`.

If upstream is already checked out and you only want to rebuild the C runtime:

```bash
python3 fuzix/tools/build_libc.py
```

#### Step 2: Compile C Sources with `cc65816`

Use these flags to compile any userland C file against FUZIX `libc.a`:

```bash
cc65816 \
  --core=65816 \
  --code-model=large \
  --data-model=large \
  -O1 \
  -D__STDC__ -D__SIZE_T_DEFINED -D__NO_INLINE_ASM \
  -Ifuzix/build/libc/include \
  -Ifuzix/upstream/fuzix-65816/Library/include \
  -c -o myapp.o myapp.c
```

> **Optimization Note (`-O1` vs `-O2`):** Stay on `-O1` with Calypsi 5.19. Calypsi 5.19 `-O2` has a known code-generation bug where redundant-load elimination drops `lda off,s` after a 16-bit `lda (off-1),s; bpl` bit-7 test on stack bytes.

#### Step 3: Link Against `crt0_libc.o` and `libc.a`

A FUZIX userland binary cannot simply be linked once at a hardcoded bank and copied to disk—it must be **relocated** (Section 1.4). The linker command for a single bank pass looks like:

```bash
ln65816 \
  user_bank1.scm \
  fuzix/build/libc/crt0_libc.o \
  myapp.o \
  fuzix/build/libc/libc.a \
  --output-format=intel-hex \
  --list-file=myapp_b1.lst \
  -o myapp_b1.hex
```

Where `user_bank1.scm` defines the Bank 0 Direct Page and the Bank 1 image/BSS windows:

```scheme
(define memories
  '(
    (memory DirectPage (address (#x000600 . #x0006ff)) (type ram)
      (section (registers ztiny)))

    (memory UserImage (address (#x011010 . #x01bfff)) (type ram)
      (section (entry #x011010) code farcode cdata cfar switch data far))

    (memory UserBss (address (#x01c000 . #x01efff)) (type ram)
      (section zdata zfar bss zbss common))

    (base-address _DirectPageStart DirectPage 0)
  ))
```

*(Add `fuzix/build/libc/libm.a`, `fuzix/build/libc/libreadline.a`, or `fuzix/build/libc/libtermcap.a` before `libc.a` if your program uses math, readline, or termcap. Linking `libm.a` before `libc.a` ensures its Bank `$25` `_Float32*` operator shims take precedence over Calypsi's built-in software float helpers.)*

In practice, you do not have to run `ln65816` manually—`fuzix/tools/build_userland.py` automates compiling, dual-bank linking, diffing, and header generation in one step (shown in Section 1.4 and Section 1.6).

---

### 1.4 Making the Binary Relocatable (Process & Tool in Detail)

#### Why Relocation Is Required

In Calypsi's 24-bit large model, the linker resolves every function call (`JSL addr24`), jump (`JML addr24`), long data reference (`LDA long`), and initialized 32-bit far pointer (`const char *tbl[] = { "a", "b" };`) using absolute 24-bit addresses that embed the **physical bank byte**.

At runtime, however, FUZIX allocates whichever physical bank(s) happen to be free (`1..31`), and `fork()` clones a running process into a completely different set of physical banks. Every embedded bank byte must therefore be patched to match the process's actual bank(s).

#### The Link-Diff Tool (`fuzix/tools/build_userland.py`)

Instead of modifying Calypsi's linker (`ln65816`), AIM-65 NEO uses a **link-diff relocator** implemented in `fuzix/tools/build_userland.py`.

##### A. Single-Bank Binaries (`<= 56 KiB` total code + data + BSS)

1. **First link (Bank 1):** `build_userland.py` generates a `.scm` linker script placing `UserImage` at `$01:1010` and `UserBss` directly above the image up to `$01:EFFF`, then invokes `ln65816` to emit `img1` (Intel HEX -> flat bytes starting at `$1010`).
2. **Second link (Bank 2):** Using the exact same `.o` files and libraries, it generates a second `.scm` shifted by +1 bank (`$02:1010..$02:EFFF`) and invokes `ln65816` to emit `img2`.
3. **Byte-by-byte diff:** Both images have identical size and code layout; the **only** bytes that differ are embedded bank bytes that changed from `0x01` to `0x02`. Each matching offset (`0x1010 + idx`) is recorded as a `uint16_t`.
4. **Packing the FUZIX `0x80A8` executable:**
   * Prepends the 16-byte FUZIX `struct exec` header (`magic = 0x80A8`, `a_base = 0x10`, `a_size = 0xE0`, `a_text`, `a_data`, `a_bss`, `a_entry = 0x1010`, `a_hints = 0`).
   * Appends the relocation trailer at the end of `a_text`:
     `[uint16_t off_0, uint16_t off_1, ..., uint16_t count, uint16_t 0x5242 ("BR")]`.

##### B. Multi-Bank Binaries (`> 56 KiB`, up to 16 Logical Banks)

When a program exceeds 56 KiB (such as MicroPython, Go VM, Fortran, or large editors), `build_userland.py` (`_write_mb_scm()`, `_link_multibank()`, `_parse_ihex_multibank()`) extends the exact same link-diff technique across logical banks `0..N-1`:

* **Logical bank `0` (`UserImage0` + `UserBss0`):** `$1010..$EFFF` — entry point, base code/data/BSS, and `sbrk()` heap.
* **Logical banks `1..code_extra` (`CodeBank1..K`):** `$0000..$FFEF` — `farcode`, `cfar`, `far`, `cdata`, `switch`.
* **Logical banks `code_extra+1..N-1` (`BssBank`):** `$0000..$FFEF` — zero-initialized `zfar` RAM banks (occupy zero bytes on disk).

By linking at shifted bank base assignments and diffing all logical banks, `build_userland.py` classifies every bank byte into a `(src_lb, dst_lb, offset)` triple and writes a multi-bank FUZIX `0x80A8` file (`a_hints` bit 7 set, low bits = `code_extra + ram_extra`):

| File Region | Size | Contents |
| :--- | :--- | :--- |
| Standard `0x80A8` header + Bank 0 image | `hdr.a_text` bytes | Header at `$1000`, logical bank 0 payload at `$1010..` |
| `struct neo_mb_file_hdr` | 8 bytes | `magic = 0x424D ("MB")`, `code_extra`, `ram_extra`, `reloc_count`, `reserved` |
| Segment descriptors | `code_extra * 8` bytes | Per extra code bank: `uint16_t dst_off, file_len, bss_off, bss_len` |
| Extra code payloads | `sum(file_len)` bytes | Raw initialized bytes for logical banks `1..code_extra` |
| Packed relocation records | `reloc_count * 3` bytes | `byte 0 = (src_lb << 4) | dst_lb`; `bytes 1..2 = uint16_t offset` |

#### Who Performs Relocation at Runtime?

All relocation is done **by the FUZIX kernel**—user binaries contain no self-relocating code:

* **At `execve()` (static relocation):**
  * For single-bank binaries, `neo_reloc_user()` (`fuzix/platform-neo/main.c`) checks the `0x5242` trailer and patches every listed offset in `[0x1000, 0xF000)` to `udata.u_page`.
  * For multi-bank binaries, `bank65c816.c` allocates `1 + neo_exec_extra` physical banks chained via `neo_bank_next[]`. `Kernel/syscall_exec16.c` calls `neo_exec_load_extra()`, which streams extra code banks via `neo_mvn_xfer()`, zeroes extra BSS/RAM banks via `neo_zero_far()`, applies all 3-byte relocations (`phys_bank[src_lb]:offset = phys_bank[dst_lb]`), writes `struct neo_mb_info` (`0x424D`) to `u_page:$0000`, and caches up to **`NEO_MB_RELOC_CAP = 1,344`** relocation records in `u_page:$0040..$0FFF` (`4,032` bytes).
* **At `fork()` (static + dynamic relocation):**
  * `bank65c816.c` allocates matching physical banks for the child.
  * `dofork()` (`fuzix/platform-neo/tricks.s`) copies the base bank (`$0000..$FBFF`) and calls `neo_fork_reloc()`, which copies extra banks, replays the cached static relocations (or `0x5242` trailer), and rewrites dynamically created 32-bit far pointers and 24-bit `JSL` return addresses in base BSS/heap (`end..udata.u_break`), Bank 0 User DP (`$00:0600..$00:06CC`), and the Bank 0 child stack (`user_sp + 14..$00:0FFD`).
  * `vfork()` uses standard `fork()` semantics (there is no shared-map `vfork()` on 65C816).

#### Key Relocator Limitations to Keep in Mind

| Limit | Detail |
| :--- | :--- |
| Max logical banks per executable | **16** (4-bit `src_lb` / `dst_lb` nibbles) |
| Max physical banks system-wide | **31** (`MAX_MAPS = 31`, 1,984 KiB shared across all processes; no swap) |
| `fork()` static relocation cache | **1,344 entries** (`NEO_MB_RELOC_CAP`); larger multi-bank binaries run via `execve()` but cannot re-patch past entry 1,344 on `fork()` |
| Extra-bank dynamic pointers on `fork()` | Live pointers written into extra RAM banks (`lb > 0`) are not scanned on `fork()` |
| `sbrk()` heap | Grows only in logical bank 0 (`$1000..$EFFF`, up to `PROGTOP = $F000`) |
| Hardware stack | Fixed **2,304 bytes** in Bank 0 (`$00:0700..$00:0FFF`) |

---

### 1.5 Writing Assembly Programs with Calypsi Assembler (`as65816`)

You can write 65C816 assembly for FUZIX either as **assembly modules linked with C / `libc.a`** or as **standalone pure-assembly executables**.

#### CPU State on Entry (`$1010`)
* Native 65C816 mode (`E = 0`), 16-bit accumulator and index registers (`M = 0`, `X = 0` via `rep #$30`).
* `PBR = DBR = udata.u_page` (your process's allocated physical bank).
* `D = $0600` (Bank 0 User Direct Page; Calypsi `_Dp` pseudo-registers live at `dp:0..31`).
* `S = $0FFF` (Bank 0 User Hardware Stack).
* `X = u_isp` (initial stack/argument pointer passed by `execve()`).

#### Calypsi Large-Model Calling Convention (`.s` <-> `.c`)
* **Calls & returns:** Functions are called with 24-bit `jsl func` and return with `rtl`.
* **Arguments:**
  * Scalar 16-bit arguments start in `A` (first 16-bit parameter) and spill to `_Dp` (`_Dp+0`, `_Dp+2`, ...) and the stack.
  * 32-bit far pointer arguments (`void *`, `const char *`, `uint16_t *`) are passed in 4-byte `_Dp` slots (low 16-bit offset at `_Dp+0`, bank word at `_Dp+2`; next pointer at `_Dp+4..+7`, etc.) or on the stack.
  * When writing an assembly helper called from C, you can inspect the exact prologue/epilogue Calypsi expects by compiling a 3-line C stub with `cc65816 --list-file stub.lst -c stub.c`.
* **Return values:** 8/16-bit scalars return in `A`; 32-bit values/pointers return in `_Dp+0..3` (offset in `_Dp+0`, bank in `_Dp+2`).
* **Preserved registers:** Preserve `_Dp+8.._Dp+22` if you modify them; `A`, `X`, `Y`, and `_Dp+0..7` are caller-saved.

#### Direct FUZIX `BRK` Syscall Interface (Pure Assembly)

If you write standalone assembly without `libc.a`, invoke kernel syscalls directly with `brk #$00` (2 bytes: `$00, $00`) in 16-bit native mode (`rep #$30`):

| Register / Stack Slot | On Entry (Before `brk #$00`) | On Return (After `rti`) |
| :--- | :--- | :--- |
| `A` (low byte) | Syscall number (`Kernel/include/syscall_name.h`) | Return value (`u_retval`, or `$FFFF` (`-1`) on error) |
| `X` (16-bit) | `arg0` (`u_argn`) | Error code (`u_error` / `errno`, `0` on success) |
| `Y` (16-bit) | `arg1` (`u_argn1`) | Preserved |
| Stack `+0` (pushed last) | `arg2` (`u_argn2`, 16-bit) | Pop after `brk` (`pla`) |
| Stack `+2` (pushed first) | `arg3` (`u_argn3`, 16-bit) | Pop after `brk` (`pla`) |

*(Check exact syscall numbers in `fuzix/upstream/fuzix-65816/Kernel/include/syscall_name.h` — e.g., `_exit = 0`, `open = 1`, `close = 2`, `read = 7`, `write = 8`, `getpid = 18`. Every pointer argument passed to `BRK` is a 16-bit offset: `< $1000` addresses Bank 0 stack, `>= $1000` addresses `udata.u_page`.)*

#### Making Calypsi Assembly Relocatable

There are **two** ways to make a Calypsi assembly program relocatable on FUZIX:

1. **Method A — Large-Model Link-Diff Relocation (Recommended when calling `libc.a` or C):**
   * Assemble with:
     ```bash
     as65816 --core=65816 --code-model=large --data-model=large -o myasm.o myasm.s
     ```
   * Link twice at Bank 1 and Bank 2 (via `build_userland.py` or the helper script in Section 1.6) and generate the `0x80A8` header + `0x5242` relocation trailer.
   * Any `jsl target`, `jml target`, `lda long`, or `.long symbol` bank byte is automatically discovered by the diff and patched by the kernel at `execve()` and `fork()`.
2. **Method B — Bank-Independent Single-Bank Assembly (Zero Relocations):**
   * For tiny standalone utilities that live entirely in one bank and call FUZIX via `brk #$00`, assemble with `--code-model=small --data-model=small`.
   * Use only 16-bit control flow (`jsr`, `rts`, `jmp`, `bra`) and `DBR`-relative addressing (`lda msg`, `ldy #.word0 msg`). Because `PBR == DBR == u_page` on entry and no instruction embeds a bank byte, the binary runs unchanged in **any** bank with **zero** relocation entries—just prepend the 16-byte `0x80A8` header (`a_base = 0x10`, `a_size = 0xE0`, `a_entry = 0x1010`).

---

### 1.6 Student Examples to Try

Save the example sources in a temporary working directory (e.g., `mkdir -p /tmp/fuzix_lab`) inside your AIM-65 NEO repository checkout.

#### Example 1: C — Hello FUZIX, System Info, and IEEE-754 Floating Point (`hello_neo.c`)

Verifies `stdio`, POSIX syscalls (`getpid`, `uname`), 24-bit pointer width (`sizeof(void *) == 4`), and Calypsi native floating point:

```c
#include <stdio.h>
#include <unistd.h>
#include <sys/utsname.h>

int main(int argc, char **argv)
{
    struct utsname u;
    double pi = 3.14159265358979;
    double r = 2.5;
    double area = pi * r * r;

    printf("Hello from FUZIX on AIM-65 NEO!\n");
    printf("PID = %d, argc = %d, argv[0] = %s\n", getpid(), argc, argv[0]);
    printf("sizeof(int) = %u, sizeof(void *) = %u\n",
           (unsigned)sizeof(int), (unsigned)sizeof(void *));

    if (uname(&u) == 0)
        printf("System: %s %s (%s)\n", u.sysname, u.release, u.machine);

    printf("Circle area (r=%.1f) = %.4f\n", r, area);
    return 0;
}
```

#### Example 2: C — Multitasking with `fork()`, `pipe()`, and `waitpid()` (`fork_pipe.c`)

Demonstrates reloc-aware `fork()` across two separate 64 KiB physical RAM banks communicating over a Unix pipe:

```c
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/wait.h>

int main(void)
{
    int fd[2];
    pid_t pid;
    char buf[64];

    if (pipe(fd) < 0) {
        perror("pipe");
        return 1;
    }

    pid = fork();
    if (pid < 0) {
        perror("fork");
        return 1;
    }

    if (pid == 0) {
        const char *msg = "Greetings from child bank!\n";
        close(fd[0]);
        write(fd[1], msg, strlen(msg));
        close(fd[1]);
        _exit(42);
    } else {
        int status = 0;
        ssize_t n;
        close(fd[1]);
        n = read(fd[0], buf, sizeof(buf) - 1);
        close(fd[0]);
        if (n > 0) {
            buf[n] = '\0';
            printf("Parent (PID %d) received: %s", getpid(), buf);
        }
        waitpid(pid, &status, 0);
        printf("Child %d exited with code %d\n", pid, (status >> 8) & 0xFF);
    }
    return 0;
}
```

#### Example 3: Mixing C and Calypsi 65C816 Assembly (`mix_main.c` + `add_asm.s`)

Shows how a C program invokes a 24-bit `JSL`/`RTL` assembly routine and receives a 16-bit result in `A`.

`add_asm.s`:

```asm
              .rtmodel version,"1"
              .rtmodel codeModel,"large"
              .rtmodel dataModel,"large"
              .rtmodel core,"65816"

              .extern _Dp
              .public add_triple_asm

              .section code
; uint16_t add_triple_asm(uint16_t a, uint16_t b)
;   a is passed in A (16-bit), b is passed in dp:_Dp (16-bit)
;   returns (a + b) * 3 in A
add_triple_asm:
              clc
              adc     dp:.tiny _Dp      ; A = a + b
              sta     dp:.tiny (_Dp+2)  ; save (a + b) in scratch DP slot
              asl     a                 ; A = 2 * (a + b)
              clc
              adc     dp:.tiny (_Dp+2)  ; A = 3 * (a + b)
              rtl
```

`mix_main.c`:

```c
#include <stdio.h>
#include <stdint.h>

extern uint16_t add_triple_asm(uint16_t a, uint16_t b);

int main(void)
{
    uint16_t r = add_triple_asm(10, 4);
    printf("add_triple_asm(10, 4) = %u (expected 42)\n", r);
    return (r == 42U) ? 0 : 1;
}
```

#### Example 4: Standalone Calypsi 65C816 Assembly Binary (`tiny_asm.s`)

A minimal bank-independent standalone FUZIX binary that calls `write(1, msg, len)` and `_exit(0)` directly through `brk #$00` (no `libc.a` required; zero relocation entries needed because it uses only 16-bit `DBR`-relative addressing):

```asm
              .rtmodel version,"1"
              .rtmodel codeModel,"small"
              .rtmodel dataModel,"small"
              .rtmodel core,"65816"

SYS_EXIT      .equ    0
SYS_WRITE     .equ    8

              .public _start

              .section code
_start:
              rep     #$30              ; Ensure 16-bit A, X, Y
              pea     #msg_len          ; arg2 (stack): count
              ldy     #.word0 msg       ; arg1 (Y): 16-bit buffer offset in DBR
              ldx     #1                ; arg0 (X): fd = stdout
              lda     #SYS_WRITE        ; A: syscall number
              brk     #$00              ; trap into FUZIX kernel
              pla                       ; clean arg2 from stack

              ldx     #0                ; arg0 (X): exit status = 0
              lda     #SYS_EXIT         ; A: _exit
              brk     #$00
hang:         bra     hang

              .section cdata
msg:          .ascii  "Hello from pure 65C816 assembly on FUZIX!\n"
msg_end:
msg_len       .equ    msg_end - msg
```

#### Building the C and Mixed C+Assembly Examples via `build_userland.py`

You can build any custom C program directly using `build_userland.py`'s `build_app()` helper from Python (run from the repo root after `make fuzix`):

```bash
.venv/bin/python3 - <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, "fuzix/tools")
import build_userland as bu

# Build Example 1 -> fuzix/userland/bin/hello_neo
bu.build_app("hello_neo", [Path("/tmp/fuzix_lab/hello_neo.c")],
             Path("fuzix/userland/bin/hello_neo"))

# Build Example 2 -> fuzix/userland/bin/fork_pipe
bu.build_app("fork_pipe", [Path("/tmp/fuzix_lab/fork_pipe.c")],
             Path("fuzix/userland/bin/fork_pipe"))
EOF
```

For **Example 3** (mixed C + `.s`), assemble `add_asm.s` first with `as65816 --core=65816 --code-model=large --data-model=large -o /tmp/fuzix_lab/add_asm.o /tmp/fuzix_lab/add_asm.s`, compile `mix_main.c` with `cc65816`, and link-diff both `.o` files together with `fuzix/build/libc/crt0_libc.o` and `fuzix/build/libc/libc.a`.

For **Example 4** (standalone bank-independent `.s`), assemble with `as65816 --core=65816 --code-model=small --data-model=small`, link at `$00:1010` (`entry = $1010`), and prepend a 16-byte FUZIX `0x80A8` header (`magic=0x80A8`, `a_base=0x10`, `a_size=0xE0`, `a_entry=0x1010`, `a_text=len(image)+16`).

---

### 1.7 Loading and Running Your Binary on FUZIX

Once you have a compiled FUZIX `0x80A8` binary, there are four practical ways to get it onto FUZIX and run it.

#### Method 1: Bake into the SD Image (`mk_sdcard.py`) — Fastest for Simulator & Development

1. Place your finished binary in `fuzix/userland/bin/` (e.g., `fuzix/userland/bin/hello_neo`).
2. Rebuild the FUZIX SD image (or dual-boot image):
   ```bash
   python3 fuzix/tools/mk_sdcard.py          # -> build/fuzix_sd.img (16 MiB FUZIX rootfs)
   # or for a dual-boot FAT16 + FUZIX card:
   make dual-sd                              # -> build/dual_sd.img
   ```
3. Boot directly in the simulator from Flash Bank `$27`:
   ```bash
   ./run_sim.sh --sd-image build/fuzix_sd.img
   ```
4. At the FUZIX `# ` prompt, run your program:
   ```sh
   /bin/hello_neo
   /bin/fork_pipe
   ```

To run on physical AIM-65 NEO hardware, write `build/fuzix_sd.img` (or `build/dual_sd.img`) to an SD card with `dd` or BalenaEtcher.

#### Method 2: Copy via FAT16 on a Dual-Boot SD Card (`dosread`) — Best for Real Hardware

When using `build/dual_sd.img` (Partition 1 = FAT16 SD-DOS, Partition 2 = FUZIX `hda2`):

1. Insert the SD card into your Mac/PC — Partition 1 mounts automatically as a standard FAT16 volume.
2. Copy `HELLO.BIN` onto the FAT16 drive and eject cleanly.
3. Boot FUZIX on the AIM-65 NEO (`hda2`) and pull the binary into FUZIX:
   ```sh
   dosread /dev/hda1 HELLO.BIN > /tmp/hello_neo
   chmod 755 /tmp/hello_neo
   /tmp/hello_neo
   ```

#### Method 3: Serial Transfer over the DUART USB Console (`uud` or XMODEM `rx`)

To test a newly compiled binary on a running AIM-65 NEO without removing the SD card:

* **Base64 / uuencode (`uue` / `uud`):** Run `uuencode hello_neo hello_neo` on the host, run `uud` on FUZIX, paste the encoded text over the serial terminal, then `chmod 755 hello_neo && ./hello_neo`.
* **XMODEM (`rx` / `sx`):** Run `rx /tmp/hello_neo` on FUZIX and start an XMODEM send from your host terminal emulator (e.g., `minicom`, `picocom`, or `screen` + `sx`), then `chmod 755 /tmp/hello_neo && /tmp/hello_neo`.

#### Method 4: Inspecting Your Binary on Disk Before Booting

You can verify that your binary landed with executable permissions (`-rwxr-xr-x`, mode `0100755`), check its inode and block allocation, and inspect its `0x80A8` header in hex using the read-only **AIM-65 NEO SD-Card Explorer** in your browser (`Browser` and `Disk map` tabs).

---

### 1.8 Shared Math ROM (`libm.a`), `<math.h>` & Teensy 4.1 HW FPU Control

FUZIX integrates the 16 KiB Flash-resident **AIM-65 NEO Shared Math ROM (`Math_ROM.raw`, Bank `$25:0000..$25:3FFF`)** directly into userland with full 100 Hz preemption and multi-bank safety:

* **Kernel isolation & preemption safety:** `KernelBank0Const` starts at `$00:1060` (`$00:1060..$00:1FFF`) so `$00:1000..$00:105F` is reserved exclusively for `Math_ROM.raw` (`D = $1000`). On every context switch (`tricks.s`), the kernel saves and restores the 95-byte Math Direct Page (`$00:1000..$00:105E` <-> `u_page:$F000..$F05E`), leaving global `$00:105F` (`MATH_FPU_MODE`) shared system-wide. Signal delivery is deferred while `PBR == $25`, and Teensy HW FPU trampolines run atomically under `SEI`/`PLP`.
* **Boot default = SW mode:** On boot, FUZIX zeroes `$00:1000..$00:105F` so execution always starts in 65C816 software mode (`NEO_FPU_SW = 0`) and prints the detected status in the boot banner:
  `Math ROM: Bank $25 (16KiB, SW mode; Teensy FPU: present|absent)`.

#### Building C Programs with `libm.a` (`--lm`)

Pass `--lm` to `build_userland.py` (or `extra_libs=[Path("fuzix/build/libc/libm.a")]` to `build_app()` / `build_app_multibank()`):

```bash
python3 fuzix/tools/build_userland.py --lm mymath fuzix/userland/bin/mymath.bin /tmp/fuzix_lab/mymath.c
```

* **`<math.h>`:** Provides C99 single-precision (`sqrtf`, `sinf`, `cosf`, `tanf`, `asinf`, `acosf`, `atanf`, `atan2f`, `expf`, `exp2f`, `expm1f`, `logf`, `log10f`, `log2f`, `log1pf`, `powf`, `cbrtf`, `hypotf`, `sinhf`, `coshf`, `tanhf`, `fabsf`, `copysignf`, `floorf`, `ceilf`, `truncf`, `roundf`, `fmodf`, `ldexpf`, `frexpf`, `isnan`, `isinf`, `isfinite`, `signbit`) plus `double` aliases delegated to float32 (24-bit mantissa precision).
* **Plain C `float` operators & FP I/O:** Linking `libm.a` automatically routes `a + b`, `a - b`, `a * b`, and `a / b` on `float` through Bank `$25` (`_Float32Add`/`Sub`/`Mul`/`Div`) and enables `%f`, `%e`, `%E`, `%g`, and `%G` in `printf`/`sprintf`/`sscanf` (alongside `strtod` and `atof`), shrinking executables and speeding up arithmetic in both SW and Teensy HW modes.
* **On-target headers:** `mk_sdcard.py` installs `/usr/include/math.h`, `/usr/include/neo_math.h`, and `/usr/include/math_syms.inc` on `build/fuzix_sd.img` for native assembly and future `fcc` builds.

#### Console Control (`/bin/fpu`)

Toggle or scope Teensy 4.1 HW FPU acceleration at runtime with zero recompilation:

```sh
fpu                          # Show Bank $25 Math ROM, Teensy FPU probe, and active mode
fpu status                   # Same as bare 'fpu'
fpu check                    # Silent probe for scripts (exit 0 if Teensy present, 1 if absent)
fpu on                       # Enable Teensy HW FPU (root; aliases: hw, 1; falls back to SW + exit 1 if absent)
fpu off                      # Return to 65C816 SW mode (root; aliases: sw, 0)
fpu run hw /bin/mymath       # Run one command in HW mode (auto-falls back to SW if absent), then restore prior mode
```

#### Programmatic Control (`<neo_math.h>`)

Include `<neo_math.h>` to query hardware availability, call low-level `neo_*` 32-bit integer / float32 routines directly, or scope HW FPU mode around a hot loop with automatic SW fallback:

```c
#include <stdio.h>
#include <math.h>
#include <neo_math.h>

int main(void)
{
    uint8_t prev = neo_fpu_get_mode();
uint8_t active = neo_fpu_enable();   /* returns NEO_FPU_HW (1) if Teensy present, else NEO_FPU_SW (0) */

float x = 1.0f;
float s = sinf(x), c = cosf(x);
printf("mode=%s, sin^2+cos^2=%.6f\n",
       active == NEO_FPU_HW ? "HW" : "SW", (double)(s * s + c * c));

neo_fpu_set_mode(prev);              /* restore caller's mode (or call neo_fpu_disable()) */
return 0;
}
```

---

---

### 1.9 Writing and Packaging Manual Pages (`/usr/man`)

AIM-65 NEO FUZIX ships `/bin/man`, `/bin/marksman`, `/bin/apropos`, and `/bin/whatis` with `/usr/man/{man1,man2,man4,man7,man8}`, pre-rendered 40-column `/usr/man/cat*` pages, and a `/usr/man/whatis` search index.

* **Format:** Author new pages in FUZIX Markdown (`TITLE(N)` on line 1, `## NAME`, `## SYNOPSIS`, `## DESCRIPTION`, `## SEE ALSO`) under `fuzix/man/src/man<N>/`. Single-line `#TARGET(N)` redirect pages (such as `fchmod.2` -> `#CHMOD(2)`) are resolved automatically. `man(1)` also supports classic roff pages natively.
* **Narrow displays:** Set `MANWIDTH=40 TERM=dumb` (or pass `-W 40`) to use pre-rendered 40-column raw `cat` pages with zero ANSI escapes.
* **Rebuilding the corpus and SD image:**

```bash
.venv/bin/python3 fuzix/man/tools/build_corpus.py --repo-root . --marksman-bin /tmp/neo_marksman
make -C fuzix sd
```

`mk_sdcard.py` automatically stages `fuzix/build/man/` and `fuzix/man/src/` into `/usr/man/` on `build/fuzix_sd.img`.

## Chapter 3: MicroPython v1.29.0 on FUZIX

FUZIX 0.5 on the AIM-65 NEO ships with **MicroPython v1.29.0** installed at `/bin/python` as a native, multi-bank FUZIX `0x80A8` userland executable. Unlike the bare-metal `PYTHON.PGZ` build under SD-DOS, `/bin/python` runs as a preemptively multitasked Unix process with full POSIX file I/O, shell piping, `termios`-managed REPL editing, `SIGINT` (`Ctrl-C`) interruption, shared Flash Bank `$25` IEEE-754 floating point, and root-gated hardware access.

### 3.1 Architecture & Multi-Bank Memory Footprint

`/bin/python` is compiled with Calypsi 65816 in 24-bit large model (`--code-model=large --data-model=large`) and linked by `fuzix/tools/build_micropython.py` into **10 logical 64 KiB banks** (`~363 KiB` on disk, `code_extra = 5`, `ram_extra = 4`):

| Logical Bank(s) | Role | Size | Notes |
| :--- | :--- | :--- | :--- |
| Bank `0` (`u_page`) | Entry (`$1010`), base data/BSS, `sbrk()` heap | ~56 KiB | Multi-bank header at `$0000`, `fork()` reloc cache at `$0040..$0FFF` |
| Banks `1..5` | `farcode` / `cfar` / `far` MicroPython VM & stdlib | 5 x 64 KiB | Relocated on `execve()` by `neo_exec_load_extra()` |
| Banks `6..9` | Split `zfar` MicroPython GC heap (4 blocks) | **256 KiB** | Contiguous per-block 64 KiB pools registered via `gc_add()` |
| Bank `$00` (shared) | Isolated User DP (`$0600..$06FF`) & Stack (`$0700..$0FFF`) | 2,560 B | Protected by `MICROPY_STACK_CHECK` (raises `RuntimeError` before underflow) |
| Bank `$25` (Flash) | Shared `Math_ROM.raw` IEEE-754 float32 math | 16 KiB | Context-switched per process (`$00:1000..$00:105E`); optional Teensy 4.1 HW FPU |

Because FUZIX provides **31 physical 64 KiB RAM banks** (`1,984 KiB` user RAM), a running `/bin/python` instance leaves **21 banks free** — enough to run `/bin/sh`, pipes, utilities, and **two concurrent `/bin/python` processes simultaneously** in completely disjoint physical banks.

### 3.2 Running MicroPython (REPL, Scripts, `-c`, and Pipes)

`/bin/python` supports standard Unix invocation modes:

```sh
# 1. Interactive REPL (raw termios with arrow-key line editing & Ctrl-C recovery)
/bin/python

# 2. Execute an inline statement (-c) with command-line arguments
/bin/python -c 'import sys; print(sys.argv)' arg1 arg2

# 3. Execute a script file from the FUZIX filesystem
/bin/python /tmp/myscript.py alpha beta

# 4. Silent stdin pipe execution (no banner or >>> prompt when stdin is not a tty)
echo 'print("result =", 6 * 7)' | /bin/python
/bin/echo 'print(sum(range(101)))' | /bin/python | /bin/cat

# 5. Concurrent background Python workers
/bin/python /tmp/worker.py 1 & /bin/python /tmp/worker.py 2 & wait
```

**Terminal & Signal Behavior:**
* When `stdin` is a TTY (`isatty(0)`), `/bin/python` saves the active `termios` state, enters raw non-canonical mode for the REPL, and restores `termios` cleanly on exit (`Ctrl-D` or `sys.exit()`).
* Pressing `Ctrl-C` delivers `SIGINT`, which sets a volatile poll flag checked by `MICROPY_VM_HOOK_POLL` to raise `KeyboardInterrupt` cleanly back to the `>>>` prompt without killing the interpreter or corrupting Bank `$00` state.
* Channel A (`/dev/tty1`) uses a **256-byte kernel RX ring** paired with the XR68M752's 64-byte hardware FIFO and Auto-RTS/CTS (`EFR = 0xD0`, `TCR = 0x4C`), so multi-line script pastes into the REPL are flow-controlled cleanly.

### 3.3 POSIX Filesystem, `os`, and `time` Modules

File I/O (`open()`) is backed directly by FUZIX POSIX file descriptors (`file_fuzix.c`) rather than MicroPython's embedded VFS layer, so paths resolve identically to `/bin/sh` and C programs:

* **`open(path, mode)`:** Supports `'r'`, `'w'`, `'a'`, `'x'`, `'r+'`, `'w+'`, `'a+'` (text and binary `'b'`), `read()`, `readline()`, `readlines()`, `write()`, `seek()`, `tell()`, `flush()`, and `with open(...) as f:` context managers.
* **`os` (`modos_fuzix.c`):** `getcwd()`, `chdir()`, `listdir()`, `mkdir()`, `rmdir()`, `remove()` / `unlink()`, `rename()`, `stat()`, `getenv()`, `system()`, `sync()`, `uname()`, and `sep`.
* **`time` (`modtime_fuzix.c`):** `time()`, `sleep()`, `sleep_ms()`, `sleep_us()`, `ticks_ms()`, `ticks_us()`, `ticks_add()`, `ticks_diff()`, and `localtime()` / `gmtime()` / `mktime()` synced to the FUZIX kernel clock (backed by the DS3231M RTC).
* **`socket` (`modsocket_fuzix.c`):** `socket(AF_INET, SOCK_STREAM|SOCK_DGRAM)`, `getaddrinfo()`, `connect()`, `bind()`, `listen()`, `accept()`, `send()`, `recv()`, `sendto()`, `recvfrom()`, and `close()` backed by `/dev/sock0`–`/dev/sock3` over NEO-MUX Channel 5 (active in any `tools/neo_term.py` pane `tty1`–`tty4` or on `/dev/tty5` while `neo_term.py` is attached on UART A).

### 3.4 Floating Point, Bank `$25` Math ROM & the `neo` Module

All Python `float` operations (`MICROPY_FLOAT_IMPL_FLOAT`, IEEE-754 single precision) and `math` module functions (`sqrt`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `atan2`, `exp`, `log`, `log2`, `log10`, `pow`, `fmod`, `modf`, `frexp`, `ldexp`, `floor`, `ceil`, `trunc`, `copysign`, `fabs`, `radians`, `degrees`) execute through `libm.a` and Flash Bank `$25` `Math_ROM.raw`.

The built-in `neo` module (`modneo_fuzix.c`) exposes runtime introspection and Teensy 4.1 HW FPU control:

```python
import neo, math

print(neo.mem_info())
# {'base_bank': 3, 'heap_total': 262144, 'heap_free': ..., 'heap_alloc': ...,
#  'phys_banks': (3, 4, 5, 6, 7, 8, 9, 10, 11, 12), 'code_banks': 6, 'ram_banks': 4}

print("Math ROM:", neo.math_rom_available(), "Teensy FPU:", neo.fpu_available())
prev = neo.fpu_mode()           # 0 = neo.FPU_SW, 1 = neo.FPU_HW
active = neo.fpu_mode(neo.FPU_HW)   # root-only; falls back cleanly to SW if Teensy absent
print("sin(1.0) =", math.sin(1.0), "active mode =", active)
neo.fpu_mode(prev)
```

`neo.fpu_mode()` and `/bin/fpu` share the same `$00:105F` mode byte, and the FUZIX kernel saves/restores `$00:1000..$00:105E` across 100 Hz preemption so concurrent Python and C processes never corrupt each other's math scratchpad.

### 3.5 Hardware Access (`machine` Module & FUZIX Safety Guard Rails)

The FUZIX `machine` module (`modmachine_fuzix.c`, `machine_pin_fuzix.c`, `machine_spi_neo.c`) preserves MicroPython's standard API while enforcing OS safety boundaries:

| API | Backing / Behavior under FUZIX | Privilege & Safety Guard Rails |
| :--- | :--- | :--- |
| `machine.freq([hz])` | Reports/updates nominal PHI2 Hz (`4000000` default) | Any user |
| `machine.unique_id()` | Returns `b'AIM65NEO'` | Any user |
| `machine.idle()` | Checks pending `SIGINT` and sleeps 1 ms (yields CPU) | Any user |
| `machine.reset()` | Raises `SystemExit` cleanly (exits Python, never reboots kernel) | Any user |
| `machine.RTC()` | Reads/writes DS3231M via POSIX `/dev/rtc` (`struct cmos_rtc`, `CMOS_RTC_BCD`) | Kernel `/dev/rtc` permissions (never touches UART B directly) |
| `machine.Pin(id, ...)` | 65C22 VIA `PA0..PA7` (`0..7`) & `PB0..PB7` (`8..15`); `IN`/`OUT`, `value()`, `on()`, `off()`, `toggle()` | **Root-only** (`geteuid() == 0`, else `EPERM`); `PA6` (SD Card Detect) is locked input-only (`ValueError` on `OUT` or write) |
| `machine.Signal(...)` | Wraps any `Pin` with optional `invert=True` | Inherits `Pin` root & `PA6` checks |
| `machine.SoftSPI(...)` | Bit-banged SPI over any VIA `Pin` trio (`sck`, `mosi`, `miso`) | Inherits `Pin` root & `PA6` checks |
| `machine.mem8` / `mem16` / `mem32` | 24-bit memory peek/poke with strict FUZIX address validator | Writes **refused** (`ValueError`) to Flash ROM (`$20..$27`), Bank `$00` kernel/DUART/VIA timer & IRQ regs, process header/stack (`$0000..$0FFF`), and any RAM bank not in `phys_banks[]`. Only VIA GPIO regs (`$00:A800`, `$A802`, `$A803`, `$A80F`) are writable by root. |

**Intentionally omitted in userland:** `machine.disable_irq()`, `machine.enable_irq()`, `machine.Timer`, and `Pin.irq()` are excluded so userland scripts can never execute `SEI`/`CLI` or alter the kernel's 65C22 VIA Timer 1 (100 Hz preemptive scheduler tick) or IRQ vectors.

### 3.6 Building & Verifying `/bin/python`

```bash
# Build libc/libm + /bin/python + build/fuzix_sd.img
make fuzix-python

# Full FUZIX build (kernel + Bank $27 Flash ROM + libc/libm + 73 binaries + /bin/python + fuzix_sd.img)
make fuzix

# Dual-boot SD image (Partition 1 = FAT16 SD-DOS, Partition 2 = FUZIX with /bin/python)
make dual-sd

# Run fast FUZIX MicroPython tests (Phase 1 GC, Phase 2 POSIX/pipes/REPL/SIGINT, Phase 3 machine HAL & multitasking)
pytest tests/test_fuzix_micropython.py -m "not slow" -v

# Run the full 31-test upstream MicroPython core & float parity suite on FUZIX
pytest tests/test_fuzix_micropython.py -v
```

### 3.7 Practical Examples on FUZIX

#### Example 1: Reading the DS3231M RTC and Driving VIA GPIO + `SoftSPI`

```python
import machine

rtc = machine.RTC()
print("Current RTC:", rtc.datetime())

led = machine.Pin("PB0", machine.Pin.OUT, value=0)
active_low = machine.Signal(machine.Pin("PB1", machine.Pin.OUT, value=1), invert=True)
led.on()
active_low.on()      # drives PB1 low

spi = machine.SoftSPI(
    baudrate=100000,
    sck=machine.Pin("PB2"),
    mosi=machine.Pin("PB3"),
    miso=machine.Pin("PB4"),
)
rx = bytearray(4)
spi.write_readinto(b"\x9F\x00\x00\x00", rx)
print("SPI RX:", rx)
```

#### Example 2: Concurrent Multitasking with Disjoint Multi-Bank Heaps

```sh
cat > /tmp/job.py << 'EOF'
import sys, math, time, neo
tag = int(sys.argv[1])
buf = bytearray(65536)
buf[0] = tag; buf[-1] = tag ^ 0xFF
time.sleep_ms(50)
print("job", tag, "banks=", neo.mem_info()["phys_banks"],
      "sqrt=", round(math.sqrt(tag * 2.0), 4),
      "ok=", buf[0] == tag and buf[-1] == (tag ^ 0xFF))
EOF
/bin/python /tmp/job.py 1 & /bin/python /tmp/job.py 2 & wait
```
