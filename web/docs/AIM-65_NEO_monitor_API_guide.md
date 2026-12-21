# AIM-65 NEO Monitor — Developer & API Guide

## 1. Architecture & Reset Execution Model

The **AIM-65 NEO Monitor** (Rev B) is stored in Flash Bank `$20` (`$20:E000–$20:FFFF`) and copied into Bank `$00` shadow SRAM (`$00:E000–$00:FFFF`) on reset by `RESET_BOOT` (`monitor_vectors.s`):

1. At power-on/reset, `CONFIG_REG_1` (`$00:A000`) has `RAM_EN_E000 = 0`, so reads from `$00:E000–$00:FFFF` fetch from Flash `$20:E000–$20:FFFF` while writes pass through to Bank `$00` SRAM.
2. `RESET_BOOT` switches to **65C816 Native Mode (`E=0`)**, copies all 8,192 bytes (`$E000–$FFFF`) via `MVN #0x00, #0x00`, sets `CONFIG_REG_1 = $03` (`RAM_EN_E000 | MON_WP`, enabling SRAM reads and write-protecting the shadow copy), and jumps to `RSET`.
3. The Monitor executes in **Native 8-bit mode (`E=0, M=1, X=1, DBR=$00, DPR=$0000`)**, with its hardware stack in Page 1 (`$00:01FF`).
4. Because the Monitor runs from Bank `$00` SRAM, routines such as `CALYPSI_FLASH_BURN` can safely erase and program the SST39VF040 Flash (`$200000–$27FFFF`) with interrupts masked (`SEI`) without fetching instructions from Flash.

---

## 2. Calypsi C / 65C816 Far API Jump Table (`$00FF00`)

The Monitor exports a permanent **24-vector `JMP long` jump table** (`calypsi_api_table` in `monitor_vectors.s`) for Calypsi C (`libaim65neo.a`), `FOR-NEO` Fortran, `Go VM`, and `Python3`, and native 65C816 assembly applications.

### Calling Contract (All `$00FFxx` Vectors)

* **Entry Mode:** 65C816 Native Mode (`E = 0`), 16-bit Accumulator and Index registers (`M = 0, X = 0`).
* **Preserved State:** `DPR` (`PHD`/`PLD`) and `DBR` (`PHB`/`PLB`) are preserved; `X` and `Y` are preserved by RTC/Flash routines (callers should assume `A` holds the return value).
* **Return Mode:** Guaranteed `REP #$30` (`M = 0, X = 0`), exited via `RTL`.
* **Return Status:** Carry Clear (`C = 0`) + `A = $0000` (or zero-extended 8-bit value) on success; Carry Set (`C = 1`) + `A = $FFFF` on error/EOF (except `CALYPSI_UART_POLL`, where `C = 1` indicates a character is ready).

### Complete Vector Table

