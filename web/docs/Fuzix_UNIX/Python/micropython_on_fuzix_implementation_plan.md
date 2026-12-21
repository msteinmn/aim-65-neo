# MicroPython on FUZIX 0.5 — Implementation Specification & Plan (AIM-65 NEO)

| | |
|---|---|
| **Document status** | Implementation Plan (Draft 1.0) |
| **Target OS** | FUZIX 0.5 on AIM-65 NEO (WDC W65C816S, 2 MiB SRAM, 512 KiB Flash) |
| **Target Binary** | `/bin/python` — Relocatable multi-bank FUZIX `0x80A8` executable (`a_hints` bit 7 set) |
| **Toolchain** | Calypsi 65816 (`--code-model=large --data-model=large -O1`), `fuzix/tools/build_userland.py` (`build_app_multibank`) |
| **Runtime Dependencies** | `fuzix/build/libc/libc.a`, `fuzix/build/libc/libm.a` (Bank `$25` `Math_ROM.raw` + Teensy 4.1 HW FPU) |
| **Baseline Reference** | Existing SD-DOS guest port `Python/` (`PYTHON.PGZ`, M0–M6 + F1/F2 complete) |

---

## 1. Executive Summary & Goals

With FUZIX 0.5 now supporting **multi-bank executables (>56 KiB, up to 16 logical 64 KiB banks)**, **far-pointer-aware POSIX syscalls**, **24-bit multi-bank signal dispatch (`__sig_dispatch`)**, and **preemption-safe Bank `$25` Shared Math ROM + Teensy 4.1 HW FPU (`libm.a`, `<math.h>`, `<neo_math.h>`, `/bin/fpu`)**, all kernel and runtime prerequisites are in place to port **MicroPython** from its standalone Monitor/SD-DOS PGZ guest (`PYTHON.PGZ`) into a native multitasking FUZIX userland binary (`/bin/python`).

Bringing MicroPython onto FUZIX delivers four major capabilities:

1. **Full POSIX Filesystem & Shell Integration:** Replaces SD-DOS FAT16's 4-file / 8.3-name / no-write-seek limits with FUZIX's 30-character filenames, arbitrary open file descriptors, full `"r+"`/`"w+"`/`"a+"` modes, seekable writes, stdin/stdout pipelines (`python script.py | grep ...`), `-c` one-liners, and script arguments (`sys.argv`).
2. **Preemptive Multitasking & Coexistence:** Runs alongside `/bin/sh`, editors (`vile`, `fleamacs`, `ed`), background jobs, and pipes across the 31-bank (1,984 KiB) SRAM pool without taking over the machine.
3. **Zero-Duplication Hardware-Accelerated Math:** Links directly against `fuzix/build/libc/libm.a`, routing all Python `float` `+`/`-`/`*`/`/` operators and `math.*` transcendentals through Flash Bank `$25` `Math_ROM.raw`—preemption-safe across 100 Hz VIA timer ticks and runtime-switchable to the Teensy 4.1 HW FPU via `/bin/fpu` or `neo.fpu_mode()`.
4. **Shared Upstream Core, Clean Port Separation:** Reuses the exact same `Python/micropython/` upstream tree, `Python/patches/calypsi-518.patch` (4-byte `REPR_B` alignment), `nlr_65816.s`, and `extmod/` sources without breaking `PYTHON.PGZ` under Monitor/SD-DOS.

---

## 2. Architectural Assessment: SD-DOS Guest vs. FUZIX Process

Moving MicroPython from a single-tasking SD-DOS PGZ guest (`$02:0000`) to a multi-bank FUZIX `0x80A8` process requires adapting **five hard hardware-ownership boundaries** so Python cooperates with the FUZIX kernel instead of colliding with it:

