# Go on 65C816 (AIM-65 NEO) — Architecture Specification & Implementation Blueprint

This blueprint defines a split-architecture Go execution system targeting the AIM-65 NEO (65C816 @ 8 MHz, 2 MB SRAM, 512 KB Flash):

* **Part A (Target):** A 65C816 register-based bytecode VM written in a hybrid of 65816 assembly and Calypsi C, aligned with `neo_system.scm` and `Math_ROM.raw`.
* **Part B (Host):** A Mac-hosted compiler (`gozc`) written in Go that lowers Go source via `go/packages` and `go/ssa` into a compact, little-endian bytecode container (`.GOZ`).

---

## 1. Architectural Corrections & Design Decisions

The following table reconciles the initial draft strategy with 65C816 hardware constraints, VM engineering tradeoffs, the AIM-65 NEO memory map (`neo_system.scm`), and the shared `Math_ROM.raw` library. These decisions are binding for the rest of the specification.

| Area | Initial Draft Proposal | Revised Blueprint Decision | Rationale |
| :--- | :--- | :--- | :--- |
| **Call Frames** | Contradictory: heap-allocated (Part 1) vs. 32 KB Bank 0 bump arena (Part 2). | **Bank 0 Active Frame Cache + Heap Backing.** Active goroutine runs in Bank 0 (`$00:2000–$00:9FFF`) via `D`; on context switch or overflow, frames spill to heap (`$08–$1E`) via `MVN`. | Preserves 3-cycle Direct Page access without capping total frames across all goroutines to 128, and stays strictly inside `Bank0RAM` (`$00:0200–$00:9FFF`). |
| **Interior Pointers** | Sorted allocation table + binary search, or compaction handles. | **Fat Slice/String Headers + BiBOP Allocator.** Slices store `{base_ptr, offset, len, cap}`; heap uses 4 KB segregated size-class pages (BiBOP). | Eliminates interior pointers for slices/strings entirely and resolves `&s.field` / `&arr[i]` to object headers in O(1) bit-masking. |
| **32-bit Math & `float32`** | Cut `float` entirely; write custom 32-bit mul/div in `math32.s`. | **Delegate to Shared `Math_ROM.raw` (`$25:0000`).** Call `MATH_I32_*` and `MATH_F32_*` directly via `JSL` from VM assembly handlers. | Eliminates `math32.s`, unlocks `float32` + transcendentals for free, skips the C trampoline (`D`/`DBR`/`P` are preserved), and inherits future Teensy 4.1 FPU acceleration with zero recompilation. |
| **Math ROM RAM & Flash** | VM C globals in `$00:0200–$00:1FFF`; Flash `$25–$27` free. | **Reserve `$00:1000–$00:105F`** for `Math_ROM` Direct Page; **Flash `$25:0000–$25:3FFF`** is `Math_ROM.raw` (VM Flash residency moves to `$26–$27`). | Prevents collision with the System Math Register Block (`$00:1020–$00:1033`) and Bank `$25` ROM. |
| **Heap Upper Bound** | Heap across `$08:0000–$1F:FFFF` (about 1.5 MB). | **Heap across `$08:0000–$1E:FFFF` (1,472 KB / 368 × 4 KB pages).** | `Bank1F_System_BSS` (`$1F:0000–$1F:FFFF`) is dedicated to SD-DOS and Editor BSS/data and must remain untouched. |
| **Pointer Slot Safety** | Per-function 64-bit `ptrMask` with no init requirement noted. | **Mandatory Zero-Init on Entry.** `CALL` zeros all pointer slots (or the active frame) before execution. | Prevents GC from tracing stale garbage if collection triggers before a pointer slot is first assigned. |
| **Multi-Slot Values** | Unaddressed in 60-slot Direct Page frame. | **Large-Value Spilling.** Scalars, pointers, and small headers live in DP slots; structs/arrays > 16 bytes allocate on the heap with a pointer in the slot. | Prevents modest Go structs or arrays from exhausting the 240-byte Direct Page frame. |
| **Bytecode Ceiling** | `DBR` pinned to a single 64 KB bytecode bank. | **Single-Bank User Code (`Bank1_RAM`) + C Runtime Libs** (v1), with `DBR` saved in frame header for future multi-bank expansion. | Keeps hot dispatch fast while preventing linked stdlib code (`fmt`, `strconv`) from overflowing 64 KB. |
| **`MVN`/`MVP` Speed** | Estimated at about 2 cycles/byte. | **Budgeted at 7 cycles/byte** (actual 65C816 hardware timing). | Still about 2× faster than manual loops, but avoids unrealistic performance projections. |
| **Phase Ordering** | Concurrency deferred to Phase 7 (after maps/interfaces/defer). | **Concurrency pulled forward to Phase 5** (right after slices/GC). | Delivers the highest-value 65C816 milestone (goroutines + channels on LCD/slow-clock) before heavy dynamic-type plumbing. |

---

## 2. Language Scope & Semantics

* **Integer Width:** `int` and `uint` are strictly **32-bit** for Go spec conformance. Users may use `int16` / `uint16` explicitly for speed.
* **Floating Point:** **`float32`** (IEEE-754 single precision) is supported natively in 4-byte register slots via `Math_ROM.raw`. `float64` and `complex64/128` remain excluded.
* **Strings:** Immutable UTF-8 byte sequences. `s[i]` yields `byte`; `for _, r := range s` decodes `rune` (`int32`).
* **Static Typing:** No tagged values at runtime. The compiler emits type-specific opcodes (`ADD_I32`, `ADD_F32`, `MUL_F32`, `CMP_F32`) and static GC pointer maps.

| Tier | Features |
| :--- | :--- |
| **Core (Phases 1–5)** | `int32`, `int16`, `byte`, `bool`, `float32`, `string`, `rune`; functions & multiple returns; `struct`, arrays, slices (`append`, `copy`, sub-slicing); pointers (no arithmetic); `for`, `if`, `switch`, `range`; goroutines (`go`), channels (`chan`, `select`), `sync.Mutex`/`WaitGroup`; basic `fmt.Println`/`Printf`; `math32` intrinsics (`Sqrt`, `Sin`, `Cos`, `Tan`, `Exp`, `Log`, `Log10`, `Atan`, `Atan2`, `PowI`). |
| **Extended (Phases 6–7)** | Maps; interfaces & type assertions; closures; `defer`, `panic`, `recover`; `strconv`, `strings`, SD-DOS file I/O. |
| **Excluded (Cut)** | `float64`, `complex64/128`, generics, `reflect`, `unsafe`, `cgo`, multi-package dependency graphs beyond single-package + built-in runtime stubs. |

---

## 3. Part A: 65C816 Bytecode Interpreter Specification (AIM-65 NEO Target)

### 3.1 Target Memory Map (Aligned with `neo_system.scm` & `Math_ROM.raw`)

