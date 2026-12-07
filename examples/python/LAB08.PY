# Lab 8 - Two kinds of time (CPU clock domain vs DS3231M RTC)
import time
from machine import RTC, freq


def run(delay_ms=1000):
    hz = freq()
    rtc = RTC()
    dt0 = rtc.datetime()
    print("CPU clock:", hz, "Hz")
    print("wall time:", dt0)

    t0 = time.ticks_ms()
    time.sleep_ms(delay_ms)
    elapsed = time.ticks_diff(time.ticks_ms(), t0)
    dt1 = rtc.datetime()
    print("ticks say:", elapsed, "ms")
    print("wall time:", dt1)
    return hz, elapsed, dt0, dt1


if __name__ == "__main__":
    run()