| Subsystem | SD-DOS Guest (`PYTHON.PGZ`) | FUZIX Multi-Bank Process (`/bin/python`) |
| :--- | :--- | :--- |
| **Memory & Heap** | Fixed physical banks: `$01` NearRAM, `$02` Code, `$03` 60 KiB C heap, `$10–$1D` split GC heap (~896 KiB) | Relocatable `0x80A8` multi-bank binary (up to 16 logical banks): Bank `0` (`$1010..$EFFF`) for base/C heap, `CodeBank1..K` for `farcode`/`cfar`, and `BssBank` (`zfar`) slices (`0x7FF0` B each via `MICROPY_GC_SPLIT_HEAP`) sized to leave banks free for `sh`/pipes |
| **Hardware Stack** | Bank `$00:0300–$0FFF` (`$0D00` = 3,328 B) | Bank `$00:0700–$0FFF` (**2,304 B**, shared with far-pointer syscall bounce buffers up to 512 B) — requires tightening `mp_stack_set_limit()` and auditing deep C stack frames |
| **Console & REPL** | Monitor `$00FF08`/`$00FF10` (`uart_putc`/`uart_poll`), manual LF->CRLF translation | POSIX `read(0)`/`write(1)` + `termios` raw mode when `isatty(0)` (restored on exit), `SIGINT` -> `mp_keyboard_interrupt()`, and clean stdin/stdout piping (`python -c`, `python script.py \| grep`) |
| **Filesystem (`os`/`open`)** | SD-DOS FAT16 stubs: 8.3 names, 4 open files max, no write-seek, no `+` modes | Native FUZIX POSIX VFS (`libc.a`): 30-char names, full `r+`/`w+`/`a+`, seekable writes, arbitrary FDs, real `os.stat`/`listdir`/`mkdir`/`rename`/`unlink`/`chdir` |
| **Math & FPU** | Custom `float32_mathrom.s` + `mphalport.c` Bank `$25` shims | Link `fuzix/build/libc/libm.a` directly — preemption-safe Math DP context switching and `neo.fpu_available()` / `neo.fpu_mode()` via `<neo_math.h>` with zero custom FP asm |
| **Timebase (CRITICAL)** | Polled VIA T1 free-run (`$FFFE`, IRQ disabled) | **FUZIX owns VIA T1 (100 Hz preemption IRQ)** — MicroPython MUST NOT touch VIA T1; implement `ticks_ms`/`sleep_ms`/`time` via FUZIX `times()` / `_pause()` / `time()` (with optional read-only VIA T2 sub-tick support later) |
| **IRQs & Timers (CRITICAL)** | Chains Monitor `IRQV4_FAR` (`$00:A4EA`) via `via_irq_isr.s` for `Pin.irq()` & `Timer` (VIA T2) | **Monitor is not running; FUZIX owns `$FFEE` IRQ.** `$00:A4EA` does not exist under FUZIX — disable `IRQV4_FAR` chaining in Phase 1 (defer `Pin.irq()`/`Timer` to a FUZIX signal/kernel-hook design) and do not expose userland `SEI` (`disable_irq`) |
| **Hardware GPIO & I2C** | Direct VIA `PA0–PB7`, `SoftSPI`, UART-B `I2C(0)` (SC18IM704), `RTC` | VIA `PA0–PA5`, `PA7`, `PB0–PB7` are unused by the FUZIX kernel, so `Pin`/`Signal`/`SoftSPI` can work directly (root-gated); `RTC` maps cleanly to FUZIX `time()`/`stime()` (or direct I2C when idle) |
| **Lifecycle (`neo` module)** | `neo.exit()` -> `RTL` to `SD>`; `neo.monitor()` -> `$00FF00` warm start; `CPLD_SHADOW` (`$00:A482`) | `sys.exit()` / `neo.exit()` -> POSIX `exit(code)` to `/bin/sh`; `neo.monitor()` & `$00:A482` Monitor shadows do not apply under FUZIX; `mem8/16/32` guard rails must protect Bank `$00` kernel and foreign process banks |
| **`fork()` / `NEO_MB_RELOC_CAP`** | N/A (single-tasking PGZ) | `execve()` streams unlimited 3-byte relocations from disk, so large MicroPython binaries load cleanly; `os.fork()` is omitted since `reloc_count > 1,344` and live pointers live in `zfar` GC banks |

---

## 3. Hard Constraints & Conflict Resolution

### 3.1 Bank `$00` Hardware Stack Budget (2,304 Bytes)

Under SD-DOS, MicroPython has `$0D00` (3,328 B) of Bank `$00` hardware stack. Under FUZIX, the isolated User Hardware Stack is **`$00:0700–$00:0FFF` (2,304 bytes)**, and far-pointer syscall wrappers in `libc.a` (`read`/`write` `tmp[256]`, `open`/`stat` `pbuf[128]`, `execve` `sbuf[512]`) allocate temporary bounce buffers on this same stack.

