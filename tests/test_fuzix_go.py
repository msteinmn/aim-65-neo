"""Phase 1 end-to-end tests for the Go VM (/bin/go) running on FUZIX 0.5."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
GO_NEO_DIR = REPO_ROOT / "go_neo"
GOZC = GO_NEO_DIR / "build" / "phase2" / "gozc"
GOZ_VM_HOST = GO_NEO_DIR / "build" / "phase2" / "goz_vm_host"
FUZIX_USERLAND_BIN = REPO_ROOT / "fuzix" / "userland" / "bin"
FUZIX_GO_BIN = FUZIX_USERLAND_BIN / "go.bin"
ROM_DIR = REPO_ROOT / "build" / "rom"

# Core Phase 1 corpus (arithmetic, recursion, control flow, float32, slices/strings/structs)
PHASE1_PROGRAMS = [
    ("fib",     "01_fib.go"),
    ("recfib",  "02_rec_fib.go"),
    ("arith",   "03_arith.go"),
    ("float32", "04_float32.go"),
    ("branch",  "05_branch.go"),
    ("gcd",     "06_gcd.go"),
    ("sort",    "02_sort.go"),
    ("strrev",  "03_strrev.go"),
    ("struct",  "04_struct.go"),
]


def _find_go_fixture(filename: str) -> Path:
    matches = sorted((GO_NEO_DIR / "tests").rglob(filename))
    assert matches, f"Fixture {filename} not found under {GO_NEO_DIR / 'tests'}"
    return matches[0]


def _ensure_go_tools() -> None:
    if not GOZC.is_file() or not GOZ_VM_HOST.is_file():
        subprocess.run(["make", "go-vm"], cwd=REPO_ROOT, check=True)
    assert GOZC.is_file(), f"Missing {GOZC}"
    assert GOZ_VM_HOST.is_file(), f"Missing {GOZ_VM_HOST}"
    if not FUZIX_GO_BIN.is_file():
        subprocess.run(
            [sys.executable, str(REPO_ROOT / "fuzix" / "tools" / "build_userland.py"), "--batch", "go"],
            cwd=REPO_ROOT,
            check=True,
        )
    assert FUZIX_GO_BIN.is_file(), f"Missing {FUZIX_GO_BIN}"


def _norm_output(s: str) -> str:
    lines = [ln.rstrip() for ln in s.replace("\r\n", "\n").replace("\r", "\n").splitlines()]
    return "\n".join(lines).strip()


def test_fuzix_go_phase1_binary_header() -> None:
    """Fast check: verify fuzix/userland/bin/go.bin is a valid MB81 multi-bank 0x80A8 binary."""
    _ensure_go_tools()
    blob = FUZIX_GO_BIN.read_bytes()
    assert len(blob) > 1024
    # 0x80A8 FUZIX 65C816 executable header + MB81 multi-bank descriptor
    assert blob[0] == 0xA8 and blob[1] == 0x80
    assert b"MB81" in blob, "Expected MB81 multi-bank header in go.bin"


@pytest.mark.slow
def test_fuzix_go_phase1_core_programs_in_simulator(tmp_path: Path) -> None:
    """Phase 1 E2E: boot FUZIX 0.5, run core .GOZ binaries on /bin/go, match host VM output."""
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus

    if not (ROM_DIR / "Fuzix_ROM.raw").is_file() or not (ROM_DIR / "Math_ROM.raw").is_file():
        pytest.skip("ROMs not built (run make neo math-rom fuzix-rom)")

    _ensure_go_tools()

    # 1. Compile all Phase 1 fixtures to .goz and capture host VM reference outputs
    extra_bins: dict[str, bytes] = {"go": FUZIX_GO_BIN.read_bytes()}
    free_bin = FUZIX_USERLAND_BIN / "free.bin"
    has_free = free_bin.is_file()
    if has_free:
        extra_bins["free"] = free_bin.read_bytes()

    expected: dict[str, str] = {}
    for short_name, fname in PHASE1_PROGRAMS:
        src = _find_go_fixture(fname)
        goz_path = tmp_path / f"{short_name}.goz"
        c_res = subprocess.run(
            [str(GOZC), "-o", str(goz_path), str(src)],
            capture_output=True,
            text=True,
        )
        assert c_res.returncode == 0, f"gozc failed on {fname}:\n{c_res.stdout}\n{c_res.stderr}"

        h_res = subprocess.run(
            [str(GOZ_VM_HOST), str(goz_path)],
            capture_output=True,
            text=True,
        )
        assert h_res.returncode == 0, f"goz_vm_host failed on {fname}:\n{h_res.stdout}\n{h_res.stderr}"

        extra_bins[f"t_{short_name}.goz"] = goz_path.read_bytes()
        expected[short_name] = _norm_output(h_res.stdout)

    # 2. Build minimal temporary FUZIX SD image with /bin/go and /bin/t_*.goz
    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sd_img = tmp_path / "fuzix_go_p1.img"
    build_sd_image(
        sd_img,
        fs_blocks=2048,
        extra_bins=extra_bins,
        include_man=False,
    )

    # 3. Boot FUZIX 0.5 from Flash Bank $27
    bus = MemoryBus(system="neo")
    for fname, addr in [
        ("aim65_neo.raw", 0x200000),
        ("Bank20_Editor.raw", 0x205000),
        ("Bank20_MonitorAPI.raw", 0x208000),
        ("Bank20_Disasm.raw", 0x209000),
        ("Bank20_Mnemonic.raw", 0x20A000),
        ("Bank20_LineEditor.raw", 0x20B000),
        ("Bank20_Monitor.raw", 0x20E000),
        ("Math_ROM.raw", 0x250000),
        ("Fuzix_ROM.raw", 0x270000),
    ]:
        p = ROM_DIR / fname
        if p.is_file():
            bus.load_binary(p.read_bytes(), addr)

    console = MemoryConsoleAdapter()
    devs = setup_neo(bus, sd_image=str(sd_img), console=console)
    via = devs["via"]
    kbd = devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    def run_until(predicate, max_steps: int = 35_000_000) -> str:
        for step in range(max_steps):
            cycles = cpu.step()
            via.tick(cycles if cycles > 0 else 4)
            if step & 0x1FF:
                continue
            txt = console.full_text()
            if predicate(txt):
                return txt
        raise AssertionError(f"Timeout waiting for FUZIX output; tail:\n{console.full_text()[-1200:]}")

    def has_prompt(s: str) -> bool:
        norm = s.replace("\r\n", "\n").replace("\r", "\n")
        return norm.endswith("$ ") or norm.endswith("# ") or "\n$ " in norm or "\n# " in norm

    # Login as root
    run_until(lambda t: "login: " in t, max_steps=40_000_000)
    mark = len(console.full_text())
    console.send_keys("root\r")
    run_until(lambda t: has_prompt(t[mark:]), max_steps=20_000_000)

    def run_single_cmd(cmd: str, max_steps: int = 80_000_000) -> str:
        """Run one command on the minimal FUZIX shell (no `;` or `$?` required)."""
        start_mark = len(console.full_text())
        console.send_keys(f"{cmd}\r")
        txt = run_until(lambda t: has_prompt(t[start_mark:]), max_steps=max_steps)
        chunk = txt[start_mark:].replace("\r\n", "\n").replace("\r", "\n")
        lines = chunk.splitlines()
        # Drop echoed command line at top (if present)
        if lines and cmd in lines[0]:
            lines = lines[1:]
        # Drop trailing shell prompt line ("$ " or "# ")
        while lines and lines[-1].strip() in ("$", "#"):
            lines.pop()
        return _norm_output("\n".join(lines))

    # 4. Snapshot free memory before running /bin/go
    free_before = run_single_cmd("/bin/free") if has_free else ""

    # 5. Execute every Phase 1 .GOZ program and compare against host reference VM
    for short_name, fname in PHASE1_PROGRAMS:
        body = run_single_cmd(f"/bin/go /bin/t_{short_name}.goz", max_steps=80_000_000)
        assert not body.startswith("go:"), f"/bin/go reported error on {fname}:\n{body}"
        assert body == expected[short_name], (
            f"Output mismatch on {fname} (FUZIX /bin/go vs goz_vm_host):\n"
            f"--- EXPECTED ---\n{expected[short_name]}\n"
            f"--- GOT ---\n{body}"
        )

    # 6. Verify all 6 ram_extra banks were returned cleanly to pfree[]
    if has_free:
        free_after = run_single_cmd("/bin/free")
        assert free_after == free_before, (
            f"Possible bank leak after running /bin/go:\nBEFORE:\n{free_before}\nAFTER:\n{free_after}"
        )