#### Bank 0 (`$00:0000–$00:FFFF`)
| Address Range | Size | System / `neo_system.scm` Region | Go VM Usage |
| :--- | :--- | :--- | :--- |
| `$00:0000–$00:00CF` | 208 B | System / Monitor ZP | Untouched by Go VM. |
| `$00:00D0–$00:00FE` | 47 B | `DirectPage` (`direct_page`) | Calypsi C runtime direct page (restored by C-call trampoline). |
| `$00:0100–$00:01FF` | 256 B | `HardwareStack` (`stack`) | 65C816 hardware stack (`S`); transcendentals use up to about 32 B during `JSL`. |
| `$00:0200–$00:0FFF` | 3.5 KB | `Bank0RAM` (`data`, `bss`) | VM C globals, 512 B `OPTAB`, 368 B BiBOP page table, GCB table. |
| `$00:1000–$00:105F` | 96 B | **Math Direct Page (`Math_ROM`)** | **Reserved** for `Math_ROM.raw` scratch & registers (`$00:1020–$00:1033`). |
| `$00:1060–$00:1FFF` | 3.9 KB | `Bank0RAM` (`data`, `bss`) | Overflow VM C globals / runtime tables. |
| `$00:2000–$00:9FFF` | 32 KB | `Bank0RAM` (Frame Cache) | **Active Goroutine Frame Cache** (128 × 256-byte aligned Direct Page frames). |
| `$00:A000–$00:AFFF` | 4 KB | *(Unmapped / I/O)* | Strictly untouched. |
| `$00:B000–$00:DFFF` | 12 KB | `Bank0_LanguageRAM` | Optional hot assembly overlay / scratch; free for language ROM overlays when VM is not running. |
| `$00:E000–$00:FFFF` | 8 KB | `MonitorROM` | Monitor ROM, `calypsi_api_table` (`$00FF00`), `monitor_trampolines` (`$00FF80`), vectors. |

#### Extended SRAM (`$01:0000–$1F:FFFF`, 2 MB) & Flash (`$20:0000–$27:FFFF`, 512 KB)
| Address Range | Bank(s) | Size | Region | Go VM Usage |
| :--- | :--- | :--- | :--- | :--- |
| `$01:0000–$01:FFFF` | Bank `$01` | 64 KB | `Bank1_RAM` | Loaded `.GOZ` bytecode blob (`DBR` target). |
| `$02:0000–$07:FFFF` | Banks `$02–$07` | 384 KB | `Bank2_RAM–Bank7_RAM` | VM executable (if RAM-loaded), `.GOZ` constant pool, function/type descriptors. |
| `$08:0000–$1E:FFFF` | Banks `$08–$1E` | 1,472 KB | `Bank8_RAM–Bank1E_RAM` | **GC Heap** (368 × 4 KB BiBOP pages: objects, strings, slices, suspended goroutine stacks). |
| `$1F:0000–$1F:FFFF` | Bank `$1F` | 64 KB | `Bank1F_System_BSS` | **Reserved** (`sd_dos_bss`, `sd_dos_data`, `editor_bss`). Strictly untouched. |
| `$20:0000–$24:FFFF` | Banks `$20–$24` | 320 KB | System & Language ROMs | SD-DOS, Editor, Monitor, Disasm, BASIC, Forth, PL/65, Pascal. |
| `$25:0000–$25:3FFF` | Bank `$25` | 16 KB | **`Math_ROM.raw`** | **Shared 32-bit int, IEEE-754 `float32` & transcendental ROM (`JSL $25:0000–$25:0054`).** |
| `$26:0000–$27:FFFF` | Banks `$26–$27` | 128 KB | Available Flash | Optional permanent Flash residency for the Go VM binary. |

### 3.2 CPU Register Discipline (VM Hot Mode)

The assembly dispatch loop owns the CPU in 16-bit native mode (`m=0, x=0`) and never returns to C between instructions:

* **`D` (Direct Page):** Base address of the currently executing call frame in Bank 0 (`$2000–$9F00`, 256-byte aligned).
* **`Y` (16-bit Index):** Bytecode Instruction Pointer (`IP`) offset within the current bytecode bank.
* **`DBR` (Data Bank):** Current bytecode bank (default `$01`).
* **`X` (16-bit Index):** Dispatch and operand-offset scratch register.
* **`A` (16-bit Accumulator):** ALU and staging register.

### 3.3 Call Frame Layout (256 Bytes at `D`)

Every active frame occupies a 256-byte Direct Page window:

| Offset | Size | Field |
| :--- | :--- | :--- |
| `$00–$01` | 2 B | Saved caller `IP` (`Y`) |
| `$02` | 1 B | Saved caller `DBR` |
| `$03` | 1 B | Flags / frame metadata |
| `$04–$05` | 2 B | Previous frame base (`D` link for `RET` and GC walk) |
| `$06–$07` | 2 B | `funcID` (index into Function Table for `ptrMask` lookup) |
| `$08–$0B` | 4 B | Return-value destination pointer / caller slot base |
| `$0C–$0F` | 4 B | Dispatch & indirect-long (`[dp]`) pointer scratch |
| `$10–$FF` | 240 B | **60 Register Slots × 4 bytes** (pre-scaled offsets `$10, $14, ..., $FC`) |

