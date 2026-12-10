# AIM-65 NEO C Runtime Headers — Detailed API Reference

This document provides a detailed description of the headers, macros, structs, memory-mapped registers, and functions declared across the attached Calypsi 65816 C runtime headers for **AIM-65 NEO**.

---

## 1. Umbrella Header (`aim65neo.h`)

`aim65neo.h` is the top-level convenience header for AIM-65 NEO C applications. Including `<aim65neo.h>` pulls in all subsystem headers in order:

* `<aim65neo/monitor.h>` — Direct UART Channel A I/O, `NEO_IRQV4_FAR` vector macro, and system services
* `<aim65neo/irq.h>` — 24-bit `IRQV4_FAR` (`$00:A4EA`) C interrupt handler installation, chaining, and critical-section helpers
* `<aim65neo/sddos.h>` — Non-interactive FAT16 SD-DOS file, directory, and path APIs
* `<aim65neo/rtc.h>` — Real-time clock (`neo_rtc_t`) read/write functions
* `<aim65neo/via.h>` — Bank `$00` system registers, 65C22 VIA registers, and XR16M752 DUART Channel A registers
* `<aim65neo/math32.h>` — Shared Flash Math ROM (`$25:0000`) 32-bit integer and IEEE-754 `float` functions

---

## 2. Monitor & UART Services (`monitor.h`)

Declares non-prompting UART Channel A console primitives and system-level helpers. Because these routines access the UART directly without invoking Monitor `OUT=`/`IN=` prompts, they are safe for binary/raw I/O and C runtime hooks.

### UART Channel A Functions

* `void uart_putc(char c)`
  * **Behavior:** Transmits a single character `c` on UART Channel A.
* `char uart_getc(void)`
  * **Behavior:** Blocks until a character is available on UART Channel A and returns it.
* `bool uart_kbhit(void)`
  * **Behavior:** Checks whether at least one input character is waiting on UART Channel A, returning `true` if ready or `false` otherwise.
* `int uart_poll(void)`
  * **Behavior:** Non-blocking read from UART Channel A. Returns the byte value in the range `0..255` if a character is ready, or `-1` if the receive buffer is empty.
* `void uart_puts(const char *s)`
  * **Behavior:** Transmits a NUL-terminated string `s` sequentially over UART Channel A.

### Native User IRQ Vector

* `NEO_IRQV4_FAR` (`(volatile uint8_t __far *)0x00A4EAUL`)
  * **Purpose:** 3-byte 24-bit `[lo, hi, bank]` native-mode user IRQ chain vector at `$00:A4EA–$00:A4EC` (with 1 pad byte at `$00:A4ED`).

### System Services

* `uint16_t neo_sys_info(void)`
  * **Behavior:** Queries system memory configuration and returns the total number of RAM banks available (for example, `32` for 2 MB of SRAM).
* `_Noreturn void neo_warm_start(void)`
  * **Behavior:** Performs a warm start / return to the AIM-65 NEO Monitor without returning to the caller.

---

## 2a. Native-Mode IRQ API (`irq.h`)

Provides safe C-level installation, chaining, and teardown on the Monitor's 24-bit `IRQV4_FAR` (`$00:A4EA`) vector (backed by `drivers/irq_api.s`). The assembly trampoline switches DirectPage to a dedicated ISR DirectPage (`$00:1100–$00:11FF`) and sets `DBR=$01` before calling the C handler, preventing corruption of main-thread C virtual registers (`$00:0200`) or Math ROM scratch (`$00:1000`).

### Types & Functions

* `typedef void (*neo_irq_handler_t)(void)`
  * **Contract:** C interrupt callback invoked by the `IRQV4_FAR` trampoline. Must check and clear its own hardware interrupt source; must **not** call non-reentrant `libc` (`printf`, `malloc`), SD-DOS, or Math ROM routines.
* `void neo_irq_install(neo_irq_handler_t handler)`
  * **Behavior:** Under `SEI`, saves the current 3-byte `IRQV4_FAR` vector into a RAM `JML` tail-chain slot and installs the C trampoline. Calling it again replaces the active C callback without re-chaining.
