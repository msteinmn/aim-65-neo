# Go-NEO on FUZIX 0.5 — Programmer's Manual

`/bin/go` is the native **WDC 65C816** Go bytecode Virtual Machine for **FUZIX 0.5** on the AIM-65 NEO. It executes the exact same compact `.GOZ` register-bytecode binaries produced by the host `gozc` compiler for SD-DOS (`/BIN/GO.PGZ`), while integrating cleanly with FUZIX's preemptive multitasking kernel, 2 MiB bank allocator (`MB81`), POSIX filesystem, Unix pipelines, and shared Flash Bank `$25` Math ROM / Teensy 4.1 HW FPU.

---

## 1. Quick Start

### 1.1 Compile on macOS / Linux (`gozc`)

Write a standard `package main` Go source file (e.g., `hello.go`):

```go
package main

func worker(ch chan int, base int) {
    for i := 1; i <= 3; i++ {
        ch <- base + i
    }
}

func main() {
    ch := make(chan int, 4)
    go worker(ch, 10)
    go worker(ch, 20)
    sum := 0
    for i := 0; i < 6; i++ {
        sum = sum + <-ch
    }
    println("SUM:", sum)
}
```

Compile to `.GOZ` bytecode and verify on the host before transferring to FUZIX:

```bash
# Build gozc, host C VM, and SD-DOS GO.PGZ (from repo root)
make go-vm

# Compile Go source to portable .GOZ bytecode
./go_neo/build/phase2/gozc -o hello.goz hello.go

# Optional: inspect disassembly and verify against standard Go and host C VM
./go_neo/build/phase2/gozc -disasm hello.goz
go run hello.go
./go_neo/build/phase2/goz_vm_host hello.goz
```

### 1.2 Run on FUZIX 0.5

Copy `hello.goz` onto the FUZIX filesystem (via SD card, `dosread` from a FAT16 partition, or NEO-MUX transfer) and run it with `/bin/go`:

```text
$ go hello.goz
SUM: 102
$ go hello.goz > /tmp/result.txt
$ cat /tmp/result.txt | wc -l
1
```

---

## 2. Command-Line Usage & Exit Codes

```text
go [-trace] [-cvm] <file.goz>
```

| Flag / Argument | Description |
| :--- | :--- |
| `<file.goz>` | Path to a compiled `.GOZ` bytecode file (up to 65,535 bytes). Standard FUZIX mixed-case, relative, or absolute paths are supported. |
| `-cvm` | Force execution through the portable Calypsi C interpreter loop instead of the default 65C816 assembly fast path (`vm_asm_fuzix.s`). Useful for A/B differential debugging and benchmarking. |
| `-trace` | Print per-instruction `[TRACE sp=... ip=... op=...]` diagnostics to `stderr` (automatically selects the C interpreter loop). |

### Exit Codes

| Exit Code | Meaning |
| :---: | :--- |
| `0` | Normal termination (`OP_HALT` or return from `main`). All open Go files are closed and `stdout` is flushed. |
| `1` | CLI usage error or `<file.goz>` could not be opened. |
| `2` | `MB81` extra RAM banks unavailable, I/O error reading `<file.goz>`, or file exceeds the 64 KiB limit. |
| `3` | Invalid `.GOZ` header, bad magic (`GOZ\0`), or malformed bytecode table. |
| `4` | Unhandled runtime error (e.g., unrecovered `panic`, channel deadlock, failed non-comma-ok type assertion, or unknown opcode). |

---

## 3. Architecture & `MB81` Multi-Bank Memory Layout

FUZIX allocates every `/bin/go` process dynamically from the kernel's 31-bank (`1,984 KiB`) free pool (`pfree[]`) using the **`MB81(code+1, bss+0, ram+6)`** multi-bank binary format (`59,157` bytes on disk, `1,125` cross-bank relocations).

Each running `/bin/go` instance owns **8 physical 64 KiB SRAM banks** (`512 KiB` total), allowing up to **3 concurrent `/bin/go` processes** simultaneously alongside FUZIX shells and utilities:

