# Lab 1 - Hello, LED (onboard PA4)
from machine import Pin
import time


def run(cycles=0, on_ms=200, off_ms=800):
    led = Pin(4, Pin.OUT)
    n = 0
    while cycles == 0 or n < cycles:
        led.value(1)
        time.sleep_ms(on_ms)
        led.value(0)
        time.sleep_ms(off_ms)
        n += 1
    return n


if __name__ == "__main__":
    run()