* `void neo_irq_uninstall(void)`
  * **Behavior:** Under `SEI`, restores the saved 3-byte `IRQV4_FAR` vector. The caller **must** disable and clear its hardware interrupt source before calling `neo_irq_uninstall()`.
* `uint8_t neo_irq_disable(void)`
  * **Behavior:** Saves the processor status register `P` and sets the IRQ mask (`SEI`), returning the saved `P` byte.
* `void neo_irq_restore(uint8_t saved_p)`
  * **Behavior:** Restores the processor status register `P` previously returned by `neo_irq_disable()`.

---

## 3. SD-DOS Filesystem & Directory API (`sddos.h`)

Provides non-interactive C bindings to SD-DOS on FAT16 volumes. Functions returning `int` generally return `0` on success and `-1` on error unless noted otherwise.

### Constants & Data Structures

* `SD_ATTR_DIR` (`0x10u`)
  * **Purpose:** FAT16 directory attribute mask used to test `sd_dirent_t.attr` (`(entry.attr & SD_ATTR_DIR) != 0`).
* `typedef struct sd_dirent_t`
  * `char name[13]` — NUL-terminated entry name (such as `"NAME.EXT"` or `"NAME"`).
  * `uint8_t attr` — FAT16 attribute byte (`SD_ATTR_DIR` indicates a subdirectory).
  * `uint16_t cluster` — Starting cluster number of the entry.
  * `uint32_t size` — File size in bytes.

### File Descriptor & Raw Byte/Block I/O

* `void sd_set_active_fd(uint8_t slot)`
  * **Behavior:** Selects the active file descriptor slot (`slot`) used by subsequent SD-DOS file operations.
* `int sd_open_in(const char *filename)`
  * **Behavior:** Opens an existing file `filename` for reading. Returns `0` on success or `-1` on error.
* `int sd_open_out(const char *filename)`
  * **Behavior:** Opens or creates `filename` for writing (truncating any existing file). Returns `0` on success or `-1` on error.
* `int sd_open_append(const char *filename)`
  * **Behavior:** Opens an existing regular file at end-of-file for appending, or creates `filename` if missing (backed by Monitor vector `$00FF7C` `CALYPSI_SD_OPEN_APPEND` and automatically used by `fopen(..., "a")` / `"ab"` and `open(..., O_APPEND)`). Returns `0` on success or `-1` on error.
* `uint32_t sd_get_out_pos(void)`
  * **Behavior:** Returns the active output slot's current 32-bit byte position (`SD_OUT_LEN`), including the initial size after `sd_open_append()`.
* `int sd_read_byte(void)`
  * **Behavior:** Reads the next byte from the open input file. Returns `0..255` on success, or `-1` on EOF/error.
* `size_t sd_read_block(void *dst, size_t count)`
  * **Behavior:** Reads up to `count` bytes from the open input file into buffer `dst` and returns the number of bytes actually read.
* `size_t sd_write_block(const void *src, size_t count)`
  * **Behavior:** Writes up to `count` bytes from buffer `src` to the open output file and returns the number of bytes written.
* `int _sd_seek_raw(unsigned char *buf5)`
  * **Behavior:** Low-level seek helper taking a 5-byte parameter block (`buf5[0..3]` = 32-bit little-endian offset, `buf5[4]` = whence `0`/`1`/`2`). Returns `0` on success (writing the new 32-bit position back into `buf5[0..3]`), or `-1` on error.
* `int sd_write_byte(uint8_t byte)`
  * **Behavior:** Writes a single `byte` to the open output file. Returns `0` on success or `-1` on error.
* `int sd_close_in(void)`
  * **Behavior:** Closes the open input file. Returns `0` on success or `-1` on error.
* `int sd_close_out(void)`
  * **Behavior:** Flushes and closes the open output file. Returns `0` on success or `-1` on error.

### File, Disk & Directory Operations

* `int sd_unlink(const char *filename)`
  * **Behavior:** Deletes/unlinks `filename` from the filesystem. Returns `0` on success or `-1` on error.
* `int sd_rename(const char *oldname, const char *newname)`
  * **Behavior:** Renames or moves `oldname` to `newname`. Returns `0` on success or `-1` on error.
* `int sd_total_clusters(void)`
  * **Behavior:** Returns the total number of data clusters on the volume, or `-1` on error.
