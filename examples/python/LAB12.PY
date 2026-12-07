# Lab 12 - SD data logger (numbered CSV + RTC timestamps)
import os
import time
from machine import RTC, Pin


def free_name(prefix="LOG", ext="CSV"):
    prefix = prefix[:4].upper()
    ext = ext[:3].upper()
    for n in range(10000):
        name = "%s%04d.%s" % (prefix, n, ext)
        try:
            os.stat(name)
        except OSError:
            return name
    raise OSError("no free name")


def run(samples=50, delay_ms=100):
    rtc = RTC()
    sw = Pin(7, Pin.IN)
    name = free_name()
    print("writing", name)

    with open(name, "w") as f:
        f.write("ticks_ms,switch,wall\n")
        for _ in range(samples):
            y, mo, d, wd, h, mi, s, _ = rtc.datetime()
            stamp = "%04d-%02d-%02d %02d:%02d:%02d" % (y, mo, d, h, mi, s)
            f.write("%d,%d,%s\n" % (time.ticks_ms(), sw.value(), stamp))
            if delay_ms > 0:
                time.sleep_ms(delay_ms)

    st = os.stat(name)
    print(st)
    return name, st


if __name__ == "__main__":
    run()
