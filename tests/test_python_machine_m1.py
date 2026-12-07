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


def test_pin_port_a_and_b_registers_and_alignment(python_repl: RawReplSession) -> None:
    code = """
import machine
from machine import Pin, mem8

VIA_DRB  = 0x00A800
VIA_DDRB = 0x00A802
VIA_DDRA = 0x00A803
VIA_DRA  = 0x00A80F

sav_ddra = mem8[VIA_DDRA]
sav_ddrb = mem8[VIA_DDRB]
sav_dra  = mem8[VIA_DRA]
sav_drb  = mem8[VIA_DRB]

try:
    # Verify even/odd singleton identity & REPR_B alignment across all 16 pins
    for i in range(8):
        assert Pin(i) is Pin("PA" + str(i))
        assert Pin(8 + i) is Pin("PB" + str(i))

    # Port A odd-indexed pin PA1 (id=1, bit 0x02) -> DRA ($A80F), DDRA ($A803)
    pa1 = Pin("PA1", Pin.OUT, value=1)
    assert "PA1" in repr(pa1)
    assert (mem8[VIA_DDRA] & 0x02) == 0x02
    assert (mem8[VIA_DRA] & 0x02) == 0x02
    assert pa1.value() == 1
    assert pa1() == 1

    pa1.off()
    assert (mem8[VIA_DRA] & 0x02) == 0x00
    assert pa1.value() == 0

    pa1.toggle()
    assert pa1.value() == 1
    pa1(0)
    assert pa1() == 0

    pa1.init(Pin.IN)
    assert (mem8[VIA_DDRA] & 0x02) == 0x00

    # Port B odd-indexed pin PB5 (id=13, bit 0x20) -> DRB ($A800), DDRB ($A802)
    pb5 = Pin(13, Pin.OUT, value=0)
    assert "PB5" in repr(pb5)
    assert (mem8[VIA_DDRB] & 0x20) == 0x20
    assert pb5.value() == 0
    pb5.on()
    assert (mem8[VIA_DRB] & 0x20) == 0x20
    assert pb5.value() == 1
finally:
    mem8[VIA_DRA]  = sav_dra
    mem8[VIA_DRB]  = sav_drb
    mem8[VIA_DDRA] = sav_ddra
    mem8[VIA_DDRB] = sav_ddrb
print("PIN_RW_OK")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "PIN_RW_OK" in out


def test_pin_guard_rails_and_pa6_sd_detect(python_repl: RawReplSession) -> None:
    code = """
from machine import Pin

# PA6 (id=6) is SD Card Detect: input allowed, output/write forbidden
pa6 = Pin("PA6", Pin.IN)
assert pa6 is Pin(6)
_ = pa6.value()

for fn in (
    lambda: Pin(6, Pin.OUT),
    lambda: Pin("PA6", value=1),
    lambda: pa6.on(),
    lambda: pa6.off(),
    lambda: pa6(1),
    lambda: Pin(-1),
    lambda: Pin(19),
    lambda: Pin("PC0"),
    lambda: Pin(0, Pin.IN, pull=1),
):
    try:
        fn()
        assert False, "expected ValueError"
    except ValueError:
        pass
print("PIN_GUARD_OK")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "PIN_GUARD_OK" in out


def test_machine_signal_inverted_and_non_inverted(python_repl: RawReplSession) -> None:
    code = """
from machine import Pin, Signal, mem8

VIA_DRB  = 0x00A800
VIA_DDRB = 0x00A802
sav_ddrb = mem8[VIA_DDRB]
sav_drb  = mem8[VIA_DRB]

try:
    # Wrap existing Pin with invert=True (active-low LED / chip-select style)
    p = Pin("PB2", Pin.OUT, value=1)
    sig_inv = Signal(p, invert=True)
    assert sig_inv.value() == 0

    sig_inv.on()
    assert p.value() == 0
    assert (mem8[VIA_DRB] & 0x04) == 0x00
    assert sig_inv.value() == 1

    sig_inv.off()
    assert p.value() == 1
    assert (mem8[VIA_DRB] & 0x04) == 0x04
    assert sig_inv.value() == 0

    # Construct Signal directly from Pin constructor args via MICROPY_PY_MACHINE_PIN_MAKE_NEW
    sig_dir = Signal("PB3", Pin.OUT, value=0, invert=False)
    assert (mem8[VIA_DDRB] & 0x08) == 0x08
    sig_dir.on()
    assert (mem8[VIA_DRB] & 0x08) == 0x08
    assert sig_dir.value() == 1
    sig_dir(0)
    assert sig_dir() == 0
finally:
    mem8[VIA_DRB]  = sav_drb
    mem8[VIA_DDRB] = sav_ddrb
print("SIGNAL_OK")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "SIGNAL_OK" in out
