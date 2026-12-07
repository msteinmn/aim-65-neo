# Lab 7 - Memory write guard rails (debug builds)
from machine import mem8

REGIONS = (
    (0x000000, "monitor zero page"),
    (0x000100, "monitor stack"),
    (0x000200, "C direct page"),
    (0x000300, "C stack"),
    (0x001000, "Math ROM scratch"),
    (0x00A400, "monitor RAM"),
    (0x00E000, "monitor shadow SRAM"),
    (0x1F0000, "SD-DOS BSS"),
    (0x040000, "user RAM"),
)


def run():
    results = []
    for addr, label in REGIONS:
        try:
            old = mem8[addr]
            mem8[addr] = old
            print("%06X ALLOWED  %s" % (addr, label))
            results.append((addr, "ALLOWED"))
        except ValueError:
            print("%06X REFUSED  %s" % (addr, label))
            results.append((addr, "REFUSED"))
    return results


if __name__ == "__main__":
    run()
