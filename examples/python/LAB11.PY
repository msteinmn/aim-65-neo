# Lab 11 - Reaction timer (onboard LED PA4 + switch PA7)
from machine import Pin
import time


def run(rounds=0, base_ms=1000, wait_ms=2000, max_poll=0):
    led = Pin(4, Pin.OUT)
    sw = Pin(7, Pin.IN)
    times = []
    r = 0
    while rounds == 0 or r < rounds:
        print("get ready...")
        led.off()
        time.sleep_ms(base_ms + (time.ticks_us() & 0x3FF))
        led.on()
        t0 = time.ticks_us()
        polls = 0
        while sw.value() == 0:
            polls += 1
            if max_poll > 0 and polls >= max_poll:
                break
        dt = time.ticks_diff(time.ticks_us(), t0)
        ms = dt // 1000
        print("%d ms" % ms)
        times.append(ms)
        led.off()
        if wait_ms > 0:
            time.sleep_ms(wait_ms)
        r += 1
    return times


if __name__ == "__main__":
    run()
