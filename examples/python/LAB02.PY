# Lab 2 - Switch and debounce (onboard PA7)
from machine import Pin
import time


def run(iterations=0, poll_ms=5, debounce_ms=20):
    sw = Pin(7, Pin.IN)
    last = sw.value()
    count = 0
    n = 0
    while iterations == 0 or n < iterations:
        v = sw.value()
        if v != last:
            count += 1
            print("change %d -> %d" % (count, v))
            time.sleep_ms(debounce_ms)
        last = v
        time.sleep_ms(poll_ms)
        n += 1
    return count


if __name__ == "__main__":
    run()
