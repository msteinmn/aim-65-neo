from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterator

import pytest

from aim65_neo_sim.testing import AIM65TestHarness
from tests.hw_harness import SerialAIM65Harness
from tests.sd_dos_sandbox import DriverSandbox
from tests.sd_integrity import validate_sd_image



def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("aim65-hw", "AIM-65 NEO real hardware (USB-UART) options")
    group.addoption(
        "--hw-port",
        action="store",
        default=None,
        help="Run tests against real AIM-65 NEO hardware on the given serial device (e.g. /dev/cu.usbserial-XXXX)",
    )
    group.addoption(
        "--hw-baud",
        action="store",
        type=int,
        default=115200,
        help="Baud rate for --hw-port (default: 115200)",
    )
    group.addoption(
        "--hw-char-delay",
        action="store",
        type=float,
        default=0.002,
        help="Inter-character TX pacing delay in seconds for --hw-port (default: 0.002)",
    )

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROM_DIR = REPO_ROOT / "build" / "rom"
DEFAULT_SD_IMG = REPO_ROOT / "sdcard.img"


def _resolve_sd_image(aim65: AIM65TestHarness, tmp_path: Path) -> Path | None:
    attr_path = getattr(aim65, "sdcard_path", None)
    if attr_path:
        p = Path(attr_path)
        if p.is_file():
            return p
    tmp_img = tmp_path / "sdcard.img"
    if tmp_img.is_file():
        return tmp_img
    return None


@pytest.fixture
def sd_integrity_guard(aim65: AIM65TestHarness, tmp_path: Path):
    img_path = _resolve_sd_image(aim65, tmp_path)
    if img_path is None:
        yield None
        return
    before = validate_sd_image(img_path)
    yield before
    validate_sd_image(img_path, previous=before)


@pytest.fixture
def aim65(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[AIM65TestHarness]:
    """
    Provides a fresh AIM-65 NEO simulator instance per test with an isolated
    copy of sdcard.img (when available) so tests never dirty repository state.
    When --hw-port is supplied, connects to real AIM-65 NEO hardware over USB-UART.
    """
    hw_port = request.config.getoption("--hw-port")
    if hw_port:
        baud = request.config.getoption("--hw-baud")
        char_delay = request.config.getoption("--hw-char-delay")
        with SerialAIM65Harness(port=hw_port, baud=baud, char_delay=char_delay) as hw:
            yield hw  # type: ignore[misc]
        return

    sd_copy: str | None = None
    if DEFAULT_SD_IMG.is_file():
        dst = tmp_path / "sdcard.img"
        shutil.copy2(str(DEFAULT_SD_IMG), str(dst))
        sd_copy = str(dst)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=sd_copy) as harness:
        yield harness


@pytest.fixture
def sd_sandbox(aim65: AIM65TestHarness) -> DriverSandbox:
    """Provides an initialized DriverSandbox reset cleanly in Native Mode."""
    sb = DriverSandbox(aim65)
    sb.reset(boot_monitor=False)
    return sb
