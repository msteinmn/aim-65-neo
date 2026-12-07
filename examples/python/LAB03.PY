# Lab 3 - Card detect and the PA6 guard rail
from machine import Pin
import time


def run(iterations=0, delay_ms=100):
    sd = Pin(6, Pin.IN)
    led = Pin(4, Pin.OUT)
    protected = False

    try:
        Pin(6, Pin.OUT)
    except ValueError as e:
        protected = True
        print("PA6 is protected:", e)

    n = 0
    present = 0
    while iterations == 0 or n < iterations:
        present = sd.value()
        led.value(0 if present else 1)
        time.sleep_ms(delay_ms)
        n += 1
    return protected, present


if __name__ == "__main__":
    run()
