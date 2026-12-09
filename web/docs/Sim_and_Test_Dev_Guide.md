# AIM-65 NEO Simulator & Test Harness — Developer Guide

## 1. Overview & Architecture

The AIM-65 NEO repository ships with a cycle-stepped Python simulator (**`aim65_neo_sim`** / `NWasm65-Sim`) and an automated headless **`pytest` test harness** (`AIM65TestHarness`) that validates **476 end-to-end and unit tests** across 52 modules—covering the 65C816 Monitor, Disassembler, 65C816 Editor, Legacy Language ROMs, FAT16 SD-DOS, OS utilities, Calypsi C runtime, shared Bank `$25` Math ROM, Teensy 4.1 hardware FPU, RP2040 CPLD programmer & display driver, FOR-NEO Fortran 77 compiler, Go-NEO bytecode VM, and MicroPython.

### Core Package Layout (`aim65_neo_sim/`)

| Component | File(s) | Responsibility |
|---|---|---|
| **CLI Entry Point** | `aim65_neo_sim/__main__.py` | Interactive terminal simulator (`--system aim65\|neo`, `--cpu`, `--sd-image`, `--breakpoint`, `--trace-output`, `--single-step`). |
| **65C816 CPU Core** | `aim65_neo_sim/cpu/cpu_65c816.py`<br>`aim65_neo_sim/config/opcodes_65c816.py` | Full WDC W65C816 core: Emulation (`E=1`) and Native (`E=0`) modes, 24-bit `PBR:PC`, `DBR`, `DPR`, 8/16-bit `M`/`X` widths, `JSL`/`RTL`/`MVN`/`MVP`, hardware IRQ polling (`irq_check`), and CPLD NMI single-step. |
| **Memory Bus & CPLD** | `aim65_neo_sim/memory.py` | Models 2 MB SRAM (`$000000–$1FFFFF`), 512 KB Flash (`$200000–$27FFFF`), `NEOCPLDState` softswitches (`$00A000–$00A07F`), Boot Overlay (`$00E000–$00FFFF`), and strict `SST39VF040State` Flash SDP protocol. |
| **NEO HAL Setup** | `aim65_neo_sim/hal/neo/__init__.py` | `setup_neo()` wires Bank `$00` memory-mapped peripherals (`VIA6522`, `XR68M752`, `SDControllerCPLD`) onto `MemoryBus`. |
| **VIA 65C22** | `aim65_neo_sim/hal/neo/via_6522.py` | `$00:A800–$00:A80F`: Port A/B GPIO, Timer 1 & Timer 2 countdown + IRQ (`irq_active`), PA6/CA1 SD card-detect hot-swap IRQ, and virtual GPIO hooks (`ext_in_*`, `on_gpio_write`). |
| **Dual UART + I2C RTC** | `aim65_neo_sim/hal/neo/uart_xr68m752.py` | `$00:A900–$00:A9FF`: 16C550-compatible 64 B FIFO Dual UART. Channel A connects to `StdioConsoleAdapter` (interactive) or `MemoryConsoleAdapter` (headless tests); Channel B connects to `SC18IM704Bridge` + `DS3231MDevice` RTC (`0x68`). |
| **CPLD SD SPI Controller** | `aim65_neo_sim/hal/neo/sd_card.py` | `$00:A0E0–$00:A0E4`: 8-byte TX/RX FIFOs, auto-clocking `SD_STREAM` (`$A0E4`), host file-backed `VirtualSDCard` (`CMD0/8/9/16/17/24/55/ACMD41/58`), plus fault-injection hooks. |
| **Listing & Tracer** | `aim65_neo_sim/listing_parser.py`<br>`aim65_neo_sim/tracer.py` | Parses Calypsi `.lst` files, linker maps (`.txt`), and BSS headers (`load_sd_dos_symbols()`); formats 16/24-bit execution traces with dynamic M/X immediate decoding. |
| **Headless Test Harness** | `aim65_neo_sim/testing/harness.py` | Wraps `MemoryBus`, `CPU65C816`, `MemoryConsoleAdapter`, and `setup_neo()` for deterministic, bounded `pytest` execution. |

---

## 2. Simulated Hardware Memory Map & Peripherals

In `--system neo` mode, `MemoryBus` models the Rev D.0 linear 2.5 MB AIM-65 NEO architecture:

| Address Range | Size | Backing Model | Notes |
|---|---|---|---|
| `$00:0000 – $1F:FFFF` | 2 MB | `MemoryBus.ram` | Linear SRAM across Banks `$00–$1F` (no cross-bank I/O mirroring). |
| `$00:A000 – $00:A07F` | 128 B | `NEOCPLDState` | CPLD Config Reg 1 (`$A000–$A03F`: `ram_en_e000`, `mon_wp`) & Reg 2 (`$A040–$A07F`: `flash_wr_en`, `step_nmi_en`, `brk_trap_en`, `slow_mode_en`). |
| `$00:A0E0 – $00:A0E7` | 8 B | `SDControllerCPLD` | `$A0E0` DATA, `$A0E1` STAT/CTL, `$A0E2` CLK_DIV, `$A0E3` FIFO_COUNT, `$A0E4` STREAM. |
| `$00:A800 – $00:A80F` | 16 B | `VIA6522` | Timers T1/T2, Port A/B GPIO, CA1/PA6 SD card detect; `cpu.irq_check = lambda: via.irq_active`. |
| `$00:A900 – $00:A9FF` | 256 B | `XR68M752` | Channel A (`A3=0`): Console UART; Channel B (`A3=1`): `SC18IM704Bridge` -> `DS3231MDevice` RTC (`$D0/$D1`). |
| `$00:E000 – $00:FFFF` | 8 KB | Boot Overlay | Reads Flash `$20:E000` while `ram_en_e000=0` (with write-through to Bank `$00` SRAM while `mon_wp=0`). |
| `$20:0000 – $27:FFFF` | 512 KB | `MemoryBus.flash` + `SST39VF040State` | Linear Flash; writes ignored unless `flash_wr_en=1` and valid `5555=AA / 2AAA=55` SDP sequence is executed. |

### Default ROM Layout (`DEFAULT_NEO_ROMS`)

`AIM65TestHarness.from_rom_dir("build/rom")` loads the 13 standard `.raw` ROM images into Banks `$20–$25`:

| Flash Address | ROM Image | Flash Address | ROM Image |
|---|---|---|---|
| `$20:0000` | `aim65_neo.raw` | `$22:B000` | `Forth_ROM.raw` |
| `$20:5000` | `Bank20_Editor.raw` | `$22:D000` | `Mathpack_ROM.raw` |
| `$20:8000` | `Bank20_MonitorAPI.raw` | `$23:B000` | `PL65_ROM.raw` |
| `$20:9000` | `Bank20_Disasm.raw` | `$24:4000` | `Pascal16K_ROM.raw` |
| `$20:E000` | `Bank20_Monitor.raw` | `$24:B000` | `PascalP6_ROM.raw` |
| `$21:B000` | `Basic_ROM.raw` | `$25:0000` | `Math_ROM.raw` |
| `$21:D000` | `Assembler_ROM.raw` | | |

---

## 3. Running the Simulator & Test Suite

### Interactive Simulator CLI

```bash
python3 -m aim65_neo_sim --system neo --sd-image sdcard.img -q     build/rom/aim65_neo.raw $200000     build/rom/Bank20_Monitor.raw $20E000
```

Useful debugging flags:
* `--breakpoint $20E100` (repeatable): Halts execution at a 24-bit PC and logs the instruction.
* `--trace-output trace.log --trace-start $020000 --trace-end $02FFFF`: Records disassembled 65C816 instructions inside a specific address window.
* `--max-steps 1000000`: Bounds runaway loops (exits with code `2`).
* `-s` / `--single-step`: Triggers hardware-style NMI after each instruction in user RAM (`$000200–$009FFF` or `$010000–$1FFFFF`).

### Running `pytest`

`pytest.ini` configures `pythonpath = .`, `testpaths = tests`, `addopts = -v --tb=short`, and the `slow` marker (for >20 s 4 GB/8 GB SD format stress tests):

```bash
# Run full 446-test regression in parallel (pytest-xdist)
python3 -m pytest -n auto

# Fast feedback loop (skip >20s 4GB/8GB format stress tests)
python3 -m pytest -n auto -m "not slow"

# Run a single module or keyword filter
python3 -m pytest tests/test_math_rom_phase5_trans.py
python3 -m pytest -k "hot_swap or hotswap"
```

---

## 4. Test Harness & Shared Fixtures (`tests/conftest.py`)

| Fixture / Helper | Source | Purpose |
|---|---|---|
| **`aim65`** | `tests/conftest.py` | Provides a fresh `AIM65TestHarness.from_rom_dir("build/rom")` per test with an isolated `tmp_path/sdcard.img` copy so tests never dirty the repo's `sdcard.img`. Automatically closes host file handles on teardown. |
| **`sd_sandbox`** | `tests/conftest.py` | Wraps `aim65` in `DriverSandbox` (`tests/sd_dos_sandbox.py`), resetting cleanly into Native Mode and resolving SD-DOS ROM/BSS/DP symbols via `load_sd_dos_symbols()` so tests can call individual assembly routines directly. |
| **`sd_integrity_guard`** | `tests/conftest.py` | Runs `validate_sd_image()` before and after a test to catch FAT1/FAT2 mismatches, orphaned clusters, or directory corruption. |
| **`AIM65TestHarness`** | `aim65_neo_sim/testing/harness.py` | Core driver API: `boot()`, `reset()`, `send()`, `send_command()`, `expect(pattern, max_steps, regex)`, `step(n)`, `read_mem(addr24, len)`, `write_mem(addr24, data)`. |
| **SD Fault Injection** | `AIM65TestHarness` | `inject_sd_rx(values)`, `set_sd_error(active)`, `force_sd_rx_empty_polls(n)`, `force_sd_tx_full_polls(n)`, `force_sd_busy_polls(n)`, and `sd_tx_log` for deterministic SPI error/edge-case testing. |

> **Automatic Failure Diagnostics:** Whenever `expect()` hits `max_steps` or the CPU halts (`WAI`/`STP`/illegal opcode), `TestTimeoutError` prints the full 65C816 register snapshot (`PB:PC`, `P`, `A`, `X`, `Y`, `SP`, `DBR`, `DPR`, `E`), total step count, and the last 400 characters of unconsumed UART output.

---

## 5. How to Write Tests

### Pattern 1: End-to-End Interactive Monitor / SD-DOS Test

Use the `aim65` fixture to boot the full system, issue Monitor or `SD>` commands, and assert on console output or memory bytes:

```python
def test_monitor_bank2_dump_and_verify(aim65, sd_integrity_guard):
    # 1. Boot to Monitor '<' prompt
    banner = aim65.boot()
    assert "AIM-65 NEO" in banner

    # 2. Seed known bytes in Bank $02 SRAM
    aim65.write_mem(0x021000, bytes([0xDE, 0xAD, 0xBE, 0xEF]))

    # 3. Drive Monitor 'M' command and assert output
    out = aim65.send_command("M021000")
    assert "DE AD BE EF" in out
```

### Pattern 2: Direct 65C816 Subroutine / `DriverSandbox` Unit Test

For testing low-level Bank `$20` SD-DOS routines or Bank `$25` Math ROM vectors without interactive prompt overhead, use `sd_sandbox` (or assemble/write a small 65C816 stub ending in `STP` = `$DB` and step until `cpu.halted`):

