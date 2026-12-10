from __future__ import annotations

from pathlib import Path
import pytest

from aim65_neo_sim.testing.harness import AIM65TestHarness
from tests.test_python_machine_m0 import RawReplSession

REPO_ROOT = Path(__file__).resolve().parent.parent
ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
PYTHON_PGZ = REPO_ROOT / "build" / "cmd" / "PYTHON.PGZ"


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
        stdout, stderr = session.exec_raw(
            r"""
import os
os.chdir("PYLABS")
print(len(os.listdir()))
"""
        )
        assert stderr == "", f"Failed to chdir /PYLABS: {stderr}"
        assert int(stdout.strip()) >= 17
        yield session


def test_labs_01_to_05_gpio_and_signal(python_repl: RawReplSession) -> None:
    code = r"""
import LAB01, LAB02, LAB03, LAB04, LAB05

assert LAB01.run(cycles=2, on_ms=1, off_ms=1) == 2
assert LAB02.run(iterations=4, poll_ms=1, debounce_ms=1) >= 0

prot, present = LAB03.run(iterations=2, delay_ms=1)
assert prot is True and present == 1

assert LAB04.run_pins(steps=8, delay_ms=1) == 7
assert LAB04.run_mem8(steps=16, delay_ms=1) == 15

assert LAB05.run(cycles=2, delay_ms=1) == 0
print("LABS_01_05_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "PA6 is protected:" in stdout
    assert "LABS_01_05_OK" in stdout


def test_labs_06_to_08_memory_guardrails_and_time(python_repl: RawReplSession) -> None:
    code = r"""
import LAB06, LAB07, LAB08

reset, lo, hi = LAB06.run()
assert reset == (lo | (hi << 8))

res = LAB07.run()
for addr, status in res:
    if addr == 0x040000:
        assert status == "ALLOWED"
    else:
        assert status == "REFUSED"

