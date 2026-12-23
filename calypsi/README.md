# Calypsi 65816 C Runtime & Drivers (`calypsi/`)

`calypsi/` provides the **hosted C runtime library (`libaim65neo.a`)**, Monitor/SD-DOS/Math ROM/IRQ assembly bindings, public headers, and linker configuration for building native 16-bit 65C816 applications (`.PGZ` and Intel HEX) on the **AIM-65 NEO** using the **Calypsi 65816** toolchain (`cc65816`, `as65816`, `nlib`, `ln65816`).

All SD-DOS C utilities (`src/cmd/`), FOR-NEO (`FORT.PGZ`), Go-NEO (`GO.PGZ`), and SD-DOS MicroPython (`PYTHON.PGZ`) link against this runtime.

---

## Directory Layout

| Path | Contents & Role |
|---|---|
| `Makefile` | Builds `build/calypsi/lib/libaim65neo.a`, `.hex` apps, and delegates `pgz` builds to `examples/` and `tests/`. |
| `include/aim65neo.h` | Umbrella header pulling in all `<aim65neo/*.h>` subsystem headers. |
| `include/macros.h` | Code-model-aware assembler macros (`call`, `return`, `jump`, `libcode`) and `.rtmodel` directives. |
| `include/aim65neo/` | Subsystem headers: `monitor.h`, `irq.h`, `sddos.h`, `rtc.h`, `via.h`, `math32.h`. |
| `drivers/` | 65C816 assembly bindings: `monitor_api.s`, `sddos_api.s`, `rtc_api.s`, `math32_api.s`, `irq_api.s`. |
| `runtime/` | Startup & libc glue: `aim65-startup.s`, `initial-stack.c`, `args.c`, `sddos_dir.c`, `stub_io.c`, `stub_time.c`, `stub_assert.c`, `stub_exit.c`. |
| `linker/aim65-neo.scm` | 24-bit `ln65816` memory map for hosted AIM-65 NEO `.PGZ` / `.hex` binaries. |
| `examples/` | Reference `.PGZ` apps (`hello_sddos.c`, `args_sddos.c`, `copy_sddos.c`, `ls_sddos.c`). See [`examples/README.md`](examples/README.md). |
| `tests/` | Runtime & SD-DOS verification apps (`test_rtc_sddos.c`, `test_paths_sddos.c`, `test_dirs_sddos.c`, `test_irq_sddos.c`, `test_append_sddos.c`). |
| `CompilerBugs/` | Minimal reproducers and notes for Calypsi 65816 codegen/optimizer issues (`CALYPSI_BUGS.md`, `bug_test.sh`, `bug2_phi_merge.c`, `calypsi_repro.c`). |

---

## Toolchain Flags

Hosted AIM-65 NEO C applications use the **65816 large code and data models**:

| Step | Tool | Required Flags |
|---|---|---|
| **Compile C** | `cc65816` | `--core=65816 --code-model=large --data-model=large -O1 -Icalypsi/include` |
| **Assemble** | `as65816` | `--core=65816 --code-model=large --data-model=large -Icalypsi/include` |
| **Archive** | `nlib` | `nlib build/calypsi/lib/libaim65neo.a <objects...>` |
| **Link** | `ln65816` | `--hosted --cstartup=aim65neo --output-format=pgz` *(or `intel-hex`)* |

---

## Memory Map (`linker/aim65-neo.scm`) & Bank `$00` Ownership

| Region | Address Range | Purpose |
|---|---|---|
| `DirectPage` | `$00:0200–$00:02FF` | Calypsi virtual registers (`registers`, `ztiny`, `tiny`) |
| `LoStack` | `$00:0300–$00:0FFF` | 65C816 hardware stack (`0x0D00` bytes) |
| *(Math ROM DP)* | `$00:1000–$00:105F` | **Reserved** for Bank `$25` `Math_ROM.raw` (`$00:1020–$00:1033`, `$00:105F` = `MATH_FPU_MODE`) |
| *(ISR DirectPage)* | `$00:1100–$00:11FF` | Dedicated C ISR DirectPage used by `drivers/irq_api.s` |
| `NearRAM` | `$01:0000–$01:FFFF` | Bank `$01` near data (`near`, `cnear`, `znear`), pointed to by `DBR = $01` |
| `UserRAM_Entry` | `$02:0000–$02:0FFF` | Program entry point (`__program_start` at `$02:0000`) |
| `UserRAM_Bank02` | `$02:1000–$02:FFFF` | Bank `$02` code and constants |
| `HeapRAM` | `$03:0000–$03:FFFF` | Dedicated C dynamic heap (`malloc` / `free`, `0xF000` = 60 KiB) |
| `UserRAM` | `$04:0000–$1E:FFFF` | Extended user code and far data |
| *(SD-DOS BSS)* | `$1F:0000–$1F:FFFF` | **Reserved** for SD-DOS and Editor BSS — never touch |