| # | Vector | Symbol | Inputs | Outputs | Description |
|---:|---|---|---|---|---|
| 0 | `$00FF00` | `CALYPSI_WARM_START` | *(none)* | *(does not return)* | Resets `DBR=$00`, `DPR=$0000`, `E=0, M=1, X=1`, enables IRQs, and jumps to Monitor `<` prompt (`START`). |
| 1 | `$00FF04` | `CALYPSI_SYS_INFO` | *(none)* | `A = $0020` (32 RAM banks = 2 MB), `X = $0B01` (ROM rev), `C = 0` | Queries hardware SRAM bank count and Monitor ROM revision. |
| 2 | `$00FF08` | `CALYPSI_UART_PUTC` | `A` (low 8 bits) = char | `A = char & $00FF`, `C = 0` | Blocking transmit of 1 byte to UART Channel A (`OUTPUT`, strips bit 7). |
| 3 | `$00FF0C` | `CALYPSI_UART_GETC` | *(none)* | `A = byte & $00FF`, `C = 0` | Blocking receive of 1 raw byte from UART Channel A (`GETTTY`, no echo, no `ESC` abort). |
| 4 | `$00FF10` | `CALYPSI_UART_POLL` | *(none)* | `C = 0, A = $0000` (empty) or `C = 1, A = char & $00FF` (ready) | Non-blocking poll of UART Channel A (`GETKY`). |
| 5 | `$00FF14` | `CALYPSI_RTC_GET` | *(none)* | `C = 0, A = $0000`; 7 BCD bytes at `$00:A484–$00:A48A` | Reads DS3231M registers `0..6` (`SEC, MIN, HOUR, DAY, DATE, MONTH, YEAR`) into `RTC_SEC_RAM..RTC_YR_RAM`. |
| 6 | `$00FF18` | `CALYPSI_RTC_SET` | 7 BCD bytes at `$00:A484–$00:A48A` | `C = 0, A = $0000` | Writes `RTC_SEC_RAM..RTC_YR_RAM` to DS3231M registers `0..6`. |
| 7 | `$00FF1C` | `CALYPSI_SD_OPEN_IN` | `SD_ACTIVE_FD`, path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Opens FAT16 input stream (`SD_API_OPEN_IN`). |
| 8 | `$00FF20` | `CALYPSI_SD_OPEN_OUT` | `SD_ACTIVE_FD`, path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Creates/truncates FAT16 output stream (`SD_API_OPEN_OUT`). |
| 9 | `$00FF24` | `CALYPSI_SD_READ_BYTE` | `SD_ACTIVE_FD` | `C = 0, A = byte ($0000..$00FF)` or `C = 1, A = $FFFF` (EOF) | Binary-safe 1-byte read (`SD_API_READ_BYTE`). |
| 10 | `$00FF28` | `CALYPSI_SD_WRITE_BYTE` | `SD_ACTIVE_FD`, `A` (low 8 bits) = byte | `C = 0, A = byte & $00FF` | Buffered 1-byte write (`SD_PUTC_ENTRY`). |
| 11 | `$00FF2C` | `CALYPSI_SD_CLOSE_IN` | `SD_ACTIVE_FD` | `C = 0, A = $0000` | Closes SD input stream (`SD_CLOSE_IN_ENTRY`). |
| 12 | `$00FF30` | `CALYPSI_SD_CLOSE_OUT` | `SD_ACTIVE_FD` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Flushes final sector & commits FAT16 directory entry (`SD_CLOSE_OUT_ENTRY`). |
| 13 | `$00FF34` | `CALYPSI_SD_UNLINK` | Path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Deletes regular file (`SD_API_UNLINK`). |
| 14 | `$00FF38` | `CALYPSI_SD_RENAME` | `old\0new\0` in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Renames/moves regular file (`SD_API_RENAME`). |
| 15 | `$00FF3C` | `CALYPSI_SD_FREE` | *(none)* | `C = 0, A = total data clusters` or `C = 1, A = $FFFF` | Queries FAT16 total data cluster count (`SD_API_FREE`). |
| 16 | `$00FF40` | `CALYPSI_SD_MKDIR` | Path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Creates subdirectory (`SD_API_MKDIR`). |
| 17 | `$00FF44` | `CALYPSI_SD_RMDIR` | Path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Removes empty subdirectory (`SD_API_RMDIR`). |
| 18 | `$00FF48` | `CALYPSI_SD_CHDIR` | Path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Changes CWD (`SD_API_CHDIR`). |
| 19 | `$00FF4C` | `CALYPSI_SD_GETCWD` | *(none)* | `C = 0, A = $0000` (path in `SD_CMD_BUF`) or `C = 1, A = $FFFF` | Writes absolute CWD string into `SD_CMD_BUF` (`SD_API_GETCWD`). |
| 20 | `$00FFD4` | `CALYPSI_SD_OPENDIR` | Path in `SD_CMD_BUF` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Opens directory for iteration (`SD_API_OPENDIR`). |
| 21 | `$00FFD8` | `CALYPSI_SD_READDIR` | *(none)* | `C = 0, A = $0000` (18B record in `SD_CMD_BUF[0..17]`) or `C = 1` | Reads next directory entry (`SD_API_READDIR`). |
| 22 | `$00FFDC` | `CALYPSI_SD_SEEK` | `SD_CMD_BUF[0..3]` = offset, `[4]` = whence | `C = 0, A = $0000` (new pos in `[0..3]`) or `C = 1, A = $FFFF` | Seeks open input file (`SD_API_SEEK`). |
| 23 | `$00FFE0` | `CALYPSI_FLASH_BURN` | `SD_CMD_BUF[0..11]` (see below) | `C = 0, A = $0000` | Erases touched 4 KB Flash sectors & byte-programs SST39VF040 Flash. |
| 24 | `$00FF7C` | `CALYPSI_SD_OPEN_APPEND` | Path in `SD_CMD_BUF`, `SD_ACTIVE_FD` | `C = 0, A = $0000` or `C = 1, A = $FFFF` | Opens existing regular file at EOF for append, or creates if missing (`SD_API_APPEND_OUT`; 32-bit `SD_OUT_LEN`). |

