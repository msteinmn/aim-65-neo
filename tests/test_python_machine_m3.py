from __future__ import annotations

from pathlib import Path
import pytest

from aim65_neo_sim.testing.harness import AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parent.parent
ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
PYTHON_PGZ = REPO_ROOT / "build" / "cmd" / "PYTHON.PGZ"


class RawReplSession:
    def __init__(self, harness: AIM65TestHarness) -> None:
        self.h = harness

    def enter_raw_repl(self) -> None:
        self.h.send("\x01")
        self.h.expect("raw REPL; CTRL-B to exit\r\n>", max_steps=5_000_000)

    def exec_raw(self, code: str, max_steps: int = 30_000_000) -> tuple[str, str]:
        self.h.send(code + "\x04")
        raw = self.h.expect("\x04>", max_steps=max_steps)
        if raw.startswith("OK"):
            raw = raw[2:]
        body = raw[:-2]
        if "\x04" in body:
            stdout, stderr = body.split("\x04", 1)
        else:
            stdout, stderr = body, ""
        return stdout.replace("\r\n", "\n"), stderr.replace("\r\n", "\n")


@pytest.fixture(scope="module")
def python_repl() -> RawReplSession:
    if not PYTHON_PGZ.is_file() or not OS_SD_IMG.is_file():
        pytest.skip("PYTHON.PGZ or os_sd.img not built; run 'make python-vm os-sd'")

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(OS_SD_IMG)) as h:
        h.boot()
        h.send(">")
        h.expect("SD>", max_steps=5_000_000)
        h.send("PYTHON\r")
        h.expect(">>> ", max_steps=15_000_000)
        repl = RawReplSession(h)
        repl.enter_raw_repl()
        yield repl


def test_timer_validation_and_repr(python_repl: RawReplSession) -> None:
    out, err = python_repl.exec_raw(
        """
from machine import Timer
t = Timer(0)
assert Timer(-1) is t
print(repr(t))
for bad_id in (1, 2):
    try:
        Timer(bad_id)
        assert False
    except ValueError:
        pass
for kwargs in (
    {"mode": 99, "period": 5},
    {"mode": Timer.ONE_SHOT, "period": 0},
):
    try:
        t.init(**kwargs)
        assert False
    except ValueError:
        pass
print("VALID_OK")
"""
    )
    assert err == "", f"Unexpected stderr: {err!r}"
    assert "Timer(0," in out
    assert "VALID_OK" in out


def test_timer_one_shot(python_repl: RawReplSession) -> None:
    out, err = python_repl.exec_raw(
        """
import time
from machine import Timer

events = []
t = Timer(0)
def cb(arg):
    events.append(arg is t)

t.init(period=2, mode=Timer.ONE_SHOT, callback=cb)
t0 = time.ticks_ms()
while len(events) == 0 and time.ticks_diff(time.ticks_ms(), t0) < 50:
    pass
time.sleep_ms(6)
t.deinit()
print("ONESHOT", len(events), events)
"""
    )
    assert err == "", f"Unexpected stderr: {err!r}"
    assert "ONESHOT 1 [True]" in out, f"Unexpected output: {out!r}"


def test_timer_periodic_and_deinit(python_repl: RawReplSession) -> None:
    out, err = python_repl.exec_raw(
        """
import time
from machine import Timer

count = 0
t = Timer(0)
def cb(arg):
    global count
    count += 1

t.init(period=2, mode=Timer.PERIODIC, callback=cb)
t0 = time.ticks_ms()
while count < 3 and time.ticks_diff(time.ticks_ms(), t0) < 80:
    pass
t.deinit()
time.sleep_ms(2)
after_stop = count
time.sleep_ms(8)
print("PERIODIC", after_stop, count)
"""
    )
    assert err == "", f"Unexpected stderr: {err!r}"
    assert "PERIODIC " in out, f"Unexpected output: {out!r}"
    parts = [line for line in out.splitlines() if line.startswith("PERIODIC ")][0].split()
    after_stop, final_count = int(parts[1]), int(parts[2])
    assert after_stop >= 3
    assert final_count == after_stop, f"Timer kept firing after deinit(): {after_stop} -> {final_count}"


def test_timer_freq_kwarg(python_repl: RawReplSession) -> None:
    out, err = python_repl.exec_raw(
        """
import time
from machine import Timer

hits = 0
t = Timer(0)
def cb(_):
    global hits
    hits += 1

t.init(freq=500, mode=Timer.PERIODIC, callback=cb)
t0 = time.ticks_ms()
while hits < 2 and time.ticks_diff(time.ticks_ms(), t0) < 60:
    pass
t.deinit()
print("FREQ_OK", hits >= 2)
"""
    )
    assert err == "", f"Unexpected stderr: {err!r}"
    assert "FREQ_OK True" in out, f"Unexpected output: {out!r}"
