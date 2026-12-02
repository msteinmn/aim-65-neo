"""
AIM-65 NEO Hardware Setup (Modern 65C816 Peripherals)
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Dict, Any, Optional

from .uart_xr68m752 import XR68M752, ConsoleAdapter
from .sd_card import SDControllerCPLD

if TYPE_CHECKING:
    from ...memory import MemoryBus


def setup_neo(
    mem: MemoryBus,
    sd_image: Optional[str] = None,
    console: Optional[ConsoleAdapter] = None,
) -> Dict[str, Any]:
    """Register modern 65C816 NEO peripherals onto the MemoryBus."""
    devices: Dict[str, Any] = {}

    # 1. XR68M752 Dual UART at $A900-$A9FF
    uart = XR68M752(base=0xA900, name="XR68M752_DUART", console=console)
    mem.register_device(uart)
    devices["uart"] = uart

    # 2. CPLD SD Card SPI Controller at $A0E0-$A0E3
    sd_ctrl = SDControllerCPLD(base=0xA0E0, image_path=sd_image, name="SD_CARD_SPI")
    mem.register_device(sd_ctrl)
    devices["sd"] = sd_ctrl

    return devices
