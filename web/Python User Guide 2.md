# MicroPython on the NEO 65C816
### A User Guide for Students of Low-Level & Embedded Computing

| | |
|---|---|
| **Document version** | 0.1 (draft) |
| **Firmware version** | `TODO(port): e.g. MicroPython v1.2x / neo-port rN` |
| **Board revision** | `TODO(port)` |
| **Last updated** | `TODO(port)` |
| **Licence** | `TODO(port)` |

> **TODO(port):** Text marked `TODO(port)` is a placeholder. Do not ship this
> guide until Appendix F is empty.

---

## Table of contents

1. [Introduction](#1-introduction)
2. [Getting started](#2-getting-started)
3. [The hardware](#3-the-hardware)
4. [What is in this port](#4-what-is-in-this-port)
5. [Python essentials for embedded work](#5-python-essentials-for-embedded-work)
6. [Talking to hardware](#6-talking-to-hardware)
7. [Files and storage](#7-files-and-storage)
8. [Low-level access](#8-low-level-access)
9. [Interrupts and timing](#9-interrupts-and-timing)
10. [Memory and performance](#10-memory-and-performance)
11. [Debugging](#11-debugging)
12. [Lab projects](#12-lab-projects)
13. [Troubleshooting](#13-troubleshooting)
- [Appendix A — Pin map](#appendix-a--pin-map)
- [Appendix B — Memory map](#appendix-b--memory-map)
- [Appendix C — 65C816 vector table](#appendix-c--65c816-vector-table)
- [Appendix D — REPL cheat sheet](#appendix-d--repl-cheat-sheet)
- [Appendix E — Glossary](#appendix-e--glossary)
- [Appendix F — Placeholder checklist](#appendix-f--placeholder-checklist)

---

## 1. Introduction

### 1.1 What you are holding

The NEO is a small single-board computer built around the **WDC W65C816S**, a
16-bit descendant of the 6502. It runs at up to **8 MHz**, and — unusually — you
can slow it all the way down to **1 Hz** or clock it *one pulse at a time* with
a button. The CPU, the buses and the peripherals are all real, exposed, and
slow enough to watch.

On top of that runs **MicroPython**: a small, complete Python 3 implementation
designed for microcontrollers. You get an interactive prompt, a filesystem,
and drivers for the peripherals — but you are never more than one function
call away from the actual address bus.

### 1.2 Why Python on a 65C816?

Because the two ends of the stack teach different things:

- **Python** removes the ceremony. You can blink an LED, scan an I²C bus, or
  log data to an SD card in five lines, and spend your attention on the
  *protocol* rather than on linker scripts.
- **The 65C816** removes the abstraction. There is no MMU hiding memory from
  you, no OS hiding the CPU from you, and no cache hiding timing from you.
  When you write `mem8[0xA400]`, one byte moves on one bus cycle.

The goal of this guide is to keep sliding between those two levels until they
stop feeling like different subjects.

### 1.3 Who this is for

Students who can already write a little Python (variables, `if`, `for`,
functions) and who want to understand what a computer *actually does*. No
assembly language, C, or electronics experience is assumed — but you will
pick up some of each.

### 1.4 What you need

- The NEO board and a **3.3 V**-capable USB–serial lead or USB cable
  (`TODO(port): which connector / cable`)
- A laptop with a terminal emulator, **or** the NEO's own LCD and keyboard
- A breadboard, LEDs, 270 Ω–1 kΩ resistors, tactile switches, jumper wires
- Optional but recommended: a multimeter; a cheap logic analyser

### 1.5 Conventions used in this guide

| Convention | Meaning |
|---|---|
| `$B11B`, `0xB11B` | Hexadecimal. `$` is the 65xx tradition, `0x` the Python one. |
| `%10110001` | Binary |
| `>>>` | Something you type at the MicroPython prompt |
| **Under the hood** | What the hardware is really doing |
| ⚠️ | Can damage hardware or lose data |
| `TODO(port)` | Value not yet confirmed for this board |

---

## 2. Getting started

### 2.1 Power and safety

⚠️ **The NEO is a 3.3 V system.** Unless Appendix A explicitly says a pin is
5 V tolerant, assume it is **not**. Connecting a 5 V sensor output directly to
a NEO input can destroy the pin or the chip.

⚠️ Never drive an LED without a series resistor. Worked example for a red LED
(≈2.0 V forward drop) at 5 mA:

```
R = (3.3 V − 2.0 V) / 0.005 A = 260 Ω  →  use 270 Ω (nearest standard value)
```

⚠️ Per-pin and per-port current limits are in Appendix A. Total port current
is a *shared* budget — eight LEDs at 10 mA each is 80 mA, which may exceed it.

### 2.2 Connecting a terminal

`TODO(port): confirm device name, baud rate, and whether USB is CDC-ACM or a
USB–serial bridge.`

| OS | Typical device | Command |
|---|---|---|
| macOS | `/dev/tty.usbmodem*` | `screen /dev/tty.usbmodemXXXX 115200` |
| Linux | `/dev/ttyACM0` | `picocom -b 115200 /dev/ttyACM0` |
| Windows | `COM3` | PuTTY → Serial → 115200 |

Settings: **115200 baud, 8 data bits, no parity, 1 stop bit, no flow control**
(`TODO(port)`).

To exit `screen`: `Ctrl-A` then `k`. To exit `picocom`: `Ctrl-A` then `Ctrl-X`.

### 2.3 Standalone mode

With the LCD and keyboard attached, the NEO boots to the same Python prompt
without a laptop. `TODO(port): document key mapping — how to type `Ctrl-C`,
`Ctrl-D`, and characters not on the matrix keyboard.`

The original 20-character display shows `TODO(port): status/boot messages`,
while the LCD shows the full REPL.

### 2.4 Your first prompt

Press reset. You should see something like:

```
MicroPython v1.2x on 2026-xx-xx; NEO-65C816 with W65C816S
Type "help()" for more information.
>>>
```

Try:

```python
>>> print("Hello, 1978!")
Hello, 1978!
>>> 2 ** 10
1024
>>> import sys
>>> sys.implementation
(name='micropython', version=(1, 2x, 0), ...)
```

If you get nothing, see §13.

### 2.5 Four keystrokes that run your day

| Keys | Effect |
|---|---|
| `Ctrl-C` | Interrupt the running program |
| `Ctrl-D` | Soft reset — re-runs `boot.py` and `main.py` |
| `Ctrl-E` | Paste mode: paste a whole block, then `Ctrl-D` to run it |
| `Ctrl-A` | Raw REPL (used by upload tools, not by humans) |

### 2.6 The edit–run loop

Three workflows, in increasing order of comfort:

1. **Paste mode.** Write code in your editor, `Ctrl-E`, paste, `Ctrl-D`.
   Nothing is saved — perfect for experiments.
2. **Save to the board.** Put your program in `main.py` (§7.4) so it runs at
   boot. Use `mpremote` or `TODO(port): your upload tool`:
   ```
   mpremote connect /dev/tty.usbmodemXXXX fs cp main.py :main.py
   ```
3. **Freeze into firmware.** For code you never change, freezing compiles it
   into the firmware image and saves RAM (§10.5).

---

## 3. The hardware

### 3.1 Block diagram

```
        +-------------------------------------------+
        |                 W65C816S                  |
        |  A[23:0]  D[7:0]  PHI2  R/W  IRQ  NMI     |
        +----+---------+------+-----+----+---+------+
             |         |      |     |    |   |
     +-------v---+ +---v---+ ++-----+  +-v---v------+
     | Address   | | RAM   | |         | CPLD       |
     | decode    | |       | |         | clock gen, |
     | (CPLD)    | |       | |         | single-step|
     +---+-------+ +-------+ |         +------------+
         |                   |
   +-----+------+-------+----+-----+--------+
   |            |       |          |        |
+--v---+   +----v-+ +---v----+ +---v---+ +--v----+
| ROM  |   | I/O  | | Display| | SD    | | USB / |
| mon. |   | chips| | LCD/LED| | card  | | UART  |
+------+   +------+ +--------+ +-------+ +-------+
```

`TODO(port): replace with the real block diagram and part numbers.`

### 3.2 A 65C816 primer for Python programmers

Five facts are enough to start:

1. **24-bit addresses, 16 MB space.** Addresses are written `$BBAAAA`: a
   16-bit *bank* (`BB`) and a 16-bit *offset* (`AAAA`). Memory is organised as
   256 banks of 64 KB.
2. **Two modes.** *Emulation mode* behaves like a 6502 (8-bit accumulator,
   64 KB visible, stack fixed at `$0100–$01FF`). *Native mode* gives 16-bit
   registers and the full address space. MicroPython runs in
   `TODO(port): native / emulation` mode; the monitor lets you switch.
3. **Registers.** `A` (accumulator), `X` and `Y` (index), `S` (stack pointer),
   `D` (direct page), `DB` (data bank), `PB` (program bank), `P` (status flags).
4. **The direct page.** A 256-byte window that instructions can reach with
   short, fast addressing. Think "the CPU's favourite scratchpad". It is
   relocatable via `D`.
5. **Little-endian.** A 16-bit value `$1234` is stored as bytes `34 12`.
   You will meet this constantly in §8.

**Status flags in `P`** (bit 7 → bit 0): `N V M/X B D I Z C`
— negative, overflow, memory-width/index-width, break, decimal, IRQ-disable,
zero, carry.

### 3.3 Memory map (summary)

See Appendix B for the authoritative table. The shape of it:

| Region | Contents |
|---|---|
| `$00:0000–…` | Direct page, stack, MicroPython heap (`TODO(port)`) |
| `…` | RAM |
| `…` | I/O: peripheral chips |
| `…` | SD card / display window |
| `$00:E000–FFFF` | Monitor ROM + vectors (`TODO(port)`) |

### 3.4 The clock is an experiment, not a constant

The NEO can run at **8 MHz down to 1 Hz**, plus a **single-pulse** button.
This is a teaching instrument, not a party trick:

- At **1 Hz** you can watch an LED-counter program advance one instruction per
  second with a logic probe on the bus.
- In **pulse mode** you can step a single bus cycle and read the address LEDs.
- The monitor's **single-step** logic uses a CPLD to raise **NMI** after each
  *user* instruction — but not while monitor code runs (§9.5).

Set the clock via `TODO(port): front-panel control / monitor command`.
`machine.freq()` is `TODO(port): implemented / not implemented` — on this
board the clock is normally owned by the hardware, not by Python.

---

## 4. What is in this port

MicroPython is a *subset* of Python 3 plus hardware modules. This port is a
subset of MicroPython. Be honest with yourself about which one you are using.

### 4.1 Feature matrix

> **TODO(port):** Verify every row against the actual build. Delete rows that
> do not apply and set the status column. Suggested legend:
> ✅ available · ⚠️ limited · ❌ not built in · ❓ unconfirmed

| Feature | Status | Notes |
|---|---|---|
| `sys`, `gc`, `time` | ❓ | Core |
| `machine.Pin`, `.irq()` | ❓ | |
| `machine.mem8/16/32` | ❓ | `mem32` may be absent on a 16-bit port |
| `machine.UART` | ❓ | |
| `machine.I2C` | ❓ | hardware or bit-bang? |
| `machine.SPI` | ❓ | hardware or bit-bang? |
| `machine.Timer`, `PWM` | ❓ | how many channels? |
| `machine.ADC` | ❓ | external chip? |
| `machine.WDT` | ❓ | |
| `array`, `collections`, `struct` | ❓ | |
| `json` | ❓ | |
| `re` | ❓ | usually omitted to save flash |
| `asyncio` | ❓ | |
| `_thread` | ❓ | almost certainly ❌ |
| Floating point | ❓ | 32-bit? 64-bit? none? |
| Native/viper emitter | ❓ | likely ❌ on this CPU |
| Inline assembler | ❓ | see §8.5 |
| `neo` board module | ❓ | monitor/clock/display helpers |

Run this to find out for real:

```python
>>> help("modules")
```

### 4.2 Know your integers

On a 32-bit MicroPython port, small integers are 31 bits. On a 16-bit port the
width may differ, and this changes what your code can do.

```python
import sys
print(sys.implementation)
print("maxsize:", sys.maxsize)
print("small int bits:", sys.maxsize.bit_length())
print("float?", end=" ")
try:
    print(1.0 / 3.0)
except Exception as e:
    print("no:", e)
```

**Under the hood.** A "small int" is stored *inside* the object pointer
instead of pointing at a heap object — zero allocation, one CPU instruction to
add. Exceed the width and MicroPython transparently switches to a heap-
allocated big integer: correct, but slower and it allocates. In a tight loop
or an ISR, that difference matters (§10).

### 4.3 Differences from desktop Python that will bite you

- No `pip`, no standard library beyond the modules listed above.
- `print()` goes to the serial port, not a window.
- Memory is finite and *fragmentable*; allocation can fail mid-program.
- Interrupt handlers cannot do everything (§9.3).
- Files are on an SD card with 8.3 names and no directories (§7).

---

## 5. Python essentials for embedded work

Skip to §6 if you are comfortable with Python. Do read §5.3 and §5.4 either way.

### 5.1 Ten-minute refresher

```python
name = "NEO"                 # str
count = 0                    # int
ratio = 0.5                  # float (if supported)
ok = True                    # bool
pins = [0, 1, 2, 3]          # list  — mutable, allocates
point = (3, 4)               # tuple — fixed
cfg = {"baud": 115200}       # dict

for i in range(8):           # 0..7
    print(i, hex(i), bin(i))

def blink(n, times=3):
    for _ in range(times):
        pass
    return n * 2
```

### 5.2 Bit operations — the embedded dialect

You will use these more than arithmetic.

```python
x = 0b1011_0010

x & 0x0F        # mask low nibble      -> 0x02
x | 0x01        # set bit 0
x & ~0x02       # clear bit 1  (~ is NOT)
x ^ 0x80        # toggle bit 7
(x >> 4) & 1    # read bit 4           -> 0 or 1
1 << 3          # bit 3 as a value     -> 8
```

Idiom worth memorising — set a field without disturbing its neighbours:

```python
def set_field(reg, value, shift, width):
    mask = ((1 << width) - 1) << shift
    return (reg & ~mask) | ((value << shift) & mask)
```

### 5.3 `bytes`, `bytearray`, `array`, `memoryview`

| Type | Mutable | Allocates | Use for |
|---|---|---|---|
| `bytes` | no | once | constants, protocol frames |
| `bytearray` | yes | once | reusable buffers |
| `array.array` | yes | once | numeric samples (`'b'`,`'h'`,`'i'`…) |
| `memoryview` | — | a little | slicing a buffer *without copying* |

```python
from array import array

buf = bytearray(8)              # allocate ONCE
buf[0] = 0xA5
samples = array('h', [0] * 256) # 256 signed 16-bit slots

mv = memoryview(buf)
mv[2:4] = b'\x01\x02'           # no copy of the whole buffer
```

**Under the hood.** `list` of 256 ints costs 256 pointers *plus* an object per
value that isn't a small int. `array('h', …)` costs exactly 512 bytes, laid out
contiguously, like a C array. On a small heap this is the difference between
working and `MemoryError`.

### 5.4 `struct` — decoding hardware data

Sensors return bytes; `struct` turns them into numbers.

```python
import struct
raw = b'\x34\x12\xCD\xAB'
lo, hi = struct.unpack("<HH", raw)   # '<' little-endian, 'H' uint16
print(hex(lo), hex(hi))              # 0x1234 0xabcd
print(struct.pack("<h", -2))         # b'\xfe\xff'
```

---

## 6. Talking to hardware

Everything lives in `machine`. Import it once:

```python
from machine import Pin
```

### 6.1 Digital output

```python
led = Pin(0, Pin.OUT)     # TODO(port): pin numbering scheme
led.value(1)
led.off()
led.toggle()              # if available
```

**Under the hood.** `led.value(1)` is a read-modify-write on a peripheral
port register: read the byte, OR in one bit, write it back. That is *three*
bus cycles minimum, and it is not atomic — an interrupt between the read and
the write can lose an update. §6.2 and Lab 2 make this visible.

### 6.2 Digital input and pull resistors

```python
btn = Pin(8, Pin.IN, Pin.PULL_UP)
print(btn.value())        # 1 = released, 0 = pressed (active low)
```

A floating input reads noise. `PULL_UP` ties it weakly to 3.3 V so an
unpressed button reads a solid `1`, and pressing it connects the pin to ground
for a solid `0`. This is why almost every button in existence is *active low*.

### 6.3 UART — serial

```python
from machine import UART
uart = UART(1, baudrate=9600)      # TODO(port): which UART is free?
uart.write(b"AT\r\n")
if uart.any():
    print(uart.read())
```

⚠️ UART 0 is normally the REPL. Do not repurpose it while learning.

### 6.4 I²C — two wires, many chips

```python
from machine import I2C, Pin
i2c = I2C(0, scl=Pin(2), sda=Pin(3), freq=100_000)   # TODO(port)
print([hex(a) for a in i2c.scan()])
```

I²C needs pull-ups (typically 4.7 kΩ) on **both** SCL and SDA. Many breakout
boards include them; two boards with pull-ups in parallel can be too strong.

### 6.5 SPI — fast, four wires

```python
from machine import SPI, Pin
spi = SPI(1, baudrate=1_000_000, polarity=0, phase=0)  # TODO(port)
cs = Pin(4, Pin.OUT, value=1)
cs(0)
spi.write(b'\x9F')
cs(1)
```

`polarity` and `phase` select *when* data is sampled relative to the clock
edge. Get them wrong and you read garbage that looks almost right. The
datasheet's timing diagram is the only authority.

### 6.6 Timers and PWM

```python
from machine import Timer, PWM, Pin

t = Timer(0)                                   # TODO(port): timer IDs
t.init(period=100, mode=Timer.PERIODIC,
       callback=lambda t: print("tick"))

pwm = PWM(Pin(5), freq=1000, duty_u16=32768)   # 50 %
```

`duty_u16` is 0–65535, so 32768 ≈ half. Frequency maths:

```
f_out = f_timer / (prescaler × period)
```

### 6.7 ADC and watchdog

```python
from machine import ADC, WDT
adc = ADC(Pin(6))                 # TODO(port): external ADC? channel numbers?
print(adc.read_u16())

wdt = WDT(timeout=2000)           # must feed within 2 s or the board resets
wdt.feed()
```

⚠️ Once started, a watchdog usually **cannot be stopped** except by reset.
Test with a short timeout deliberately, then lengthen it.

---

## 7. Files and storage

### 7.1 The filesystem is deliberately simple

The NEO's SD card uses a **flat** filesystem:

- **No directories.** One flat list of files.
- **8.3 names**: up to 8 characters, a dot, up to 3 characters — `LOG0001.CSV`.
- A fixed-size **2 KB directory** held in a reserved area
  (`TODO(port): size, entry format, max file count`).
- The directory is **re-read from the card** for each operation rather than
  cached in RAM, so a card swap or an interrupted write cannot leave you
  acting on stale metadata.
- **Existing files are never silently overwritten.** Pick a new name.

These are constraints, not defects: they make the on-card format small enough
to read with a hex editor and understand in an afternoon — which is the point.

### 7.2 Basic operations

```python
import os

print(os.listdir())
print(os.stat("LOG0001.CSV"))

with open("HELLO.TXT", "w") as f:
    f.write("first line\n")

with open("HELLO.TXT") as f:
    for line in f:
        print(line.rstrip())

os.remove("HELLO.TXT")
```

Always use `with`. It closes the file even if your code raises, which on an SD
card is the difference between a file and a corrupt directory entry.

### 7.3 Never overwrite: pick a free name

```python
import os

def free_name(prefix="LOG", ext="CSV"):
    """Return the first unused 8.3 name like LOG0000.CSV."""
    prefix = prefix[:4].upper()
    ext = ext[:3].upper()
    for n in range(10000):
        name = "%s%04d.%s" % (prefix, n, ext)
        try:
            os.stat(name)
        except OSError:
            return name            # does not exist -> ours
    raise OSError("no free name")

print(free_name())
```

### 7.4 Boot scripts

| File | When it runs | Put here |
|---|---|---|
| `boot.py` | once, at power-up, before the REPL | hardware setup, safety defaults |
| `main.py` | after `boot.py`, if it exists | your application |

Keep `boot.py` tiny and boring. If it crashes you may lose the REPL — see
§11.5 for safe boot.

### 7.5 Sync before you pull the card

```python
import os
f = open("DATA.CSV", "a")
f.write("1,2,3\n")
f.flush()
os.sync()          # TODO(port): available? else close() + fsync per file
f.close()
```

⚠️ SD cards buffer writes internally. Yanking power mid-write can corrupt
blocks the card was reorganising, not just your file.

---

## 8. Low-level access

This is the section the rest of the guide has been building toward.

### 8.1 PEEK and POKE

```python
from machine import mem8, mem16

v = mem8[0xA400]          # read one byte
mem8[0xA400] = 0x55       # write one byte
w = mem16[0x00FFFC]       # read 16 bits, little-endian
```

⚠️ These bypass every safety check. Writing to the wrong address will crash
the interpreter, corrupt the heap, or hang the board. Read Appendix B first.

**Under the hood.** `mem8[a]` compiles to a load from an absolute address.
There is no bounds check, no permission check, no translation. One
instruction, one bus cycle. This is exactly what `PEEK` did in 1978.

### 8.2 Lab-ready hex dump

```python
from machine import mem8

def hexdump(addr, length=128, width=16):
    for base in range(addr, addr + length, width):
        vals = [mem8[base + i] for i in range(width)]
        h = " ".join("%02X" % v for v in vals)
        a = "".join(chr(v) if 32 <= v < 127 else "." for v in vals)
        print("%06X  %s  |%s|" % (base, h, a))

hexdump(0x00FFE0, 32)     # the vector table
```

### 8.3 Reading the vectors (endianness, for real)

```python
from machine import mem8

def vec(a):
    return mem8[a] | (mem8[a + 1] << 8)     # low byte first

print("RESET -> $%04X" % vec(0x00FFFC))
print("NMI   -> $%04X" % vec(0x00FFFA))
print("IRQ   -> $%04X" % vec(0x00FFFE))
```

Now dump those bytes with `hexdump` and confirm by hand that the low byte
really is first. Doing this once is worth a chapter of reading.

### 8.4 Banks, direct page, and 24-bit addresses

A 24-bit address as an integer:

```python
def far(bank, offset):
    return ((bank & 0xFF) << 16) | (offset & 0xFFFF)

print(hex(far(0x01, 0x2000)))    # 0x12000
```

`TODO(port): document whether mem8/16 accept full 24-bit addresses, and how
the port's data bank register is set. If they do not, show the windowing
mechanism here.`

### 8.5 Assembly and mixed-language code

`TODO(port): state exactly which of these the port supports, and delete the
others. Do not leave students guessing.`

- **Inline assembler decorator** — upstream MicroPython supports this only for
  some architectures. If this port adds `@micropython.asm_65816`, document the
  register/argument convention and give one worked example here.
- **Frozen bytecode** — compile `.py` into the firmware. Saves RAM, no new
  language. Almost certainly available.
- **C module** — add a function in C, rebuild. The usual answer for "this loop
  must be fast".
- **Calling monitor ROM** — see §8.6.

Template for a C module (fill in from your build):

```c
/* TODO(port): real example from the port's source tree */
static mp_obj_t neo_bench(mp_obj_t n_obj) {
    mp_int_t n = mp_obj_get_int(n_obj);
    /* ... */
    return mp_obj_new_int(n);
}
static MP_DEFINE_CONST_FUN_OBJ_1(neo_bench_obj, neo_bench);
```

### 8.6 Working with the monitor

The NEO's monitor is still there underneath Python. It gives you memory
examine/modify, single-step, and slow-clock control.

`TODO(port): document`
- how to drop from Python to the monitor and return;
- which monitor routines are safe to call from Python (re-entrancy, direct
  page and stack expectations, register width on entry/exit);
- the calling convention and a worked example;
- which routines will corrupt the MicroPython heap if called naively.

Suggested shape of the helper module:

```python
import neo
neo.monitor()                  # leave Python, enter monitor
neo.clock_hz(1)                # 1 Hz
neo.step()                     # execute one instruction
neo.display("HELLO")           # 20-character display
```

---

## 9. Interrupts and timing

### 9.1 The idea

Polling asks "are we there yet?" thousands of times a second. An interrupt
lets the hardware tap the CPU on the shoulder. The 65C816 has:

| Signal | Maskable | Typical use on NEO |
|---|---|---|
| `IRQ` | yes (`I` flag) | peripherals, timers |
| `NMI` | no | single-step logic (CPLD), emergency |
| `ABORT` | no | bus faults (`TODO(port)`) |
| `RESET` | no | power-on, watchdog |

On an interrupt the CPU pushes `P` and `PC` (plus registers, per mode) and
jumps through a vector — Appendix C.

### 9.2 A pin interrupt

```python
from machine import Pin
import micropython

micropython.alloc_emergency_exception_buf(100)

btn = Pin(8, Pin.IN, Pin.PULL_UP)
hits = 0

def on_press(p):
    global hits
    hits += 1

btn.irq(trigger=Pin.IRQ_FALLING, handler=on_press)

while True:
    print(hits)
```

`alloc_emergency_exception_buf` reserves memory so that if your handler
raises, you still get a readable traceback instead of silence.

### 9.3 The rules of ISR writing

Inside a handler you **must not**:

- allocate memory (`print`, string formatting, list growth, big ints all can);
- do slow work;
- assume the main program's data structures are consistent.

You **should**: set a flag or increment a counter, and return.

The safe pattern is to defer:

```python
import micropython
from machine import Pin

def isr(p):
    micropython.schedule(handle, 0)     # run later, outside the ISR

def handle(_):
    print("safe to allocate here")

Pin(8, Pin.IN, Pin.PULL_UP).irq(trigger=Pin.IRQ_FALLING, handler=isr)
```

### 9.4 Shared variables and atomicity

`count += 1` is read, add, write. An interrupt between read and write loses an
increment. Protect the smallest possible region:

```python
from machine import disable_irq, enable_irq

st = disable_irq()
local = count
count = 0
enable_irq(st)
```

Keep interrupts disabled for microseconds, not milliseconds — you will drop
events and upset the REPL.

### 9.5 Single-step and the NMI trick

The NEO's CPLD raises **NMI after each user instruction**, but suppresses it
while monitor code executes — otherwise the debugger would debug itself.

`TODO(port): explain how the CPLD distinguishes user from monitor code
(address range? a flip-flop set by the monitor?), how to enable/disable it
from Python, and what the student sees.`

This is a rare chance to watch a program execute *one instruction at a time*
on real silicon. Lab 12 uses it.

---

## 10. Memory and performance

### 10.1 Look before you optimise

```python
import gc, micropython

gc.collect()
print("free:", gc.mem_free(), "used:", gc.mem_alloc())
micropython.mem_info()      # add 1 for a full heap dump
```

### 10.2 The heap and the garbage collector

MicroPython uses a mark-and-sweep collector. When allocation fails it pauses
your program to find unreachable objects. That pause is unpredictable — which
is fine for a datalogger and unacceptable for a step pulse.

Three habits:

1. **Allocate at startup, reuse forever.**
2. **`gc.collect()` at a moment you choose**, not one the GC chooses.
3. **Avoid creating objects in loops** — especially strings.

```python
# BAD: builds a new str every iteration
for i in range(1000):
    print("value=" + str(i))

# BETTER: one reusable buffer
buf = bytearray(16)
mv = memoryview(buf)
for i in range(1000):
    n = ... # format into buf, write mv
```

### 10.3 `const` — free speed

```python
from micropython import const

_LED_PIN = const(0)
_MASK    = const(0x0F)
```

`const` values are substituted at compile time: no dictionary lookup, no
object. Use it for every pin number and register mask.

### 10.4 Measure, don't guess

```python
import time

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

Always use `ticks_diff()` — the tick counters wrap around, and plain
subtraction gives nonsense when they do.

### 10.5 Saving RAM

- Freeze stable code into firmware.
- `array` instead of `list` for numbers.
- `bytes` for constants, not `str` where bytes will do.
- Delete large temporaries and `gc.collect()`.
- Turn off features you don't use in `mpconfigport.h`.

---

## 11. Debugging

### 11.1 Read the traceback bottom-up

```
Traceback (most recent call last):
  File "main.py", line 12, in <module>
  File "main.py", line 5, in read_sensor
ValueError: I2C device not found
```

The **last line** is the problem; the lines above are how you got there.

### 11.2 Catching exceptions without losing them

```python
import sys

try:
    risky()
except Exception as e:
    sys.print_exception(e)      # full traceback, not just str(e)
```

### 11.3 Print debugging, done well

```python
print("t=%d state=%s v=%02X" % (time.ticks_ms(), state, value))
```

Include a timestamp and use hex for register values. `%02X` on a byte beats a
decimal number every time you are comparing against a datasheet.

### 11.4 Slow the machine down

This board's superpower. When a bug is timing-related:

1. Drop the clock to **1 Hz** and watch the LEDs advance.
2. Use **pulse mode** to step individual bus cycles.
3. Put a logic analyser on `PHI2`, `R/W`, and the address lines and compare
   against the 65C816 datasheet's timing diagram.

`TODO(port): exact controls / monitor commands for each.`

### 11.5 Recovering a board that won't give you a prompt

`TODO(port): document the real safe-boot procedure. Typical options:`

- Hold `TODO` at reset to skip `boot.py`/`main.py`.
- Connect within the first `TODO` ms and press `Ctrl-C` repeatedly.
- Boot from the monitor and rename `main.py`.
- Reflash over USB / from the SD card.

### 11.6 When Python isn't enough

If it crashes with no traceback, suspect: a bad `mem8` write (§8.1), stack
overflow, heap corruption from a monitor call (§8.6), or an ISR that allocated
(§9.3). Bisect by commenting out halves.

---

## 12. Lab projects

Twelve labs, roughly in order of difficulty. Each has a **goal**, **code**,
**under the hood**, and **exercises**. Pin numbers are `TODO(port)`.

---

### Lab 1 — Hello, blink

**Goal:** prove the toolchain works; learn period and duty cycle.

```python
from machine import Pin
import time

led = Pin(0, Pin.OUT)

while True:
    led.value(1)
    time.sleep_ms(200)
    led.value(0)
    time.sleep_ms(800)
```

**Under the hood.** Period 1000 ms, on-time 200 ms → 20 % duty cycle. The LED
looks dimmer than at 100 % because your eye averages. `sleep_ms` yields to the
runtime; a busy-wait would not.

**Exercises.** (a) Make it 10 % duty at 50 Hz — can you still see flicker?
(b) Replace `sleep_ms` with a `for` loop delay and measure the difference with
the clock at 1 Hz.

---

### Lab 2 — Binary counter, two ways

**Goal:** feel the cost of abstraction.

```python
from machine import Pin
import time

leds = [Pin(i, Pin.OUT) for i in range(8)]
n = 0
while True:
    for i, p in enumerate(leds):
        p.value((n >> i) & 1)
    n = (n + 1) & 0xFF
    time.sleep_ms(100)
```

Now the direct version — one write instead of eight:

```python
from machine import mem8
from micropython import const
import time

PORT = const(0x0000)      # TODO(port): real GPIO output register
n = 0
while True:
    mem8[PORT] = n
    n = (n + 1) & 0xFF
    time.sleep_ms(100)
```

**Under the hood.** Version A: 8 × (read, OR/AND, write) plus Python loop
overhead. Version B: one store. Benchmark both with §10.4, then run at 1 Hz
and count bus cycles on the analyser.

**Exercises.** (a) Predict the speed-up, then measure. (b) Why can version A
glitch and version B cannot?

---

### Lab 3 — Button: polling, debounce, interrupt

**Goal:** learn why real inputs are messy.

```python
from machine import Pin
import time

btn = Pin(8, Pin.IN, Pin.PULL_UP)
last, count = 1, 0

while True:
    v = btn.value()
    if last == 1 and v == 0:       # falling edge
        count += 1
        print("press", count)
        time.sleep_ms(20)          # ignore contact bounce
    last = v
    time.sleep_ms(5)
```

**Under the hood.** Mechanical contacts bounce for 1–20 ms, producing several
edges per press. Without debounce your counter over-counts. Note this is
*edge detection*, not level detection.

**Exercises.** (a) Remove the debounce and count the extra events.
(b) Convert to `Pin.irq` (§9.2) — why does bouncing get worse, and how would
you debounce in software without blocking?

---

### Lab 4 — Hex dump and the reset vector

**Goal:** read real memory; prove endianness to yourself.

Use §8.2 and §8.3. Then:

```python
from machine import mem8

def vec(a):
    return mem8[a] | (mem8[a + 1] << 8)

reset = vec(0x00FFFC)
print("RESET -> $%04X" % reset)
print("first bytes at reset:")
print(" ".join("%02X" % mem8[reset + i] for i in range(8)))
```

**Under the hood.** The CPU's very first act after reset is to load `PC` from
`$FFFC/D`. You just read the same two bytes it did.

**Exercises.** (a) Find the opcode in a 65C816 opcode table — does it match?
(b) Dump the monitor ROM and find a readable ASCII string.

---

### Lab 5 — Shift register (74HC595): bit-bang, then SPI

**Goal:** own a serial protocol before you use a peripheral for it.

```python
from machine import Pin
import time

data  = Pin(1, Pin.OUT)
clock = Pin(2, Pin.OUT)
latch = Pin(3, Pin.OUT)

def shift_out(byte):
    for i in range(8):
        data.value((byte >> (7 - i)) & 1)   # MSB first
        clock.value(1)
        clock.value(0)
    latch.value(1)
    latch.value(0)

for n in range(256):
    shift_out(n)
    time.sleep_ms(80)
```

**Under the hood.** 8 data bits, each sampled on the clock's rising edge;
the latch edge copies the shift register to the outputs. That is SPI mode 0
with a manual chip select — exactly what §6.5 does in hardware.

**Exercises.** (a) Rewrite with `machine.SPI`. (b) Time both at 8 MHz; how
many CPU cycles per bit does each cost?

---

### Lab 6 — I²C bus scanner and temperature logger

**Goal:** discover devices; read a register; decode two's complement.

```python
from machine import I2C, Pin
import struct, time

i2c = I2C(0, scl=Pin(2), sda=Pin(3), freq=100_000)
found = i2c.scan()
print("devices:", [hex(a) for a in found])

ADDR = 0x48          # TODO: your sensor
REG  = 0x00

while True:
    raw = i2c.readfrom_mem(ADDR, REG, 2)
    counts = struct.unpack(">h", raw)[0]     # big-endian signed 16
    print("%.2f C" % (counts / 256.0))       # TODO: sensor's scale factor
    time.sleep(1)
```

**Under the hood.** `scan()` sends a START plus each 7-bit address and looks
for ACK. A missing pull-up shows up as an empty scan; a wrong address shows up
as `OSError`.

**Exercises.** (a) Remove the pull-ups and observe the failure. (b) Log to SD
using Lab 9.

---

### Lab 7 — UART command interpreter

**Goal:** build the smallest possible "operating system".

```python
from machine import UART, Pin
import sys

uart = UART(1, baudrate=9600)
led = Pin(0, Pin.OUT)
buf = b""

COMMANDS = {
    "ON":   lambda: led.value(1),
    "OFF":  lambda: led.value(0),
    "PING": lambda: uart.write(b"PONG\r\n"),
}

while True:
    if uart.any():
        buf += uart.read(uart.any())
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            cmd = line.strip().upper().decode()
            fn = COMMANDS.get(cmd)
            if fn:
                fn()
                uart.write(b"OK\r\n")
            else:
                uart.write(b"ERR\r\n")
```

**Under the hood.** At 9600 baud one byte takes ≈1.04 ms (10 bits). Bytes
arrive whether or not you are ready — hence buffering and framing on `\n`.

**Exercises.** (a) Add `STAT` returning free RAM. (b) What happens if you send
a 1000-character line? Bound the buffer.

---

### Lab 8 — Breathing LED and the frequency maths

**Goal:** connect a number in code to a waveform on a pin.

```python
from machine import PWM, Pin
import time

pwm = PWM(Pin(5), freq=1000, duty_u16=0)

while True:
    for d in range(0, 65536, 1024):
        pwm.duty_u16(d)
        time.sleep_ms(8)
    for d in range(65535, -1, -1024):
        pwm.duty_u16(d)
        time.sleep_ms(8)
```

**Under the hood.** Above ~100 Hz your eye integrates the pulses, so duty
cycle becomes brightness. Perceived brightness is non-linear — try a gamma
curve, `duty = (x/65535)**2 * 65535`.

**Exercises.** (a) Find the lowest frequency where flicker disappears.
(b) Do the same with `sleep_ms` toggling and compare CPU load.

---

### Lab 9 — SD datalogger that never overwrites

**Goal:** durable storage with a filesystem you can understand.

```python
import os, time

def free_name(prefix="LOG", ext="CSV"):
    prefix, ext = prefix[:4].upper(), ext[:3].upper()
    for n in range(10000):
        name = "%s%04d.%s" % (prefix, n, ext)
        try:
            os.stat(name)
        except OSError:
            return name
    raise OSError("no free name")

name = free_name()
print("writing", name)

with open(name, "w") as f:
    f.write("ms,value\n")
    for i in range(100):
        f.write("%d,%d\n" % (time.ticks_ms(), i))
        if i % 10 == 0:
            f.flush()
        time.sleep_ms(50)

print(os.stat(name))
```

**Under the hood.** `flush()` pushes Python's buffer to the card; the card may
still buffer internally. Count the directory entries before and after — the
2 KB directory is a fixed budget, so file *count* is limited as well as size.

**Exercises.** (a) Fill the directory and handle the error gracefully.
(b) Read the raw directory sectors with the monitor and decode one entry by
hand.

---

### Lab 10 — Reaction timer

**Goal:** state machines and honest timing.

```python
from machine import Pin
import time, urandom

led = Pin(0, Pin.OUT)
btn = Pin(8, Pin.IN, Pin.PULL_UP)

while True:
    print("get ready...")
    led.off()
    time.sleep_ms(1000 + urandom.getrandbits(10))
    led.on()
    t0 = time.ticks_us()
    while btn.value():
        pass
    dt = time.ticks_diff(time.ticks_us(), t0)
    print("%d ms" % (dt // 1000))
    led.off()
    time.sleep(2)
```

**Under the hood.** The busy-wait measures the *loop*, not the button: each
iteration costs a pin read plus interpreter overhead. At 1 Hz this is
comically wrong — a lesson in what your clock rate really buys you.

**Exercises.** (a) Rewrite with `Pin.irq` and compare accuracy.
(b) Estimate the polling loop's period from your benchmark.

---

### Lab 11 — Fast sampler with a preallocated buffer

**Goal:** deterministic timing by refusing to allocate.

```python
from array import array
from machine import Pin
from micropython import const
import gc, time

N     = const(256)
PORT  = const(0x0000)          # TODO(port): GPIO input register
buf   = array('B', bytes(N))   # allocate once

gc.collect()
gc.disable()                   # no surprises during capture

t0 = time.ticks_us()
for i in range(N):
    buf[i] = mem8[PORT]
dt = time.ticks_diff(time.ticks_us(), t0)

gc.enable()
print("%d samples, %.1f us/sample" % (N, dt / N))
```

**Under the hood.** With GC off and no allocation, every iteration takes the
same time. Turn `gc.enable()` on mid-capture and watch the jitter appear.

**Exercises.** (a) Plot the jitter with and without GC. (b) Move the loop into
C (§8.5) and measure again.

---

### Lab 12 — Watch the CPU think

**Goal:** use the variable clock and single-step to see one instruction
execute.

```python
from machine import Pin
import time

leds = [Pin(i, Pin.OUT) for i in range(8)]
n = 0
while True:
    for i, p in enumerate(leds):
        p.value((n >> i) & 1)
    n = (n + 1) & 0xFF
    time.sleep_ms(500)
```

Procedure (`TODO(port): exact controls`):

1. Run it at 8 MHz — a blur.
2. Drop to **1 Hz** — individual LED changes become visible.
3. Enable **single-step** (CPLD NMI, §9.5) and use the monitor to examine the
   GPIO register between instructions.
4. Compare the address on the bus with the disassembly.

**Under the hood.** You are watching fetch–decode–execute happen. Nothing in
this guide is more valuable than the ten minutes you spend here.

**Exercises.** (a) Count the bus cycles for one `p.value()` call.
(b) Find the read-modify-write from Lab 2 on the analyser.

---

### Further project ideas

Traffic-light controller with pedestrian interrupt · ultrasonic range finder
with `time_pulse_us` · SPI OLED text display · Morse-code sender ·
capacitance meter using RC timing · SD-card hex viewer · two-board UART chat ·
PWM servo sweep · simple logic analyser using Lab 11.

---

## 13. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| No prompt at all | wrong baud / device / cable | §2.2; try 115200 8N1 |
| Garbage characters | baud mismatch or ground missing | check both |
| Prompt, then nothing on reset | `boot.py`/`main.py` crash | safe boot §11.5 |
| `ImportError: no module named …` | not in this build | §4.1, `help("modules")` |
| `MemoryError` | heap full or fragmented | §10; preallocate; freeze |
| Random crashes after `mem8` write | wrote over heap or I/O | Appendix B; reset |
| `i2c.scan()` returns `[]` | no pull-ups, wrong pins/addr | §6.4 |
| SPI reads garbage | wrong mode or CS timing | datasheet timing diagram |
| Button counts multiple presses | bounce | Lab 3 |
| IRQ handler silently dies | allocated in ISR | §9.3 |
| File corrupt after power loss | not flushed/synced | §7.5 |
| `OSError` on file create | directory full or name exists | §7.3 |
| Board resets periodically | watchdog not fed | §6.7 |
| Timing wildly off | clock set to 1 Hz | §3.4 |

---

## Appendix A — Pin map

> **TODO(port):** complete from the schematic.

| Pin / GPIO | Function | Alt functions | 5 V tolerant | Max mA | Notes |
|---|---|---|---|---|---|
| 0 | | | | | |
| … | | | | | |

**Power rails:** `TODO` · **Total port budget:** `TODO` · **Reserved pins
(REPL, SD, display):** `TODO`

## Appendix B — Memory map

> **TODO(port):** complete and mark which regions are safe to PEEK/POKE.

| Start | End | Size | Contents | R/W | Safe to poke? |
|---|---|---|---|---|---|
| `$000000` | | | direct page | | ⚠️ |
| | | | stack | | ❌ |
| | | | MicroPython heap | | ❌ |
| | | | RAM | | ⚠️ |
| | | | I/O | | ⚠️ |
| `$00E000` | `$00FFFF` | 8 K | monitor ROM | R | ❌ |

## Appendix C — 65C816 vector table

Bank 0. Native mode is used when `E=0`; emulation vectors when `E=1`.

| Address | Native mode | Emulation mode |
|---|---|---|
| `$FFE4` | COP | — |
| `$FFE6` | BRK | — |
| `$FFE8` | ABORT | — |
| `$FFEA` | NMI | — |
| `$FFEE` | IRQ | — |
| `$FFF4` | — | COP |
| `$FFF8` | — | ABORT |
| `$FFFA` | (reserved) | NMI |
| `$FFFC` | (reserved) | **RESET** |
| `$FFFE` | (reserved) | IRQ/BRK |

All vectors are 16-bit, little-endian. `TODO(port): confirm against the WDC
W65C816S datasheet and note which the NEO's CPLD intercepts.`

## Appendix D — REPL cheat sheet

| Keys | Action |
|---|---|
| `Ctrl-A` | raw REPL |
| `Ctrl-B` | normal REPL |
| `Ctrl-C` | interrupt |
| `Ctrl-D` | soft reset / end paste |
| `Ctrl-E` | paste mode |
| `Tab` | complete |

```python
help("modules")        # what exists
help(machine)          # what it can do
dir(obj)               # attributes
gc.mem_free()
micropython.mem_info(1)
sys.print_exception(e)
```

## Appendix E — Glossary

**Bank** 64 KB slice of the 24-bit address space · **Direct page** fast
256-byte scratch window · **Duty cycle** fraction of a period spent high ·
**ISR** interrupt service routine · **Little-endian** low byte first ·
**PEEK/POKE** direct memory read/write · **Pull-up** resistor defining an idle
high · **REPL** read-eval-print loop · **Small int** integer packed into a
value, no allocation · **Two's complement** signed binary encoding ·
**Vector** address the CPU loads into `PC` on an event · **Watchdog** timer
that resets a hung system.

## Appendix F — Placeholder checklist

Ship-blocking items:

- [ ] Firmware/board version block
- [ ] §2.2 terminal device, baud, cable
- [ ] §2.3 standalone key map
- [ ] §3.1 real block diagram
- [ ] §3.3 / App. B memory map + safe-poke column
- [ ] §3.4 clock control procedure
- [ ] §4.1 full feature matrix verified against the build
- [ ] §4.2 integer width and float support measured
- [ ] §6 all pin numbers, peripheral IDs, channel counts
- [ ] §7.1 directory size, entry format, file-count limit
- [ ] §8.4 24-bit addressing behaviour of `mem8/16/32`
- [ ] §8.5 which of asm/frozen/C is actually supported
- [ ] §8.6 monitor interop: entry, return, safe routines
- [ ] §9.5 CPLD single-step details
- [ ] §11.5 safe-boot procedure
- [ ] App. A pin map with electrical limits
- [ ] App. C vectors confirmed
- [ ] Every lab run on real hardware and output pasted in

## Further reading

- WDC **W65C816S** datasheet — the authority on timings and vectors
- *Programming the 65816*, David Eyes & Ron Liechty
- MicroPython documentation — check each feature against §4.1 first
- Your peripheral chips' datasheets — read the timing diagrams
- The NEO monitor source and schematic — the real documentation
