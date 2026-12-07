# AIM-65 NEO Bi-Directional UART Transfer — Architecture & Implementation Specification

## 1. Purpose & Scope

This specification defines a bi-directional file transfer mechanism between a macOS host terminal and **AIM-65 NEO** over its single console UART connection. It enables students and developers to transfer files in both directions—**Mac $\rightarrow$ NEO (`PUT`)** and **NEO $\rightarrow$ Mac (`GET`)**—without removing the FAT16 SD card and without requiring a second UART, an IP stack, or third-party terminal suites.

The design uses three cooperating parts:
1. **Monitor Wait-for-Key Auto-Detect Hook (~20–32 bytes in Bank `$20` Monitor):** Detects a two-byte magic header (`0x10 0x02`, `DLE STX`) during command wait-for-key, prints `RECEIVING` (or `SENDING` once command byte is read), and `JSL`s into SD-DOS.
2. **SD-DOS Native 16-Bit Transfer Handler (Bank `$20` SD-DOS):** Implements the wire protocol (`PUT` and `GET`), CRC-16 validation, and direct FAT16 file I/O using SD-DOS's existing file/directory routines, returning cleanly (`RTL`) to the Monitor `<` prompt.
3. **macOS Host Utility (`tools/neo.py`):** Provides both a non-interactive CLI (`put`, `get`) and an interactive single-cable serial terminal (`term`) with a local escape mode (`Ctrl-]`) so the serial port stays open across transfers.

---

## 2. System Context & Constraints

* **Hardware Link:** Single UART over a single USB-serial cable (`/dev/cu.usbserial-*` on macOS). No hardware flow control (`RTS`/`CTS`) is required because stop-and-wait block `ACK`/`NAK` paces both the UART FIFO and FAT16 sector writes.
* **Memory Map:**
  * SD-DOS and Monitor loaded and reside in Flash Bank `$20` (`$200000–$20FFFF`), but the monitor runs in Bank `$0` after Reset.
  * The UART Transfer code shall become part of SD-DOS, running in bank $20 in native, 16-bit mode.
  * Transfer block buffers (512-byte payload + framing metadata) live in SRAM, leaving Bank `$01–$1E` undisturbed.
* **Filesystem:** FAT16 volume on the SD card with 8.3 filenames and subdirectories (such as `/BIN`, `/GO`, `/FORTRAN`, `/EXAMPLES`).
* **Build & Test Integration:** `make setup-deps` ensures `pyserial` is installed; `make` / `make neo` / `make test` verify ROM assembly, SD-DOS behavior, and end-to-end transfer tests.

---

## 3. High-Level Architecture

```text
+-----------------------------------+          Single UART          +---------------------------------------+
|           macOS Host              |     (8N1, Stop-and-Wait ACK)      |             AIM-65 NEO                |
|                                   |                                   |                                       |
|  +-----------------------------+  |                                   |  +---------------------------------+  |
|  |        tools/neo.py         |  |                                   |  |  Monitor Wait-for-Key Loop      |  |
|  |  - term (UART + Ctrl-] cmd) |<=====[ 0x10 0x02 (DLE STX) ]=========>|  |  Watches RX stream for 0x10 0x02|  |
|  |  - put <local> <neo_path>   |  |                                   |  |  Prints RECEIVING / SENDING     |  |
|  |  - get <neo_path> <local>   |  |                                   |  |  JSL -> SD-DOS Transfer Entry   |  |
|  +--------------+--------------+  |                                   |  +----------------+----------------+  |
|                 |                 |                                   |                   |                   |
|         CRC-16 / Framing          |  <=====[ 512B Blocks + CRC16 ]=====>|                   v                   |
|                 v                 |  <=====[ ACK (0x06) / NAK ]======>|  +---------------------------------+  |
|  Local macOS Filesystem           |                                   |  |  SD-DOS Native 16-Bit Handler   |  |
|  (e.g. HELLO.GOZ, *.PGZ, *.S)     |                                   |  |  - PUT: write FAT16 file        |  |
|                                   |                                   |  |  - GET: read FAT16 file         |  |
|                                   |                                   |  |  - CRC-16 CCITT verify          |  |
|                                   |                                   |  |  - Prints DONE / ERR; RTL       |  |
|                                   |                                   |  +----------------+----------------+  |
|                                   |                                   |                   |                   |
+-----------------------------------+                                   |                   v                   |
                                                                       |  FAT16 SD Card (e.g. /GO/HELLO.GOZ)   |
                                                                       +---------------------------------------+
```

