from __future__ import annotations

import hashlib
import shutil
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))

import neo  # noqa: E402
from aim65_neo_sim.testing.harness import AIM65TestHarness  # noqa: E402

ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"


class HarnessSerialAdapter:
    """Raw 8-bit serial-like adapter over AIM65TestHarness UART Channel A."""

    def __init__(self, harness: AIM65TestHarness, max_steps_per_read: int = 15_000_000) -> None:
        self.h = harness
        self.max_steps_per_read = max_steps_per_read

    def write(self, data: bytes) -> int:
        self.h.console.staged_rx.extend(data)
        return len(data)

    def flush(self) -> None:
        pass

    def read(self, n: int = 1) -> bytes:
        out = bytearray()
        steps = 0
        while len(out) < n and steps < self.max_steps_per_read:
            avail = len(self.h.console.tx_buffer) - self.h.console.match_offset
            if avail > 0:
                take = min(avail, n - len(out))
                start = self.h.console.match_offset
                out.extend(self.h.console.tx_buffer[start : start + take])
                self.h.console.match_offset += take
                if len(out) >= n:
                    break
            self.h.step(500)
            steps += 500
        return bytes(out)


class CorruptFirstBlockAdapter(HarnessSerialAdapter):
    """Flips the last byte (CRC) of the first data frame to exercise NAK retry."""

    def __init__(self, harness: AIM65TestHarness) -> None:
        super().__init__(harness)
        self._writes = 0
        self.corrupted = False

    def write(self, data: bytes) -> int:
        self._writes += 1
        # Write 1 is the DLE STX 'P' header; write 2 is the first data block frame
        if self._writes == 2 and not self.corrupted and len(data) > 4:
            self.corrupted = True
            bad = bytearray(data)
            bad[-1] ^= 0xFF
            return super().write(bytes(bad))
        return super().write(data)


def test_crc16_ccitt_false_standard_vector() -> None:
    assert neo.crc16_ccitt_false(b"123456789") == 0x29B1


def test_uart_put_get_roundtrip_multiblock_binary(tmp_path: Path) -> None:
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built; run 'make os-sd'")

    sd_copy = tmp_path / "sd.img"
    shutil.copy2(OS_SD_IMG, sd_copy)

    # 1300 bytes (> 2 blocks) containing every byte value 0x00..0xFF
    payload = bytes((i * 37 + 13) & 0xFF for i in range(1300))
    src_file = tmp_path / "src.bin"
    dst_file = tmp_path / "dst.bin"
    src_file.write_bytes(payload)

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(sd_copy)) as h:
        h.boot()
        ser = HarnessSerialAdapter(h)

        neo.do_put(ser, src_file, "/XFER.BIN")
        h.expect("<", max_steps=1_000_000)

        neo.do_get(ser, "/XFER.BIN", dst_file)
        h.expect("<", max_steps=1_000_000)

    assert dst_file.read_bytes() == payload
    assert hashlib.sha256(dst_file.read_bytes()).hexdigest() == hashlib.sha256(payload).hexdigest()


def test_uart_put_bad_crc_nak_retry_recovery(tmp_path: Path) -> None:
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built; run 'make os-sd'")

    sd_copy = tmp_path / "sd.img"
    shutil.copy2(OS_SD_IMG, sd_copy)

    payload = b"AIM-65 NEO CRC RETRY TEST\r\n" + bytes(range(256))
    src_file = tmp_path / "retry_src.bin"
    dst_file = tmp_path / "retry_dst.bin"
    src_file.write_bytes(payload)

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(sd_copy)) as h:
        h.boot()
        ser = CorruptFirstBlockAdapter(h)

        neo.do_put(ser, src_file, "/RETRY.BIN")
        assert ser.corrupted is True
        h.expect("<", max_steps=1_000_000)

        neo.do_get(ser, "/RETRY.BIN", dst_file)
        h.expect("<", max_steps=1_000_000)

    assert dst_file.read_bytes() == payload


def test_uart_get_missing_file_returns_err(tmp_path: Path) -> None:
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built; run 'make os-sd'")

    sd_copy = tmp_path / "sd.img"
    shutil.copy2(OS_SD_IMG, sd_copy)
    dst_file = tmp_path / "missing.bin"

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(sd_copy)) as h:
        h.boot()
        ser = HarnessSerialAdapter(h)

        with pytest.raises(RuntimeError, match="rejected GET"):
            neo.do_get(ser, "/NOFILE.BIN", dst_file)

        # Target should print ERR and return cleanly to the Monitor '<' prompt
        h.expect("<", max_steps=1_000_000)

    assert not dst_file.exists()


def test_uart_put_get_existing_subdirectory_and_overwrite(tmp_path: Path) -> None:
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built; run 'make os-sd'")

    sd_copy = tmp_path / "sd.img"
    shutil.copy2(OS_SD_IMG, sd_copy)

    payload_v1 = bytes((i * 53 + 7) & 0xFF for i in range(1100))
    payload_v2 = bytes((i * 19 + 101) & 0xFF for i in range(600))
    src_v1 = tmp_path / "v1.bin"
    src_v2 = tmp_path / "v2.bin"
    dst_v1 = tmp_path / "out_v1.bin"
    dst_v2 = tmp_path / "out_v2.bin"
    src_v1.write_bytes(payload_v1)
    src_v2.write_bytes(payload_v2)

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(sd_copy)) as h:
        h.boot()

        # Create nested directories /SUBDIR/NESTED via SD-DOS shell
        h.send(">")
        h.expect("SD>", max_steps=1_000_000)
        h.send("MKDIR /SUBDIR\r")
        h.expect("SD>", max_steps=1_000_000)
        h.send("MKDIR /SUBDIR/NESTED\r")
        h.expect("SD>", max_steps=1_000_000)
        h.send("\x1b")
        h.expect("<", max_steps=1_000_000)

        ser = HarnessSerialAdapter(h)

        # 1. PUT new file into nested subdirectory, then GET it back
        neo.do_put(ser, src_v1, "/SUBDIR/NESTED/DATA.BIN")
        h.expect("<", max_steps=1_000_000)

        neo.do_get(ser, "/SUBDIR/NESTED/DATA.BIN", dst_v1)
        h.expect("<", max_steps=1_000_000)

        # 2. Overwrite existing file in nested subdirectory, then GET it back
        neo.do_put(ser, src_v2, "/SUBDIR/NESTED/DATA.BIN")
        h.expect("<", max_steps=1_000_000)

        neo.do_get(ser, "/SUBDIR/NESTED/DATA.BIN", dst_v2)
        h.expect("<", max_steps=1_000_000)

    assert dst_v1.read_bytes() == payload_v1
    assert dst_v2.read_bytes() == payload_v2


def test_uart_put_missing_subdirectory_fails_cleanly(tmp_path: Path) -> None:
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built; run 'make os-sd'")

    sd_copy = tmp_path / "sd.img"
    shutil.copy2(OS_SD_IMG, sd_copy)

    src_file = tmp_path / "orphan.bin"
    src_file.write_bytes(b"should fail")

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(sd_copy)) as h:
        h.boot()
        ser = HarnessSerialAdapter(h)

        with pytest.raises(RuntimeError, match="rejected PUT"):
            neo.do_put(ser, src_file, "/NOSUCH/FILE.BIN")

        h.expect("<", max_steps=1_000_000)
