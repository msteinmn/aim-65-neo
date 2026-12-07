# Lab 5 - Active-low LED with Signal (PB0)
from machine import Pin, Signal
import time


def run(cycles=0, delay_ms=300):
    led = Signal(8, Pin.OUT, invert=True)
    n = 0
    while cycles == 0 or n < cycles:
        led.value(1)
        time.sleep_ms(delay_ms)
        led.value(0)
        time.sleep_ms(delay_ms)
        n += 1
    return led.value()


if __name__ == "__main__":
    run()
