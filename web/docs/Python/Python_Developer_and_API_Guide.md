# MicroPython on AIM-65 NEO — Developer & API Guide

| | |
|---|---|
| **Document version** | 1.1 |
| **Port status** | F1, F2, M0–M6 complete |
| **Target** | WDC W65C816S, native 16-bit (`E=0, M=0, X=0`) |
| **Host** | PGZ application under SD-DOS, entry `$02:0000` |
| **Toolchain** | Calypsi 65816 — `--code-model=large --data-model=large --hosted --cstartup=aim65neo` |
| **Companion docs** | `AIM_65_NEO_monitor_API_guide.md`, `IRQ_Handler.md`, `Math_ROM/Math-ROM Dev Guide.md` |

Status markers: **IMPLEMENTED** · **NEXT** · **PLANNED** · **DEFERRED** · **REJECTED**

---

## 1. Scope and architectural model

### 1.1 The guest model

MicroPython on the NEO is a **guest application, not firmware**. It is loaded by
SD-DOS `RUN` as a PGZ executable and executes in native 16-bit mode. The AIM-65
NEO Monitor remains resident underneath and continues to own the CPU vectors,
the keyboard scanner, the display, and the SD-DOS filesystem.

Consequences that shape every API decision:

| Area | Consequence |
|---|---|
| Peripherals | SD, RTC, UART reached through the monitor's `$00FFxx` far API |
| CPU vectors | Not owned by MicroPython. Hooks must chain and be restored |
| SD-DOS state | `SD_RUN_SP` / `SD_RUN_DP` saved by the loader must be preserved |
| Exit | Normal exit is `RTL` with an 8-bit exit code in `A` |
| Cost model | Code is loaded into RAM — **RAM is the budget**, not flash |
| Debugging | Monitor single-step and slow clock remain available |

### 1.2 Three distinct exits

These are **not** interchangeable:

| Operation | Behaviour |
|---|---|
| `machine.soft_reset()` | Re-initialise the MicroPython VM. Stays inside the application |
| `machine.reset()` | Alias for soft reset |
| `neo.exit(code)` | Clean teardown, then `RTL` to SD-DOS — **IMPLEMENTED (M6)** |
| `neo.monitor()` | `CALYPSI_WARM_START` (`$00FF00`). One way, no return — **IMPLEMENTED (M6)** |

`machine.reset()` is deliberately **not** a hardware reset. Warm-starting from a
PGZ abandons the loader's saved `SP`/`DP` and drops to a monitor prompt with no
path back into the application.

---

## 2. Build integration

### 2.1 Upstream `extmod` reuse

The port compiles these upstream files **unmodified**:

```
extmod/modmachine.c
extmod/machine_mem.c
extmod/machine_signal.c
extmod/virtpin.c
extmod/modtime.c
```

Port implementations attach via include-file macros rather than by forking
upstream sources:

```c
#define MICROPY_PY_MACHINE_INCLUDEFILE "modmachine_neo.c"
#define MICROPY_PY_TIME_INCLUDEFILE    "modtime_neo.c"
```

Files are named `*_neo.c` specifically so they do not shadow upstream
`extmod/` files on the `-Iport` include path.

### 2.2 Port source map

| File | Responsibility |
|---|---|
| `port/modmachine_neo.c` | `mem8/16/32` guard rails, `freq()`, `unique_id()`, `RTC`, `idle()`, `reset()` |
| `port/machine_pin.c` | 65C22 VIA `Pin` driver, Port A/B, IRQ lines CA2/CB1/CB2, `mp_pin_p_t` |
| `port/via_irq_isr.s` | Native 65C816 `IRQV4_FAR` ISR (`far`/`farcode` sections), `JML` tail-chaining |
| `port/via_irq_neo.c/.h` | Vector install/teardown, GC-rooted callback slots, T2 sub-tick support |
| `port/machine_timer.c` | `machine.Timer` on VIA T2 |
| `port/machine_spi_neo.c` | Zero-patch wrapper around `extmod/machine_spi.c` + `drivers/bus/softspi.c` (`SoftSPI`) |
| `port/machine_i2c_neo.c` | Bridged `machine.I2C(0)` via SC18IM704 over UART Channel B |
| `port/modneo.c` | Board-specific `neo` module (CPLD shadow RMW, SD flags, `sys_info`, `mem_info`, `exit`/`monitor`) |
| `port/mphalport.c` | Polled VIA T1 timebase, console HAL, `math` transcendentals via Math ROM |
| `port/float32_mathrom.s` | `_Float32Add/Sub/Mul/Div` shims; `neo_disable_irq`/`neo_enable_irq` |
| `port/main.c` | Startup/soft-reset timebase init, IRQ teardown |
| `port/mpconfigport.h` | Feature flags, `MICROPY_PY_MACHINE_EXTRA_GLOBALS` |
| `Python/patches/calypsi-518.patch` | 4-byte object alignment enforcement |

### 2.3 Key configuration

```c
#define MICROPY_OBJ_REPR                        (MICROPY_OBJ_REPR_B)
#define MICROPY_OBJ_BASE_ALIGNMENT              __attribute__((aligned(4)))
#define MICROPY_LONGINT_IMPL                    (MICROPY_LONGINT_IMPL_MPZ)
#define MICROPY_FLOAT_IMPL                      (MICROPY_FLOAT_IMPL_FLOAT)
#define MICROPY_ENABLE_GC                       (1)
#define MICROPY_STACK_CHECK                     (1)
#define MICROPY_ENABLE_SCHEDULER                (1)
#define MICROPY_SCHEDULER_DEPTH                 (8)

#define MICROPY_PY_MACHINE                      (1)
#define MICROPY_PY_MACHINE_MEMX                 (1)
#define MICROPY_PY_MACHINE_SIGNAL               (1)
#define MICROPY_PY_MACHINE_PIN_MAKE_NEW         mp_pin_make_new
#define MICROPY_PY_MACHINE_SOFTSPI              (1)
#define MICROPY_PY_MACHINE_I2C                  (1)
#define MICROPY_PY_MACHINE_I2C_TRANSFER_WRITE1  (1)
#define MICROPY_GC_SPLIT_HEAP                   (1)
#define MICROPY_PY_MACHINE_RESET                (1)
#define MICROPY_PY_MACHINE_DISABLE_IRQ_ENABLE_IRQ (1)
#define MICROPY_PY_MACHINE_BARE_METAL_FUNCS     (0)

#define MICROPY_MACHINE_MEM_GET_READ_ADDR       neo_mem_get_read_addr
#define MICROPY_MACHINE_MEM_GET_WRITE_ADDR      neo_mem_get_write_addr
```

