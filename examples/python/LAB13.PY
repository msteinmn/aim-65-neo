# Lab 13 - Fast sampler (deterministic VIA DRA capture)
from array import array
from machine import mem8
from micropython import const
import gc
import time

DRA = const(0x00A80F)


def run(n=256):
    buf = array("B", bytes(n))
    gc.collect()
    gc.disable()

    t0 = time.ticks_us()
    for i in range(n):
        buf[i] = mem8[DRA]
    dt = time.ticks_diff(time.ticks_us(), t0)

    gc.enable()
    print("%d samples, %.1f us/sample" % (n, dt / n))
    return n, dt


if __name__ == "__main__":
    run()
