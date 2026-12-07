# MicroPython on the AIM-65 NEO
### A Student's Guide to Low-Level Computing with a 65C816 and Python

**Draft v0.1 — December 2026**

> **Note to maintainers (remove before publishing):**
> This draft assumes the following conventions. Verify each against the actual port
> and search-replace throughout:
> - Port-specific module is named `neo` (display, keyboard, clock, mode control).
> - Memory access uses standard MicroPython `machine.mem8` / `machine.mem16`.
> - Legacy AIM-65 I/O addresses ($A400 RIOT, $A800 VIA, $AC00 PIA) are used as
>   examples — replace with the NEO memory map where it differs.
> - Monitor entry method, single-step key names, and serial baud rate are `[TBD]`.
> - `machine.Pin` / `machine.Timer` availability is `[TBD]`.

---

## Contents (Outline)

1. [Welcome: Three Ideas in One Box](#1-welcome)
2. [Getting Started](#2-getting-started)
3. [Python in Ten Minutes](#3-python-in-ten-minutes)
4. [Peeking and Poking: The `machine` Module](#4-peeking-and-poking)
5. [Time, Clocks, and Speed](#5-time-clocks-and-speed)
6. [The Display and Keyboard](#6-the-display-and-keyboard)
7. [Files on the SD Card](#7-files-on-the-sd-card)
8. [Two Machines in One: Native vs. Emulation Mode](#8-two-machines-in-one)
9. [Interrupts and Timers](#9-interrupts-and-timers)
10. [Projects](#10-projects)
11. [Troubleshooting & FAQ](#11-troubleshooting--faq)
12. [Appendices](#12-appendices)

---

## 1. Welcome

You are holding three ideas at once:

- **A computer you can see.** The AIM-65 NEO is a modern rebuild of the 1978
  Rockwell AIM-65: a real CPU, real memory chips, a 20-character LED display,
  and a keyboard — nothing hidden inside a black box.
- **A classic CPU, extended.** The WDC 65C816 is the 16-bit descendant of the
  famous 6502 (the chip in the Apple II, Commodore 64, and NES). It can also
  *pretend to be a 6502* cycle-for-cycle, so 45-year-old software still runs.
- **A modern language.** MicroPython is a small, complete Python 3 that runs
  on machines with kilobytes — not gigabytes — of memory.

With this combination you can write one line of Python and then ask:
*"What did the CPU actually do?"* — and find out, one instruction at a time.

**What you will learn**
- How a CPU, memory, and I/O chips share one address space
- How to read and write memory directly (peek/poke) from Python
- What clock speed really means — by slowing the machine to **1 Hz**
- How interrupts, timers, and files work on a small system
- The difference between an 8-bit and a 16-bit processor, hands-on

---

## 2. Getting Started

### 2.1 Two ways to use the NEO

| Mode | What you need | Best for |
|---|---|---|
| **Terminal mode** | Laptop + USB cable, terminal app at `[TBD: 115200]` baud, 8N1 | Writing programs, seeing full output |
| **Standalone mode** | NEO's own keyboard + LCD | Portable experiments, demos |

Both give you the same Python prompt. The 20-character LED display works in
both modes.

### 2.2 Your first session

Power on. You should see:

```
MicroPython v1.xx on AIM-65 NEO; 65C816 native mode
>>>
```

Type this and press Enter:

```python
>>> print("HELLO FROM 1978... AND 2026")
>>> 2 + 2
4
>>> 0xFF
255
```

`>>>` is the **REPL**: Read, Evaluate, Print, Loop. Every line you type is
compiled and run immediately.

### 2.3 Control keys you must know

| Key | Effect |
|---|---|
| `Ctrl-C` | Stop a running program |
| `Ctrl-D` | Soft reset (restarts Python, keeps your files) |
| `Ctrl-E` | Paste mode — paste a whole program, then `Ctrl-D` to run it |
| `Ctrl-B` | Back to normal REPL from paste mode |

### 2.4 Under the hood: what happens when you press Enter

```
your text → MicroPython compiler → bytecode → virtual machine
          → thousands of 65C816 machine instructions → real electrons
```

Python is not magic: it is a program (the *interpreter*) written in C,
compiled to 65C816 instructions. Keep this in mind in Chapter 5 — when you
single-step the CPU, you are stepping the *interpreter*, not your Python line.

---

## 3. Python in Ten Minutes

A whirlwind tour. Type everything — reading is not learning.

```python
# Numbers: decimal, hex ($.. becomes 0x..), and binary
a = 42
mask = 0x0F          # 15
bits = 0b1010        # 10

# Bit operations — the bread and butter of low-level work
mask << 4            # 240: shift left
0xFF & 0x0F          # 15:  AND (mask off bits)
0xA0 | 0x05          # 165: OR  (set bits)
0xFF ^ 0x0F          # 240: XOR (flip bits)

# Strings and lists
name = "NEO"
regs = ["A", "X", "Y"]
regs.append("SP")

# Loops and functions
def show_squares(n):
    for i in range(n):
        print("%d squared is %d" % (i, i * i))

show_squares(5)
```

> **Style note:** examples in this guide use `"%04X" % value` formatting
> rather than f-strings, because it is supported on every MicroPython build.

**Exercises**
1. Print the numbers 0–15 in hex using `"%02X" % i`.
2. Write `set_bit(value, n)` that returns `value` with bit `n` set.
3. What does `0b1010 & 0b0110` give? Predict, then check.

---

## 4. Peeking and Poking

This is where Python meets bare metal. The 65C816 sees **one flat address
space**: RAM, ROM, and I/O chips all answer to addresses. Reading an address
is called *peeking*; writing it is *poking*.

### 4.1 Reading memory

```python
import machine

machine.mem8[0x0000]        # read one byte
machine.mem16[0xFFFC]       # read two bytes (little-endian)
machine.mem8[0x0030] = 0x42 # poke a byte into RAM
```

### 4.2 A real discovery: where does the CPU start?

When the 65C816 is reset, it reads the **RESET vector** — a 16-bit address
stored at `$FFFC`/`$FFFD` — and jumps there. Let's ask the hardware:

```python
import machine

reset = machine.mem16[0xFFFC]
print("On reset, the CPU jumps to $%04X" % reset)
```

You just read the same two bytes the silicon reads. That address lives in
the monitor ROM. `[TBD: expected value on NEO]`

### 4.3 Memory-mapped I/O

There are no special "print to display" wires. The display controller is a
chip that *listens to certain addresses*. Writing a byte there is how
characters appear. Example (legacy AIM-65 map — confirm for NEO):

| Chip | Addresses | Job |
|---|---|---|
| 6532 RIOT | `$A400–$A4FF` | Keyboard scan, monitor RAM |
| 6522 VIA | `$A800–$A80F` | Printer / user port, timers |
| 6520 PIA | `$AC00–$AC0F` | 20-character display |

> ⚠️ **Warning:** poking random addresses can crash the interpreter — it
> lives in that same RAM! Poke only addresses you know are safe (I/O
> registers, or scratch RAM reserved for you: `[TBD: safe scratch range]`).
> A crash is not damage: press reset.

**Exercises**
1. Read the IRQ vector at `$FFFE` and the NMI vector at `$FFFA`.
2. Peek 16 bytes of the monitor ROM at the RESET address. What do you see?
3. See Project 1: build a `hexdump()` tool.

---

## 5. Time, Clocks, and Speed

### 5.1 Ordinary time

```python
import time

time.sleep_ms(500)          # wait half a second
t0 = time.ticks_ms()
# ... do work ...
elapsed = time.ticks_diff(time.ticks_ms(), t0)
```

Always use `ticks_diff()` — tick counters wrap around, and it handles that.

### 5.2 The clock dial: 1 Hz to 8 MHz

The NEO's unique feature: you can change the CPU clock **while it runs**.

```python
import neo

neo.clock()                 # current speed in Hz
neo.clock(8_000_000)        # full speed
neo.clock(1)                # ONE instruction-step per second
```

| Setting | Feels like |
|---|---|
| `8_000_000` | Faster than the original AIM-65 (1 MHz) |
| `1_000_000` | Historically accurate 1978 speed |
| `50` | You can watch the keyboard scan sweep |
| `1` | You can watch the machine *think* |

> `[TBD: whether ticks_ms tracks wall time or CPU cycles at slow clocks —
> this determines how the benchmark in Project 4 behaves. Document it here;
> either answer is a great teaching moment.]`

### 5.3 Single-step and the pulse button

From the machine-code monitor `[TBD: how to enter — key/command]` you can:

- **Single-step**: execute exactly one 65C816 instruction, show all registers
- **Pulse button**: advance one instruction per press — a hand-cranked CPU

> **How it works:** a CPLD watches the bus and raises **NMI** (Non-Maskable
> Interrupt) after every *user* instruction. The monitor's own code is
> exempt, so it can print registers between your steps. This is the same
> trick 1970s single-board computers used — implemented in modern logic.

> **Reality check:** one Python statement can be *thousands* of CPU
> instructions. Single-stepping shows you the interpreter at work. To study
> small instruction sequences, write them in the monitor's assembler instead.

**Exercises**
1. Run a `for` loop printing numbers at `neo.clock(5)`. Watch the display.
2. Estimate: at 1 MHz and ~4 cycles/instruction, how many instructions/second?
3. Enter the monitor, single-step 10 instructions, and write down what PC does.

---

## 6. The Display and Keyboard

### 6.1 The 20/40 model

The LED display shows **20 characters**. Behind it is a **40-character
buffer** — a window you can slide:

```
buffer:  [..........40 characters..........]
window:   [====20 shown====]                 offset 0
window:        [====20 shown====]            offset 10
window:             [====20 shown====]       offset 20 (max)
```

```python
import neo

neo.display("HELLO, WORLD!")     # show immediately (≤20 chars)
neo.message("MICROPYTHON ON THE 65C816 - AIM-65 NEO!")  # load buffer (≤40)
neo.scroll(0)                    # window at start
neo.scroll(20)                   # window at far right
```

### 6.2 A scrolling marquee

```python
import neo, time

msg = "MICROPYTHON ON THE 65C816 - AIM-65 NEO!"   # 39 chars
neo.message(msg)
while True:
    for pos in range(len(msg) - 19):   # 0 .. len-20
        neo.scroll(pos)
        time.sleep_ms(250)
```

Stop it with `Ctrl-C`.

### 6.3 Reading keys

```python
import neo

k = neo.key()        # returns a character, or None if no key pressed
```

Echo everything typed on the NEO keyboard to the terminal:

```python
import neo

while True:
    k = neo.key()
    if k:
        print(k, end="")
```

(In terminal mode, plain `input()` also works for line-based entry.)

**Exercises**
1. Make the marquee bounce left-right instead of wrapping.
2. Show a live counter on the display: `neo.display("%d" % n)`.
3. See Project 2: a reaction-time game.

---

## 7. Files on the SD Card

### 7.1 The rules of this filesystem

The NEO filesystem is deliberately simple — you can understand *all* of it:

- **Flat:** no folders. Every file lives in one directory (a 2 KB index).
- **8.3 names:** up to 8 characters, a dot, 3-character extension.
  Use uppercase by convention: `BLINK.PY`, `LOG001.TXT`.
- **No overwriting:** creating a file that exists is an error. To replace a
  file you must `os.remove()` it first — or pick a new name. This protects
  your data from accidents.
- The first 64 MB of the card is reserved for emulation-mode disks
  (Chapter 8). The firmware handles this; your files live after it.
- The directory is small: keep the file count modest (dozens, not thousands).

### 7.2 Basic operations

```python
import os

os.listdir()                 # ['MAIN.PY', 'BLINK.PY', ...]

f = open("NOTES.TXT", "w")   # create new file (fails if it exists!)
f.write("remember: bit 7 is the sign bit\n")
f.close()

f = open("NOTES.TXT", "r")
print(f.read())
f.close()

os.remove("NOTES.TXT")       # delete
```

### 7.3 The safe-save pattern

Because overwriting is refused, use a helper:

```python
import os

def save(name, text):
    if name in os.listdir():
        os.remove(name)      # explicit: out with the old
    with open(name, "w") as f:
        f.write(text)        # in with the new
```

Or keep history with numbered names — see Project 3.

### 7.4 Programs that run at power-on

If a file named `MAIN.PY` exists on the card, MicroPython runs it at boot
(after `BOOT.PY`, if present). This is how you make a standalone gadget:
save your marquee or game as `MAIN.PY`, power the NEO from a battery, done.

> Tip: while developing, keep an escape hatch — e.g. skip the main loop if
> a key is held at boot `[TBD: document the port's recovery procedure]`.

**Exercises**
1. Save a list of squares to `SQUARES.TXT`, then read it back.
2. Try to create the same file twice. Read the error. Why is this a feature?
3. See Project 5: a checksum tool.

---

## 8. Two Machines in One

The 65C816 has two personalities:

| | **Emulation mode** | **Native mode** |
|---|---|---|
| Acts like | A 6502 (1975!) | A 16-bit CPU |
| Registers | 8-bit A, X, Y | 16-bit A, X, Y (or 8-bit, your choice) |
| Address space | 64 KB | 16 MB (24-bit, banked) |
| Stack | Fixed at `$0100` | Movable, any size |
| Runs | Original AIM-65 monitor & BASIC ROMs | MicroPython (this guide) |

- **MicroPython runs in native mode.**
- Switching modes is done from the monitor `[TBD: command]`, not from Python.
- In emulation mode the machine is a faithful AIM-65: 64 KB map, original
  ROM software, the reserved SD area from Chapter 7 as its "disk".

**Why care?** You can run the *same experiment* on both personalities —
for example, the Chapter 4 vector-peek works identically, because the
65C816 keeps the 6502's vector locations in emulation mode. Compatibility
is a design decision you can observe, not just a marketing word.

`[TBD: neo.mode() — report current mode from Python, if implemented]`

---

## 9. Interrupts and Timers

### 9.1 The idea

An **interrupt** makes the CPU stop mid-task, run a small handler, and
resume — so hardware can get attention without being polled in a loop.
The 65C816 has:

- **IRQ** — normal, maskable interrupt (timers, I/O chips)
- **NMI** — non-maskable; can't be ignored (the NEO's single-step uses it!)
- **RESET** — the big one; reads the vector you found in Chapter 4

Handlers are found through **vectors** in ROM (Appendix D).

### 9.2 A periodic timer in Python

`[TBD: confirm machine.Timer support in the port]`

```python
from machine import Timer

t = Timer(0)
t.init(period=1000, mode=Timer.PERIODIC,
       callback=lambda tim: print("tick"))
# ... REPL stays usable; 'tick' prints every second ...
t.deinit()
```

> **Under the hood:** each tick, a hardware timer asserts IRQ, the CPU
> pushes PC and status, reads the IRQ vector, and ends up in MicroPython's
> scheduler — which eventually calls *your* lambda. One `print`, four
> layers of machinery.

**Rules for interrupt callbacks:** keep them short; no file writes; allocate
nothing if you can help it. `[TBD: port-specific limits]`

**Exercises**
1. Blink the display from a timer while the REPL stays free.
2. Combine timer + `neo.key()`: a stopwatch started by a keypress.

---

## 10. Projects

Each project is small enough to type in one sitting. Do them in order —
they build on each other.

### Project 1 — Memory Explorer
**Learn:** hex, addressing, ROM vs RAM.

```python
import machine

def hexdump(addr, rows=8):
    for r in range(rows):
        a = addr + r * 16
        row = ""
        text = ""
        for i in range(16):
            b = machine.mem8[a + i]
            row += "%02X " % b
            text += chr(b) if 32 <= b < 127 else "."
        print("%04X  %s %s" % (a, row, text))

hexdump(0xFFFA, 1)     # the vector table!
hexdump(0x0000, 4)     # zero page — watch it change as you type!
```

**Try next:** dump the first bytes of the monitor ROM at the address you
found in Chapter 4. Compare with the ROM listing.

### Project 2 — Reaction Timer
**Learn:** polling, ticks, randomness, state.

```python
import neo, time, random

neo.display("GET READY...")
time.sleep_ms(random.randint(1000, 4000))
neo.display("PRESS ANY KEY!")
t0 = time.ticks_ms()
while neo.key() is None:
    pass
dt = time.ticks_diff(time.ticks_ms(), t0)
neo.display("%d MS" % dt)
print("Reaction time: %d ms" % dt)
```

**Try next:** best-of-5 with the average shown on the display. Is your
reaction time different at `neo.clock(1000)`? Why?

### Project 3 — SD Data Logger
**Learn:** files, the no-overwrite rule, numbered names.

```python
import os

def next_name():
    files = os.listdir()
    for n in range(1, 1000):
        name = "LOG%03d.TXT" % n
        if name not in files:
            return name
    raise OSError("directory full")

name = next_name()
with open(name, "w") as f:
    for i in range(10):
        f.write("sample %d\n" % i)   # replace with real readings later
print("wrote", name)
```

**Try next:** log your reaction times from Project 2, one file per session.
List the card and read your history back.

### Project 4 — The Clock-Speed Lab
**Learn:** what MHz actually buys you.

```python
import neo, time

def bench():
    t0 = time.ticks_ms()
    x = 0
    for i in range(10000):
        x += i
    return time.ticks_diff(time.ticks_ms(), t0)

for hz in (8_000_000, 1_000_000, 100_000):
    neo.clock(hz)
    print("%8d Hz -> %d ms" % (hz, bench()))
neo.clock(8_000_000)               # always restore full speed!
```

**Try next:** plot ms vs. Hz on graph paper. Is it a straight line? Predict
the time at 500 kHz, then measure. `[TBD: adjust discussion to how ticks
behave at slow clocks on this port]`

### Project 5 — File Checksum Tool
**Learn:** bytes, masking, why integrity checks exist.

```python
def checksum(name):
    s = 0
    with open(name, "rb") as f:
        while True:
            chunk = f.read(64)
            if not chunk:
                break
            for b in chunk:
                s = (s + b) & 0xFF   # keep it 8-bit, like the CPU's A register
    return s

print("SUM8 = %02X" % checksum("MAIN.PY"))
```

**Try next:** change one character in a file (safe-save pattern!) and
re-run. One byte different → different checksum. This is how the original
AIM-65 verified cassette tape loads.

---

## 11. Troubleshooting & FAQ

| Symptom | Likely cause | Fix |
|---|---|---|
| Everything is *very* slow | Clock left at a low setting | `neo.clock(8_000_000)` or reset |
| `OSError` when creating a file | Name exists — overwriting is refused | `os.remove()` first, or new name |
| Display shows the wrong 20 chars | Scroll offset left non-zero | `neo.scroll(0)` |
| Program won't stop | Tight loop | `Ctrl-C`; if clock is at 1 Hz, be patient or reset |
| REPL dead after a poke | You poked interpreter RAM | Reset — no harm done |
| `MAIN.PY` runs at boot, can't get REPL | Autostart loop | `[TBD: recovery key/procedure]` |
| Garbage in terminal | Baud mismatch | `[TBD: baud]`, 8N1 |
| Keyboard letters ignored in terminal mode | Focus in terminal window | Click the 3D scene / `[TBD]` |

**FAQ**

- *Can I break the hardware from Python?* No — worst case is a crash. Reset.
- *Why does one Python line take thousands of instructions?* See §2.4.
  Interpretation has a cost; that cost is the price of convenience.
- *Where do my variables live?* In interpreter-managed RAM. The zero page
  you can hexdump is the interpreter's own fast scratchpad.
- *Can I write 65C816 assembly?* Yes — in the monitor `[TBD: assembler
  notes / calling machine code from Python, if supported]`.

---

## 12. Appendices

### A. Module cheat sheet

| Module | Purpose | Key calls |
|---|---|---|
| `machine` | Hardware access | `mem8[a]`, `mem16[a]`, `Timer` `[TBD]`, `Pin` `[TBD]` |
| `neo` | NEO-specific `[TBD names]` | `clock(hz)`, `display(s)`, `message(s)`, `scroll(n)`, `key()` |
| `time` | Delays & measurement | `sleep_ms`, `ticks_ms`, `ticks_diff` |
| `os` | SD filesystem | `listdir`, `remove`, `open` |
| `micropython` | Internals | `const`, `mem_info`, `alloc_emergency_exception_buf` |
| `gc` | Memory hygiene | `gc.collect()`, `gc.mem_free()` |

### B. Memory map (DRAFT — verify against NEO hardware)

| Range | Contents |
|---|---|
| `$000000–$0000FF` | Zero page (interpreter scratch — look, don't poke) |
| `$000100–$0001FF` | 6502-style stack (emulation mode) |
| `$00xxxx–$xxxxxx` | RAM `[TBD: size]` |
| `$00A400–$00A4FF` | 6532 RIOT — keyboard `[TBD]` |
| `$00A800–$00A80F` | 6522 VIA — timers/user port `[TBD]` |
| `$00AC00–$00AC0F` | Display PIA `[TBD]` |
| `$00E000–$00FFFF` | Monitor ROM `[TBD]` |
| SD / USB interface | `[TBD: co-processor interface registers]` |

### C. 65C816 registers & status flags

Registers: **A** (accumulator, 8/16-bit), **X**, **Y** (index, 8/16-bit),
**SP** (stack pointer), **PC** (program counter), **P** (status),
**DBR** (data bank), **DP** (direct page — the movable "zero page").

Status flags (native mode): `N V M X D I Z C`

| Flag | Meaning |
|---|---|
| N | Negative (bit 7 of result) |
| V | Overflow (signed arithmetic) |
| M | Memory/accumulator size: 1 = 8-bit, 0 = 16-bit |
| X | Index register size: 1 = 8-bit, 0 = 16-bit |
| D | Decimal (BCD) mode |
| I | IRQ disable |
| Z | Zero result |
| C | Carry |

In emulation mode, M and X are effectively fixed at 1 — a 6502.

### D. Vector table

| Vector | Emulation | Native | Purpose |
|---|---|---|---|
| COP | `$FFF4` | `$FFE4` | Co-processor / software trap |
| BRK | `$FFF6` | `$FFE6` | Break instruction |
| ABORT | `$FFF8` | `$FFE8` | Aborted instruction |
| NMI | `$FFFA` | `$FFEA` | Non-maskable interrupt (single-step!) |
| RESET | `$FFFC` | `$FFFC` | Power-on / reset start address |
| IRQ | `$FFFE` | `$FFEE` | Normal interrupt |

### E. Glossary

**Bytecode** — compact instructions the MicroPython VM executes.
**Direct page** — the 65C816's relocatable zero page.
**IRQ / NMI** — interrupt requests; NMI cannot be masked.
**Memory-mapped I/O** — hardware registers accessed as memory addresses.
**Peek / Poke** — reading / writing a memory address directly.
**REPL** — the interactive Read-Eval-Print Loop.
**Vector** — a stored address the CPU loads on reset/interrupt.
**Zero page** — first 256 bytes; fast because addresses fit in one byte.

### F. Further reading

- WDC **W65C816S** datasheet — the authoritative reference (free from WDC)
- *Programming the 65816*, Eyes & Lichty — the classic textbook
- **MicroPython documentation** — docs.micropython.org (library reference)
- Rockwell **AIM-65 User's Manual** (1978) — scans archived online
- The **AIM-65 NEO Monitor Manual** `[TBD: link]` — single-step, assembler,
  mode switching, SD commands

---

*Happy hacking — at 8 MHz or one heartbeat per second.*