### `CALYPSI_FLASH_BURN` (`$00FFE0`) Parameter Layout

Runs from Bank `$00` shadow SRAM with IRQs masked (`SEI`), unlocks `CONFIG_REG_2` bit 0 (`$00A040`), erases every 4 KB sector touched by `[dst .. dst + len - 1]` (command `30H` + `DQ6` toggle poll), programs all non-`$FF` bytes (command `A0H` + `DQ6` poll), and relocks Flash write enable:

| `SD_CMD_BUF` Offset | Size | Field |
|---|---|---|
| `+0 .. +3` | 4 B | 24-bit little-endian source SRAM address (`+3` ignored) |
| `+4 .. +7` | 4 B | 24-bit little-endian destination Flash address (`$20:0000–$27:FFFF`) |
| `+8 .. +11` | 4 B | 24-bit little-endian byte length (`0` = no-op) |

---

## 3. Bank `$00` Classic Monitor Subroutines (`JSR`)

Programs running in Bank `$00` (Native 8-bit `E=0, M=1, X=1` or Emulation `E=1`, `DBR=$00`, `DPR=$0000`) can call Monitor routines directly via 16-bit `JSR` (or inspect exact linked addresses in `build/rom/aim65_neo.txt` / `build/calypsi/rom_syms.inc`):

### Character & Device I/O

| Routine | Inputs | Outputs | Preserves | Description |
|---|---|---|---|---|
| `OUTPUT` / `OUTTTY` | `A` = char (`$00–$7F`) | *(none)* | `A`, `X`, `Y` | Blocking transmit of `A & $7F` to UART Channel A. |
| `GETTTY` | *(none)* | `A` = raw byte | `X`, `Y` | Blocking receive of 1 raw byte from UART Channel A (no echo). |
| `GETKY` | *(none)* | `A = 0` (`Z=1`) or `A = char` (`Z=0`) | `X`, `Y` | Non-blocking UART Channel A poll. |
| `READ` | *(none)* | `A` = uppercase 7-bit char | `X`, `Y` | Blocking UART read; strips bit 7, uppercases `'a'..'z'`, aborts to `COMIN` on `ESC` (`$1B`). |
| `REDOUT` | *(none)* | `A` = uppercase 7-bit char | `X`, `Y` | `READ` + echoes char (except `CR`). |
| `READ_RUB` | `Y` = line cursor | `A` = char, `Y` updated | `X` | `READ` with `BS` (`$08`) / `DEL` (`$7F`) rubout handling. |
| `RCHEK` / `RCHTTY` | *(none)* | `C = 1` if `ESC`/`Ctrl-C`, else `C = 0` | `X`, `Y` | Non-blocking break-key check. |
| `OUTALL` | `A` = char, `OUTFLG` | *(none)* | *(clobbers `A`)* | Routes char to active output device (`'T'` = SD-Card raw byte, `'U'` = `UOUT`, `'X'` = null, default = `OUTPUT`). |
| `INALL` | `INFLG` | `A` = char | `X`, `Y` | Reads char from active input device (`'T'` = SD-Card, `'M'` = memory, `'U'` = `UIN`, default = terminal). |
| `WHEREI` / `WHEREO` | *(prompts `IN=` / `OUT=`)* | Updates `INFLG` / `OUTFLG` | — | Interactive device selection; opens SD stream if `'T'`, calls `UIN`/`UOUT` if `'U'`. |
| `LL` | *(none)* | `INFLG = OUTFLG = $0D` | `X`, `Y` | Resets both input and output devices to default terminal. |
| `CRLF` | *(none)* | Sends `CR` + `LF` via `OUTALL` | `X`, `Y` | Outputs newline to active output device. |

### Formatting, Hex Parsing & 24-Bit Memory Access