* **Resolution:**
  * Initialize `mp_stack_ctrl_init()` at `main()` entry and set `mp_stack_set_limit(1536)` (leaving **768 bytes of headroom** for `libc` far-pointer syscall bounce buffers and 64-byte signal delivery frames).
  * Keep `MICROPY_STACK_CHECK (1)` enabled so deep Python recursion raises `RuntimeError: maximum recursion depth exceeded` cleanly instead of underflowing into User DP (`$00:0600–$00:06FF`).
  * Ensure `gccollect.c` scans the Bank `$00` hardware stack from current `S` up to `mp_state_ctx.thread.stack_top` (saved in `main()`), plus Calypsi's callee-saved Direct Page registers (`$00:0608–$00:061F`).

### 3.2 Multi-Bank Memory Budget (Up to 16 Logical Banks)

FUZIX allocates up to 16 logical 64 KiB banks per executable out of `MAX_MAPS = 31` (1,984 KiB total user RAM). To leave ample banks for `/init`, `/bin/sh`, pipes, and concurrent commands, `/bin/python` should target **8–10 logical banks total (~512–640 KiB)**:

    Logical Bank 0      UserImage0 + UserBss0 ($1010..$EFFF, 56 KiB)
                        - crt0_libc.o, main(), libc.a, libm.a, small data, sbrk() C heap
    Logical Banks 1..K  CodeBank1..K ($0000..$FFEF, 64 KiB each, ~4-6 banks)
                        - MicroPython core py/, extmod/, port-fuzix/ (farcode, cfar, cdata, switch)
    Logical Banks K+1.. BssBank ($0000..$FFEF, 2-4 banks = 128-256 KiB)
                        - Zero-initialized zfar GC arena (0 bytes on disk)
                        - Divided into 0x7FF0-byte (32,752 B) slices via MICROPY_GC_SPLIT_HEAP
                          so 16-bit signed ptrdiff_t never overflows inside any slice

* **Disk & Load Impact:** Extra `zfar` GC banks occupy **zero bytes** on the SD card and are zeroed in RAM by `neo_exec_load_extra()`. Only the code/rodata banks (`~250–350 KiB`) are stored in `/bin/python` on `build/fuzix_sd.img` (which has ~15 MiB free).
* **4-Byte `REPR_B` Alignment:** Retain `MICROPY_OBJ_BASE_ALIGNMENT __attribute__((aligned(4)))` and `Python/patches/calypsi-518.patch` so all ROM/QSTR/module singletons satisfy `(ptr & 3) == 0` under `MICROPY_OBJ_REPR_B`.

### 3.3 VIA T1 Timebase & Interrupt Ownership

* **VIA T1 (`$00:A804–$00:A807`)** is strictly owned by the FUZIX kernel for the 100 Hz preemptive scheduler tick (`devices.c`). MicroPython's FUZIX port must **never** write `VIA_T1CL/T1CH/T1LL/T1LH`, `VIA_ACR` T1 bits, or `VIA_IER` T1 bits.
* **`IRQV4_FAR` (`$00:A4EA`)** belongs to the AIM-65 Monitor, which is not active under FUZIX. `via_irq_isr.s` and `via_irq_neo.c` are excluded from the FUZIX build.
* **`disable_irq()` / `enable_irq()`:** Userland processes under FUZIX must not hold `SEI` across Python code (doing so would stall the 100 Hz scheduler and DUART Rx). Set `MICROPY_PY_MACHINE_DISABLE_IRQ_ENABLE_IRQ (0)` on FUZIX.

---

## 4. Target Source Layout & Build Integration

