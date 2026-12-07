# Lab 4 - Binary counter, two ways (PB0-PB7)
from machine import Pin, mem8
from micropython import const
import time

DRB = const(0x00A800)
DDRB = const(0x00A802)


def run_pins(steps=0, delay_ms=100):
    leds = [Pin(8 + i, Pin.OUT) for i in range(8)]
    n = 0
    while steps == 0 or n < steps:
        val = n & 0xFF
        for i, p in enumerate(leds):
            p.value((val >> i) & 1)
        n += 1
        time.sleep_ms(delay_ms)
    return mem8[DRB]


def run_mem8(steps=0, delay_ms=100):
    mem8[DDRB] = 0xFF
    n = 0
    while steps == 0 or n < steps:
        mem8[DRB] = n & 0xFF
        n += 1
        time.sleep_ms(delay_ms)
    return mem8[DRB]


if __name__ == "__main__":
    run_mem8()
