# AIM-65 NEO SD-DOS — User & Developer API Guide

## 1. Overview & Architecture

**SD-DOS** (Rev A) is the native FAT16 filesystem, interactive command shell, `.PGZ` program loader, and non-interactive system I/O API built into Flash Bank `$20` of the **AIM-65 NEO** 65C816 platform.

### Key Capabilities

* **Standard FAT16 Compatibility:** Reads and writes standard MBR-partitioned (`0x04`, `0x06`, `0x0E`) and Superfloppy (VBR at LBA 0) FAT16 volumes up to **4 GiB** (`64 KiB` clusters) on SDSC, SDHC, and SDXC cards—directly mountable on macOS, Linux, and Windows.
* **Hot-Swap Detection & Auto-Mount:** Tracks card presence via VIA Port A Bit 6 (`PA6` Schmitt-inverted Card Detect). Removing or swapping an SD card automatically invalidates cached FAT/directory state and re-initializes SPI + mounts the volume on the next access.
* **Hierarchical Directories & Wildcards:** Full subdirectory support (`/`, `.`, `..`, multi-segment relative and absolute paths, `/` or `\` separators) with `?` and `*` wildcard matching and interactive `TAB` path completion.
* **24-Bit `.PGZ` Executable Loader:** Streams multi-segment 65C816 native `.PGZ` (`'Z'` 24-bit and `'z'` 32-bit header) binaries into user SRAM (`$00:0200–$00:9FFF` and `$01:0000–$1E:FFFF`) via hardware-protected `MVN` block transfers, with automatic `/BIN` command lookup.
* **Dual-Slot Non-Interactive API:** Provides silent, binary-safe `JSL` entry points supporting **two simultaneous open input streams** and **two simultaneous open output streams** for Calypsi C (`stdio` / POSIX-like calls), `FOR-NEO` Fortran 77, and 65C816 assembly programs.
* **Dual-Boot & FUZIX 0.5 Coexistence:** Bank `$20` firmware (`FUZIX_AUTO_BOOT_ENTRY`) checks Flash Bank `$27` (`"FZ81"` magic + CRC16-CCITT) and the SD card MBR at reset, booting FUZIX automatically on FUZIX-only or FUZIX-active (`$80`) dual-partition cards (hold `ESC` for Monitor). FAT16 formatters (`SD> INIT` and Monitor `8`) preserve MBR Partitions 2–4 and cap Partition 1 below Partition 2, while `SD> FUZIX [1-4]` launches FUZIX on demand.

### Memory & Hardware Resources

| Resource | Address / Bank | Description |
|---|---|---|
| **SD-DOS ROM** | `$20:0000 – $20:4FFF` | Flash Bank `$20` (`aim65_neo.raw`): FAT16 engine, shell, `.PGZ` loader, and API |
| **SD-DOS Private BSS** | `$1F:0000 – $1F:FFFF` | Protected SRAM Bank `$1F`: sector buffers, FAT window, directory cache, dual-slot state, `SD_CMD_BUF` |
| **CPLD SPI Engine** | `SD_STAT_CTL`, `SD_DATA`, `SD_STREAM`, `SD_CLK_DIV` | Hardware 8-byte TX/RX FIFO SPI controller (`~200 kHz` init, `2.0 MHz` run @ 4 MHz SysClk) with auto-`$FF` read streaming |
| **Card Detect** | VIA `DRA` (`$00:A80F`) Bit 6 | Schmitt-inverted SD Card Detect (`1` = card present, `0` = absent), tracked via IRQ in `SD_CARD_PRESENT` |
| **User `.PGZ` SRAM** | `$00:0200 – $00:9FFF`, `$01:0000 – $1E:FFFF` | Legal load/execution memory (~1.96 MB across Bank `$00` low RAM and 30 full 64 KB SRAM banks) |

## 2. Monitor-Level SD Commands

From the AIM-65 NEO Monitor prompt (`<`), several single-keystroke commands interact directly with SD-DOS before or without entering the `SD>` shell:

| Monitor Key | Entry Point | Prompt / Flow | Description |
|---|---|---|---|
| **`>`** | `SD_CMD_ENTRY` | `SD> ` | Enters the interactive **SD-DOS Command Shell** (stays in `SD>` loop until `ESC` is pressed). |
| **`7`** | `VIEW_DIR_ENTRY` | *(immediate)* | Lists the current working directory on the SD card (`FILENAME EXT     SIZE   SECT`). |
| **`L`** | `LOAD_ENTRY` | `LOAD FILE: <path>` -> `FROM=<24-bit addr>` | Loads a raw binary file (including `> 64 KB` multi-bank files up to 1,920 KB) from any FAT16 path into 24-bit SRAM. Enforces `PGZ_VALIDATE_RANGE` protection (`$00:0200–$00:9FFF` in Bank `$00`, `$01:0000–$1E:FFFF` in extended SRAM; rejects Bank `$00 < $0200` / `>= $A000` and Bank `>= $1F` with `PROT ERR`). |
| **`D`** | `DUMP_ENTRY` | `FROM=<addr> TO=<addr>` -> `F=<path>` | Dumps an inclusive 24-bit memory range (`[FROM..TO]`, `> 64 KB` multi-bank capable up to 1,920 KB) to a new binary file on the SD card. Enforces `$00:0200–$00:9FFF` and `$01:0000–$1E:FFFF` bounds (`PROT ERR` outside), and fails with `EXISTS` if the file already exists. |
| **`8`** | `INIT_DISK_ENTRY` | `ERASE ALL? ` (`Y` to confirm) | Formats Partition 1 with a standard MBR (LBA 0) + FAT16B volume at LBA 2048 (`AIM-65 NEO` volume label, auto-sized up to 4 GiB). On dual-partition cards, preserves Partition 1's active flag (`$00`/`$80`) and MBR Partitions 2–4 (such as FUZIX `$7F`/`$7E`), capping Partition 1 strictly below Partition 2. |

### Monitor Character Stream Redirection (Paper-Tape / BASIC / Assembler I/O)

The Monitor's input/output redirection hooks (`INFLG` / `OUTFLG`) use SD-DOS's buffered stream entry points so classic ROM languages (BASIC, 2-Pass Assembler, Forth, PL/65, Pascal) can save and load source/object text directly to/from FAT16 files:

* **Output Stream (`SD_OPEN_OUT_ENTRY` / `SD_PUTC_ENTRY` / `SD_CLOSE_OUT_ENTRY`):** Prompts `F=<path>`, overwrites any existing regular file (freeing its old cluster chain), buffers 512-byte sectors, and commits the directory entry on close.
* **Input Stream (`SD_OPEN_IN_ENTRY` / `SD_REOPEN_IN_ENTRY` / `SD_GETC_ENTRY` / `SD_CLOSE_IN_ENTRY`):** Prompts `LOAD FILE: <path>` and streams bytes via `SD_GETC_ENTRY`, returning `$1A` (ASCII `SUB` / `EOF`) at end-of-file. `SD_REOPEN_IN_ENTRY` rewinds the same file automatically for Pass 2 of the AIM-65 2-Pass Assembler.

## 3. Interactive `SD>` Command Shell

Press **`>`** at the Monitor `<` prompt to enter the interactive shell:

```text
<>>
 SD>
```

### Line Editing & Keyboard Controls

* **Command buffer:** Up to **79 characters** per line (`SD_CMD_BUF`).
* **`BS` (`$08`) / `DEL` (`$7F`):** Erases the character to the left of the cursor on screen and in the buffer.
* **`ESC` (`$1B`):** Cancels the current input line and exits `SD>` cleanly back to the Monitor `<` prompt (also aborts `F=` and `LOAD FILE:` prompts).
* **Case insensitivity:** Command verbs and FAT16 8.3 paths are matched case-insensitively (`ls`, `LS`, `Dir`, `cd /fortran` all work identically).

### Interactive `TAB` Path Completion

Pressing **`TAB` (`$09`)** while typing any command argument (anything after whitespace following the command verb; `TAB` is ignored while typing the verb itself) invokes `SDC_TAB_COMPLETE`:

1. **Directory Resolution:** Splits your partial argument at the last `/` or `\`, temporarily resolves the parent directory (`CWD`, `/`, or nested path like `examples/sub/`), and scans its FAT16 entries case-insensitively (hiding `.` and `..` unless you explicitly typed `.`).
2. **Longest Common Prefix (LCP) Expansion:** Preserves whatever characters you already typed and appends any uniquely shared uppercase characters from matching entries:
   * **Unique file match:** Completes the full `NAME.EXT` and appends a trailing space (`' '`) so you can immediately type the next argument (e.g., `cp big<TAB>` -> `cp BIGFAC.FOR `).
   * **Unique directory match:** Completes `DIRNAME/` (with a trailing slash and **no** space) so pressing `TAB` again immediately explores inside that directory (e.g., `ls e<TAB>` -> `ls eXAMPLES/`).
3. **Ambiguous Match Listing & Prompt Redraw:** When two or more entries match and share no further common prefix (including right after a trailing `/`), `TAB` prints all matching candidates on the next line (appending `/` to subdirectories) and automatically redraws `SD> ` followed by your exact in-progress command buffer:

```text
<>>
 SD> ls eXAMPLES/
  BIGFAC.FOR  GAUSS.FOR  NUMINT.FOR  STATS.FOR  TEMPTB.FOR  TRIG.FOR
 SD> ls eXAMPLES/
```

### Path Syntax & Wildcard Rules

* **Separators:** Both forward slash (`/`) and backslash (`\`) are accepted anywhere in a path; repeated slashes (`//`) collapse cleanly.
* **Absolute & Relative Paths:** Leading `/` starts at the FAT16 root directory (Cluster `0`); otherwise resolution starts at the Current Working Directory (`FAT_CUR_DIR_CLUS`).
* **Dot Segments:** `.` refers to the current directory; `..` ascends to the parent directory (`..` at `/` stays at `/`).
* **8.3 Normalization:** Filenames normalize to uppercase 8-character base + 3-character extension (`FAT_NORM_83`). Extra characters before `.` are truncated at 8 characters; extra extension characters truncate at 3.
* **Wildcards (`*` and `?`):** Supported in leaf filenames for `LS` / `DIR` and `RM` / `DEL`:
  * `?` matches any single character position.
  * `*` fills the remaining base name (and extension if before `.`) or remaining extension (if after `.`) with `?` wildcards (e.g., `*.FOR`, `TEST*.*`, `FILE?.TXT`).
  * Wildcards are rejected in intermediate directory segments (e.g., `*/FILE.TXT` -> `?`).

## 4. Complete `SD>` Command Reference

### Directory & Navigation Commands

| Command | Syntax | Description |
|---|---|---|
| **`LS`** / **`DIR`** | `LS [path \| pattern]` | Lists directories first (`<DIR>`), then files, showing `FILENAME EXT`, human-readable `SIZE` (`0..1023 B` in bytes, `1.00 K..9.99 K`, `10.0 K..99.9 K`, `>=100 K`), and starting cluster (`SECT`), followed by `*`. Accepts an optional directory path, single filename, or wildcard (`LS /EXAMPLES/*.FOR`). |
| **`CD`** | `CD <path>` | Changes the Current Working Directory (`CD /`, `CD ..`, `CD /FORTRAN`, `CD SUB1/SUB2`). |
| **`PWD`** | `PWD` | Prints the full path of the Current Working Directory (`/` at root, or `/DIR1/DIR2` reconstructed by walking `..` links up to root). |
| **`MKDIR`** | `MKDIR <path>` | Allocates and zeroes a new subdirectory cluster, initializes `.` and `..` entries, and creates the directory entry in the parent folder. |
| **`RMDIR`** | `RMDIR <path>` | Removes an **empty** subdirectory (containing only `.` and `..`) and frees its cluster chain. Prints `NOT EMPTY` if files/subdirs remain. |

Example `LS` output (using `TAB` completion on `b<TAB>` -> `bIN/`):

```text
<>>
 SD> ls bIN/
FILENAME EXT     SIZE   SECT
----------------------------
.               <DIR>      4
..              <DIR>      0
CUT      PGZ   18.1 K      5
DIFF     PGZ   21.6 K     10
FIND     PGZ   16.2 K     16
FLASHRAW PGZ   15.8 K     21
GREP     PGZ   17.2 K     25
HEAD     PGZ   12.6 K     30
MORE     PGZ   14.2 K     34
PATCH    PGZ   22.4 K     38
SED      PGZ   22.5 K     44
TAIL     PGZ   13.4 K     50
WC       PGZ   13.9 K     54
FORT     PGZ    248 K     58
 *
```

### File Management & Inspection Commands

| Command | Syntax | Description |
|---|---|---|
| **`CP`** | `CP <src> <dst>` | Copies a regular file across any paths (multi-cluster safe, full 32-bit size). If `<dst>` is `/` or an existing directory, copies into that directory keeping `<src>`'s filename. Overwrites an existing destination regular file cleanly. |
| **`MV`** | `MV <src> <dst>` | Renames or moves a file **or subdirectory**. Performs a fast in-place 11-byte rename within the same folder, or a cross-directory move (automatically updating a moved directory's `..` cluster pointer). Fails with `EXISTS` if `<dst>` already exists. |
| **`RM`** / **`DEL`** | `RM <path \| pattern>` | Deletes one regular file or all regular files matching a wildcard pattern (`RM *.TMP`, `DEL /WORK/*.BAK`) and frees their FAT16 cluster chains. Skips subdirectories (`IS DIR` on single-target dir). |
| **`CAT`** | `CAT <file>` | Streams a regular file's raw contents to the console (`OUTPUT_ENTRY`). |
| **`HEX`** | `HEX <file>` | Prints a formatted 16-byte-per-line hex + ASCII dump (`XXXX: HH HH ... \|ASCII\|`). |
| **`CMP`** | `CMP <file1> <file2>` | Compares two regular files byte-for-byte across clusters. Prints ` OK` if identical, or ` DIFF XXXX` (hex byte offset of first mismatch / length divergence). |

### Program Execution & Disk Utility Commands

| Command | Syntax | Description |
|---|---|---|
| **`RUN`** *(or implicit verb)* | `[RUN] <prog> [args...]` | Loads and executes a `.PGZ` native 65C816 program, passing `<prog> [args...]` in `SD_CMD_BUF`. Any unrecognized command verb at `SD>` is automatically dispatched to `RUN`! |
| **`FREE`** | `FREE` | Scans FAT #1 and prints free vs. total data capacity in kilobytes: `FREE: <free>/<total> KB`. |
| **`STAT`** | `STAT` | Prints internal mount diagnostics in hex: `STAT: MNT=<00\|01> SPC=<sec_per_clus> DIR=<cwd_cluster>`. |
| **`INIT`** | `INIT` | Prompts `ERASE ALL? `; typing `Y` reformats Partition 1 as FAT16 (`READY`). On dual-partition cards, preserves Partition 1's active flag and MBR Partitions 2–4 (capping Partition 1 below Partition 2). Any other key aborts safely. |
| **`FUZIX`** | `FUZIX [1-4]` | Verifies Flash Bank `$27` (`"FZ81"` magic + CRC16-CCITT), writes the `"FZBT"` + `"hda<1..4>"` boot mailbox, unpacks the kernel via `MVN`, and boots **FUZIX 0.5** on demand. With no argument, auto-selects the active (`$80`) or first `$7F`/`$7E` partition; prints `SD ERR` if no FUZIX partition exists or Bank `$27` fails verification. |
| **`HELP`** | `HELP` | Lists all built-in commands (including `FUZIX`) and standard `/BIN` OS utilities. |

### External `/BIN` OS Utilities & Compiler Suite (`.PGZ`)

When the OS SD card (`build/os_sd.img`) is inserted, any `.PGZ` executable placed in `/BIN` can be invoked directly by name from **any** working directory without typing `RUN` or `.PGZ` (e.g., `GREP -i main /FORTRAN/HELLO.FOR` or `FORT MYPROG.FOR`):

| `/BIN` Utility | Typical Usage | Description |
|---|---|---|
| **`MORE.PGZ`** | `MORE <file>` | Interactive paginated text viewer (`SPACE` = next page, `ENTER` = next line, `Q` = quit). |
| **`HEAD.PGZ`** | `HEAD [-n count] <file>` | Prints the first `N` lines of a file (defaults to 10 lines). |
| **`TAIL.PGZ`** | `TAIL [-n count] <file>` | Prints the last `N` lines of a file (defaults to 10 lines). |
| **`WC.PGZ`** | `WC [-lwc] <file>` | Counts lines, words, and bytes in one or more files. |
| **`GREP.PGZ`** | `GREP [-inv] <pat> <file...>` | Searches files for matching lines (`-i` ignore case, `-n` line numbers, `-v` invert match). |
| **`SED.PGZ`** | `SED [-n] <script> <file> [-o out]` | Stream editor supporting line addressing, `s/pat/repl/g`, `d`, `p`, and optional output file writing. |
| **`FIND.PGZ`** | `FIND [dir] [-name pat]` | Recursively walks FAT16 directories starting at `[dir]` (default `.`) and prints matching paths. |
| **`CUT.PGZ`** | `CUT -f <list> [-d delim] <file>` / `CUT -c <list> <file>` | Extracts delimited fields (`-f`, `-d`) or character column ranges (`-c`) from each line of a file. |
| **`DIFF.PGZ`** | `DIFF [-u] <file1> <file2>` | Computes line-by-line differences between two text files (supports unified diff output for `PATCH`). |
| **`PATCH.PGZ`** | `PATCH <orig> <diff> [-o out]` | Applies a `DIFF` patch file to reconstruct or update a target text file. |
| **`FLASHRAW.PGZ`** | `FLASHRAW <rom.raw> <bank_addr>` | Programs raw ROM images directly into the onboard SST39VF040 512 KB Flash (`$200000–$27FFFF`). |
| **`FPU.PGZ`** | `FPU [ON\|OFF\|HW\|SW\|STATUS]` | Probes the Teensy 4.1 NE Hardware FPU (`$00:A84E`) and switches the Bank `$25` Shared Math ROM between 65C816 SW and Teensy HW FPU modes at runtime. |
| **`FORT.PGZ`** | `FORT [--standalone] [-c] <src.FOR> [out.PGZ]` | Native self-hosted **FOR-NEO** ANSI Fortran 77 compiler. Emits 65C816 `.PGZ` executables linked against the Bank `$25` Shared Math ROM by default (or self-contained with `--standalone`). |

### Runtime Math FPU Selection (`FPU.PGZ` & Monitor)

The Bank `$25` Shared Math ROM (`Math_ROM.raw`) checks the 1-byte `MATH_FPU_MODE` flag at `$00:105F` on every call (`$00` = 65C816 software math, `$01` = Teensy 4.1 NE hardware FPU at `$00:A840–$00:A87F`). Because `$00:105F` persists in Bank `$00` RAM across SD-DOS commands, switching modes accelerates all existing Fortran `.PGZ`, Go VM, MicroPython, and Calypsi C programs with **zero recompilation**:

```text
SD> FPU           ; Show Teensy FPU presence, firmware version, and active mode
SD> FPU ON        ; Enable Teensy 4.1 HW FPU (falls back to SW if hardware absent)
SD> FPU OFF       ; Switch back to 65C816 software math
```

You can also inspect or toggle `$00:105F` directly from the AIM-65 NEO Monitor prompt (`<`) using `M` and `/`:

```text
<M 00105F
00105F 00 ...
</ 01             ; Enable HW FPU (use / 00 to return to SW mode)
```

### Console Diagnostic & Error Messages

| Message | Meaning |
|---|---|
| `?` | Syntax error, missing argument, wildcard in prohibited position, or self-copy/self-move |
| `?BAD CMD - INSERT OS SD CARD` | Unknown command verb and `/BIN` directory (or `/BIN/<VERB>.PGZ`) was not found on the card |
| `NO CARD` | No SD card detected (`PA6 == 0`) |
| `SD ERR` | SPI communication timeout, unformatted/corrupt FAT16 BPB, sector read/write error, or `FUZIX` missing partition / invalid partition number / Bank `$27` CRC16 failure |
| `NOT FOUND` | Target file or intermediate directory does not exist |
| `EXISTS` | Target file/directory already exists (`DUMP`, `MKDIR`, `MV`) |
| `IS DIR` / `NOT DIR` | File operation attempted on a directory (`RM`, `CP`, `RUN`), or `CD`/`RMDIR` attempted on a file |
| `NOT EMPTY` | `RMDIR` attempted on a directory that still contains files or subdirectories |
| `DIR FULL` / `DISK FULL` | Root directory 512-entry table is full (subdirectories auto-extend), or zero free clusters remain |
| `BAD PGZ` | File is `< 7` bytes, missing `'Z'`/`'z'` magic header, truncated, or has entry address `$000000` |
| `PROT ERR` | `LOAD` or `.PGZ` segment attempted to write outside legal user SRAM (e.g., ZP/Stack, I/O/ROM, or Bank `$1F+`) |
| `EXIT=<n>` | Printed automatically when a `.PGZ` program returns a non-zero 8-bit exit status (`1..255`) in `A` |

## 5. `.PGZ` Executable Format & Runtime Launch ABI

### Command Resolution Order

When you type `RUN FOO arg1 arg2` (or simply `FOO arg1 arg2`) at `SD>`, `FAT_CMD_RUN` searches in this exact order:

1. Exact path/filename relative to CWD (or root if starting with `/`): `FOO`
2. If no extension was given, retries with `.PGZ` in the same directory: `FOO.PGZ`
3. If the program token contains **no** `/` or `\` path separator, searches `/BIN` in the root directory (`FOO` or `FOO.PGZ`).

### Binary Format (`'Z'` and `'z'`)

SD-DOS supports both standard Foenix/Calypsi `.PGZ` variants:

* **`'Z'` (`$5A`) — 24-bit format:** `[ 'Z' ]` followed by one or more segments `[ 3-byte LE addr ][ 3-byte LE length ][ payload bytes... ]`, terminated by a start-address record `[ 3-byte LE entry_addr ][ 0x00, 0x00, 0x00 ]`.
* **`'z'` (`$7A`) — 32-bit format:** Same layout using 4-byte little-endian address and length fields (the upper byte `bits 24..31` must be `$00`).

### Enforced Memory Protection (`PGZ_VALIDATE_RANGE`)

Every `.PGZ` segment is validated **before** a single byte is copied to RAM:

* **Bank `$00`:** Only **`$00:0200 – $00:9FFF`** is writable (protects Zero Page/System Stack `$00:0000–$00:01FF` and Hardware I/O + Monitor ROM `$00:A000–$00:FFFF`, and rejects wrapping across `$00:FFFF` into Bank `$01`).
* **Banks `$01 – $1E`:** Full 64 KB per bank (`$01:0000 – $1E:FFFF`, 30 banks = 1,920 KB) is writable; segments may span bank boundaries seamlessly.
* **Banks `$1F – $FF`:** Strictly rejected (`PROT ERR`), protecting SD-DOS's private Bank `$1F` BSS workspace and Flash Banks `$20–$27`. Entry points in Bank `$1F` or at `$00:0000` are also rejected.

### Entry & Exit State Contract for `.PGZ` Authors

* **Command-Line Arguments (`argv`):** Before jumping to your entry point, SD-DOS shifts the command line in `SD_CMD_BUF` (`$1F:xxxx`, exported in `rom_syms.inc` / `rom_syms.h`) so `SD_CMD_BUF[0..]` contains the NUL-terminated string `"<prog> <args...>\0"` (up to 79 chars). Read `SD_CMD_BUF` **before** calling any `SD_API_*` routine, as API calls reuse `SD_CMD_BUF` for path parameters!
* **Return Mechanism:** SD-DOS invokes the `.PGZ` entry point with a 24-bit `JSL` return frame on the stack and saves `SP` and `DPR` (`SD_RUN_SP`, `SD_RUN_DP`). Your program terminates cleanly via **`RTL`** (Calypsi's `aim65neo` startup handles `main()` `argc`/`argv` parsing and `exit()` -> `RTL` automatically).
* **Exit Code:** Return `A = $00` (8-bit low byte) for silent success, or `A = 1..255` to make SD-DOS print `EXIT=<code_decimal>`. On return, SD-DOS forces Native Mode (`CLC; XCE`), restores `DPR`, `SP`, `DBR`, resets `SD_ACTIVE_FD = 0`, and deselects the SD card.

## 6. Calypsi 65C816 Assembly API Specification (`as65816` / `ln65816`)

For Calypsi assembly programs, there is **no `.h` header file**—instead, `make math-rom` / `make neo` generates **`build/calypsi/rom_syms.inc`** (`.equlab` definitions for all Bank `$20` SD-DOS entry points), while **`SD-DOS-Variables.h`** defines the Bank `$1F` BSS symbols (`SD_CMD_BUF`, `SD_ACTIVE_FD`, `FAT_ENT_SIZE`, `FAT_IN_REM`, etc.). Note that because `SD-DOS-Variables.h` contains `.section sd_dos_bss, bss` and `.space` directives, it is meant for assembling SD-DOS's own BSS segment—user assembly programs should include `rom_syms.inc` and use the 24-bit addresses/offsets documented below (or import those Bank `$1F` labels in your own `.inc`/`.s` file).

### Universal `SYS_ENTER` / `SYS_EXIT` Calling Convention

Every public SD-DOS entry point wraps execution in `SYS_ENTER` and `SYS_EXIT`:

| Processor State | Guarantee Across `JSL SD_API_*` |
|---|---|
| **CPU Mode** | Caller must be in **65C816 Native Mode** (`E = 0`). |
| **`M`, `X`, `D`, `I` Flags** | **Preserved** (`PHP` / `PLP`). Callers may call with 8-bit or 16-bit `A`/`X`/`Y`! |
| **`C` (Carry Flag)** | **Return status** propagated directly into caller's restored `P`: **`C = 0` = Success**, **`C = 1` = Error / EOF**. |
| **`DBR` (Data Bank)** | **Preserved.** Internally switched to `$1F` during execution and restored before `RTL`. |
| **`DPR` (Direct Page)** | **Preserved.** Any Zero Page pointers (`DST_PTR`, `SRC_PTR`, `ZP_ENT_PTR`, 7 bytes) touched internally are saved to `SD_DP_SAVE` and restored before exit. |
| **`X`, `Y` Registers** | **Preserved** on all `SD_API_*`, `SD_PUTC_ENTRY`, `SD_GETC_ENTRY`, and `SD_CLOSE_OUT_ENTRY` calls. |
| **Console Output** | All `SD_API_*` routines are **100% silent** (never print error text to the UART). |

### Shared Parameter Buffer & Dual-Slot Multiplexing (`Bank $1F`)

1. **`SD_CMD_BUF` (80 bytes in Bank `$1F`):** Staging buffer for NUL-terminated path strings, `SD_API_SEEK` offsets, and `SD_API_READDIR` results. Write to it using 24-bit `STA long:SD_CMD_BUF,X` (or with `DBR = $1F`).
2. **Dual Concurrent Stream Slots (`SD_ACTIVE_FD` in Bank `$1F`):**
   SD-DOS maintains **two independent 512-byte input buffers + metadata** (Slot `0` and Slot `1`) and **two independent 512-byte output buffers + metadata** (Slot `0` and Slot `1`), allowing up to **4 simultaneously open files** (2 read + 2 write):
   * Set `LDA #0 ; STA long:SD_ACTIVE_FD` (8-bit) to select **Slot 0** (default).
   * Set `LDA #1 ; STA long:SD_ACTIVE_FD` (8-bit) to select **Slot 1**.
   * `SD_SYNC_IN_SLOT` and `SD_SYNC_OUT_SLOT` lazily swap active metadata in ~3 instructions when unchanged, or via a fast unrolled 16-bit register swap when switching slots.

### Non-Interactive `SD_API_*` Entry Point Reference

#### 1. File Stream Operations (Dual-Slot Aware via `SD_ACTIVE_FD`)

| Entry Symbol | Inputs | Outputs (`C=0` OK / `C=1` Err) | Notes |
|---|---|---|---|
| **`SD_API_OPEN_IN`** | `SD_ACTIVE_FD` (`0` or `1`); NUL-terminated file path at `SD_CMD_BUF[0..]` | `C=0`: Open for reading; 32-bit file size in `FAT_ENT_SIZE` (`+0..+3`) and `FAT_IN_REM`. `C=1`: Not found, is a dir, or I/O error. | Rejects directories, trailing `/`, and wildcards. Sector 0 is loaded lazily on first read. |
| **`SD_API_READ_BYTE`** | `SD_ACTIVE_FD` (`0` or `1`) | `C=0`: Next byte (`0x00..0xFF`) in `A` (zero-extended in 16-bit `M=0` mode). `C=1`: Clean **EOF** (`A = $FFFF` if `M=0`, `$FF` if `M=1`). | **Binary-safe!** Unlike `SD_GETC_ENTRY`, `0x1A` bytes inside binary files are returned with `C=0` as normal data. |
| **`SD_API_SEEK`** | `SD_ACTIVE_FD` (`0` or `1`); `SD_CMD_BUF[0..3]` = signed 32-bit LE offset; `SD_CMD_BUF[4]` = `whence` (`0`=`SEEK_SET`, `1`=`SEEK_CUR`, `2`=`SEEK_END`) | `C=0`: `A = 0`, clamped new 32-bit byte position written to `SD_CMD_BUF[0..3]`. `C=1`: `A = $FFFF`, invalid whence or FAT error. | Clamps negative targets to `0` and past-EOF targets to `FAT_ENT_SIZE`. Walks cluster chain from `FAT_IN_START_CLUS` (supports files up to 32 MB). |
| **`SD_CLOSE_IN_ENTRY`** | `SD_ACTIVE_FD` (`0` or `1`) | `C=0` (no-op) | Input streams require no disk flush on close. |
| **`SD_API_OPEN_OUT`** | `SD_ACTIVE_FD` (`0` or `1`); NUL-terminated file path at `SD_CMD_BUF[0..]` | `C=0`: File created/truncated with initial cluster allocated. `C=1`: Path error, target is a dir, or disk full. | If regular file already exists, frees its previous cluster chain immediately before allocating a fresh start cluster. |
| **`SD_PUTC_ENTRY`** | `SD_ACTIVE_FD` (`0` or `1`); `A` (low 8 bits) = byte to write | Preserves `A`, `X`, `Y`; updates `SD_CKSUM` & `SD_OUT_LEN`; auto-flushes every 512 bytes and allocates new clusters as needed. | Works seamlessly from both 8-bit and 16-bit accumulator modes. |
| **`SD_CLOSE_OUT_ENTRY`** | `SD_ACTIVE_FD` (`0` or `1`) | `C=0`: Final partial sector zero-padded & written, FAT window flushed to FAT1/FAT2, directory entry committed. `C=1`: Dir full or I/O error. | **Must** be called to commit the file size and directory entry to the SD card! *(Note: `SD_OUT_LEN` tracks 16-bit size via `SD_PUTC_ENTRY`.)* |

#### 2. File & Directory Management Operations

| Entry Symbol | Inputs | Outputs (`C=0` OK / `C=1` Err) | Notes |
|---|---|---|---|
| **`SD_API_UNLINK`** | NUL-terminated file path at `SD_CMD_BUF[0..]` | `C=0`: File deleted & cluster chain freed. `C=1`: Not found, is a directory, or I/O error. | Marks directory entry `$E5` and flushes FAT mirrors. |
| **`SD_API_RENAME`** | `SD_CMD_BUF` packed with **two** adjacent NUL-terminated strings: `oldpath\0newpath\0` | `C=0`: Renamed in-place or moved across directories. `C=1`: Source missing/is-dir, destination already exists, or I/O error. | Regular files only (`newpath` must specify the full target file path, not a directory shorthand). |
| **`SD_API_MKDIR`** | NUL-terminated dir path at `SD_CMD_BUF[0..]` | `C=0`: Subdirectory created with `.` and `..`. `C=1`: Exists, parent missing, or disk/dir full. | Preserves caller's `FAT_CUR_DIR_CLUS`. |
| **`SD_API_RMDIR`** | NUL-terminated dir path at `SD_CMD_BUF[0..]` | `C=0`: Empty subdirectory removed & clusters freed. `C=1`: Not found, not a dir, not empty, or I/O error. | Rejects `/`, `.`, `..`, and non-empty directories. |
| **`SD_API_CHDIR`** | NUL-terminated dir path at `SD_CMD_BUF[0..]` | `C=0`: `FAT_CUR_DIR_CLUS` updated. `C=1`: Target missing or not a directory. | Supports `/`, `.`, `..`, and multi-segment paths. |
| **`SD_API_GETCWD`** | *(none)* | `C=0`: NUL-terminated absolute path written to `SD_CMD_BUF[0..79]` (e.g., `"/"` or `"/FORTRAN"`). `C=1`: Card/IO error. | Walks `..` clusters up to root and formats path in `SD_CMD_BUF`. |
| **`SD_API_FREE`** | *(none)* | `C=0`: 16-bit `A` = total data clusters (`FAT_MAX_CLUSTER - 1`). `C=1`: Card/mount error. | *(Note: Call with `M=0` 16-bit `A` if reading the full 16-bit cluster count in `A`.)* |

#### 3. Directory Enumeration (`SD_API_OPENDIR` / `SD_API_READDIR`)

* **`SD_API_OPENDIR`:** Place NUL-terminated directory path in `SD_CMD_BUF` (`""` or `"."` opens CWD; `"/"` opens root; `"/EXAMPLES"` opens subdir) and `JSL SD_API_OPENDIR`. Returns `C=0` on success.
* **`SD_API_READDIR`:** Each `JSL SD_API_READDIR` skips deleted (`$E5`), VFAT LFN (`$0F`), and volume label (`$08`) slots. On `C=0`, an **18-byte record** is written into `SD_CMD_BUF[0..17]`. On `C=1`, end-of-directory is reached and `SD_DIR_OPEN` is cleared:

| `SD_CMD_BUF` Offset | Size | Field |
|---|---|---|
| `+0 .. +7` | 8 B | Space-padded uppercase base name (e.g., `"BIGFAC  "`) |
| `+8 .. +10` | 3 B | Space-padded uppercase extension (e.g., `"FOR"`) |
| `+11` | 1 B | FAT attribute byte (`$10` = subdirectory, `$20` = archive/file) |
| `+12 .. +13` | 2 B | 16-bit little-endian starting cluster |
| `+14 .. +17` | 4 B | 32-bit little-endian file size in bytes (`0` for directories) |

### Calypsi `as65816` Assembly Example: Reading a Binary File

```asm
#include "rom_syms.inc"

              sep     #0x20             ; 8-bit A
              rep     #0x10             ; 16-bit X/Y
              lda     #0
              sta     long:SD_ACTIVE_FD ; Select input slot 0

              ; Copy "DATA/CONFIG.BIN\0" into SD_CMD_BUF
              ldx     ##0
copy_path:    lda     long:cfg_path,x
              sta     long:SD_CMD_BUF,x
              beq     do_open
              inx
              bra     copy_path

do_open:      jsl     long:SD_API_OPEN_IN
              bcs     open_failed       ; C=1 -> missing or SD error

              ldy     ##0
read_loop:    jsl     long:SD_API_READ_BYTE
              bcs     eof_reached       ; C=1 -> clean EOF
              sta     long:dest_buf,y   ; Store byte (binary-safe, incl. $1A)
              iny
              cpy     ##1024
              bcc     read_loop

eof_reached:  jsl     long:SD_CLOSE_IN_ENTRY
              clc
              rts

open_failed:  sec
              rts

cfg_path:     .asciz  "DATA/CONFIG.BIN"
```

## 7. Legacy 2-Pass Assembler API Reference (On-NEO Assembly)

When writing a program directly on the AIM-65 NEO using the **legacy 2-Pass Assembler** (`Assembler_ROM.raw`), there are **no `.inc` or `.h` header files**, and the assembler itself only understands **6502 opcodes** (16-bit addressing in Bank `$00`).

### Execution Mode & Hardware Caveats

1. **Monitor Runs in Native 8-Bit Mode (`E=0, M=1, X=1`):** At reset, the AIM-65 NEO copies the Monitor ROM from `$20:E000` to `$00:E000` and runs in **65C816 Native Mode with 8-bit registers (`E=0, M=1, X=1`)**. User programs launched from the Monitor in Bank `$00` are already in Native 8-bit mode—**do not** switch back to Emulation Mode (`SEC ; XCE`) before returning to the Monitor, or subsequent 65C816 instructions in the Monitor will break.
2. **No Mode Switch Required for `SD_API_*` (Unless You Entered Emulation Mode):** Because SD-DOS's `SYS_ENTER`/`SYS_EXIT` preserves `M`, `X`, `D`, `I`, and `DBR`, a Bank `$00` program running in the Monitor's default Native 8-bit mode can call `SD_API_*` directly with no `REP`/`SEP` setup. However, if your program explicitly switched to 6502 Emulation Mode (`E=1`), you **must** switch back to Native Mode (`CLC ; XCE`) before calling SD-DOS, because SD-DOS internally uses 16-bit `REP #$30`/`MVN` and returns via `RTL`.
3. **6502-Only Assembler (`.BYTE` Encoding for 24-Bit Bank Calls):** The original 4 KB AIM-65 2-Pass Assembler cannot assemble 65C816 mnemonics (`JSL`, `STA long`, `XCE`, `REP`, `SEP`, `BRA`). To invoke Bank `$20` SD-DOS vectors or access Bank `$1F` buffers from a legacy-assembled Bank `$00` program, encode the 65C816 opcodes with `.BYTE`:
   * `JSL $20xxxx` -> `.BYTE $22, <lo>, <hi>, $20`
   * `STA $1Fxxxx` -> `.BYTE $8F, <lo>, <hi>, $1F`
   * `STA $1Fxxxx,X` -> `.BYTE $9F, <lo>, <hi>, $1F`
4. **Exact Address Lookup & Safe RAM:** Look up exact Bank `$20` entry points and Bank `$1F` BSS addresses (`SD_CMD_BUF`, `SD_ACTIVE_FD`) in `build/rom/aim65_neo.txt` or `build/calypsi/rom_syms.inc`. Keep user code and data in `$00:0200-$00:9FFF` (avoiding Bank `$1F` and `$00:1000-$00:105F`).

### Recommended Patterns for Legacy Assembler Programs

* **Pure 6502 Character I/O via Bank `$00` Monitor `JSR`:** Because the Monitor lives at `$00:E000` in Bank `$00`, legacy programs can call standard Monitor character I/O routines (`GETTTY`, `OUTPUT`, `OUTALL`) with normal 16-bit 6502 `JSR` instructions—requiring zero 65C816 opcodes—and let Monitor `INFLG`/`OUTFLG` redirection handle SD-DOS file streams.
* **Direct `SD_API_*` Calls via `.BYTE` Macros:** From Native 8-bit mode (`E=0, M=1, X=1`), stage your NUL-terminated path into `SD_CMD_BUF` in Bank `$1F` using `$9F` (`STA long,X`), set `SD_ACTIVE_FD` using `$8F` (`STA long`), call `SD_API_*` with `$22` (`JSL`), and test Carry (`BCC` = success, `BCS` = error/EOF).

### Legacy 6502 Assembler Template (Bank `$00`, Native 8-Bit Mode)

```asm
; Pure 6502-syntax template for the AIM-65 2-Pass Assembler
; Assumes Monitor's default Native 8-bit mode (E=0, M=1, X=1).
; Replace <lo>,<hi> placeholders with addresses from rom_syms.inc / aim65_neo.txt.
        *= $0400

START   LDA #$00
        .BYTE $8F, $00, $00, $1F  ; STA $1Fxxxx (SD_ACTIVE_FD = 0)

        LDX #$00
CPYLP   LDA PATHSTR,X
        .BYTE $9F, $00, $00, $1F  ; STA $1Fxxxx,X (SD_CMD_BUF,X)
        BEQ OPENF
        INX
        BNE CPYLP

OPENF   .BYTE $22, $00, $00, $20  ; JSL $20xxxx (SD_API_OPEN_IN)
        BCS ERR_OUT               ; Carry set = open failed

        LDY #$00
RDLP    .BYTE $22, $00, $00, $20  ; JSL $20xxxx (SD_API_READ_BYTE)
        BCS DONE_RD               ; Carry set = EOF
        STA $0500,Y               ; Store byte in Bank $00 user SRAM
        INY
        BNE RDLP                  ; Reads up to 256 bytes

DONE_RD .BYTE $22, $00, $00, $20  ; JSL $20xxxx (SD_CLOSE_IN_ENTRY)
        CLC
        RTS                       ; Return in Native 8-bit mode (E=0, M=1, X=1)

ERR_OUT SEC
        RTS

PATHSTR .BYTE "TEST.TXT", $00
```

## 8. High-Level C (`libaim65neo.a`) & Fortran (`FOR-NEO`) Integration

### Calypsi C Standard I/O & Directory APIs (`#include <aim65neo.h>`)

Applications linked against `build/calypsi/lib/libaim65neo.a` (`--hosted --cstartup=aim65neo`) get standard C `stdio` and SD-DOS filesystem wrappers backed directly by the `SD_API_*` vectors above:

* **Command-Line Arguments:** `int main(int argc, char **argv)` is populated automatically from `SD_CMD_BUF` at program startup (`calypsi/src/runtime/args.c`).
* **Standard `<stdio.h>` Streams (up to 2 concurrent read + 2 concurrent write `FILE*` handles):**
  * `fopen(path, "r" | "rb" | "w" | "wb")`, `fclose(fp)`
  * `fread()`, `fwrite()`, `fgetc()`, `fputc()`, `fgets()`, `fputs()`, `fprintf()`
  * `fseek(fp, offset, SEEK_SET | SEEK_CUR | SEEK_END)`, `ftell(fp)`, `rewind(fp)`
  * `remove(path)` (`SD_API_UNLINK`), `rename(oldpath, newpath)` (`SD_API_RENAME`)
* **Directory & Path Helpers (`sddos_api.s` / `sddos_dir.c`):**
  * `sd_mkdir(const char *path)` / `sd_rmdir(const char *path)`
  * `sd_chdir(const char *path)` / `sd_getcwd(char *buf, size_t size)`
  * `sd_opendir(const char *path)` / `sd_readdir(...)` (used by `FIND.PGZ`, `LS`, etc.)

```c
#include <stdio.h>
#include <aim65neo.h>

int main(int argc, char **argv) {
    char cwd[80];
    if (sd_getcwd(cwd, sizeof(cwd)) == 0) {
        printf("Current dir: %s\n", cwd);
    }

    FILE *fp = fopen("/DATA/LOG.TXT", "w");
    if (!fp) return 1;
    fprintf(fp, "Hello from %s!\n", argv[0]);
    fclose(fp);   /* Commits sector & FAT16 directory entry */
    return 0;
}
```

### `FOR-NEO` Fortran 77 Integration

Compiled `FOR-NEO` `.PGZ` executables bind directly to the same `SD_API_*` vectors (via `rom_syms.h`) to implement full ANSI Fortran 77 sequential file I/O across both hardware slots (`OPEN`, `CLOSE`, `READ`, `WRITE`, `REWIND`, `BACKSPACE`, `ENDFILE`, and `INQUIRE` with `EXIST=` / `OPENED=` / `NAME=`).