Keep the existing SD-DOS port (`Python/port/`) untouched and add a dedicated FUZIX port directory that shares `Python/micropython/` and `Python/patches/`:

    Python/
      micropython/              # Shared upstream MicroPython v1.29.0 (unmodified + calypsi-518.patch)
      port/                     # Existing Monitor/SD-DOS PGZ port (unchanged)
      port-fuzix/               # NEW: FUZIX 0.5 multi-bank port
        mpconfigport.h          # FUZIX feature flags (POSIX VFS, libm.a, split heap, no VIA T1/IRQV4)
        qstrdefsport.h          # Port-specific QSTRs
        main.c                  # CLI (-c, script, argv), termios raw REPL, SIGINT handler, clean exit
        mphalport.c/.h          # POSIX read/write console, times()/_pause()/time() timebase
        gccollect.c             # Bank 0 stack ($0700..$0FFF) + Calypsi DP ($0608..$061F) GC root scan
        file_fuzix.c            # Native POSIX open/read/write/lseek/close file object (all modes + seek)
        modos_fuzix.c           # POSIX os module: listdir, stat, mkdir, rmdir, remove, rename, chdir, getcwd, getenv
        modmachine_fuzix.c      # Safe mem8/16/32 (Bank 0 kernel guard rails), RTC via time()/stime(), soft_reset
        modneo_fuzix.c          # FUZIX neo module: fpu_available(), fpu_mode(), sys_info(), mem_info(), exit()
        modtime_fuzix.c         # time.time(), ticks_ms(), ticks_us(), ticks_diff(), sleep(), sleep_ms()
        machine_pin_fuzix.c     # Optional Phase 3: VIA PA0-PA5/PA7/PB0-PB7 Pin + SoftSPI (root-gated)
    fuzix/tools/
      build_python.py           # Compiles py/ + extmod/ + port-fuzix/ and links via build_app_multibank(..., extra_libs=[libm.a])

### Key Build Rules
* Compile all C files with `--core=65816 --code-model=large --data-model=large -O1 --no-cross-call` (staying on `-O1` due to the Calypsi 5.19 `-O2` bit-7 test bug).
* Assemble `Python/port/nlr_65816.s` directly (reused unchanged; saves/restores 24-bit `PC-1`/`PBR`, `S`, and Calypsi `_Dp+8.._Dp+22`).
* Link with `build_userland.build_app_multibank("python", ..., extra_libs=[LIBM_A])` so `libm.a` precedes `libc.a`, routing all `_Float32Add`/`Sub`/`Mul`/`Div` and `<math.h>` calls straight to Bank `$25` `Math_ROM.raw`.
* Install `/bin/python` onto `build/fuzix_sd.img` via `fuzix/tools/mk_sdcard.py` (with an optional `--with-python` or automatic inclusion once built).

---

## 5. Subsystem Design Details

### 5.1 Console, REPL, `termios`, and `SIGINT` (`main.c`, `mphalport.c`)
* **Interactive TTY vs. Pipes:** Check `isatty(0)`.
  * When `isatty(0)` is true: save original `struct termios` via `tcgetattr(0, &orig_termios)`, enter raw/non-canonical mode (`~(ICANON | ECHO)`) for line editing while keeping `ISIG` (or handling `0x03` in `mp_hal_stdin_rx_chr`), and restore `orig_termios` on every exit path.
  * When `isatty(0)` is false (piped input or redirected script): skip `termios` and read/write cleanly via `read(0, ...)` / `write(1, ...)`.
* **CLI Interface:** Support standard Unix invocation:
  * `python` — interactive REPL (or execute stdin if piped)
  * `python -c "expr"` — evaluate command string and exit
  * `python script.py [arg1 arg2 ...]` — execute file with `sys.argv` populated