* `int sd_mkdir(const char *path)`
  * **Behavior:** Creates a new directory at `path`. Returns `0` on success or `-1` on error.
* `int sd_rmdir(const char *path)`
  * **Behavior:** Removes an empty directory at `path`. Returns `0` on success or `-1` on error.
* `int sd_chdir(const char *path)`
  * **Behavior:** Changes the current working directory to `path`. Returns `0` on success or `-1` on error.
* `int sd_getcwd(char *buf, unsigned int size)`
  * **Behavior:** Copies the current working directory path into `buf` (up to `size` bytes). Returns `0` on success or `-1` on error.
* `int sd_opendir(const char *path)`
  * **Behavior:** Opens the directory at `path` for enumeration. Returns `0` on success or `-1` on error.
* `int sd_readdir(sd_dirent_t *entry)`
  * **Behavior:** Reads the next directory entry into `*entry`. Returns `1` if an entry was read, or `0` when no more entries remain (or on end of directory).
* `int sd_closedir(void)`
  * **Behavior:** Closes an open directory handle. Returns `0` on success or `-1` on error.

---

## 4. Real-Time Clock API (`rtc.h`)

Provides structure definitions and functions for reading and setting the real-time clock.

### Data Structure

* `typedef struct neo_rtc_t`
  * `uint8_t second` — Seconds (`0..59`)
  * `uint8_t minute` — Minutes (`0..59`)
  * `uint8_t hour` — Hours in 24-hour format (`0..23`)
  * `uint8_t day` — Day of week (`1..7`)
  * `uint8_t date` — Day of month (`1..31`)
  * `uint8_t month` — Month (`1..12`)
  * `uint8_t year` — Two-digit year offset representing `2000..2099` (`0..99`)

### Functions

* `int neo_rtc_get(neo_rtc_t *dt)`
  * **Behavior:** Reads the current date and time from the RTC into `*dt`. Returns `0` on success or a negative error code on failure.
* `int neo_rtc_set(const neo_rtc_t *dt)`
  * **Behavior:** Programs the RTC with the date and time values in `*dt`. Returns `0` on success or a negative error code on failure.

---

## 5. Hardware I/O Registers (`via.h`)

Defines `volatile uint8_t __far *` dereference macros for memory-mapped hardware registers in Bank `$00`.

### Bank `$00` System & Keyboard Registers

* `NEO_CONFIG_REG_1` (`$00:A000`) — System configuration register 1.
* `NEO_CONFIG_REG_2` (`$00:A040`) — System configuration register 2.
* `NEO_KBD_READ` (`$00:A080`) — Matrix keyboard input register.

### 65C22 Versatile Interface Adapter (`$00:A800–$00:A80F`)

* `VIA_DRB` (`$00:A800`) — Port B data register (Input/Output Register B).
* `VIA_DRAH` (`$00:A801`) — Port A data register with handshake (`IRA`/`ORA` with CA1/CA2 handshake).
* `VIA_DDRB` (`$00:A802`) — Port B data direction register (`0` = input, `1` = output).
* `VIA_DDRA` (`$00:A803`) — Port A data direction register (`0` = input, `1` = output).
* `VIA_T1CL` (`$00:A804`) — Timer 1 counter low byte (read) / latches low byte (write).
* `VIA_T1CH` (`$00:A805`) — Timer 1 counter high byte.
* `VIA_T1LL` (`$00:A806`) — Timer 1 low-order latch.
* `VIA_T1LH` (`$00:A807`) — Timer 1 high-order latch.
* `VIA_T2CL` (`$00:A808`) — Timer 2 low-order counter/latch.
* `VIA_T2CH` (`$00:A809`) — Timer 2 high-order counter.
* `VIA_SR` (`$00:A80A`) — Serial shift register.
* `VIA_ACR` (`$00:A80B`) — Auxiliary control register (timer modes, shift register mode, latching).
* `VIA_PCR` (`$00:A80C`) — Peripheral control register (CA1/CA2/CB1/CB2 interrupt/control modes).
* `VIA_IFR` (`$00:A80D`) — Interrupt flag register.
* `VIA_IER` (`$00:A80E`) — Interrupt enable register.
* `VIA_DRA` (`$00:A80F`) — Port A data register without handshake.

