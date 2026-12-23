# Go-NEO — Go Compiler (`gozc`) & 65C816 Bytecode VM (`go_neo/`)

`go_neo/` implements a split-architecture **Go** execution environment for the **AIM-65 NEO** (WDC W65C816S) targeting both **SD-DOS** and **FUZIX 0.5** from a single shared VM codebase:

* **Host Compiler (`gozc/`):** A macOS/Linux compiler written in Go (`go/packages`, `go/types`, `golang.org/x/tools/go/ssa`) that lowers Go source into compact little-endian **`.GOZ`** register-based bytecode, with built-in `-disasm` and `-run` (Go Reference VM) verification modes. The exact same `.GOZ` binary runs unmodified on Host, SD-DOS, and FUZIX 0.5.
* **SD-DOS Target VM (`vm/` -> `/BIN/GO.PGZ`):** A hybrid **65C816 assembly + Calypsi C** register VM (`42,534` bytes) that streams `.GOZ` bytecode into Bank `$01`, executes hot opcodes in `vm_asm.s` using Direct Page (`D`) call frames, calls Flash Bank `$25` **`Math_ROM.raw`** via `JSL`, and runs a 256 KB BiBOP GC with lazy VIA Timer 1 goroutine preemption.
* **FUZIX 0.5 Target VM (`vm/` -> `/bin/go`):** An **`MB81(code+1, bss+0, ram+6)`** multi-bank Unix executable (`59,157` bytes, 8 dynamic 64 KiB SRAM banks) with a FUZIX-safe 65C816 assembly fast path (`vm_asm_fuzix.s`, preserving `D = $0600`), non-contiguous 4-bank 256 KiB BiBOP GC heap, two-layer preemption (FUZIX kernel VIA Timer 1 for processes + deterministic VM quantum preemption for goroutines), native POSIX `"os"` file I/O, Unix pipes/redirection, and Bank `$25` Math ROM / Teensy 4.1 HW FPU acceleration.

---

## Directory Layout

| Path | Role |
|---|---|
| `gozc/` | Host Go-to-`.GOZ` compiler (`compiler.go`, SSA lowering, subset validator, `ptrMask` builder, `.GOZ` serializer, `-disasm`, and `-run` Reference VM). |
| `vm/` | Shared multi-target VM (`goz_os.h` HAL, `goz_vm.c`/`maps.c` core runtime/GC/scheduler/POSIX & SD-DOS `os` I/O, `vm_asm.s` + `main_neo.c` for SD-DOS `/BIN/GO.PGZ`, `vm_asm_fuzix.s` + `main_fuzix.c` for FUZIX `/bin/go`, `main_host.c` for `goz_vm_host`). |
| `bench/` | Go benchmark source programs (`01_fib.go`, `02_rec_fib.go`, `02_sort.go`, `03_strrev.go`, `04_float32.go`, `05_chan.go`, `07_gc_stress.go`, `09_maps.go`, `10_closures.go`, `11_interfaces.go`, `12_defer_panic.go`). |
| `bench_neo.py` | 65C816 simulator benchmark runner reporting `.GOZ` size, exact 65C816 instruction counts, and estimated ms @ 8 MHz. |
| `tests/` | Go differential test corpus (50+ `.go` programs covering arithmetic, `float32`, slices, UTF-8 strings, channels, fan-in, maps, closures, interfaces, `defer`/`panic`/`recover`, preemption, and `"os"` file I/O). |
| `tools/` | Supporting build/packaging scripts for `go_neo/`. |
| `vm_spike/` | Phase 0 architecture and ISA spike prototypes (retained for reference). |
| `build/` | *(Generated)* Host binaries (`build/phase2/gozc`, `build/phase2/goz_vm_host`) and intermediate artifacts. |

---

## Architecture & Memory Map

### Target Memory Layout (`GO.PGZ` under SD-DOS)

