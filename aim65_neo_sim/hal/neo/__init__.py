"""
AIM-65 NEO Hardware Setup (Modern 65C816 Peripherals)
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Dict, Any, Optional

from .via_6522 import VIA6522
from .uart_xr68m752 import XR68M752, ConsoleAdapter
from .sd_card import SDControllerCPLD
from .teensy_fpu import TeensyFPUDevice, OpenBusDevice, FPU_BASE, FPU_SIZE
from .ch9350_kbd import CH9350KeyboardDevice

if TYPE_CHECKING:
    from ...memory import MemoryBus


def setup_neo(
    mem: MemoryBus,
    sd_image: Optional[str] = None,
    console: Optional[ConsoleAdapter] = None,
    enable_teensy_fpu: bool = True,
    teensy_busy_cycles: int = 0,
) -> Dict[str, Any]:
    """Register AIM-65 NEO peripherals onto the MemoryBus (no legacy RIOT/Display)."""
    devices: Dict[str, Any] = {}

    # 1. 65C22 VIA at $A800-$A80F (Timers + SD Card Detect CA1/PA6; TTY mode)
    via = VIA6522(base=0xA800, name="VIA_MON")
    via.set_pb3_mode(False)
    via.set_sd_card_present(bool(sd_image))
    mem.register_device(via)
    devices["via"] = via

    # 2. XR68M752 Dual UART at $A900-$A9FF
    uart = XR68M752(base=0xA900, name="XR68M752_DUART", console=console)
    mem.register_device(uart)
    devices["uart"] = uart

    # 3. CPLD SD Card SPI Controller at $A0E0-$A0E3
    sd_ctrl = SDControllerCPLD(base=0xA0E0, image_path=sd_image, name="SD_CARD_SPI")
    mem.register_device(sd_ctrl)
    devices["sd"] = sd_ctrl

    kbd = CH9350KeyboardDevice(base=0xA080, size=0x40, name="CH9350_KBD")
    mem.register_device(kbd)
    devices["kbd"] = kbd

    # 4. Teensy 4.1 NE Math Co-Processor at $A840-$A87F (CPLD T_CS_N / PIN_69)
    if enable_teensy_fpu:
        teensy_fpu = TeensyFPUDevice(base=FPU_BASE, busy_cycles=teensy_busy_cycles, name="TEENSY_FPU")
        mem.register_device(teensy_fpu)
        devices["teensy_fpu"] = teensy_fpu
    else:
        mem.register_device(OpenBusDevice(base=FPU_BASE, size=FPU_SIZE, name="TEENSY_FPU_OPEN_BUS"))
        devices["teensy_fpu"] = None

    return devices
