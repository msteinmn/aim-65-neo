"""
Original Rockwell AIM-65 Hardware Setup
"""
from __future__ import annotations
from typing import TYPE_CHECKING, Dict, Any

from .via_6522 import VIA6522
from .riot_6532 import R6532
from .aim65_display import AIM65Display

if TYPE_CHECKING:
    from ...memory import MemoryBus


def setup_aim65(mem: MemoryBus) -> Dict[str, Any]:
    """Register all Rockwell AIM-65 legacy peripherals onto the MemoryBus."""
    via_mon = VIA6522(base=0xA800, name="VIA_MON")
    via_mon.set_pb3_mode(True)
    mem.register_device(via_mon)

    riot_kb = R6532(base=0xA480, name="RIOT_KB", debug=False)
    mem.register_device(riot_kb)

    display = AIM65Display(base=0xAC00, name="AIM65_DISP")
    mem.register_device(display)

    return {
        "via": via_mon,
        "riot": riot_kb,
        "display": display,
    }