| Logical Role | Bank Slot | Size | Purpose |
| :--- | :--- | :---: | :--- |
| Base Code + Data + Stack | Bank 0 (`u_page`) | 64 KiB | `crt0_libc.s`, `main_fuzix.c`, `goz_vm.c` runtime tables (`g_vm`), Bank-0 I/O bounce buffers, Calypsi Direct Page (`D = $0600`), C stack, `struct fuzix_mb_info` (`$0000`) |
| Extra Code Bank | `code_extra[0]` | 64 KiB | `vm_asm_fuzix.s` (`farcode`), `maps.c`, `libm.a` / `libc.a` routines |
| Bytecode Bank | `ram_extra[0]` | 64 KiB | Loaded `.GOZ` file (`0..65,535 B`), streamed from disk via a 512 B Bank-0 staging buffer |
| Goroutine Frame Bank | `ram_extra[1]` | 64 KiB | Active goroutine call stacks: **8 goroutines x 16 frames x 256 B = 32 KiB**, placed at `$1000..$8FFF` |
| BiBOP GC Heap Banks | `ram_extra[2..5]` | 256 KiB | **64 x 4 KiB** segregated size-class heap pages (16 B – 4,096 B). **Non-contiguous safe** — the 4 physical banks need not be adjacent in SRAM. |

### Non-Contiguous Heap Handle Translation

Because FUZIX's `pfree[]` allocator hands out physical banks in arbitrary order, `/bin/go` never assumes its 4 heap banks are contiguous (unlike SD-DOS, which hardcodes `$08:0000–$0B:FFFF`). Instead:

1. Virtual heap handles span `0x00001000 .. 0x00040FFF` (`off = handle - 0x1000`).
2. Bank index `(off >> 16) & 3` selects one of the 4 physical bank IDs recorded in `vm->heap_phys_bank[0..3]` (mirrored into 4 words of Bank-0 Direct Page scratch inside `vm_asm_fuzix.s`).
3. The 24-bit physical address is formed in O(1) time as `(heap_phys_bank[(off >> 16) & 3] << 16) | (off & 0xFFFF)`.

Because every allocation is strictly bounded inside a single 4 KiB BiBOP page, no object ever crosses a 64 KiB bank boundary.

### Bank-0 Bounce Buffers for POSIX Syscalls

FUZIX's kernel `_uget` / `_uput` helpers copy user memory from the process's primary Bank 0 (`u_page`). Whenever `/bin/go` loads `.GOZ` bytecode into `ram_extra[0]` or executes `"os"` file reads/writes targeting BiBOP heap buffers in `ram_extra[2..5]`, the runtime automatically stages data in 512-byte chunks through a Bank-0 bounce buffer (`g_load_chunk` / `g_fuzix_io_bounce`) and `memcpy`s across banks in user space.

---

## 4. Two-Layer Preemption & Concurrency Model

A key architectural difference between **SD-DOS** and **FUZIX 0.5** is how goroutine preemption interacts with the system's hardware timers.

Under SD-DOS, there is no operating system kernel, so `/BIN/GO.PGZ` programs the 65C22 VIA Timer 1 directly (~8.2 ms quantum) and chains an interrupt handler onto `IRQV4_FAR` (`$00:A4EA`) to set a flag at `$00:B000`. Under FUZIX, the kernel exclusively owns VIA Timer 1 (100 Hz system tick) and Bank `$00` RAM (`$00:B000` is kernel memory). Touching hardware timers or IRQ vectors from a user process would corrupt the OS scheduler.

