# MicroPython on AIM-65 NEO — `machine` Module Design Specification

| | |
|---|---|
| **Status** | Active implementation (F1/F2/M0–M6 complete) |
| **Scope** | `machine` module, `mphalport`, timebase, VFS, float strategy |
| **Target** | W65C816S, native 16-bit, PGZ application under SD-DOS |
| **Toolchain** | Calypsi 65816, `--code-model=large --data-model=large --hosted --cstartup=aim65neo` |
| **Companion docs** | `AIM_65_NEO_monitor_API_guide.md`, `IRQ_Handler.md`, `Math_ROM/Math-ROM Dev Guide.md` |

Status markers used throughout: **DECIDED** · **OPEN** · **DEFERRED** · **REJECTED**

---

## 1. Goals and non-goals

### 1.1 Goals

- Provide a `machine` module that is **honest about the hardware** and as close
  to upstream MicroPython semantics as the platform allows.
- Keep student code **portable** to other MicroPython boards where possible.
- Preserve the monitor's debugging facilities — variable clock, single-step,
  memory examine — which are the platform's most valuable teaching features.
- Fail loudly rather than silently when a requested operation is unsupported.

### 1.2 Non-goals

- Owning the machine. MicroPython is a guest, not the firmware.
- IEEE-754 gradual underflow (subnormals) or ties-to-even rounding (MathROM uses Flush-To-Zero and round-to-nearest without a sticky bit).
- SMP, threading, power management, or a preemptive scheduler.
- Exposing every hardware register through `machine`. Board-specific facilities
  belong in a separate `neo` module.

---

## 2. Architectural decision: borrow, do not own

**DECIDED.** MicroPython is a **PGZ application** launched by SD-DOS `RUN`,
executing in native 16-bit mode (`E=0, M=0, X=0`), entry at `$02:0000`.

### 2.1 Consequences

| Area | Consequence |
|---|---|
| Peripherals | SD, RTC, UART accessed through the monitor's `$00FFxx` far API, not reimplemented |
| Vectors | MicroPython does not own CPU vectors. Any hook must chain and be restored |
| SD-DOS state | Must be preserved. `SD_RUN_SP` / `SD_RUN_DP` are saved by the loader |
| Exit | Normal exit is `RTL` with an 8-bit exit code in `A` |
| Flash cost | Irrelevant — code is loaded into RAM. **RAM is the budget** |
| Monitor | Remains available underneath; single-step and slow clock keep working |

### 2.2 Three distinct exits — do not conflate them

| Operation | Behaviour |
|---|---|
| `machine.soft_reset()` | Re-initialise the MicroPython VM. Stay inside the application |
| `neo.exit(code)` | Clean teardown, then `RTL` back to SD-DOS |
| `neo.monitor()` | `CALYPSI_WARM_START` (`$00FF00`). One way, no return |

**`machine.reset()` must be a soft reset, not `CALYPSI_WARM_START`.** Warm-starting
from a PGZ abandons the loader's saved `SP`/`DP` and drops the user to a monitor
prompt with no path back into the application.

### 2.3 Rejected alternative

**REJECTED — bare-metal firmware.** Would require reimplementing SD, RTC, UART,
and the single-step/NMI machinery, for no benefit to the teaching goal. The
monitor API is already clean and complete.

---

## 3. Memory model and ownership

### 3.1 Bank `$00` — the contested bank

