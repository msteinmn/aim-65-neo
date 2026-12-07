#!/usr/bin/env python3
"""AIM-65 NEO UART terminal and bi-directional file transfer utility (PUT / GET)."""

from __future__ import annotations

import argparse
import glob
import os
import select
import struct
import sys
import termios
import tty
from pathlib import Path
from typing import Optional

try:
    import serial  # type: ignore
except ImportError:  # pragma: no cover
    serial = None


DLE = 0x10
STX = 0x02
ACK = 0x06
NAK = 0x15
CAN = 0x18
BLOCK_SIZE = 512
MAX_RETRIES = 8


def crc16_ccitt_false(data: bytes, init: int = 0xFFFF) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no final XOR)."""
    crc = init & 0xFFFF
    for b in data:
        crc ^= (b & 0xFF) << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def resolve_port(explicit_port: Optional[str]) -> str:
    if explicit_port:
        return explicit_port
    env_port = os.environ.get("NEO_PORT")
    if env_port:
        return env_port
    matches = sorted(glob.glob("/dev/cu.usbserial*"))
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise RuntimeError("No /dev/cu.usbserial* port found; pass --port or set NEO_PORT")
    raise RuntimeError(f"Multiple serial ports found ({', '.join(matches)}); pass --port")


def open_serial(port: str, baud: int = 115200, timeout: float = 2.0):
    if serial is None:
        raise RuntimeError("pyserial is not installed; run 'make setup-deps'")
    return serial.Serial(
        port=port,
        baudrate=baud,
        bytesize=8,
        parity="N",
        stopbits=1,
        timeout=timeout,
    )


def read_exact(ser, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = ser.read(n - len(buf))
        if not chunk:
            raise TimeoutError(f"Timed out reading {n} bytes (got {len(buf)})")
        buf.extend(chunk)
    return bytes(buf)


def read_status_line(ser, expected_token: str) -> str:
    """Read console lines until expected_token (or ERR) is seen."""
    buf = bytearray()
    while True:
        ch = ser.read(1)
        if not ch:
            raise TimeoutError(
                f"Timed out waiting for '{expected_token}' (partial={buf!r})"
            )
        buf.extend(ch)
        if ch == b"\n":
            line = buf.decode("ascii", errors="replace").strip()
            buf.clear()
            if expected_token in line:
                return line
            if "ERR" in line:
                raise RuntimeError(f"Target reported error: {line}")


def do_put(ser, local_file: Path, neo_path: str) -> None:
    if not local_file.is_file():
        raise FileNotFoundError(f"Local file not found: {local_file}")
    path_bytes = neo_path.strip().encode("ascii")
    if not (1 <= len(path_bytes) <= 79):
        raise ValueError("NEO path length must be 1..79 ASCII bytes")

    data = local_file.read_bytes()
    file_size = len(data)

    # Wake monitor hook (DLE STX) and send PUT header
    ser.write(
        bytes([DLE, STX, ord("P"), len(path_bytes)])
        + path_bytes
        + struct.pack("<I", file_size)
    )
    ser.flush()

    # Wait for console status line + header ACK (target opened/created FAT16 file)
    read_status_line(ser, "RECEIVING")
    hdr_resp = read_exact(ser, 1)[0]
    if hdr_resp == CAN:
        raise RuntimeError(f"Target rejected PUT header for {neo_path}")
    if hdr_resp != ACK:
        raise RuntimeError(f"Unexpected PUT header response 0x{hdr_resp:02X}")

    offset = 0
    while offset < file_size:
        chunk = data[offset : offset + BLOCK_SIZE]
        crc = crc16_ccitt_false(chunk)
        frame = struct.pack("<H", len(chunk)) + chunk + struct.pack("<H", crc)

        for attempt in range(1, MAX_RETRIES + 1):
            ser.write(frame)
            ser.flush()
            resp = read_exact(ser, 1)[0]
            if resp == ACK:
                break
            if resp == CAN:
                raise RuntimeError("Target aborted PUT with CAN (0x18)")
            if resp == NAK:
                if attempt == MAX_RETRIES:
                    raise RuntimeError(
                        f"Block at offset {offset} failed after {MAX_RETRIES} NAKs"
                    )
                continue
            raise RuntimeError(f"Unexpected response byte 0x{resp:02X} during PUT")
        offset += len(chunk)

    read_status_line(ser, "DONE")
    print(f"PUT complete: {local_file} -> {neo_path} ({file_size} bytes)")


def do_get(ser, neo_path: str, local_file: Path) -> None:
    path_bytes = neo_path.strip().encode("ascii")
    if not (1 <= len(path_bytes) <= 79):
        raise ValueError("NEO path length must be 1..79 ASCII bytes")

    ser.write(bytes([DLE, STX, ord("G"), len(path_bytes)]) + path_bytes)
    ser.flush()

    read_status_line(ser, "SENDING")
    status = read_exact(ser, 1)[0]
    if status != 0x00:
        raise RuntimeError(f"Target rejected GET for {neo_path} (status=0x{status:02X})")

    (file_size,) = struct.unpack("<I", read_exact(ser, 4))
    out = bytearray()
    remaining = file_size

    while remaining > 0:
        expected_len = min(BLOCK_SIZE, remaining)
        for attempt in range(1, MAX_RETRIES + 1):
            (chunk_len,) = struct.unpack("<H", read_exact(ser, 2))
            if chunk_len == 0 or chunk_len > BLOCK_SIZE or chunk_len != expected_len:
                ser.write(bytes([NAK]))
                ser.flush()
                if attempt == MAX_RETRIES:
                    raise RuntimeError(
                        f"Invalid chunk_len {chunk_len} (expected {expected_len})"
                    )
                continue
            payload = read_exact(ser, chunk_len)
            (wire_crc,) = struct.unpack("<H", read_exact(ser, 2))
            if crc16_ccitt_false(payload) == wire_crc:
                out.extend(payload)
                remaining -= chunk_len
                ser.write(bytes([ACK]))
                ser.flush()
                break
            ser.write(bytes([NAK]))
            ser.flush()
            if attempt == MAX_RETRIES:
                raise RuntimeError(f"CRC mismatch after {MAX_RETRIES} retries during GET")

    read_status_line(ser, "DONE")
    local_file.parent.mkdir(parents=True, exist_ok=True)
    local_file.write_bytes(bytes(out))
    print(f"GET complete: {neo_path} -> {local_file} ({file_size} bytes)")


def interactive_term(ser) -> None:
    print("Connected to AIM-65 NEO. Press Ctrl-T (or Ctrl-]) for neo> command menu.")
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while True:
            rlist, _, _ = select.select([fd], [], [], 0.02)
            if fd in rlist:
                ch = os.read(fd, 1)
                if not ch:
                    break
                if ch[0] in (0x1D, 0x14):  # Ctrl-] or Ctrl-T
                    termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
                    try:
                        while True:
                            cmd_line = input("\nneo> ").strip()
                            if not cmd_line or cmd_line == "c":
                                break
                            if cmd_line == "help":
                                print(
                                    "Commands: put <local> <neo_path> | "
                                    "get <neo_path> <local> | c | exit"
                                )
                                continue
                            if cmd_line == "exit":
                                return
                            parts = cmd_line.split()
                            try:
                                if parts[0] == "put" and len(parts) == 3:
                                    do_put(ser, Path(parts[1]), parts[2])
                                elif parts[0] == "get" and len(parts) == 3:
                                    do_get(ser, parts[1], Path(parts[2]))
                                else:
                                    print(
                                        "Usage: put <local> <neo_path> | "
                                        "get <neo_path> <local> | c | exit"
                                    )
                            except Exception as exc:
                                print(f"[ERROR] {exc}")
                    finally:
                        tty.setraw(fd)
                    continue
                ser.write(ch)
                ser.flush()

            waiting = getattr(ser, "in_waiting", 0)
            if waiting:
                data = ser.read(waiting)
                if data:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AIM-65 NEO UART terminal and file transfer tool"
    )
    parser.add_argument("--port", help="Serial device path (or set NEO_PORT)")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate")
    parser.add_argument(
        "--timeout", type=float, default=2.0, help="Serial read timeout in seconds"
    )

    sub = parser.add_subparsers(dest="subcommand", required=True)

    p_put = sub.add_parser("put", help="Transfer local file to NEO SD card")
    p_put.add_argument("local_file", type=Path)
    p_put.add_argument("neo_path")

    p_get = sub.add_parser("get", help="Transfer NEO SD card file to local path")
    p_get.add_argument("neo_path")
    p_get.add_argument("local_file", type=Path)

    sub.add_parser("term", help="Interactive serial terminal with Ctrl-] escape prompt")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    port = resolve_port(args.port)
    with open_serial(port=port, baud=args.baud, timeout=args.timeout) as ser:
        if args.subcommand == "put":
            do_put(ser, args.local_file, args.neo_path)
        elif args.subcommand == "get":
            do_get(ser, args.neo_path, args.local_file)
        elif args.subcommand == "term":
            interactive_term(ser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