`/bin/go` solves this with a clean **two-layer preemption architecture**:

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ Layer 1: FUZIX Kernel Preemptive Multitasking (Hardware VIA Timer 1)    │
│   100 Hz IRQ preempts entire processes (/bin/go, /bin/sh, /bin/python)  │
│   tricks.s saves/restores A/X/Y/D/DBR/S/P + Math ROM DP ($00:1000-$105E)│
├─────────────────────────────────────────────────────────────────────────┤
│ Layer 2: Go VM Goroutine Preemption (Inside /bin/go, Zero Kernel Touch) │
│   Lightweight green threads (up to 8 goroutines sharing 1 process heap) │
│   - Cooperative yields: OP_CHAN_SEND, OP_CHAN_RECV, OP_GO_EXIT          │
│   - Preemptive yields: Deterministic VM quantum counter on loop/call    │
│     safepoints (dp_preempt = 64 in ASM / GOZ_PREEMPT_QUANTUM = 128 in C)│
└─────────────────────────────────────────────────────────────────────────┘
```

### How VM-Internal Goroutine Preemption Works

1. **Zero Overhead for Single-Goroutine Programs:**
   * At startup, only goroutine `0` (`main`) is runnable, so the preemption counter is disabled (`g_preempt_reload = 0`, `dp_preempt = 0`).
   * In `vm_asm_fuzix.s`, `OP_JMP`, `OP_JZ`/`OP_JNZ` (when taken), and `OP_CALL` execute a single `lda 0x18; beq done` fast check — incurring zero scheduler calls while only one goroutine exists.
2. **Lazy Activation on `go func(...)` (`OP_GO`):**
   * The moment `OP_GO` spawns a second goroutine, `goz_preempt_set_enabled(1)` arms the quantum reload (`g_preempt_reload = 64` in the ASM fast path; `g_soft_preempt_on = 1` with `GOZ_PREEMPT_QUANTUM = 128` in the C interpreter).
   * In the ASM fast path (`vm_asm_fuzix.s`), every taken branch (`OP_JMP`, `OP_JZ`, `OP_JNZ`) and function call (`OP_CALL`) decrements `dp_preempt` (`D + $18`).
   * When `dp_preempt` reaches `0`, the VM branches cleanly to `op_sched_yield`, which invokes `OP_YIELD` (`goz_sched_op`) at a safe instruction boundary, runs round-robin `sched_pick_next()`, switches the active goroutine frame offset (`dp_foff`) and bytecode IP (`Y`), and reloads `dp_preempt = 64`.
3. **Automatic Disarm on Exit (`OP_GO_EXIT`):**
   * When worker goroutines finish and the number of live goroutines drops back to `<= 1`, `OP_GO_EXIT` calls `goz_preempt_set_enabled(0)` (`g_preempt_reload = 0`), restoring zero-overhead single-goroutine execution.

### Why Instruction-Quantum Preemption Beats OS Processes or `SIGALRM` for Goroutines

| Approach | RAM per Goroutine | Granularity | Determinism | Kernel Coupling |
| :--- | :---: | :---: | :---: | :--- |
| **VM Instruction Quantum (Used)** | **4 KiB** (16 frames inside `ram_extra[1]`) | ~64 branches / 128 ops (~sub-ms) | **100% deterministic** | None (100% user-space) |
| FUZIX `fork()` per goroutine | 512 KiB (8 banks; max 3 procs) | 10 ms kernel tick | Non-deterministic | Heavy IPC / no shared heap |
| POSIX `alarm()` / `SIGALRM` | 4 KiB | 1,000 ms (too coarse) | Timing-dependent | Signal handler reentrancy |

Tight CPU-bound spin loops (such as `p8_41_preempt_spin.go`) preempt reliably and deterministically under both the ASM fast path and `-cvm`, while FUZIX simultaneously preempts `/bin/go` fairly against every other process and TTY on the machine.

### Comparison: SD-DOS vs. FUZIX Preemption

| Property | SD-DOS (`/BIN/GO.PGZ`) | FUZIX 0.5 (`/bin/go`) |
| :--- | :--- | :--- |
| Hardware Timer Ownership | Owned by Go VM (VIA Timer 1, 8.2 ms) | Owned by FUZIX Kernel (100 Hz OS tick) |
| Goroutine Preemption Trigger | VIA Timer 1 ISR (`$00:B002` -> `$00:B000`) | Deterministic VM quantum (`dp_preempt = 64` ASM / `128` C) |
| Single-Goroutine Overhead | Masked Timer 1 (0 IRQs) | `dp_preempt = 0` (0 yields) |
| Multi-Process Multitasking | Single-tasking (Monitor/SD-DOS) | Full Unix multitasking across 31 banks & NEO-MUX TTYs |

---

## 5. 65C816 Assembly Fast Path (`vm_asm_fuzix.s`) & Benchmarks

By default, `/bin/go` executes hot bytecode through `go_neo/vm/vm_asm_fuzix.s` — a FUZIX-safe redesign of the SD-DOS assembly engine.

### Why `vm_asm_fuzix.s` Differs from SD-DOS `vm_asm.s`

Under SD-DOS, `vm_asm.s` repoints the 65C816 Direct Page register `D` across `$2000..$9F00` in Bank `$00`. Under FUZIX, moving `D` away from Calypsi's user Direct Page (`$0600`) would violate the FUZIX userland ABI and risk clobbering kernel-expected Bank-0 state. `vm_asm_fuzix.s` keeps **`D` strictly untouched at `$0600`**:

* **`D = $0600` (Preserved):** Saves `D+$00..D+$1F` into `g_calypsi_dp_save` on entry and restores those 32 bytes before every C trampoline (`goz_vm_slow_op`, `goz_vm_sched_op`) and on exit.
* **`DBR = ram_extra[1]` (Frame Bank):** Active call frames live at `$1000..$8FFF` inside `ram_extra[1]`, accessed via 16-bit indexed instructions (`lda 0x1000,x` / `sta 0x1000,x`) where `X = dp_foff | slot_offset`.
* **Indirect-Long Bytecode Fetch:** `Y` holds the 0-based bytecode IP, fetched via `lda [0x00],y` using the 24-bit pointer to `ram_extra[0]` stored at `D+$00..D+$02`.
* **Inline Hot Opcodes:** Dispatch, `LOAD_I16`, `LOAD_CONST`, `MOV32`, `JMP`/`JZ`/`JNZ`, 32-bit `ADD`/`SUB`, `CALL`/`RET`, non-contiguous 4-bank heap `LOAD32`/`STORE32`/`LOAD8`/`STORE8`, address arithmetic (`FIELD_ADDR`, `INDEX_ADDR1`, `INDEX_ADDR4`), and direct `JSL` calls into Bank `$25` Math ROM all execute in native 16-bit 65C816 assembly.

### Measured A/B Benchmark Results (`-cvm` vs. `vm_asm_fuzix.s`)

Measured end-to-end inside the AIM-65 NEO 65C816 FUZIX simulator (`tests/test_fuzix_go_suite.py::test_fuzix_go_phase4_asm_vs_cvm_benchmark`). Every `/bin/go` invocation includes ~6.65M fixed FUZIX `exec` + `MB81` relocation + 6-bank zero-fill steps; subtracting that baseline shows pure VM execution speedup:

| Benchmark | Total C Steps (`-cvm`) | Total ASM Steps (Default) | Net C VM Steps | Net ASM VM Steps | Pure VM Speedup |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `02_rec_fib.go` (`fib(15)`) | 20,205,057 | 7,340,545 | ~13.56M | ~0.69M | **~19.6x** |
| `p8_41_preempt_spin.go` | 8,180,737 | 6,838,785 | ~1.53M | ~0.19M | **~8.1x** |
| `02_sort.go` | 7,144,961 | 6,774,785 | ~0.49M | ~0.12M | **~4.0x** |
| `01_fib.go` | 6,864,897 | 6,698,497 | ~0.21M | ~0.05M | **~4.2x** |
| `05_chan.go` | 6,810,625 | 6,746,625 | ~0.16M | ~0.10M | **~1.6x** |

---

## 6. Shared Bank `$25` Math ROM & Teensy 4.1 HW FPU

All 32-bit integer `MUL`/`DIV`/`MOD`/`CMP` and IEEE-754 `float32` operations (`ADD`, `SUB`, `MUL`, `DIV`, `CMP`, `int32 <-> float32`) route directly to Flash Bank `$25` (`Math_ROM.raw`, `$25:0000–$25:002F`):

* **Preemption Safety:** FUZIX's context switcher (`platform-neo/tricks.s`) saves and restores `$00:1000–$00:105E` per process, so concurrent `/bin/go`, `/bin/python`, `/bin/fort`, and C programs can all invoke Bank `$25` simultaneously without corrupting each other's math registers.
* **Zero-Recompile Teensy 4.1 HW FPU Acceleration:** Toggle hardware floating point at runtime via `/bin/fpu`:

```text
$ fpu status
Math ROM mode: SW (65C816) | Teensy FPU: present ($00:A840)
$ fpu on
Math ROM mode set to: HW (Teensy 4.1 FPU)
$ go float_bench.goz
$ fpu run hw /bin/go float_bench.goz
```

All 5 float32 edge-case fixtures (`04_float32.go`, `p8_09_f32_neg_zero.go`, `p8_10_f32_casts.go`, `p8_11_f32_compare.go`, `p8_12_f32_newton_sqrt.go`) produce identical results under both SW Math ROM and Teensy HW FPU modes.

---

## 7. POSIX `"os"` File I/O, Pipes & Redirection

Standard Go `"os"` and `"io"` calls compile to opcodes `0x89` and `0x90–0x9A` and map directly onto FUZIX POSIX system calls (`open`, `read`, `write`, `close`, `unlink`, `rename`, `mkdir`, `chdir`, `getcwd`):

* **Mixed-Case Unix Paths:** Unlike FAT16 SD-DOS (8.3 uppercase), FUZIX supports mixed-case filenames, deep subdirectories, relative paths, and absolute paths (e.g., `/tmp/sensor_log.txt`, `Data/Report.csv`).
* **Up to 8 Concurrent Open Files:** `GOZ_MAX_FILES` is raised to **8** on FUZIX (compared to 4 on SD-DOS). Any files still open when `main` returns are closed automatically.
* **Portable Open Flags:** `os.Open`, `os.Create`, and `os.OpenFile` support `os.O_RDONLY`, `os.O_WRONLY`, `os.O_CREATE`, `os.O_TRUNC`, and `os.O_APPEND`. (To preserve 100% `.GOZ` binary portability with SD-DOS, `gozc` rejects `os.O_RDWR` at compile time.)
* **`errno` Error Mapping & `io.EOF`:** Failed operations return standard Go `error` values (`err != nil`, `err.Error()`) mapped from FUZIX `errno` (`ENOENT`, `EACCES`, `EEXIST`, `EISDIR`, `ENOTDIR`, `EBADF`, `ENOSPC`, `EROFS`). End-of-stream returns the singleton `io.EOF` handle.
* **Unix Pipelines & Redirection:** `print(...)` and `println(...)` write to `stdout`, which is flushed cleanly on exit so shell redirection (`go app.goz > out.txt`) and pipes (`go app.goz | wc -l`, `go app.goz | sort`) work identically to native C utilities.

### Example: POSIX File I/O with `defer f.Close()`

```go
package main