| Range | Owner | Available to MicroPython |
|---|---|---|
| `$0000–$00CF` | Monitor zero-page variables | No |
| `$00D0–$00FF` | Reserved | No |
| `$0100–$01FF` | Monitor hardware stack (`SH=$01`) | No |
| `$0200–$02FF` | C DirectPage (`D=$0200`), `registers`/`ztiny`/`tiny` | C runtime only |
| `$0300–$0FFF` | C hardware stack (`LoStack`, `$0D00`) | C runtime only |
| **`$1000–$10FF`** | **Math ROM scratch (`$1000–$105F` active; `$1000–$10FF` guard-rail window)** | **No** |
| `$1100–$11FF` | C SDK ISR DirectPage (`libaim65neo.a` `irq_api.s`; unused by MicroPython's asm ISR) | Yes (MicroPython) |
| `$1200–$9FFF` | Free (~35.75 KB) | Yes |
| `$A000–$AFFF` | Hardware I/O — **not mirrored into banks `$01–$27`** | Via `__far` only |
| `$A400–$A4FF` | Monitor system RAM, hook vectors (`IRQV4_FAR` at `$A4EA–$A4EC`) | No |
| `$A880–$A8FF` | Relocated AIM page-1 variables | No |
| `$E000–$FFFF` | Monitor shadow SRAM, `MON_WP` protected | No (hardware enforced) |

### 3.2 Other banks

| Bank | Role | Notes |
|---|---|---|
| `$01` | `NearRAM` — `near`/`cnear`/`znear`, pointed to by `DBR` | |
| `$02` | Application entry (`$020000`) + remainder | Code section anchored at `$020000` |
| `$03` | C dynamic heap, block size `$F000` (60 KB) | Used by `malloc`, not by MicroPython's GC |
| `$04–$1E` | Extended user RAM (~1.7 MB) | **MicroPython GC arena lives here** |
| `$1F` | SD-DOS BSS | Reserved — never touch |
| `$20` | Flash: monitor `$E000–$FFFF`, SD-DOS, Editor | 512 KB SST39VF040 total |
| `$25` | Math ROM | Read-only |

Total RAM: 32 banks × 64 KB = 2 MB, confirmed by `CALYPSI_SYS_INFO` returning `A=$0020`.

### 3.3 The DirectPage question — resolved

An earlier review flagged a collision between the C DirectPage (`$0200–$02FF`)
and the Math ROM register block, based on the `math32.h` comment placing it at
`$00:0220`.

**That comment is stale.** The Math ROM ABI contract specifies `DPR=$1000`, and
every `DP_*` offset resolves to `$00:1000+offset`. There is **no overlap**.

**DECIDED:** leave the linker configuration's DirectPage definition unchanged.
Reserve `$00:1000–$00:10FF` for the Math ROM. Correct the header comment.

**RESOLVED:** Math ROM's active scratch window is strictly `$00:1000–$00:105F`
(96 bytes across all core and transcendental routines). Keeping `$00:1000–$00:10FF`
as the debug guard-rail range leaves generous headroom.

### 3.4 Direct-page hazard during math calls

The Bank `$25` ABI trampolines (`$25:0100–$25:023F`) already switch and restore
`D` internally (`PHP` / `REP #$38` / `PHD` / `PEA $1000` / `PLD` … `PLD` / `PLP` /
`RTL`), so C wrappers never touch `D`. However, **while a Math ROM call is in
flight (`D=$1000`), a C-language ISR would still write its direct-page variables
into the Math ROM register file**, corrupting the computation.

**DECIDED:** any interrupt handler installed by MicroPython must either be pure
assembly that never references `D`, or must explicitly save/set/restore `D`.

---

## 4. Object representation and port configuration

### 4.1 Decisions

| Setting | Value | Rationale |
|---|---|---|
| `MICROPY_OBJ_REPR` | `A` (32-bit words) / `B` tagged pointers | 24-bit addresses fit; tagged pointers require **4-byte alignment** (`aligned(4)`) so concrete object pointers never collide with `0b10` QSTR/immediate tags |
| `mp_int_t` / `mp_uint_t` | 32-bit (`long`) | Required by 32-bit object words; `int` is 16-bit on this target |
| `MICROPY_LONGINT_IMPL` | `MPZ` | Arbitrary precision beyond 31 bits |
| `MICROPY_FLOAT_IMPL` | `FLOAT` (32-bit) | Matches Math ROM; also MicroPython's normal width |
| `MICROPY_ENABLE_GC` | `1` | |
| `MICROPY_STACK_CHECK` | `1` | C stack is only `$0D00` bytes |
| `MICROPY_PY_MACHINE_MEMX` | `1` | Exposes `mem8`, `mem16`, `mem32` via upstream `extmod/modmachine.c` |
| `MICROPY_PY_MACHINE_SIGNAL` | `1` | Exposes `machine.Signal` via upstream `extmod/machine_signal.c` and `virtpin.c` |
| `MICROPY_PY_MACHINE_PIN_MAKE_NEW` | `mp_pin_make_new` | Allows `Signal(pin_args..., invert=...)` to construct `Pin` instances directly |
| `MICROPY_OBJ_BASE_ALIGNMENT` | `__attribute__((aligned(4)))` | Enforces 4-byte alignment on `mp_obj_base_t` and static/const ROM objects |
| `MICROPY_ENABLE_SCHEDULER` | `1` (depth `8`) | Deferred hardware IRQ callback queue for `Pin.irq()` and `Timer`; handlers/args GC-rooted via `MP_REGISTER_ROOT_POINTER` |

Under tagged pointer object representation (`REPR_B`), concrete object pointers
must have `(ptr & 3) == 0` because `(ptr & 1) == 1` denotes small ints and
`(ptr & 3) == 2` denotes QSTRs/immediates. Any ROM object or array element in
`cfar` that lands on an odd byte or `addr % 4 == 2` risks being decoded as a
`str`/QSTR or immediate (for example, triggering `AttributeError: 'str' object has no attribute 'datetime'` if an RTC singleton is misaligned). Therefore,
`MICROPY_OBJ_BASE_ALIGNMENT` is set to `__attribute__((aligned(4)))`, applied to
`machine_mem{8,16,32}_obj`, `machine_rtc_obj`, `neo_pins[19]` (with `machine_pin_obj_t`
padded to 8 bytes), and ROM module definitions, and captured in
`Python/patches/calypsi-518.patch`.

**RESOLVED:** Verified in `PYTHON.PGZ` — `sizeof(void*) == 4` under
`--data-model=large`, 4-byte object alignment is enforced across ROM objects, and
M0–M2 test suites pass in the simulator.

### 4.2 GC arena

**DECIDED:** give MicroPython a **dedicated arena in `$04–$1E`**, not the 60 KB
C heap in bank `$03`. Rationale: explicit sizing, no contention with `malloc`,
and independent growth.

Start at **128 KB (`$04–$05`)**. Grow only after the collector is proven correct
at 24-bit addressing. A 1 MB heap is architecturally possible but GC pass time
at 4–8 MHz would be significant; measure before committing.

### 4.3 Heap pointer locality

**Recommendation:** keep the GC arena within a small number of banks and prefer
near pointers where the compiler allows. Spanning the full 2 MB with far object
pointers costs code size and speed on every object access.

---

## 5. Module surface

### 5.1 What belongs in `machine`

| API | Status | Realisation |
|---|---|---|
| `mem8`, `mem16`, `mem32` | **M0** | 24-bit far access via `MICROPY_PY_MACHINE_MEMX`; guard rails via `MICROPY_MACHINE_MEM_GET_READ/WRITE_ADDR` |
| `soft_reset()` | **M0** | VM re-initialisation |
| `reset()` | **M0** | Alias for soft reset (see §2.2) |
| `freq()` | **M0** | *Read* current clock. Setting it belongs in `neo` |
| `unique_id()` | **M0** | CPLD/ROM ID if available, else fixed bytes — **OPEN** |
| `disable_irq()` / `enable_irq()` | **M0** | Mask/unmask `I`, returning previous state |
| `RTC` | **M0** | Wraps `neo_rtc_get` / `neo_rtc_set` |
| `Pin` | **M1** | VIA Port A (`0..7` / `"PA0".."PA7"`) and Port B (`8..15` / `"PB0".."PB7"`), with `PA6` input-only SD detect |
| `Signal` | **M1** | Upstream `extmod/machine_signal.c` + `virtpin.c` over `Pin` (`invert=True/False`, direct pin-arg construction) |
| `Pin.irq()` | **M2** | VIA `CA2` (`16`), `CB1` (`17`), `CB2` (`18`); `IRQ_FALLING`/`IRQ_RISING`, `IRQV4_FAR` chaining + `mp_sched_schedule()` (§8) |
| `Timer` | **M3** | VIA T2 (`$00:A808–$00:A809`, timed interrupt mode) with 16-bit sub-tick tracking for periods > 16 ms; `ONE_SHOT`/`PERIODIC`, `period`/`freq`/`callback`, `deinit()` |
| `SoftSPI` | **M4 (DONE)** | Bit-bang on free VIA GPIO via `MICROPY_PY_MACHINE_SOFTSPI` + `port/machine_spi_neo.c` (§5.4) |
| `I2C` | **M4 (DONE)** | `I2C(0)` via SC18IM704 bridge on UART Channel B (`port/machine_i2c_neo.c`) (§5.5) |
| `UART` | **M5 (DONE)** | XR68M752 Channel B (`$00:A908–$00:A90F`, 9600 8N1, no HW flow control); Channel A is the REPL (§5.6) |
| `PWM` | **DEFERRED** | Software or external chip; no hardware PWM known |
| `ADC` | **REJECTED** | None on the CPU. External devices belong behind `I2C`/`SPI` |
| `WDT` | **DEFERRED** | No watchdog identified in the CPLD |
| `lightsleep()` / `deepsleep()` | **REJECTED** | No power-management unit |
| `SDCard` | **REJECTED** | Storage is already a filesystem via SD-DOS |

### 5.1.1 Upstream `extmod/modmachine.c` Integration

Compile `Python/micropython/extmod/modmachine.c`, `machine_mem.c`,
`virtpin.c`, `machine_signal.c`, and `modtime.c` unmodified and attach the
port implementations via `#define MICROPY_PY_MACHINE_INCLUDEFILE "modmachine_neo.c"`
and `#define MICROPY_PY_TIME_INCLUDEFILE "modtime_neo.c"` (named `*_neo.c` so
they do not shadow upstream `extmod/` files on `-Iport`):

**M0, M1 & M2 Implementation File Map:**
- `Python/port/modmachine_neo.c` — `mem8/16/32` 24-bit guard rails (`neo_mem_get_read/write_addr`),
  `freq([hz])` (reads `CPLD_SHADOW` `$00:A482` bit 3 for 1 Hz mode; default 4 MHz nominal),
  `unique_id()` (`b"AIM65NEO"`), `RTC` (`neo_rtc_get/set`, `DAY 1..7` ↔ weekday `0..6`), `idle()`, `reset()`.
- `Python/port/machine_pin.c` — 65C22 VIA `Pin` driver for Port A (`0..7` / `"PA0".."PA7"`,
  `DRA` at `$00:A80F`, `DDRA` at `$00:A803`), Port B (`8..15` / `"PB0".."PB7"`,
  `DRB` at `$00:A800`, `DDRB` at `$00:A802`), and IRQ control lines `CA2` (`16`),
  `CB1` (`17`), `CB2` (`18`). Enforces `PA6` (`Pin(6)` / `"PA6"`) as input-only
  SD Card Detect; supports `init()`, `value()`, `on()`, `off()`, `toggle()`,
  callable `pin([v])`, `irq(handler=None, trigger=Pin.IRQ_FALLING)`, and `mp_pin_p_t`.
- `Python/port/via_irq_isr.s` & `Python/port/via_irq_neo.c/.h` — Native 65C816
  `IRQV4_FAR` (`$00:A4EA`) ISR (`far`/`farcode` sections) with `JML` tail-chaining,
  lazy vector install/teardown, GC-rooted callback slots (`MP_REGISTER_ROOT_POINTER`),
  T2 reload/sub-tick support, and immediate `neo_via_irq_pending` dispatch in
  `MICROPY_VM_HOOK_POLL` plus `mp_handle_pending(true)` draining in `mp_hal_delay_ms()`.
- `Python/port/machine_timer.c` — `machine.Timer` (`Timer(0)` / `Timer(-1)`) on VIA T2
  (`$00:A808–$00:A809`, `ACR` bit 5 = 0). Supports `ONE_SHOT` and `PERIODIC` modes,
  `period` (ms) or `freq` (Hz) configuration, `callback`, `deinit()`, and sub-tick
  chaining for periods exceeding the 16-bit T2 counter range (~16.38 ms at 4 MHz).
- `Python/port/mphalport.c` — Polled VIA T1 timebase (`neo_timebase_init()`, `neo_timebase_poll()`,
  `mp_hal_ticks_ms/us/cpu()`, `mp_hal_delay_ms()`). Configures VIA T1 (`$00:A804–$00:A807`,
  `ACR $00:A80B`, `IER $00:A80E`) in free-run mode with latch `$FFFE` and T1 IRQ disabled;
  polled every 256 bytecodes via `MICROPY_VM_HOOK_LOOP` → `neo_mp_poll_intr()`.
- `Python/port/main.c` — Calls `neo_timebase_init()` on startup/soft reset and `neo_via_irq_deinit()` on soft reset and exit.
- `Python/port/float32_mathrom.s` — `neo_disable_irq` / `neo_enable_irq` atomic helpers.
- `Python/port/mpconfigport.h` & `Python/Makefile` — M0/M1/M2 feature flags
  (`MICROPY_ENABLE_SCHEDULER`, `MICROPY_SCHEDULER_DEPTH`), `Pin` in
  `MICROPY_PY_MACHINE_EXTRA_GLOBALS`, and `EXTMOD_SRC_NAMES` / `PORT_SRC_NAMES`
  (including `via_irq_isr.s` and `via_irq_neo.c`).

Key `extmod` configuration:

- **`MICROPY_PY_MACHINE_MEMX (1)`** enables `mem8`, `mem16`, and `mem32` together.
  Define `MICROPY_MACHINE_MEM_GET_READ_ADDR` and `MICROPY_MACHINE_MEM_GET_WRITE_ADDR`
  (declared in `extmod/modmachine.h`) to enforce 24-bit bounds, bank-wrap checks,
  and debug-build write guard rails without modifying `extmod/machine_mem.c`.
- **`MICROPY_PY_MACHINE_BARE_METAL_FUNCS (0)`** avoids exposing rejected
  `lightsleep()` / `deepsleep()` stubs (which upstream bundles with `freq()` and
  `unique_id()`). Register `freq`, `unique_id`, `RTC`, `Pin`, and `Timer`
  through `MICROPY_PY_MACHINE_EXTRA_GLOBALS`.
- **`MICROPY_PY_MACHINE_SIGNAL (1)` + `MICROPY_PY_MACHINE_PIN_MAKE_NEW (mp_pin_make_new)`**
  enables `machine.Signal` over `machine_pin_type`'s `mp_pin_p_t` protocol and
  `virtpin.c` helpers, supporting both pre-constructed `Pin` instances and direct
  pin-constructor arguments with `invert=True/False`.
- **`machine.soft_reset()`** maps directly to `mp_sys_exit_obj` (`SystemExit`) in
  `extmod/modmachine.c`. `Python/port/main.c` must catch soft reset to re-initialise
  the VM loop, while `neo.exit(code)` tears down and returns via `RTL` to SD-DOS.
- **`MICROPY_PY_MACHINE_RESET (1)`** exposes `reset()` (soft-reset alias) and
  `reset_cause()`; **`MICROPY_PY_MACHINE_DISABLE_IRQ_ENABLE_IRQ (1)`** exposes
  `disable_irq()` / `enable_irq()` backed by `MICROPY_BEGIN/END_ATOMIC_SECTION`.

### 5.2 What belongs in `neo` instead

Everything board-specific, so that `machine` stays portable and upstream
documentation remains useful:

- `neo.slow_mode([enable])`, `neo.step_mode([enable])`, `neo.brk_trap([enable])`, `neo.config2()` — CPLD `CONFIG_REG_2` via atomic `CPLD_SHADOW` (`$00:A482`) read-modify-write
- `neo.sys_info()`, `neo.mem_info()` — RAM bank count, ROM revision, split-heap layout
- `neo.sd_present()`, `neo.sd_media_changed()` — Bank `$1F` SD-DOS media status
- `neo.monitor()`, `neo.exit([code])` — PGZ lifecycle
- `neo.flash_burn()`, `neo.rtc_alarm()` — **DEFERRED** (local display/keyboard are out of scope; console is UART Channel A / USB only)

### 5.3 Device ownership — the rule that prevents corruption

The monitor continues to run underneath MicroPython. It owns the keyboard
scanner and the display. If `machine.Pin` also writes those registers, the two
fight: phantom keypresses and a garbled display.

| Device | Owner | Exposed as |
|---|---|---|
| Keyboard (`KBD_READ`, `$A080`) | Monitor | `neo.keyboard()` |
| Display buffer (`DIBUFF`, `$A438`) | Monitor | `neo.display()` |
| CPLD SD SPI controller (`$A0E0–$A0E4`) | SD-DOS | **Not exposed.** Never touch from Python |
| VIA `PA4` | Onboard LED | `machine.Pin` (`IN`/`OUT`) |
| VIA `PA6` | SD card detect (`1`=present, `0`=absent) | `machine.Pin` (**`Pin.IN` only**; reads via offset `$0F`) |
| VIA `PA7` | Onboard mechanical switch (`0`/`1`) | `machine.Pin` (`IN`) |
| VIA `PA0–PA3`, `PA5` | Free user GPIO | `machine.Pin` (`IN`/`OUT`) |
| VIA `CA1` | SD hot-swap IRQ (handled by `IRQV3`; non-`CA1` IRQs chain via `IRQV4_FAR`) | **Not a user `Pin.irq()`** |
| VIA `PB0–PB7` | Free user GPIO | `machine.Pin` (`IN`/`OUT`) |
| VIA `CA2`, `CB1`, `CB2` | Free handshake / IRQ lines | `machine.Pin.irq()` (M2) |
| VIA T1 | MicroPython timebase (free when Go is not running) | Internal; not a `Pin` |
| VIA T2 | Free (free when Go is not running) | `machine.Timer` (M3) |
| Teensy window (`$A840–$A87F`) | **OPEN** | Protocol undocumented |

**DECIDED:** `Pin` must reject pins it does not own with a clear error naming
the owner. A `ValueError("PA6 is reserved for SD Card Detect")` is far better
teaching than silent misbehaviour.

**RESOLVED:** All of VIA Port A (`PA0–PA7`, with `PA4` = LED, `PA7` = switch,
and `PA6` = read-only SD card detect) and Port B (`PB0–PB7`, `CA2`, `CB1`, `CB2`) are
available to `machine.Pin`. Only `CA1` (SD hot-swap IRQ) is reserved by the
Monitor.

### 5.4 `SoftSPI` (M4 — DONE)

The CPLD SPI controller at `$00:A0E0–$00:A0E4` is SD-dedicated and owned by SD-DOS.
External SPI peripherals (74HC595 shift registers, ADCs, displays, SPI sensors)
are driven via **bit-banged `machine.SoftSPI`** on free VIA Port A/B GPIO pins:

- Enabled via `MICROPY_PY_MACHINE_SOFTSPI (1)` (`drivers/bus/softspi.c` + zero-patch wrapper `Python/port/machine_spi_neo.c` around `extmod/machine_spi.c` fixing the 16-bit `int` variadic `baudrate=%lu` print format), bound to M1 `machine.Pin` via `neo_hal_pin_*` helpers.
- Exposes `SoftSPI(baudrate=..., polarity=0, phase=0, bits=8, firstbit=MSB, sck=..., mosi=..., miso=...)` with `init()`, `read()`, `readinto()`, `write()`, and `write_readinto()`.
- Verified in `tests/test_python_machine_m4.py` (validation/`repr`, all 4 SPI modes + MSB/LSB loopback, and virtual 74HC595 shift register on VIA GPIO).

### 5.5 Bridged `I2C` (M4 — DONE)

I²C is provided by an **SC18IM704 UART-to-I²C bridge** connected to XR68M752 UART Channel B
(`$00:A908–$00:A90F`, initialized by ROM to 9600 8N1, no HW flow control, 7.3728 MHz crystal).
Known bus devices: DS3231M RTC at `0x68`, RP2040 at `0x03`, plus an external I²C display/sensor connector.

- Implemented in `Python/port/machine_i2c_neo.c` (`MICROPY_PY_MACHINE_I2C (1)`, `MICROPY_PY_MACHINE_I2C_TRANSFER_WRITE1 (1)`), translating `scan()`, `readfrom()`, `writeto()`, `readfrom_mem()`, and `writeto_mem()` into SC18IM704 `S`/`P` frames (including atomic Repeated-Start for `readfrom_mem()`), `I2CClkL`/`I2CClkH` frequency programming, and `I2CStat` (`0x0A`) NACK→`OSError(ENODEV)` reporting.
- Verified in `tests/test_python_machine_m4.py` (`scan()`, `ENODEV` on NACK, DS3231M RTC reads at `0x68`, virtual memory device at `0x3C`, and 100/400 kHz `init()`).

### 5.6 `UART` constraint (M5 — DONE)

XR68M752 DUART (7.3728 MHz crystal). Channel A (`$00:A900–$00:A907`, HW RTS/CTS) is the console/REPL — **do not repurpose**.
Channel B (`$00:A908–$00:A90F`, 9600 8N1, no HW flow control, polled LSR) is wired to the SC18IM704 I²C bridge and shared with Monitor RTC routines.

### 5.7 `Pin` implementation requirements

The 65C22 has no bit-set/bit-clear register, so every single-pin write is a
read-modify-write on a whole port. Key requirements:

1. **Avoid CA1/CA2 handshake side effects on Port A reads** by reading `VIA_DRA`
   (`$00:A80F`) and `VIA_DRB` (`$00:A800`), with direction controlled via
   `VIA_DDRA` (`$00:A803`) and `VIA_DDRB` (`$00:A802`).
2. **Preload output state before enabling `Pin.OUT`** when a `value` is given so
   switching direction does not emit a transient glitch.
3. **Keep `machine_pin_obj_t` 8 bytes (even/4-byte multiple)** and apply
   `MICROPY_OBJ_BASE_ALIGNMENT` to `neo_pins[19]` so every pin singleton is
   4-byte aligned under `MICROPY_OBJ_REPR_B`.

---

## 6. Timebase design

This was the most contested area. The decision record is preserved because the
reasoning matters more than the outcome.

### 6.1 Requirement

MicroPython needs a **monotonic 32-bit millisecond counter** for
`time.ticks_ms()`, `time.sleep_ms()`, `ticks_diff()`, and internal timeouts.

### 6.2 Why 16 bits is insufficient

VIA T1 is a 16-bit down-counter clocked by PHI2. Maximum period is 65 536 cycles
(latch `$FFFE`, since period = latch + 2).

| Clock | Wrap period |
|---|---|
| 4 MHz | **16.384 ms** |
| 8 MHz | 8.192 ms |
| 1 Hz | ~18.2 hours |

Compare against what the labs need:

| Operation | Duration | Wraps @ 4 MHz |
|---|---|---|
| Debounce `sleep_ms(20)` | 20 ms | 1.2 |
| Blink `sleep_ms(200)` | 200 ms | 12 |
| Blink period | 1000 ms | 61 |
| `time.sleep(1)` | 1000 ms | 61 |

**Even the simplest lab exceeds one wrap.** A raw 16-bit reading cannot
distinguish 20 ms from 36.4 ms from 52.8 ms.

### 6.3 Why `ticks_diff()` does not rescue us

`py/modtime.c` computes `TICKS_PERIOD = 1 << (8*sizeof(mp_uint_t) - 1)`, i.e.
2³¹ on a 32-bit `mp_uint_t`. Handing it a counter that wraps at 65 536 while it
assumes 2³² produces wrong results across every wrap. The counter must be
widened **before** MicroPython sees it.

### 6.4 Mechanism: delta accumulation, not wrap counting

**DECIDED.** Configure T1 for maximum period, free-run, PB7 output disabled,
**interrupt disabled**. Poll the counter and accumulate the unsigned 16-bit
delta into a 32-bit accumulator. The wrap is absorbed by modular subtraction —
no wrap flag, no IFR inspection, no interrupt.

**The only requirement is a poll gap under 65 536 PHI2 cycles.**

Poll sites:

| Site | Coverage |
|---|---|
| `MICROPY_VM_HOOK_LOOP` | Every bytecode dispatch — ~1000× inside budget during Python execution |
| `mp_hal_stdin_rx_chr` idle loop | Where the REPL spends most of its life |
| Around `gc_collect()` | Explicit |
| Around `sd_read_block()` / `sd_write_block()` | Explicit |
| Around any other blocking C call | Explicit |

Implementation notes (not code):

- Latch `$FFFE` gives a period of exactly 65 536, so modular arithmetic is clean.
- Coherent 16-bit read requires read-high / read-low / re-read-high with retry,
  because the counter runs during the read.
- Reading `T1CL` clears the T1 interrupt flag. Harmless here — the flag is unused.
- Derive milliseconds with a cycle threshold and microseconds with a shift, so
  no division appears on the hot path.

### 6.5 Variable clock — document, do not fake

T1 counts **PHI2**, so this timebase measures **CPU cycles, not wall time**.
At 1 Hz, `time.sleep_ms(500)` genuinely takes ~500 seconds because the whole
machine is four million times slower.

**DECIDED:** expose this honestly.

| Quantity | Domain | Source |
|---|---|---|
| `time.ticks_ms()` / `ticks_us()` | Clock-domain ("milliseconds at the current clock") | T1 |
| `neo.cycles()` | Raw PHI2 cycles | T1 accumulator |
| `time.time()` / `machine.RTC` | **True wall clock** | DS3231M, read on demand |

This is one of the best lessons the board can teach: time inside a computer is
derived from its clock. The user guide must say so explicitly.

### 6.6 Rejected timebase alternatives

| Alternative | Verdict | Reason |
|---|---|---|
| **T1 interrupt** | **REJECTED** | Buys robustness only for long C calls. Still loses ticks during `FLASH_BURN`'s `SEI`. Costs a bank-`$00` stub, `IRQV4` save/restore, an abnormal-exit hole, and perturbs single-step |
| **T1 period = 1 ms, count timeouts** | **REJECTED** | Requires polling every 1 ms instead of every 16.4 ms — 16× tighter. IFR records only one pending timeout. Strictly worse |
| **RTC as timebase** | **REJECTED** | 1 s resolution; each read is an I²C transaction through the bridge. `sleep_ms(200)` impossible |
| **RTC `INT/SQW` interrupt** | **REJECTED** | Square wave gives 0.977 ms resolution vs T1's 0.25 µs (~4000× coarser). At 1 Hz CPU clock a 1.024 kHz IRQ is unserveable. Alarm mode needs an I²C write to clear the flag — impossible in an ISR. Re-introduces all the IRQ complexity |
| **PB7→PB6 jumper, T2 as high word** | **REJECTED** | Genuinely immune to `SEI`, but costs two pins and T2. PB7 *toggles*, so a falling edge occurs only every second timeout; T2 is a *down*-counter needing offset. Not worth a wire |
| **Busy-loop delay** | **REJECTED** | Clock-dependent. A delay calibrated at 4 MHz takes 4000× longer at 1 Hz |

### 6.7 Known limitation: flash burn

`CALYPSI_FLASH_BURN` runs with `SEI` from bank-`$00` shadow SRAM. A 4 KB sector
erase is ~18 ms typical, already exceeding one T1 wrap at 4 MHz. Multi-sector
burns run longer.

**Ticks are irrecoverably lost during flash operations**, with or without an
interrupt. The IFR flag records only "at least one timeout".

**DECIDED:** document it. Optionally, read the RTC before and after a burn to
*detect* that time was lost — the RTC is an absolute reference and cannot drift.

### 6.8 Deferred: RTC alarm as a user feature

`neo.rtc_alarm(callback)` would give wall-clock-accurate periodic events — a
good real-time-clock lab. Requires I²C to clear the flag, so the handler must
defer via `micropython.schedule`. **DEFERRED** to post-M6.

**OPEN:** is `INT/SQW` wired on the NEO, and to what — VIA `CB1`, a CPLD input,
or the CPU `IRQ` line? `CB1` would be the clean case (source identifiable from
`IFR` bit 0 with no I²C).

---

## 7. Filesystem and VFS

### 7.1 What the platform actually provides

**FAT16 with subdirectories.** The legacy flat raw-directory code in
`SD-DOS-Variables.h` is retained for low-level unit tests only.

> **Documentation impact:** the earlier user-guide draft assumed a flat
> filesystem, no directories, and refuse-to-overwrite. That section and its
> datalogger lab must be rewritten.

### 7.2 Hard constraints

| Constraint | Consequence for MicroPython |
|---|---|
| **2 read + 2 write** streams (`NUM_SD_SLOTS 2`, separate bases) | Cap open files at 4; raise `OSError(EMFILE)` beyond |
| `O_RDWR` falls into the *output* branch | `"r+"`, `"w+"`, `"a+"` must raise `ValueError` |
| `sd_open_out` creates/truncates | `"a"` unsupported, or implement as read-modify-rewrite |
| Seek is input-only; output honours only `SEEK_CUR, 0` | `f.seek()` on a write file raises `OSError(ESPIPE)` |
| `SD_CMD_BUF` is one shared 80-byte buffer in bank `$1F` | Paths, seek args, flash params and readdir records all share it. No interleaving |
| `sd_total_clusters()` returns **total**, not free | `os.statvfs()` cannot report free space accurately — **OPEN** |

**Supported modes: `"r"`, `"rb"`, `"w"`, `"wb"` only.** Everything else raises
explicitly rather than silently misbehaving.

### 7.3 Implementation strategy

**DECIDED:** build the VFS **on top of the existing C runtime stubs** rather
than reimplementing slot management. They already perform `sd_set_active_fd()`
sequencing and position tracking, and they are tested.

Use `sd_read_block()` / `sd_write_block()` for bulk transfer — byte-at-a-time
API calls are unnecessary and slow.

### 7.4 Error reporting

The C runtime returns **negative errno** (`-EINVAL`, `-ENOENT`, `-EMFILE`, …),
not `-1` with a separate `errno`. This is better than the far API's bare
carry/`$FFFF` and gives real error granularity. Translate directly to
MicroPython `OSError` with the recovered errno.

Where only the far API is available (`C=1`, `A=$FFFF`), a generic `OSError` is
the ceiling. Accept it.

### 7.5 Directory records

`sd_dirent_t` gives `name[13]` (NUL-terminated `"NAME.EXT"`), `attr`, `cluster`
(16-bit), `size` (32-bit). The raw `CALYPSI_SD_READDIR` record is 18 bytes:
11-byte FAT name + 1 attribute + 2 cluster + 4 size. The C wrapper expands the
name to 13 bytes.

---

## 8. Interrupt policy

Although the timebase does not use interrupts, `Pin.irq()` and `Timer` will.
The rules are recorded here so they are not rediscovered painfully.

### 8.1 The hook (`IRQV4_FAR`)

See `IRQ_Handler.md` for the full architectural specification.

| Property | Value |
|---|---|
| Vector | `IRQV4_FAR` at `$00:A4EA–$00:A4EC` (legacy 16-bit `IRQV4` at `$00:A400` is retired in native mode) |
| Width | **3 bytes (24-bit `[lo, hi, bank]`)** — handlers can live in any SRAM bank (`farcode`) |
| Dispatch | Monitor (`IRQV3`) saves 16-bit `C`/`X`/`Y`/`DPR`/`DBR`, synthesizes a `JSL [IRQV4_FAR]` call, restores registers, and executes `RTI` |
| Reached for | **Any** IRQ that is not VIA `CA1` SD-card-detect |
| Reset default | Initialised by `RSET` to `IRQV4_FAR_DEFAULT` (a single `RTL` terminator) |
| Ownership | Shared chain across applications (Go VM, MicroPython, user code) |
| Obligation | **Must be restored on clean *and* soft-reset exit** |

### 8.2 Tail-chaining protocol

Every installed handler must chain rather than executing `RTI` directly:

1. Under `SEI`, read the current 3-byte vector from `$00:A4EA` and patch a 4-byte `JML` (`$5C lo hi bank`) trampoline in RAM.
2. Write the 24-bit address of the new ISR into `$00:A4EA–$00:A4EC`.
3. Inside the ISR, test and clear only owned hardware flags, latch pending events, and end with `JMP long:chain_jml` so downstream handlers run and the final `IRQV4_FAR_DEFAULT` returns via `RTL` to the Monitor epilogue.

### 8.3 Source discrimination is mandatory

`IRQV4_FAR` is reached for any non-`CA1` IRQ (VIA `CA2`/`CB1`/`CB2`, T1, T2, keyboard, DUART). A handler must test its own source against an explicit enable mask (`neo_via_irq_enabled`) and pass through untouched otherwise.

### 8.4 Register and bank discipline

Because the Monitor prologue/epilogue saves and restores `C`, `X`, `Y`, `DPR`, and `DBR` before/after dispatching `IRQV4_FAR`, user ISRs do not need to manage the `RTI` frame. Handlers should still avoid relying on `DPR`/`DBR` (use `SEP #$20` and `long:` addressing, as in `Python/port/via_irq_isr.s`), and defer Python execution to the VM thread via `mp_sched_schedule()`.

### 8.5 Teardown ordering

Order is critical. Restoring the vector before silencing the source leaves a
pending interrupt firing into a handler that no longer clears it — an infinite
IRQ loop.

**Required sequence:** disable the source → drain the pending flag → restore
the vector.

### 8.6 Known hole: abnormal exit

If the user drops to the monitor via `BRK` or `ESC`, teardown never runs. The
`IRQV4_FAR` chain and `farcode` ISR survive in RAM, so the VIA source keeps
interrupting and single-step is perturbed.

**DECIDED:** document "reset after an aborted Python session". Hooking the `BRK`
path to close this properly is **DEFERRED**.

---

## 9. Floating point and the Math ROM

### 9.1 Decision

**DECIDED — use the Math ROM**, behind the existing `neo_*()` C API.

The "only single precision" objection does not hold: `MICROPY_FLOAT_IMPL_FLOAT`
(32-bit) is what most MicroPython ports ship. The ROM matches the spec, it is
hand-optimised, and it costs no RAM because it lives in flash.

### 9.2 Abstraction rule

Transcendental `<math.h>` overrides in `Python/port/mphalport.c` call the
`libaim65neo.a` `neo_*()` C API, and basic arithmetic (`+`, `-`, `*`, `/`) is
routed through thin Calypsi runtime shims (`_Float32Add`, `_Float32Sub`,
`_Float32Mul`, `_Float32Div`) in `Python/port/float32_mathrom.s` calling the
fixed `$25:0000` jump table. Keeping all Bank `$25` access behind these two
boundaries means a future Teensy 4.1 NE FPU co-processor accelerates all Python
float math with **zero MicroPython core edits**.

### 9.3 IEEE-754 Compliance & Documented Deviations

MathROM (`src/math_rom/fp_opt.s` and `fp_trans.s`) has been updated to full
IEEE-754 special-value compliance:

- **Implemented:** `qNaN` (`$7FC00000`) and `±Inf` propagation across `+`, `-`,
  `*`, `/` (`0/0`, `Inf - Inf`, `0 * Inf`, `Inf / Inf` → `qNaN`); signed-zero
  preservation (`±0.0`); domain guards (`sqrt(<0)`, `log(<0)`, `sin/cos/tan(±Inf)`
  → `qNaN`; `log(±0.0)` → `-Inf`; `exp` overflow → `+Inf`).
- **Documented deviations (accepted):** Flush-To-Zero (FTZ) for subnormal inputs
  and underflowing results, and round-to-nearest without a sticky bit (`<= 1 ULP`
  for core ops & `fsqrt`, `<= 2 ULP` for transcendentals).
- **`math.isnan` / `isinf` / float comparisons:** Handled in C on the bit pattern
  and by Calypsi's `_Float32EQ`/`LT`/`GE` helpers.

### 9.4 Rollout status

| Stage | Scope | Status |
|---|---|---|
| 1 (F1) | `math` transcendentals via `neo_*()` in `Python/port/mphalport.c` | **DONE** |
| 2 (F2) | Calypsi `_Float32Add`/`Sub`/`Mul`/`Div` shims in `Python/port/float32_mathrom.s` | **DONE** |
| 3 | Route 32-bit integer `mul`/`div`/`mod` through `neo_i32_*` | **DEFERRED** |

**Note on `pow`:** the ROM provides `neo_fpowif(float, int32_t)` (integer power
only). General `x ** y` uses `expf(y * logf(x))` via MathROM.

### 9.6 Validation requirement

**DECIDED:** maintain a `NEO_USE_MATH_ROM` build flag so the port can be built
against Calypsi soft-float as a reference. Build both ways and diff bit-exact
results across a corpus.

Classify FTZ and round-half-up differences as **specified** deviations up
front, or the first run produces hundreds of expected diffs and real bugs
drown in them.

### 9.7 Fallback position

If floats prove troublesome, `MICROPY_FLOAT_IMPL_NONE` (integer-only) is a
legitimate M0 target. Several labs work in fixed-point. This de-risks the
initial bring-up without foreclosing stage 1.

---

## 10. Safety and guard rails

### 10.1 Memory access

`mem8` / `mem16` / `mem32` route address validation through
`MICROPY_MACHINE_MEM_GET_READ_ADDR` and `MICROPY_MACHINE_MEM_GET_WRITE_ADDR`
(`extmod/modmachine.h`). In **debug builds**, refuse writes to system-owned
ranges and raise `ValueError` naming the owner, converting crashes into
teachable exceptions.

| Range | Write policy |
|---|---|
| `$00:0000–00FF` | Refuse — monitor ZP + reserved |
| `$00:0100–01FF` | Refuse — monitor stack |
| `$00:0200–02FF` | Refuse — C direct page |
| `$00:0300–0FFF` | Refuse — C stack |
| `$00:1000–10FF` | Refuse — Math ROM register file |
| `$00:A400–A4FF` | Refuse — monitor RAM and hook vectors (`IRQV4_FAR` at `$00:A4EA`) |
| `$00:E000–FFFF` | Refuse — shadow SRAM (also hardware protected) |
| `$1F:xxxx` | Refuse — SD-DOS BSS |
| `$00:A000–AFFF` | Warn — I/O, side effects on read |
| `$04–$1E` | Allow |

Reads should additionally warn on locations with **read side effects** —
VIA `T1CL` clears the timer flag, `ORA` clears handshake flags, `KBD_READ`
clears the keyboard IRQ. A student poking those will perturb the system.

### 10.2 Address validation

- Reject addresses above 24 bits.
- Reject 16-bit accesses at offset `$FFFF` — absolute-long indexed addressing
  wraps within the bank on the 65C816.

### 10.3 Electrical

The board is **3.3 V**. Unless a pin is documented as 5 V tolerant, assume it
is not. Per-pin and per-port current limits must appear in the user guide's
pin-map appendix, generated from the same table the `Pin` driver uses so they
cannot diverge.

---

## 11. Console HAL

Fully determined by `monitor.h`. Mappings:

| MicroPython | Platform |
|---|---|
| `mp_hal_stdout_tx_strn` | `uart_putc`, with LF→CRLF translation |
| `mp_hal_stdin_rx_chr` | `uart_poll` in a loop, yielding via the VM hook |
| Ctrl-C detection | Received byte `0x03` → `mp_keyboard_interrupt()` |
| Cursor / erase helpers | `uart_putc` of BS and space |
| `mp_hal_ticks_ms` / `_us` | Timebase (§6) |
| `mp_hal_delay_ms` | Timebase poll loop with VM hook |

`uart_puts` already performs LF→CRLF, so the HAL should use `uart_putc` and do
its own translation to avoid doubling.

---

## 12. Lifecycle

### 12.1 Initialisation order

1. Establish heap arena and initialise GC
2. Initialise timebase (T1 free-run, **interrupt disabled**)
3. Install console HAL
4. Register modules
5. Install any IRQ hooks — **save the previous vector first, enable the source last**

### 12.2 Teardown order

1. Disable interrupt sources
2. Drain pending flags
3. Restore saved vectors
4. Close open SD streams
5. Final GC / heap release
6. `RTL` with exit code

Teardown must run on **every** exit path: normal return, `sys.exit()`, and the
fatal-error handler. §8.6 records the one path that cannot be covered.

---

## 13. Testing strategy

| Level | Approach |
|---|---|
| Unit | Upstream `tests/` suite plus `tests/test_python_machine_m0.py`, `m1.py`, and `m2.py` via `pytest` / `run-tests.py` |
| Memory | Hex-dump known ROM regions; verify the reset vector by hand against the vector table |
| Timebase | Verify wrap handling by forcing a poll gap; compare elapsed counts against a logic analyser |
| Filesystem | Fill the file-slot table and confirm `EMFILE`; confirm unsupported modes raise |
| Float | Bit-exact corpus, ROM vs soft-float reference (§9.6) |
| Guard rails | Confirm each refused range raises rather than crashing |
| **Hardware-in-the-loop** | **Use the variable clock.** Run a `Pin` write at 1 Hz and observe the read-modify-write on a logic analyser. Cross-check the port register with the monitor's memory examine |

The last row is the platform's unique advantage and should be exercised
deliberately, not incidentally.

---

## 14. Milestones

| | Deliverable | Student-visible result |
|---|---|---|
| **F1** | **DONE** — `math` module transcendentals via Math ROM (`mphalport.c`) | Transcendentals |
| **F2** | **DONE** — `_Float32Add`/`Sub`/`Mul`/`Div` shims (`float32_mathrom.s`) + IEEE-754 | Fast arithmetic everywhere |
| **M0** | **DONE** — `extmod/modmachine.c` + `port/modmachine_neo.c` + polled VIA T1 in `mphalport.c`: `mem8/16/32` guard rails, soft reset, `time.ticks_ms/us/cpu`, `RTC`, `freq`, `unique_id`, `disable/enable_irq` | PEEK/POKE, hex dump, `time.sleep`, RTC |
| **M1** | **DONE** — `port/machine_pin.c` + `extmod/machine_signal.c` + `extmod/virtpin.c`: `Pin` (`0..15` / `PA0..PB7`), `PA6` SD-detect guard rail, 4-byte ROM alignment (`aligned(4)`), `Signal`, verified by `tests/test_python_machine_m1.py` | Button, binary counter, debounce, inverted signals |
| **M2** | **DONE** — `port/via_irq_isr.s` + `port/via_irq_neo.c` + `Pin.irq()` (`CA2`/`CB1`/`CB2`) on `IRQV4_FAR` (`$00:A4EA`) with `mp_sched_schedule()`, verified by `tests/test_python_machine_m2.py` | Interrupt-driven button, latency lab |
| **M3** | **DONE** — `port/machine_timer.c` + VIA T2 (`$00:A808–$00:A809`) on `IRQV4_FAR` + simulator T2 support (`via_6522.py`), verified by `tests/test_python_machine_m3.py` | One-shot & periodic callbacks |
| **M4** | **DONE** — `SoftSPI` (`port/machine_spi_neo.c` + `drivers/bus/softspi.c`) on free VIA GPIO; `I2C(0)` (`port/machine_i2c_neo.c`) via SC18IM704 UART-B bridge, verified by `tests/test_python_machine_m4.py` | 74HC595, SPI/I²C sensors, DS3231M RTC |
| **M5** | **DONE** — XR68M752 UART Channel B (`$00:A908–$00:A90F`, 9600 8N1, no HW flow control) wired to SC18IM704 bridge | Hardware I²C bridge & auxiliary serial |
| **M6** | **DONE** — `neo` module (`web/docs/NEO.md`): CPLD slow/step/brk control, `sys_info`/`mem_info`, SD media status, `exit`/`monitor` lifecycle | 1 Hz slow-clock & Monitor interop labs |

M0–M5 together provide memory access, timing, RTC, digital I/O, signals, hardware pin interrupts, timers, bit-banged SPI, and bridged I²C over UART Channel B.

---

## 15. Open items

| # | Item | Blocks |
|---|---|---|
| 7 | Free-cluster count for `os.statvfs()` — new API or far-read `FAT_FREE_CLUS_CNT`? | VFS |
| 8 | RTC `INT/SQW` wiring | Deferred alarm feature |
| 9 | Teensy window protocol | `neo` module |

*(Previously open items on `sizeof(void*)` / 24-bit GC, Calypsi `_Float32*` helper
names, Math ROM `$00:1000–$00:105F` scratch bounds, Bank `$25` code layout, and
Math ROM IEEE-754 `NaN`/`Inf`/`±0.0` semantics are now **RESOLVED**.)*

---

## 16. Documentation defects found during review

Unrelated to this design, but each has already caused or could cause confusion:

1. **`math32.h`** — comment says the register block is at `$00:0220`. It is at
   `$00:1000` (`DPR=$1000`). This misled one review into a false collision report.
2. **Math ROM dispatch header** — **FIXED** in `web/docs/Math_ROM/Math-ROM Dev Guide.md`
   (32-byte header at `$25:1000–$25:101F`, 16 entries).
3. **Math ROM section comments** — **FIXED** in `web/docs/Math_ROM/Math-ROM Dev Guide.md`
   (`math_opt_code` starts at `$25:1020`).
4. **`sddos.h`** — `_sd_seek_raw` documented as "Returns 0..255 on success, or
   -1 on EOF". The C runtime uses `== 0` as the success test and the buffer
   carries the new position. The comment appears copied from `sd_read_byte`.
5. **User guide draft** — the filesystem section assumes a flat directory and
   refuse-to-overwrite. The platform is FAT16 with subdirectories and
   truncating open. Requires rewriting.

---

## 17. Summary of principal decisions

| Decision | Rationale |
|---|---|
| PGZ application, borrow the monitor | API already exists; preserves single-step debugging |
| `machine.reset()` = soft reset | Warm start abandons SD-DOS loader state |
| Board specifics in `neo`, not `machine` | Portability and upstream doc validity |
| 32-bit `mp_int_t` + 4-byte object alignment (`aligned(4)`) | 24-bit addresses stay unboxed; concrete objects never collide with `0b10` QSTR/immediate tags |
| Dedicated GC arena in `$04+` | No contention with the 60 KB C heap |
| **Polled T1, no interrupt** | Delta accumulation is sufficient; IRQ buys nothing during `SEI` and costs a vector hook |
| Cycle-domain time, RTC for wall time | Honest about a variable-clock machine |
| RTC IRQ rejected for timebase | Too coarse; unserveable at 1 Hz; reintroduces IRQ complexity |
| VFS on existing stubs, modes `r/rb/w/wb` | Slot management already tested; other modes unsupported by the platform |
| Math ROM adopted, register block hidden in the library | Speed, zero RAM cost, clean hardware co-processor upgrade path |
| Only owned pins exposed as `Pin` (with `PA6` input-only) | Prevents silent corruption of monitor-owned devices and SD card detect |
| Guard rails on memory writes in debug builds | Turns crashes into teachable exceptions |
| 24-bit `IRQV4_FAR` asm ISR + `mp_sched_schedule()` | Re-entrant with C/MathROM; defers Python callbacks safely to VM thread |
