# Go-NEO VM on FUZIX 0.5 — Implementation Specification & Phased Plan

## 1. Executive Summary & Design Goals

Porting the Go VM (`go_neo/`) to **FUZIX 0.5** delivers a native multi-bank **`/bin/go`** executable (`MB81` `0x80A8` format) built with Calypsi 65816 (`--code-model=large --data-model=large -O1`) and linked against FUZIX `libm.a` and `libc.a`.

### Core Design Principles

* **100% `.GOZ` Binary Compatibility:** Every `.GOZ` file compiled by `gozc` on macOS runs unmodified on both `/BIN/GO.PGZ` (SD-DOS) and `/bin/go` (FUZIX), requiring zero changes to `gozc` for core bring-up.
* **Single Shared VM Codebase:** Keep `go_neo/vm/` as the single source of truth by isolating OS-specific hooks (bank allocation, `.GOZ` loading, preemption, console/file I/O) behind a thin OS HAL (`goz_os.h`), following the same pattern as `src/cmd/fort/` across Host, SD-DOS, and FUZIX.
* **Kernel-Safe Execution:** Eliminate all direct Bank `$00` RAM/I/O assumptions (`$00:2000–$00:9FFF`, `$00:B000`, VIA Timer 1, `IRQV4_FAR`) so `/bin/go` coexists safely with FUZIX multitasking, pipes, redirection, and `fork`/`exec`.
* **Preemption-Safe Math ROM & Teensy HW FPU:** Route `int32` mul/div/mod and `float32` math through FUZIX `libm.a` and Flash Bank `$25`, inheriting `tricks.s` `$00:1000–$00:105E` context saving and `/bin/fpu` SW/HW switching automatically.

---

## 2. Architectural Gap Analysis: SD-DOS vs. FUZIX

| Subsystem | SD-DOS (`/BIN/GO.PGZ`) | FUZIX Constraint | FUZIX `/bin/go` Solution |
|---|---|---|---|
| **Call Frames** | Hardcoded Bank `$00:2000–$00:9FFF` (32 KiB) addressed via `D` register | `$00:2000–$00:9FFF` is kernel `zbufpool` (`KernelLowRam`); user processes cannot touch Bank `$00` | Store goroutine frames in a dynamically allocated `MB81` `ram_extra` bank (`bank_frames`) |
| **Bytecode & GC Heap Banks** | Hardcoded Bank `$01` (`.GOZ`) and Banks `$08–$0B` (256 KiB BiBOP heap) | Banks `$01–$1F` are dynamically allocated from `pfree[]` by `pagemap_alloc()` and may be **non-contiguous** | Request `ram_extra` banks via `MB81`; translate handles through a runtime `bank_heap[]` lookup table |
| **Goroutine Preemption** | VIA Timer 1 (`$00:A804`) + `IRQV4_FAR` (`$00:A4EA`) ISR at `$00:B002` + flag at `$00:B000` | Kernel owns VIA T1 (100 Hz tick) and all IRQs; `$00:B000` is `KernelHighRam` | Deterministic bytecode/back-edge quantum counter (`GOZ_PREEMPT_QUANTUM`) gated by `active_goroutines > 1` |
| **Console & `"os"` File I/O** | `libaim65neo.a` (`$00FFxx` vectors, 8.3 uppercase FAT16, max 4 files, no `O_RDWR`) | Full POSIX syscalls via `libc.a` (`open`, `read`, `write`, `close`, `unlink`, `rename`, `mkdir`, `chdir`, `getcwd`) | Map opcodes `0x50–0x54` to `stdout` (supporting pipes/`>`) and `0x90–0x9A` to POSIX `libc.a` + `errno` |
| **Math & HW FPU** | `libaim65neo.a` + direct `JSL $25xxxx` | Userland links `libm.a` before `libc.a`; kernel `tricks.s` saves `$00:1000–$00:105E` per process | Link FUZIX `libm.a` ahead of `libc.a`; Phase 4 ASM uses `JSL long:0x2500xx` directly |
| **Executable Format** | Single-bank `.PGZ` (42.5 KiB) via `go_neo/` build | `0x80A8` + `MB81` multi-bank trailer (`build_app_multibank()`) | Build via `fuzix/tools/build_userland.py` (`CORE_MANIFEST` or `build_go.py`) |

---

