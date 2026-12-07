from __future__ import annotations

from pathlib import Path
import pytest

from aim65_neo_sim.hal.neo.via_6522 import OFFSET_DRB, OFFSET_DDRB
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

    def exec_raw(self, code: str, max_steps: int = 40_000_000) -> tuple[str, str]:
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
        pytest.skip("PYTHON.PGZ or os_sd.img not built; run 'make -C Python && make os-sd'")

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(OS_SD_IMG)) as h:
        h.boot()
        h.send(">")
        h.expect("SD>", max_steps=5_000_000)
        h.send("PYTHON\r")
        h.expect(">>>", max_steps=20_000_000)
        session = RawReplSession(h)
        session.enter_raw_repl()
        yield session


def test_softspi_validation_and_repr(python_repl: RawReplSession) -> None:
    code = """
from machine import Pin, SoftSPI, mem8

VIA_DDRB = 0x00A802
sav_ddrb = mem8[VIA_DDRB]

try:
    spi = SoftSPI(baudrate=100000, polarity=0, phase=0, sck=Pin("PB0"), mosi="PB1", miso=10)
    print("REPR:", repr(spi))
    print("CONSTS:", SoftSPI.MSB, SoftSPI.LSB)
    print("DDRB_BITS:", mem8[VIA_DDRB] & 0x07)

    # PA6 cannot be used as SCK or MOSI output
    for kw in ({"sck": "PA6", "mosi": "PB1", "miso": "PB2"}, {"sck": "PB0", "mosi": "PA6", "miso": "PB2"}):
        try:
            SoftSPI(100000, **kw)
            print("PA6_ERR: NONE")
        except ValueError as e:
            print("PA6_ERR:", e)

    # IRQ-only pin cannot be used for SoftSPI
    try:
        SoftSPI(100000, sck="CA2", mosi="PB1", miso="PB2")
        print("IRQ_ERR: NONE")
    except ValueError as e:
        print("IRQ_ERR:", e)
finally:
    mem8[VIA_DDRB] = sav_ddrb
"""
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Unexpected stderr: {stderr}"
    assert "sck=PB0, mosi=PB1, miso=PB2" in stdout
    assert "DDRB_BITS: 3" in stdout  # PB0 (sck) & PB1 (mosi) outputs, PB2 (miso) input
    assert stdout.count("PA6_ERR: PA6 is reserved for SD Card Detect") == 2
    assert "IRQ_ERR: IRQ-only pin cannot be used as GPIO" in stdout


def test_softspi_loopback_modes_and_bit_order(python_repl: RawReplSession) -> None:
    via = python_repl.h.via
    MOSI_MASK = 1 << 1  # PB1
    MISO_MASK = 1 << 2  # PB2

    def loopback_hook(v) -> None:
        mosi_high = bool(v._regs[OFFSET_DRB] & v._regs[OFFSET_DDRB] & MOSI_MASK)
        if mosi_high:
            v.ext_in_b |= MISO_MASK
        else:
            v.ext_in_b &= ~MISO_MASK

    via.ext_mask_b = MISO_MASK
    via.ext_in_b = 0
    via.on_gpio_write = loopback_hook
    try:
        code = """
from machine import Pin, SoftSPI, mem8

VIA_DRB  = 0x00A800
VIA_DDRB = 0x00A802
sav_drb  = mem8[VIA_DRB]
sav_ddrb = mem8[VIA_DDRB]

try:
    tx = bytes([0xA5, 0x3C, 0x00, 0xFF, 0x81])
    for pol in (0, 1):
        for pha in (0, 1):
            for fb in (SoftSPI.MSB, SoftSPI.LSB):
                spi = SoftSPI(baudrate=500000, polarity=pol, phase=pha, firstbit=fb,
                              sck=Pin("PB0"), mosi=Pin("PB1"), miso=Pin("PB2"))
                rx = bytearray(len(tx))
                spi.write_readinto(tx, rx)
                assert bytes(rx) == tx, (pol, pha, fb, rx)

    # Verify read(n, write_val) drives MOSI with write_val and captures echoed bytes
    spi = SoftSPI(baudrate=500000, sck="PB0", mosi="PB1", miso="PB2")
    echoed = spi.read(4, 0x5A)
    print("ECHO:", list(echoed))
    print("LOOPBACK_OK")
finally:
    mem8[VIA_DRB]  = sav_drb
    mem8[VIA_DDRB] = sav_ddrb
"""
        stdout, stderr = python_repl.exec_raw(code)
        assert stderr == "", f"Unexpected stderr: {stderr}"
        assert "ECHO: [90, 90, 90, 90]" in stdout
        assert "LOOPBACK_OK" in stdout
    finally:
        via.on_gpio_write = None
        via.ext_mask_b = 0
        via.ext_in_b = 0


