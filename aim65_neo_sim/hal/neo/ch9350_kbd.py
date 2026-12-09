"""
CH9350L USB HID Host-to-UART Keyboard HAL Device ($00:A080-$00:A0BF).
"""
from __future__ import annotations

from collections import deque
from typing import Iterable, Union
from ..base import HALDevice

_CHAR_TO_HID: dict[str, tuple[int, bool]] = {
    "a": (0x04, False), "b": (0x05, False), "c": (0x06, False), "d": (0x07, False),
    "e": (0x08, False), "f": (0x09, False), "g": (0x0A, False), "h": (0x0B, False),
    "i": (0x0C, False), "j": (0x0D, False), "k": (0x0E, False), "l": (0x0F, False),
    "m": (0x10, False), "n": (0x11, False), "o": (0x12, False), "p": (0x13, False),
    "q": (0x14, False), "r": (0x15, False), "s": (0x16, False), "t": (0x17, False),
    "u": (0x18, False), "v": (0x19, False), "w": (0x1A, False), "x": (0x1B, False),
    "y": (0x1C, False), "z": (0x1D, False),
    "A": (0x04, True),  "B": (0x05, True),  "C": (0x06, True),  "D": (0x07, True),
    "E": (0x08, True),  "F": (0x09, True),  "G": (0x0A, True),  "H": (0x0B, True),
    "I": (0x0C, True),  "J": (0x0D, True),  "K": (0x0E, True),  "L": (0x0F, True),
    "M": (0x10, True),  "N": (0x11, True),  "O": (0x12, True),  "P": (0x13, True),
    "Q": (0x14, True),  "R": (0x15, True),  "S": (0x16, True),  "T": (0x17, True),
    "U": (0x18, True),  "V": (0x19, True),  "W": (0x1A, True),  "X": (0x1B, True),
    "Y": (0x1C, True),  "Z": (0x1D, True),
    "1": (0x1E, False), "2": (0x1F, False), "3": (0x20, False), "4": (0x21, False),
    "5": (0x22, False), "6": (0x23, False), "7": (0x24, False), "8": (0x25, False),
    "9": (0x26, False), "0": (0x27, False),
    "!": (0x1E, True),  "@": (0x1F, True),  "#": (0x20, True),  "$": (0x21, True),
    "%": (0x22, True),  "^": (0x23, True),  "&": (0x24, True),  "*": (0x25, True),
    "(": (0x26, True),  ")": (0x27, True),
    "\r": (0x28, False), "\n": (0x28, False),
    "\x1b": (0x29, False), "\x08": (0x2A, False), "\t": (0x2B, False),
    " ": (0x2C, False),
    "-": (0x2D, False), "=": (0x2E, False), "[": (0x2F, False), "]": (0x30, False),
    "\\": (0x31, False), ";": (0x33, False), "'": (0x34, False), "`": (0x35, False),
    ",": (0x36, False), ".": (0x37, False), "/": (0x38, False),
    "_": (0x2D, True),  "+": (0x2E, True),  "{": (0x2F, True),  "}": (0x30, True),
    "|": (0x31, True),  ":": (0x33, True),  '"': (0x34, True),  "~": (0x35, True),
    "<": (0x36, True),  ">": (0x37, True),  "?": (0x38, True),
    "\x7f": (0x4C, False),
}


def build_state2_frame(mods: int, keys: Iterable[int]) -> bytes:
    """Build an 11-byte CH9350 State 2/3/4 frame: 57 AB 01 [Mod] 00 [Key0..Key5]."""
    k = list(keys)[:6]
    k.extend([0x00] * (6 - len(k)))
    return bytes([0x57, 0xAB, 0x01, mods & 0xFF, 0x00, *k])


def build_state0_kbd_frame(mods: int, keys: Iterable[int], seq: int = 0) -> bytes:
    """Build a CH9350 State 0/1 variable frame (opcode 0x88, keyboard dev_kind=0x12)."""
    k = list(keys)[:6]
    k.extend([0x00] * (6 - len(k)))
    body = [0x12, mods & 0xFF, 0x00, *k]
    length = len(body)
    chk = (0x57 + 0xAB + 0x88 + length + sum(body) + (seq & 0xFF)) & 0xFF
    return bytes([0x57, 0xAB, 0x88, length, *body, seq & 0xFF, chk])


def build_state0_heartbeat(status: int = 0xAF) -> bytes:
    """Build a 4-byte CH9350 State 0/1 status request frame: 57 AB 82 [Status]."""
    return bytes([0x57, 0xAB, 0x82, status & 0xFF])


class CH9350KeyboardDevice(HALDevice):
    """Simulates the CPLD CH9350 UART receiver mapped at $00A080-$00A0BF."""

    def __init__(self, base: int = 0xA080, size: int = 0x40, name: str = "CH9350_KBD") -> None:
        super().__init__(base=base, size=size, name=name)
        self._uart_rx: deque[int] = deque()

    @property
    def irq_active(self) -> bool:
        return bool(self._uart_rx)

    def inject_raw_bytes(self, raw: bytes | list[int]) -> None:
        for b in raw:
            self._uart_rx.append(b & 0xFF)

    def send_hid_report(self, mods: int, keys: Iterable[int], state0_mode: bool = False) -> None:
        if state0_mode:
            self.inject_raw_bytes(build_state0_kbd_frame(mods, keys))
        else:
            self.inject_raw_bytes(build_state2_frame(mods, keys))

    def send_heartbeat(self, status: int = 0xAF) -> None:
        self.inject_raw_bytes(build_state0_heartbeat(status))

    def send_text(self, text: Union[str, bytes], state0_mode: bool = False) -> None:
        s = text.decode("ascii", errors="replace") if isinstance(text, bytes) else text
        for ch in s:
            if ch in _CHAR_TO_HID:
                usage, shifted = _CHAR_TO_HID[ch]
                mods = 0x02 if shifted else 0x00
                self.send_hid_report(mods, [usage], state0_mode=state0_mode)
                self.send_hid_report(0x00, [], state0_mode=state0_mode)

    def read(self, addr: int) -> int:
        _ = addr
        if not self._uart_rx:
            return 0xFF
        return self._uart_rx.popleft()

    def write(self, addr: int, value: int) -> None:
        _ = (addr, value)

    def reset(self) -> None:
        self._uart_rx.clear()
