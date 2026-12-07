# Lab 10 - Interrupt-driven button on CA2 (Pin 16)
from machine import Pin
import time

btn = Pin(16, Pin.IN)
hits = 0
_last_ms = 0


def _on_press(p):
    global hits, _last_ms
    now = time.ticks_ms()
    if time.ticks_diff(now, _last_ms) >= 20:
        hits += 1
        _last_ms = now


def start():
    global hits, _last_ms
    hits = 0
    _last_ms = 0
    btn.irq(trigger=Pin.IRQ_FALLING, handler=_on_press)


def stop():
    btn.irq(handler=None)
    return hits


if __name__ == "__main__":
    start()
