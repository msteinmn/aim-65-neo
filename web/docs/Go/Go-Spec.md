# Go on 65C816 (AIM-65 NEO) — Architecture Specification & Implementation Blueprint

This blueprint defines a split-architecture Go execution system targeting the AIM-65 NEO (65C816 @ 8 MHz, 2 MB SRAM, 512 KB Flash):

* **Part A (Target):** A 65C816 register-based bytecode VM written in a hybrid of 65816 assembly and Calypsi C, aligned with `neo_system.scm`.
* **Part B (Host):** A Mac-hosted compiler (`gozc`) written in Go that lowers Go source via `go/packages` and `go/ssa` into a compact, little-endian bytecode container (`.GOZ`).

---

## 1. Architectural Corrections & Design Decisions

The following table reconciles the initial draft strategy with 65C816 hardware constraints, VM engineering tradeoffs, and the AIM-65 NEO memory map. These decisions are binding for the rest of the specification.

| Area | Initial Draft Proposal | Revised Blueprint Decision | Rationale |
| :--- | :--- | :--- | :--- |
| **Call Frames** | Contradictory: heap-allocated (Part 1) vs. 32 KB Bank 0 bump arena (Part 2). | **Bank 0 Active Frame Cache + Heap Backing.** Active goroutine runs in Bank 0 (`$00:2000–$00:9FFF`) via `D`; on context switch or overflow, frames spill to heap (`$08–$1E`) via `MVN`. | Preserves 3-cycle Direct Page access without capping total frames across all goroutines to 128, and stays strictly inside `Bank0RAM` (`$00:0200–$00:9FFF`). |
| **Interior Pointers** | Sorted allocation table + binary search, or compaction handles. | **Fat Slice/String Headers + BiBOP Allocator.** Slices store `{base_ptr, offset, len, cap}`; heap uses 4 KB segregated size-class pages (BiBOP). | Eliminates interior pointers for slices/strings entirely and resolves `&s.field` / `&arr[i]` to object headers in O(1) bit-masking. |
| **Heap Upper Bound** | Heap across `$08:0000–$1F:FFFF` (~1.5 MB). | **Heap across `$08:0000–$1E:FFFF` (1,472 KB / 368 × 4 KB pages).** | `Bank1F_System_BSS` (`$1F:0000–$1F:FFFF`) is dedicated to SD-DOS and Editor BSS/data and must remain untouched. |
| **Pointer Slot Safety** | Per-function 64-bit `ptrMask` with no init requirement noted. | **Mandatory Zero-Init on Entry.** `CALL` zeros all pointer slots (or the active frame) before execution. | Prevents GC from tracing stale garbage if collection triggers before a pointer slot is first assigned. |
| **Multi-Slot Values** | Unaddressed in 60-slot Direct Page frame. | **Large-Value Spilling.** Scalars, pointers, and small headers live in DP slots; structs/arrays > 16 bytes allocate on the heap with a pointer in the slot. | Prevents modest Go structs or arrays from exhausting the 240-byte Direct Page frame. |
| **Bytecode Ceiling** | `DBR` pinned to a single 64 KB bytecode bank. | **Single-Bank User Code (`Bank1_RAM`) + C Runtime Libs** (v1), with `DBR` saved in frame header for future multi-bank expansion. | Keeps hot dispatch fast while preventing linked stdlib code (`fmt`, `strconv`) from overflowing 64 KB. |
| **`MVN`/`MVP` Speed** | Estimated at ~2 cycles/byte. | **Budgeted at 7 cycles/byte** (actual 65C816 hardware timing). | Still ~2× faster than manual loops, but avoids unrealistic performance projections. |
| **Phase Ordering** | Concurrency deferred to Phase 7 (after maps/interfaces/defer). | **Concurrency pulled forward to Phase 5** (right after slices/GC). | Delivers the highest-value 65C816 milestone (goroutines + channels on LCD/slow-clock) before heavy dynamic-type plumbing. |

---

## 2. Language Scope & Semantics

