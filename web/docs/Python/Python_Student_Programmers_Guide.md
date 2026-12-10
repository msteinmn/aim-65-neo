# MicroPython on the NEO 65C816
## A Student Programmer's Reference

| | |
|---|---|
| **Version** | 1.1 |
| **Port status** | M0–M6 complete: Memory, time, RTC, Pin, Signal, Pin.irq, Timer, SoftSPI, I²C, UART-B, floats, and `neo` module — all working |
| **Deferred** | `PWM`, `WDT`, `neo.rtc_alarm()` (no `ADC`, `lightsleep`, or local LCD/KBD) |
| **Companion** | *MicroPython on AIM-65 NEO — Developer & API Guide* |

---

## Contents

1. [What you have](#1-what-you-have)
2. [Getting started](#2-getting-started)
3. [Python essentials for hardware](#3-python-essentials-for-hardware)
4. [Your first hardware — no wiring needed](#4-your-first-hardware--no-wiring-needed)
5. [Pin and Signal in depth](#5-pin-and-signal-in-depth)
6. [Peeking and poking memory](#6-peeking-and-poking-memory)
7. [Time, clocks, and speed](#7-time-clocks-and-speed)
8. [Timers](#8-timers)
9. [Interrupts](#9-interrupts)
10. [Files on the SD card](#10-files-on-the-sd-card)
11. [Floats and the Math ROM](#11-floats-and-the-math-rom)
12. [Memory and performance](#12-memory-and-performance)
13. [Debugging](#13-debugging)
14. [Labs](#14-labs)
15. [Troubleshooting](#15-troubleshooting)
16. [Appendices](#16-appendices)

---

## 1. What you have

Three ideas in one box:

**A computer you can see.** The AIM-65 NEO is a modern rebuild of the 1978
Rockwell AIM-65. Real CPU, real memory chips, real I/O. Nothing hidden.

**A classic CPU, extended.** The WDC 65C816 is the 16-bit descendant of the
6502 — the chip in the Apple II, Commodore 64, and NES. It has 24-bit addresses
(16 MB), 16-bit registers, and a relocatable "zero page" called the direct page.

**A modern language.** MicroPython is a small, complete Python 3 for machines
with kilobytes rather than gigabytes. It is found on Arduinos and lots of other
embedded systems.

The point of the combination: write one line of Python, then ask *"what did the
CPU actually do?"* — and find out.

### 1.1 What works right now

| Feature | Status |
|---|---|
| `machine.mem8` / `mem16` / `mem32` | ✅ Working |
| `machine.Pin` — 16 GPIO pins | ✅ Working |
| `machine.Signal` — inverted logic | ✅ Working |
| `machine.Pin.irq()` — 3 interrupt lines | ✅ Working |
| `machine.Timer` — one-shot and periodic | ✅ Working |
| `machine.RTC` — real-time clock | ✅ Working |
| `time.ticks_ms/us/cpu`, `sleep_ms` | ✅ Working |
| `math` — sin, cos, sqrt, log, … | ✅ Working, hardware-accelerated |
| Files on SD card | ✅ Working (FAT16) |
| `machine.SoftSPI` — bit-banged SPI on VIA GPIO | ✅ Working |
| `machine.I2C(0)` — bridged I²C via SC18IM704 | ✅ Working |
| `import neo` — CPLD clock/debug, SD status, lifecycle | ✅ Working |
| `machine.PWM`, `machine.ADC`, `machine.WDT` | ❌ Not available |

### 1.2 Three things that surprise people

**The LED is pin 4.** The onboard LED is wired to VIA `PA4`.

**There are no internal pull-up resistors.** The 65C22 VIA chip has none.
`Pin.PULL_UP` does not exist here. Floating inputs read noise — you need real
resistors.

**Only three pins can raise interrupts.** Pins 16, 17, 18 (the VIA's CA2, CB1,
CB2 handshake lines). Ordinary GPIO must be polled.

### 1.3 Check your own build

Never trust a document over your hardware. Run this first:

```python
import sys
print(sys.implementation)

help("modules")

import machine
print(dir(machine))
```

If `neo` is not in the module list, it is not built in yet. If `PWM` is not in
`dir(machine)`, it is not available.

---

## 2. Getting started

### 2.1 Safety first

⚠️ **The NEO is a 3.3 V system.** Unless a pin is explicitly documented as 5 V
tolerant, assume it is not. A 5 V sensor output can destroy a pin.

⚠️ **Never drive an LED without a series resistor.** For a red LED (≈2.0 V
forward drop) at 5 mA:

```
R = (3.3 V − 2.0 V) / 0.005 A = 260 Ω  →  use 270 Ω
```

### 2.2 Connecting a terminal

Settings: **115200 baud, 8 data bits, no parity, 1 stop bit, hardware RTS/CTS flow control** (UART Channel A / USB).

| OS | Typical device | Command |
|---|---|---|
| macOS | `/dev/tty.usbmodem*` | `screen /dev/tty.usbmodemXXXX 115200` |
| Linux | `/dev/ttyACM0` | `picocom -b 115200 /dev/ttyACM0` |
| Windows | `COM3` | PuTTY → Serial → 115200 |

Exit `screen`: `Ctrl-A` then `k`. Exit `picocom`: `Ctrl-A` then `Ctrl-X`.

### 2.3 Four keystrokes that run your day

| Keys | Effect |
|---|---|
| `Ctrl-C` | Stop a running program |
| `Ctrl-D` | Soft reset — restarts Python, keeps your files |
| `Ctrl-E` | Paste mode — paste a block, then `Ctrl-D` to run |
| `Ctrl-B` | Back to normal REPL |

### 2.4 Under the hood: what happens when you press Enter

```
your text → MicroPython compiler → bytecode → virtual machine
          → thousands of 65C816 instructions → real electrons
```

Python is not magic. It is a program written in C, compiled to 65C816
instructions. Remember this when you single-step the CPU: you are stepping the
*interpreter*, not your Python line.

---

## 3. Python essentials for hardware

### 3.1 Bit operations — the embedded dialect

You will use these more than arithmetic.

```python
x = 0b1011_0010

x & 0x0F        # mask low nibble   -> 0x02
x | 0x01        # set bit 0
x & ~0x02       # clear bit 1
x ^ 0x80        # toggle bit 7
(x >> 4) & 1    # read bit 4        -> 0 or 1
1 << 3          # bit 3 as a value  -> 8
```

One idiom worth memorising — change a field without disturbing its neighbours:

```python
def set_field(reg, value, shift, width):
    mask = ((1 << width) - 1) << shift
    return (reg & ~mask) | ((value << shift) & mask)
```

### 3.2 Formatting for datasheets

Use hex when comparing against a datasheet. `%02X` on a byte beats a decimal
number every time.

```python
print("%02X" % 171)          # AB
print("%04X" % 0xB11B)       # B11B
print("%06X" % 0x20E000)     # 20E000  (24-bit address)
print("%d squared is %d" % (7, 7 * 7))
```

This guide uses `%` formatting rather than f-strings because it works on every
MicroPython build.

### 3.3 Buffers: `bytes`, `bytearray`, `array`, `memoryview`

| Type | Mutable | Use for |
|---|---|---|
| `bytes` | no | constants, protocol frames |
| `bytearray` | yes | reusable byte buffers |
| `array.array` | yes | numeric samples (`'b'`, `'B'`, `'h'`, `'i'`) |
| `memoryview` | — | slicing a buffer **without copying** |

```python
from array import array

buf = bytearray(8)                  # allocate ONCE
buf[0] = 0xA5

samples = array('h', [0] * 256)     # 256 signed 16-bit slots = 512 bytes

mv = memoryview(buf)
mv[2:4] = b'\x01\x02'               # no copy of the whole buffer
```

**Under the hood.** A `list` of 256 ints costs 256 pointers *plus* an object per
value that isn't a small int. `array('h', ...)` costs exactly 512 bytes, laid
out contiguously like a C array. On a small heap that is the difference between
working and `MemoryError`.

### 3.4 Know your integers

```python
import sys
print("maxsize:", sys.maxsize)
```

Small integers are stored *inside* the object pointer — no allocation. On this
port (`REPR_B`) they are 30-bit signed (`-536,870,912` to `+536,870,911`), which
means **24-bit hardware addresses fit without allocating**. That is why
`mem8[0x20E000]` is cheap.

Exceed the width and MicroPython switches to a heap-allocated big integer:
correct, but slower and it allocates. In a tight loop that matters.

### 3.5 `struct` — decoding hardware data

```python
import struct

raw = b'\x34\x12\xCD\xAB'
lo, hi = struct.unpack("<HH", raw)   # '<' little-endian, 'H' uint16
print(hex(lo), hex(hi))              # 0x1234 0xabcd

print(struct.pack("<h", -2))         # b'\xfe\xff'
```

---

## 4. Your first hardware — no wiring needed

The NEO has three things already connected to the VIA chip. You can do real
hardware work before touching a breadboard.

| Pin | Name | What it is |
|---|---|---|
| 4 | `PA4` | Onboard LED |
| 7 | `PA7` | Onboard mechanical switch |
| 6 | `PA6` | SD card detect (1 = card present) |

### 4.1 Blink the onboard LED

```python
from machine import Pin
import time

led = Pin(4, Pin.OUT)

while True:
    led.value(1)
    time.sleep_ms(200)
    led.value(0)
    time.sleep_ms(800)
```

Stop with `Ctrl-C`.

**Under the hood.** Period 1000 ms, on-time 200 ms → 20 % duty cycle. The LED
looks dimmer than at full brightness because your eye averages the pulses.

### 4.2 Read the onboard switch

```python
from machine import Pin

sw = Pin(7, Pin.IN)
print(sw.value())        # 0 or 1
```

Watch it live:

```python
from machine import Pin
import time

sw = Pin(7, Pin.IN)
last = sw.value()

while True:
    v = sw.value()
    if v != last:
        print("switch ->", v)
        last = v
    time.sleep_ms(20)
```

### 4.3 Is the SD card in?

```python
from machine import Pin

sd = Pin(6, Pin.IN)
print("card present" if sd.value() else "no card")
```

Try removing the card and running it again.

### 4.4 Combine them

```python
from machine import Pin
import time

led = Pin(4, Pin.OUT)
sw  = Pin(7, Pin.IN)
sd  = Pin(6, Pin.IN)

while True:
    led.value(sw.value())            # LED follows the switch
    if not sd.value():
        print("warning: no SD card")
    time.sleep_ms(50)
```

**Exercises**
1. Make the LED blink only while the switch is held.
2. Count switch presses and print the total.
3. Make the LED flash fast when no card is present, slow when one is.

---

## 5. Pin and Signal in depth

### 5.1 The pin map

| Number | Name | Direction | Notes |
|---|---|---|---|
| 0–3 | `PA0`–`PA3` | IN / OUT | Free |
| **4** | `PA4` | IN / OUT | **Onboard LED** |
| 5 | `PA5` | IN / OUT | Free |
| **6** | `PA6` | **IN only** | **SD card detect** |
| **7** | `PA7` | IN | **Onboard switch** |
| 8–15 | `PB0`–`PB7` | IN / OUT | Free |
| 16 | CA2 | IRQ | Interrupt line |
| 17 | CB1 | IRQ | Interrupt line |
| 18 | CB2 | IRQ | Interrupt line |

Both forms work:

```python
Pin(4, Pin.OUT)
Pin("PA4", Pin.OUT)
```

### 5.2 Methods

```python
from machine import Pin

p = Pin(0, Pin.OUT, value=0)   # preload state, then switch direction

p.value(1)      # set
p.value()       # read -> 1
p.on()          # set
p.off()         # clear
p.toggle()      # flip
p(0)            # callable shorthand for value(0)
p.init(Pin.IN)  # reconfigure
```

### 5.3 No pull-ups — this matters

```python
btn = Pin(0, Pin.IN)     # NO Pin.PULL_UP — the 65C22 has none
```

A floating input reads noise. Wire an external resistor:

```
        3.3 V
          |
         10 kΩ
          |
Pin 0 ----+---- button ---- GND
```

Now the pin reads **1** when the button is released and **0** when pressed.
This is called *active low*, and it is why almost every button in existence
works this way.

### 5.4 The PA6 guard rail

Pin 6 belongs to the SD card detector. The driver refuses to let you drive it:

```python
from machine import Pin

try:
    Pin(6, Pin.OUT)
except ValueError as e:
    print("refused:", e)
```

**Under the hood.** Driving a pin that a sensor owns would fight the sensor and
could damage hardware. A clear error is better teaching than silent
misbehaviour.

### 5.5 Signal — inverted logic for free

Some devices are active low: you write 0 to turn them on. `Signal` flips the
logic so your code reads naturally.

```python
from machine import Pin, Signal

led = Signal(Pin(4, Pin.OUT), invert=True)
led.value(1)     # writes 0 to the pin — LED on if active low
led.value(0)     # writes 1 to the pin

# Direct pin arguments also work
led = Signal(4, Pin.OUT, invert=True)
```

**Exercises**
1. Wire an LED to `PB0` (pin 8) through 270 Ω to GND. Blink it.
2. Wire the same LED from 3.3 V through 270 Ω to the pin. Now it is active low —
   use `Signal(..., invert=True)` and confirm the *same* blink code works.
3. Read a button on `PB1` with an external 10 kΩ pull-up.

---

## 6. Peeking and poking memory

This is where Python meets bare metal. The 65C816 sees one flat address space:
RAM, ROM, and I/O chips all answer to addresses.

### 6.1 Reading and writing

```python
from machine import mem8, mem16, mem32

mem8[0x00A80F]              # read one byte from VIA Port A
mem8[0x00A800] = 0x55       # write one byte to VIA Port B
mem16[0x00FFFC]             # read 16 bits, little-endian
mem32[0x040000]             # read 32 bits
```

Addresses are full 24-bit. `$BBAAAA` becomes `0xBBAAAA`:

```python
def far(bank, offset):
    return ((bank & 0xFF) << 16) | (offset & 0xFFFF)

print(hex(far(0x20, 0xE000)))    # 0x20e000 — monitor in flash
```

### 6.2 A real discovery: where does the CPU start?

On reset the 65C816 reads the RESET vector at `$FFFC`/`$FFFD` and jumps there.
Ask the hardware:

```python
from machine import mem16

reset = mem16[0x00FFFC]
print("On reset the CPU jumps to $%04X" % reset)
```

You just read the same two bytes the silicon reads.

### 6.3 Prove endianness to yourself

```python
from machine import mem8

def vec(a):
    return mem8[a] | (mem8[a + 1] << 8)     # low byte first

print("RESET -> $%04X" % vec(0x00FFFC))
print("bytes: %02X %02X" % (mem8[0x00FFFC], mem8[0x00FFFD]))
```

The low byte really is first. Doing this once is worth a chapter of reading.

### 6.4 A hex dump tool

```python
from machine import mem8

def hexdump(addr, length=128, width=16):
    for base in range(addr, addr + length, width):
        vals = [mem8[base + i] for i in range(width)]
        h = " ".join("%02X" % v for v in vals)
        a = "".join(chr(v) if 32 <= v < 127 else "." for v in vals)
        print("%06X  %s  |%s|" % (base, h, a))

hexdump(0x00FFE0, 32)      # the vector table
```

### 6.5 Guard rails — and why they exist

⚠️ Poking the wrong address can crash the interpreter. It lives in the same
RAM you are writing to.

In **debug builds**, writes to system-owned regions raise `ValueError` naming
the owner:

```python
from machine import mem8

for addr, why in [(0x000000, "monitor zero page"),
                  (0x000100, "monitor stack"),
                  (0x001000, "Math ROM scratch"),
                  (0x00A400, "monitor RAM"),
                  (0x1F0000, "SD-DOS")]:
    try:
        mem8[addr] = 0
        print("%06X: write allowed (%s)" % (addr, why))
    except ValueError as e:
        print("%06X: refused — %s" % (addr, e))
```

If your build allows the writes, **do not run this** — it will corrupt the
system. Reset is always safe.

**Safe places to poke:** `$04:0000`–`$0F:FFFF` is free user scratch RAM. (Banks `$10`–`$1D` hold MicroPython's active split GC heap (~896 KB) — do not poke there!)

```python
from machine import mem8, mem16

mem8[0x040000] = 0xDE
mem8[0x040001] = 0xAD
print("%04X" % mem16[0x040000])     # ADDE — little-endian!
```

### 6.6 Reads can have side effects

Some registers change state when you *read* them:

| Register | What reading does |
|---|---|
| `0x00A804` (VIA T1CL) | Clears the timer interrupt flag |
| `0x00A801` (VIA DRAH) | Clears handshake flags |
| `0x00A080` (KBD_READ) | Clears the keyboard interrupt |

Use `0x00A80F` (VIA DRA) to read Port A — it is the no-side-effect alias.

**Exercises**
1. Dump 16 bytes at the RESET address you found. Look up the first byte in a
   65C816 opcode table.
2. Find a readable ASCII string in the monitor ROM.
3. Write a 32-bit value to user RAM with `mem32`, then read it back byte by
   byte with `mem8`. Confirm the byte order.

---

## 7. Time, clocks, and speed

### 7.1 Ordinary timing

```python
import time

time.sleep_ms(500)

t0 = time.ticks_ms()
# ... do work ...
elapsed = time.ticks_diff(time.ticks_ms(), t0)
print(elapsed, "ms")
```

**Always use `ticks_diff()`.** Tick counters wrap around, and plain subtraction
gives nonsense when they do.

### 7.2 The important subtlety: two kinds of time

The NEO's timer counts **CPU clock cycles**, not wall-clock seconds.

| Function | What it measures |
|---|---|
| `time.ticks_ms()`, `ticks_us()`, `ticks_cpu()` | **CPU clock domain** |
| `time.time()`, `machine.RTC().datetime()` | **Real wall clock** |

```python
import time
from machine import RTC, freq

print("CPU clock:", freq(), "Hz")
print("wall clock:", RTC().datetime())
```

If the machine is slowed to 1 Hz, `time.sleep_ms(500)` genuinely takes about
**500 seconds** — because the whole computer is four million times slower.

That is not a bug. It is one of the best lessons this board can teach: **time
inside a computer is derived from its clock.**

### 7.3 Checking the clock

```python
from machine import freq

hz = freq()
if hz == 1:
    print("SLOW MODE — everything will take a very long time")
else:
    print("running at %d Hz nominal" % hz)
```

`freq()` reports 4 MHz nominal, or 1 in slow mode. You can toggle 1 Hz slow
mode directly from Python with `neo.slow_mode(True)` / `neo.slow_mode(False)`.

### 7.4 A benchmark

```python
import time
import gc

def bench(fn, n=10000):
    gc.collect()
    t0 = time.ticks_us()
    fn(n)
    dt = time.ticks_diff(time.ticks_us(), t0)
    print("%s: %d us total, %.1f us/call" % (fn.__name__, dt, dt / n))
    return dt

def loop(n):
    s = 0
    for i in range(n):
        s += i
    return s

bench(loop)
```

**Exercises**
1. Benchmark `loop` with `n` = 100, 1000, 10000. Is the time per call constant?
2. Compare `s += i` against `s = s + i`. Predict first.
3. Time an RTC read. Why is it so much slower than a tick read?

---

## 8. Timers

A timer calls a function periodically without your code polling.

### 8.1 Periodic

```python
from machine import Timer

t = Timer(0)
t.init(period=500, mode=Timer.PERIODIC,
       callback=lambda tim: print("tick"))
```

The REPL stays usable. Stop it:

```python
t.deinit()
```

### 8.2 One-shot

```python
from machine import Timer

def once(tim):
    print("fired once")

t = Timer(0)
t.init(period=1000, mode=Timer.ONE_SHOT, callback=once)
```

### 8.3 Blink without a loop

```python
from machine import Pin, Timer

led = Pin(4, Pin.OUT)
t = Timer(0)
t.init(period=250, mode=Timer.PERIODIC, callback=lambda tim: led.toggle())
```

Now the LED blinks while you keep typing at the prompt. That is the whole point
of interrupts.

### 8.4 By frequency instead of period

```python
t.init(freq=4, mode=Timer.PERIODIC, callback=lambda tim: led.toggle())
```

`freq=4` means 4 callbacks per second → the LED toggles 4 times a second → a
2 Hz blink.

### 8.5 Under the hood

The NEO has one hardware timer available to Python: **VIA T2**, a 16-bit
counter. At 4 MHz it can time at most about 16.4 ms in one go. For longer
periods the driver programs a short interval and counts down in software —
*sub-tick chaining*. Your `period=500` really is 500 ms, but internally it is
many small hardware timeouts.

VIA T1 is reserved for the system timebase, which is why `Timer(0)` and
`Timer(-1)` both mean T2.

**Exercises**
1. Two callbacks: one toggles the LED every 200 ms, one prints the switch state
   every second. (Hint: only one hardware timer — use one timer plus a counter.)
2. Make a metronome that prints a beat at 120 BPM.
3. Measure the actual interval with `ticks_us()` inside the callback. How much
   jitter do you see?

---

## 9. Interrupts

### 9.1 The idea

Polling asks "are we there yet?" thousands of times a second. An interrupt lets
the hardware tap the CPU on the shoulder instead.

### 9.2 Only three pins can interrupt

```python
from machine import Pin
btn = Pin(16, Pin.IN)        # CA2 — pin 16, 17, or 18 ONLY
hits = 0

def on_press(p):
    global hits
    hits += 1

btn.irq(trigger=Pin.IRQ_FALLING, handler=on_press)
```

Now print `hits` at the prompt whenever you like. Turn it off:

```python
btn.irq(handler=None)
```

⚠️ Wiring a button to `Pin(0)` and calling `.irq()` will **not** work. Ordinary
GPIO has no interrupt hardware. Use pins 16 (CA2), 17 (CB1), or 18 (CB2), with
an external pull-up.

### 9.3 The rules of interrupt callbacks

Inside a callback you should **not**:

- allocate memory (`print`, string formatting, growing lists can all allocate)
- do slow work
- assume the main program's data is consistent

You **should**: set a flag or increment a counter, and return.

On this port callbacks are deferred to the main thread by the scheduler, which
makes them safer than a raw ISR — but the queue is only **8 deep**. If your
callback is slow and events arrive fast, events are dropped.

### 9.4 Deferring heavy work

```python
import micropython
from machine import Pin

def isr(p):
    micropython.schedule(handle, 0)     # run later, safely

def handle(_):
    print("safe to allocate and print here")

Pin(16, Pin.IN).irq(trigger=Pin.IRQ_FALLING, handler=isr)
```

### 9.5 Shared variables and atomicity

`count += 1` is read, add, write. An interrupt between read and write loses an
increment.

```python
from machine import disable_irq, enable_irq

st = disable_irq()
local = count
count = 0
enable_irq(st)
```

Keep interrupts disabled for microseconds, not milliseconds.

**Exercises**
1. Make your callback raise an exception. Because callbacks are deferred to the main scheduler thread, MicroPython prints a normal traceback without crashing.
2. Count edges on CA2 with a bare wire and touch it to GND. Why do you get many
   counts per touch? (Answer: contact bounce.)
3. Debounce in software: ignore edges within 20 ms of the last accepted one.

---

## 10. Files on the SD card

### 10.1 What the filesystem is

**FAT16 with directories** and 8.3 names — up to 8 characters, a dot, up to 3
more. Use uppercase by convention: `BLINK.PY`, `LOG001.TXT`.

### 10.2 The rules you must know

| Rule | Consequence |
|---|---|
| Only 4 files open at once (2 read + 2 write) | A 5th `open()` raises `OSError` |
| Modes: `"r"`, `"rb"`, `"w"`, `"wb"`, `"a"`, `"ab"` | `"a"`/`"ab"` append to end-of-file (or create if missing); mixed `"+"` modes are unsupported |
| `"w"` **truncates** an existing file | Back up first if you care |
| Seeking works on read files only | `f.seek()` on a write file raises `OSError` |

### 10.3 Basic operations

```python
import os

print(os.listdir())

with open("HELLO.TXT", "w") as f:
    f.write("first line\n")

with open("HELLO.TXT") as f:
    for line in f:
        print(line.rstrip())

print(os.stat("HELLO.TXT"))
os.remove("HELLO.TXT")
```

**Always use `with`.** It closes the file even if your code raises. On an SD
card that is the difference between a file and a corrupt directory entry.

### 10.4 Directories work

```python
import os

os.mkdir("DATA")
os.chdir("DATA")
print(os.getcwd())

with open("LOG.TXT", "w") as f:
    f.write("in a subdirectory\n")

os.chdir("..")
print(os.listdir())
```

### 10.5 Appending vs. numbered files

Use `"a"` (text) or `"ab"` (binary) to append new records to an existing file without erasing previous contents (if the file does not exist, it is created automatically):

```python
with open("LOG.TXT", "a") as f:
    f.write("another session\n")
```

When you want a separate file per run instead of one growing log, use numbered files:

```python
import os

def free_name(prefix="LOG", ext="TXT"):
    prefix = prefix[:4].upper()
    ext = ext[:3].upper()
    for n in range(10000):
        name = "%s%04d.%s" % (prefix, n, ext)
        try:
            os.stat(name)
        except OSError:
            return name          # does not exist -> ours
    raise OSError("no free name")

name = free_name()
with open(name, "w") as f:
    f.write("session data\n")
print("wrote", name)
```

### 10.7 Auto-running programs (`boot.py` and `main.py`)

When you launch `PYTHON` from SD-DOS (or press `Ctrl-D` for a soft reset), MicroPython checks the **current SD-DOS directory** for two special files before showing the `>>>` prompt:

1. **`BOOT.PY` (`boot.py`)** — runs first if present; use it for one-time setup (`gc.threshold(...)`, pin defaults, helper variables).
2. **`MAIN.PY` (`main.py`)** — runs right after `boot.py`; put your standalone project here.

Because lookup is relative to your current directory, each project folder on the SD card can have its own `main.py` — just `CD MYPROJ` at the `SD>` prompt and type `PYTHON`. You can also run any script directly from SD-DOS without entering the REPL by passing its filename (`PYTHON LAB06.PY`).

**Skipping auto-run:** If your `main.py` runs an infinite loop, send `Ctrl-C` right as `PYTHON` starts to skip `boot.py` and `main.py`, or press `Ctrl-C` while `main.py` is running to interrupt it and drop to `>>>`.

### 10.6 Hitting the file limit

```python
files = []
try:
    for i in range(6):
        files.append(open("F%d.TXT" % i, "w"))
except OSError as e:
    print("limit reached after", len(files), "files:", e)
finally:
    for f in files:
        f.close()
```

**Under the hood.** SD-DOS provides two input streams and two output streams.
That is a hardware/firmware budget, not an arbitrary restriction.

**Exercises**
1. Write a list of squares to `SQUARES.TXT`, read it back, verify.
2. Open `"X.TXT"` with `"w"`, write one line, then reopen it with `"a"` and
   write a second line. Read it back and confirm both lines are present.
3. Write a `save(name, text)` helper that copies the old file to `name.BAK`
   before writing the new one.

---

## 11. Floats and the Math ROM

### 11.1 Hardware-accelerated floating point

The 65C816 has no multiply, divide, or floating-point instruction. Normally
that makes floats very slow. The NEO has a **Math ROM** in flash bank `$25`
with hand-optimised assembly routines, and MicroPython is wired to use it.

```python
import math

print(math.sqrt(2))
print(math.sin(math.pi / 2))
print(math.log(1000) / math.log(10))
print(math.atan2(1, 1))
print(2.5 * 4.0)          # also uses the Math ROM
```

Single precision (32-bit) — the same width most MicroPython boards use.

### 11.2 Special values work properly

```python
import math

inf = float("inf")
nan = float("nan")

print(math.isnan(nan))            # True
print(math.isinf(inf))            # True
print(math.isinf(1e38 * 10.0))    # True (overflow -> +inf)
print(math.isnan(inf - inf))      # True
print(math.isnan(0.0 * inf))      # True

# Just like desktop Python, invalid domains raise Python exceptions:
# 0.0 / 0.0        -> ZeroDivisionError
# math.sqrt(-1.0)  -> ValueError: math domain error
# math.log(0.0)    -> ValueError: math domain error
```

NaN compares false against everything, including itself:

```python
nan = float("nan")
print(nan == nan)     # False
print(nan < 0)        # False
print(nan > 0)        # False
```

That is IEEE-754 behaviour, not a bug.

### 11.3 Two documented differences from desktop Python

**Very small numbers flush to zero (FTZ).** Subnormals — values below about
1.2e-38 — become zero:

```python
tiny = 1e-40
print(tiny)           # 0.0 on this port
```

**Rounding is round-to-nearest without a sticky bit.** Results can differ from
desktop Python by up to 1 ULP for basic operations and `sqrt`, and up to 2 ULP
for transcendentals. A ULP is "unit in the last place" — one step of the last
binary digit.

```python
print("%.9g" % (1.0 / 3.0))
```

Compare that against desktop Python. A tiny difference is expected and
documented, not a defect.

### 11.4 Powers

```python
print(2.0 ** 10)      # integer exponent — direct ROM routine
print(2.0 ** 0.5)     # fractional exponent — computed as exp(y * log(x))
```

### 11.5 Switching between software and hardware FPU

If your board has the optional **Teensy 4.1 NE hardware FPU** installed, the
Bank `$25` Math ROM can switch between 65C816 software math (`0`) and the
Teensy hardware FPU (`1`) at runtime — no recompilation needed.

```python
import math, neo

print("Teensy FPU present:", neo.fpu_available())
print("Active mode:", neo.fpu_mode())     # 0 = 65C816 SW, 1 = Teensy HW

if neo.fpu_available():
    neo.fpu_mode(1)                       # enable Teensy HW FPU
    print(math.sin(1.0))
    neo.fpu_mode(0)                       # switch back to 65C816 SW
```

If no Teensy FPU is detected, `neo.fpu_mode(1)` safely falls back to `0` (SW).
You can also switch modes outside Python from SD-DOS (`FPU ON` / `FPU OFF` /
`FPU STATUS`) or from the Monitor (`M 00105F`, then `/ 01` or `/ 00`) — all
three share the same flag byte at `$00:105F`.

**Exercises**
1. Compute `math.sqrt(2) ** 2`. Is it exactly 2.0? Why not?
2. Find the smallest positive `x` where `x / 2` is still non-zero. You have
   just measured the FTZ boundary.
3. Compare `math.sin(math.pi)` against 0.0. Explain the result.
4. If `neo.fpu_available()` is `True`, time 200 calls to `math.sin(1.0)`
   with `neo.fpu_mode(0)` vs `neo.fpu_mode(1)` using `time.ticks_us()`.

---

## 12. Memory and performance

### 12.1 Look before you optimise

```python
import gc
import micropython

gc.collect()
print("free:", gc.mem_free(), "used:", gc.mem_alloc())
micropython.mem_info()
```

### 12.2 Three habits

1. **Allocate at startup, reuse forever.**
2. **Call `gc.collect()` at a moment you choose**, not one the collector chooses.
3. **Avoid creating objects in loops** — especially strings.

```python
# BAD: builds a new str every iteration
for i in range(1000):
    print("value=" + str(i))

# BETTER: preallocate a buffer and reuse it
buf = bytearray(16)
mv = memoryview(buf)
```

### 12.3 `const` — free speed

```python
from micropython import const

_LED_PIN = const(4)
_MASK    = const(0x0F)
```

`const` values are substituted at compile time: no dictionary lookup, no
object. Use it for every pin number and register mask.

### 12.4 Saving RAM

- Use `array` instead of `list` for numbers.
- Use `bytes` for constants.
- Delete large temporaries and `gc.collect()`.

---

## 13. Debugging

### 13.1 Read the traceback bottom-up

```
Traceback (most recent call last):
  File "main.py", line 12, in <module>
  File "main.py", line 5, in read_sensor
ValueError: I2C device not found
```

The **last line** is the problem. The lines above are how you got there.

### 13.2 Keep the full traceback

```python
import sys

try:
    risky()
except Exception as e:
    sys.print_exception(e)      # full traceback, not just str(e)
```

### 13.3 Print debugging, done well

```python
print("t=%d state=%s v=%02X" % (time.ticks_ms(), state, value))
```

Timestamp it. Use hex for register values.

### 13.4 When there is no traceback

Suspect, in order:

1. A `mem8` write to a system region (§6.5)
2. A callback that allocated or ran too long (§9.3)
3. Stack overflow — deep recursion can hit the C stack check limit (28 KB)
4. Too many open files (§10.2)

Bisect by commenting out halves.

### 13.5 Recovering

Reset is always safe. Nothing you can do from Python damages the hardware —
worst case is a crash.

If a program runs at boot and you cannot reach the prompt, hold `Ctrl-C`
immediately after reset.

---

## 14. Labs

Eighteen labs, roughly in order. All lab files are pre-loaded on the OS SD card under `/PYLABS/LAB01.PY` through `/PYLABS/LAB18.PY`. Labs 1–9, 11–14, 16, 17, and 18 need **no wiring at all**.

---

### Lab 1 — Hello, LED

**Goal:** prove the toolchain works; learn period and duty cycle.

```python
from machine import Pin
import time

led = Pin(4, Pin.OUT)

while True:
    led.value(1)
    time.sleep_ms(200)
    led.value(0)
    time.sleep_ms(800)
```

**Under the hood.** 1000 ms period, 20 % duty cycle. Your eye averages the
pulses, so it looks dim.

**Exercises**
(a) Make it 10 % duty at 50 Hz. Can you still see flicker?
(b) Find the frequency where flicker just disappears.

---

### Lab 2 — Switch and debounce

**Goal:** learn why real inputs are messy.

```python
from machine import Pin
import time

sw = Pin(7, Pin.IN)
last = sw.value()
count = 0

while True:
    v = sw.value()
    if v != last:
        count += 1
        print("change %d -> %d" % (count, v))
        time.sleep_ms(20)        # ignore contact bounce
    last = v
    time.sleep_ms(5)
```

**Under the hood.** Mechanical contacts bounce for 1–20 ms, producing several
edges per press. Without the delay your counter over-counts.

**Exercises**
(a) Remove the 20 ms delay. Count the extra events.
(b) Count only *presses* (one direction), not both edges.

---

### Lab 3 — Card detect and the guard rail

**Goal:** meet hardware ownership.

```python
from machine import Pin
import time

sd = Pin(6, Pin.IN)
led = Pin(4, Pin.OUT)

try:
    Pin(6, Pin.OUT)
except ValueError as e:
    print("PA6 is protected:", e)

while True:
    present = sd.value()
    led.value(0 if present else 1)   # LED on when card missing
    time.sleep_ms(100)
```

**Exercises**
(a) Print a message only when the card state *changes*.
(b) Explain why driving PA6 would be a bad idea.

---

### Lab 4 — Binary counter, two ways

**Goal:** feel the cost of abstraction. Wire 8 LEDs to `PB0`–`PB7` (pins 8–15),
each through 270 Ω.

Version A — one Python call per LED:

```python
from machine import Pin
import time

leds = [Pin(8 + i, Pin.OUT) for i in range(8)]
n = 0
while True:
    for i, p in enumerate(leds):
        p.value((n >> i) & 1)
    n = (n + 1) & 0xFF
    time.sleep_ms(100)
```

Version B — one memory write:

```python
from machine import mem8
from micropython import const
import time

DRB  = const(0x00A800)
DDRB = const(0x00A802)

mem8[DDRB] = 0xFF        # all Port B pins outputs
n = 0
while True:
    mem8[DRB] = n
    n = (n + 1) & 0xFF
    time.sleep_ms(100)
```

**Under the hood.** Version A does 8 read-modify-writes plus Python loop
overhead. Version B does one store. The 65C22 has no bit-set register, so each
`p.value()` must read the port, change one bit, and write it back.

**Exercises**
(a) Benchmark both with the §7.4 `bench()` helper. Predict the speed-up first.
(b) Why can version A briefly show a wrong pattern while version B cannot?

---

### Lab 5 — Active-low LED with Signal

**Goal:** separate logic from wiring.

Wire an LED from 3.3 V through 270 Ω to `PB0` (pin 8). It lights when the pin
is **low**.

```python
from machine import Pin, Signal
import time

led = Signal(8, Pin.OUT, invert=True)

while True:
    led.value(1)     # pin goes low -> LED on
    time.sleep_ms(300)
    led.value(0)
    time.sleep_ms(300)
```

**Under the hood.** `Signal` flips the value on its way to the pin. Your intent
("on") is now independent of the wiring.

**Exercises**
(a) Move the LED's resistor to GND instead of 3.3 V. Change only `invert`.
(b) Read an active-low button through a `Signal` and make the code read
naturally.

---

### Lab 6 — Memory explorer

**Goal:** hex, addressing, ROM vs RAM, endianness.

```python
from machine import mem8

def hexdump(addr, rows=8):
    for r in range(rows):
        a = addr + r * 16
        row, text = "", ""
        for i in range(16):
            b = mem8[a + i]
            row += "%02X " % b
            text += chr(b) if 32 <= b < 127 else "."
        print("%06X  %s %s" % (a, row, text))

hexdump(0x00FFE0, 2)      # vector table
```

Then find the reset entry point:

```python
from machine import mem8, mem16

reset = mem16[0x00FFFC]
print("RESET -> $%04X" % reset)
print("bytes: %02X %02X" % (mem8[0x00FFFC], mem8[0x00FFFD]))
hexdump(0x00E000, 4)
```

**Exercises**
(a) Confirm by hand that the low byte comes first.
(b) Dump `$20:E000` (monitor in flash) and `$00:E000` (shadow SRAM). Are they
identical? Why should they be?

---

### Lab 7 — Guard rails

**Goal:** learn the memory map by being refused.

⚠️ Only run this on a **debug build**. If a write succeeds, stop immediately.

```python
from machine import mem8

REGIONS = [
    (0x000000, "monitor zero page"),
    (0x000100, "monitor stack"),
    (0x000200, "C direct page"),
    (0x000300, "C stack"),
    (0x001000, "Math ROM scratch"),
    (0x00A400, "monitor RAM"),
    (0x00E000, "monitor shadow SRAM"),
    (0x1F0000, "SD-DOS BSS"),
    (0x040000, "user RAM (should be allowed)"),
]

for addr, label in REGIONS:
    try:
        old = mem8[addr]
        mem8[addr] = old          # write back the same value
        print("%06X ALLOWED  %s" % (addr, label))
    except ValueError as e:
        print("%06X REFUSED  %s" % (addr, label))
```

Writing back the same value means even an allowed write changes nothing.

**Exercises**
(a) Explain why each refused region matters.
(b) Try `mem16[0x00FFFF]`. What error do you get, and why?

---

### Lab 8 — Two kinds of time

**Goal:** discover that "milliseconds" depend on the clock.

```python
import time
from machine import RTC, freq

print("CPU clock:", freq(), "Hz")
print("wall time:", RTC().datetime())

t0 = time.ticks_ms()
time.sleep_ms(1000)
print("ticks say:", time.ticks_diff(time.ticks_ms(), t0), "ms")
print("wall time:", RTC().datetime())
```

**Under the hood.** `ticks_ms()` counts CPU cycles. The RTC is a separate chip
with its own oscillator and does not care how fast the CPU runs.

**Exercises**
(a) Read the RTC twice, one second apart by `sleep_ms`. Confirm the seconds
field advanced by one.
(b) Time 100 RTC reads. Why is each one so slow compared with a tick read?

---

### Lab 9 — Timer metronome

**Goal:** callbacks without a loop.

```python
from machine import Pin, Timer
import time

led = Pin(4, Pin.OUT)
beats = 0

def beat(tim):
    global beats
    beats += 1
    led.toggle()

t = Timer(0)
t.init(freq=4, mode=Timer.PERIODIC, callback=beat)   # 120 BPM eighth notes
```

Check `beats` at the prompt. Then:

```python
t.deinit()
```

**Under the hood.** VIA T2 fires, the ISR latches the event, and the scheduler
runs your callback on the main thread. That is why the REPL stays responsive.

**Exercises**
(a) Change to `period=250`. Is it the same? Explain.
(b) Print inside the callback. Why is that risky in general, even though it
works here?

---

### Lab 10 — Interrupt-driven button

**Goal:** polling vs interrupts. Wire a button to **CA2 (pin 16)** with a 10 kΩ
pull-up to 3.3 V.

```python
from machine import Pin
import time

btn = Pin(16, Pin.IN)
hits = 0
last_ms = 0

def on_press(p):
    global hits, last_ms
    now = time.ticks_ms()
    if time.ticks_diff(now, last_ms) >= 20:    # debounce
        hits += 1
        last_ms = now

btn.irq(trigger=Pin.IRQ_FALLING, handler=on_press)
```

Read `hits` at the prompt. Compare with a polling version on `Pin(7)` — the
interrupt version uses no CPU while idle.

**Exercises**
(a) Try `.irq()` on `Pin(0)`. Read the error.
(b) Remove the debounce and count the extra events per press.

---

### Lab 11 — Reaction timer

**Goal:** state machine plus honest timing. No wiring — uses the onboard switch
and LED.

```python
from machine import Pin
import time
led = Pin(4, Pin.OUT)
sw  = Pin(7, Pin.IN)

while True:
    print("get ready...")
    led.off()
    time.sleep_ms(1000 + (time.ticks_us() & 0x3FF))
    led.on()
    t0 = time.ticks_us()
    while sw.value() == 0:          # wait for the switch to change
        pass
    dt = time.ticks_diff(time.ticks_us(), t0)
    print("%d ms" % (dt // 1000))
    led.off()
    time.sleep(2)
```

**Under the hood.** The busy-wait measures the *loop*, not the switch. Each
iteration costs a pin read plus interpreter overhead. Your result includes that
error.

**Exercises**
(a) Estimate the loop period from a benchmark. How much of your reaction time
is actually loop overhead?
(b) Rewrite using a `Pin(16)` interrupt and compare accuracy.

---

### Lab 12 — SD data logger

**Goal:** durable storage, numbered files, real timestamps.

```python
import os
import time
from machine import RTC, Pin

def free_name(prefix="LOG", ext="CSV"):
    prefix, ext = prefix[:4].upper(), ext[:3].upper()
    for n in range(10000):
        name = "%s%04d.%s" % (prefix, n, ext)
        try:
            os.stat(name)
        except OSError:
            return name
    raise OSError("no free name")

rtc = RTC()
sw = Pin(7, Pin.IN)
name = free_name()
print("writing", name)

with open(name, "w") as f:
    f.write("ticks_ms,switch,wall\n")
    for i in range(50):
        y, mo, d, wd, h, mi, s, _ = rtc.datetime()
        stamp = "%04d-%02d-%02d %02d:%02d:%02d" % (y, mo, d, h, mi, s)
        f.write("%d,%d,%s\n" % (time.ticks_ms(), sw.value(), stamp))
        time.sleep_ms(100)

print(os.stat(name))
```

**Under the hood.** `with` closes the file even on error. The RTC read is an
I²C transaction, so it dominates the loop time — a real measurement lesson.

**Exercises**
(a) Log only when the switch changes.
(b) Read the file back and print the longest run of identical switch values.

---

### Lab 13 — Fast sampler

**Goal:** deterministic timing by refusing to allocate.

```python
from array import array
from machine import mem8
from micropython import const
import gc
import time

N    = const(256)
DRA  = const(0x00A80F)       # VIA Port A, no handshake side effects
buf  = array('B', bytes(N))  # allocate once

gc.collect()
gc.disable()

t0 = time.ticks_us()
for i in range(N):
    buf[i] = mem8[DRA]
dt = time.ticks_diff(time.ticks_us(), t0)

gc.enable()
print("%d samples, %.1f us/sample" % (N, dt / N))
```

**Under the hood.** With the collector off and no allocation, every iteration
takes the same time. Turn `gc.enable()` on mid-capture and watch jitter appear.

**Exercises**
(a) Run with GC enabled throughout. Compare the spread.
(b) Hold the switch and re-run. Which bit changes?

---

### Lab 14 — Checksum tool

**Goal:** bytes, masking, why integrity checks exist.

```python
def checksum(name):
    s = 0
    with open(name, "rb") as f:
        while True:
            chunk = f.read(64)
            if not chunk:
                break
            for b in chunk:
                s = (s + b) & 0xFF     # keep it 8-bit, like the CPU's A register
    return s

with open("HELLO.TXT", "w") as f:
    f.write("AIM-65 NEO\n")
print("SUM8 = %02X" % checksum("HELLO.TXT"))
```

**Under the hood.** `& 0xFF` keeps the sum in 8 bits, exactly as the 65C816's
accumulator would. This is how the original AIM-65 verified cassette loads.

**Exercises**
(a) Change one character in the file and re-run. One byte different → different
checksum.
(b) Find two different files with the *same* checksum. What does that tell you
about 8-bit checksums?

---

### Lab 15 — SoftSPI loopback (`LAB15.PY`)

**Goal:** drive external SPI peripherals (74HC595, sensors, displays) using bit-banged `machine.SoftSPI` on free VIA GPIO.

```python
from machine import Pin, SoftSPI

# Wire PB1 (MOSI) to PB2 (MISO) for a loopback test
spi = SoftSPI(baudrate=100_000, polarity=0, phase=0,
              sck=Pin(8), mosi=Pin(9), miso=Pin(10))
tx = bytes([0xA5, 0x5A, 0x0F, 0xF0])
rx = bytearray(len(tx))
spi.write_readinto(tx, rx)
print("TX:", list(tx), "RX:", list(rx))
```

---

### Lab 16 — I²C bus scan and RTC read (`LAB16.PY`)

**Goal:** discover devices on the SC18IM704 I²C bus (`machine.I2C(0)`), including the onboard DS3231M RTC (`0x68`).

```python
from machine import I2C

i2c = I2C(0, freq=100_000)
devs = i2c.scan()
print("I2C devices:", [hex(a) for a in devs])
if 0x68 in devs:
    raw = i2c.readfrom_mem(0x68, 0x00, 7)
    print("DS3231M raw BCD:", [hex(b) for b in raw])
```

---

### Lab 17 — Board control with `neo` (`LAB17.PY`)

**Goal:** inspect system/heap info, toggle CPLD 1 Hz slow mode safely via the shadow register, and check SD media status.

```python
import neo, machine

print("System:", neo.sys_info())
print("Heap:", neo.mem_info())
print("SD present:", neo.sd_present(), "changed:", neo.sd_media_changed())

neo.slow_mode(True)
print("Slow mode freq:", machine.freq(), "Hz")
neo.slow_mode(False)
print("Normal freq:", machine.freq(), "Hz")
# Use neo.exit(0) to return cleanly to SD>, or neo.monitor() for Monitor <
```

---

### Lab 18 — Appending to SD-card log files (`LAB18.PY`)

**Goal:** grow persistent text and binary log files across multiple opens using `"a"` and `"ab"` mode.

```python
import struct

with open("APPLOG.TXT", "w") as f:
    f.write("seq,event\n")

for seq, label in ((1, "BOOT"), (2, "SAMPLE"), (3, "DONE")):
    with open("APPLOG.TXT", "a") as f:
        f.write("%d,%s\n" % (seq, label))

with open("APPLOG.TXT", "r") as f:
    print([line.rstrip() for line in f])

with open("APPBIN.BIN", "wb") as f:
    f.write(struct.pack("<HH", 100, 200))
with open("APPBIN.BIN", "ab") as f:
    f.write(struct.pack("<HH", 300, 400))
with open("APPBIN.BIN", "rb") as f:
    print("BIN:", struct.unpack("<HHHH", f.read()))
```

**Under the hood.** Opening with `"a"` or `"ab"` routes through the C runtime's `O_APPEND` stub to SD-DOS `SD_API_APPEND_OUT` (`$00FF7C`), which walks the FAT16 cluster chain to the last byte, preloads a partial tail sector (or advances across 512-byte/4 KB boundaries), and updates the 32-bit file size on close.

**Exercises**
(a) Re-run only the `"a"` loop without the initial `"w"` and confirm the file keeps growing.
(b) Combine Lab 12's RTC timestamp with `"a"` mode to maintain a single multi-session `EVENTS.CSV` log.

---

### Further project ideas

Traffic-light controller with a pedestrian interrupt · Morse-code sender on the
LED · capacitance meter using RC timing and `ticks_us` · SD-card hex viewer ·
PWM by software duty cycle (there is no hardware PWM) · a simple logic analyser
using Lab 13 · a stopwatch started by a CA2 interrupt.

---

## 15. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| No prompt at all | Wrong baud / device / cable | 115200 8N1 |
| Garbage characters | Baud mismatch or missing ground | Check both |
| Everything very slow | Clock in slow mode | Check `machine.freq()`; reset |
| `AttributeError: ... has no attribute 'irq'` | `.irq()` on ordinary GPIO | Use pin 16, 17, or 18 |
| `ValueError` on `Pin(6, Pin.OUT)` | PA6 is SD card detect | Use `Pin.IN` |
| `Pin.PULL_UP` not found | 65C22 has no pull-ups | External 10 kΩ resistor |
| Button reads randomly | Floating input | Add a pull-up |
| Button counts many presses | Contact bounce | Debounce (Lab 2) |
| `ValueError` on `mem8` write | Guard rail — system region | See §6.5 |
| Crash with no traceback | Poked interpreter RAM | Reset; check the memory map |
| `OSError` opening a 5th file | 4-file limit | Close one first |
| Unexpected output on `open(..., "r+")` | Mixed read/write (`+`) unsupported | Open separately with `"r"`, `"w"`, or `"a"` (§10.2) |
| `OSError` on `f.seek()` | Write files are not seekable | Reopen for reading |
| `MemoryError` | Heap full or fragmented | Preallocate; `gc.collect()` |
| Callback events dropped | Scheduler queue is 8 deep | Shorten the callback |
| Timing wildly off | Slow mode, or clock-domain confusion | §7.2 |

### FAQ

**Can I break the hardware from Python?** No — worst case is a crash. Reset.

**Why does one Python line take thousands of instructions?** Interpretation has
a cost. That cost is the price of convenience.

**Where do my variables live?** In the MicroPython heap in banks `$04`–`$1E`.
Not in the zero page you can hexdump — that belongs to the monitor.

**Why is `mem32` available on a 16-bit CPU?** Because addresses are 24-bit and
MicroPython's integers are 32-bit. Reading four bytes is just four bus cycles.

---

## 16. Appendices

### A. Pin map

| Pin | Name | Direction | Function |
|---|---|---|---|
| 0 | `PA0` | IN / OUT | Free |
| 1 | `PA1` | IN / OUT | Free |
| 2 | `PA2` | IN / OUT | Free |
| 3 | `PA3` | IN / OUT | Free |
| 4 | `PA4` | IN / OUT | **Onboard LED** |
| 5 | `PA5` | IN / OUT | Free |
| 6 | `PA6` | **IN only** | **SD card detect** (1 = present) |
| 7 | `PA7` | IN | **Onboard switch** |
| 8–15 | `PB0`–`PB7` | IN / OUT | Free |
| 16 | CA2 | IRQ | Interrupt line |
| 17 | CB1 | IRQ | Interrupt line |
| 18 | CB2 | IRQ | Interrupt line |

No internal pull-ups. 3.3 V only. Assume no pin is 5 V tolerant.

### B. Memory map — what is safe to touch

| Range | Contents | Poke? |
|---|---|---|
| `$00:0000–00FF` | Monitor zero page | ❌ |
| `$00:0100–01FF` | Monitor stack | ❌ |
| `$00:0200–0FFF` | C runtime direct page + stack | ❌ |
| `$00:1000–10FF` | Math ROM scratch | ❌ |
| `$00:1200–9FFF` | Free RAM | ⚠️ Careful |
| `$00:A000–AFFF` | Hardware I/O | ⚠️ Read side effects |
| `$00:A400–A4FF` | Monitor RAM | ❌ |
| `$00:E000–FFFF` | Monitor shadow SRAM | ❌ |
| `$04:0000–$0F:FFFF` | Free user scratch RAM | ✅ |
| `$10:0000–$1D:FFFF` | Active MicroPython split GC heap (~896 KB) | ❌ (interpreter heap) |
| `$1E:0000–$1E:FFFF` | C runtime heap | ❌ |
| `$1F:xxxx` | SD-DOS | ❌ |
| `$20:xxxx` | Flash | ❌ |
| `$25:xxxx` | Math ROM | Read only |

### C. VIA registers you will actually use

| Address | Name | Use |
|---|---|---|
| `0x00A800` | `DRB` | Port B data — write LEDs here |
| `0x00A802` | `DDRB` | Port B direction (`0xFF` = all outputs) |
| `0x00A803` | `DDRA` | Port A direction |
| `0x00A80F` | `DRA` | Port A data — **read here** (no side effects) |
| `0x00A801` | `DRAH` | Port A with handshake — avoid reading |
| `0x00A804` | `T1CL` | Reading clears the timer flag — avoid |

### D. Cheat sheet

```python
# Hardware
from machine import Pin, Signal, Timer, RTC, SoftSPI, I2C, mem8, mem16, mem32
import neo
from machine import freq, unique_id, disable_irq, enable_irq, idle

Pin(4, Pin.OUT).value(1)
Pin("PA4", Pin.OUT, value=0)
Pin(7, Pin.IN).value()
Signal(4, Pin.OUT, invert=True).value(1)
Pin(16, Pin.IN).irq(trigger=Pin.IRQ_FALLING, handler=fn)
Timer(0).init(period=500, mode=Timer.PERIODIC, callback=fn)
RTC().datetime()
freq()
neo.fpu_available(); neo.fpu_mode(1)

# Time
import time
time.sleep_ms(100)
time.ticks_diff(time.ticks_ms(), t0)

# Files
import os
os.listdir(); os.stat(n); os.remove(n)
os.mkdir(d); os.chdir(d); os.getcwd()
with open(n, "w") as f: f.write(s)   # or "a" / "ab" to append

# Memory hygiene
import gc, micropython
gc.collect(); gc.mem_free()
micropython.mem_info()
micropython.schedule(fn, 0)
from micropython import const

# Introspection
help("modules")
dir(machine)
import sys; sys.implementation
sys.print_exception(e)
```

### E. Glossary

**Active low** — a signal that is "on" when the voltage is low.
**Bank** — a 64 KB slice of the 24-bit address space.
**Bounce** — the mechanical chatter of switch contacts.
**Direct page** — the 65C816's relocatable fast scratch window.
**Duty cycle** — fraction of a period spent high.
**FTZ** — flush-to-zero; very small numbers become zero.
**Guard rail** — a check that turns a crash into an exception.
**ISR** — interrupt service routine.
**Little-endian** — low byte stored first.
**PEEK / POKE** — reading / writing a memory address directly.
**Pull-up** — a resistor defining an idle-high input.
**REPL** — the interactive Read-Eval-Print Loop.
**Scheduler** — the queue that runs deferred callbacks on the main thread.
**Small int** — an integer packed into a value, requiring no allocation.
**ULP** — unit in the last place; one step of the last binary digit.
**Vector** — an address the CPU loads on reset or interrupt.
**VIA** — the 65C22 chip providing parallel I/O and timers.

### F. Further reading

- WDC **W65C816S** datasheet — the authority on timings and vectors
- *Programming the 65816*, Eyes & Lichty
- **W65C22** VIA datasheet — read the port and timer sections
- MicroPython documentation — check each feature against your build first
- Rockwell AIM-65 User's Manual (1978)
- *MicroPython on AIM-65 NEO — Developer & API Guide* (companion volume)

---

*Happy hacking — at 4 MHz or one heartbeat per second.*