### XR16M752 DUART Channel A (`$00:A900–$00:A905`)

* `UART_A_THR_RHR` (`$00:A900`) — Transmitter Holding Register (write) / Receive Holding Register (read) for DUART Channel A.
* `UART_A_LSR` (`$00:A905`) — Line Status Register for DUART Channel A.

---

## 6. Shared Flash Math ROM API (`math32.h`)

Declares C bindings to the Shared Flash Math ROM (`$25:0000`, backed by `Math_ROM.raw` and the `$00:1000–$00:105F` Math Direct Page / `$00:1020–$00:1033` register block) for 32-bit signed integer arithmetic and IEEE-754 single-precision (`float`) math.

### 32-Bit Signed Integer Functions

* `int32_t neo_i32_neg(int32_t a)` — Returns negated 32-bit value `-a`.
* `int32_t neo_i32_mul(int32_t a, int32_t b)` — Returns 32-bit product `a * b`.
* `int32_t neo_i32_div(int32_t a, int32_t b)` — Returns signed 32-bit quotient `a / b`.
* `int32_t neo_i32_mod(int32_t a, int32_t b)` — Returns signed 32-bit remainder `a % b`.
* `int32_t neo_i32_pow(int32_t base, int32_t exp)` — Raises `base` to integer exponent `exp`.
* `int neo_i32_cmp(int32_t a, int32_t b)` — Compares `a` and `b`, returning `< 0` if `a < b`, `0` if `a == b`, or `> 0` if `a > b`.

### IEEE-754 Single-Precision Conversions & Arithmetic

* `float neo_i32_to_f32(int32_t a)` — Converts signed 32-bit integer `a` to IEEE-754 `float`.
* `int32_t neo_f32_to_i32(float a)` — Converts IEEE-754 `float` `a` to signed `int32_t`.
* `float neo_faddf(float a, float b)` — Returns `a + b`.
* `float neo_fsubf(float a, float b)` — Returns `a - b`.
* `float neo_fmulf(float a, float b)` — Returns `a * b`.
* `float neo_fdivf(float a, float b)` — Returns `a / b`.
* `int neo_fcmpf(float a, float b)` — Compares `float` values `a` and `b`, returning `< 0` if `a < b`, `0` if `a == b`, or `> 0` if `a > b`.

### Roots, Powers & Transcendental Functions

* `float neo_sqrtf(float x)` — Computes the square root of `x`.
* `float neo_fpowif(float base, int32_t exp)` — Raises `float` `base` to 32-bit integer power `exp`.
* `float neo_sinf(float x)` — Computes sine of `x` (in radians).
* `float neo_cosf(float x)` — Computes cosine of `x` (in radians).
* `float neo_tanf(float x)` — Computes tangent of `x` (in radians).
* `float neo_expf(float x)` — Computes natural exponential $e^x$.
* `float neo_logf(float x)` — Computes natural logarithm $\ln(x)$.
* `float neo_log10f(float x)` — Computes base-10 logarithm $\log_{10}(x)$.
* `float neo_atanf(float x)` — Computes principal arc tangent $\arctan(x)$ in radians.
* `float neo_atan2f(float y, float x)` — Computes four-quadrant arc tangent $\arctan2(y, x)$ in radians.

---

## 7. Assembler Model & Control-Flow Macros (`macros.h`)

When `__CALYPSI_ASSEMBLER__` is defined, `macros.h` provides code-model-aware control-flow macros and emits `.rtmodel` metadata directives:

* **Section Macro:** `libcode` expands to `code` under `__CALYPSI_CODE_MODEL_SMALL__`, and `farcode` under compact/large code models.
* **Control-Flow Macros:**
  * `call dest` — Emits `jsr dest` in small code model, or `jsl long:dest` in compact/large code models.
  * `return` — Emits `rts` in small code model, or `rtl` in compact/large code models.
  * `jump dest` — Emits `jmp dest` in small code model, or `jmp long:dest` in compact/large code models.
* **Model Directives:** Emits `.rtmodel dataModel,...` (`"small"`, `"medium"`, `"large"`, or `"huge"`) and `.rtmodel codeModel,...` (`"small"`, `"compact"`, or `"large"`).