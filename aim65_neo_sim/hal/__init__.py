"""
HAL Master Module
"""
from .base import HALDevice
from .null_device import NullDevice
from .aim65 import setup_aim65
from .neo import setup_neo

__all__ = ["HALDevice", "NullDevice", "setup_aim65", "setup_neo"]