| Routine | Inputs | Outputs | Description |
|---|---|---|---|
| `NUMA` | `A` = byte | Prints 2 ASCII hex digits via `OUTALL` | Formats 8-bit value in hex. |
| `WRAX` | `A` = hi, `X` = lo | Prints 4 ASCII hex digits via `OUTALL` | Formats 16-bit value in hex. |
| `RD2` | *(reads 2 chars)* | `C=0, A=byte` or `C=1` (`CR`/`Space`/`.`/invalid) | Reads and packs 2 hex digits. |
| `ADDIN` / `ADDNE` | *(prompts `=` on `ADDIN`)* | `C=0`: 24-bit `ADDR_BANK:ADDR`; `C=1`: error (`@`) | Reads 16-bit (`AAAA`) or 24-bit (`BB:AAAA`, `BKBB:AAAA`, 5–6 hex) address. |
| `LDAY` | `A` = `MONRAM` ptr offset, `Y` = index | `A` = byte read (`Z`, `N` set) | Indirect load; uses 24-bit `[MON_PTR],Y` when `A == .byte0 ADDR`. |
| `SADDR` | `A` = byte, `Y` = index, `ADDR_BANK:ADDR` | `Z=1` verified OK, `Z=0` write failed | 24-bit store-and-verify via `[MON_PTR],Y`. |
| `PHXY` / `PLXY` | `X`, `Y` | Saves/restores `X`, `Y` in `SAVX_M`/`SAVY_M` | Preserves `A` (non-reentrant single slot). |

### Bank `$20` Far Entry Trampolines (`JSL` -> `RTL`)

For firmware in Bank `$20` (such as SD-DOS and the full-screen Editor), the Monitor provides `DBR`- and `M`/`X`-preserving far trampolines:
`OUTPUT_ENTRY`, `OUTALL_ENTRY`, `INALL_ENTRY`, `GETTTY_ENTRY`, `READ_ENTRY`, `FROM_ENTRY`, `TO_ENTRY`, `ADDRS1_ENTRY`, `LL_ENTRY`, `WHEREI_ENTRY`, `WHEREO_ENTRY`, `IO_RESET_ENTRY`.

---

## 4. Interrupt Vectors & User Hooks

### Hardware CPU Vectors (`$00FFE4–$00FFFF`)

| Address | Mode | Vector | Handler |
|---|---|---|---|
| `$FFE4 / $FFE6 / $FFE8` | Native (`E=0`) | `COP` / `BRK` / `ABORT` | `NAT_BRK_BOOT` -> saves full 16-bit `C`, `X`, `Y`, `DBR`, enters `IRQ_BRK` |
| `$FFEA` | Native (`E=0`) | `NMI` | `NAT_NMI_BOOT` -> `NMIV1` -> `JMP (NMIV2)` (default `NMIV3` single-step) |
| `$FFEE` | Native (`E=0`) | `IRQ` | `NAT_IRQ_BOOT` -> `IRQV1` -> `JMP (IRQV2)` (default `IRQV3`) |
| `$FFFA` | Emulation (`E=1`) | `NMI` | `EMU_NMI_BOOT` -> converts 3-byte frame to 4-byte Native frame -> `NMIV1` |
| `$FFFC` | Reset | `RESET` | `RESET_BOOT` -> shadows `$20:E000` to `$00:E000` -> `RSET` |
| `$FFFE` | Emulation (`E=1`) | `IRQ` / `BRK` | `EMU_IRQ_BOOT` -> hardware IRQ goes to `IRQV3`; `BRK` dispatches to `IRQV2` (if `< $E000`) or `IRQ_BRK` |

### RAM Hook Vectors (`Bank $00`)

| Symbol | Address | Default | Purpose |
|---|---|---|---|
| `IRQV4` | `$00:A400` | *(legacy)* | Legacy 16-bit user IRQ vector (retired in native mode; use `IRQV4_FAR`). |
| `IRQV4_FAR` | `$00:A4EA` | `IRQV4_FAR_DEFAULT` (`RTL`) | 24-bit `[lo, hi, bank]` native-mode user IRQ chain target; `IRQV3` saves/restores registers and executes `RTI` (handlers tail-chain via `JML`). |
| `NMIV2` | `$00:A402` | `NMIV3` | Interceptable NMI RAM vector (also used as cold vs. warm reset signature). |
| `IRQV2` | `$00:A404` | `IRQV3` | Interceptable IRQ/BRK RAM vector. |
| `UIN` | `$00:A888` | *(user)* | User input driver hook when `INFLG == 'U'` (`C=0` init, `C=1` read char). |
| `UOUT` | `$00:A88A` | *(user)* | User output driver hook when `OUTFLG == 'U'` (`C=0` init, `C=1` char pushed on stack — handler must `PLA`). |
| `KEYF3` | `$00:A892` | `KEYF3RTS` (`$A894`) | Monitor command **`9`** user function hook (defaults to safe `RTS`). |