* **Integer Width:** `int` and `uint` are strictly **32-bit** for Go spec conformance. Users may use `int16` / `uint16` explicitly for speed.
* **Strings:** Immutable UTF-8 byte sequences. `s[i]` yields `byte`; `for _, r := range s` decodes `rune` (`int32`).
* **Static Typing:** No tagged values at runtime. The compiler emits type-specific opcodes (`ADD_I32`, `ADD_I16`, `CMP_I32`) and static GC pointer maps.

| Tier | Features |
| :--- | :--- |
| **Core (Phases 1–5)** | `int32`, `int16`, `byte`, `bool`, `string`, `rune`; functions & multiple returns; `struct`, arrays, slices (`append`, `copy`, sub-slicing); pointers (no arithmetic); `for`, `if`, `switch`, `range`; goroutines (`go`), channels (`chan`, `select`), `sync.Mutex`/`WaitGroup`; basic `fmt.Println`/`Printf`. |
| **Extended (Phases 6–7)** | Maps; interfaces & type assertions; closures; `defer`, `panic`, `recover`; `strconv`, `strings`, SD-DOS file I/O. |
| **Excluded (Cut)** | Generics, `reflect`, `unsafe`, `cgo`, `complex64/128`, `float32/64` (deferred indefinitely), multi-package dependency graphs beyond single-package + built-in runtime stubs. |

---

## 3. Part A: 65C816 Bytecode Interpreter Specification (AIM-65 NEO Target)

### 3.1 Target Memory Map (Aligned with `neo_system.scm`)

#### Bank 0 (`$00:0000–$00:FFFF`)
| Address Range | Size | `neo_system.scm` Region | Go VM Usage |
| :--- | :--- | :--- | :--- |
| `$00:0000–$00:00CF` | 208 B | System / Monitor ZP | Untouched by Go VM. |
| `$00:00D0–$00:00FE` | 47 B | `DirectPage` (`direct_page`) | Calypsi C runtime direct page (restored by C-call trampoline). |
| `$00:0100–$00:01FF` | 256 B | `HardwareStack` (`stack`) | 65C816 hardware stack (`S`). |
| `$00:0200–$00:1FFF` | 7.5 KB | `Bank0RAM` (`data`, `bss`) | VM C globals, 512 B `OPTAB`, 368 B BiBOP page table, GCB table. |
| `$00:2000–$00:9FFF` | 32 KB | `Bank0RAM` (Frame Cache) | **Active Goroutine Frame Cache** (128 × 256-byte aligned Direct Page frames). |
| `$00:A000–$00:AFFF` | 4 KB | *(Unmapped / I/O)* | Strictly untouched. |
| `$00:B000–$00:DFFF` | 12 KB | `Bank0_LanguageRAM` | Optional hot assembly overlay / scratch; free for language ROM overlays when VM is not running. |
| `$00:E000–$00:FFFF` | 8 KB | `MonitorROM` | Monitor ROM, `calypsi_api_table` (`$00FF84`), `monitor_trampolines` (`$00FF80`), vectors. |

#### Extended SRAM (`$01:0000–$1F:FFFF`, 2 MB Pool) & Flash (`$20:0000–$27:FFFF`, 512 KB)
| Address Range | Bank(s) | Size | `neo_system.scm` Region | Go VM Usage |
| :--- | :--- | :--- | :--- | :--- |
| `$01:0000–$01:FFFF` | Bank `$01` | 64 KB | `Bank1_RAM` | Loaded `.GOZ` bytecode blob (`DBR` target). |
| `$02:0000–$07:FFFF` | Banks `$02–$07` | 384 KB | `Bank2_RAM–Bank7_RAM` | VM executable (if RAM-loaded), `.GOZ` constant pool, function/type descriptors. |
| `$08:0000–$1E:FFFF` | Banks `$08–$1E` | 1,472 KB | `Bank8_RAM–Bank1E_RAM` | **GC Heap** (368 × 4 KB BiBOP pages: objects, strings, slices, suspended goroutine stacks). |
| `$1F:0000–$1F:FFFF` | Bank `$1F` | 64 KB | `Bank1F_System_BSS` | **Reserved** (`sd_dos_bss`, `sd_dos_data`, `editor_bss`). Strictly untouched. |
| `$20:0000–$24:FFFF` | Banks `$20–$24` | 320 KB | System & Language ROMs | SD-DOS, Editor, Monitor, Disasm, BASIC, Forth, PL/65, Pascal. |
| `$25:0000–$27:FFFF` | Banks `$25–$27` | 192 KB | Available Flash | Optional permanent Flash residency for the Go VM binary. |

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

