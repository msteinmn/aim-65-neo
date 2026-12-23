"""Phase 2 end-to-end tests for FUZIX /bin/go:
  - Multi-bank BiBOP GC stress & non-contiguous bank safety
  - Channels, goroutines, fan-in, ping-pong, GC during channel blocking
  - Deterministic quantum preemption on CPU spin loops (no kernel IRQ touch)
  - Hash maps, closures, interfaces & type assertions, defer/panic/recover
"""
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

# Phase 2 corpus: concurrency, GC stress, maps, closures, interfaces, defer/panic, spin preemption
PHASE2_PROGRAMS = [
    ("chan",     "05_chan.go"),
    ("fanin",    "08_fanin.go"),
    ("maps",     "09_maps.go"),
    ("clos",     "10_closures.go"),
    ("iface",    "11_interfaces.go"),
    ("defer",    "12_defer_panic.go"),
    ("pingpong", "p8_21_ping_pong.go"),
    ("gcchan",   "p8_26_gc_during_chan.go"),
    ("preempt",  "p8_41_preempt_spin.go"),
    ("gcstress", "07_gc_stress.go"),
]


def _find_go_fixture(filename: str) -> Path:
    matches = sorted((GO_NEO_DIR / "tests").rglob(filename))
    assert matches, f"Fixture {filename} not found under {GO_NEO_DIR / 'tests'}"
    return matches[0]


def _ensure_go_tools() -> None:
    if not GOZC.is_file() or not GOZ_VM_HOST.is_file():
        subprocess.run(["make", "go-vm"], cwd=REPO_ROOT, check=True)
    if not FUZIX_GO_BIN.is_file():
        subprocess.run(
            [sys.executable, str(REPO_ROOT / "fuzix" / "tools" / "build_userland.py"), "--batch", "go"],
            cwd=REPO_ROOT,
            check=True,
        )


def _norm_output(s: str) -> str:
    lines = [ln.rstrip() for ln in s.replace("\r\n", "\n").replace("\r", "\n").splitlines()]
    return "\n".join(lines).strip()


def test_host_vm_phase2_concurrency_and_extended(tmp_path: Path) -> None:
    """Fast host verification: goz_vm_host matches `go run` across all Phase 2 programs."""
    _ensure_go_tools()
    for short_name, fname in PHASE2_PROGRAMS:
        src = _find_go_fixture(fname)
        goz_path = tmp_path / f"{short_name}.goz"
        subprocess.run([str(GOZC), "-o", str(goz_path), str(src)], check=True, capture_output=True)

        host_res = subprocess.run([str(GOZ_VM_HOST), str(goz_path)], capture_output=True, text=True)
        assert host_res.returncode == 0, f"goz_vm_host failed on {fname}:\n{host_res.stdout}\n{host_res.stderr}"

        go_res = subprocess.run(["go", "run", str(src)], capture_output=True, text=True)
        # Note: go run writes println() to stderr
        go_out = _norm_output(go_res.stdout + go_res.stderr)
        assert _norm_output(host_res.stdout) == go_out, (
            f"Host VM mismatch vs `go run` on {fname}:\nEXPECTED:\n{go_out}\nGOT:\n{host_res.stdout}"
        )


@pytest.mark.slow
def test_fuzix_go_phase2_concurrency_gc_and_extended_in_simulator(tmp_path: Path) -> None:
    """Phase 2 E2E on FUZIX 0.5: channels, goroutines, quantum preemption, BiBOP GC, maps, closures, interfaces, defer/panic."""
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus

    if not (ROM_DIR / "Fuzix_ROM.raw").is_file() or not (ROM_DIR / "Math_ROM.raw").is_file():
        pytest.skip("ROMs not built (run make neo math-rom fuzix-rom)")

    _ensure_go_tools()

    extra_bins: dict[str, bytes] = {"go": FUZIX_GO_BIN.read_bytes()}
    free_bin = FUZIX_USERLAND_BIN / "free.bin"
    has_free = free_bin.is_file()
    if has_free:
        extra_bins["free"] = free_bin.read_bytes()

    expected: dict[str, str] = {}
    for short_name, fname in PHASE2_PROGRAMS:
        src = _find_go_fixture(fname)
        goz_path = tmp_path / f"{short_name}.goz"
        subprocess.run([str(GOZC), "-o", str(goz_path), str(src)], check=True, capture_output=True)
        h_res = subprocess.run([str(GOZ_VM_HOST), str(goz_path)], capture_output=True, text=True, check=True)
        extra_bins[f"p2_{short_name}.goz"] = goz_path.read_bytes()
        expected[short_name] = _norm_output(h_res.stdout)

    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sd_img = tmp_path / "fuzix_go_p2.img"
    build_sd_image(
        sd_img,
        fs_blocks=2048,
        extra_bins=extra_bins,
        include_man=False,
    )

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

    def run_until(predicate, max_steps: int = 40_000_000) -> str:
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

    run_until(lambda t: "login: " in t, max_steps=40_000_000)
    mark = len(console.full_text())
    console.send_keys("root\r")
    run_until(lambda t: has_prompt(t[mark:]), max_steps=20_000_000)

    def run_single_cmd(cmd: str, max_steps: int = 120_000_000) -> str:
        start_mark = len(console.full_text())
        console.send_keys(f"{cmd}\r")
        txt = run_until(lambda t: has_prompt(t[start_mark:]), max_steps=max_steps)
        chunk = txt[start_mark:].replace("\r\n", "\n").replace("\r", "\n")
        lines = chunk.splitlines()
        if lines and cmd in lines[0]:
            lines = lines[1:]
        while lines and lines[-1].strip() in ("$", "#"):
            lines.pop()
        return _norm_output("\n".join(lines))

    # Exercise pfree[] churn before measuring / running /bin/go
    run_single_cmd("/bin/ls /bin")
    free_before = run_single_cmd("/bin/free") if has_free else ""

    for short_name, fname in PHASE2_PROGRAMS:
        budget = 250_000_000 if short_name == "gcstress" else 100_000_000
        body = run_single_cmd(f"/bin/go /bin/p2_{short_name}.goz", max_steps=budget)
        assert not body.startswith("go:"), f"/bin/go error on {fname}:\n{body}"
        assert body == expected[short_name], (
            f"Output mismatch on {fname} (FUZIX /bin/go vs goz_vm_host):\n"
            f"--- EXPECTED ---\n{expected[short_name]}\n"
            f"--- GOT ---\n{body}"
        )

    if has_free:
        free_after = run_single_cmd("/bin/free")
        assert free_after == free_before, (
            f"Bank leak detected after Phase 2 runs:\nBEFORE:\n{free_before}\nAFTER:\n{free_after}"
        )