---

## 5. Hardware I/O & Monitor RAM Map (`Bank $00` Only)

> **Important:** Hardware I/O (`$00:A000–$00:AFFF`) is **not** mirrored into Banks `$01–$27`. Code running with `DBR != $00` must use 24-bit long addressing (`long:0x00Axxx`) or set `DBR = $00`.

### Hardware Registers (`$00:A000–$00:A90F`)

| Address | Symbol | Description |
|---|---|---|
| `$00:A000` | `CONFIG_REG_1` | Write-only CPLD Config 1 (shadow: `CFG1_SHADOW` at `$A483`): Bit 0 = `RAM_EN_E000`, Bit 1 = `MON_WP` |
| `$00:A040` | `CONFIG_REG_2` | Write-only CPLD Config 2 (shadow: `CPLD_SHADOW` at `$A482`): Bit 0 = `FLASH_WR_EN`, Bit 1 = `STEP_NMI_EN`, Bit 2 = `BRK_TRAP_EN`, Bit 3 = `SLOW_MODE_EN` |
| `$00:A080` | `KBD_READ` | Keyboard scancode read (`$FF` if empty) |
| `$00:A0E0–$A0E4` | `SD_DATA`..`SD_STREAM` | CPLD SD-Card SPI controller (Data, Stat/Ctl, ClkDiv, FIFO Cnt, Auto-`$FF` Stream) |
| `$00:A800–$A80F` | `DRB`..`DRA` | W65C22 VIA (`DRA` Bit 6 = SD Card Detect, `CA1` = hot-swap IRQ) |
| `$00:A840–$A87F` | `TEENSY` | Teensy 4.1 hardware FPU / co-processor window (simulated with FPU & busy-cycle support) |
| `$00:A900–$A907` | `UART_A` | XR16M752 DUART Channel A (Console) |
| `$00:A908–$A90F` | `UART_B` | XR16M752 DUART Channel B (Auxiliary / I2C) |

### Key Monitor System RAM (`$00:A400–$00:A4E9`)

* **Mode Flags (`$A40E–$A413`):** `REGF`, `DISFLG`, `BKFLG`, `PRIFLG`, `INFLG`, `OUTFLG`
* **Address & Count (`$A419–$A41F`):** `COUNT`, `S1` (2B), `ADDR` (2B), `CKSUM` (2B)
* **Saved 65C816 Context:** `SAVPS` (`$A420`), `SAVA`/`X`/`Y`/`S` (`$A421–$A424`), `SAVPC` (`$A425–$A426`), `SAVPBR` (`$A4C5`), `ADDR_BANK` (`$A4C6`), `SAVE_EMU` (`$A4C8`), `SAVDBR` (`$A4C9`), `SAVSH` (`$A4CA`), `SAVDPR` (`$A4CB–$A4CC`), `SAVAH`/`XH`/`YH` (`$A4D6–$A4D8`)
* **RTC Buffer (`$A484–$A48A`):** `RTC_SEC_RAM`..`RTC_YR_RAM` (7 BCD bytes used by `CALYPSI_RTC_GET` / `CALYPSI_RTC_SET`)

---

## 6. Usage Examples

### Calypsi 65C816 Assembly (`as65816`, Native 16-Bit Mode)

```asm
; Print "HI\r\n" using the fixed $00FF08 CALYPSI_UART_PUTC vector
              rep     #0x30             ; 16-bit A, X, Y (required by $00FFxx API)
              lda     ##'H'
              jsl     long:0x00FF08     ; CALYPSI_UART_PUTC
              lda     ##'I'
              jsl     long:0x00FF08
              lda     ##0x0D
              jsl     long:0x00FF08
              lda     ##0x0A
              jsl     long:0x00FF08
              rtl
```

### Legacy 2-Pass Assembler (Bank `$00`, Native 8-Bit Mode)

```asm
; Pure 6502-syntax example in Bank $00 using Monitor OUTPUT ($xxxx from aim65_neo.txt)
        *= $0400

START   LDA #'H'
        JSR $E97A       ; Replace with linked OUTPUT address from aim65_neo.txt
        LDA #'I'
        JSR $E97A
        RTS             ; Return in Monitor's Native 8-bit mode (E=0, M=1, X=1)
```