### 3.4 Bytecode ISA & C-Call Trampoline

* **Encoding:** Byte-aligned, variable-length (2 to 4 bytes). Operands are **pre-scaled Direct Page byte offsets** (`$10`, `$14`, etc.), eliminating runtime `ASL` shifts.
  * 2-byte: `[op] [Ra]` (e.g., `INC_I32`, `RET_VOID`, `JMP_REL8`)
  * 3-byte: `[op] [Ra] [Rb]` (2-address ALU, `MOV`, `LOAD_IMM8`)
  * 4-byte: `[op] [Ra] [Rb] [Rc]` (3-address ALU, `CALL`, `LOAD_CONST16`, `JMP_ABS16`)
* **Dispatch:** `LDA $0000,Y` fetches opcode + first operand; opcode indexes a 256-entry `OPTAB` via `JMP (OPTAB,X)` (~22–25 cycles).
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
| **65816 Assembly (~15% LOC, ~90% cycles)** | `crt0.s`, `dispatch.s`, `ops_alu.s`, `ops_mem.s`, `ops_flow.s`, `math32.s`, `mvn_copy.s`, `trampoline.s` | CPU init, main dispatch loop, top ~20 hot opcodes, 32-bit mul/div, `MVN`/`MVP` wrappers, C-call trampoline. |
| **Calypsi C (~85% LOC, ~10% cycles)** | `loader.c`, `heap_bibop.c`, `gc.c`, `slice_str.c`, `sched.c`, `chan.c`, `maps.c`, `iface.c`, `rt_fmt.c`, `stepper.c` | `.GOZ` loader, BiBOP allocator, mark-sweep GC, slices/strings/maps/interfaces, scheduler, channels, I/O wrappers (`calypsi_api_table` / SD-DOS), bytecode debugger. |

*(All C modules must remain host-compilable with `clang`/`gcc` so the allocator, GC, and scheduler can be unit-tested natively on the Mac at full speed.)*

---

## 4. Part B: Mac-Hosted Compiler & Toolchain Specification (`gozc`)

### 4.1 Host Architecture

Written in Go (`gozc`), leveraging the official Go standard library and `golang.org/x/tools`:
* **`go/packages` & `go/types`:** Full spec-compliant parsing, type checking, constant folding, and method-set resolution.
* **`golang.org/x/tools/go/ssa`:** Lowers Go AST into typed Static Single Assignment basic blocks with explicit control flow, desugared closures, and explicit `Alloc`/`Extract` operations.

### 4.2 Compilation Pipeline

1. **Load & Type-Check:** Load target `.go` file(s) via `packages.Load` and build SSA via `ssautil.AllPackages`.
2. **Subset Validator:** Walk all reachable `*ssa.Function` bodies. Immediately abort with `file:line` diagnostics if any cut feature (`float`, `unsafe`, `reflect`, etc.) is encountered.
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
|  Tags: 0x01=INT32, 0x02=STRING_UTF8, 0x03=TYPE_DESC   |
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
* **`gozc -run prog.goz`:** Executes `.GOZ` in a ~400-line **Go Reference VM** implementing the exact same ISA and frame semantics.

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
2. Implement SSA lowering for `int32`/`int16`/`bool`, locals, branches, calls, multiple returns, and `fmt.Println`.
3. Implement `gozc -run` (Go Reference VM) and wire up 2-way differential testing (`go run` vs. `gozc -run`).
* **Gate:** 10 core Go test programs compile to `.GOZ` and match `go run` output in the Reference VM.

