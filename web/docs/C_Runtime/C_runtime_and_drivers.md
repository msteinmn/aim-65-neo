# Calypsi 65816 C Runtime & Drivers for AIM-65 NEO

This directory provides the C runtime library (`libaim65neo.a`), hardware/OS drivers, headers, and linker configuration needed to compile hosted C programs for the AIM-65 NEO using the **Calypsi 65816** toolchain (`cc65816`, `as65816`, `nlib`, `ln65816`).

## Directory Layout

* `include/aim65neo.h` — Top-level umbrella header pulling in:
  * `aim65neo/monitor.h` — Non-prompting UART Channel A I/O (`uart_putc`, `uart_getc`, `uart_kbhit`, `uart_poll`, `uart_puts`), `NEO_IRQV4_FAR` (`$00:A4EA`), and system services (`neo_sys_info`, `neo_warm_start`)
  * `aim65neo/irq.h` — 24-bit `IRQV4_FAR` C interrupt API (`neo_irq_install`, `neo_irq_uninstall`, `neo_irq_disable`, `neo_irq_restore`)
  * `aim65neo/sddos.h` — FAT16 SD-DOS file, directory (`sd_dirent_t`, `sd_opendir`, `sd_readdir`, `sd_closedir`), and path/disk operations
  * `aim65neo/rtc.h` — Real-time clock (`neo_rtc_t`, `neo_rtc_get`, `neo_rtc_set`)
  * `aim65neo/via.h` — Bank `$00` configuration/keyboard registers, 65C22 VIA (`$00:A800–$00:A80F`), and XR16M752 DUART Channel A (`$00:A900`, `$00:A905`)
  * `aim65neo/math32.h` — Shared Flash Math ROM (`$25:0000`) 32-bit integer and IEEE-754 `float` math API (`neo_*`)
* `include/macros.h` — Assembler control-flow and code-model macros (`call`, `return`, `jump`, `libcode`) and `.rtmodel` directives
* `drivers/` — Assembly bindings (`monitor_api.s`, `sddos_api.s`, `rtc_api.s`, `math32_api.s`, `irq_api.s`) targeting the Monitor `calypsi_api_table` (`$00:FF84–$00:FFE3`), `calypsi_api_ext` (`$00:FF7C`), and Shared Math ROM (`$25:0000`)
* `runtime/` — Startup code (`aim65-startup.s`), stack setup (`initial-stack.c`), argument/context initialization (`_neo_init_args`, `_neo_argv`, `_neo_exit_restore`), and Calypsi `libc` stubs (`stub_io.c`, `stub_time.c`, `stub_assert.c`, `stub_exit.c`) wiring `<stdio.h>`, `<time.h>`, `<assert.h>`, and `exit()` to the Monitor and SD-DOS
* `linker/aim65-neo.scm` — 24-bit memory map for `ln65816`
* `examples/` — Reference programs (`hello_sddos.c`, `args_sddos.c`, `copy_sddos.c`, `ls_sddos.c`)
* `tests/` — C runtime & SD-DOS verification programs (`test_rtc_sddos.c`, `test_paths_sddos.c`, `test_dirs_sddos.c`, `test_irq_sddos.c`, `test_append_sddos.c`)

## Toolchain Flags

All C and assembly sources for AIM-65 NEO hosted applications use the 65816 `large` code and data models:

| Step | Tool | Required Flags |
| :--- | :--- | :--- |
| **C Compile** | `cc65816` | `--core=65816 --code-model=large --data-model=large -O1 -Icalypsi/include` |
| **Assemble** | `as65816` | `--core=65816 --code-model=large --data-model=large -Icalypsi/include` |
| **Archive** | `nlib` | `nlib libaim65neo.a <objects...>` |
| **Link** | `ln65816` | `--hosted --initialize-large-data --cstartup=aim65neo --output-format=intel-hex` (or `pgz`) |

## Startup & Context Restoration (`runtime/aim65-startup.s`)

When `__program_start` (`$02:0000`) runs:

1. Enters 16-bit native mode (`CLC`, `XCE`, `REP #$38`) and saves the caller's stack pointer (`SP`), direct page (`DP`), and data bank register (`DBR`) onto the C stack (`$00:0FFF`).
2. Sets Direct Page to `_DirectPageStart` (`$00:0200`), sets `_Vfp` and `DBR` to `_NearBaseAddress` (`$01`), calls `__low_level_init`, initializes data sections via `__initialize_sections`, and stores `_InitialDBR`, `_InitialDP`, and `_InitialStack` in `zfar` after `zfar` initialization.
3. Initializes global I/O streams (`__initialize_global_streams`), sets up the `heap` block (`__heap_initialize`), calls `_neo_init_args` to populate `argc`/`argv`, invokes `main(argc, argv)`, and exits via `exit()`.
4. On exit, `_neo_exit_restore` restores `_InitialDP`, `_InitialStack`, and `_InitialDBR`, preserves the low 8 bits of `exitCode` in `A`, and returns with `RTL`.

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

## Subsystem Headers Summary

* **`<aim65neo/irq.h>`:** `IRQV4_FAR` (`$00:A4EA`) C interrupt wrapper (`neo_irq_install`, `neo_irq_uninstall`, `neo_irq_disable`, `neo_irq_restore`) using a dedicated `$00:1100–$00:11FF` ISR DirectPage.
* **`<aim65neo/monitor.h>`:** Non-prompting UART Channel A primitives (`uart_putc`, `uart_getc`, `uart_kbhit`, `uart_poll`, `uart_puts`), RAM bank count (`neo_sys_info`, returning `32` for 2 MB), and `neo_warm_start`.
* **`<aim65neo/sddos.h>`:** Non-interactive file I/O (`sd_set_active_fd`, `sd_open_in`, `sd_open_out`, `sd_open_append`, `sd_get_out_pos`, `sd_read_byte`, `sd_read_block`, `sd_write_block`, `sd_write_byte`, `sd_close_in`, `sd_close_out`, `_sd_seek_raw`; `O_APPEND` / `fopen(..., "a")` routed automatically in `stub_io.c`), file/disk utilities (`sd_unlink`, `sd_rename`, `sd_total_clusters`), directory APIs (`sd_mkdir`, `sd_rmdir`, `sd_chdir`, `sd_getcwd`, `sd_opendir`, `sd_readdir`, `sd_closedir`), and `sd_dirent_t` (`SD_ATTR_DIR = 0x10u`).
* **`<aim65neo/rtc.h>`:** `neo_rtc_t` (`second`, `minute`, `hour`, `day`, `date`, `month`, `year` for `2000..2099`) with `neo_rtc_get` and `neo_rtc_set`.
* **`<aim65neo/via.h>`:** Memory-mapped `volatile uint8_t __far *` registers for `NEO_CONFIG_REG_1`, `NEO_CONFIG_REG_2`, `NEO_KBD_READ`, 65C22 VIA (`VIA_DRB` through `VIA_DRA`), and XR16M752 DUART Channel A (`UART_A_THR_RHR`, `UART_A_LSR`).
* **`<aim65neo/math32.h>`:** Bank `$25` (`$25:0000`) 32-bit signed integer (`neo_i32_*`) and IEEE-754 single-precision `float` (`neo_faddf`, `neo_fsubf`, `neo_fmulf`, `neo_fdivf`, `neo_fcmpf`, `neo_sqrtf`, `neo_fpowif`, `neo_sinf`, `neo_cosf`, `neo_tanf`, `neo_expf`, `neo_logf`, `neo_log10f`, `neo_atanf`, `neo_atan2f`) functions.

## Building the Library & Examples

From the repository root:

    make -C calypsi

Outputs are written under `build/calypsi/` (including `build/calypsi/lib/libaim65neo.a` and example `.hex`/`.pgz` outputs).

## Compiling a New C Program

1. Include `<aim65neo.h>` (or specific headers such as `<aim65neo/math32.h>`, `<aim65neo/sddos.h>`, or `<aim65neo/rtc.h>`) along with standard headers as needed.
2. Compile and link against `libaim65neo.a` and `calypsi/linker/aim65-neo.scm`:

    cc65816 --core=65816 --code-model=large --data-model=large -O1 \
      -Icalypsi/include -o my_app.o my_app.c

    ln65816 --hosted --initialize-large-data --cstartup=aim65neo --output-format=intel-hex \
      --list-file=my_app.lst -o my_app.hex \
      my_app.o build/calypsi/lib/libaim65neo.a calypsi/linker/aim65-neo.scm

3. Load `my_app.hex` via the AIM-65 NEO Monitor (`L` command or SD-DOS) and execute from `$02:0000` (`G 020000`).