---

## 4. Wire Protocol Specification

All multi-byte integer fields on the wire use **little-endian** byte order to match the 65C816 architecture. Checksums use **CRC-16/CCITT-FALSE** (poly `0x1021`, init `0xFFFF`, no final XOR) over the block payload bytes.

### 4.1 Wakeup & Command Header (Mac $\rightarrow$ NEO)

1. **Magic Preamble:** `0x10` (`DLE`) immediately followed by `0x02` (`STX`).
   * If `0x10` is received during Monitor wait-for-key and the next byte is **not** `0x02`, the Monitor treats `0x10` (and the subsequent byte) as normal input so existing Monitor/Editor/SD-DOS behavior is preserved.
2. **Command Byte (`1 byte`):**
   * `'P'` (`0x50`): **PUT** — transfer file from Mac to NEO SD card.
   * `'G'` (`0x47`): **GET** — transfer file from NEO SD card to Mac.
3. **Path Length & Path (`1 byte len` + `len bytes ASCII`):**
   * Uppercase SD-DOS path such as `/GO/HELLO.GOZ` or `/BIN/TEST.PGZ` (`1 <= len <= 127`).

### 4.2 `PUT` Sequence (Mac $\rightarrow$ NEO)

1. Monitor prints `RECEIVING` (with `\r\n`) and `JSL`s into SD-DOS `PUT` handler.
2. Mac sends:
   * `[cmd='P'] [path_len] [path_bytes...] [file_size_u32_le]`
3. SD-DOS opens/creates target file on FAT16 (creating parent directories if supported or returning `ERR` on invalid path/full media).
4. For each chunk up to `file_size` (`chunk_len = min(512, remaining)`):
   * Mac sends: `[chunk_len_u16_le] [payload_bytes (chunk_len)] [crc16_u16_le]`.
   * SD-DOS verifies `chunk_len <= 512` and `crc16`, writes `chunk_len` bytes to FAT16, and sends `0x06` (`ACK`).
   * On CRC/framing error, SD-DOS discards partial block and sends `0x15` (`NAK`); Mac retries the same block up to `N` attempts (e.g., 8).
5. When `remaining == 0`, SD-DOS flushes/closes the file, prints `DONE` on the console, and executes `RTL` back to the Monitor command loop.

### 4.3 `GET` Sequence (Mac $\rightarrow$ NEO)

1. Monitor detects `0x10 0x02`, reads `'G'`, prints `SENDING`, and `JSL`s into SD-DOS `GET` handler.
2. Mac sends:
   * `[cmd='G'] [path_len] [path_bytes...]`
3. SD-DOS opens the requested SD-card file:
   * If file not found/unreadable: SD-DOS sends status `0xFF` (`ERR`), prints `ERR`, and `RTL`s.
   * If opened: SD-DOS sends status `0x00` (`OK`) followed by `[file_size_u32_le]`.
4. For each chunk (`chunk_len = min(512, remaining)`):
   * SD-DOS reads `chunk_len` bytes from FAT16, computes `crc16`, and transmits: `[chunk_len_u16_le] [payload_bytes] [crc16_u16_le]`.
   * Mac verifies `crc16`, appends valid bytes to the local destination file, and replies `0x06` (`ACK`) or `0x15` (`NAK`) (retransmitting on `NAK`).
5. When `remaining == 0`, SD-DOS closes the file, prints `DONE` on the console, and executes `RTL` back to the Monitor command loop.

### 4.4 Abort & Timeout Rules

* **Abort Byte:** `0x18` (`CAN`) aborts cleanly, closes any open file handle, prints `ERR`, and returns to Monitor `<`.
* **Timeouts:** Both `tools/neo.py` and SD-DOS enforce read timeouts so a disconnected cable or stalled sender never deadlocks indefinitely.

---

## 5. Component Design Details

### 5.1 Monitor Auto-Detect Hook (Bank `$20`)

* Located in the Monitor's idle command wait-for-key routine after a character `A` is read from the console UART:
  * Compare incoming byte with `#0x10`. If not equal, proceed with normal Monitor command dispatch.
  * If equal to `#0x10`, read the next UART byte (with short timeout back to normal handling if stray). If equal to `#0x02`, invoke the SD-DOS transfer entry point via `JSL` and branch back to the Monitor prompt loop upon `RTL`.