| Address Range | Bank | Size | Usage |
|---|---|---|---|
| `$00:0000–$00:00FF` | `$00` | 256 B | Monitor ZP (`$00–$CF`) + Calypsi C Direct Page (`$D0–$FE`) |
| `$00:0100–$00:01FF` | `$00` | 256 B | 65C816 hardware stack (`S`) |
| `$00:1000–$00:105F` | `$00` | 96 B | **Reserved** for `Math_ROM.raw` Direct Page (`$00:1020–$00:1033`, `$00:105F` = `MATH_FPU_MODE`) |
| `$00:2000–$00:9FFF` | `$00` | 32 KB | **Active Goroutine Frame Cache** — partitioned for up to **8 goroutines x 16 frames** (256-byte aligned Direct Page windows; 60 x 4-byte register slots at `$10–$FC`) |
| `$00:B000–$00:B019` | `$00` | 26 B | Preemption flag (`$00:B000`) + 24-byte `IRQV4_FAR` VIA Timer 1 ISR stub (`$00:B002`) |
| `$01:0000–$01:FFFF` | `$01` | 64 KB | Loaded `.GOZ` bytecode blob (`DBR = $01`; streamed directly from SD-DOS with zero BSS staging buffer) |
| `$02:0000–$02:FFFF` | `$02` | ~42.5 KB | `/BIN/GO.PGZ` executable (linked against `libaim65neo.a`) |
| `$08:0000–$0B:FFFF` | `$08–$0B` | 256 KB | **BiBOP GC Heap** (64 x 4 KB segregated size-class pages: 16 B–4,096 B; unzeroed at startup) |
| `$1F:0000–$1F:FFFF` | `$1F` | 64 KB | **Reserved** for SD-DOS & Editor BSS — strictly untouched |
| `$25:0000–$25:3FFF` | `$25` | 16 KB | **Shared `Math_ROM.raw`** (`JSL $25:0000–$25:0054`) + optional Teensy 4.1 HW FPU |

### Key Implementation Highlights

1. **Direct Page Register VM (`vm_asm.s`):**
   * Runs in 16-bit native mode (`E = 0, M = 0, X = 0`) with `D` pointing to the active 256-byte call frame (`$2000–$9F00`), `Y` holding the bytecode `IP`, and `DBR = $01`.
   * Operands are pre-scaled Direct Page byte offsets (`$10, $14, ..., $FC`), eliminating runtime shifts.
   * Hot opcodes—dispatch, ALU, branches, `CALL`/`RET`, Bank `$08` 24-bit `[dp]` heap loads/stores (`OP_LOAD32/8`, `OP_STORE32/8`), and Direct Page address math (`OP_FIELD_ADDR`, `OP_INDEX_ADDR1/4`)—execute inline in assembly (~19.7x speedup over the Phase 2 C `switch` baseline on `02_rec_fib.go`).
2. **Direct Bank `$25` `Math_ROM.raw` Calls:**
   * `MUL`/`DIV`/`MOD` (`int32`) and all `float32` arithmetic/conversions/comparisons invoke `JSL long:MATH_*` directly from assembly (saving/restoring `Y` with `PHY`/`PLY`), bypassing the C trampoline because `Math_ROM.raw` preserves `D`, `DBR`, and `P`.
   * Automatically inherits **Teensy 4.1 HW FPU** acceleration when enabled via `SD> FPU ON` (`$00:105F`) with zero recompilation.
3. **BiBOP Heap & Precise Mark-and-Sweep GC:**
   * 256 KB heap (`$08:0000–$0B:FFFF`) divided into 4 KB segregated size-class pages (16 B–4,096 B).
   * Fat slice/string headers (`{base_ptr, offset, len[, cap]}`) eliminate interior pointers for slices/strings; per-function 64-bit `ptrMask` and mandatory zero-init on `CALL` enable precise root scanning across all active and blocked goroutine frames.
4. **Target-Appropriate Goroutine Preemption:**
   * **SD-DOS (`/BIN/GO.PGZ`):** `goz_preempt_init()` configures VIA Timer 1 (`$FFFF` = ~8.2 ms @ 8 MHz) and tail-chains a 24-byte ISR onto `IRQV4_FAR` (`$00:A4EA`) that sets `$00:B000`. Timer 1 stays masked while active goroutines `<= 1` (zero IRQ overhead).
   * **FUZIX 0.5 (`/bin/go`):** FUZIX owns VIA Timer 1 for OS-level process preemption; inside `/bin/go`, goroutines use a lazy deterministic VM quantum counter (`dp_preempt = 64` branches in `vm_asm_fuzix.s` / `128` instructions in `-cvm`, disabled when `<= 1` goroutine is active) so spin loops preempt cleanly with zero kernel IRQ interference.
