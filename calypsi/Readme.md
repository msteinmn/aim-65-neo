# Calypsi 65816 C Runtime & Drivers for AIM-65 NEO

This directory provides the C runtime library (`libaim65neo.a`), hardware/OS drivers, headers, and linker configuration needed to compile hosted C programs for the AIM-65 NEO using the **Calypsi 65816** toolchain (`cc65816`, `as65816`, `nlib`, `ln65816`).

## Directory Layout

* `include/aim65neo.h` — Top-level header pulling in:
  * `aim65neo/monitor.h` — Console I/O and Monitor ROM services
  * `aim65neo/sddos.h` — FAT16 SD-DOS file and disk operations
  * `aim65neo/rtc.h` — Hardware real-time clock (`rtc_get`, `rtc_set`)
  * `aim65neo/via.h` — 6522 VIA timers and GPIO
* `drivers/` — Assembly bindings (`monitor_api.s`, `sddos_api.s`, `rtc_api.s`) targeting the Monitor `calypsi_api_table` (`$00:FF84–$00:FFC3`).
* `runtime/` — Startup code (`aim65-startup.s`), stack setup (`initial-stack.c`), and Calypsi `libc` stubs (`stub_io.c`, `stub_time.c`, `stub_assert.c`, `stub_exit.c`) wiring `<stdio.h>`, `<time.h>`, `<assert.h>`, and `exit()` to the Monitor and SD-DOS.
* `linker/aim65-neo.scm` — 24-bit memory map for `ln65816`.
* `examples/` — Reference programs (`hello_sddos.c`, `test_rtc_sddos.c`).

## Toolchain Flags

All C and assembly sources must be compiled for the 65816 `large` code and data models:

| Step | Tool | Required Flags |
| :--- | :--- | :--- |
| **C Compile** | `cc65816` | `--core=65816 --code-model=large --data-model=large -O1 -Icalypsi/include` |
| **Assemble** | `as65816` | `--core=65816 --code-model=large --data-model=large -Icalypsi/include` |
| **Archive** | `nlib` | `nlib libaim65neo.a <objects...>` |
| **Link** | `ln65816` | `--hosted --cstartup=aim65neo --output-format=intel-hex` |

## Linker Memory Map (`linker/aim65-neo.scm`)

| Region | Address Range | Purpose |
| :--- | :--- | :--- |
| `DirectPage` | `$00:0200 – $00:02FF` | Calypsi virtual registers (`registers`, `ztiny`, `tiny`) |
| `LoStack` | `$00:0300 – $00:0FFF` | 65816 hardware stack (`0x0D00` bytes, below `$4000` overlay) |
| `NearRAM` | `$01:0000 – $01:FFFF` | Bank `$01` near data (`near`, `cnear`, `znear`), pointed to by `DBR` |
| `UserRAM_Entry` | `$02:0000 – $02:0FFF` | Startup entry point (`#x020000`) |
| `UserRAM_Bank02` | `$02:1000 – $02:FFFF` | Bank `$02` code and constants |
| `HeapRAM` | `$03:0000 – $03:FFFF` | Dedicated C dynamic heap (`malloc` / `free`, `0xF000` bytes) |
| `UserRAM` | `$04:0000 – $1E:FFFF` | Extended user code and far data (`$1F:0000–$1F:FFFF` is reserved for SD-DOS) |

## Building the Library & Examples

From the repository root:

    make -C calypsi

Outputs are written to `build/calypsi/`:
* `build/calypsi/lib/libaim65neo.a`
* `build/calypsi/apps/hello_sddos.hex`
* `build/calypsi/apps/test_rtc_sddos.hex`

## Compiling a New C Program

1. Include `<aim65neo.h>` (and standard headers like `<stdio.h>` or `<time.h>`).
2. Compile and link against `libaim65neo.a` and `aim65-neo.scm`:

    cc65816 --core=65816 --code-model=large --data-model=large -O1 \
      -Icalypsi/include -o my_app.o my_app.c

    ln65816 --hosted --cstartup=aim65neo --output-format=intel-hex \
      --list-file=my_app.lst -o my_app.hex \
      my_app.o build/calypsi/lib/libaim65neo.a calypsi/linker/aim65-neo.scm

3. Load `my_app.hex` via the AIM-65 NEO Monitor (`L` command or SD-DOS) and execute from `$02:0000` (`G 020000`).
