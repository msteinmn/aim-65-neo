"""End-to-end test for Calypsi C IRQV4_FAR ($00:A4EA) interrupt handling."""

from pathlib import Path
import shutil
import subprocess

import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR, DEFAULT_SD_IMG

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = REPO_ROOT / "calypsi" / "examples"


def _build_example_pgz(tmp_path: Path, target_name: str) -> bytes:
    if not shutil.which("cc65816") or not shutil.which("ln65816"):
        pytest.skip("Calypsi toolchain (cc65816/ln65816) not in PATH")

    obj_dir = tmp_path / "obj"
    out_dir = tmp_path / "pgz"
    target_path = out_dir / target_name
    subprocess.run(
        [
            "make",
            "-C",
            str(EXAMPLES_DIR),
            "OBJ_DIR=" + str(obj_dir),
            "OUT_DIR=" + str(out_dir),
            str(target_path),
        ],
        check=True,
    )
    data = target_path.read_bytes()
    assert data[0] in (ord("Z"), ord("z")), f"Unexpected PGZ header: {data[:8]!r}"
    return data


def _fmt24(addr: int) -> str:
    return f"{(addr >> 16) & 0xFF:02X}:{addr & 0xFFFF:04X}"


def _stage_file_via_monitor_dump(aim65: AIM65TestHarness, filename: str, payload: bytes) -> None:
    base_addr = 0x050000
    end_addr = base_addr + len(payload) - 1
    aim65.write_mem(base_addr, payload)

    aim65.send("D")
    aim65.expect("FROM=", max_steps=1_000_000)
    aim65.send(_fmt24(base_addr) + "\r")
    aim65.expect("TO=", max_steps=1_000_000)
    aim65.send(_fmt24(end_addr) + "\r")
    aim65.expect("F=", max_steps=1_000_000)
    aim65.send(filename + "\r")
    aim65.expect("DONE", max_steps=15_000_000)
    aim65.expect("<", max_steps=1_000_000)


def test_calypsi_c_irqv4_far_timer1(tmp_path: Path) -> None:
    """Build TESTIRQ.PGZ, run under SD-DOS, verify VIA T1 C ISR delivery & IRQV4_FAR restore."""
    pgz_data = _build_example_pgz(tmp_path, "TESTIRQ.PGZ")
    sd_img = tmp_path / "sd.img"
    shutil.copy2(DEFAULT_SD_IMG, sd_img)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        orig_vec = bytes(aim65.mem.read(0x00A4EA + i) for i in range(3))

        _stage_file_via_monitor_dump(aim65, "TESTIRQ.PGZ", pgz_data)

        aim65.send(">")
        aim65.expect("SD>", max_steps=5_000_000)
        aim65.send("RUN TESTIRQ\r")
        out = aim65.expect("SD>", max_steps=15_000_000)

        assert "C_IRQ_OK" in out, f"Expected C_IRQ_OK in output, got: {out!r}"
        restored_vec = bytes(aim65.mem.read(0x00A4EA + i) for i in range(3))
        assert restored_vec == orig_vec, (
            f"IRQV4_FAR not restored: orig={orig_vec.hex()} after={restored_vec.hex()}"
        )