---

## Startup, Exit & Interrupt Architecture

### Startup & Clean Return (`runtime/aim65-startup.s`)
1. `__program_start` (`$02:0000`) enters 16-bit native mode (`CLC ; XCE ; REP #$38`) and saves the SD-DOS caller's `SP`, `DP`, and `DBR`.
2. Sets `D = $0200` (`_DirectPageStart`) and `DBR = $01` (`_NearBaseAddress`), runs `__low_level_init` and `__initialize_sections`, and persists `_InitialDBR`, `_InitialDP`, and `_InitialStack` in `zfar`.
3. Initializes `stdio` streams (`__initialize_global_streams`), the Bank `$03` heap (`__heap_initialize`), and `argc`/`argv` (`_neo_init_args`), then calls `main(argc, argv)`.
4. `exit()` invokes `_neo_exit_restore`, restoring `_InitialDP`, `_InitialStack`, and `_InitialDBR`, placing the low 8 bits of the exit code in `A`, and returning cleanly to `SD>` via `RTL`.

### 24-Bit C Interrupt Handlers (`include/aim65neo/irq.h`, `drivers/irq_api.s`)
* `neo_irq_install(handler)` tail-chains onto the Monitor's 24-bit `IRQV4_FAR` vector (`$00:A4EA–$00:A4EC`) via a RAM `JML` slot.
* The assembly trampoline switches `D` to `$00:1100–$00:11FF` and `DBR = $01` before calling the C callback so main-thread Calypsi registers (`$00:0200`) and Math ROM scratch (`$00:1000`) are never corrupted.
* Callbacks must clear their own hardware IRQ source and must not call non-reentrant `libc`, SD-DOS, or Math ROM functions. Always disable/clear the hardware source before calling `neo_irq_uninstall()`.

---

## Public API Summary (`<aim65neo.h>`)

| Header | Key Facilities |
|---|---|
| `aim65neo/monitor.h` | Non-prompting UART Channel A (`uart_putc`, `uart_getc`, `uart_kbhit`, `uart_poll`, `uart_puts`), `NEO_IRQV4_FAR` (`$00:A4EA`), `neo_sys_info()`, `neo_warm_start()`. |
| `aim65neo/irq.h` | `neo_irq_install()`, `neo_irq_uninstall()`, `neo_irq_disable()`, `neo_irq_restore()`. |
| `aim65neo/sddos.h` | FAT16 file/block I/O (`sd_open_in`, `sd_open_out`, `sd_open_append` via `$00FF7C`, `sd_get_out_pos`, `sd_read_block`, `sd_write_block`, `_sd_seek_raw`), file/dir ops (`sd_unlink`, `sd_rename`, `sd_mkdir`, `sd_rmdir`, `sd_chdir`, `sd_getcwd`, `sd_opendir`/`sd_readdir`/`sd_closedir`). Wired into standard `<stdio.h>` (`fopen`, `fread`, `fwrite`, `fseek`, `"a"`/`"ab"`) via `runtime/stub_io.c`. |
| `aim65neo/rtc.h` | DS3231M RTC (`neo_rtc_t`, `neo_rtc_get()`, `neo_rtc_set()`); wired into `<time.h>` (`time()`) via `runtime/stub_time.c`. |
| `aim65neo/via.h` | `volatile uint8_t __far *` macros for `NEO_CONFIG_REG_1/2`, `NEO_KBD_READ`, 65C22 VIA (`$00:A800–$00:A80F`), and XR16M752 DUART Channel A (`$00:A900`, `$00:A905`). |
| `aim65neo/math32.h` | Bank `$25` `Math_ROM.raw` bindings (`neo_i32_*`, `neo_faddf`..`neo_fdivf`, `neo_sqrtf`, `neo_sinf`..`neo_atan2f`) and Teensy 4.1 HW FPU controls (`neo_fpu_available`, `neo_fpu_set_mode`, `neo_fpu_get_mode`). |

---

## Building & Testing

Run from the **AIM-65-NEO repository root**:

```bash
# Build libaim65neo.a and example .hex apps
make calypsi

# Build all .PGZ examples & tests into build/calypsi/pgz/
make -C calypsi pgz

# Run Calypsi C runtime, IRQ, and SD-DOS PGZ simulator test suites
make test-calypsi
.venv/bin/pytest -p no:sugar -v \
  tests/test_calypsi_c_runtime.py \
  tests/test_calypsi_irq.py \
  tests/test_sddos_run_pgz.py \
  tests/test_math_rom_phase2.py
```

### Related Documentation
* Full header-by-header API reference: `web/docs/Calypsi_C/C_headers_API_reference.md`
* Shared Bank `$25` Math ROM: [`../src/math_rom/README.md`](../src/math_rom/README.md)
* Compiler bug notes & reproducers: [`CompilerBugs/CALYPSI_BUGS.md`](CompilerBugs/CALYPSI_BUGS.md)