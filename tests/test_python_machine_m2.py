from __future__ import annotations

from pathlib import Path
import pytest

from aim65_neo_sim.testing.harness import AIM65TestHarness
from aim65_neo_sim.hal.neo.via_6522 import OFFSET_IFR, FLAG_CB1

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
        h.expect(">>>", max_steps=20_000_000)
        session = RawReplSession(h)
        session.enter_raw_repl()
        yield session


def test_pin_irq_validation_and_registers(python_repl: RawReplSession) -> None:
    code = """
from machine import Pin, mem8

VIA_PCR = 0x00A80C
VIA_IER = 0x00A80E
IRQV4_FAR = 0x00A4EA

ca2 = Pin("CA2")
cb1 = Pin("CB1")
cb2 = Pin("CB2")
assert ca2 is Pin(16)
assert cb1 is Pin(17)
assert cb2 is Pin(18)
assert "CA2" in repr(ca2)
assert "CB1" in repr(cb1)
assert "CB2" in repr(cb2)

# Non-IRQ pins must reject Pin.irq()
try:
    Pin("PA0").irq(lambda p: None)
    assert False, "expected ValueError on PA0.irq()"
except ValueError:
    pass

# Non-callable handler must raise TypeError
try:
    cb1.irq(123)
    assert False, "expected TypeError on non-callable handler"
except TypeError:
    pass

# Invalid trigger must raise ValueError
try:
    cb1.irq(lambda p: None, trigger=99)
    assert False, "expected ValueError on invalid trigger"
except ValueError:
    pass

ca1_pcr_before = mem8[VIA_PCR] & 0x01
vec_before = (mem8[IRQV4_FAR], mem8[IRQV4_FAR + 1], mem8[IRQV4_FAR + 2])

# Arm CB1 rising edge
cb1.irq(lambda p: None, trigger=Pin.IRQ_RISING)
assert (mem8[VIA_PCR] & 0x01) == ca1_pcr_before, "CA1 PCR bit modified"
assert (mem8[VIA_PCR] & 0x10) == 0x10, "CB1 rising bit not set in PCR"
assert (mem8[VIA_IER] & 0x10) == 0x10, "CB1 bit not enabled in IER"

vec_after = (mem8[IRQV4_FAR], mem8[IRQV4_FAR + 1], mem8[IRQV4_FAR + 2])
assert vec_after != vec_before, "IRQV4_FAR was not hooked"

# Switch CB1 to falling edge
cb1.irq(lambda p: None, trigger=Pin.IRQ_FALLING)
assert (mem8[VIA_PCR] & 0x10) == 0x00, "CB1 falling bit not cleared in PCR"

# Disarm CB1
cb1.irq(None)
assert (mem8[VIA_IER] & 0x10) == 0x00, "CB1 bit not disabled in IER"
print("M2_REG_OK")
"""
    out, err = python_repl.exec_raw(code)
    assert err == ""
    assert "M2_REG_OK" in out


def test_pin_irq_hardware_delivery(python_repl: RawReplSession) -> None:
    # Disable force_handshakes on the simulated VIA so IFR reflects real latched edges
    via = python_repl.h.via
    prev_force = via.force_handshakes
    via.force_handshakes = False
    try:
        setup_code = """
from machine import Pin
events = []
cb1 = Pin("CB1")
def on_cb1(p):
    events.append(p)
cb1.irq(on_cb1, trigger=Pin.IRQ_FALLING)
print("ARMED")
"""
        out, err = python_repl.exec_raw(setup_code)
        assert err == ""
        assert "ARMED" in out

        # Inject a real hardware CB1 interrupt into the 65C22 VIA
        via._regs[OFFSET_IFR] |= FLAG_CB1
        if hasattr(via, "_update_irq"):
            via._update_irq()

        # Run a short Python loop so the CPU takes the IRQ and VM hook dispatches it
        check_code = """
for _ in range(600):
    pass
print("COUNT", len(events), events[0] is cb1 if events else False)
cb1.irq(None)
"""
        out, err = python_repl.exec_raw(check_code)
        assert err == ""
        assert "COUNT 1 True" in out, f"Unexpected output: {out!r}"
    finally:
        via.force_handshakes = prev_force