```python
def test_sd_busy_poll_handling(aim65, sd_sandbox):
    # Force ST_BUSY ($10) on the next 3 status polls to verify wait loop
    aim65.force_sd_busy_polls(3)
    sd_sandbox.call("SD_SELECT")
    assert aim65.sd.cs_reg is True
```

### Best Practices for New Tests

1. **Always bound `expect()` with realistic `max_steps`:** Default is `500_000` instructions; increase explicitly (e.g., `5_000_000`) for compilation or multi-sector I/O tests, and mark >20 s stress tests with `@pytest.mark.slow`.
2. **Use `sd_integrity_guard` on FAT16 write tests:** Any test that creates, modifies, copies, or deletes files on `sdcard.img` should request `sd_integrity_guard` to verify FAT1/FAT2 consistency.
3. **Keep tests `pytest-xdist` safe:** Never mutate shared repo files (`sdcard.img`, `build/rom/*`); always stage temporary `.FOR`/`.C`/`.PGZ` artifacts inside `tmp_path`.
4. **Reset peripheral hooks cleanly:** If a test modifies `aim65.via.ext_in_a`, `aim65.uart.i2c_bridge`, or `aim65.sd`, rely on the per-test `aim65` fixture isolation.

---

## 6. Complete Test Suite Inventory (52 Modules, 446 Tests)

### Summary by Subsystem

| Subsystem | Test Modules | Collected Tests |
|---|---:|---:|
| **Monitor & CPU** | 8 | 45 |
| **Editor & Legacy ROMs** | 3 | 33 |
| **SD-DOS & OS** | 7 | 78 |
| **Calypsi C & PGZ** | 3 | 15 |
| **Math ROM** | 5 | 13 |
| **FOR-NEO Fortran 77** | 16 | 125 |
| **Go-NEO VM** | 1 | 58 |
| **MicroPython & Machine HAL** | 9 | 79 |
| **Total** | **52** | **446** |

### Full Catalog of All 476 Tests