def test_softspi_virtual_74hc595(python_repl: RawReplSession) -> None:
    """
    Simulates an 8-bit 74HC595 shift register wired to Port B:
      PB0 = SRCLK (SCK, rising-edge shift)
      PB1 = SER   (MOSI)
      PB2 = QH'   (MISO, serial overflow out of bit 7 for daisy-chain readback)
      PB4 = RCLK  (Latch, rising-edge copies shift register to output latch)
    """
    via = python_repl.h.via
    SCK_MASK   = 1 << 0
    MOSI_MASK  = 1 << 1
    MISO_MASK  = 1 << 2
    LATCH_MASK = 1 << 4

    state = {
        "shift_reg": 0x00,
        "latch_reg": 0x00,
        "latched_history": [],
        "prev_sck": 0,
        "prev_latch": 0,
    }

    def hc595_hook(v) -> None:
        out = v._regs[OFFSET_DRB] & v._regs[OFFSET_DDRB]
        sck = 1 if (out & SCK_MASK) else 0
        mosi = 1 if (out & MOSI_MASK) else 0
        latch = 1 if (out & LATCH_MASK) else 0

        # Rising edge on SRCLK shifts SER into bit 0
        if sck == 1 and state["prev_sck"] == 0:
            state["shift_reg"] = ((state["shift_reg"] << 1) | mosi) & 0xFF
            # QH' reflects MSB of shift register
            if state["shift_reg"] & 0x80:
                v.ext_in_b |= MISO_MASK
            else:
                v.ext_in_b &= ~MISO_MASK

        # Rising edge on RCLK latches shift register to parallel outputs QA..QH
        if latch == 1 and state["prev_latch"] == 0:
            state["latch_reg"] = state["shift_reg"]
            state["latched_history"].append(state["latch_reg"])

        state["prev_sck"] = sck
        state["prev_latch"] = latch

    via.ext_mask_b = MISO_MASK
    via.ext_in_b = 0
    via.on_gpio_write = hc595_hook
    try:
        code = """
from machine import Pin, SoftSPI, mem8

VIA_DRB  = 0x00A800
VIA_DDRB = 0x00A802
sav_drb  = mem8[VIA_DRB]
sav_ddrb = mem8[VIA_DDRB]

try:
    rclk = Pin("PB4", Pin.OUT, value=0)
    spi = SoftSPI(baudrate=500000, polarity=0, phase=0,
                  sck=Pin("PB0"), mosi=Pin("PB1"), miso=Pin("PB2"))

    for val in (0xA5, 0x5A, 0x81, 0xFF, 0x00):
        spi.write(bytes([val]))
        rclk.on()
        rclk.off()

    print("HC595_DONE")
finally:
    mem8[VIA_DRB]  = sav_drb
    mem8[VIA_DDRB] = sav_ddrb
"""
        stdout, stderr = python_repl.exec_raw(code)
        assert stderr == "", f"Unexpected stderr: {stderr}"
        assert "HC595_DONE" in stdout
        assert state["latched_history"] == [0xA5, 0x5A, 0x81, 0xFF, 0x00]
    finally:
        via.on_gpio_write = None
        via.ext_mask_b = 0
        via.ext_in_b = 0


def test_i2c_scan_rtc_and_virtual_device(python_repl: RawReplSession) -> None:
    from aim65_neo_sim.hal.neo.uart_xr68m752 import I2CSlaveDevice

    class VirtualI2CMem(I2CSlaveDevice):
        def __init__(self) -> None:
            self.ptr = 0
            self.mem = bytearray(32)

        def i2c_write(self, data: list[int]) -> None:
            if not data:
                return
            self.ptr = data[0] & 0x1F
            for b in data[1:]:
                self.mem[self.ptr] = b & 0xFF
                self.ptr = (self.ptr + 1) & 0x1F

        def i2c_read(self, count: int) -> list[int]:
            out = []
            for _ in range(count):
                out.append(self.mem[self.ptr])
                self.ptr = (self.ptr + 1) & 0x1F
            return out

    bridge = python_repl.h.uart.i2c_bridge
    vdev = VirtualI2CMem()
    bridge.attach_i2c_device(0x3C, vdev)
    try:
        code = """
from machine import I2C

i2c = I2C(0, freq=100000)
print("REPR:", repr(i2c))
found = i2c.scan()
print("SCAN:", [hex(a) for a in found])

# NACK on unpopulated address must raise OSError(ENODEV)
try:
    i2c.writeto(0x55, b"\x00")
    print("NACK: NONE")
except OSError as e:
    print("NACK_ERR:", e.errno)

# Invalid bus id must raise ValueError
try:
    I2C(1)
    print("ID_ERR: NONE")
except ValueError as e:
    print("ID_ERR:", e)

# writeto_mem & readfrom_mem (Repeated Start) on virtual device at 0x3C
i2c.writeto_mem(0x3C, 0x04, bytes([0xDE, 0xAD, 0xBE, 0xEF]))
got = i2c.readfrom_mem(0x3C, 0x04, 4)
print("VMEM:", list(got))

# Read DS3231M RTC seconds..year (7 bytes) directly via I2C(0)
rtc_raw = i2c.readfrom_mem(0x68, 0x00, 7)
print("RTC_LEN:", len(rtc_raw))

# Re-init to 400 kHz and verify repr
i2c.init(freq=400000)
print("REPR400:", repr(i2c))
"""
        stdout, stderr = python_repl.exec_raw(code)
        assert stderr == "", f"Unexpected stderr: {stderr}"
        assert "REPR: I2C(0, freq=100000)" in stdout
        assert "SCAN: ['0x3c', '0x68']" in stdout
        assert "NACK_ERR: 19" in stdout  # ENODEV == 19
        assert "ID_ERR: I2C bus id must be 0" in stdout
        assert "VMEM: [222, 173, 190, 239]" in stdout
        assert "RTC_LEN: 7" in stdout
        assert "REPR400: I2C(0, freq=400000)" in stdout
        assert list(vdev.mem[4:8]) == [0xDE, 0xAD, 0xBE, 0xEF]
        # Verify SC18IM704 I2CClkL/I2CClkH registers were updated for 400 kHz
        assert bridge.internal_regs[0x07] > 0 and bridge.internal_regs[0x08] > 0
    finally:
        bridge.detach_i2c_device(0x3C)
