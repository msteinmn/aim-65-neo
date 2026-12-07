# Lab 6 - Memory explorer (24-bit PEEK & RESET vector)
from machine import mem8, mem16


def hexdump(addr, rows=2):
    for r in range(rows):
        a = addr + r * 16
        row, text = "", ""
        for i in range(16):
            b = mem8[a + i]
            row += "%02X " % b
            text += chr(b) if 32 <= b < 127 else "."
        print("%06X  %s %s" % (a, row, text))


def run():
    hexdump(0x00FFE0, 2)
    reset = mem16[0x00FFFC]
    lo = mem8[0x00FFFC]
    hi = mem8[0x00FFFD]
    print("RESET -> $%04X" % reset)
    print("bytes: %02X %02X" % (lo, hi))
    return reset, lo, hi


if __name__ == "__main__":
    run()