`MICROPY_PY_MACHINE_BARE_METAL_FUNCS (0)` is deliberate: upstream bundles
`freq()` and `unique_id()` together with the rejected `lightsleep()` /
`deepsleep()`. Disabling it and registering `freq`, `unique_id`, `RTC`, `Pin`,
and `Timer` through `MICROPY_PY_MACHINE_EXTRA_GLOBALS` avoids exposing
power-management stubs the hardware cannot support.

`MICROPY_PY_MACHINE_MEMX (1)` enables `mem8`, `mem16`, **and** `mem32` as a
group — they cannot be enabled individually.

---

## 3. Memory model

### 3.1 Bank `$00` ownership

| Range | Owner | Available to MicroPython |
|---|---|---|
| `$0000–$00CF` | Monitor zero-page variables | No |
| `$00D0–$00FF` | Reserved | No |
| `$0100–$01FF` | Monitor hardware stack (`SH=$01`) | No |
| `$0200–$02FF` | C DirectPage (`D=$0200`) | C runtime only |
| `$0300–$0FFF` | C hardware stack (`LoStack`, `$0D00`) | C runtime only |
| `$1000–$10FF` | Math ROM scratch (`$1000–$105F` active) | No |
| `$1100–$11FF` | C SDK ISR DirectPage (unused by MP's asm ISR) | Yes |
| `$1200–$9FFF` | Free (~35.75 KB) | Yes |
| `$A000–$AFFF` | Hardware I/O — **not mirrored into banks `$01–$27`** | Via `__far` only |
| `$A400–$A4FF` | Monitor system RAM, hook vectors | No |
| `$A880–$A8FF` | Relocated AIM page-1 variables | No |
| `$E000–$FFFF` | Monitor shadow SRAM, `MON_WP` protected | No (hardware enforced) |

### 3.2 Bank allocation

| Bank | Role |
|---|---|
| `$01` | `NearRAM` — `near`/`cnear`/`znear`, pointed to by `DBR` |
| `$02` | Application entry `$020000`; code section anchored here |
| `$03` | C dynamic heap, `$F000` (60 KB) — `malloc`, **not** MicroPython GC |
| `$04–$1E` | Extended user RAM (~1.7 MB) — MicroPython GC arena |
| `$1F` | SD-DOS BSS — reserved |
| `$20` | Flash: monitor `$E000–$FFFF`, SD-DOS, Editor (512 KB SST39VF040) |
| `$25` | Math ROM (read-only) |

Total RAM: 32 banks × 64 KB = **2 MB**, confirmed by `CALYPSI_SYS_INFO`
returning `A=$0020`.

### 3.3 Object representation and alignment

32-bit object words with tagged-pointer representation (`REPR_B`). Small integers
are 30-bit signed (`-536,870,912 .. +536,870,911`) and unboxed, so **24-bit
hardware addresses fit in a small int** —
`mem8[0x20E000]` allocates nothing.

Under tagged pointers, concrete object pointers **must** satisfy
`(ptr & 3) == 0`:

- `(ptr & 1) == 1` denotes a small integer
- `(ptr & 3) == 2` denotes a QSTR or immediate

Any ROM object landing on an odd address or `addr % 4 == 2` will be decoded as
a `str`/QSTR or immediate. The observed failure mode was
`AttributeError: 'str' object has no attribute 'datetime'` from a misaligned RTC
singleton.

`MICROPY_OBJ_BASE_ALIGNMENT` is therefore `__attribute__((aligned(4)))`, applied
to `machine_mem{8,16,32}_obj`, `machine_rtc_obj`, `neo_pins[19]` (with
`machine_pin_obj_t` padded to 8 bytes), and ROM module definitions.

**Verified:** `sizeof(void*) == 4` under `--data-model=large`; 4-byte alignment
enforced across ROM objects; M0–M2 suites pass in the simulator.

### 3.4 GC arena

Dedicated **split GC heap** (`MICROPY_GC_SPLIT_HEAP = 1`) in extended SRAM
banks `$10–$1D` (28 × `0x7FF0`-byte slices ≈ 896 KB). Each slice stays strictly inside one 64 KB bank and below 32,768 bytes
so 16-bit signed `ptrdiff_t` math never overflows. Deliberately separate from
the 60 KB C heap in Bank `$03`.

### 3.5 Direct-page hazard

Bank `$25` ABI trampolines (`$25:0100–$25:023F`) switch and restore `D`
internally, so C wrappers never touch it. However, **while a Math ROM call is in
flight (`D=$1000`), a C-language ISR would write its direct-page variables into
the Math ROM register file**, corrupting the computation.

**Rule:** any ISR installed by MicroPython must either be pure assembly that
never references `D`, or explicitly save/set/restore `D`. The port's
`via_irq_isr.s` follows the former approach.

---

## 4. Feature status matrix

### 4.1 Implemented

| API | Milestone | Notes |
|---|---|---|
| `machine.mem8` / `mem16` / `mem32` | M0 | 24-bit far access + guard rails |
| `machine.soft_reset()` / `reset()` | M0 | VM re-initialisation |
| `machine.reset_cause()` | M0 | |
| `machine.freq()` | M0 | Reads `CPLD_SHADOW` bit 3; 4 MHz nominal / 1 Hz slow |
| `machine.unique_id()` | M0 | Returns `b"AIM65NEO"` |
| `machine.disable_irq()` / `enable_irq()` | M0 | |
| `machine.idle()` | M0 | Yields to timebase poll |
| `machine.RTC` | M0 | DS3231M via `neo_rtc_get/set` |
| `machine.Pin` | M1 | VIA Port A/B, 16 GPIO + 3 IRQ lines |
| `machine.Signal` | M1 | Upstream `machine_signal.c` + `virtpin.c` |
| `machine.Pin.irq()` | M2 | CA2/CB1/CB2 only |
| `machine.Timer` | M3 | VIA T2, one-shot and periodic |
| `time.ticks_ms/us/cpu`, `ticks_diff`, `sleep*` | M0 | Clock-domain, polled T1 |
| `math` transcendentals | F1 | Math ROM via `neo_*()` |
| Float `+ - * /` | F2 | Math ROM via `_Float32*` shims |

### 4.2 Next and planned

| API | Milestone | Notes |
|---|---|---|
| `machine.SoftSPI` | **M4 (IMPLEMENTED)** | Bit-bang on free VIA GPIO (`port/machine_spi_neo.c`) |
| `machine.I2C(0)` | **M4 (IMPLEMENTED)** | Via SC18IM704 UART-B bridge (`port/machine_i2c_neo.c`) |
| `machine.UART` | **M5 (IMPLEMENTED)** | XR68M752 Channel B (`$00:A908–$00:A90F`, 9600 8N1, no HW flow control) |
| `neo` module | **M6 (IMPLEMENTED)** | CPLD slow/step/brk control, `sys_info`/`mem_info`, SD flags, `exit`/`monitor` (`port/modneo.c`) |

### 4.3 Deferred and rejected

| API | Status | Reason |
|---|---|---|
| `machine.PWM` | DEFERRED | No hardware PWM identified |
| `machine.WDT` | DEFERRED | No watchdog identified in CPLD |
| Integer `mul/div/mod` via `neo_i32_*` | DEFERRED | Stage 3 optimisation |
| `neo.rtc_alarm()` | DEFERRED | Needs I²C in ISR path; must defer via scheduler |
| `machine.ADC` | REJECTED | None on the CPU; external devices belong behind I²C/SPI |
| `machine.lightsleep()` / `deepsleep()` | REJECTED | No power-management unit |
| `machine.SDCard` | REJECTED | Storage already a filesystem via SD-DOS |
| IEEE-754 gradual underflow / ties-to-even | REJECTED | Math ROM uses FTZ and round-to-nearest without sticky bit |

---

## 5. `machine` API reference

### 5.1 Memory access

```python
from machine import mem8, mem16, mem32

v = mem8[0x00A80F]          # read one byte
mem8[0x00A800] = 0x55       # write one byte
w = mem16[0x00FFFC]         # read 16 bits, little-endian
d = mem32[0x040000]         # read 32 bits, little-endian
```

Addresses are full 24-bit (`0xBBAAAA`). Access is via Calypsi `__far` pointers;
I/O in `$00:A000–$AFFF` is **not** mirrored into other banks.

Address validation is routed through
`MICROPY_MACHINE_MEM_GET_READ_ADDR` / `..._WRITE_ADDR`, so upstream
`extmod/machine_mem.c` is unmodified.

**Validation rules:**

- Reject addresses above 24 bits
- Reject multi-byte accesses that cross a bank boundary (e.g. 16-bit at offset `$FFFF`) — absolute-long indexed addressing wraps within the bank on the 65C816

**Debug-build write guard rails** raise `ValueError` naming the owner:

| Range | Policy |
|---|---|
| `$00:0000–00FF` | Refuse — monitor ZP + reserved |
| `$00:0100–01FF` | Refuse — monitor stack |
| `$00:0200–02FF` | Refuse — C direct page |
| `$00:0300–0FFF` | Refuse — C stack |
| `$00:1000–10FF` | Refuse — Math ROM register file |
| `$00:A400–A4FF` | Refuse — monitor RAM and hook vectors |
| `$00:E000–FFFF` | Refuse — shadow SRAM (also hardware protected) |
| `$1F:xxxx` | Refuse — SD-DOS BSS |
| `$00:A000–AFFF` | Warn — I/O, read side effects |
| `$04–$1E` | Allow |

⚠️ Guard rails are a **debug-build** feature. Release builds may permit writes
that crash the interpreter.

**Read side effects** — these registers change state when read:

| Register | Effect of reading |
|---|---|
| VIA `T1CL` (`$A804`) | Clears the T1 interrupt flag |
| VIA `DRAH` (`$A801`) | Clears CA1/CA2 handshake flags |
| `KBD_READ` (`$A080`) | Clears the keyboard IRQ |

Use VIA `DRA` (`$A80F`) for Port A reads — it is the no-handshake alias.

### 5.2 Reset and identification

```python
machine.soft_reset()        # re-initialise VM; SystemExit raised internally
machine.reset()             # alias
machine.reset_cause()       # int
machine.unique_id()         # b"AIM65NEO"
```

`soft_reset()` maps to `mp_sys_exit_obj` upstream. `port/main.c` catches it to
re-initialise the VM loop, and calls `neo_timebase_init()` and
`neo_via_irq_deinit()`.

### 5.3 Clock frequency

```python
machine.freq()              # 4000000 or 1
```

Reads `CPLD_SHADOW` (`$00:A482`) bit 3 (`SLOW_MODE_EN`). Returns **1** when slow
mode is engaged, otherwise the **4 MHz nominal** rate.

This is a **nominal** value derived from a configuration bit, not a measured
frequency. Setting the clock is a `neo` module responsibility (M6); until then,
slow mode is entered from the monitor or front panel.

### 5.4 Interrupt masking

```python
state = machine.disable_irq()
# ... critical section ...
machine.enable_irq(state)
```

Backed by `MICROPY_BEGIN_ATOMIC_SECTION` / `MICROPY_END_ATOMIC_SECTION`, which
map to `neo_disable_irq` / `neo_enable_irq` in `port/float32_mathrom.s`.

Keep critical sections short. Extended masking drops VIA events and stalls the
REPL.

### 5.5 Idle

```python
machine.idle()
```

Yields to the timebase poll. Useful in busy-wait loops to keep the tick counter
current.

### 5.6 RTC

```python
from machine import RTC
rtc = RTC()
rtc.datetime()                                  # get
rtc.datetime((2026, 12, 7, 0, 14, 30, 0, 0))    # set
```

Tuple layout: `(year, month, day, weekday, hours, minutes, seconds, subseconds)`.

| Field | Range | Mapping |
|---|---|---|
| `year` | 2000–2099 | DS3231M YEAR is 00–99 |
| `month` | 1–12 | |
| `day` | 1–31 | DS3231M DATE |
| `weekday` | 0–6 | DS3231M DAY is 1–7; `weekday = DAY - 1` |
| `hours` | 0–23 | |
| `minutes` / `seconds` | 0–59 | |
| `subseconds` | 0 | DS3231M has no sub-second register |

The RTC is the **only true wall-clock source** on the platform. Each access is
an I²C transaction through the SC18IM704 bridge, so reads are relatively slow —
do not poll it in a tight loop.

### 5.7 Pin

#### Numbering

| Number | Name | Direction | Function |
|---|---|---|---|
| 0–3 | `PA0`–`PA3` | IN / OUT | Free user GPIO |
| 4 | `PA4` | IN / OUT | **Onboard LED** |
| 5 | `PA5` | IN / OUT | Free user GPIO |
| 6 | `PA6` | **IN only** | **SD card detect** — 1 = present, 0 = absent |
| 7 | `PA7` | IN | **Onboard mechanical switch** |
| 8–15 | `PB0`–`PB7` | IN / OUT | Free user GPIO |
| 16 | CA2 | IRQ | VIA handshake / interrupt line |
| 17 | CB1 | IRQ | VIA handshake / interrupt line |
| 18 | CB2 | IRQ | VIA handshake / interrupt line |

Both integer and string forms are accepted: `Pin(4)` and `Pin("PA4")`.

`Pin(6)` / `"PA6"` is enforced input-only. Attempting `Pin.OUT` raises
`ValueError` naming SD Card Detect as the owner.

VIA `CA1` is **reserved** by the monitor for SD hot-swap and is not exposed.

#### Construction and methods

```python
from machine import Pin

led = Pin(4, Pin.OUT)               # onboard LED
led = Pin("PA4", Pin.OUT, value=0)  # preload state before direction switch

sw  = Pin(7, Pin.IN)                # onboard switch
sd  = Pin(6, Pin.IN)                # card detect, input only

led.value(1)
led.value()                         # -> 1
led.on()
led.off()
led.toggle()
led(0)                              # callable form
led.init(Pin.OUT, value=1)          # reconfigure

sw.value()                          # 0 or 1
sd.value()                          # 1 = card present
```

#### Constants

`Pin.IN`, `Pin.OUT`, `Pin.IRQ_FALLING`, `Pin.IRQ_RISING`.

⚠️ **The 65C22 VIA has no programmable pull-up or pull-down resistors.**
`Pin.PULL_UP` / `Pin.PULL_DOWN` are not supported. Floating inputs read noise —
use external resistors (typically 10 kΩ).

#### Implementation notes

- Port A reads use `VIA_DRA` (`$00:A80F`), the no-handshake alias, to avoid clearing CA1/CA2 flags. Port B reads use `VIA_DRB` (`$00:A800`).
- Direction via `VIA_DDRA` (`$00:A803`) and `VIA_DDRB` (`$00:A802`).
- The 65C22 has no bit-set/bit-clear register, so every single-pin write is a read-modify-write on the whole port.
- When `value` is supplied at construction, output state is preloaded **before** the direction switch, so enabling `Pin.OUT` does not emit a transient glitch.
- `machine_pin_obj_t` is 8 bytes; `neo_pins[19]` carries `aligned(4)` so every singleton satisfies the tagged-pointer alignment rule.

### 5.8 Signal

```python
from machine import Pin, Signal

# Active-low LED: value(1) drives the pin low
led = Signal(Pin(4, Pin.OUT), invert=True)
led.value(1)                # pin goes to 0

# Direct pin-constructor arguments
led = Signal(4, Pin.OUT, invert=True)

# Pre-constructed pin, non-inverted
sw = Signal(Pin(7, Pin.IN), invert=False)
```

Implemented by upstream `extmod/machine_signal.c` + `extmod/virtpin.c` over
`machine_pin_type`'s `mp_pin_p_t` protocol.
`MICROPY_PY_MACHINE_PIN_MAKE_NEW = mp_pin_make_new` enables the direct
pin-argument form.

### 5.9 Pin interrupts

```python
from machine import Pin
btn = Pin(16, Pin.IN)       # CA2
hits = 0

def on_edge(p):
    global hits
    hits += 1

btn.irq(trigger=Pin.IRQ_FALLING, handler=on_edge)
btn.irq(handler=None)       # disable
```

⚠️ **`irq()` is available only on pins 16 (CA2), 17 (CB1), and 18 (CB2).**
Ordinary GPIO 0–15 do **not** support interrupts. Poll them instead.

Triggers: `Pin.IRQ_FALLING`, `Pin.IRQ_RISING`.

Callbacks are deferred to the VM thread via `mp_sched_schedule()`, so they run
outside interrupt context. Scheduler depth is 8; callback slots are GC-rooted
through `MP_REGISTER_ROOT_POINTER`.

### 5.10 Timer

```python
from machine import Timer

t = Timer(0)                # or Timer(-1) — both map to VIA T2
t.init(period=100, mode=Timer.PERIODIC, callback=lambda tim: print("tick"))
t.init(freq=2, mode=Timer.PERIODIC, callback=fn)
t.init(period=500, mode=Timer.ONE_SHOT, callback=fn)
t.deinit()
```

Hardware: VIA T2 counter (`$00:A808–$00:A809`), timed-interrupt mode
(`ACR` bit 5 = 0).

T2 is 16-bit, giving a maximum single interval of ~16.38 ms at 4 MHz. Longer
periods are realised by **sub-tick chaining**: the driver programs a sub-tick
reload and counts down in software until the requested period elapses.

Modes: `Timer.ONE_SHOT`, `Timer.PERIODIC`. Specify either `period` (ms) or
`freq` (Hz). Callbacks are deferred through the same scheduler as `Pin.irq()`.

Only one hardware timer is available to Python. VIA T1 is reserved for the
timebase.

---

## 6. Time and clock domains

### 6.1 Design

VIA T1 runs free-run with latch `$FFFE`, giving a period of exactly 65 536 PHI2
cycles. **The T1 interrupt is disabled.** The counter is polled and the unsigned
16-bit delta accumulated into a 32-bit cycle counter; the wrap is absorbed by
modular subtraction.

Poll sites:

| Site | Coverage |
|---|---|
| `MICROPY_VM_HOOK_LOOP` | Every 256 bytecodes → `neo_mp_poll_intr()` |
| `mp_hal_stdin_rx_chr` idle loop | REPL idle |
| `mp_hal_delay_ms()` | Also drains `mp_handle_pending(true)` |
| Around `gc_collect()`, `sd_read_block()`, `sd_write_block()` | Explicit |

The only requirement is that no poll gap exceeds 65 536 PHI2 cycles.

### 6.2 Wrap periods

| Clock | T1 wrap period |
|---|---|
| 4 MHz | 16.384 ms |
| 8 MHz | 8.192 ms |
| 1 Hz | ~18.2 hours |

Even `sleep_ms(20)` exceeds one wrap at 4 MHz, which is why a 32-bit accumulator
is mandatory. `py/modtime.c` computes
`TICKS_PERIOD = 1 << (8*sizeof(mp_uint_t) - 1)` = 2³¹; a counter wrapping at
65 536 would produce wrong `ticks_diff()` results across every wrap.

### 6.3 Clock domain vs wall clock

**T1 counts PHI2, so `time.ticks_ms()` measures CPU cycles, not wall time.**

| Quantity | Domain | Source |
|---|---|---|
| `time.ticks_ms()` / `ticks_us()` / `ticks_cpu()` | Clock-domain | VIA T1 |
| `time.time()` / `machine.RTC` | **True wall clock** | DS3231M |

At 1 Hz, `time.sleep_ms(500)` genuinely takes ~500 seconds because the entire
machine is four million times slower. This is correct behaviour and a teaching
feature, not a defect.

Always use `time.ticks_diff()` for elapsed measurement — tick counters wrap.

### 6.4 Known limitation: flash burn

`CALYPSI_FLASH_BURN` runs with `SEI` from bank `$00` shadow SRAM. A 4 KB sector
erase is ~18 ms typical, already exceeding one T1 wrap. **Ticks are
irrecoverably lost during flash operations**, with or without an interrupt,
because `IFR` records only "at least one timeout".

Mitigation: read the RTC before and after a burn to detect that time was lost.
The RTC is an absolute reference and cannot drift.

### 6.5 Rejected timebase alternatives

| Alternative | Reason rejected |
|---|---|
| T1 interrupt | Buys robustness only for long C calls; still loses ticks during `SEI`; costs a vector hook and perturbs single-step |
| T1 period = 1 ms, count timeouts | Requires polling every 1 ms instead of 16.4 ms; `IFR` records only one pending timeout |
| RTC as timebase | 1 s resolution; each read is an I²C transaction |
| RTC `INT/SQW` interrupt | 0.977 ms resolution vs T1's 0.25 µs; unserveable at 1 Hz CPU clock; alarm mode needs I²C in the ISR |
| PB7→PB6 jumper, T2 as high word | Immune to `SEI` but costs two pins and T2; PB7 toggles so edges occur every second timeout; T2 is a down-counter |
| Busy-loop delay | Clock-dependent; a delay calibrated at 4 MHz takes 4000× longer at 1 Hz |

---

## 7. Math and floating point

### 7.1 Architecture

`MICROPY_FLOAT_IMPL_FLOAT` — 32-bit IEEE-754 binary32, matching the Math ROM and
also MicroPython's normal float width on most ports.

Two boundaries route all float work to Bank `$25`:

| Path | Mechanism | Location |
|---|---|---|
| `math.*` transcendentals | `<math.h>` overrides calling `neo_*()` | `port/mphalport.c` |
| `+ - * /` | Calypsi runtime shims `_Float32Add/Sub/Mul/Div` | `port/float32_mathrom.s` |

Keeping all Bank `$25` access behind these two boundaries means a future
Teensy 4.1 NE FPU co-processor accelerates all Python float math with **zero
MicroPython core edits**.

### 7.2 IEEE-754 compliance

**Implemented special-value handling:**

| Case | Result |
|---|---|
| `0/0`, `Inf - Inf`, `0 * Inf`, `Inf / Inf` | qNaN (`$7FC00000`) |
| NaN propagation across `+ - * /` | qNaN |
| `±Inf` propagation | Signed infinity |
| Signed zero | `±0.0` preserved |
| `sqrt(x < 0)`, `log(x < 0)` | qNaN |
| `sin/cos/tan(±Inf)` | qNaN |
| `log(±0.0)` | `-Inf` |
| `exp` overflow | `+Inf` |

`math.isnan` / `math.isinf` and float comparisons are handled in C on the bit
pattern and by Calypsi's `_Float32EQ` / `_Float32LT` / `_Float32GE` helpers.

**Accepted documented deviations:**

| Deviation | Bound |
|---|---|
| Flush-To-Zero (FTZ) for subnormal inputs and underflowing results | — |
| Round-to-nearest without a sticky bit (not ties-to-even) | ≤ 1 ULP core ops and `fsqrt`; ≤ 2 ULP transcendentals |

### 7.3 Math ROM C API

```c
/* 32-bit signed integer */
int32_t neo_i32_neg(int32_t a);
int32_t neo_i32_mul(int32_t a, int32_t b);
int32_t neo_i32_div(int32_t a, int32_t b);
int32_t neo_i32_mod(int32_t a, int32_t b);
int32_t neo_i32_pow(int32_t base, int32_t exp);
int     neo_i32_cmp(int32_t a, int32_t b);

/* IEEE-754 binary32 conversions and core arithmetic */
float   neo_i32_to_f32(int32_t a);
int32_t neo_f32_to_i32(float a);
float   neo_faddf(float a, float b);
float   neo_fsubf(float a, float b);
float   neo_fmulf(float a, float b);
float   neo_fdivf(float a, float b);
int     neo_fcmpf(float a, float b);

/* Roots, powers, transcendentals */
float   neo_sqrtf(float x);
float   neo_fpowif(float base, int32_t exp);
float   neo_sinf(float x);
float   neo_cosf(float x);
float   neo_tanf(float x);
float   neo_expf(float x);
float   neo_logf(float x);
float   neo_log10f(float x);
float   neo_atanf(float x);
float   neo_atan2f(float y, float x);
```

**Note on `pow`:** the ROM provides `neo_fpowif(float, int32_t)` — float to an
*integer* power only. General `x ** y` is computed as `expf(y * logf(x))`.

### 7.4 Math ROM scratch

Active scratch window is `$00:1000–$00:105F` (96 bytes across all core and
transcendental routines). `$00:1000–$00:10FF` is reserved as the debug guard-rail
range, leaving headroom.

The `math32.h` header comment claiming `$00:0220` is **stale** — the ABI contract
specifies `DPR=$1000`.

### 7.5 Validation

Maintain the `NEO_USE_MATH_ROM` build flag so the port can be built against
Calypsi soft-float as a reference. Build both ways and diff bit-exact across a
corpus. Classify FTZ and rounding differences as **specified** deviations up
front, or real bugs drown in expected diffs.

---

## 8. Interrupt architecture

### 8.1 The hook

| Property | Value |
|---|---|
| Vector | `IRQV4_FAR` at `$00:A4EA–$00:A4EC` |
| Width | **3 bytes** — 24-bit `[lo, hi, bank]` |
| Legacy | 16-bit `IRQV4` at `$00:A400` is **retired** in native mode |
| Dispatch | Monitor `IRQV3` saves 16-bit `C`/`X`/`Y`/`DPR`/`DBR`, synthesizes a `JSL [IRQV4_FAR]` call, restores registers, executes `RTI` |
| Reached for | Any IRQ that is not VIA `CA1` SD-card-detect |
| Reset default | `IRQV4_FAR_DEFAULT` — a single `RTL` terminator |
| Ownership | Shared chain across Go VM, MicroPython, user code |
| Obligation | Must be restored on clean **and** soft-reset exit |

Because the vector is 24-bit, handlers may live in any SRAM bank (`farcode`).

### 8.2 Tail-chaining protocol

Every installed handler must chain rather than executing `RTI` directly:

1. Under `SEI`, read the current 3-byte vector from `$00:A4EA`.
2. Patch a 4-byte `JML` (`$5C lo hi bank`) trampoline in RAM pointing at it.
3. Write the new ISR's 24-bit address into `$00:A4EA–$00:A4EC`.
4. Inside the ISR, test and clear **only owned** hardware flags, latch pending
   events, and end with `JMP long:chain_jml`.

Downstream handlers then run, and the final `IRQV4_FAR_DEFAULT` returns via
`RTL` to the monitor epilogue.

### 8.3 Source discrimination

`IRQV4_FAR` is reached for any non-`CA1` IRQ — VIA `CA2`/`CB1`/`CB2`, T1, T2,
keyboard, DUART. A handler **must** test its own source against an explicit
enable mask (`neo_via_irq_enabled`) and pass through untouched otherwise.

### 8.4 Register and bank discipline

The monitor prologue/epilogue saves and restores `C`, `X`, `Y`, `DPR`, `DBR`, so
user ISRs need not manage the `RTI` frame. Handlers should still avoid relying
on `DPR`/`DBR` — use `SEP #$20` and `long:` addressing, as in
`port/via_irq_isr.s`. Python execution is deferred via `mp_sched_schedule()`.

### 8.5 Teardown ordering

**Required sequence:** disable the source → drain the pending flag → restore
the vector.

Restoring the vector first leaves a pending interrupt firing into a handler
that no longer clears it — an infinite IRQ loop.

### 8.6 Known hole: abnormal exit

If the user drops to the monitor via `BRK` or `ESC`, teardown never runs. The
`IRQV4_FAR` chain and `farcode` ISR survive in RAM, so the VIA source keeps
interrupting and single-step is perturbed.

**Mitigation:** reset after an aborted Python session. Hooking the `BRK` path is
DEFERRED.

---

## 9. Filesystem and VFS

### 9.1 What the platform provides

**FAT16 with subdirectories**, 8.3 names. The legacy flat raw-directory code in
`SD-DOS-Variables.h` is retained for low-level unit tests only.

### 9.2 Hard constraints

| Constraint | Consequence |
|---|---|
| 2 read + 2 write streams (`NUM_SD_SLOTS 2`, separate bases) | Cap 4 open files; raise `OSError(EMFILE)` beyond |
| `O_RDWR` falls into the output branch | `"r+"`, `"w+"`, `"a+"` raise `ValueError` |
| `sd_open_out` truncates; `sd_open_append` (`$00FF7C`) appends | `"a"` and `"ab"` supported natively via `O_APPEND` in `_Stub_open()` (creates if missing) |
| Seek is input-only; output honours only `SEEK_CUR, 0` | `f.seek()` on a write file raises `OSError(ESPIPE)` |
| `SD_CMD_BUF` is one shared 80-byte buffer in bank `$1F` | Paths, seek args, flash params, readdir records share it — no interleaving |
| `sd_total_clusters()` returns **total**, not free | `os.statvfs()` cannot report free space accurately — OPEN |

**Supported modes: `"r"`, `"rb"`, `"w"`, `"wb"`, `"a"`, `"ab"`.** Mixed read/write (`+`) modes are unsupported.

### 9.3 Implementation strategy

The VFS is built on the existing C runtime stubs, which already perform
`sd_set_active_fd()` sequencing and position tracking. Bulk transfer uses
`sd_read_block()` / `sd_write_block()`.

### 9.4 Error reporting

The C runtime returns **negative errno** (`-EINVAL`, `-ENOENT`, `-EMFILE`, …),
not `-1` with a separate `errno`. This gives real error granularity, translated
directly to MicroPython `OSError`.

Where only the far API is available (`C=1`, `A=$FFFF`), a generic `OSError` is
the ceiling.

### 9.5 Directory records

`sd_dirent_t` provides `name[13]` (NUL-terminated `"NAME.EXT"`), `attr`,
`cluster` (16-bit), `size` (32-bit). The raw `CALYPSI_SD_READDIR` record is 18
bytes: 11-byte FAT name + 1 attribute + 2 cluster + 4 size. The C wrapper
expands the name to 13 bytes.

---

## 10. Console HAL

| MicroPython | Platform |
|---|---|
| `mp_hal_stdout_tx_strn` | `uart_putc`, with LF→CRLF translation |
| `mp_hal_stdin_rx_chr` | `uart_poll` in a loop, yielding via the VM hook |
| Ctrl-C detection | Received byte `0x03` → `mp_keyboard_interrupt()` |
| Cursor / erase helpers | `uart_putc` of BS and space |
| `mp_hal_ticks_ms` / `_us` / `_cpu` | Polled T1 timebase |
| `mp_hal_delay_ms` | Timebase poll loop with VM hook + pending drain |

`uart_puts` already performs LF→CRLF, so the HAL uses `uart_putc` and does its
own translation to avoid doubling.

UART Channel A is the console/REPL and must not be repurposed. Channel B is
auxiliary (`machine.UART`, M5).

---

## 11. Lifecycle

### 11.1 Initialisation order

1. Establish heap arena and initialise GC
2. Initialise timebase — T1 free-run, interrupt disabled
3. Install console HAL
4. Register modules
5. Install IRQ hooks — **save the previous vector first, enable the source last**

### 11.2 Teardown order

1. Disable interrupt sources
2. Drain pending flags
3. Restore saved vectors
4. Close open SD streams
5. Final GC / heap release
6. `RTL` with exit code

Teardown must run on every exit path: normal return, `sys.exit()`, and the
fatal-error handler. §8.6 records the one path that cannot be covered.

---

### 11.3 Auto-execution (`boot.py`, `main.py`, and CLI arguments)

In `port/main.c`, startup and every `soft_reset` follow standard MicroPython execution rules relative to SD-DOS's active working directory:

1. **Command-line script (`argc > 1`):** Invoking `PYTHON SCRIPT.PY` from `SD>` executes `pyexec_file(argv[1])`, runs `neo_via_irq_deinit()` and `mp_deinit()`, and returns directly to `SD>`.
2. **Interactive / standalone startup (`argc <= 1`):**
   - Polls `uart_poll()` (non-blocking) for a pending `0x03` (`Ctrl-C`). If detected, prints `Boot skipped (Ctrl-C)` and enters the REPL directly.
   - Otherwise calls `pyexec_file_if_exists("boot.py")` followed (unless `neo.exit()` was requested) by `pyexec_file_if_exists("main.py")`. Upstream `pyexec_file_if_exists()` closes each SD-DOS stream before executing bytecode, preserving all 4 file slots.
   - If `neo.exit(code)` was called during `boot.py` or `main.py`, skips the REPL loop and tears down cleanly back to `SD>` with `code`.

---

## 12. NEO hardware reference

### 12.1 CPLD configuration registers

Both are **write-only**. Reads return undefined bus state. The monitor
maintains shadow copies.

| Register | Address | Shadow |
|---|---|---|
| `CONFIG_REG_1` | `$00:A000` | `CFG1_SHADOW` at `$00:A483` |
| `CONFIG_REG_2` | `$00:A040` | `CPLD_SHADOW` at `$00:A482` |

`CONFIG_REG_1` bits (locked at `$03` by the monitor):

| Bit | Function |
|---|---|
| 0 | `RAM_EN_E000` — 0 = read `$00:E000–FFFF` from Flash `$20:E000`; 1 = SRAM |
| 1 | `MON_WP` — write-protect `$00:E000–FFFF` SRAM |

`CONFIG_REG_2` bits:

| Bit | Function | Owner |
|---|---|---|
| 0 | `FLASH_WR_EN` | Monitor (managed during flash burn) |
| 1 | `STEP_NMI_EN` | Single-step NMI |
| 2 | `BRK_TRAP_EN` | Hardware BRK trap |
| 3 | `SLOW_MODE_EN` | Slow clock (~1 Hz) |

**Shadow read-modify-write protocol:** read the shadow byte, modify the target
bit, write the result to **both** the hardware register and the shadow. Writing
without reading the shadow clobbers the other bits.

### 12.2 VIA 65C22 register map (`$00:A800–$00:A80F`)

| Offset | Symbol | Function |
|---|---|---|
| `$A800` | `DRB` | Port B data |
| `$A801` | `DRAH` | Port A data, **handshake version** (read clears CA1/CA2 flags) |
| `$A802` | `DDRB` | Port B direction |
| `$A803` | `DDRA` | Port A direction |
| `$A804` | `T1CL` | T1 counter low (**read clears T1 flag**) |
| `$A805` | `T1CH` | T1 counter high |
| `$A806` | `T1LL` | T1 latch low |
| `$A807` | `T1LH` | T1 latch high |
| `$A808` | `T2CL` | T2 counter low / latch |
| `$A809` | `T2CH` | T2 counter high |
| `$A80A` | `SR` | Shift register |
| `$A80B` | `ACR` | Auxiliary control |
| `$A80C` | `PCR` | Peripheral control |
| `$A80D` | `IFR` | Interrupt flags |
| `$A80E` | `IER` | Interrupt enable |
| `$A80F` | `DRA` | Port A data, **no handshake** — use for reads |

### 12.3 Other hardware

| Address | Function |
|---|---|
| `$00:A080` | `KBD_READ` — keyboard scancode, `$FF` if empty; read clears IRQ |
| `$00:A0E0–$A0E4` | CPLD SD SPI controller — **owned by SD-DOS, never touch** |
| `$00:A438` | `DIBUFF` — 80-character display buffer |
| `$00:A840–$A87F` | Teensy 4.1 NEO co-processor window |
| `$00:A900–$A907` | XR68M752 DUART Channel A (console, 115200 8N1, HW RTS/CTS) |
| `$00:A908–$A90F` | XR68M752 DUART Channel B (9600 8N1, no HW flow control, SC18IM704 I²C bridge) |

### 12.4 CPU vector table (bank `$00`)

| Address | Native (`E=0`) | Emulation (`E=1`) |
|---|---|---|
| `$FFE4` | COP | — |
| `$FFE6` | BRK | — |
| `$FFE8` | ABORT | — |
| `$FFEA` | NMI | — |
| `$FFEE` | IRQ | — |
| `$FFF4` | — | COP |
| `$FFF8` | — | ABORT |
| `$FFFA` | — | NMI |
| `$FFFC` | — | **RESET** |
| `$FFFE` | — | IRQ / BRK |

All vectors are 16-bit, little-endian.

### 12.5 Monitor far API (`$00FF00`)

Calling contract: native mode, `M=0, X=0`. `DPR` and `DBR` preserved. Returns
`REP #$30`, exits via `RTL`. Carry clear + `A=0` on success; carry set +
`A=$FFFF` on error. Exception: `CALYPSI_UART_POLL` uses `C=1` to mean *character
ready*.

| Vector | Symbol |
|---|---|
| `$00FF00` | `CALYPSI_WARM_START` |
| `$00FF04` | `CALYPSI_SYS_INFO` |
| `$00FF08` | `CALYPSI_UART_PUTC` |
| `$00FF0C` | `CALYPSI_UART_GETC` |
| `$00FF10` | `CALYPSI_UART_POLL` |
| `$00FF14` | `CALYPSI_RTC_GET` |
| `$00FF18` | `CALYPSI_RTC_SET` |
| `$00FF1C–$00FF4C` | SD file operations |
| `$00FFD4` | `CALYPSI_SD_OPENDIR` |
| `$00FFD8` | `CALYPSI_SD_READDIR` |
| `$00FFDC` | `CALYPSI_SD_SEEK` |
| `$00FFE0` | `CALYPSI_FLASH_BURN` |
| `$00FF7C` | `CALYPSI_SD_OPEN_APPEND` *(extension slot below `$00FF80`)* |

---

## 13. The `neo` module (M6 — IMPLEMENTED)

Implemented in `Python/port/modneo.c` (`MICROPY_OBJ_BASE_ALIGNMENT` on `neo_module` for `REPR_B` alignment). Local display (`DIBUFF`) and keyboard (`KBD_READ`) are out of scope (console is UART Channel A / USB only).

| Function / Constant | Purpose |
|---|---|
| `neo.sys_info()` | Dict: `ram_banks` (`32`), `rom_rev` (`0x0B01`) via `CALYPSI_SYS_INFO` |
| `neo.mem_info()` | Dict: `heap_banks` (`(0x10, 0x13)`), `heap_total`, `heap_free`, `heap_alloc`, `code_bank`, `sd_dos_bank` |
| `neo.slow_mode([enable])` | Atomic `CPLD_SHADOW` RMW for `SLOW_MODE` (`0x08`, 1 Hz) |
| `neo.step_mode([enable])` | Atomic `CPLD_SHADOW` RMW for `STEP_NMI` (`0x02`) |
| `neo.brk_trap([enable])` | Atomic `CPLD_SHADOW` RMW for `BRK_TRAP` (`0x04`) |
| `neo.config2()` | Read-only current `CPLD_SHADOW` (`$00:A482`) byte |
| `neo.sd_present()` / `neo.sd_media_changed()` | Read-only Bank `$1F` SD-DOS flags (resolved via `rom_syms.h`, currently `$1F:6D9C` / `$1F:6D9D`) |
| `neo.exit([code=0])` | Clean teardown (`0..255`), returns to SD-DOS `SD>` prompt |
| `neo.monitor()` | Releases `IRQV4_FAR`, calls `CALYPSI_WARM_START` to Monitor `<` |
| Constants | `CONFIG_REG_1`, `CONFIG_REG_2`, `IRQV4_FAR`, `CPLD_SHADOW`, `CFG1_SHADOW`, `FLASH_WR`, `STEP_NMI`, `BRK_TRAP`, `SLOW_MODE` |
| `neo.flash_burn()`, `neo.rtc_alarm()` | DEFERRED |

Any function that modifies a `CONFIG_REG` bit must use the shadow
read-modify-write protocol (§12.1) and must preserve bit 0 (`FLASH_WR_EN`) and
all of `CONFIG_REG_1`.

---

## 14. Testing

| Level | Approach |
|---|---|
| Unit | Upstream `tests/` plus `tests/test_python_machine_m0.py` … `m3.py` via `pytest` / `run-tests.py` |
| Memory | Hex-dump known ROM regions; verify the reset vector by hand |
| Timebase | Force a poll gap and verify wrap handling; compare against a logic analyser |
| Filesystem | Fill the file-slot table and confirm `EMFILE`; confirm unsupported modes raise |
| Float | Bit-exact corpus, ROM vs soft-float reference (§7.5) |
| Guard rails | Confirm each refused range raises rather than crashing |
| Hardware-in-the-loop | Run a `Pin` write at 1 Hz and observe the read-modify-write on a logic analyser; cross-check with the monitor's memory examine |

Simulator support: `via_6522.py` includes T2. M4 verification uses MOSI→MISO
loopback and a virtual 74HC595 shift register on VIA GPIO.

---

## 15. Open items

| # | Item | Blocks |
|---|---|---|
| 3 | Free-cluster count for `os.statvfs()` — new API or far-read `FAT_FREE_CLUS_CNT`? | VFS |
| 4 | RTC `INT/SQW` wiring | Deferred alarm feature |
| 5 | Teensy window protocol | `neo` module |

**Resolved:** `sizeof(void*)` / 24-bit GC, Calypsi `_Float32*` helper names,
Math ROM `$00:1000–$00:105F` scratch bounds, Bank `$25` code layout, Math ROM
IEEE-754 NaN/Inf/±0.0 semantics.

---

## 16. Documentation defects

| Item | Status |
|---|---|
| `math32.h` comment says register block at `$00:0220` | **Stale** — it is `$00:1000` (`DPR=$1000`) |
| Math ROM dispatch header size | FIXED — 32-byte header at `$25:1000–$25:101F`, 16 entries |
| Math ROM section comments | FIXED — `math_opt_code` starts at `$25:1020` |
| `sddos.h` `_sd_seek_raw` return doc | FIXED — returns 0 on success; buffer carries the new 32-bit position |
| Earlier user-guide drafts | Filesystem described as flat / refuse-overwrite; platform is FAT16 with directories and truncating open |

---

## 17. Summary of principal decisions

| Decision | Rationale |
|---|---|
| PGZ application, borrow the monitor | API already exists; preserves single-step debugging |
| `machine.reset()` = soft reset | Warm start abandons SD-DOS loader state |
| Board specifics in `neo`, not `machine` | Portability and upstream doc validity |
| 32-bit `mp_int_t` + 4-byte object alignment | 24-bit addresses stay unboxed; concrete objects never collide with QSTR/immediate tags |
| Dedicated GC arena in `$04+` | No contention with the 60 KB C heap |
| Polled T1, no interrupt | Delta accumulation suffices; IRQ buys nothing during `SEI` |
| Clock-domain time, RTC for wall time | Honest about a variable-clock machine |
| VFS on existing stubs, modes `r/rb/w/wb/a/ab` | Slot management and `O_APPEND` (`$00FF7C`) already tested |
| Math ROM behind two boundaries | Speed, zero RAM cost, clean FPU upgrade path |
| Only owned pins exposed, `PA6` input-only | Prevents corruption of monitor devices and SD detect |
| Debug-build write guard rails | Turns crashes into teachable exceptions |
| 24-bit `IRQV4_FAR` asm ISR + scheduler | Re-entrant with C/Math ROM; defers Python callbacks safely |
