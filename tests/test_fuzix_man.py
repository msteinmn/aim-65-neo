"""End-to-end simulator verification for man(1), marksman(1), and AIM-65 NEO man pages."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
import pytest

from tests.test_fuzix_boot import (
    _ensure_fuzix_hex,
    _load_intel_hex,
    MemoryBus,
    MemoryConsoleAdapter,
    XR68M752,
    VIA6522,
    SDControllerCPLD,
    CPU65C816,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "fuzix" / "userland" / "bin"


def _build_fresh_man_sd(tmp_path: Path) -> Path:
    if shutil.which("cc65816") is None and not (BIN_DIR / "man.bin").is_file():
        pytest.skip("man.bin not built and Calypsi cc65816 not in PATH")

    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    import build_userland as bu
    from mk_sdcard import build_sd_image

    if shutil.which("cc65816") is not None:
        if not (BIN_DIR / "man.bin").is_file():
            bu.build_app("man", [bu.UPSTREAM / "Applications/util/man.c"], BIN_DIR / "man.bin")
        if not (BIN_DIR / "marksman.bin").is_file():
            bu.build_app(
                "marksman",
                [bu.UPSTREAM / "Applications/util/marksman.c"],
                BIN_DIR / "marksman.bin",
                extra_cflags=["-O0"],
            )

    assert (BIN_DIR / "man.bin").is_file(), "man.bin missing"
    assert (BIN_DIR / "marksman.bin").is_file(), "marksman.bin missing"
    extra = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}

    sd_img = tmp_path / "man_test_sd.img"
    build_sd_image(sd_img, fs_blocks=8192, extra_bins=extra, include_man=True)
    return sd_img


def _run_man_session(tmp_path: Path, cmds: list[str], max_steps: int = 55_000_000) -> str:
    sd_img = _build_fresh_man_sd(tmp_path)
    hex_path = _ensure_fuzix_hex()

    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    prompt_seen_len = 0

    for step in range(max_steps):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = console.full_text()
        if not sent_bootdev and "bootdev:" in out:
            console.send_keys("hda1\r")
            sent_bootdev = True
            continue
        if sent_bootdev and not sent_login and "login:" in out:
            console.send_keys("root\r")
            sent_login = True
            prompt_seen_len = len(out)
            continue
        if sent_login:
            tail = out[prompt_seen_len:]
            if "\n# " in tail or tail.startswith("# "):
                if cmd_idx >= len(cmds):
                    return out
                prompt_seen_len = len(out)
                console.send_keys(cmds[cmd_idx] + "\r")
                cmd_idx += 1

    pytest.fail(f"Timed out at cmd_idx={cmd_idx}/{len(cmds)}. Output tail:\n{console.full_text()[-800:]}")


def test_fuzix_man_markdown_redirects_and_neo_pages(tmp_path: Path) -> None:
    out = _run_man_session(
        tmp_path,
        [
            "man -w 2 access",
            "man -w 4 neosd",
            "MANWIDTH=40 TERM=dumb man 2 fchmod | cat",
            "TERM=dumb man 4 neosd | cat",
            "apropos sd",
            "whatis access",
            "TERM=dumb man 1 cp | cat",
            "echo __MAN_DONE__",
        ],
    )
    assert "/usr/man/man2/access.2" in out
    assert "/usr/man/man4/neosd.4" in out
    # Redirect fchmod.2 -> #CHMOD(2) -> chmod.2 formatted without raw '##' or ANSI escapes
    assert "CHMOD(2)" in out
    assert "change the" in out
    assert "## NAME" not in out
    assert "\x1b[" not in out.split("MANWIDTH=40")[1]
    # Phase 2 NEO hardware page
    assert "NEOSD(4)" in out
    assert "4 MHz SCLK" in out
    # Search utilities (apropos / man -k and whatis / man -f)
    assert "neosd (4)" in out
    assert "access (2) - check user permissions for a file" in out
    # Harvested upstream roff page formatted by man(1) built-in roff engine
    assert "CP(1)" in out or "cp" in out.split("man 1 cp")[1]
    assert "__MAN_DONE__" in out