### Phase 2 — Minimal C VM on 65C816
1. Implement `.GOZ` loader (loading bytecode into `Bank1_RAM`) and C `switch`-based dispatch loop in Calypsi C.
2. Implement Bank 0 frame allocation (`$00:2000–$00:9FFF`), integer ops, branches, calls, and `fmt.Println` via `calypsi_api_table` (`$00FF84`).
3. Build the bytecode-level stepper/tracer (`-trace` flag dumping `IP`, opcode, and active slots).
* **Gate:** All Phase 1 test programs pass 3-way differential testing on the 65C816 simulator.

### Phase 3 — Assembly Fast Path & C Trampoline
1. Profile opcode frequencies on the C VM using the Phase 1 corpus.
2. Implement `trampoline.s` (switching `D` between VM frame and Calypsi `$0000` / `$00D0–$00FE`).
3. Replace dispatch + top ~20 opcodes (`MOV`, ALU, branches, `CALL`/`RET`, `LOAD_CONST`) + 32-bit mul/div + `MVN` block copy in 65816 assembly, verifying against the 3-way test suite after each batch.
* **Gate:** 3-way differential suite passes with >= 2× speedup over the C baseline.

### Phase 4 — BiBOP Heap, Slices, Strings & Precise GC
1. Implement `heap_bibop.c` (`$08:0000–$1E:FFFF`) and `gc.c` (with native Mac unit tests first).
2. Add string literals, UTF-8 `range` decoding, structs, arrays, fat-header slices (`append`, `copy`, sub-slicing), and zero-init on `CALL`.
3. Add heap-allocation opcodes to `gozc` and the VM.
* **Gate:** An allocation-heavy stress loop (creating/discarding thousands of slices and strings) runs indefinitely in the 1,472 KB heap without leaking, crashing, or touching `Bank1F_System_BSS`.

### Phase 5 — Cooperative Concurrency (Goroutines & Channels)
1. Implement GCBs, cooperative yield points (calls, back-edges, channel ops), and Bank 0 frame-cache `MVN` swap in `sched.c` + `mvn_copy.s`.
2. Implement buffered/unbuffered channels (`make(chan T, n)`, send, recv, `close`) and `select`.
3. Implement `sync.Mutex` and `sync.WaitGroup`.
* **Gate:** Multi-goroutine producer/consumer and ping-pong channel programs run cleanly on the simulator and AIM-65 NEO hardware (observable via slow-clock / LCD).

### Phase 6 — Runtime Library & SD-DOS Integration
1. Implement `fmt.Printf` core verbs (`%d`, `%x`, `%s`, `%v`, `%t`), `strconv`, and `strings` helpers.
2. Wrap `sddos_api.s` for basic file read/write.
3. Integrate `.GOZ` execution into the SD-DOS `RUN` command (and optionally assign a Flash bank in `$25:0000–$27:FFFF` for the VM binary).
* **Gate:** A non-trivial utility reading/writing SD card files executes natively on the AIM-65 NEO.

### Phase 7 — Extended Go Features
1. Implement hash maps (`maps.c` — open addressing, power-of-two growth).
2. Implement interfaces (type descriptors + method dispatch tables) and closures (heap-allocated environment structs).
3. Implement `defer`, `panic`, and `recover` (per-frame defer chain unwinding).
* **Gate:** Idiomatic Go programs using maps, interfaces, closures, and `defer` pass 3-way differential testing.

### Phase 8 — Hardening & Documentation
1. Expand the differential test suite to 50+ edge-case programs (deep recursion, GC during channel block, slice aliasing, UTF-8 edge cases).
2. Document the `.GOZ` ISA, compiler flags, and AIM-65 NEO runtime limits.
* **Gate:** Zero regressions across the full 3-way differential suite on both simulator and hardware.

## 6. Performance, Footprint & Concurrency Expectations

### 6.1 Expected Performance (65C816 @ 8 MHz)

Because a register VM executes roughly 2–3× fewer instructions per source statement than a stack VM, raw bytecode-per-second numbers translate into higher effective throughput than a classic stack interpreter.