import (
    "io"
    "os"
)

func writeLog(path string, text string) error {
    f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0644)
    if err != nil {
        return err
    }
    defer f.Close()
    _, err = f.WriteString(text)
    return err
}

func main() {
    _ = os.Mkdir("/tmp/go_demo", 0755)
    _ = writeLog("/tmp/go_demo/App.log", "started\n")
    _ = writeLog("/tmp/go_demo/App.log", "done\n")

    f, err := os.Open("/tmp/go_demo/App.log")
    if err != nil {
        println("ERR:", err.Error())
        return
    }
    defer f.Close()

    buf := make([]byte, 32)
    for {
        n, rerr := f.Read(buf)
        if n > 0 {
            print(string(buf[:n]))
        }
        if rerr == io.EOF {
            break
        }
        if rerr != nil {
            println("READ ERR:", rerr.Error())
            break
        }
    }
}
```

---

## 8. Supported Language Subset & Runtime Limits

### Supported Go Features
* **Types & Control Flow:** `int` (32-bit signed), `float32`, `bool`, `string`, `byte`, fixed arrays, slices (`make([]T, n)`, sub-slicing `s[lo:hi]`), structs, pointers, `if`/`else`, `for`, `switch`, recursion, multiple return values.
* **Concurrency:** `go` goroutines, buffered & unbuffered `chan` channels, cooperative channel blocking/wake-up, and deterministic quantum preemption.
* **Higher-Level Constructs:** Open-addressing hash `map`s (`int` and `string` keys), closures capturing mutable free variables, interfaces, dynamic method dispatch, type assertions (`v, ok := x.(T)`), `defer`, `panic`, and `recover`.
* **Garbage Collection:** Precise stop-the-world BiBOP mark-and-sweep GC scanning all live and blocked goroutine stacks via compiler-emitted 64-bit `ptrMask` bitmaps.

### Runtime Limits (`/bin/go` on FUZIX 0.5)

| Resource | Limit | Notes |
| :--- | :--- | :--- |
| `/bin/go` binary size | **59,157 B** | `MB81(code+1, bss+0, ram+6)`, 1,125 relocations |
| Total SRAM per `/bin/go` process | **8 banks (512 KiB)** | Released cleanly back to `pfree[]` on exit |
| Max `.GOZ` file size | **64 KiB (65,535 B)** | Streamed into `ram_extra[0]` |
| Local slots per function frame | **60 slots (240 B)** | 4 bytes/slot (`$10–$FC`); split large functions into helpers if exceeded |
| Max functions / constants / frames | **128 / 256 / 128** | `GOZ_MAX_FUNCS`, `GOZ_MAX_CONSTS`, `GOZ_MAX_FRAMES` |
| Concurrent goroutines | **8** (16 frames each) | `GOZ_MAX_GOROUTINES = 8` |
| Channels / Maps / Defers | **16 / 32 / 32** | `GOZ_MAX_CHANS`, `GOZ_MAX_MAPS`, `GOZ_MAX_DEFERS` |
| BiBOP GC Heap | **256 KiB** (max 4,096 B/obj) | 64 x 4 KiB pages across `ram_extra[2..5]` (non-contiguous safe) |
| Concurrent open files (`*os.File`) | **8** | `GOZ_MAX_FILES = 8` on FUZIX (`4` on SD-DOS); `os.ReadFile` max 4,096 B |

---

## 9. Building & Verification

```bash
# Build gozc compiler + host C VM + SD-DOS GO.PGZ
make go-vm

# Rebuild only FUZIX /bin/go (fast iteration)
.venv/bin/python3 fuzix/tools/build_userland.py --batch go

# Rebuild FUZIX man corpus and SD card image with /bin/go and man1/go.1
make -C fuzix PYTHON=../.venv/bin/python3 userland man sd

# Run the FUZIX Go verification suites:
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_go.py           # Phase 1 core corpus + bank leak check
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_go_phase2.py    # Phase 2 concurrency, GC, preemption, maps/closures/iface/defer
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_go_suite.py     # Full 58-fixture 3-way suite + POSIX I/O + pipes + SW/HW FPU + ASM bench
```

### Related Documentation
* FUZIX Go VM Design Specification: [`fuzix_GO_VM_specification.md`](fuzix_GO_VM_specification.md)
* SD-DOS Go User Guide: [`../../Go/Go_User_Guide.md`](../../Go/Go_User_Guide.md)
* Go-NEO Architecture & ISA Specification: [`../../Go/Go_Specification.md`](../../Go/Go_Specification.md)
* Go-NEO Source README: [`../../../../go_neo/README.md`](../../../../go_neo/README.md)
* On-system manual page: `man go` (`fuzix/man/src/man1/go.1`)
