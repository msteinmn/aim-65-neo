# Lab 9 - Timer metronome (VIA T2 periodic callback)
from machine import Pin, Timer

led = Pin(4, Pin.OUT)
beats = 0
_timer = None


def _beat(tim):
    global beats
    beats += 1
    led.toggle()


def start(freq=4):
    global beats, _timer
    beats = 0
    _timer = Timer(0)
    _timer.init(freq=freq, mode=Timer.PERIODIC, callback=_beat)
    return _timer


def stop():
    global _timer
    if _timer is not None:
        _timer.deinit()
        _timer = None
    return beats


if __name__ == "__main__":
    start(4)
