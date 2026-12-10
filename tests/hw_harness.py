from __future__ import annotations

import time
from typing import Optional

import pytest


class SerialAIM65Harness:
    """
    Drop-in hardware transport for the `aim65` pytest fixture over USB-UART.
    Implements the terminal interface (boot, send, expect, send_command) using pyserial.
    Simulator-only memory/CPU inspection methods skip cleanly on real hardware.
    """

    is_hardware: bool = True
    sdcard_path: Optional[str] = None

    def __init__(
        self,
        port: str,
        baud: int = 115200,
        char_delay: float = 0.002,
        timeout: float = 10.0,
    ) -> None:
        try:
            import serial  # type: ignore
        except ImportError as exc:
            raise RuntimeError("pyserial is required for --hw-port (run: python3 -m pip install pyserial)") from exc

        self._serial_mod = serial
        self.port = port
        self.baud = baud
        self.char_delay = char_delay
        self.default_timeout = timeout
        self._ser = None

    def __enter__(self) -> "SerialAIM65Harness":
        self._ser = self._serial_mod.Serial(
            port=self.port,
            baudrate=self.baud,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=0.05,
        )
        time.sleep(0.1)
        self._ser.reset_input_buffer()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._ser is not None:
            try:
                self._ser.close()
            finally:
                self._ser = None

    def _timeout_for(self, max_steps: Optional[int], timeout: Optional[float]) -> float:
        if timeout is not None:
            return timeout
        if max_steps is not None and max_steps > 10_000_000:
            return max(self.default_timeout, float(max_steps) / 1_000_000.0)
        return self.default_timeout

    def boot(self, timeout: float = 5.0) -> str:
        """
        Synchronize with the AIM-65 NEO Monitor '<' prompt.
        Sends ESC (to exit SD-DOS if active) and CR, waiting for '<'.
        """
        assert self._ser is not None
        self._ser.reset_input_buffer()
        self.send("\x1b\r")
        try:
            return self.expect("<", timeout=timeout)
        except TimeoutError:
            self.send("\r")
            return self.expect("<", timeout=timeout)

    def send(self, text: str | bytes) -> None:
        assert self._ser is not None
        data = text.encode("ascii") if isinstance(text, str) else text
        if self.char_delay <= 0:
            self._ser.write(data)
            self._ser.flush()
            return
        for b in data:
            self._ser.write(bytes([b]))
            self._ser.flush()
            time.sleep(self.char_delay)

    def expect(
        self,
        pattern: str,
        max_steps: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> str:
        assert self._ser is not None
        deadline = time.monotonic() + self._timeout_for(max_steps, timeout)
        buf = bytearray()
        pat_bytes = pattern.encode("ascii")
        while time.monotonic() < deadline:
            chunk = self._ser.read(256)
            if chunk:
                buf.extend(chunk)
                if pat_bytes in buf:
                    return buf.decode("latin1", errors="replace")
        decoded = buf.decode("latin1", errors="replace")
        raise TimeoutError(f"Timed out waiting for {pattern!r} on {self.port}. Received:\n{decoded!r}")

    def send_command(
        self,
        cmd: str,
        append_cr: bool = True,
        expect_prompt: str = "<",
        max_steps: Optional[int] = None,
        timeout: Optional[float] = None,
    ) -> str:
        payload = cmd + ("\r" if append_cr else "")
        self.send(payload)
        return self.expect(expect_prompt, max_steps=max_steps, timeout=timeout)

    # Simulator-only APIs: skip gracefully when a test requires direct RAM/CPU poking
    def write_mem(self, *args, **kwargs):
        pytest.skip("write_mem() requires simulator (skipped on real hardware)")

    def read_mem(self, *args, **kwargs):
        pytest.skip("read_mem() requires simulator (skipped on real hardware)")

    def __getattr__(self, name: str):
        pytest.skip(f"aim65.{name} requires simulator (skipped on real hardware)")