| Configuration / Operation | Estimated Cost | Effective Throughput @ 8 MHz |
| :--- | :--- | :--- |
| **Phase 2 (C `switch` VM)** | ~100–300 cycles / VM op | ~25K–80K VM ops/sec (comparable to interpreted BASIC) |
| **Phase 3 (ASM Dispatch + Hot Ops)** | ~50–65 cycles / VM op (~23 dispatch + 25–40 handler) | **~120K–160K VM ops/sec** (comparable to threaded Forth) |
| **32-bit `ADD` / `SUB` / `AND` / `OR`** | ~25–40 cycles (handler) | ~130K+ ops/sec including dispatch |
| **32-bit `MUL` / `DIV` (software)** | ~350–600 cycles (mul) / ~700–1,000 cycles (div) | ~8K–20K ops/sec (primary arithmetic bottleneck) |
| **Block Copy (`MVN`/`MVP`)** | 7 cycles / byte (+ save/restore overhead) | ~1.1 MB/sec (fast `copy()`, slice growth, and frame swaps) |
| **C-Call Trampoline (slow path)** | ~50–70 cycles round-trip | Negligible relative to GC, maps, channels, or SD I/O |
| **GC Mark-Sweep Pause** | Proportional to live objects + heap pages | ~5–30 ms for typical interactive workloads; higher on full 1.47 MB heap |

**Practical takeaway:** Interactive tools, parsers, state machines, text/SD-DOS utilities, and concurrent demos will feel snappy. Tight 32-bit multiply/divide-heavy numerical loops (e.g., Mandelbrot, DSP) will be noticeably slow unless written with `int16` or backed by assembly intrinsics.

---

### 6.2 Runtime Size & Memory Footprint

The target VM is designed to fit comfortably in a single 64 KB bank, allowing it to live either in Extended SRAM (`Bank2_RAM`) during development or permanently in one of the available Flash banks (`$25:0000–$27:FFFF`).

| Component | Estimated Size | Placement (`neo_system.scm`) |
| :--- | :--- | :--- |
| **65816 Assembly Core** (`dispatch`, hot ops, `math32`, `mvn`, `trampoline`) | ~4–6 KB | `Bank2_RAM` or Flash Bank `$25` |
| **Calypsi C Core** (loader, BiBOP heap, GC, slices, strings, scheduler, channels) | ~18–26 KB | `Bank2_RAM` or Flash Bank `$25` |
| **Extended C Runtime** (`fmt`, `strconv`, maps, interfaces, `defer`, stepper) | ~12–18 KB | `Bank2_RAM` or Flash Bank `$25` |
| **Total VM Binary** | **~34–50 KB** | Fits within a single 64 KB bank |
| **Static Bank 0 Runtime Data** (`OPTAB` 512 B, BiBOP table 368 B, GCBs ~1.5 KB, C globals) | ~4–5 KB | `Bank0RAM` (`$00:0200–$00:1FFF`, 7.5 KB available) |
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
* **Context-Switch Cost (Heap-Backed Mode):** Because `MVN` runs at 7 cycles/byte, swapping an active stack between Bank 0 and the heap costs about 3,600 cycles (about 0.45 ms) per 256-byte frame swapped in/out. A typical 4-frame goroutine switch takes **~1.8 ms** (~500+ switches/sec).
* **Fast-Path Optimization (Bank 0 Partitioning):** For workloads with a small number of shallow goroutines (e.g., <= 8 goroutines using <= 16 frames each), the scheduler can pin their frames directly in non-overlapping slices of the 32 KB Bank 0 cache. Switching between pinned goroutines skips `MVN` entirely and drops to **about 60–100 cycles (about 10 µs)**.
* **No True Parallelism or Preemption:** A CPU-bound goroutine without loop back-edge yields (or stuck inside a long C runtime call like a full GC sweep) will stall other goroutines until it yields or completes.
* **Hardware I/O Integration:** Blocking on keyboard input, serial/monitor I/O, or SD-DOS reads will block the VM unless polled non-blockingly inside the scheduler's idle loop (a natural Phase 6 enhancement for interactive concurrent apps).
