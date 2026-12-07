from __future__ import annotations

from pathlib import Path
import pytest

from aim65_neo_sim.testing.harness import AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parent.parent
ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
PYTHON_PGZ = REPO_ROOT / "build" / "cmd" / "PYTHON.PGZ"


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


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
        return _normalize(stdout), _normalize(stderr)


@pytest.fixture(scope="module")
def python_repl() -> RawReplSession:
    if not PYTHON_PGZ.is_file() or not OS_SD_IMG.is_file():
        pytest.skip("PYTHON.PGZ or os_sd.img not built; run 'make python-vm os-sd'")

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(OS_SD_IMG)) as h:
        h.boot()
        h.send(">")
        h.expect("SD>", max_steps=5_000_000)
        h.send("PYTHON\r")
        h.expect(">>>", max_steps=20_000_000)
        session = RawReplSession(h)
        session.enter_raw_repl()
        yield session


def test_machine_freq_and_unique_id(python_repl: RawReplSession) -> None:
    code = """
import machine
assert machine.unique_id() == b"AIM65NEO"
assert machine.freq() == 4000000
machine.freq(2000000)
assert machine.freq() == 2000000
machine.freq(4000000)
assert machine.freq() == 4000000
for bad in (0, -1, 20000000):
    try:
        machine.freq(bad)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
print("OK_FREQ_UID")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "OK_FREQ_UID" in out


def test_machine_mem_read_write_and_guard_rails(python_repl: RawReplSession) -> None:
    code = """
import machine

# Safe SRAM round-trip in Bank $0F
base = 0x0F0000
machine.mem8[base] = 0x5A
assert machine.mem8[base] == 0x5A
machine.mem16[base + 2] = 0x1234
assert machine.mem16[base + 2] == 0x1234
machine.mem32[base + 4] = 0x12345678
assert machine.mem32[base + 4] == 0x12345678

# Reads from Flash and Monitor RAM are permitted
_ = machine.mem8[0x200000]
_ = machine.mem8[0x00A482]

# 24-bit bounds and 64KB bank-boundary crossing must raise ValueError
for bad_addr in (-1, 0x01000000):
    try:
        _ = machine.mem8[bad_addr]
        raise AssertionError("expected ValueError for 24-bit range")
    except ValueError:
        pass

for mem, addr in ((machine.mem16, 0x0FFFFF), (machine.mem32, 0x0FFFFE)):
    try:
        _ = mem[addr]
        raise AssertionError("expected ValueError for bank crossing")
    except ValueError:
        pass

# Protected write regions must raise ValueError
protected = (
    0x000000,  # monitor ZP
    0x000100,  # monitor stack
    0x000200,  # C DP
    0x000400,  # C stack
    0x001000,  # MathROM scratch
    0x00A400,  # monitor RAM
    0x00E000,  # monitor shadow SRAM
    0x1F0000,  # SD-DOS BSS
    0x200000,  # Flash ROM
)
for addr in protected:
    try:
        machine.mem8[addr] = 0
        raise AssertionError("expected ValueError for write to " + hex(addr))
    except ValueError:
        pass

print("OK_MEM_GUARDS")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "OK_MEM_GUARDS" in out


def test_machine_irq_and_rtc(python_repl: RawReplSession) -> None:
    code = """
import machine

state = machine.disable_irq()
machine.enable_irq(state)

rtc = machine.RTC()
dt = rtc.datetime()
assert len(dt) == 8
assert 2000 <= dt[0] <= 2099
assert 1 <= dt[1] <= 12
assert 1 <= dt[2] <= 31
assert 0 <= dt[3] <= 6
assert 0 <= dt[4] <= 23
assert 0 <= dt[5] <= 59
assert 0 <= dt[6] <= 59

for bad_year in (1999, 2100):
    try:
        rtc.datetime((bad_year, 1, 1, 0, 0, 0, 0, 0))
        raise AssertionError("expected ValueError for bad year")
    except ValueError:
        pass

print("OK_IRQ_RTC")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "OK_IRQ_RTC" in out


def test_time_via_t1_timebase(python_repl: RawReplSession) -> None:
    code = """
import time

c0 = time.ticks_cpu()
u0 = time.ticks_us()
m0 = time.ticks_ms()

s = 0
for i in range(200):
    s += i

c1 = time.ticks_cpu()
u1 = time.ticks_us()
assert time.ticks_diff(c1, c0) > 0
assert time.ticks_diff(u1, u0) > 0

time.sleep_ms(5)
m1 = time.ticks_ms()
assert time.ticks_diff(m1, m0) >= 5

print("OK_TIMEBASE")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "OK_TIMEBASE" in out
