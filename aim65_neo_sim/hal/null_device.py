"""
Null Device — Default handler for unmapped memory regions.
Returns $FF on read, silently discards writes.
"""
from __future__ import annotations
from .base import HALDevice


class NullDevice(HALDevice):
    def __init__(self, base: int, size: int, name: str = "NULL") -> None:
        super().__init__(base=base, size=size, name=name)

    def read(self, addr: int) -> int:
        return 0xFF

    def write(self, addr: int, value: int) -> None:
        pass