| # | Subsystem | Module | Test Name | Description |
|---:|---|---|---|---|
| 1 | Monitor & CPU | `test_boot_and_regs.py` | `test_cold_boot_banner_and_default_registers` | Verifies cold-boot Monitor banner and default 65C816 reset register state. |
| 2 | Monitor & CPU | `test_boot_and_regs.py` | `test_modify_all_65c816_registers_native_mode` | Modifies and verifies all 65C816 registers in Native Mode via Monitor commands. |
| 3 | Monitor & CPU | `test_boot_and_regs.py` | `test_emulation_mode_enforces_stack_page1_and_bank0` | Verifies Emulation Mode (E=1) locks SP high byte to $01 and enforces Bank $00. |
| 4 | Monitor & CPU | `test_execution.py` | `test_execute_native_mode_program_and_brk_capture` | Runs a Native Mode (E=0) user program and verifies Monitor BRK register capture. |
| 5 | Monitor & CPU | `test_execution.py` | `test_execute_emulation_mode_program_and_brk_capture` | Runs an Emulation Mode (E=1) user program and verifies Monitor BRK capture. |
| 6 | Monitor & CPU | `test_debug_and_banks.py` | `test_cross_bank_initial_conditions_and_execution` | Verifies 24-bit PC, DBR, DPR, SP, and register setup across Banks $01 and $02. |
| 7 | Monitor & CPU | `test_debug_and_banks.py` | `test_single_step_trace_flags_and_history_stack` | Verifies Q (SS ON), V (reg trace), Z (disasm trace), G<CR>/Gnn, and multi-bank H history stack. |
| 8 | Monitor & CPU | `test_debug_and_banks.py` | `test_soft_breakpoints_and_breakpoint_table_commands` | Verifies 24-bit B0/B1 (PB:PC), ? (display), 4 (BKFLG toggle), run-to-breakpoint, and # (clear). |
| 9 | Monitor & CPU | `test_debug_and_banks.py` | `test_native_to_emulation_mode_switch_across_banks` | Starts in Native Mode (E=0) in Bank $01, jumps to Bank $00, switches to E=1, and executes BRK. |
| 10 | Monitor & CPU | `test_debug_and_banks.py` | `test_native_mode_16bit_registers_and_interrupt_capture` | Verifies 16-bit A (M=0) and 16-bit X/Y (X=0) execution, NMI single-step, and BRK capture. |
| 11 | Monitor & CPU | `test_debug_and_banks.py` | `test_24bit_memory_display_edit_and_cross_bank_wrap` | Verifies 24-bit M display, interactive / edit with skip/CR, and 64 KB bank-boundary wrap. |
| 12 | Monitor & CPU | `test_debug_and_banks.py` | `test_24bit_mnemonic_entry_and_sd_dump_load_across_banks` | Verifies I (Mnemonic Entry), D (Dump to SD), and L (Load from SD) in non-zero banks. |
| 13 | Monitor & CPU | `test_debug_and_banks.py` | `test_mnemonic_entry_65c02_and_disassembler_round_trip` | Verifies 65C02 mnemonics assemble via I and round-trip cleanly through K disassembly. |
| 14 | Monitor & CPU | `test_debug_and_banks.py` | `test_mnemonic_entry_65c816_and_disassembler_round_trip` | Verifies 65C816 mnemonics assemble via I and round-trip cleanly through K disassembly. |
| 15 | Monitor & CPU | `test_debug_and_banks.py` | `test_mnemonic_entry_65c816_extended_opcodes` | Verifies Phase 3 65C816 extended opcodes assemble via I and disassemble via K. |
| 16 | Monitor & CPU | `test_debug_and_banks.py` | `test_mnemonic_entry_65c816_addressing_modes` | Verifies 65C816 long, long-indexed, indirect-long, and JML (HHHH) modes via I and K. |
| 17 | Monitor & CPU | `test_debug_and_banks.py` | `test_mnemonic_entry_65c816_stack_relative` | Verifies 65C816 stack-relative d,S and (d,S),Y modes via I and K. |
| 18 | Monitor & CPU | `test_debug_and_banks.py` | `test_monitor_m_command_prints_ascii_column` | Verifies Monitor M command prints 16 hex bytes followed by an aligned \|...\| ASCII column. |
| 19 | Monitor & CPU | `test_disassembler_816.py` | `test_all_27_addressing_modes` | Verifies all 27 65C816 addressing modes format operands and branch targets accurately. |
| 20 | Monitor & CPU | `test_disassembler_816.py` | `test_immediate_mx_flag_widths_and_emulation_mode` | Verifies AM_IMMM and AM_IMMX adapt to Native M/X flags and force 8-bit in Emulation Mode. |
| 21 | Monitor & CPU | `test_disassembler_816.py` | `test_cross_bank_disassembly_and_pc_advancement` | Verifies K disassembles across arbitrary 24-bit banks and updates SAVPBR:SAVPC. |
| 22 | Monitor & CPU | `test_disassembler_816.py` | `test_all_256_opcodes_decode_cleanly` | Sweeps all 256 opcodes ($00..$FF) to verify every OPC_MNEM and OPC_MODE entry is valid. |
| 23 | Monitor & CPU | `test_disassembler_816.py` | `test_z_flag_single_step_disassembly_trace` | Verifies toggling Z with Q single-step emits disassembled trace lines and records H history. |
| 24 | Monitor & CPU | `test_disassembler_816.py` | `test_16bit_pc_wrap_at_ffff_during_k_disassembly` | Verifies K disassembles cleanly across the $FFFF -> $0000 16-bit PC boundary. |
| 25 | Monitor & CPU | `test_disassembler_816.py` | `test_k_disassembly_esc_abort` | Verifies ESC (0x1B) aborts K disassembly early instead of printing all 99 lines. |
| 26 | Monitor & CPU | `test_disassembler_816.py` | `test_k_disassembly_forever_mode_abort_with_esc` | Verifies spacebar FOREVER mode runs K continuously until ESC aborts. |
| 27 | Monitor & CPU | `test_rtc.py` | `test_rtc_set_with_backspace_and_read` | Sets DS3231M RTC via SC18IM704 UART-B bridge with backspace editing and verifies readback. |
| 28 | Monitor & CPU | `test_flashraw.py` | `test_flashraw_sst39vf040_protocol_and_readback` | Verifies SST39VF040 SDP unlock, 4 KB sector erase, byte program, DQ6 poll, relock, and readback. |
| 29 | Monitor & CPU | `test_flashraw.py` | `test_flashraw_warns_on_external_majority_and_aborts_safely` | Verifies statistical JSR/JMP load-address warning triggers and leaves Flash untouched on 'N'. |
| 30 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_byte_program_and_dq6_toggle` | Verifies SST39VF040 byte programming sequence and DQ6 busy toggle behavior. |
| 31 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_program_only_clears_bits_without_erase` | Verifies Flash programming can only clear 1 -> 0 bits without prior sector erase. |
| 32 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_4kb_sector_erase_aligns_and_restores_ff` | Verifies 4 KB sector erase aligns to sector boundary and restores all bytes to $FF. |
| 33 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_cmd_addr_masks_upper_bits` | Verifies SST39VF040 command unlock addresses mask upper address bits ($7FFF). |
| 34 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_invalid_sequences_record_error_and_reset[bad_writes0]` | Verifies malformed SDP unlock sequence #0 records protocol error and resets to IDLE. |
| 35 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_invalid_sequences_record_error_and_reset[bad_writes1]` | Verifies malformed SDP unlock sequence #1 records protocol error and resets to IDLE. |
| 36 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_invalid_sequences_record_error_and_reset[bad_writes2]` | Verifies malformed SDP unlock sequence #2 records protocol error and resets to IDLE. |
| 37 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_invalid_sequences_record_error_and_reset[bad_writes3]` | Verifies malformed SDP unlock sequence #3 records protocol error and resets to IDLE. |
| 38 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_invalid_sequences_record_error_and_reset[bad_writes4]` | Verifies malformed SDP unlock sequence #4 records protocol error and resets to IDLE. |
| 39 | Monitor & CPU | `test_sst39vf040_protocol.py` | `test_sst39vf040_invalid_sequences_record_error_and_reset[bad_writes5]` | Verifies malformed SDP unlock sequence #5 records protocol error and resets to IDLE. |
| 40 | Monitor & CPU | `test_uart_xfer.py` | `test_crc16_ccitt_false_standard_vector` | Verifies CRC-16/CCITT-FALSE calculation against the standard test vector. |
| 41 | Monitor & CPU | `test_uart_xfer.py` | `test_uart_put_get_roundtrip_multiblock_binary` | Verifies multi-block binary UART PUT/GET transfer round-trip with CRC validation. |
| 42 | Monitor & CPU | `test_uart_xfer.py` | `test_uart_put_bad_crc_nak_retry_recovery` | Verifies UART PUT recovers cleanly via NAK/retry after a corrupted CRC frame. |
| 43 | Monitor & CPU | `test_uart_xfer.py` | `test_uart_get_missing_file_returns_err` | Verifies UART GET on a non-existent SD file returns a clean error packet. |
| 44 | Monitor & CPU | `test_uart_xfer.py` | `test_uart_put_get_existing_subdirectory_and_overwrite` | Verifies UART PUT/GET targeting an existing subdirectory and overwriting an existing file. |
| 45 | Monitor & CPU | `test_uart_xfer.py` | `test_uart_put_missing_subdirectory_fails_cleanly` | Verifies UART PUT targeting a missing subdirectory fails cleanly without corrupting disk. |
| 46 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_cold_start_screen_and_ram_buffer` | Verifies 65C816 Editor cold start, screen rendering, and initial RAM buffer state. |
| 47 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_insert_split_backspace_delete_tab_and_discard` | Verifies text insert, line split, backspace, delete, tab, and discard edits. |
| 48 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_cut_copy_paste_and_navigation` | Verifies cut/copy/paste clipboard operations and cursor navigation. |
| 49 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_search_and_replace_all` | Verifies search and replace-all functionality in the 65C816 Editor. |
| 50 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_write_and_read_sd_roundtrip` | Verifies writing and reading back files between the Editor and SD-DOS FAT16. |
| 51 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_save_on_exit_and_sd_disk_bytes` | Verifies save-on-exit prompt commits exact expected bytes to the SD image. |
| 52 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_read_confirm_cancel_and_save` | Verifies read confirmation prompt, cancel path, and subsequent save. |
| 53 | Editor & Legacy ROMs | `test_editor.py` | `test_editor_load_105kb_monitor_and_assemble_to_sd` | Stress test: loads 105 KB Monitor source across Banks $07..$09 and assembles to SD (0 errors). |
| 54 | Editor & Legacy ROMs | `test_editor.py` | `test_legacy_editor_mread_assemble_to_sd` | Verifies legacy Bank 0 line editor (E) MREAD backward compatibility with Assembler ROM. |
| 55 | Editor & Legacy ROMs | `test_languages.py` | `test_basic_save_and_reload_round_trip` | Verifies BASIC program save to SD-DOS and reload round-trip. |
| 56 | Editor & Legacy ROMs | `test_languages.py` | `test_basic_cold_start_and_smoke_command` | Verifies BASIC ROM cold start and basic interactive expression execution. |
| 57 | Editor & Legacy ROMs | `test_languages.py` | `test_forth_cold_start_via_5_and_smoke_command` | Verifies Forth ROM cold start via Monitor '5' command and stack arithmetic. |
| 58 | Editor & Legacy ROMs | `test_languages.py` | `test_forth_cold_start_via_n_and_smoke_command` | Verifies Forth ROM cold start via 'N' command and interactive evaluation. |
| 59 | Editor & Legacy ROMs | `test_languages.py` | `test_pl65_cold_start_and_smoke_input` | Verifies PL/65 ROM cold start and interactive input prompt. |
| 60 | Editor & Legacy ROMs | `test_languages.py` | `test_pascal_cold_start_and_smoke_input` | Verifies Pascal ROM cold start and interactive command prompt. |
| 61 | Editor & Legacy ROMs | `test_languages.py` | `test_assembler_cold_start_and_smoke_input` | Verifies Rockwell Assembler ROM cold start and prompt interaction. |
| 62 | Editor & Legacy ROMs | `test_languages.py` | `test_basic_program_loop_and_branch` | Runs a multi-line BASIC FOR/IF loop program and verifies output. |
| 63 | Editor & Legacy ROMs | `test_languages.py` | `test_forth_definitions_loop_and_mathpack` | Defines Forth words, executes DO/LOOP, and invokes Mathpack routines. |
| 64 | Editor & Legacy ROMs | `test_languages.py` | `test_pl65_pass1_and_brk_patch` | Verifies PL/65 Pass 1 compilation and BRK patch handling. |
| 65 | Editor & Legacy ROMs | `test_languages.py` | `test_emu_sd_card_irq_in_language_rom` | Verifies VIA CA1 SD hot-swap IRQ in Emulation Mode updates state and keeps language ROM running. |
| 66 | Editor & Legacy ROMs | `test_languages.py` | `test_pl65_brk_supervisor_and_code_emission` | Verifies PL/65 hooks IRQV2 ($A404) for BRK supervisor calls without trapping to Monitor. |
| 67 | Editor & Legacy ROMs | `test_language_audit.py` | `test_emu_via_ca1_sd_irq_updates_state_and_resumes` | Audit: VIA CA1 SD hot-swap IRQ in Emulation Mode runs IRQV3 and resumes BASIC. |
| 68 | Editor & Legacy ROMs | `test_language_audit.py` | `test_emu_brk_dispatches_hooked_irqv2_and_falls_back_to_monitor` | Audit: EMU_IS_BRK$ dispatches to hooked IRQV2 (<$E000) and falls back to Monitor (>=$E000). |
| 69 | Editor & Legacy ROMs | `test_language_audit.py` | `test_basic_rchtty_break_and_backspace_editing` | Audit: BASIC INLIN Backspace ($08) editing and RCHTTY ESC break interrupt. |
| 70 | Editor & Legacy ROMs | `test_language_audit.py` | `test_mathpack_fp_arithmetic_and_abort_recovery` | Audit: Forth Mathpack FP error recovers cleanly via $D2D4 -> JMP $C282 (ABORT). |
| 71 | Editor & Legacy ROMs | `test_language_audit.py` | `test_assembler_pass2_list_header_underline` | Audit: Assembler Pass 2 LIST option prints 20x '_' underline via OUTALL. |
| 72 | Editor & Legacy ROMs | `test_language_audit.py` | `test_forth_whereo_output_redirection` | Audit: Forth output-redirection primitive calls NEO WHEREO and returns to OK. |
| 73 | Editor & Legacy ROMs | `test_language_audit.py` | `test_pl65_tfile_secondary_source_open_via_sddos` | Audit: PL/65 .TFILE directive opens secondary source file via SD-DOS LOADTA_SD. |
| 74 | Editor & Legacy ROMs | `test_language_audit.py` | `test_pascal16k_compile_run_and_syntax_error_pointer` | Audit: Pascal 16K R (Read/Compile) prints syntax error pointer via CRLF_1 and exits cleanly. |
| 75 | Editor & Legacy ROMs | `test_language_audit.py` | `test_pascal_neo_extern_linkage_integrity` | Audit: Verifies Pascal 16K (INALL, HEX, CRLF_1) and P6 (DU11) Monitor extern linkages. |
| 76 | Editor & Legacy ROMs | `test_language_audit.py` | `test_pascal16k_yn_prompt_via_inall` | Audit: Pascal 16K Z command ('R U SURE?') exercises INALL for N and Y branches. |
| 77 | Editor & Legacy ROMs | `test_language_audit.py` | `test_pascal16k_hex_input_via_hex` | Audit: Pascal 16K converts ASCII hex nibble via NEO Monitor HEX routine. |
| 78 | Editor & Legacy ROMs | `test_language_audit.py` | `test_pascal_p6_unit_close_via_du11` | Audit: Pascal P6 closes active stream cleanly via NEO Monitor DU11. |
| 79 | SD-DOS & OS | `test_sd_dos_sandbox_smoke.py` | `test_symbol_resolution_covers_rom_bss_and_dp` | Verifies DriverSandbox resolves SD-DOS ROM, BSS, and Direct Page symbols from .lst/.txt. |
| 80 | SD-DOS & OS | `test_sd_dos_sandbox_smoke.py` | `test_sd_select_and_deselect_respect_st_busy` | Verifies SD_SELECT/SD_DESELECT wait for ST_BUSY ($10) before toggling chip select. |
| 81 | SD-DOS & OS | `test_sd_dos_sandbox_smoke.py` | `test_spi_byte_primitives_and_fault_injection` | Verifies SPI byte transfer primitives and simulator RX/busy fault injection hooks. |
| 82 | SD-DOS & OS | `test_sd_dos_sandbox_smoke.py` | `test_fat_norm_83_and_far_close_in_entry` | Smoke-tests FAT_NORM_83 filename normalization and SD_CLOSE_IN_ENTRY. |
| 83 | SD-DOS & OS | `test_sd_dos_dir_listing.py` | `test_ls_preserves_filenames_past_256_byte_sector_boundary` | Regression: FAT_VIEW_DIR entries #8..#13 ($100..$1A0) must not wrap XH=0. |
| 84 | SD-DOS & OS | `test_sd_dos_dir_listing.py` | `test_os_sd_ls_bin_lists_all_commands_cleanly` | Verifies LS BIN/ on build/os_sd.img lists all 12 PGZ utilities without truncation. |
| 85 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_init_card_full_handshake_sequence` | Verifies SD_INIT_CARD runs CMD0 -> CMD8 -> CMD55+ACMD41 -> CMD58 -> CMD16 handshake. |
| 86 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_init_card_fails_when_cmd0_never_returns_idle` | Verifies SD_INIT_CARD aborts with Carry Set if CMD0 never returns $01. |
| 87 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_wait_token_found_and_timeout` | Verifies SD_WAIT_TOKEN succeeds on $FE and returns timeout error when absent. |
| 88 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_wait_ready_polls_until_ff` | Verifies SD_WAIT_READY polls SPI until card releases busy ($FF). |
| 89 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_xfer_blk_128_bytes_in_data_bank` | Verifies SD_XFER_BLK streams 128 bytes in Data Bank over MOSI/MISO. |
| 90 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_lba_sector_write_and_read_roundtrip` | Verifies SD_WRITE_SECTOR_LBA and SD_READ_SECTOR_LBA persist and reload 512 B sectors. |
| 91 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_fat16_root_directory_sector_traversal_and_zero_buf` | Verifies FAT_DIR_FIRST_SEC/NEXT_SEC iterate across all 32 root directory sectors. |
| 92 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_fat16_find_entry_skips_deleted_and_finds_across_sectors` | Verifies FAT_FIND_ENTRY skips $E5 deleted entries and locates active 8.3 files. |
| 93 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_fat16_alloc_cluster_and_create_entry` | Verifies FAT_ALLOC_CLUSTER allocates sequential clusters and FAT_CREATE_ENTRY writes 32 B entries. |
| 94 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_calc_cksum_across_banks` | Verifies SD_CALC_CKSUM computes 16-bit additive checksum across non-zero 65C816 banks. |
| 95 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_save_and_restore_dp` | Verifies SD_SAVE_DP and SD_RESTORE_DP preserve all 7 SD-DOS Zero Page bytes ($00F4..$00FA). |
| 96 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_multi_sector_stream_write_and_read_roundtrip` | Verifies 600-byte (>1 sector) SD_OPEN_OUT/PUTC/CLOSE_OUT, SD_OPEN_IN/GETC, and REOPEN_IN. |
| 97 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_entry_abi_preserves_caller_width_flags_dbr_and_sp[True-True]` | Verifies *_ENTRY ABI preserves M=1, X=1 (8-bit A, 8-bit X/Y), DBR, DPR, and SP. |
| 98 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_entry_abi_preserves_caller_width_flags_dbr_and_sp[False-False]` | Verifies *_ENTRY ABI preserves M=0, X=0 (16-bit A, 16-bit X/Y), DBR, DPR, and SP. |
| 99 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_entry_abi_preserves_caller_width_flags_dbr_and_sp[True-False]` | Verifies *_ENTRY ABI preserves M=1, X=0 (8-bit A, 16-bit X/Y), DBR, DPR, and SP. |
| 100 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_entry_abi_preserves_caller_width_flags_dbr_and_sp[False-True]` | Verifies *_ENTRY ABI preserves M=0, X=1 (16-bit A, 8-bit X/Y), DBR, DPR, and SP. |
| 101 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_multi_sector_dump_and_load_cross_64kb_bank_boundary` | Verifies DUMP_ENTRY/LOAD_ENTRY transfer 768 bytes across a 64 KB bank boundary ($02:FE80->$03:017F). |
| 102 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_lba_sector_read_write_above_2048_and_fat_mount_modes` | Verifies 32-bit LBA >=2048 and FAT_MOUNT on blank, MBR FAT16, and superfloppy VBR cards. |
| 103 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_fat16_cluster_chain_engine_alloc_link_free_and_cross_sector_cache` | Verifies FAT16 cluster chain alloc, link, dual-FAT mirror, free/reclaim, and disk-full handling. |
| 104 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_fat16_directory_norm_create_find_subdirs_and_view_dir` | Verifies FAT_NORM_83, LFN/$E5 skipping, subdirectory cluster expansion (>128 entries), and VIEW_DIR. |
| 105 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_fat16_phase5_multi_cluster_stream_dump_load_and_overwrite_reclaim` | Verifies 5,000 B multi-cluster stream I/O, overwrite cluster reclaim, and 5,120 B bank DUMP/LOAD. |
| 106 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_init_card_spi_protocol_compliance` | Verifies exact SD SPI init frames (80 clocks, CMD0/8/55/41/58 CRCs) and SDHC CCS flag. |
| 107 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_sdsc_byte_addressing_and_cmd16` | Verifies SDSC (CCS=0) sends CMD16 (512 B) and shifts CMD17 LBA << 9 for byte addressing. |
| 108 | SD-DOS & OS | `test_sd_dos_low_level.py` | `test_sd_sdsc_write_sector_byte_addressing` | Verifies SD_WRITE_SECTOR_LBA shifts CMD24 LBA << 9 when SD_CCS_FLAG == 1 (SDSC). |
| 109 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_init_disk_entry_confirm_and_abort` | Verifies INIT_DISK_ENTRY aborts on 'N' and formats an MBR + FAT16 volume on 'Y'. |
| 110 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_dump_view_dir_and_load_24bit_bank_roundtrip` | Verifies INIT, DUMP_ENTRY ($02:1000), VIEW_DIR_ENTRY, and LOAD_ENTRY ($03:2000) round-trip. |
| 111 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_load_entry_rejects_bank0_rom_io_overwrite` | Verifies LOAD_ENTRY refuses to overwrite Bank $00 >= $A000 (ROM/I/O protection). |
| 112 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_mkdir_cd_ls_and_nested_file_roundtrip` | Verifies SD> MKDIR, CD, nested DUMP/LOAD, CD .., and CD / root navigation. |
| 113 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_rm_rmdir_and_error_guards` | Verifies RM/RMDIR cluster reclamation and EXISTS, NOT DIR, IS DIR, NOT EMPTY guards. |
| 114 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_monitor_prompt_dispatches_gt_sd_cmd` | Verifies '>' at the Monitor '<' prompt invokes SD_CMD_ENTRY and returns cleanly. |
| 115 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_subdirectory_stream_io_via_whereo_and_wherei` | Verifies stream I/O (SD_OPEN_OUT/IN) targets the active FAT_CUR_DIR_CLUS subdirectory. |
| 116 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_line_editing_backspace_del_and_esc` | Verifies BS (0x08), DEL (0x7F), column-0 clamp, and ESC abort at the SD> prompt. |
| 117 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_help_and_stat` | Verifies SD> HELP command listing and STAT mount/directory cluster report. |
| 118 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_subdirectory_multicluster_stream_io` | Verifies multi-cluster write/read streaming inside a subdirectory. |
| 119 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_unknown_command_prints_question` | Verifies unknown SD> commands print '?' without disturbing FAT_CUR_DIR_CLUS. |
| 120 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_cp_multicluster_file` | Verifies SD> CP copies multi-cluster binary files (including 0x1A bytes) with image integrity. |
| 121 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_cp_overwrites_existing_and_reclaims_clusters` | Verifies SD> CP overwrites an existing destination and reclaims its old cluster chain. |
| 122 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_cp_self_copy_rejected` | Verifies SD> CP rejects copying a file onto itself (case-insensitive) without data loss. |
| 123 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_mv_rename_and_error_paths` | Verifies SD> MV renames files in-place (preserving clusters) and rejects invalid/conflicting args. |
| 124 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_pwd_cat_hex_and_free` | Verifies SD> PWD, CAT, HEX, and FREE commands in root and subdirectories. |
| 125 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_cmp_ascii_and_binary` | Verifies SD> CMP compares ASCII and multi-cluster binary files, reporting OK or DIFF XXXX. |
| 126 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_init_confirm_and_abort` | Verifies SD> INIT aborts on non-Y and formats the FAT16 volume on Y. |
| 127 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_cmd_hex_prints_ascii_column` | Verifies SD> HEX prints aligned \|...\| ASCII column with '.' for non-printable bytes. |
| 128 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_loop_stays_until_esc_and_dir_removed` | Verifies SD> stays in interactive loop until ESC and legacy DIR alias is removed. |
| 129 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_load_and_dump_filename_prompt_esc_abort_and_visual_bs` | Verifies ESC aborts LOAD/DUMP filename prompt and BS visually erases characters. |
| 130 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_format_4gb_sd_card_and_file_roundtrip` | Slow: formats a 4 GiB SD card as FAT16 (SPC=128, 64 KiB clusters) and verifies file I/O. |
| 131 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_sd_spi_commands_sent_during_init_and_io` | Verifies exact SPI command sequence (CMD0/8/55/41/58/9/24/17) logged during init and I/O. |
| 132 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_format_8gb_sd_card_capped_to_4gb_fat16` | Slow: verifies an 8 GiB SDHC card is capped cleanly to the 4 GiB FAT16 ceiling. |
| 133 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_4gb_64kb_cluster_boundary_crossing_roundtrip` | Slow: verifies >64 KiB (70,000 B) file I/O crosses Cluster 2 -> Cluster 3 with SPC=128. |
| 134 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_cmd9_failure_falls_back_to_32mb` | Verifies INIT falls back cleanly to 32 MiB (63,488 sectors) if CMD9 returns an error. |
| 135 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_via_ca1_irq_card_remove_and_reinsert` | Verifies VIA CA1 IRQ handles SD card removal (falling edge) and re-insertion (rising edge). |
| 136 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_hotswap_distinct_card_invalidates_cache` | Verifies hot-swapping to a different SD card image invalidates cached FAT/directory state. |
| 137 | SD-DOS & OS | `test_sd_dos_monitor_api.py` | `test_hotswap_mid_operation_removal_recovers` | Verifies removing the SD card mid-CP aborts cleanly and recovers on re-insertion. |
| 138 | SD-DOS & OS | `test_sd_dos_path_and_tab.py` | `test_path_mkdir_cd_ls_and_dot_traversal` | Verifies multi-segment MKDIR, CD, LS with absolute, relative, '.', '..', and trailing '/'. |
| 139 | SD-DOS & OS | `test_sd_dos_path_and_tab.py` | `test_path_cat_hex_rm_rmdir_across_directories` | Verifies CAT, HEX, RM, and RMDIR across directories without altering CWD. |
| 140 | SD-DOS & OS | `test_sd_dos_path_and_tab.py` | `test_path_cp_mv_cmp_cross_directory_and_dir_shorthand` | Verifies CP, MV, and CMP across directories including directory-target shorthand. |
| 141 | SD-DOS & OS | `test_sd_dos_path_and_tab.py` | `test_tab_whitespace_and_path_only_completion` | Verifies TAB is ignored on command verbs, completes unique paths, and lists ambiguous matches. |
| 142 | SD-DOS & OS | `test_sd_dos_path_and_tab.py` | `test_path_stream_io_and_reopen_across_directories` | Verifies SD_OPEN_OUT/IN/REOPEN_IN_ENTRY accept multi-segment paths. |
| 143 | SD-DOS & OS | `test_sd_dos_wildcards.py` | `test_fat_norm_83_wildcard_expansion` | Verifies FAT_NORM_83 expands '*' and '?' and sets SD_PATH_FLAGS bit 3. |
| 144 | SD-DOS & OS | `test_sd_dos_wildcards.py` | `test_ls_and_rm_wildcards_and_guards` | Verifies LS/RM wildcard matching across directories and rejection in single-file commands. |
| 145 | SD-DOS & OS | `test_os_commands.py` | `test_os_cmds_help_and_missing_file_errors` | Verifies --help (exit 0) and missing-file errors (exit 1) across MORE, HEAD, TAIL, WC. |
| 146 | SD-DOS & OS | `test_os_commands.py` | `test_head_and_tail_counts_and_large_file_seek` | Verifies HEAD/TAIL line counts and fast SD_API_SEEK on 104 KB MONITOR.S. |
| 147 | SD-DOS & OS | `test_os_commands.py` | `test_more_forward_backward_navigation_and_quit` | Verifies MORE 23-line pagination, forward/backward scrolling, and quit. |
| 148 | SD-DOS & OS | `test_os_commands.py` | `test_wc_counts_flags_multi_file_and_fast_byte_seek` | Verifies WC -l/-w/-c counts, multi-file TOTAL, and O(1) -c byte seek on MONITOR.S. |
| 149 | SD-DOS & OS | `test_os_commands.py` | `test_grep_patterns_flags_wildcards_and_large_file` | Verifies GREP -i/-v/-n/-c/-l, regex anchors/wildcards, *.TXT glob, and 104 KB MONITOR.S. |
| 150 | SD-DOS & OS | `test_os_commands.py` | `test_sed_subst_addresses_inplace_and_large_file` | Verifies SED s///g, & backreference, -n/p ranges, d, q, -i in-place edit, and MONITOR.S. |
| 151 | SD-DOS & OS | `test_os_commands.py` | `test_find_recursive_filters_and_operators` | Verifies FIND recursive traversal, -name, -type, -size, -empty, -maxdepth, !, -o, and -ls. |
| 152 | SD-DOS & OS | `test_os_commands.py` | `test_cut_fields_chars_delimiters_and_wildcards` | Verifies CUT -f, -d, -s, -o output delimiter, -c ranges, and *.CSV wildcards. |
| 153 | SD-DOS & OS | `test_os_commands.py` | `test_diff_normal_unified_flags_and_dir_target` | Verifies DIFF normal hunks, -u unified, -q brief, -i/-w/-B flags, and directory targets. |
| 154 | SD-DOS & OS | `test_os_commands.py` | `test_patch_unified_normal_reverse_dryrun_and_rollback` | Verifies PATCH unified/normal diffs, -o, in-place, -R reverse, --dry-run, -N, and rollback. |
| 155 | SD-DOS & OS | `test_os_commands.py` | `test_patch_header_target_strip_and_fuzz_offset` | Verifies PATCH -p N header target auto-detection and line-offset fuzz matching. |
| 156 | SD-DOS & OS | `test_os_commands.py` | `test_diff_multisector_and_cut_byte_output_delim` | Verifies DIFF >512 B multi-sector streaming and CUT -b, -o, and open-ended ranges. |
| 157 | Calypsi C & PGZ | `test_calypsi_c_runtime.py` | `test_calypsi_hello_sddos_end_to_end` | Compiles and runs Calypsi C hello_sddos end-to-end on AIM-65 NEO. |
| 158 | Calypsi C & PGZ | `test_calypsi_c_runtime.py` | `test_calypsi_rtc_and_file_ops_end_to_end` | Verifies Calypsi C RTC and SD-DOS file operations end-to-end. |
| 159 | Calypsi C & PGZ | `test_calypsi_c_runtime.py` | `test_calypsi_hierarchical_paths_end_to_end` | Verifies Calypsi C hierarchical subdirectory path APIs end-to-end. |
| 160 | Calypsi C & PGZ | `test_calypsi_c_runtime.py` | `test_calypsi_directory_apis_end_to_end` | Verifies Calypsi C directory traversal APIs (opendir/readdir/closedir) end-to-end. |
| 161 | Calypsi C & PGZ | `test_calypsi_irq.py` | `test_calypsi_c_irqv4_far_timer1` | Builds TESTIRQ.PGZ, runs under SD-DOS, and verifies VIA T1 C ISR delivery & IRQV4_FAR restore. |
| 162 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_hello_pgz` | Builds HELLO.PGZ, stages to SD, runs via SD> RUN HELLO, and verifies clean return. |
| 163 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_rtc_pgz` | Builds TESTRTC.PGZ, runs via SD-DOS, and verifies RTC + rename/unlink. |
| 164 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_paths_pgz` | Builds PATHS.PGZ, stages subdirs, and verifies path operations via SD> RUN. |
| 165 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_dirs_pgz` | Builds DIRS.PGZ, runs via SD-DOS, and verifies directory APIs. |
| 166 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_pgz_protection_and_format_checks` | Verifies SD> RUN rejects non-PGZ files (BAD PGZ) and protected RAM segments (PROT ERR). |
| 167 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_args_pgz` | Builds ARGS.PGZ and verifies argc/argv parsing edge cases via SD-DOS RUN. |
| 168 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_copy_pgz` | Builds COPY.PGZ and verifies CLI file copy and argv survival across SD I/O. |
| 169 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_bin_fallback` | Verifies SD> RUN falls back to /BIN when invoked from a subdirectory without a path. |
| 170 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_calypsi_ls_pgz` | Verifies C sd_opendir/sd_readdir/sd_closedir via LS.PGZ on root and subdirectory. |
| 171 | Calypsi C & PGZ | `test_sddos_run_pgz.py` | `test_sddos_run_skips_same_named_dir_for_bin_fallback` | Verifies bare command skips a same-named directory and falls back to /BIN. |
| 172 | Math ROM | `test_math_rom_phase1.py` | `test_math_rom_build_and_symbols` | Verifies Math_ROM.raw build, size, and generated math_syms.inc/.h jump table vectors. |
| 173 | Math ROM | `test_math_rom_phase1.py` | `test_math_rom_65816_jsl_execution` | Exercises all 22 Math_ROM.raw Bank $25 JSL vectors directly from 65C816 assembly. |
| 174 | Math ROM | `test_math_rom_phase2.py` | `test_calypsi_c_math32_bindings_e2e` | Verifies libaim65neo.a C bindings calling Math_ROM.raw end-to-end. |
| 175 | Math ROM | `test_math_rom_phase3.py` | `test_forneo_math_rom_vs_standalone_size_and_output` | Compares FOR-NEO Bank $25 Math_ROM.raw vs --standalone PGZ binary size and output. |
| 176 | Math ROM | `test_math_rom_phase3.py` | `test_forneo_native_fort_pgz_parity_both_modes` | Verifies host fort_host and native 65C816 FORT.PGZ emit byte-identical PGZs in both modes. |
| 177 | Math ROM | `test_math_rom_phase4_fp.py` | `test_opt_fmul_edge_cases_and_random_ulp` | Verifies <=1 ULP accuracy, edge cases, and ABI preservation for opt_fmul (250+ random pairs). |
| 178 | Math ROM | `test_math_rom_phase4_fp.py` | `test_opt_fadd_fsub_alignment_cancellation_and_random_ulp` | Verifies <=1 ULP accuracy, alignment/cancellation sweeps, and ABI for opt_fadd/opt_fsub. |
| 179 | Math ROM | `test_math_rom_phase4_fp.py` | `test_opt_fdiv_edge_cases_and_random_ulp` | Verifies <=1 ULP accuracy, pow2/8-bit/24-bit paths, and 0/0, x/0 edge cases for opt_fdiv. |
| 180 | Math ROM | `test_math_rom_phase5_trans.py` | `test_opt_fsqrt_edge_cases_and_random_ulp` | Verifies <=1 ULP accuracy and domain edge cases for table-driven opt_fsqrt. |
| 181 | Math ROM | `test_math_rom_phase5_trans.py` | `test_opt_fsin_fcos_ftan_accuracy_and_identities` | Verifies <=2 ULP accuracy, range reduction, and trig identities for opt_fsin/fcos/ftan. |
| 182 | Math ROM | `test_math_rom_phase5_trans.py` | `test_opt_fexp_edge_cases_and_random_ulp` | Verifies <=2 ULP accuracy and overflow/underflow bounds for opt_fexp. |
| 183 | Math ROM | `test_math_rom_phase5_trans.py` | `test_opt_flog_and_flog10_edge_cases_and_random_ulp` | Verifies <=2 ULP accuracy, near-1.0 cancellation, and domain errors for opt_flog/flog10. |
| 184 | Math ROM | `test_math_rom_phase5_trans.py` | `test_opt_fatan_and_fatan2_edge_cases_and_random_ulp` | Verifies <=2 ULP accuracy and 4-quadrant signs for opt_fatan and rt_fatan2. |
| 185 | FOR-NEO Fortran 77 | `test_fortran_doc_examples.py` | `test_doc_examples_compile_and_run_on_aim65_neo` | Compiles and runs all 6 documented Fortran 77 examples on AIM-65 NEO. |
| 186 | FOR-NEO Fortran 77 | `test_fortran_doc_examples.py` | `test_os_sd_examples_directory_staged` | Verifies build/os_sd.img:/EXAMPLES contains all staged Fortran example sources. |
| 187 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[char_type.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture char_type.for. |
| 188 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[common_blk.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture common_blk.for. |
| 189 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[const_fold.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture const_fold.for. |
| 190 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[data_stmt.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture data_stmt.for. |
| 191 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[format_io.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture format_io.for. |
| 192 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[implicit_main.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture implicit_main.for. |
| 193 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[implicit_real.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture implicit_real.for. |
| 194 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[int16_overflow.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture int16_overflow.for. |
| 195 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[int4_type.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture int4_type.for. |
| 196 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[logic_if.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture logic_if.for. |
| 197 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[real_literal.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture real_literal.for. |
| 198 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[real_type.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture real_type.for. |
| 199 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[sieve.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture sieve.for. |
| 200 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_valid_fixtures[sub_func.for]` | Validates FOR-NEO v1 syntax and semantics accept valid fixture sub_func.for. |
| 201 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_valid_fixtures_accepted_by_gfortran_oracle[sieve.for]` | Cross-verifies fixture sieve.for is accepted as legal Fortran 77 by gfortran oracle. |
| 202 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_valid_fixtures_accepted_by_gfortran_oracle[logic_if.for]` | Cross-verifies fixture logic_if.for is accepted as legal Fortran 77 by gfortran oracle. |
| 203 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_valid_fixtures_accepted_by_gfortran_oracle[const_fold.for]` | Cross-verifies fixture const_fold.for is accepted as legal Fortran 77 by gfortran oracle. |
| 204 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_valid_fixtures_accepted_by_gfortran_oracle[implicit_main.for]` | Cross-verifies fixture implicit_main.for is accepted as legal Fortran 77 by gfortran oracle. |
| 205 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[arith_if.for]` | Verifies out-of-scope construct in arith_if.for fails cleanly with [UNSUPPORTED]. |
| 206 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[comp_goto.for]` | Verifies out-of-scope construct in comp_goto.for fails cleanly with [UNSUPPORTED]. |
| 207 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[complex_type.for]` | Verifies out-of-scope construct in complex_type.for fails cleanly with [UNSUPPORTED]. |
| 208 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[double_prec.for]` | Verifies out-of-scope construct in double_prec.for fails cleanly with [UNSUPPORTED]. |
| 209 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[equiv_stmt.for]` | Verifies out-of-scope construct in equiv_stmt.for fails cleanly with [UNSUPPORTED]. |
| 210 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[f90_enddo.for]` | Verifies out-of-scope construct in f90_enddo.for fails cleanly with [UNSUPPORTED]. |
| 211 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[long_ident.for]` | Verifies out-of-scope construct in long_ident.for fails cleanly with [UNSUPPORTED]. |
| 212 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_unsupported_fixtures[underscore_id.for]` | Verifies out-of-scope construct in underscore_id.for fails cleanly with [UNSUPPORTED]. |
| 213 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_syntax_fixtures[bad_dot_op.for]` | Verifies malformed syntax in bad_dot_op.for fails cleanly with [SYNTAX]. |
| 214 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_syntax_fixtures[else_without_if.for]` | Verifies malformed syntax in else_without_if.for fails cleanly with [SYNTAX]. |
| 215 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_syntax_fixtures[missing_end.for]` | Verifies malformed syntax in missing_end.for fails cleanly with [SYNTAX]. |
| 216 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_syntax_fixtures[orphan_cont.for]` | Verifies malformed syntax in orphan_cont.for fails cleanly with [SYNTAX]. |
| 217 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_syntax_fixtures[unterm_str.for]` | Verifies malformed syntax in unterm_str.for fails cleanly with [SYNTAX]. |
| 218 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[arity_mismatch.for]` | Verifies semantic violation in arity_mismatch.for fails cleanly with [SEMANTIC]. |
| 219 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[dup_label.for]` | Verifies semantic violation in dup_label.for fails cleanly with [SEMANTIC]. |
| 220 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[missing_main.for]` | Verifies semantic violation in missing_main.for fails cleanly with [SEMANTIC]. |
| 221 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[modify_do_var.for]` | Verifies semantic violation in modify_do_var.for fails cleanly with [SEMANTIC]. |
| 222 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[overlap_do_if.for]` | Verifies semantic violation in overlap_do_if.for fails cleanly with [SEMANTIC]. |
| 223 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[recursive_fn.for]` | Verifies semantic violation in recursive_fn.for fails cleanly with [SEMANTIC]. |
| 224 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[return_in_main.for]` | Verifies semantic violation in return_in_main.for fails cleanly with [SEMANTIC]. |
| 225 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[spec_after_exec.for]` | Verifies semantic violation in spec_after_exec.for fails cleanly with [SEMANTIC]. |
| 226 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[type_mismatch.for]` | Verifies semantic violation in type_mismatch.for fails cleanly with [SEMANTIC]. |
| 227 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[unclosed_do.for]` | Verifies semantic violation in unclosed_do.for fails cleanly with [SEMANTIC]. |
| 228 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[undef_label.for]` | Verifies semantic violation in undef_label.for fails cleanly with [SEMANTIC]. |
| 229 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fortran_invalid_sema_fixtures[unset_fn_ret.for]` | Verifies semantic violation in unset_fn_ret.for fails cleanly with [SEMANTIC]. |
| 230 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fort_host_cli_options_and_pgz_derivation` | Verifies fort_host --help, unknown flags, and .FOR -> .PGZ path derivation. |
| 231 | FOR-NEO Fortran 77 | `test_fortran_phase1.py` | `test_fort_pgz_native_execution_on_aim65_neo` | Runs native 65C816 FORT.PGZ under SD-DOS on valid, multi-unit, and invalid .FOR files. |
| 232 | FOR-NEO Fortran 77 | `test_fortran_phase2.py` | `test_pgz_binary_structure` | Verifies emitted .PGZ header, Bank $02 load address, prologue opcodes, and entry record. |
| 233 | FOR-NEO Fortran 77 | `test_fortran_phase2.py` | `test_execute_compiled_fortran_programs_on_aim65_neo` | Compiles and runs SIEVE, SUBFNC, LOGTST, CTRL (DO/IF/SWAP), and interactive ARITH. |
| 234 | FOR-NEO Fortran 77 | `test_fortran_phase2.py` | `test_self_hosted_compile_and_run_on_aim65_neo` | Compiles SIEVE.FOR -> SIEVE.PGZ natively on AIM-65 NEO and verifies byte-identical output. |
| 235 | FOR-NEO Fortran 77 | `test_fortran_phase3.py` | `test_phase3_stress_arrays_goto_dummy_do_and_nested_stop` | Verifies 3D negative-bound arrays, dummy-arg DO loops, GOTO, deep exprs, and nested STOP. |
| 236 | FOR-NEO Fortran 77 | `test_fortran_phase3.py` | `test_phase3_os_sd_bare_fort_compile_and_run` | Boots production build/os_sd.img, runs bare FORT from /BIN, and executes output .PGZ. |
| 237 | FOR-NEO Fortran 77 | `test_fortran_phase3.py` | `test_phase3_bundled_fortran_samples` | Compiles and runs all bundled examples/fortran/*.FOR programs on AIM-65 NEO. |
| 238 | FOR-NEO Fortran 77 | `test_fortran_phase4_char_format.py` | `test_phase4b_character_and_format_diagnostics` | Validates ANSI F77 compile-time diagnostics for CHARACTER*N and FORMAT. |
| 239 | FOR-NEO Fortran 77 | `test_fortran_phase4_char_format.py` | `test_phase4b_character_ops_dummy_assumed_and_char_fn_on_aim65_neo` | Verifies CHARACTER*N, *(*) dummy args, CHAR FUNCTION, //, substrings, DATA, COMMON, intrinsics. |
| 240 | FOR-NEO Fortran 77 | `test_fortran_phase4_char_format.py` | `test_phase4b_formatted_io_reversion_and_self_hosted_fort` | Verifies FORMAT (Iw, Iw.m, A, Aw, nX, /, repeats, * overflow, reversion) & FORT.PGZ parity. |
| 241 | FOR-NEO Fortran 77 | `test_fortran_phase4_common_data.py` | `test_phase4a_common_and_data_semantic_diagnostics` | Validates ANSI F77 semantic error checks for COMMON, DATA, and BLOCK DATA. |
| 242 | FOR-NEO Fortran 77 | `test_fortran_phase4_common_data.py` | `test_phase4a_common_blocks_and_block_data_on_aim65_neo` | Verifies blank COMMON, named COMMON (growing/split), and BLOCK DATA on AIM-65 NEO. |
| 243 | FOR-NEO Fortran 77 | `test_fortran_phase4_common_data.py` | `test_phase4a_data_repeats_implied_do_and_self_hosted_fort` | Verifies DATA repeats, negative bounds, nested implied-DO, and native FORT.PGZ parity. |
| 244 | FOR-NEO Fortran 77 | `test_fortran_phase4_num32.py` | `test_integer4_arithmetic_and_io` | Verifies INTEGER*4 32-bit signed arithmetic and formatted/list-directed I/O. |
| 245 | FOR-NEO Fortran 77 | `test_fortran_phase4_num32.py` | `test_real4_arithmetic_intrinsics_and_format` | Verifies IEEE-754 REAL*4 arithmetic, intrinsics, and Fw.d FORMAT output. |
| 246 | FOR-NEO Fortran 77 | `test_fortran_phase4_num32.py` | `test_real4_and_int4_read` | Verifies interactive/list-directed READ into REAL*4 and INTEGER*4 variables. |
| 247 | FOR-NEO Fortran 77 | `test_fortran_phase5_file_io.py` | `test_open_close_read_write_pgz_generation` | Verifies OPEN, CLOSE, and file-unit READ/WRITE .PGZ code generation. |
| 248 | FOR-NEO Fortran 77 | `test_fortran_phase5_file_io.py` | `test_two_simultaneous_units_and_list_directed_io` | Verifies codegen for two simultaneously open file units with list-directed I/O. |
| 249 | FOR-NEO Fortran 77 | `test_fortran_phase5_file_io.py` | `test_sd_dos_formatted_roundtrip_eof_err_delete_and_native_parity` | Verifies full SD-DOS file I/O lifecycle (EOF, ERR, DELETE) with host/native parity. |
| 250 | FOR-NEO Fortran 77 | `test_fortran_phase5_file_io.py` | `test_sd_dos_two_simultaneous_units_filter` | Runs two simultaneous SD-DOS units (IN + OUT filter) with list-directed READ. |
| 251 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_valid_basic` | Validates basic valid FORTRAN 77 OPEN and CLOSE statements. |
| 252 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_keyword_order_and_trailing_blanks` | Validates OPEN/CLOSE keyword specifier ordering and trailing blank handling. |
| 253 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_multi_unit_reset` | Validates multi-unit OPEN/CLOSE semantic state resets across program units. |
| 254 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[console_star_unit_open]` | Rejects OPEN(*, FILE=...) on console unit '*'. |
| 255 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[console_star_unit_close]` | Rejects CLOSE(*) on console unit '*'. |
| 256 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[missing_unit]` | Rejects OPEN missing a UNIT specifier. |
| 257 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[duplicate_unit]` | Rejects duplicate positional + keyword UNIT= in OPEN. |
| 258 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[missing_file_on_open]` | Rejects OPEN(STATUS='OLD') without FILE= specifier. |
| 259 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[scratch_with_file]` | Rejects OPEN with both FILE= and STATUS='SCRATCH'. |
| 260 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[invalid_open_status]` | Rejects invalid OPEN STATUS= value ('BOGUS'). |
| 261 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[invalid_close_status]` | Rejects invalid CLOSE STATUS= value ('OLD'). |
| 262 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[non_integer_unit]` | Rejects non-INTEGER UNIT specifier in OPEN. |
| 263 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[non_char_file]` | Rejects non-CHARACTER FILE= specifier in OPEN. |
| 264 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[non_integer_iostat]` | Rejects non-INTEGER IOSTAT= variable in OPEN. |
| 265 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[err_format_label]` | Rejects ERR= pointing to a FORMAT label in OPEN. |
| 266 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[unsupported_access_direct]` | Rejects unsupported ACCESS='DIRECT' (only SEQUENTIAL supported). |
| 267 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[unsupported_form_unformatted]` | Rejects unsupported FORM='UNFORMATTED' (only FORMATTED supported). |
| 268 | FOR-NEO Fortran 77 | `test_fortran_phase5_open_close.py` | `test_open_close_diagnostics[unsupported_recl]` | Rejects unsupported RECL= specifier in OPEN. |
| 269 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_valid_forms` | Validates legal F77 READ/WRITE control information list forms. |
| 270 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_console_write_still_compiles_to_pgz` | Ensures legacy console READ/WRITE(*\|5\|6, ...) codegen path remains intact. |
| 271 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_file_write_codegen_emits_pgz` | Verifies file-unit WRITE(10, *) compiles cleanly to a .PGZ binary. |
| 272 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[empty_cilist]` | Rejects empty WRITE() control list missing UNIT specifier. |
| 273 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[write_with_end]` | Rejects END= specifier on WRITE (allowed only on READ). |
| 274 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[missing_unit]` | Rejects WRITE(FMT=*) missing UNIT specifier. |
| 275 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[missing_fmt_unformatted]` | Rejects unformatted WRITE(10) without FMT specifier. |
| 276 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[positional_fmt_after_keyword_unit]` | Rejects positional '*' after keyword UNIT=10. |
| 277 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[end_format_label]` | Rejects READ END= pointing to a FORMAT statement label. |
| 278 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[undefined_end_label]` | Rejects READ END= pointing to an undefined label (999). |
| 279 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[unresolved_fmt_label_in_file_rw]` | Rejects file WRITE format label pointing to non-FORMAT statement. |
| 280 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[rec_unsupported]` | Rejects unsupported direct-access REC= specifier in READ. |
| 281 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[internal_file_char_literal_write_rejected]` | Rejects internal-file WRITE into a CHARACTER literal. |
| 282 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[real_unit_rejected]` | Rejects REAL variable used as UNIT specifier in WRITE. |
| 283 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[negative_unit_in_write]` | Rejects negative UNIT number in WRITE. |
| 284 | FOR-NEO Fortran 77 | `test_fortran_phase5_rw_cilist.py` | `test_rw_cilist_diagnostics[non_integer_iostat]` | Rejects non-INTEGER IOSTAT= variable in WRITE. |
| 285 | FOR-NEO Fortran 77 | `test_fortran_phase5_step6_pos_inquire.py` | `test_step6_sema_diagnostics` | Validates F77 12.10.3/12.10.4 compile-time checks for REWIND, BACKSPACE, ENDFILE, INQUIRE. |
| 286 | FOR-NEO Fortran 77 | `test_fortran_phase5_step6_pos_inquire.py` | `test_step6_rewind_endfile_backspace_inquire_and_native_parity` | Verifies REWIND, BACKSPACE, ENDFILE, INQUIRE (FILE=/UNIT=), and native FORT.PGZ parity. |
| 287 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_int16_only_zero_num32` | Verifies pure INTEGER*2 program emits zero 32-bit/FP runtime (used_mask == 0). |
| 288 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_int32_io_pulls_int32_math_transitively` | Verifies N32_INT_IO transitively pulls N32_INT_MATH (divmod32/mul32/neg32). |
| 289 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_read_without_f32_print` | Verifies N32_F32_READ compiles/runs without emitting N32_F32_PRINT. |
| 290 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_print_without_f32_read` | Verifies N32_F32_PRINT compiles/runs without N32_F32_READ or transcendentals. |
| 291 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_sqrt_and_pow_isolated` | Verifies N32_F32_SQRT (SQRT, REAL**INT) emits isolated from transcendentals/F32_PRINT. |
| 292 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_trig_isolated` | Verifies N32_F32_TRIG (SIN/COS/TAN) emits isolated from EXP/LOG/ATAN/F32_PRINT. |
| 293 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_exp_isolated` | Verifies N32_F32_EXP emits isolated from TRIG/LOG/ATAN/F32_PRINT. |
| 294 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_log_isolated` | Verifies N32_F32_LOG (LOG/LOG10) emits isolated from TRIG/EXP/ATAN/F32_PRINT. |
| 295 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_f32_atan_isolated` | Verifies N32_F32_ATAN (ATAN/ATAN2) emits isolated from TRIG/EXP/LOG/F32_PRINT. |
| 296 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_binary_size_ordering` | Verifies dead-runtime stripping measurably reduces emitted .PGZ binary sizes. |
| 297 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_char_ops_without_fmt_io` | Verifies RT_BASE_CHAR_OPS works via PRINT * without emitting RT_BASE_FMT_IO. |
| 298 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_char_data_init_pulls_char_ops` | Verifies CHARACTER DATA initialization pulls RT_BASE_CHAR_OPS before emission. |
| 299 | FOR-NEO Fortran 77 | `test_fortran_rt_stripping.py` | `test_strip_fmt_io_tabs_and_internal_file` | Verifies RT_BASE_FMT_IO handles tabs + internal file I/O and pulls RT_BASE_CHAR_OPS. |
| 300 | FOR-NEO Fortran 77 | `test_fortran_step_a_intrinsics_char_conv.py` | `test_step_a_f77_intrinsic_type_diagnostics` | Validates ANSI F77 type diagnostics for intrinsics, character ops, and conversions. |
| 301 | FOR-NEO Fortran 77 | `test_fortran_step_a_intrinsics_char_conv.py` | `test_step_a_intrinsics_char_and_conversions_parity` | Verifies F77 intrinsics, character ops, and numeric conversions (host + native parity). |
| 302 | FOR-NEO Fortran 77 | `test_fortran_step_b_format_internal_io.py` | `test_step_b_internal_write_literal_rejected` | Rejects internal-file WRITE targeting a string literal. |
| 303 | FOR-NEO Fortran 77 | `test_fortran_step_b_format_internal_io.py` | `test_step_b_format_and_internal_io_parity` | Verifies Ew.d, Lw, nH Hollerith, Tn/TLn/TRn tabbing, and internal file I/O parity. |
| 304 | FOR-NEO Fortran 77 | `test_fortran_step_c_compliance_bench.py` | `test_step_c_ansi_f77_compliance_parity` | End-to-end ANSI X3.9-1978 compliance test (control flow, COMMON/DATA, FORMAT, internal I/O). |
| 305 | FOR-NEO Fortran 77 | `test_fortran_step_c_compliance_bench.py` | `test_step_c_scientific_benchmarks_parity` | 65C816 scientific benchmark suite (Sieve, 6x6 MatMul, Simpson+NR SQRT, INT4 cubes). |
| 306 | FOR-NEO Fortran 77 | `test_fortran_transcendentals.py` | `test_transcendentals_semantic_type_and_arity_checks` | Verifies SIN/COS/TAN/EXP/LOG/LOG10/ATAN/ATAN2 reject INTEGER arguments and bad arity. |
| 307 | FOR-NEO Fortran 77 | `test_fortran_transcendentals.py` | `test_transcendentals_execution_and_accuracy_on_65816` | Verifies REAL*4 transcendental execution and ULP accuracy on 65C816. |
| 308 | FOR-NEO Fortran 77 | `test_fortran_transcendentals.py` | `test_math_edge_cases_and_precision_on_65816` | Stress-tests div-by-zero, underflow/overflow, domain guards, and sensitive regions. |
| 309 | FOR-NEO Fortran 77 | `test_fortran_transcendentals.py` | `test_native_fort_pgz_byte_identical_transcendental_codegen` | Verifies fort_host and native FORT.PGZ emit byte-identical transcendental .PGZ binaries. |
| 310 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[01_fib.go]` | 3-way differential test (go run vs host VM vs 65C816): Iterative Fibonacci sequence. |
| 311 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[02_rec_fib.go]` | 3-way differential test (go run vs host VM vs 65C816): Recursive Fibonacci calls. |
| 312 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[02_sort.go]` | 3-way differential test (go run vs host VM vs 65C816): Slice sorting algorithm. |
| 313 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[03_arith.go]` | 3-way differential test (go run vs host VM vs 65C816): Integer arithmetic & bitwise operations. |
| 314 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[03_strrev.go]` | 3-way differential test (go run vs host VM vs 65C816): String reversal and byte indexing. |
| 315 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[04_float32.go]` | 3-way differential test (go run vs host VM vs 65C816): IEEE-754 float32 arithmetic via Math ROM. |
| 316 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[04_struct.go]` | 3-way differential test (go run vs host VM vs 65C816): Struct field access and mutation. |
| 317 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[05_branch.go]` | 3-way differential test (go run vs host VM vs 65C816): Conditional branching and switch statements. |
| 318 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[05_chan.go]` | 3-way differential test (go run vs host VM vs 65C816): Goroutine channel send/receive synchronization. |
| 319 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[06_gcd.go]` | 3-way differential test (go run vs host VM vs 65C816): Euclidean GCD loop. |
| 320 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[07_gc_stress.go]` | 3-way differential test (go run vs host VM vs 65C816): Garbage collector allocation stress test. |
| 321 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[08_fanin.go]` | 3-way differential test (go run vs host VM vs 65C816): Multi-goroutine channel fan-in pattern. |
| 322 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[09_maps.go]` | 3-way differential test (go run vs host VM vs 65C816): Hash map insert, lookup, and delete. |
| 323 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[10_closures.go]` | 3-way differential test (go run vs host VM vs 65C816): Closures capturing lexical variables. |
| 324 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[11_interfaces.go]` | 3-way differential test (go run vs host VM vs 65C816): Dynamic interface dispatch. |
| 325 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[12_defer_panic.go]` | 3-way differential test (go run vs host VM vs 65C816): Defer, panic, and recover unwinding. |
| 326 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_01_neg_div_mod.go]` | 3-way differential test (go run vs host VM vs 65C816): Signed negative division and modulo semantics. |
| 327 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_02_int32_bounds.go]` | 3-way differential test (go run vs host VM vs 65C816): 32-bit signed integer min/max boundary wrap. |
| 328 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_03_short_circuit.go]` | 3-way differential test (go run vs host VM vs 65C816): Boolean && and \|\| short-circuit evaluation. |
| 329 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_04_nested_loops.go]` | 3-way differential test (go run vs host VM vs 65C816): Nested loops with break/continue. |
| 330 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_05_deep_recursion.go]` | 3-way differential test (go run vs host VM vs 65C816): Deep call-stack recursion. |
| 331 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_06_mutual_recursion.go]` | 3-way differential test (go run vs host VM vs 65C816): Mutually recursive functions. |
| 332 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_07_ackermann.go]` | 3-way differential test (go run vs host VM vs 65C816): Ackermann function recursion stress. |
| 333 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_08_multi_arg_call.go]` | 3-way differential test (go run vs host VM vs 65C816): Multi-argument function call ABI. |
| 334 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_09_f32_neg_zero.go]` | 3-way differential test (go run vs host VM vs 65C816): IEEE-754 float32 signed -0.0 semantics. |
| 335 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_10_f32_casts.go]` | 3-way differential test (go run vs host VM vs 65C816): float32 <-> int32 conversion casts. |
| 336 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_11_f32_compare.go]` | 3-way differential test (go run vs host VM vs 65C816): float32 relational comparisons. |
| 337 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_12_f32_newton_sqrt.go]` | 3-way differential test (go run vs host VM vs 65C816): Newton-Raphson float32 square root loop. |
| 338 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_13_slice_alias.go]` | 3-way differential test (go run vs host VM vs 65C816): Shared backing-array slice aliasing. |
| 339 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_14_insertion_sort.go]` | 3-way differential test (go run vs host VM vs 65C816): In-place insertion sort on slices. |
| 340 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_15_struct_pointer.go]` | 3-way differential test (go run vs host VM vs 65C816): Struct pointer dereferencing and mutation. |
| 341 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_16_struct_value_copy.go]` | 3-way differential test (go run vs host VM vs 65C816): Struct pass-by-value copy semantics. |
| 342 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_17_utf8_roundtrip.go]` | 3-way differential test (go run vs host VM vs 65C816): UTF-8 string/rune round-trip encoding. |
| 343 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_18_empty_string.go]` | 3-way differential test (go run vs host VM vs 65C816): Empty string edge cases and concatenation. |
| 344 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_19_byte_mutate.go]` | 3-way differential test (go run vs host VM vs 65C816): Byte-slice mutation and string conversion. |
| 345 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_20_ascii_checksum.go]` | 3-way differential test (go run vs host VM vs 65C816): ASCII string checksum computation. |
| 346 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_21_ping_pong.go]` | 3-way differential test (go run vs host VM vs 65C816): Two-goroutine ping-pong channel exchange. |
| 347 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_22_pipeline_3stage.go]` | 3-way differential test (go run vs host VM vs 65C816): 3-stage concurrent goroutine pipeline. |
| 348 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_23_buf_wraparound.go]` | 3-way differential test (go run vs host VM vs 65C816): Buffered channel ring-buffer wraparound. |
| 349 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_24_multi_worker_fanin.go]` | 3-way differential test (go run vs host VM vs 65C816): Multi-worker concurrent fan-in aggregation. |
| 350 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_25_nested_spawn.go]` | 3-way differential test (go run vs host VM vs 65C816): Goroutines spawning child goroutines. |
| 351 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_26_gc_during_chan.go]` | 3-way differential test (go run vs host VM vs 65C816): GC triggered during active channel I/O. |
| 352 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_27_map_tombstone_reuse.go]` | 3-way differential test (go run vs host VM vs 65C816): Map delete tombstone slot reuse. |
| 353 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_28_map_growth_64.go]` | 3-way differential test (go run vs host VM vs 65C816): Map dynamic rehashing past 64 entries. |
| 354 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_29_map_str_edge.go]` | 3-way differential test (go run vs host VM vs 65C816): Map string-key edge cases. |
| 355 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_30_map_in_func.go]` | 3-way differential test (go run vs host VM vs 65C816): Map passed and mutated across functions. |
| 356 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_31_nested_closures.go]` | 3-way differential test (go run vs host VM vs 65C816): Multi-level nested closure captures. |
| 357 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_32_shared_closure_state.go]` | 3-way differential test (go run vs host VM vs 65C816): Multiple closures sharing mutable upvalue. |
| 358 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_33_iface_multi_type.go]` | 3-way differential test (go run vs host VM vs 65C816): Interface holding multiple concrete types. |
| 359 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_34_iface_type_assert_fail.go]` | 3-way differential test (go run vs host VM vs 65C816): Comma-ok failed interface type assertion. |
| 360 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_35_func_value_pass.go]` | 3-way differential test (go run vs host VM vs 65C816): First-class function values passed as arguments. |
| 361 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_36_defer_lifo_args.go]` | 3-way differential test (go run vs host VM vs 65C816): Defer LIFO order and eager argument evaluation. |
| 362 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_37_panic_unwind_3frames.go]` | 3-way differential test (go run vs host VM vs 65C816): Panic unwinding across 3 stack frames. |
| 363 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_38_recover_no_panic.go]` | 3-way differential test (go run vs host VM vs 65C816): Recover returning nil when no panic is active. |
| 364 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_39_nested_recover.go]` | 3-way differential test (go run vs host VM vs 65C816): Nested panic/recover inside deferred calls. |
| 365 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_40_gc_closures_maps.go]` | 3-way differential test (go run vs host VM vs 65C816): GC liveness tracing across closures and maps. |
| 366 | Go-NEO VM | `test_go_vm.py` | `test_go_vm_3way_differential[p8_41_preempt_spin.go]` | 3-way differential test (go run vs host VM vs 65C816): Cooperative/preemptive goroutine spin-loop scheduling. |
| 367 | Go-NEO VM | `test_go_vm.py` | `test_go_pgz_via_sddos` | End-to-end SD-DOS test: stages .GOZ to SD card and executes via 'SD> GO <file.goz>'. |
| 368 | MicroPython & Machine HAL | `test_python_labs.py` | `test_labs_01_to_05_gpio_and_signal` | Runs MicroPython hardware Labs 01-05 (VIA GPIO pins and Signal abstraction). |
| 369 | MicroPython & Machine HAL | `test_python_labs.py` | `test_labs_06_to_08_memory_guardrails_and_time` | Runs MicroPython Labs 06-08 (machine.mem guardrails and timebase). |
| 370 | MicroPython & Machine HAL | `test_python_labs.py` | `test_labs_09_to_11_timer_irq_and_reaction` | Runs MicroPython Labs 09-11 (VIA Timers, Pin IRQs, and reaction timer). |
| 371 | MicroPython & Machine HAL | `test_python_labs.py` | `test_labs_12_to_14_sd_logger_sampler_and_checksum` | Runs MicroPython Labs 12-14 (SD file logger, data sampler, and checksums). |
| 372 | MicroPython & Machine HAL | `test_python_labs.py` | `test_labs_15_to_17_spi_i2c_and_neo` | Runs MicroPython Labs 15-17 (SoftSPI, I2C RTC, and neo system module). |
| 373 | MicroPython & Machine HAL | `test_python_labs.py` | `test_student_guide_core_examples` | Verifies core MicroPython Student Guide interactive examples. |
| 374 | MicroPython & Machine HAL | `test_python_labs.py` | `test_boot_and_main_py_auto_exec` | Verifies boot.py and main.py auto-execution from SD card on PYTHON.PGZ startup. |
| 375 | MicroPython & Machine HAL | `test_python_machine_m0.py` | `test_machine_freq_and_unique_id` | Verifies machine.freq() and machine.unique_id() on AIM-65 NEO. |
| 376 | MicroPython & Machine HAL | `test_python_machine_m0.py` | `test_machine_mem_read_write_and_guard_rails` | Verifies machine.mem8/16/32 read/write and protected-region guardrails. |
| 377 | MicroPython & Machine HAL | `test_python_machine_m0.py` | `test_machine_irq_and_rtc` | Verifies machine.disable_irq/enable_irq and machine.RTC() via DS3231M. |
| 378 | MicroPython & Machine HAL | `test_python_machine_m0.py` | `test_time_via_t1_timebase` | Verifies time.ticks_ms/us/sleep driven by VIA Timer 1 hardware timebase. |
| 379 | MicroPython & Machine HAL | `test_python_machine_m1.py` | `test_pin_port_a_and_b_registers_and_alignment` | Verifies machine.Pin Port A/B DDR/DR register mapping and bit alignment. |
| 380 | MicroPython & Machine HAL | `test_python_machine_m1.py` | `test_pin_guard_rails_and_pa6_sd_detect` | Verifies reserved-pin guardrails and PA6 SD card-detect input reading. |
| 381 | MicroPython & Machine HAL | `test_python_machine_m1.py` | `test_machine_signal_inverted_and_non_inverted` | Verifies machine.Signal active-high and active-low inversion semantics. |
| 382 | MicroPython & Machine HAL | `test_python_machine_m2.py` | `test_pin_irq_validation_and_registers` | Verifies Pin.irq() trigger validation and VIA PCR/IER register programming. |
| 383 | MicroPython & Machine HAL | `test_python_machine_m2.py` | `test_pin_irq_hardware_delivery` | Verifies end-to-end hardware Pin IRQ callback delivery from VIA6522. |
| 384 | MicroPython & Machine HAL | `test_python_machine_m3.py` | `test_timer_validation_and_repr` | Verifies machine.Timer argument validation and string representation. |
| 385 | MicroPython & Machine HAL | `test_python_machine_m3.py` | `test_timer_one_shot` | Verifies machine.Timer ONE_SHOT callback fires once and disarms. |
| 386 | MicroPython & Machine HAL | `test_python_machine_m3.py` | `test_timer_periodic_and_deinit` | Verifies machine.Timer PERIODIC repeated callbacks and deinit() stop. |
| 387 | MicroPython & Machine HAL | `test_python_machine_m3.py` | `test_timer_freq_kwarg` | Verifies machine.Timer freq= keyword period calculation. |
| 388 | MicroPython & Machine HAL | `test_python_machine_m4.py` | `test_softspi_validation_and_repr` | Verifies machine.SoftSPI constructor validation and repr. |
| 389 | MicroPython & Machine HAL | `test_python_machine_m4.py` | `test_softspi_loopback_modes_and_bit_order` | Verifies SoftSPI loopback across SPI modes 0-3 and MSB/LSB bit order. |
| 390 | MicroPython & Machine HAL | `test_python_machine_m4.py` | `test_softspi_virtual_74hc595` | Simulates a 74HC595 shift register on VIA Port B via SoftSPI with QH' daisy-chain readback. |
| 391 | MicroPython & Machine HAL | `test_python_machine_m4.py` | `test_i2c_scan_rtc_and_virtual_device` | Verifies machine.I2C bus scan, DS3231M RTC read/write, and virtual I2C slave device. |
| 392 | MicroPython & Machine HAL | `test_python_machine_m6.py` | `test_neo_info_constants_and_sd_flags` | Verifies neo module info constants and SD status flags. |
| 393 | MicroPython & Machine HAL | `test_python_machine_m6.py` | `test_neo_cpld_shadow_and_freq_integration` | Verifies neo CPLD shadow register state and clock frequency integration. |
| 394 | MicroPython & Machine HAL | `test_python_machine_m6.py` | `test_neo_exit_returns_to_sddos` | Verifies neo.exit() exits PYTHON.PGZ cleanly back to SD-DOS. |
| 395 | MicroPython & Machine HAL | `test_python_machine_m6.py` | `test_neo_monitor_returns_to_monitor_prompt` | Verifies neo.monitor() returns cleanly to the AIM-65 NEO Monitor '<' prompt. |
| 396 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/int_big1.py]` | Upstream MicroPython regression on 65C816: Arbitrary-precision big integer arithmetic. |
| 397 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/int_big_lshift.py]` | Upstream MicroPython regression on 65C816: Big integer left-shift operations. |
| 398 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/int_big_rshift.py]` | Upstream MicroPython regression on 65C816: Big integer right-shift operations. |
| 399 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/generator1.py]` | Upstream MicroPython regression on 65C816: Generator yield and iteration. |
| 400 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/gen_yield_from.py]` | Upstream MicroPython regression on 65C816: Generator delegation via yield from. |
| 401 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/try1.py]` | Upstream MicroPython regression on 65C816: Basic try/except exception handling. |
| 402 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/try_else_finally.py]` | Upstream MicroPython regression on 65C816: try/except/else/finally control flow. |
| 403 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/try_finally1.py]` | Upstream MicroPython regression on 65C816: try/finally cleanup execution. |
| 404 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/set_basic.py]` | Upstream MicroPython regression on 65C816: Set creation, membership, and mutation. |
| 405 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/set_binop.py]` | Upstream MicroPython regression on 65C816: Set binary operators (union, intersection, diff). |
| 406 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/fun_kwargs.py]` | Upstream MicroPython regression on 65C816: Function keyword arguments (**kwargs). |
| 407 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/fun_varargs.py]` | Upstream MicroPython regression on 65C816: Function variable positional arguments (*args). |
| 408 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/class_inherit1.py]` | Upstream MicroPython regression on 65C816: Class inheritance and method lookup. |
| 409 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/class_super.py]` | Upstream MicroPython regression on 65C816: super() cooperative method resolution. |
| 410 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/list_slice.py]` | Upstream MicroPython regression on 65C816: List slicing with start/stop/step. |
| 411 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/dict_views.py]` | Upstream MicroPython regression on 65C816: Dictionary keys/values/items view objects. |
| 412 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/comprehension1.py]` | Upstream MicroPython regression on 65C816: List, dict, and set comprehensions. |
| 413 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/string_format.py]` | Upstream MicroPython regression on 65C816: str.format() and % string formatting. |
| 414 | MicroPython & Machine HAL | `test_python_upstream_subset.py` | `test_curated_upstream_micropython[basics/bytearray1.py]` | Upstream MicroPython regression on 65C816: Mutable bytearray indexing and slicing. |
| 415 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/bool1.py]` | MicroPython VM suite on 65C816: Boolean logic and truthiness. |
| 416 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/int_constfolding.py]` | MicroPython VM suite on 65C816: Compiler integer constant folding. |
| 417 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/int_divzero.py]` | MicroPython VM suite on 65C816: ZeroDivisionError on integer division by zero. |
| 418 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/int_small.py]` | MicroPython VM suite on 65C816: Small-int arithmetic and overflow promotion. |
| 419 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/int_big1.py]` | MicroPython VM suite on 65C816: Big-int arithmetic in VM suite. |
| 420 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/string1.py]` | MicroPython VM suite on 65C816: String indexing, slicing, and methods. |
| 421 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/string_format.py]` | MicroPython VM suite on 65C816: String formatting in VM suite. |
| 422 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/bytes.py]` | MicroPython VM suite on 65C816: Immutable bytes operations. |
| 423 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/list1.py]` | MicroPython VM suite on 65C816: List creation, append, pop, and indexing. |
| 424 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/list_slice.py]` | MicroPython VM suite on 65C816: List slicing in VM suite. |
| 425 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/tuple1.py]` | MicroPython VM suite on 65C816: Tuple packing, unpacking, and indexing. |
| 426 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/dict1.py]` | MicroPython VM suite on 65C816: Dictionary CRUD and iteration. |
| 427 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/dict_views.py]` | MicroPython VM suite on 65C816: Dictionary view objects in VM suite. |
| 428 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/set_basic.py]` | MicroPython VM suite on 65C816: Set basics in VM suite. |
| 429 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/for1.py]` | MicroPython VM suite on 65C816: for-loop iteration semantics. |
| 430 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/for_range.py]` | MicroPython VM suite on 65C816: range() iteration and step bounds. |
| 431 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/while1.py]` | MicroPython VM suite on 65C816: while-loop with break/continue/else. |
| 432 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/fun_call.py]` | MicroPython VM suite on 65C816: Function calls and return values. |
| 433 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/fun_defargs.py]` | MicroPython VM suite on 65C816: Default function parameter values. |
| 434 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/fun_kwvarargs.py]` | MicroPython VM suite on 65C816: Combined *args and **kwargs calls. |
| 435 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/closure1.py]` | MicroPython VM suite on 65C816: Lexical closures and nonlocal variables. |
| 436 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/gen_yield_from.py]` | MicroPython VM suite on 65C816: Generator yield from in VM suite. |
| 437 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/try1.py]` | MicroPython VM suite on 65C816: Exception try/except in VM suite. |
| 438 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/try_finally1.py]` | MicroPython VM suite on 65C816: Exception try/finally in VM suite. |
| 439 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/try_reraise.py]` | MicroPython VM suite on 65C816: Bare raise exception re-propagation. |
| 440 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/class1.py]` | MicroPython VM suite on 65C816: Class instantiation, __init__, and attributes. |
| 441 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/class_inherit1.py]` | MicroPython VM suite on 65C816: Class inheritance in VM suite. |
| 442 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[basics/gc1.py]` | MicroPython VM suite on 65C816: Garbage collector collection and memory stats. |
| 443 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[float/float1.py]` | MicroPython VM suite on 65C816: Single-precision float arithmetic via Math ROM. |
| 444 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[float/float2int_fp30.py]` | MicroPython VM suite on 65C816: 30-bit float-to-int conversions via Math ROM. |
| 445 | MicroPython & Machine HAL | `test_python_vm.py` | `test_micropython_suite[float/math_fun.py]` | MicroPython VM suite on 65C816: math module transcendentals via Bank $25 Math ROM. |
| 446 | MicroPython & Machine HAL | `test_python_vm.py` | `test_aim65_neo_port_features` | Verifies AIM-65 NEO port-specific MicroPython features (float round/int, gc, os). |