**Invariants:**
1. Slots are statically typed and never reused across pointer and non-pointer types.
2. On `CALL`, the VM zeros all pointer slots (or the frame's used slot range) before executing the callee.
3. Pointers are stored as 32-bit little-endian values with the high byte zero (`$00BBHHLL`) for uniform slot sizing and direct `[dp]` indirect-long dereferencing.

### 3.4 Bytecode ISA, Math ROM Fast Path & C-Call Trampoline

* **Encoding:** Byte-aligned, variable-length (2 to 4 bytes). Operands are **pre-scaled Direct Page byte offsets** (`$10`, `$14`, etc.), eliminating runtime `ASL` shifts.
  * 2-byte: `[op] [Ra]` (e.g., `INC_I32`, `RET_VOID`, `JMP_REL8`)
  * 3-byte: `[op] [Ra] [Rb]` (2-address ALU, `MOV`, `LOAD_IMM8`)
  * 4-byte: `[op] [Ra] [Rb] [Rc]` (3-address ALU, `CALL`, `LOAD_CONST16`, `JMP_ABS16`)
* **Dispatch:** `LDA $0000,Y` fetches opcode + first operand; opcode indexes a 256-entry `OPTAB` via `JMP (OPTAB,X)` (about 22–25 cycles).
* **Direct `Math_ROM.raw` Invocation (No C Trampoline):** Because `Math_ROM.raw` preserves `D` (VM frame), `DBR` (bytecode bank), and `P` (16-bit `M`/`X`), all 32-bit integer mul/div/mod/pow, `float32` arithmetic/conversion/compare, and transcendental opcodes are dispatched directly from assembly:
  1. Copy operands from Direct Page slots (`Ra`, `Rb`) into `long:MATH_REG_A_LO/HI` (`$00:1020`) and `long:MATH_REG_B_LO/HI` (`$00:1024`).
  2. `PHY` (save bytecode `IP`, since `Math_ROM` clobbers `X`/`Y`).
  3. `JSL long:MATH_*` (e.g., `$25:0004` `MATH_I32_MUL`, `$25:0024` `MATH_F32_MUL`).
  4. `PLY` (restore `IP`), store `long:MATH_REG_A_LO/HI` (or `MATH_REG_R_LO/HI` for `%`) into destination slot `Rd`, and jump to `DISPATCH`.
  *(For `MATH_I32_CMP` and `MATH_F32_CMP`, the signed 16-bit result `-1 / 0 / +1` is returned directly in `A`.)*
* **C-Call Trampoline:** Because Calypsi C expects `D` pointed at `$0000` (using `$00D0–$00FE` as its `DirectPage`), all slow-path opcodes (allocation, GC, maps, channels, I/O) invoke a single assembly trampoline:
  1. Save `Y` (`IP`), `D` (frame base), and `DBR` into a fixed VM state struct in `Bank0RAM`.
  2. Restore `D = $0000` and `DBR = $00` for Calypsi C.
  3. Pass arguments and `JSR` into the C handler.
  4. Reload `D`, `DBR`, `Y` (which may have been updated by the scheduler or GC) and jump to `DISPATCH`.

### 3.5 Memory Management & Precise GC

* **BiBOP Heap Allocator:** The 1,472 KB heap (`$08:0000–$1E:FFFF`) is divided into 368 pages of 4 KB each. Each page belongs to a single size class (16, 32, 64, 128, 256, 512, 1024 B, or "large object" spanning multiple pages).
* **O(1) Interior Pointer Resolution:** A 368-byte metadata table in `Bank0RAM` maps `((addr >> 12) - 0x80)` to the page's size class. Given *any* pointer into a page, masking/dividing by the page's size class immediately yields the object header.
* **Fat Headers for Slices & Strings:**
  * `Slice`: `{base_ptr (4B), offset (4B), len (4B), cap (4B)}`
  * `String`: `{base_ptr (4B), offset (4B), len (4B)}`
  * The GC traces `base_ptr` directly; sub-slicing never creates interior pointers.
* **Mark-Sweep Collector:** Triggered on allocation pressure. Walks the active Bank 0 frame chain + all suspended goroutine heap stacks, reads each frame's `funcID` -> 64-bit `ptrMask`, marks reachable objects, and sweeps unmarked slots back to per-size-class free lists.

### 3.6 Cooperative Concurrency

* **Goroutine Control Block (GCB):** Stores `state` (RUNNABLE, BLOCKED, DEAD), saved `IP`/`DBR`/`frameDepth`, and a pointer to the goroutine's heap-backed stack buffer in `$08:0000–$1E:FFFF`.
* **Context Switch:** On yield (function call counter, loop back-edge, or channel block), the scheduler `MVN`-copies the outgoing goroutine's active Bank 0 frames (`$00:2000+`) to its heap buffer and `MVN`-copies the incoming goroutine's frames into Bank 0.
* **Channels:** Bounded ring buffers allocated on the heap with `sendQ` and `recvQ` wait lists of GCB pointers.

### 3.7 Target Codebase Split (Assembly vs. C)

| Language | Modules | Role |
| :--- | :--- | :--- |
| **65816 Assembly (about 12% LOC, about 90% cycles)** | `crt0.s`, `dispatch.s`, `ops_alu.s`, `ops_math_rom.s`, `ops_mem.s`, `ops_flow.s`, `mvn_copy.s`, `trampoline.s` | CPU init, main dispatch loop, top about 20 hot opcodes, `Math_ROM.raw` `JSL` wrappers (`#include "math_syms.inc"`), `MVN`/`MVP` wrappers, C-call trampoline. |
| **Calypsi C (about 88% LOC, about 10% cycles)** | `loader.c`, `heap_bibop.c`, `gc.c`, `slice_str.c`, `sched.c`, `chan.c`, `maps.c`, `iface.c`, `rt_fmt.c`, `stepper.c` | `.GOZ` loader, BiBOP allocator, mark-sweep GC, slices/strings/maps/interfaces, scheduler, channels, I/O wrappers (`calypsi_api_table` / SD-DOS), bytecode debugger. Links `libaim65neo.a` (`<aim65neo/math32.h>`). |

*(All C modules must remain host-compilable with `clang`/`gcc` so the allocator, GC, and scheduler can be unit-tested natively on the Mac at full speed.)*

---

## 4. Part B: Mac-Hosted Compiler & Toolchain Specification (`gozc`)

### 4.1 Host Architecture

Written in Go (`gozc`), leveraging the official Go standard library and `golang.org/x/tools`:
* **`go/packages` & `go/types`:** Full spec-compliant parsing, type checking, constant folding, and method-set resolution.
* **`golang.org/x/tools/go/ssa`:** Lowers Go AST into typed Static Single Assignment basic blocks with explicit control flow, desugared closures, and explicit `Alloc`/`Extract` operations.

### 4.2 Compilation Pipeline

1. **Load & Type-Check:** Load target `.go` file(s) via `packages.Load` and build SSA via `ssautil.AllPackages`.
2. **Subset Validator:** Walk all reachable `*ssa.Function` bodies. Immediately abort with `file:line` diagnostics if any cut feature (`float64`, `unsafe`, `reflect`, etc.) is encountered.
3. **Slot Allocator & `ptrMask` Builder:**
   * Assign parameters and SSA value results to 4-byte Direct Page offsets starting at `$10`.
   * Enforce the **no-cross-type-reuse** invariant.
   * Spill local structs/arrays > 16 bytes to heap allocations (`ALLOC_OBJ`), keeping their pointer in a 4-byte slot.
   * Compute the 64-bit `ptrMask` for each function.
4. **Phi-Elimination & Lowering:**
   * Walk `fn.Blocks`, recording each block's starting bytecode offset.
   * Lower SSA instructions (`BinOp`, `UnOp`, `Call`, `If`, `Jump`, `Return`, `FieldAddr`, `IndexAddr`, `Slice`) into typed 2–4 byte opcodes.
   * Before emitting branch terminators, insert `MOV` instructions to resolve target-block `*ssa.Phi` nodes (using a temporary slot if parallel phi copies form a cycle).
5. **Branch Backpatching:** Patch forward `JMP` / `JZ` / `JNZ` 16-bit targets once all blocks in a function are emitted.
6. **Binary Serialization:** Emit `.GOZ` in little-endian byte order via `encoding/binary`.

### 4.3 `.GOZ` Binary Container Format (Little-Endian)

```text
+-------------------------------------------------------+
| Header (32 bytes)                                     |
|  [0..3]   Magic: "GOZ\x00"                            |
|  [4..5]   Version: uint16 (1)                         |
|  [6..7]   EntryFuncID: uint16 (main.main)             |
|  [8..11]  ConstPoolOffset / Size (uint16, uint16)     |
|  [12..15] FuncTableOffset / Count (uint16, uint16)    |
|  [16..19] BytecodeOffset / Size (uint16, uint16)      |
|  [20..31] Reserved / Flags (zeroed)                   |
+-------------------------------------------------------+
| Constant Pool                                         |
|  Packed entries: [tag:u8][len:u16][payload...]        |
|  Tags: 0x01=INT32, 0x02=STRING_UTF8,                  |
|        0x03=TYPE_DESC, 0x04=FLOAT32                   |
+-------------------------------------------------------+
| Function Table (16 bytes per entry)                   |
|  [0..1]   CodeOffset: uint16 (offset in Bytecode)     |
|  [2]      FrameBytes: uint8 (used bytes, multiple 4)  |
|  [3]      ParamCount: uint8                           |
|  [4..11]  PtrMask: uint64 (bit i = slot $10 + i*4)    |
|  [12..15] Reserved / NameConstID: uint16              |
+-------------------------------------------------------+
| Bytecode Blob                                         |
|  Raw 2-4 byte instructions, max 64 KB (Bank1_RAM)     |
+-------------------------------------------------------+
```
### 4.4 Observability & Three-Way Differential Testing

`gozc` ships with two built-in verification modes:
* **`gozc -disasm prog.goz`:** Prints the header, constant pool, function table (`ptrMask` in hex), and annotated bytecode instructions.
* **`gozc -run prog.goz`:** Executes `.GOZ` in a about 400-line **Go Reference VM** implementing the exact same ISA and frame semantics.

**Automated Differential Test Harness (pytest / Go test):**
Every test program is run through three targets and stdout/exit status are diffed:
1. `go run test.go` (Ground truth)
2. `gozc -run test.goz` (Isolates compiler/codegen bugs)
3. `65c816-sim test.goz` (Isolates 65C816 VM/runtime bugs)

---

## 5. Phased Implementation Plan

Execute strictly in order. Do not advance past a phase until its **Gate** passes.

### Phase 0 — Architecture & ISA Spike
1. Select 5 benchmark Go programs (Fibonacci, bubble sort, string reverse, struct manipulation, ping-pong channels).
2. Hand-assemble one loop-heavy program into the proposed bytecode.
3. Write a throwaway C VM on the 65C816 simulator, then write the assembly dispatch loop + `ADD_I32` (testing 2-address vs. 3-address `X`-reload overhead).
4. Prototype `go/packages` + `go/ssa` loading on Mac for the 5 programs to confirm phi-elimination and slot allocation complexity.
* **Gate:** Measured cycles/instruction on simulator confirm >= 100K VM ops/sec target; 2-addr vs. 3-addr ISA finalized.

### Phase 1 — `gozc` Compiler v1 & Reference VM (Mac)
1. Implement `.GOZ` serializer and `-disasm` tool.
2. Implement SSA lowering for `int32`/`int16`/`bool`/`float32`, `math32` intrinsics, locals, branches, calls, multiple returns, and `fmt.Println`.
3. Implement `gozc -run` (Go Reference VM) and wire up 2-way differential testing (`go run` vs. `gozc -run`).
* **Gate:** 10 core Go test programs compile to `.GOZ` and match `go run` output in the Reference VM.

### Phase 2 — Minimal C VM on 65C816
1. Implement `.GOZ` loader (loading bytecode into `Bank1_RAM`) and C `switch`-based dispatch loop in Calypsi C, linked against `libaim65neo.a` (`neo_i32_*`, `neo_f*`).
2. Implement Bank 0 frame allocation (`$00:2000–$00:9FFF`), integer/float ops, branches, calls, and `fmt.Println` via `calypsi_api_table` (`$00FF00`).
3. Build the bytecode-level stepper/tracer (`-trace` flag dumping `IP`, opcode, and active slots).
* **Gate:** All Phase 1 test programs pass 3-way differential testing on the 65C816 simulator.

### Phase 3 — Assembly Fast Path & C Trampoline
1. Profile opcode frequencies on the C VM using the Phase 1 corpus.
2. Implement `trampoline.s` (switching `D` between VM frame and Calypsi `$0000` / `$00D0–$00FE`).
3. Replace dispatch + top about 20 opcodes (`MOV`, ALU, branches, `CALL`/`RET`, `LOAD_CONST`) + `ops_math_rom.s` (`PHY` / `JSL long:MATH_*` / `PLY` for all 22 `Math_ROM.raw` vectors) + `MVN` block copy in 65816 assembly, verifying against the 3-way test suite after each batch.
* **Gate:** 3-way differential suite passes with >= 2× speedup over the C baseline.

### Phase 4 — BiBOP Heap, Slices, Strings & Precise GC
1. Implement `heap_bibop.c` (`$08:0000–$1E:FFFF`) and `gc.c` (with native Mac unit tests first).
2. Add string literals, UTF-8 `range` decoding, structs, arrays, fat-header slices (`append`, `copy`, sub-slicing), and zero-init on `CALL`.
3. Add heap-allocation opcodes to `gozc` and the VM.
* **Gate:** An allocation-heavy stress loop (creating/discarding thousands of slices and strings) runs indefinitely in the 1,472 KB heap without leaking, crashing, or touching `Bank1F_System_BSS` or `$00:1000–$00:105F`.

### Phase 5 — Cooperative Concurrency (Goroutines & Channels)
1. Implement GCBs, cooperative yield points (calls, back-edges, channel ops), and Bank 0 frame-cache `MVN` swap in `sched.c` + `mvn_copy.s`.
2. Implement buffered/unbuffered channels (`make(chan T, n)`, send, recv, `close`) and `select`.
3. Implement `sync.Mutex` and `sync.WaitGroup`.
* **Gate:** Multi-goroutine producer/consumer and ping-pong channel programs run cleanly on the simulator and AIM-65 NEO hardware (observable via slow-clock / LCD).

### Phase 6 — Runtime Library & SD-DOS Integration
1. Implement `fmt.Printf` core verbs (`%d`, `%x`, `%f`, `%s`, `%v`, `%t`), `strconv`, and `strings` helpers.
2. Wrap `sddos_api.s` for basic file read/write.
3. Integrate `.GOZ` execution into the SD-DOS `RUN` command (and optionally assign Flash Bank `$26` in `$26:0000–$27:FFFF` for the VM binary).
* **Gate:** A non-trivial utility reading/writing SD card files executes natively on the AIM-65 NEO.

### Phase 7 — Extended Go Features
1. Implement hash maps (`maps.c` — open addressing, power-of-two growth).
2. Implement interfaces (type descriptors + method dispatch tables) and closures (heap-allocated environment structs).
3. Implement `defer`, `panic`, and `recover` (per-frame defer chain unwinding).
* **Gate:** Idiomatic Go programs using maps, interfaces, closures, and `defer` pass 3-way differential testing.

### Phase 8 — Hardening & Documentation
1. Expand the differential test suite to 50+ edge-case programs (deep recursion, GC during channel block, slice aliasing, UTF-8 edge cases, `float32` edge cases).
2. Document the `.GOZ` ISA, compiler flags, and AIM-65 NEO runtime limits.
* **Gate:** Zero regressions across the full 3-way differential suite on both simulator and hardware.

---

## 6. Performance, Footprint & Concurrency Expectations

### 6.1 Expected Performance (65C816 @ 8 MHz)

Because a register VM executes roughly 2–3× fewer instructions per source statement than a stack VM, raw bytecode-per-second numbers translate into higher effective throughput than a classic stack interpreter.

| Configuration / Operation | Estimated / Measured Cost | Effective Throughput @ 8 MHz |
| :--- | :--- | :--- |
| **Phase 2 (C `switch` VM)** | about 100–300 cycles / VM op | about 25K–80K VM ops/sec (comparable to interpreted BASIC) |
| **Phase 3 (ASM Dispatch + Hot Ops)** | about 50–65 cycles / VM op (about 23 dispatch + 25–40 handler) | **about 120K–160K VM ops/sec** (comparable to threaded Forth) |
| **32-bit `ADD` / `SUB` / `AND` / `OR`** | about 25–40 cycles (handler) | about 130K+ ops/sec including dispatch |
| **`float32` `ADD` / `SUB` (`Math_ROM`)** | 100 – 138 instr (`$25:001C`/`$25:0020`) | Hand-tuned byte-granular align/normalize |
| **`float32` `MUL` (`Math_ROM`)** | 140 – 214 instr (`$25:0024`) | Quarter-square 24×24 multiply |
| **`float32` `DIV` (`Math_ROM`)** | 53 – 289 instr (`$25:0028`) | 53 instr for pow2; 218–289 general |
| **`float32` `SQRT` (`Math_ROM`)** | 399 instr (`$25:0030`) | 7.71× speedup; `<= 1 ULP` |
| **`float32` `SIN`/`COS`/`TAN` (`Math_ROM`)** | 1,159 – 1,426 instr (`$25:0038–$0040`) | Table-driven; `<= 2 ULP` |
| **`float32` `EXP`/`LOG`/`LOG10` (`Math_ROM`)** | 920 – 1,232 instr (`$25:0044–$004C`) | Table-driven; `<= 2 ULP` |
| **`float32` `ATAN`/`ATAN2` (`Math_ROM`)** | 143 – 1,013 instr (`$25:0050–$0054`) | Breakpoint table; `< 0.5 ULP` |
| **Block Copy (`MVN`/`MVP`)** | 7 cycles / byte (+ save/restore overhead) | about 1.1 MB/sec (fast `copy()`, slice growth, and frame swaps) |
| **C-Call Trampoline (slow path)** | about 50–70 cycles round-trip | Negligible relative to GC, maps, channels, or SD I/O |
| **GC Mark-Sweep Pause** | Proportional to live objects + heap pages | about 5–30 ms for typical interactive workloads; higher on full 1.47 MB heap |

*(Note: If a Teensy 4.1 NE FPU co-processor is later flashed into Bank `$25`, all `Math_ROM` operations accelerate automatically with zero recompilation of the Go VM or `.GOZ` files.)*

---

### 6.2 Runtime Size & Memory Footprint

The target VM fits comfortably in a single 64 KB bank, allowing it to live either in Extended SRAM (`Bank2_RAM`) during development or permanently in Flash Bank `$26` (`$26:0000–$26:FFFF`).

| Component | Estimated Size | Placement (`neo_system.scm`) |
| :--- | :--- | :--- |
| **65816 Assembly Core** (`dispatch`, hot ops, `ops_math_rom`, `mvn`, `trampoline`) | about 3–5 KB | `Bank2_RAM` or Flash Bank `$26` |
| **Calypsi C Core** (loader, BiBOP heap, GC, slices, strings, scheduler, channels) | about 18–26 KB | `Bank2_RAM` or Flash Bank `$26` |
| **Extended C Runtime** (`fmt`, `strconv`, maps, interfaces, `defer`, stepper) | about 12–18 KB | `Bank2_RAM` or Flash Bank `$26` |
| **Total VM Binary** | **about 32–48 KB** | Fits within a single 64 KB bank |
| **Static Bank 0 Runtime Data** (`OPTAB` 512 B, BiBOP table 368 B, GCBs about 1.5 KB, C globals) | about 4–5 KB | `Bank0RAM` (`$00:0200–$00:0FFF` & `$00:1060–$00:1FFF`) |
| **Active Frame Cache** | 32 KB (128 × 256 B) | `Bank0RAM` (`$00:2000–$00:9FFF`) |
| **Available GC Heap** | 1,472 KB (368 × 4 KB) | `Bank8_RAM–Bank1E_RAM` (`$08:0000–$1E:FFFF`) |

---

### 6.3 Concurrency Expectations on the 65C816

Go's defining strength is lightweight concurrency (`go`, channels, `select`). On a single-core 65C816, concurrency means **structured cooperative multitasking**, not parallel speedup—and it is an unusually good fit for this hardware.

#### What Works Well
* **Generous Goroutine Capacity:** With 1,472 KB of GC heap, each suspended goroutine only consumes memory for its *actual* active stack depth (e.g., 4 frames = 1 KB). Running **32 to 64+ concurrent goroutines** simultaneously is easily within budget.
* **Deterministic Cooperative Scheduling:** Yielding at function calls, loop back-edges, and channel operations eliminates data races on VM internals and avoids interrupt-driven preemption bugs. Every yield point is also a clean observation boundary for the AIM-65 NEO's slow-clock and LCD debugging.
* **Idiomatic Channel & `select` Patterns:** Producer/consumer pipelines, fan-in/fan-out workers, timeouts/heartbeats, and ping-pong state machines work with standard Go semantics.

#### Realistic Latency & Tradeoffs
* **Context-Switch Cost (Heap-Backed Mode):** Because `MVN` runs at 7 cycles/byte, swapping an active stack between Bank 0 and the heap costs about 3,600 cycles (about 0.45 ms) per 256-byte frame swapped in/out. A typical 4-frame goroutine switch takes **about 1.8 ms** (about 500+ switches/sec).
* **Fast-Path Optimization (Bank 0 Partitioning):** For workloads with a small number of shallow goroutines (e.g., <= 8 goroutines using <= 16 frames each), the scheduler can pin their frames directly in non-overlapping slices of the 32 KB Bank 0 cache. Switching between pinned goroutines skips `MVN` entirely and drops to **about 60–100 cycles (about 10 µs)**.
* **No True Parallelism or Preemption:** A CPU-bound goroutine without loop back-edge yields (or stuck inside a long C runtime call like a full GC sweep) will stall other goroutines until it yields or completes.
* **Hardware I/O Integration:** Blocking on keyboard input, serial/monitor I/O, or SD-DOS reads will block the VM unless polled non-blockingly inside the scheduler's idle loop (a natural Phase 6 enhancement for interactive concurrent apps).
---

## 7. Implementation Status, ISA Reference & Measured Benchmarks

All eight phases of the Go-on-65C816 blueprint are **complete and verified** via automated 3-way differential testing (`go run` vs. `gozc -run` vs. 65C816 AIM-65 NEO simulator) plus end-to-end SD-DOS shell execution.

### 7.1 Phase Completion Summary

| Phase | Milestone | Key Deliverables | Verification Gate |
| :--- | :--- | :--- | :--- |
| **Phase 0** | Architecture & ISA Spike | Validated 65C816 Direct Page frame model (`D`), 3-address register ISA, and `go/ssa` lowering | Passed |
| **Phase 1** | `gozc` Compiler & Ref VM | `go/packages` + `go/ssa` -> `.GOZ` serializer, `-disasm`, `-run` Reference VM | Passed |
| **Phase 2** | Minimal C VM on 65C816 | Calypsi C `.GOZ` loader & interpreter (`goz_vm.c`), 3-way pytest harness | Passed |
| **Phase 3** | 65816 Assembly Fast Path | `vm_asm.s` `.kbank` jump-table dispatch, Direct Page ALU/branches/calls, direct `JSL` to `Math_ROM.raw` | Passed (~19x speedup on `02_rec_fib.go`) |
| **Phase 4** | BiBOP Heap & Precise GC | 32 KB segregated-page BiBOP allocator, per-function 64-bit `ptrMask` Mark-and-Sweep GC, slices/strings/structs | Passed (`07_gc_stress.go` multi-cycle GC) |
| **Phase 5** | Cooperative Concurrency | Round-robin goroutine scheduler, Bank 0 partitioned stacks (`$2000-$9F00`), buffered/unbuffered channels | Passed (`05_chan.go`, `08_fanin.go`) |
| **Phase 6** | SD-DOS Integration | Native `/BIN/GO.PGZ` (40,991 bytes) packaged in `build/os_sd.img`; `SD> GO <file.goz>` | Passed (`test_go_pgz_via_sddos`) |
| **Phase 7** | Extended Go Features | Open-addressing hash maps (`maps.c`), heap closures, interface type descriptors + method dispatch, `defer`/`panic`/`recover` | Passed (`09_maps`-`12_defer_panic`) |
| **Phase 8** | Hardening & Documentation | Expanded to **57 automated tests** (56 3-way differential + 1 SD-DOS end-to-end), ISA & benchmark documentation | **57/57 Passed (0 regressions)** |
| **Phase 9** | Standard `"os"` File I/O & Slices | Standard Go `"os"` intrinsics (`ReadFile`, `WriteFile`, `Open`, `Create`, `OpenFile` + `O_APPEND`, `Read`/`Write`/`WriteString`/`Close`, `defer f.Close()`, `Remove`, `Rename`, `Mkdir`, `Chdir`, `Getwd`), `io.EOF`, `err.Error()`, `make([]T, n)`, sub-slicing, 4 KB BiBOP slots, 64 KB `.GOZ` bounds checks | **59/59 Passed (3-way + SD-DOS)** |
| **Phase 10** | FUZIX 0.5 Multi-Bank Port (`/bin/go`) | Shared OS HAL (`goz_os.h`), `MB81(code+1, bss+0, ram+6)` loader (`main_fuzix.c`), non-contiguous 4-bank BiBOP heap, FUZIX-safe ASM fast path (`vm_asm_fuzix.s`, `D = $0600`), two-layer preemption, POSIX `"os"` I/O (`GOZ_MAX_FILES=8`), SW/HW FPU parity, full host C VM parity | **58/58 Passed (3-way + FUZIX POSIX/FPU/ASM)** |

---

### 7.2 `.GOZ` Bytecode ISA Reference

All register operands (`Rd`, `Ra`, `Rb`) are pre-scaled Direct Page byte offsets (`$10, $14, ..., $FC`).

| Opcode Range | Mnemonics | Execution Path | Description |
| :--- | :--- | :--- | :--- |
| `0x00` | `OP_HALT` | ASM Fast Path | Clean VM termination |
| `0x01-0x03` | `OP_LOAD_I16`, `OP_LOAD_CONST`, `OP_MOV32` | ASM Fast Path | 16-bit sign-extended immediates, constant pool loads, 32-bit slot copies |
| `0x10-0x12` | `OP_JMP`, `OP_JZ`, `OP_JNZ` | ASM Fast Path | 16-bit absolute bytecode branches |
| `0x20-0x25` | `OP_ADD_I32`, `OP_SUB_I32`, `OP_MUL_I32`, `OP_DIV_I32`, `OP_MOD_I32`, `OP_NEG_I32` | ASM + `Math_ROM.raw` | 32-bit signed integer arithmetic (`MUL`/`DIV`/`MOD` via `JSL $25:0004-$25:0008`) |
| `0x26-0x2B` | `OP_CMP_LT/LE/EQ/NE/GT/GE_I32` | ASM Fast Path | 32-bit signed comparisons yielding `0`/`1` |
| `0x30-0x34` | `OP_ADD/SUB/MUL/DIV/NEG_F32` | `Math_ROM.raw` | IEEE-754 `float32` arithmetic via direct `JSL $25:001C-$25:0028` |
| `0x35-0x3C` | `OP_CMP_*_F32`, `OP_I32_TO_F32`, `OP_F32_TO_I32` | `Math_ROM.raw` | `float32` comparisons and `int32 <-> float32` conversions |
| `0x40-0x41` | `OP_CALL`, `OP_RET` | ASM Fast Path | Bank 0 Direct Page frame push/pop (`D +/- $0100`), goroutine-aware top-frame exit |
| `0x50-0x54` | `OP_PRINT_I32/F32/BOOL/SPACE/NL` | C Slow-Op | Console output via `libaim65neo.a` |
| `0x61-0x67` | `OP_LOAD32`, `OP_STORE32`, `OP_LOAD8`, `OP_STORE8`, `OP_FIELD_ADDR`, `OP_INDEX_ADDR1`, `OP_INDEX_ADDR4` | ASM Fast Path | Direct Bank `$08` 24-bit `[dp]` heap loads/stores and Direct Page struct/array address math |
| `0x60`, `0x68-0x6D` | `OP_ALLOC`, `OP_SLICE_FROM_ARR`, `OP_LEN`, `OP_LOAD_STR`, `OP_STR_TO_BYTES`, `OP_BYTES_TO_STR`, `OP_PRINT_STR` | C Slow-Op | BiBOP heap allocation, slice/string headers, and string I/O |
| `0x70-0x73`, `0x7F` | `OP_MAKE_CHAN`, `OP_GO`, `OP_CHAN_SEND`, `OP_CHAN_RECV`, `OP_GO_EXIT` | C Scheduler Trampoline | Goroutine spawn/exit and buffered/unbuffered channel send/recv with `D`/`Y` context switch |
| `0x74-0x78` | `OP_MAKE_MAP`, `OP_MAP_SET`, `OP_MAP_GET`, `OP_MAP_GET_OK`, `OP_MAP_DELETE` | C Slow-Op (`maps.c`) | Open-addressing hash maps (`int` & `string` keys, power-of-two growth) |
| `0x79-0x7E` | `OP_MAKE_CLOSURE`, `OP_CALL_CLOSURE`, `OP_MAKE_IFACE`, `OP_CALL_IFACE`, `OP_TYPE_ASSERT`, `OP_TYPE_ASSERT_OK` | C Scheduler Trampoline | Heap-allocated closure environments, interface boxing, dynamic method dispatch, type assertions |
| `0x80-0x84` | `OP_DEFER`, `OP_RUN_DEFERS`, `OP_PANIC`, `OP_RECOVER`, `OP_UNWIND` | C Scheduler Trampoline | Per-frame LIFO defer chains, panic unwinding, and `recover()` |
| `0x85` | `OP_YIELD` | C Scheduler Trampoline | Cooperative/preemptive goroutine yield (VIA Timer 1 safepoint on SD-DOS; deterministic VM quantum on FUZIX/Host) |
| `0x86-0x89` | `OP_MAKE_SLICE`, `OP_SUBSLICE`, `OP_SUBSLICE_LO`, `OP_LOAD_EOF` | C Slow-Op | Dynamic `make([]T, n)`, slice/string sub-slicing (`s[lo:hi]`), canonical `io.EOF` error handle |
| `0x90-0x9A` | `OP_OS_READ_FILE`, `OP_OS_WRITE_FILE`, `OP_OS_OPEN_FILE`, `OP_OS_FILE_READ`, `OP_OS_FILE_WRITE`, `OP_OS_FILE_CLOSE`, `OP_OS_REMOVE`, `OP_OS_RENAME`, `OP_OS_MKDIR`, `OP_OS_CHDIR`, `OP_OS_GETWD` | C Slow-Op (`goz_os.h`) | Standard Go `"os"` file & directory intrinsics backed by SD-DOS (`libaim65neo.a`) or FUZIX POSIX (`open`/`read`/`write`/`close`, `unlink`/`rename`/`mkdir`/`chdir`/`getcwd`) |

---

### 7.3 Compiler (`gozc`) Flags & Usage

```bash
# Compile Go source to .GOZ bytecode
gozc -o prog.goz prog.go

# Execute directly in the Go Reference VM (host)
gozc -run prog.go

# Disassemble .GOZ header, constant pool, function table (with ptrMask), and bytecode
gozc -disasm prog.goz

# Run on AIM-65 NEO under SD-DOS
SD> GO PROG.GOZ

# Run the exact same .GOZ binary on AIM-65 NEO under FUZIX 0.5
$ /bin/go prog.goz
```

---

### 7.4 AIM-65 NEO Runtime Limits & Memory Footprint

| Resource | Implemented Limit | Notes |
| :--- | :--- | :--- |
| **`/BIN/GO.PGZ` Binary Size** | **42,534 bytes** | Fits in a single 64 KB SRAM bank (`Bank2_RAM`) or Flash Bank `$26` |
| **Max `.GOZ` File Size** | **Up to 64 KB (65,535 B)** | Enforced at compile time (`gozc`) and load time (`GO.PGZ`); streamed directly into Bank `$01` (`$01:0000-$01:FFFF`) |
| **Direct Page Slots / Frame** | **60 slots** (240 B, `$10-$FC`) | 4 bytes per slot; statically typed with 64-bit `ptrMask` |
| **Max Frames / Consts / Funcs** | **128 / 256 / 128** | `GOZ_MAX_FRAMES`, `GOZ_MAX_CONSTS`, `GOZ_MAX_FUNCS` |
| **Concurrent Goroutines** | **8 x 16 frames** | `GOZ_MAX_GOROUTINES = 8`; partitioned in Bank 0 (`$00:2000-$00:9F00`) |
| **Channels & Defers** | **16 channels / 32 defers** | `GOZ_MAX_CHANS = 16`, `GOZ_MAX_DEFERS = 32` |
| **BiBOP GC Heap** | **256 KB** (64 x 4 KB pages) | Mapped in Banks `$08-$0B` (`$08:0000-$0B:FFFF`), size classes 16 B–4,096 B, unzeroed at startup |
| **Open Files (`*os.File`)** | **4 concurrent handles** | `GOZ_MAX_FILES = 4`; auto-closed on VM exit; `os.ReadFile` max 4,096 B |
| **Hash Maps** | **32 active maps** | `GOZ_MAX_MAPS = 32`; dynamic power-of-two bucket arrays |
---

### 7.5 Concurrency Verification Strategy

Because the Go parser and SSA frontend (`go/packages`, `go/ssa`) come directly from the official Go toolchain, language-level type and syntax compliance is guaranteed by construction. Runtime concurrency correctness is verified across **8 dedicated 3-way differential concurrency tests** (`go run` vs. `gozc -run` vs. 65C816 simulator):

* **Unbuffered Rendezvous (`05_chan.go`):** Direct sender-to-receiver handoff (`cap == 0`) with blocking and wake-up.
* **Bidirectional Ping-Pong (`p8_21_ping_pong.go`):** Two goroutines alternating across two unbuffered channels, verifying symmetric context switches.
* **3-Stage Pipeline (`p8_22_pipeline_3stage.go`):** `gen -> double -> main` connected by two buffered channels.
* **Ring-Buffer Wraparound (`p8_23_buf_wraparound.go`):** 25 items streamed through a `cap == 3` buffer, exercising circular `head`/`tail` modulo wraparound and full/empty blocking.
* **Multi-Worker Fan-In (`08_fanin.go`, `p8_24_multi_worker_fanin.go`):** 2 to 4 concurrent worker goroutines contending on a shared buffered channel.
* **Nested Goroutine Spawning (`p8_25_nested_spawn.go`):** A spawned goroutine spawning a child goroutine (`main -> parent -> leaf`) and exiting cleanly via `OP_GO_EXIT`.
* **GC During Channel Blocking (`p8_26_gc_during_chan.go`):** Concurrent 64-byte struct allocations across producer and consumer while blocking on channel operations, verifying multi-goroutine root scanning preserves blocked frames.

---

### 7.6 Measured 65C816 Simulator Benchmarks

Measured on the 65C816 AIM-65 NEO simulator (`go_neo/bench_neo.py`, 4.0 cycles/instr @ 8 MHz, lazy 8.2 ms VIA Timer 1 preemption, ASM heap/addressing fast path, unzeroed startup):

```text
/BIN/GO.PGZ size: 42534 bytes

Benchmark            GOZ Bytes   65C816 Steps  Est ms @ 8MHz
--------------------------------------------------------------
01_fib.go                  168        567,500        283.75
02_rec_fib.go              150      1,115,000        557.50
02_sort.go                 415        606,000        303.00
03_strrev.go               205        573,500        286.75
04_float32.go              186        561,000        280.50
07_gc_stress.go            205     13,051,500       6525.75
05_chan.go                 221        601,500        300.75
09_maps.go                 339        695,500        347.75
10_closures.go             274        598,500        299.25
11_interfaces.go           671        602,000        301.00
12_defer_panic.go          342        631,500        315.75
```

**Assembly Fast-Path Speedup (Phase 2 C Baseline vs. Current ASM VM):**
* `02_rec_fib.go` (`fib(15)`): dropped from **~22,000,000** 65C816 instructions in the Phase 2 C `switch` VM to **1,115,000** instructions (**~19.7x speedup**).

---

## 8. Post-Phase 8 Hardening & Performance Optimization

### 8.1 Zero-BSS Direct Bank `$01` Streaming Loader & Unzeroed Bank `$08` Heap
* **Eliminated 48 KB BSS Staging Buffer:** `main_neo.c` streams `.GOZ` files directly into Bank `$01` (`$01:0000-$01:FFFF`), removing the 16 KB/32 KB staging ceiling while keeping `/BIN/GO.PGZ` compact (**42,534 bytes**).
* **256 KB Unzeroed Heap (`$08:0000-$0B:FFFF`):** The BiBOP GC heap is scaled to 64 x 4 KB pages (256 KB) across Banks `$08-$0B` without bulk memory zeroing on boot, with 32-bit page-offset arithmetic in `gc_mark_handle()` and 24-bit `[dp]` indirect-long addressing in `vm_asm.s`.

### 8.2 Lazy VIA Timer 1 Preemption (`IRQV4_FAR` & `OP_YIELD`)
* **Hardware Timer ISR (8.2 ms Quantum):** `goz_preempt_init()` / `goz_preempt_fini()` in `go_neo/vm/goz_vm.c` configure VIA Timer 1 in continuous free-run mode (`$FFFF` = ~65,536 cycles / ~8.2 ms @ 8 MHz) and install a 24-byte `IRQV4_FAR` (`$00:A4EA`) ISR stub at `$00:B002` that acknowledges `T1CL`, sets `$00:B000`, and tail-chains via a patched `JML` (`$5C`) to the saved 24-bit `IRQV4_FAR` vector.
* **Lazy Arming & Yield Short-Circuit:** Timer 1 stays masked until `OP_GO` spawns a second goroutine, and is masked again in `OP_GO_EXIT` when active goroutines drop back to `<= 1` (zero IRQ overhead for single-goroutine programs; `02_rec_fib.go` improved from 5.28M to 966.5k steps). `OP_YIELD` (`0x85`) also short-circuits if `sched_pick_next()` selects the same goroutine.
* **Safepoint Dispatch:** `goz_asm_run` in `go_neo/vm/vm_asm.s` saves/restores `P` (`PHP`/`PLP`) and runs `CLI` on entry; non-zero `$00:B000` dispatches `OP_YIELD`, preempting CPU-bound spin loops (`p8_41_preempt_spin.go`).

### 8.3 Native 16-Bit IRQ Vector Fix (`src/monitor_vectors.s`)
* **Fix:** `NAT_IRQ_BOOT` now executes `CLD` and jumps directly to `IRQV1`, preserving 16-bit `X`/`Y`, `M`/`X` widths, and `DBR` (previously clobbered by `SEP #$30` and `PLB`).

### 8.4 Assembly Fast Path for Heap & Addressing Ops (`vm_asm.s`)
* **Direct Bank `$08` Access (`0x61-0x64`):** `OP_LOAD32`, `OP_STORE32`, `OP_LOAD8`, and `OP_STORE8` translate handles (`h - $1000 + $080000`) directly in 65816 assembly and access Bank `$08` via 24-bit `[dp]` indirect-long addressing, avoiding the C slow-op trampoline.
* **Direct Page Address Math (`0x65-0x67`):** `OP_FIELD_ADDR`, `OP_INDEX_ADDR1`, and `OP_INDEX_ADDR4` execute inline in 16-bit assembly, cutting `02_sort.go` from 586.5k to 453.5k steps and `07_gc_stress.go` from 11.90M to 10.11M steps.

### 8.5 Running the Benchmark Suite
```bash
make go-vm && python3 go_neo/bench_neo.py
```

### 8.6 Standard `"os"` File I/O Intrinsics & Error Model (`0x86–0x9A`)
* **Zero-Cost `error` & `io.EOF` Integration:** `nil` errors are represented as `0`; non-nil runtime errors use a built-in interface header `[tid = 0xFFFE][str_hdr_handle]`. `OP_CALL_IFACE` short-circuits `Error()` on `tid == 0xFFFE` directly to the string handle without pushing a call frame. `io.EOF` is interned as a GC-rooted singleton error handle (`OP_LOAD_EOF`) so `err == io.EOF`, `err != nil`, and `err.Error()` match standard Go.
* **Host-Independent `os.OpenFile` Flags:** `gozc` normalizes compile-time `os.O_*` constants into portable Go-NEO flag bits (`NEO_FLAG_WRONLY`, `NEO_FLAG_CREATE`, `NEO_FLAG_TRUNC`, `NEO_FLAG_APPEND`) and rejects unsupported `os.O_RDWR` at compile time.
* **`defer f.Close()` Trampoline:** `compiler.go` synthesizes a 1-instruction `__os_file_close_defer` function whenever `defer f.Close()` is used, ensuring files flush and close cleanly during both normal returns and panic unwinding. Any remaining open handles in the 4-slot `vm->files[]` table are automatically closed on VM exit.

---

## 9. Multi-Target Architecture (`goz_os.h`) & FUZIX 0.5 Port (`/bin/go`)

The VM core (`go_neo/vm/goz_vm.c`, `goz_vm.h`, `maps.c`) now builds cleanly from a single shared codebase for three mutually exclusive targets selected in `go_neo/vm/goz_os.h`:

| Target Macro | Output Binary | Frame / Heap Memory | Preemption Mechanism | Math Backend | File I/O |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `GOZ_TARGET_SDDOS` | `/BIN/GO.PGZ` (42.5 KB) | Fixed Bank `$00:2000` frames + Bank `$08–$0B` heap | VIA Timer 1 ISR (`$00:B002` -> `$00:B000`, 8.2 ms) | Direct `JSL $25:00xx` + `<aim65neo/math32.h>` | SD-DOS (`libaim65neo.a`, 4 open files) |
| `GOZ_TARGET_FUZIX` | `/bin/go` (59.2 KB, `MB81(1,0,6)`) | Dynamic `ram_extra[1]` frames (`$1000..$8FFF`) + 4 non-contiguous `ram_extra[2..5]` heap banks | Two-layer: FUZIX kernel VIA Timer 1 (processes) + VM quantum counter (goroutines: 64 branches ASM / 128 ops C) | Direct `JSL $25:00xx` + `<neo_math.h>` (`libm.a`) | Native POSIX syscalls via Bank-0 bounce buffer (8 open files) |
| `GOZ_TARGET_HOST` | `goz_vm_host` (macOS/Linux) | Host static arrays | Deterministic C loop quantum (128 ops) | Host C math | Host POSIX `stdio`/`unistd` |

### Key Shared Core Improvements
* **Full Host C VM Parity:** `goz_sched_op()` (`0x70–0x85`: goroutines, channels, closures, interfaces, `defer`/`panic`/`recover`, `OP_YIELD`) and hash-map dispatch (`0x74–0x78`) are enabled across all three targets, allowing all 58 fixtures in `go_neo/tests/` to be verified on `goz_vm_host` in seconds.
* **Exact IEEE-754 `OP_NEG_F32`:** Both the C loop and assembly fast paths flip bit 31 (`^ 0x80000000UL`) directly, preserving `-0.0f` semantics identically across host, SD-DOS, FUZIX SW Math ROM, and Teensy 4.1 HW FPU.
* **FUZIX-Safe Assembly Fast Path (`vm_asm_fuzix.s`):** Keeps Calypsi's Direct Page untouched (`D = $0600`), sets `DBR = ram_extra[1]`, fetches bytecode via indirect-long `[0x00],y`, and translates non-contiguous 4-bank heap handles via a 4-word DP lookup table — achieving up to **~19.6x** pure-VM speedup on `02_rec_fib.go`.

For full FUZIX architecture, memory maps, preemption details, and CLI reference, see:
* [Go-NEO on FUZIX 0.5 — Programmer's Manual](../Fuzix_UNIX/Go_VM/Go_FUZIX_Programmer_Manual.md)
* [Go-NEO VM on FUZIX 0.5 — Implementation Specification](../Fuzix_UNIX/Go_VM/fuzix_GO_VM_specification.md)
