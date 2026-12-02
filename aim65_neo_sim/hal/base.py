"""
Hardware Abstraction Layer - Base Device Interface
"""
from __future__ import annotations
from abc import ABC, abstractmethod


class HALDevice(ABC):
    """Base class for all memory-mapped peripherals across AIM-65 and NEO."""

    def __init__(self, base: int = 0, size: int = 0, name: str = "DEVICE") -> None:
        self._base: int = base & 0xFFFFFF
        self._size: int = size
        self._name: str = name

    @property
    def name(self) -> str:
        """Human-readable device name."""
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = value

    @property
    def base(self) -> int:
        """Base address expected by MemoryBus.register_device()."""
        return self._base

    @base.setter
    def base(self, value: int) -> None:
        self._base = value & 0xFFFFFF

    @property
    def base_addr(self) -> int:
        """Alias for base address."""
        return self._base

    @base_addr.setter
    def base_addr(self, value: int) -> None:
        self._base = value & 0xFFFFFF

    @property
    def size(self) -> int:
        """Size of this device's memory region in bytes."""
        return self._size

    @size.setter
    def size(self, value: int) -> None:
        self._size = value

    @abstractmethod
    def read(self, addr: int) -> int:
        """Read a byte from the device. addr is absolute (0x000000 - 0xFFFFFF)."""
        ...

    @abstractmethod
    def write(self, addr: int, value: int) -> None:
        """Write a byte to the device. addr is absolute (0x000000 - 0xFFFFFF)."""
        ...

    def reset(self) -> None:
        """Optional reset hook called on system reset."""
        pass