* Keep the hook minimal (~20–32 bytes) so existing Monitor entry points, vectors, and behavior remain intact.

### 5.2 SD-DOS Native 16-Bit Handler (Bank `$20`)

* Organized as a dedicated module linked into SD-DOS (e.g., `uart_xfer.s` / `uart_xfer.c` in the SD-DOS build):
  * Uses existing SD-DOS file open/create, read, write, and close primitives rather than re-implementing FAT16 logic.
  * Uses a dedicated 512-byte sector buffer in SRAM to avoid clobbering active SD-DOS command state or Go VM memory (`$01:0000`, `$08:0000–$0B:FFFF`).
  * Prints concise status lines (`RECEIVING`, `SENDING`, `DONE`, `ERR`) via the standard console output routine.

### 5.3 Host CLI & Terminal (`tools/neo.py`)

* Dependencies: Python 3.7+ standard library plus `pyserial` (`pip install pyserial`, included in `make setup-deps`).
* Port resolution:
  * Accepts `--port /dev/cu.usbserial-...` or `NEO_PORT` environment variable, falling back to auto-detecting a single `/dev/cu.usbserial*` device on macOS.
* Subcommands:
  * `neo.py put <local_file> <neo_path> [--port ...]`
  * `neo.py get <neo_path> <local_file> [--port ...]`
  * `neo.py term [--port ...]` — raw interactive serial terminal where `Ctrl-]` enters a `neo>` prompt supporting `put`, `get`, `help`, `exit`, and `c` (continue terminal).

---

## 6. Phased Implementation Plan

### Phase 1: Host Tooling (`tools/neo.py`) & Build Setup
* Add `pyserial` check/installation to `make setup-deps`.
* Implement `tools/neo.py` with `put`, `get`, and `term` (`Ctrl-]`) subcommands, CRC-16/CCITT-FALSE framing, retry/timeout handling, and clear progress output.
* **Exit Criteria:** `tools/neo.py --help` runs cleanly, and unit tests verify framing, CRC-16, and protocol state transitions against a mock/loopback serial transport.

### Phase 2: Monitor Auto-Detect Hook (`0x10 0x02` $\rightarrow$ `RECEIVING` / `SENDING`)
* Inspect the Monitor wait-for-key routine and reserve a clean `JSL` vector/entry into SD-DOS.
* Add the `0x10 0x02` detection logic and console status printout (`RECEIVING` / `SENDING`).
* **Exit Criteria:** Existing Monitor and SD-DOS test suites pass with zero regressions; sending `0x10 0x02` in simulation triggers the status print and enters the SD-DOS handler stub.

### Phase 3: SD-DOS `PUT` Implementation (Mac $\rightarrow$ NEO)
* Implement the `PUT` command handler in SD-DOS: read path and size, receive 512-byte blocks, verify CRC-16, write to FAT16, send `ACK`/`NAK`, print `DONE` (or `ERR`), and `RTL`.
* **Exit Criteria:** End-to-end simulator test pushes a `.GOZ` file (e.g., `/GO/HELLO.GOZ`) and a `.PGZ` binary via `tools/neo.py put` and executes it on AIM-65 NEO with matching output.

### Phase 4: SD-DOS `GET` Implementation (NEO $\rightarrow$ Mac)
* Implement the `GET` command handler in SD-DOS: open requested SD-card file, send status + size, stream 512-byte CRC-16 blocks, honor `ACK`/`NAK`/retransmit, close file, print `DONE`, and `RTL`.
* **Exit Criteria:** End-to-end simulator test pulls `/MONITOR.S` and a `.GOZ` file from the SD card to a temporary host path via `tools/neo.py get` and verifies byte-for-byte SHA-256 equality.

### Phase 5: Hardware/Simulator Validation & Documentation
* Run full test suite (`make test-full`) and transfer stress tests (multi-block files > 1 KB, bad-CRC retry recovery, missing-file `ERR` handling, and `neo.py term` `Ctrl-]` workflow).
* Document `tools/neo.py` usage in `web/docs/README.md` and `web/docs/Go/Go-User-Guide.md`.
* **Exit Criteria:** All tests pass and documentation accurately reflects the completed workflow.