## 3. Target Architecture (`/bin/go` on FUZIX 0.5)

### 3.1 `MB81` Multi-Bank Memory Layout

FUZIX provides 31 user banks (1,984 KiB total user SRAM). `/bin/go` will use the same `MB81` `ram_extra` allocation mechanism already proven by `/bin/nano` (`ram+8`) and `/bin/python` (`ram+4`):

| Bank Role | Count | Allocation | Contents |
|---|---:|---|---|
| **Primary Process Bank** | 1 | Base `u_page` | `crt0_libc.s`, `libc.a`, `libm.a`, VM C core, metadata tables (`zfar <= 65,520 B`), C stack |
| **Extra Code Bank** | `0` or `1` | `code_extra` | Overflow VM C/ASM code if total code + `libc`/`libm` exceeds ~56 KiB |
| **Extra BSS Bank** | `0` | `bss_extra` | Keep `0` (all bulk buffers live in `ram_extra`, respecting Calypsi's single-`BssBank` `zfar` limit) |
| **Bytecode Bank** | `1` | `ram_extra[0]` | Streamed `.GOZ` image (`$0000–$FFFF`, up to 64 KiB) |
| **Frame Stack Bank** | `1` | `ram_extra[1]` | Partitioned goroutine frame stacks (`8 x 16 x 256 B = 32 KiB` used, expandable to 16 goroutines) |
| **BiBOP GC Heap Banks** | `4` | `ram_extra[2..5]` | 256 KiB BiBOP heap (`64 x 4 KiB` pages, size classes 16 B–4,096 B, unzeroed at startup) |

*Total footprint:* **7–8 banks (448–512 KiB)** while running, leaving **23+ banks (~1.47 MiB)** free for `init`, `fsh`, secondary NEO-MUX TTYs, and background utilities.

### 3.2 Non-Contiguous Bank Handle Translation

Under SD-DOS, heap handles (`h >= 0x1000`) assumed physically contiguous banks `$08–$0B` (`0x080000 + (h - 0x1000)`). Under FUZIX, `pagemap_alloc()` pops banks from `pfree[]` in arbitrary order, so `ram_extra[2..5]` are **not** guaranteed to be numerically contiguous.

Replace fixed bank arithmetic with a tiny 4-byte lookup table initialized at startup:

```c
typedef struct {
    uint8_t  bank_bytecode;  /* ram_extra[0] (SD-DOS: 0x01) */
    uint8_t  bank_frames;    /* ram_extra[1] (SD-DOS: 0x00, base 0x2000) */
    uint16_t frames_base;    /* 0x0000 on FUZIX, 0x2000 on SD-DOS */
    uint8_t  bank_heap[4];   /* ram_extra[2..5] (SD-DOS: 0x08..0x0B) */
} GozBankMap;

static inline uint8_t __far *goz_heap_ptr(uint32_t handle) {
    uint32_t off  = handle - 0x1000UL;
    uint8_t  bank = vm->banks.bank_heap[(off >> 16) & 3U];
    uint16_t addr = (uint16_t)(off & 0xFFFFU);
    return (uint8_t __far *)(((uint32_t)bank << 16) | addr);
}
```

### 3.3 OS Abstraction Layer (`go_neo/vm/goz_os.h`)

Extract all OS-specific code out of `goz_vm.c` and `main_neo.c` into two thin platform adapters:

* **`goz_os_sddos.c`:** Retains existing `libaim65neo.a`, fixed banks `$01`/`$00:2000`/`$08–$0B`, and VIA Timer 1 / `IRQV4_FAR` preemption untouched.
* **`goz_os_fuzix.c`:**
  * **Startup & `.GOZ` Loader:** Reads `MB81` extra-bank IDs, opens `argv[1]` via POSIX `open(O_RDONLY)`, streams up to 65,535 bytes in 512 B chunks into `bank_bytecode:0000`, validates `"GOZ\0"` magic and version.
  * **Console Output (`0x50–0x54`):** Writes to `stdout` (`fd 1`) via `libc.a` so output works cleanly with FUZIX pipes (`go fib.goz | wc -l`) and redirection (`go fib.goz > out.txt`).
  * **POSIX `"os"` File & Dir Opcodes (`0x90–0x9A`):**
    * Translates Go-NEO normalized open flags (`NEO_FLAG_WRONLY`, `NEO_FLAG_CREATE`, `NEO_FLAG_TRUNC`, `NEO_FLAG_APPEND`) to FUZIX `<fcntl.h>` flags (`O_RDONLY`, `O_WRONLY`, `O_CREAT`, `O_TRUNC`, `O_APPEND`, mode `0644`).
    * Maps `OP_OS_READ_FILE`, `WRITE_FILE`, `OPEN_FILE`, `FILE_READ`, `FILE_WRITE`, `FILE_CLOSE`, `REMOVE`, `RENAME`, `MKDIR`, `CHDIR`, `GETWD` directly to FUZIX `open`/`read`/`write`/`close`/`unlink`/`rename`/`mkdir`/`chdir`/`getcwd`.
    * Converts non-zero `errno` into Go's `tid = 0xFFFE` error interface using `strerror(errno)` (and returns canonical `io.EOF` when `read()` returns `0`).
    * Raises `GOZ_MAX_FILES` from `4` to `8` (or keeps `4` for parity; FUZIX supports `OFTSIZE = 64` system-wide) and closes all open descriptors on normal exit, panic, or `SIGINT`.
  * **Deterministic Preemption (No Hardware IRQs):**
    * `goz_os_preempt_init()` / `fini()` are no-ops on FUZIX.
    * When `active_goroutines > 1`, the VM decrements a lightweight quantum counter (`GOZ_PREEMPT_QUANTUM = 128`–`256` opcodes or loop back-edges) and triggers `OP_YIELD` (`0x85`) on underflow.
    * Single-goroutine programs skip the check (zero overhead), while CPU-bound multi-goroutine spin loops (`p8_41_preempt_spin.go`) preempt cleanly without touching kernel timers or IRQs.

### 3.4 Two-Stage Execution Engine (Portable C First, Bank-Safe ASM Second)

1. **Phases 1–3 (Portable C Interpreter):** Compile `goz_vm.c` directly for FUZIX (`-DGOZ_NO_ASM` or `#ifdef __FUZIX__`). Because `goz_vm.c` already runs cleanly on 64-bit macOS (`goz_vm_host`), this achieves 100% opcode coverage and full 58-test correctness quickly.
2. **Phase 4 (FUZIX-Safe 65C816 ASM Fast Path — `vm_asm_fuzix.s`):**
   * **Never alters `D`:** Leaves `D = $0600` (FUZIX user Direct Page) intact so kernel preemption (`tricks.s`) and `libc` calls remain 100% safe.
   * **Frame Access via `DBR` + `X`:** Sets `DBR = bank_frames` and holds the current 256-byte frame offset (`$0000, $0100, ..., $7F00`) in `X`. Slot reads/writes become `LDA $10,X` (5 cycles vs. 4 cycles for Bank `$00` DP — only 1 cycle slower, with zero Bank `$00` collision).
   * **Bytecode & Heap Access:** Uses a 3-byte pointer in FUZIX user DP (`$0600`) for `[dp_code],Y` bytecode fetches and `[dp_heap]` indirect-long Bank `$08+` loads/stores (resolving the physical bank via `bank_heap[]`).
   * **Direct Math ROM Fast Path:** Invokes `JSL long:0x2500xx` using `$00:1020–$00:102B` (`long:` stores), identical to `fuzix/cpu-65c816-calypsi/mathrom_api.s`.

---

## 4. Phased Implementation Plan

### Phase 1 — OS HAL Refactor & FUZIX `MB81` Bring-Up (C VM Core)

* **Deliverables:**
  * Split OS-dependent code in `go_neo/vm/` into `goz_os.h`, `goz_os_sddos.c`, and `goz_os_fuzix.c`.
  * Refactor bytecode, frame, and heap pointer helpers to use `GozBankMap` (eliminating hardcoded `$01`, `$00:2000`, and `$08–$0B`).
  * Add `/bin/go` build recipe (`fuzix/tools/build_userland.py` `CORE_MANIFEST` or `fuzix/tools/build_go.py` calling `build_app_multibank()`), linking `libm.a` before `libc.a`.
  * Add `tests/test_fuzix_go.py` booting FUZIX in `aim65_neo_sim` and running core `.GOZ` programs (`01_fib`, `02_rec_fib`, `03_arith`, `04_float32`, `05_branch`, `06_gcd`).
* **Exit Gate:**
  * `/bin/go` builds cleanly as an `MB81` binary (`zfar <= 65,520 B`), runs core arithmetic/recursion/float32 `.GOZ` files on FUZIX with output matching `go run`, and `make test-go-vm` (SD-DOS) passes with zero regressions.

### Phase 2 — Dynamic BiBOP GC Heap & Deterministic Concurrency

* **Deliverables:**
  * Verify 256 KiB multi-bank BiBOP GC (`bank_heap[0..3]`) under non-contiguous FUZIX bank allocation (test by spawning/exiting dummy processes before running `/bin/go` to fragment `pfree[]`).
  * Implement the `GOZ_PREEMPT_QUANTUM` yield counter for `active_goroutines > 1` and verify `OP_GO`, `OP_CHAN_SEND`/`RECV`, `OP_YIELD`, and `OP_GO_EXIT`.
  * Run slices, structs, strings, maps, closures, interfaces, `defer`/`panic`/`recover`, GC stress (`07_gc_stress`, `p8_26_gc_during_chan`), and spin preemption (`p8_41_preempt_spin`) on FUZIX.
* **Exit Gate:**
  * All concurrency and GC stress `.GOZ` tests pass on FUZIX with zero memory leaks or kernel panics, and all `ram_extra` banks return to `pfree[]` on process exit (verified via `/bin/free`).

### Phase 3 — POSIX `"os"` File I/O, Full Fixture Reuse & SW/HW FPU Parity

* **Deliverables:**
  * Wire opcodes `0x90–0x9A` in `goz_os_fuzix.c` to FUZIX POSIX syscalls (`open`, `read`, `write`, `close`, `unlink`, `rename`, `mkdir`, `chdir`, `getcwd`).
  * Verify `stdout` redirection and Unix pipelines (`go /tmp/fib.goz | wc -l`), mixed-case FUZIX filenames, `O_APPEND`, `defer f.Close()`, `io.EOF`, and `err.Error()`.
  * Create `tests/test_fuzix_go_suite.py` reusing the entire `go_neo/tests/` differential corpus (56+ `.go` programs compiled by `gozc`) on FUZIX — mirroring `tests/test_fuzix_fort_suite.py`.
  * Add SW vs. Teensy 4.1 HW FPU parity tests (`/bin/fpu off` vs. `/bin/fpu on`) for `04_float32.go` and `p8_09..p8_12` float fixtures.
* **Exit Gate:**
  * 100% of `go_neo/tests/` fixtures pass 3-way differential verification (`go run` vs. `goz_vm_host` vs. FUZIX `/bin/go`), and SW/HW FPU results match.

### Phase 4 — FUZIX-Safe 65C816 Assembly Fast Path (`vm_asm_fuzix.s`)

* **Deliverables:**
  * Port the hot dispatch loop, 32-bit ALU, branches, `CALL`/`RET`, Bank `$25` `JSL` math path, and heap/addressing ops (`0x61–0x67`) to `go_neo/vm/vm_asm_fuzix.s` using `DBR = bank_frames` + `X` frame offset (preserving `D = $0600` for FUZIX).
  * Keep the C interpreter selectable via a build flag (`GOZ_USE_ASM=0/1`) for A/B differential debugging and benchmarking.
  * Measure 65C816 step counts on FUZIX for `01_fib`, `02_rec_fib`, `02_sort`, `07_gc_stress`, and `05_chan`.
* **Exit Gate:**
  * Full `test_fuzix_go_suite.py` passes identically with ASM enabled, achieving `>= 10x` speedup on `02_rec_fib.go` over the Phase 1 C VM and clean multitasking preemption under concurrent FUZIX loads.

### Phase 5 — Integration, Packaging, Documentation & Full Regression

* **Deliverables:**
  * Integrate `/bin/go` into `fuzix/Makefile` (`userland` / `sd` targets) and `fuzix/tools/mk_sdcard.py`, optionally staging sample `.goz` binaries under `/usr/share/go/`.
  * Add `fuzix/man/src/man1/go.1` and rebuild the man corpus (`make -C fuzix man sd`).
  * Update `go_neo/README.md` and `fuzix/README.md` with `/bin/go` usage and `MB81` bank profile.
* **Exit Gate:**
  * `make fuzix && make test-fuzix && make test-go-vm` passes with zero regressions across both FUZIX and SD-DOS.

---

## 5. Key Design Decisions & Future Extensions

1. **Binary Name (`/bin/go` vs. `/bin/goz`):** `/bin/go` matches SD-DOS (`SD> GO FIB.GOZ`) and is intuitive (`go /tmp/fib.goz`).
2. **Heap Size vs. Multi-Process Budget:** Allocating 4 `ram_extra` banks (256 KiB heap, 7–8 banks total per `/bin/go` process) matches SD-DOS 1:1 and still allows 3+ concurrent `/bin/go` instances in FUZIX's 31-bank RAM. Reducing to 2 heap banks (128 KiB) is a single compile-time constant (`GOZ_HEAP_BANKS`).
3. **Optional Post-Port Phase 6 (`net` / Sockets):** Once Phases 1–5 are stable, `go_neo/vm/` can optionally expose a compact TCP/TLS/UDP opcode block (`0xA0+`) backed by FUZIX `libsocket.a` (`/dev/sock0..3` over NEO-MUX Channel 5), similar to `/bin/ubasic` and `/bin/python`.

---

## 6. Implementation Status & Verified Results (Phases 1–5 Complete)

All five phases of the FUZIX 0.5 Go VM port are **complete and verified** on the AIM-65 NEO 65C816 simulator:

| Phase | Status | Key Delivered Artifacts & Verification |
| :--- | :---: | :--- |
| **Phase 1** | Complete | `go_neo/vm/goz_os.h`, `main_fuzix.c`, `MB81(code+1, bss+0, ram+6)` build in `fuzix/tools/build_userland.py`, `tests/test_fuzix_go.py` (9 core fixtures + `/bin/free` zero-leak check) |
| **Phase 2** | Complete | Bank-safe `goz_sched_op()` (`0x70–0x85`), non-contiguous 4-bank BiBOP GC stress, deterministic VM quantum preemption (`GOZ_PREEMPT_QUANTUM = 128`), `tests/test_fuzix_go_phase2.py` (10 concurrency/GC/extended fixtures) |
| **Phase 3** | Complete | Direct POSIX `open`/`read`/`write`/`close` (`GOZ_MAX_FILES = 8`, Bank-0 bounce buffer, `errno` mapping), mixed-case paths, Unix pipes & redirection, SW Math ROM vs. Teensy 4.1 HW FPU parity, full 58-fixture suite (`tests/test_fuzix_go_suite.py`) |
| **Phase 4** | Complete | `go_neo/vm/vm_asm_fuzix.s` (`D = $0600` preserved, `DBR = ram_extra[1]`, `$1000..$8FFF` frames, `[0x00],y` bytecode fetch, O(1) 4-bank heap lookup, `dp_preempt = 64` lazy quantum), `/bin/go -cvm` A/B toggle; final binary **59,157 B** (`1,125` relocs) |
| **Phase 5** | Complete | `fuzix/Makefile` dependency tracking, `fuzix/man/src/man1/go.1`, [`Go_FUZIX_Programmer_Manual.md`](Go_FUZIX_Programmer_Manual.md), updated SD-DOS Go docs, `go_neo/README.md`, and `fuzix/README.md` |

### Verified Phase 4 A/B Benchmarks (`tests/test_fuzix_go_suite.py`)

With ~6.65M fixed FUZIX process `exec` + `MB81` relocation + 6-bank zero-fill overhead subtracted:

| Fixture | Total C (`-cvm`) Steps | Total ASM Steps | Net Pure-VM Speedup |
| :--- | :---: | :---: | :---: |
| `02_rec_fib.go` | 20,205,057 | 7,340,545 | **~19.6x** |
| `p8_41_preempt_spin.go` | 8,180,737 | 6,838,785 | **~8.1x** |
| `02_sort.go` | 7,144,961 | 6,774,785 | **~4.0x** |
| `01_fib.go` | 6,864,897 | 6,698,497 | **~4.2x** |
| `05_chan.go` | 6,810,625 | 6,746,625 | **~1.6x** |

All **58/58** differential fixtures in `go_neo/tests/` (`phase1`, `phase4`, `phase5`, `phase7`, `phase8`, `phase9`) pass 3-way verification (`go run` == `goz_vm_host` == FUZIX `/bin/go` ASM) with zero bank leaks across `/bin/free`.