5. **Standard `"os"` File I/O (`0x86–0x9A`):**
   * Supports `os.ReadFile` (up to 4,096 B), `os.WriteFile`, `os.Open`, `os.Create`, `os.OpenFile` (normalizing `O_RDONLY`/`O_WRONLY`/`O_CREATE`/`O_TRUNC`/`O_APPEND`; `O_RDWR` rejected at compile time), `Read`/`Write`/`WriteString`/`Close` (including synthesized `defer f.Close()` trampoline), `io.EOF`, `err.Error()` (`tid == 0xFFFE` fast path), `Remove`, `Rename`, `Mkdir`, `Chdir`, and `Getwd` over SD-DOS (`libaim65neo.a`).

---

## Runtime Limits

| Resource | Limit | Constant / Notes |
|---|---|---|
| `/BIN/GO.PGZ` (SD-DOS) size | **42,534 B** | Fits in a single 64 KB bank |
| `/bin/go` (FUZIX 0.5) size | **59,157 B** | `MB81(code+1, bss+0, ram+6)` (8 dynamic banks, 1,125 relocs) |
| Max `.GOZ` file size | **64 KB (65,535 B)** | Streamed into Bank `$01`; enforced by `gozc` and loader |
| Local slots per frame | **60 slots** (240 B) | 4 bytes/slot (`$10–$FC`), 64-bit `ptrMask` |
| Max frames / consts / funcs | **128 / 256 / 128** | `GOZ_MAX_FRAMES`, `GOZ_MAX_CONSTS`, `GOZ_MAX_FUNCS` |
| Concurrent goroutines | **8** (16 frames each) | `GOZ_MAX_GOROUTINES = 8` |
| Channels / Defers / Maps | **16 / 32 / 32** | `GOZ_MAX_CHANS`, `GOZ_MAX_DEFERS`, `GOZ_MAX_MAPS` |
| BiBOP GC Heap | **256 KB** (max 4,096 B/obj) | Banks `$08–$0B` (64 x 4 KB pages) |
| Open files (`*os.File`) | **4 (SD-DOS) / 8 (FUZIX)** | `GOZ_MAX_FILES`; auto-closed on VM exit |

---

## Building, Running & Testing

Run from the **AIM-65-NEO repository root**:

```bash
# 1. Build gozc compiler, host C reference VM (goz_vm_host), and 65C816 /BIN/GO.PGZ
make go-vm

# 2. Stage /BIN/GO.PGZ and 13 compiled examples (/GO/*.GOZ) onto build/os_sd.img
make os-sd

# 3. Compile, disassemble, and host-test a Go program
./go_neo/build/phase2/gozc -o HELLO.GOZ hello.go
./go_neo/build/phase2/gozc -disasm HELLO.GOZ
./go_neo/build/phase2/gozc -run hello.go
./go_neo/build/phase2/goz_vm_host HELLO.GOZ

# 4. Run the full 3-way differential test suite (go run vs. goz_vm_host vs. 65C816 sim + SD-DOS)
make test-go-vm
# or directly:
.venv/bin/pytest -p no:sugar -v tests/test_go_vm.py -n auto

# 5. Run the 65C816 simulator benchmark suite (SD-DOS)
.venv/bin/python3 go_neo/bench_neo.py

# 6. Build and test FUZIX 0.5 /bin/go (MB81 multi-bank VM + 58-fixture/POSIX/FPU/ASM suites)
.venv/bin/python3 fuzix/tools/build_userland.py --batch go
.venv/bin/pytest -p no:sugar -v tests/test_fuzix_go.py tests/test_fuzix_go_phase2.py tests/test_fuzix_go_suite.py
```

### Related Documentation
* SD-DOS User Guide: [`../web/docs/Go/Go_User_Guide.md`](../web/docs/Go/Go_User_Guide.md)
* Go-NEO Architecture & ISA Specification: [`../web/docs/Go/Go_Specification.md`](../web/docs/Go/Go_Specification.md)
* FUZIX 0.5 Go Programmer's Manual: [`../web/docs/Fuzix_UNIX/Go_VM/Go_FUZIX_Programmer_Manual.md`](../web/docs/Fuzix_UNIX/Go_VM/Go_FUZIX_Programmer_Manual.md)
* FUZIX 0.5 Go VM Specification: [`../web/docs/Fuzix_UNIX/Go_VM/fuzix_GO_VM_specification.md`](../web/docs/Fuzix_UNIX/Go_VM/fuzix_GO_VM_specification.md)
* Shared Bank `$25` Math ROM: [`../src/math_rom/README.md`](../src/math_rom/README.md)