* **`SIGINT` (`Ctrl-C`):** Install a `signal(SIGINT, on_sigint)` handler (handled safely across extra `farcode` banks by `libc`'s `__sig_dispatch`) that calls `mp_sched_keyboard_interrupt()`.

### 5.2 POSIX Filesystem (`file_fuzix.c`, `modos_fuzix.c`)
* Replace SD-DOS's 4-slot `file_neo.c` with thin wrappers over FUZIX `libc.a` `open()`, `read()`, `write()`, `lseek()`, `close()`, `fstat()`.
* Supports all standard modes (`"r"`, `"rb"`, `"w"`, `"wb"`, `"a"`, `"ab"`, `"r+"`, `"w+"`, `"a+"`), `f.seek()` on both read and write streams, and 30-character filenames.
* `os` module maps directly to FUZIX `opendir()`/`readdir()`/`closedir()`, `stat()`, `mkdir()`, `rmdir()`, `unlink()`, `rename()`, `chdir()`, `getcwd()`, and `getenv()`.

### 5.3 Timebase (`modtime_fuzix.c`, `mphalport.c`)
* `mp_hal_ticks_ms()`: Reads FUZIX kernel tick counter via `times(&tms)` (100 Hz = 10 ms resolution, monotonic 32-bit `clock_t * 10`).
* `mp_hal_delay_ms(ms)`: Uses FUZIX `_pause()` in 100 ms / 10 ms increments (yielding the CPU to other processes instead of busy-waiting!), draining `mp_handle_pending(true)` between slices.
* `time.time()` & `machine.RTC`: Backed directly by FUZIX `time()` / `stime()` (already synced to the DS3231M hardware RTC at boot by `neo_rtc_sync_tod()`).

### 5.4 Floating Point & Teensy 4.1 HW FPU (`libm.a`, `modneo_fuzix.c`)
* `MICROPY_FLOAT_IMPL (MICROPY_FLOAT_IMPL_FLOAT)` — 32-bit IEEE-754 binary32.
* `libm.a` provides both `<math.h>` (`sinf`, `cosf`, `tanf`, `sqrtf`, `expf`, `logf`, `log10f`, `atanf`, `atan2f`, `powf`, `floorf`, `ceilf`, `fmodf`, `fabsf`, etc.) and Calypsi `_Float32Add`/`Sub`/`Mul`/`Div` overrides—so `Python/port/float32_mathrom.s` is not even needed on FUZIX.
* `neo.fpu_available()` -> calls `neo_fpu_available()` (`<neo_math.h>`).
* `neo.fpu_mode([mode])` -> calls `neo_fpu_get_mode()` / `neo_fpu_set_mode()` (falls back cleanly to `0` SW if Teensy absent; root-gated for writes).

### 5.5 `machine` & `neo` Guard Rails on FUZIX
* **`machine.mem8/16/32`:** Refuse writes to Bank `$00` kernel (`$00:0000–$00:9FFF`, `$00:B000–$00:FFFF`), Bank `$00` Math DP (`$00:1000–$00:105F`), and Bank `$00` kernel-owned I/O (`$00:A0E0–$00:A0E4` SD CPLD, `$00:A804–$00:A807` VIA T1, `$00:A900–$00:A907` DUART Ch A).
* **`neo` module:** Exposes `fpu_available()`, `fpu_mode([mode])`, `mem_info()`, `sys_info()` (via `uname()`), and `exit([code])`. Omits SD-DOS-only `neo.monitor()`, `neo.sd_media_changed()`, and `$00:A482` `CPLD_SHADOW` calls.

---

## 6. Phased Implementation Plan

### Phase 0: Math ROM Wrap-Up (Pre-Flight, 0.5 day)
Before starting MicroPython, close the four small wrap-up items from the Math ROM integration:
1. Check/enable `-DBUILD_LIBM` float formatting (`printf("%f")`) in `fuzix/tools/build_libc.py` (or verify `vfprintf.c` + `_fnum` footprint) and ensure `make fuzix` depends on `math-rom` so `/usr/include/math_syms.inc` is always present after `make clean`.
2. Rebuild all 72 userland binaries (`build_userland.py --batch`) and `build/fuzix_sd.img` against the updated `libc.a` (with `__sig_dispatch`).
3. Run the full regression gate (`pytest tests/test_math_rom*.py tests/test_fuzix_*.py`).

### Phase 1: Minimal Multi-Bank `/bin/python` Bring-Up (REPL, `-c`, `libm.a`, GC) (2–3 days)
* Create `Python/port-fuzix/` (`mpconfigport.h`, `main.c`, `mphalport.c`, `gccollect.c`, `modtime_fuzix.c`, `modneo_fuzix.c`).
* Create `fuzix/tools/build_python.py` to generate QSTRs (`makemoduledefs.py` / `makeqstrdata.py`), compile `py/` + `port-fuzix/`, and link via `build_app_multibank(..., extra_libs=[LIBM_A])`.
* Verify exact bank count (`CodeBank1..K` + `BssBank` GC slices) and confirm `mp_stack_set_limit(1536)` + `gccollect.c` Bank `$00` stack scanning pass GC stress tests.
* **Exit Gate:** `python -c "import math; print(round(math.sin(1.0)**2 + math.cos(1.0)**2, 5))"` and interactive REPL work under FUZIX in both SW and Teensy HW FPU modes.

### Phase 2: Full POSIX Filesystem (`open`, `os`), Pipelines & `SIGINT` (1–2 days)
* Implement `file_fuzix.c` (full POSIX modes including `"r+"`/`"w+"`/`"a+"` and write-seek) and `modos_fuzix.c` (`listdir`, `stat`, `mkdir`, `rmdir`, `remove`, `rename`, `chdir`, `getcwd`, `getenv`).
* Wire `termios` raw mode (restored on exit) and `SIGINT` -> `mp_sched_keyboard_interrupt()` via `__sig_dispatch`.
* **Exit Gate:** Script execution (`python /tmp/test.py arg1`), shell pipelines (`echo "print(6*7)" | python | cat`), file read/write/append/seek, and `Ctrl-C` loop interruption all pass.

### Phase 3: Hardware `machine` Module (`Pin`, `Signal`, `SoftSPI`, `RTC`, `mem8/16/32`) & Concurrency (1–2 days)
* Add `modmachine_fuzix.c` (FUZIX-safe `mem8/16/32` guard rails, `RTC` via `time()`/`stime()`, `soft_reset()`) and root-gated `machine_pin_fuzix.c` (`PA0–PA5`, `PA7`, `PB0–PB7`, `Signal`, `SoftSPI`).
* Add `tests/test_fuzix_python.py` covering:
  1. Core Python 3, `mpz` big ints, exceptions (`nlr_65816.s`), GC stress across split `zfar` banks, and recursion-depth stack check.
  2. `math` module + `float` operators in both SW and Teensy HW FPU modes (`neo.fpu_mode()` + `/bin/fpu`).
  3. POSIX file I/O (`r/w/a/r+`, seek, `os` directory ops) and Unix pipelines (`python | grep`).
  4. Concurrent multitasking: two `/bin/python` processes (or `python` + `/bin/mathstress`) running simultaneously under 100 Hz VIA preemption with zero Math DP or GC corruption.
  5. Interactive REPL + `Ctrl-C` (`SIGINT`) recovery.
* **Exit Gate:** `tests/test_fuzix_python.py` 100% pass + zero regressions across `tests/test_fuzix_*.py` and `tests/test_python_*.py`.

### Phase 4: Packaging & Documentation (0.5 day)
* Add `make fuzix-python` target (and include `/bin/python` in `build/fuzix_sd.img` / `build/dual_sd.img`).
* Add **Chapter 3: MicroPython v1.29.0 on FUZIX** to `web/docs/Fuzix-Programmers-Manual.md` and update `web/docs/fuzix/Fuzix-userland.md` and `web/docs/fuzix/Fuzix-AIM-65-NEO.md`.

---

## 7. Acceptance Criteria

| Criterion | Verification Method | Requirement |
| :--- | :--- | :--- |
| **Multi-Bank Load & Footprint** | `build_python.py` + `execve()` in FUZIX | <= 12 logical banks total (leaving >= 19 banks free for `sh`/pipes/2nd process); `zfar` GC heap >= 128 KiB |
| **Bank 0 Stack Safety** | Deep recursion + file I/O stress | `RuntimeError` raised cleanly before `$00:0700` underflow; zero User DP (`$00:0600`) corruption |
| **Preemption & Math ROM Parity** | Concurrent `python` + `mathstress` @ 100 Hz (SW & HW FPU) | 0 corrupted float results; `neo.fpu_mode()` and `/bin/fpu` interoperate seamlessly |
| **POSIX I/O & Pipes** | `test_fuzix_python.py` | `open()` (`r/w/a/r+/w+`), `seek()`, `os.*`, `sys.argv`, `-c`, and `python \| grep` all pass |
| **REPL & `SIGINT` Recovery** | Interactive `test_fuzix_python.py` | `termios` restored cleanly on exit; `Ctrl-C` interrupts tight loops and returns to `>>>` |
| **SD-DOS Parity** | `tests/test_python_machine_m*.py` | Zero regressions in `PYTHON.PGZ` under Monitor/SD-DOS |