hz, elapsed, dt0, dt1 = LAB08.run(delay_ms=20)
assert hz == 4000000
assert elapsed >= 15
assert len(dt0) == 8 and len(dt1) == 8
print("LABS_06_08_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "040000 ALLOWED" in stdout
    assert "000000 REFUSED" in stdout
    assert "LABS_06_08_OK" in stdout


def test_labs_09_to_11_timer_irq_and_reaction(python_repl: RawReplSession) -> None:
    code = r"""
import time
from machine import Pin
import LAB09, LAB10, LAB11

# Lab 9: Timer metronome
LAB09.start(freq=100)
time.sleep_ms(45)
beats = LAB09.stop()
assert beats >= 1, beats

# Lab 10: CA2 Pin IRQ setup/teardown + ordinary GPIO rejection
LAB10.start()
try:
    Pin(0, Pin.IN).irq(handler=lambda p: None)
    assert False, "Pin(0).irq() should fail"
except ValueError:
    pass
LAB10.stop()

# Lab 11: Reaction timer (bounded poll for simulator)
times = LAB11.run(rounds=1, base_ms=5, wait_ms=0, max_poll=5)
assert len(times) == 1 and times[0] >= 0
print("LABS_09_11_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "LABS_09_11_OK" in stdout


def test_labs_12_to_14_sd_logger_sampler_and_checksum(python_repl: RawReplSession) -> None:
    code = r"""
import os
import LAB12, LAB13, LAB14

# Lab 12: SD CSV data logger
name, st = LAB12.run(samples=3, delay_ms=1)
assert st[6] > 20
with open(name, "r") as f:
    lines = f.read().strip().splitlines()
assert len(lines) == 4 and lines[0] == "ticks_ms,switch,wall"
os.remove(name)

# Lab 13: Fast DRA sampler
n, dt = LAB13.run(n=64)
assert n == 64 and dt > 0

# Lab 14: 8-bit additive checksum
expected = (sum(b"AIM-65 NEO") + 10) & 0xFF
assert LAB14.run("HELLO.TXT") == expected
os.remove("HELLO.TXT")
print("LABS_12_14_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "LABS_12_14_OK" in stdout


def test_labs_15_to_17_spi_i2c_and_neo(python_repl: RawReplSession) -> None:
    code = r"""
import LAB15, LAB16, LAB17

# Lab 15: SoftSPI
tx, rx = LAB15.run()
assert tx == [0xA5, 0x5A, 0x0F, 0xF0]
assert len(rx) == 4

# Lab 16: Bridged I2C(0) scan + DS3231M RTC read
devs, raw = LAB16.run()
assert 0x68 in devs
assert raw is not None and len(raw) == 7

# Lab 17: neo board module
si, mi, sdp, sdc, f_slow, f_norm = LAB17.run()
assert si["ram_banks"] == 32 and si["rom_rev"] == 0x0B01
assert mi["heap_banks"] == (16, 29)
assert sdp is True and sdc is False
assert f_slow == 1 and f_norm == 4000000
print("LABS_15_17_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "LABS_15_17_OK" in stdout



def test_lab_18_sd_append(python_repl: RawReplSession) -> None:
    code = r"""
import LAB18

lines, vals = LAB18.run()
assert lines == ["seq,event", "1,BOOT", "2,SAMPLE", "3,DONE"], lines
assert vals == (100, 200, 300, 400), vals
print("LAB18_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "LAB18_OK" in stdout

def test_student_guide_core_examples(python_repl: RawReplSession) -> None:
    code = r"""
import math, struct, gc, time
from array import array

# Section 3.1: set_field bit manipulation
def set_field(reg, value, shift, width):
    mask = ((1 << width) - 1) << shift
    return (reg & ~mask) | ((value << shift) & mask)

assert set_field(0xFF, 0x05, 2, 3) == 0xF7

# Section 3.3 & 3.5: buffers and struct (use bytes([...]) to avoid raw control bytes)
buf = bytearray(8)
mv = memoryview(buf)
mv[2:4] = bytes([1, 2])
assert buf[2] == 1 and buf[3] == 2
lo, hi = struct.unpack("<HH", bytes([0x34, 0x12, 0xCD, 0xAB]))
assert lo == 0x1234 and hi == 0xABCD

# Section 11: Math ROM IEEE-754 special values & FTZ
inf = float("inf")
nan = float("nan")
assert math.isnan(nan) and math.isinf(inf)
assert math.isnan(inf - inf) and math.isnan(0.0 * inf)
assert math.isinf(1e38 * 10.0)
for fn, arg in ((math.sqrt, -1.0), (math.log, 0.0)):
    try:
        fn(arg)
        assert False, "Expected ValueError"
    except ValueError:
        pass
assert (nan == nan) is False
assert abs(math.log(1000.0) / math.log(10.0) - 3.0) < 1e-4
assert 1e-40 == 0.0  # FTZ documented deviation

# Section 7.4: benchmark helper
def bench(fn, n=200):
    gc.collect()
    t0 = time.ticks_us()
    fn(n)
    return time.ticks_diff(time.ticks_us(), t0)

def loop(n):
    s = 0
    for i in range(n):
        s += i
    return s

assert bench(loop) > 0
print("GUIDE_EXAMPLES_OK")
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "GUIDE_EXAMPLES_OK" in stdout


def test_boot_and_main_py_auto_exec(tmp_path: Path) -> None:
    if not PYTHON_PGZ.is_file() or not OS_SD_IMG.is_file():
        pytest.skip("PYTHON.PGZ or os_sd.img not built; run 'make python-vm os-sd'")

    import shutil
    sd_copy = tmp_path / "os_sd_boot.img"
    shutil.copy2(str(OS_SD_IMG), str(sd_copy))

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(sd_copy)) as h:
        h.boot()
        h.send(">")
        h.expect("SD>", max_steps=5_000_000)
        h.send("MKDIR BOOTTEST\r")
        h.expect("SD>", max_steps=20_000_000)
        h.send("CD BOOTTEST\r")
        h.expect("SD>", max_steps=10_000_000)
        h.send("PYTHON\r")
        h.expect(">>>", max_steps=20_000_000)

        session = RawReplSession(h)
        session.enter_raw_repl()

        setup_code = r"""
nl = chr(10)
with open("boot.py", "w") as f:
    f.write("BOOT_RAN = 42" + nl + "print('BOOT_OK')" + nl)
with open("main.py", "w") as f:
    f.write("import neo" + nl + "print('MAIN_OK', BOOT_RAN)" + nl + "neo.exit(0)" + nl)
"""
        stdout, stderr = session.exec_raw(setup_code)
        assert stderr == "", f"Unexpected stderr: {stderr}"

        # Exit raw REPL to friendly REPL, then exit to SD> and relaunch PYTHON
        h.send("\x02")
        h.expect(">>>", max_steps=5_000_000)
        h.send("import neo; neo.exit(0)\r")
        h.expect("SD>", max_steps=5_000_000)

        # Launching PYTHON in /BOOTTEST must auto-run boot.py -> main.py -> exit cleanly to SD>
        h.send("PYTHON\r")
        out = h.expect("SD>", max_steps=25_000_000)
        assert "BOOT_OK" in out
        assert "MAIN_OK 42" in out
