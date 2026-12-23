# Go on AIM-65 NEO — User Guide

AIM-65 NEO runs Go programs compiled on macOS/Linux into compact `.GOZ` bytecode and executed natively on the WDC 65C816 under both **SD-DOS** (`/BIN/GO.PGZ`) and **FUZIX 0.5** (`/bin/go`). Identical `.GOZ` binaries run unmodified on both operating systems.

> **Running Go on FUZIX 0.5?** See the dedicated [Go-NEO on FUZIX — Programmer's Manual](../Fuzix_UNIX/Go_VM/Go_FUZIX_Programmer_Manual.md) for POSIX file paths, Unix pipes/redirection, `MB81` banking, and two-layer goroutine preemption details.

---

## 1. Prerequisites (macOS)

* **Go toolchain** (`go` 1.21+): used to build the `gozc` bytecode compiler.
* **Calypsi 65816 toolchain** (`cc65816`, `as65816`, `ln65816`): only needed if you rebuild `/BIN/GO.PGZ`.
* **Built toolchain & SD-card image:** From the repository root, run:

```bash
make go-vm      # builds go_neo/build/phase2/gozc, goz_vm_host, and build/cmd/GO.PGZ
make os-sd      # builds build/os_sd.img containing /BIN/GO.PGZ and /GO/*.GOZ
```

---

## 2. Creating and Compiling a Go Program on macOS

### 2.1 Write a Go Source File
Create a standard `package main` Go file (for example, `hello.go`):

```go
package main

func fib(n int) int {
    if n <= 1 {
        return n
    }
    return fib(n-1) + fib(n-2)
}

func main() {
    println(fib(10))
}
```

### 2.2 Supported Go Features & Runtime Limits
The `gozc` compiler and 65C816 VM support a practical subset of Go:
* **Types & Control Flow:** `int` (32-bit signed), `float32`, `bool`, `string`, `byte`, arrays, slices, structs, pointers, `if`/`else`, `for`, `switch`, recursion, multiple return values.
* **Concurrency:** `go` goroutines (up to **8 concurrent goroutines**), buffered and unbuffered `chan` channels (up to **16 channels**), hardware VIA Timer 1 preemption (8.2 ms quantum under SD-DOS; deterministic VM instruction-quantum preemption under FUZIX 0.5 and host `goz_vm_host`).
* **Advanced Features:** `map` (up to **32 active maps**), closures, interfaces & type assertions, `defer`, `panic`, `recover`, `make([]T, n)` / sub-slicing (`buf[:n]`), and BiBOP mark-and-sweep garbage collection (256 KB heap in Banks `$08-$0B`, max single allocation **4,096 bytes**).
* **Standard File I/O (`"os"`, `"io"`):** `os.ReadFile`, `os.WriteFile`, `os.Open`, `os.Create`, `os.OpenFile` (including `os.O_APPEND`), `f.Read`, `f.Write`, `f.WriteString`, `f.Close` (including `defer f.Close()`), `io.EOF`, `err.Error()`, `os.Remove`, `os.Rename`, `os.Mkdir`, `os.Chdir`, and `os.Getwd` (up to **4 open files** simultaneously on SD-DOS; **8 open files** with full mixed-case paths on FUZIX 0.5).
* **Built-in Output:** Use `print(...)` and `println(...)` (standard `fmt` is not required).
* **Limits:** Max `.GOZ` size **64 KB** (streamed directly into Bank `$01`), **60 local slots/frame**, **128 functions**, **256 constants**, **128 call frames**, **32 active defers**.

### 2.3 Compile to `.GOZ` Bytecode
Use `gozc` to compile your `.go` file into a `.GOZ` binary. Use an **8.3 uppercase filename** (e.g., `HELLO.GOZ`) for FAT16 compatibility on the AIM-65 NEO SD card:

```bash
./go_neo/build/phase2/gozc -o HELLO.GOZ hello.go
```

### 2.4 Optional: Test Locally on macOS Before Copying to SD
You can verify your program against both standard Go and the host C VM (`goz_vm_host`, which implements the full ISA including goroutines, channels, quantum preemption, maps, closures, interfaces, `defer`/`panic`/`recover`, and `"os"` file I/O) before moving it to hardware:

```bash
go run hello.go
./go_neo/build/phase2/goz_vm_host HELLO.GOZ
```

---

### 2.5 Standard `"os"` File I/O on SD-DOS
Standard Go `"os"` file I/O compiles directly to SD-DOS calls and runs identically with `go run` on macOS and `/BIN/GO.PGZ` on the AIM-65 NEO:

```go
package main

import (
    "io"
    "os"
)

func main() {
    _ = os.WriteFile("LOG.TXT", []byte("BOOT\n"), 0644)

    f, err := os.OpenFile("LOG.TXT", os.O_WRONLY|os.O_CREATE|os.O_APPEND, 0644)
    if err == nil {
        _, _ = f.WriteString("OK\n")
        f.Close()
    }

    r, err := os.Open("LOG.TXT")
    if err != nil {
        println(err.Error())
        return
    }
    defer r.Close()

    buf := make([]byte, 32)
    for {
        n, err := r.Read(buf)
        if n > 0 {
            println(string(buf[:n]))
        }
        if err == io.EOF {
            break
        }
    }
}
```

* **SD-DOS Notes:** Use **8.3 uppercase filenames** (e.g., `DATA.TXT`, `SUBD/LOG.TXT`). `os.ReadFile` supports files up to **4,096 bytes**; for larger files, stream in chunks with `os.Open` + `f.Read`. `os.O_RDWR` is not supported on FAT16 SD-DOS (use `os.O_RDONLY` or `os.O_WRONLY` with optional `os.O_CREATE|os.O_TRUNC|os.O_APPEND`).

---

## 3. Running Go Programs on AIM-65 NEO

### 3.1 Copying `.GOZ` Files to the SD Card
1. Insert the AIM-65 NEO FAT16 SD card (flashed from `build/os_sd.img`) into your Mac.
2. Copy `HELLO.GOZ` into the `/GO/` directory on the SD card (or the root directory).
3. Eject the SD card safely and insert it into the AIM-65 NEO.

### 3.2 Running from SD-DOS (`>`)
At the AIM-65 NEO Monitor prompt (`<`), enter SD-DOS with `>` and invoke `GO` (which loads `/BIN/GO.PGZ`) with the path to your `.GOZ` file:

```text
< >
SD> GO /GO/HELLO.GOZ
55
SD>
```

You can also `CD` into `/GO` and run files by short name:

```text
SD> CD GO
SD> DIR
SD> GO FIB.GOZ
```

### 3.3 Pre-Installed Examples on `build/os_sd.img`
Building `make os-sd` automatically installs `/BIN/GO.PGZ` and 13 compiled examples in `/GO/`:

| SD-Card File | Description |
| :--- | :--- |
| `/GO/FIB.GOZ` | Iterative Fibonacci |
| `/GO/RECFIB.GOZ` | Recursive Fibonacci (`fib(15)`) |
| `/GO/FLOAT32.GOZ` | IEEE-754 `float32` arithmetic |
| `/GO/SORT.GOZ` | Slice sorting |
| `/GO/STRREV.GOZ` | String & byte-slice reversal |
| `/GO/STRUCT.GOZ` | Structs & field addressing |
| `/GO/GCSTRESS.GOZ` | BiBOP garbage collector stress test |
| `/GO/CHAN.GOZ` | Goroutines & channel communication |
| `/GO/FANIN.GOZ` | Multi-goroutine fan-in pattern |
| `/GO/MAPS.GOZ` | Hash maps (insert, lookup, delete) |
| `/GO/CLOSURES.GOZ` | First-class functions & closures |
| `/GO/IFACE.GOZ` | Interfaces & dynamic dispatch |
| `/GO/DEFER.GOZ` | `defer`, `panic`, and `recover` |

---

## 4. Running in the 65C816 Simulator & Benchmarks

To verify the full 3-way differential test suite (macOS `go run` vs. `goz_vm_host` vs. 65C816 simulator) or run the performance benchmarks:

```bash
# SD-DOS 3-way differential suite + 65C816 benchmarks
python3 -m pytest tests/test_go_vm.py -n auto
python3 go_neo/bench_neo.py

# FUZIX 0.5 /bin/go verification suites (core, concurrency/GC, full 58-fixture + POSIX + FPU + ASM bench)
python3 -m pytest tests/test_fuzix_go.py tests/test_fuzix_go_phase2.py tests/test_fuzix_go_suite.py
```
