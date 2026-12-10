from __future__ import annotations

import subprocess
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
GO_NEO = REPO_ROOT / "go_neo"
PHASE1_DIR = GO_NEO / "tests" / "phase1"
BUILD_DIR = GO_NEO / "build" / "phase2"
GOZC_BIN = BUILD_DIR / "gozc"
VM_HEX = BUILD_DIR / "goz_vm_neo.hex"

GOZ_LOAD_ADDR = 0x010000


def _load_intel_hex(aim65, hex_path: Path) -> None:
    upper = 0
    for raw_line in hex_path.read_text(encoding="ascii").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        assert line.startswith(":")
        byte_count = int(line[1:3], 16)
        addr16 = int(line[3:7], 16)
        rec_type = int(line[7:9], 16)
        data = bytes.fromhex(line[9 : 9 + byte_count * 2])
        if rec_type == 0x00:
            aim65.write_mem(upper + addr16, data)
        elif rec_type == 0x01:
            break
        elif rec_type == 0x04:
            upper = int.from_bytes(data, "big") << 16
        elif rec_type == 0x02:
            upper = int.from_bytes(data, "big") << 4


def _run_cmd(cmd: list[str]) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, f"cmd failed: {cmd}\nstdout:\n{p.stdout}\nstderr:\n{p.stderr}"
    return p.stdout + p.stderr


def _extract_vm_stdout(raw: str) -> str:
    """Normalize CRLF, strip Monitor 'G/' echo and trailing '<' prompt."""
    norm = raw.replace("\r\n", "\n").replace("\r", "\n")
    if norm.startswith("G>//"):
        norm = norm[4:]
    elif norm.startswith("G/"):
        norm = norm[2:]
    if norm.endswith("<"):
        norm = norm[:-1]
    return norm.strip()


PHASE4_DIR = GO_NEO / "tests" / "phase4"
PHASE5_DIR = GO_NEO / "tests" / "phase5"
PHASE7_DIR = GO_NEO / "tests" / "phase7"
PHASE8_DIR = GO_NEO / "tests" / "phase8"
PHASE1_TESTS = sorted(
    list(PHASE1_DIR.glob("*.go")) + list(PHASE4_DIR.glob("*.go")) + list(PHASE5_DIR.glob("*.go")) + list(PHASE7_DIR.glob("*.go")) + list(PHASE8_DIR.glob("*.go")),
    key=lambda p: p.name,
)


@pytest.mark.parametrize("go_src", PHASE1_TESTS, ids=[p.name for p in PHASE1_TESTS])
def test_go_vm_3way_differential(aim65, go_src: Path) -> None:
    if not VM_HEX.is_file() or not GOZC_BIN.is_file():
        pytest.skip("Go VM not built; run 'make go-vm'")

    goz_path = BUILD_DIR / f"{go_src.stem}.goz"

    # 1. Ground truth: real Go on host
    expected = _run_cmd(["go", "run", str(go_src)]).strip()

    # 2. Compile to .GOZ and verify on Go Reference VM
    _run_cmd([str(GOZC_BIN), "-o", str(goz_path), str(go_src)])
    ref_out = _run_cmd([str(GOZC_BIN), "-run", str(goz_path)]).strip()
    assert ref_out == expected, f"Ref VM mismatch for {go_src.name}"

    # 3. Execute on 65C816 AIM-65 NEO simulator
    aim65.boot()
    _load_intel_hex(aim65, VM_HEX)
    aim65.write_mem(GOZ_LOAD_ADDR, goz_path.read_bytes())

    aim65.send("*02:0000\r")
    aim65.expect("<")

    raw_out = aim65.send_command("G/", append_cr=False, max_steps=30_000_000)
    sim_out = _extract_vm_stdout(raw_out)

    assert sim_out == expected, (
        f"65C816 VM mismatch for {go_src.name}:\n"
        f"  expected: {expected!r}\n"
        f"  sim_out:  {sim_out!r}\n"
        f"  raw_out:  {raw_out!r}"
    )


def test_go_pgz_via_sddos(aim65, sd_integrity_guard) -> None:
    """End-to-end SD-DOS test: dump .GOZ to SD card and run via 'SD> GO <file.goz>'."""
    pgz_path = REPO_ROOT / "build" / "cmd" / "GO.PGZ"
    if not pgz_path.is_file() or not GOZC_BIN.is_file():
        pytest.skip("GO.PGZ not built; run 'make go-vm os-sd'")

    fib_goz = BUILD_DIR / "01_fib.goz"
    chan_goz = BUILD_DIR / "05_chan.goz"
    _run_cmd([str(GOZC_BIN), "-o", str(fib_goz), str(PHASE1_DIR / "01_fib.go")])
    _run_cmd([str(GOZC_BIN), "-o", str(chan_goz), str(PHASE5_DIR / "05_chan.go")])

    fib_bytes = fib_goz.read_bytes()
    chan_bytes = chan_goz.read_bytes()

    aim65.boot()

    # Load FIB.GOZ and CHAN.GOZ into Bank $01 SRAM and dump them to SD card via Monitor 'D'
    for fname, payload in (("GO.PGZ", pgz_path.read_bytes()), ("FIB.GOZ", fib_bytes), ("CHAN.GOZ", chan_bytes)):
        aim65.write_mem(0x010000, payload)
        end_addr = 0x010000 + len(payload) - 1
        aim65.send("D")
        aim65.expect("FROM=", max_steps=5_000_000)
        aim65.send("01:0000\r")
        aim65.expect("TO=", max_steps=5_000_000)
        aim65.send(f"{end_addr >> 16:02X}:{end_addr & 0xFFFF:04X}\r")
        aim65.expect("F=", max_steps=5_000_000)
        aim65.send(fname + "\r")
        aim65.expect("<", max_steps=10_000_000)

    # Enter SD-DOS shell and run both Go programs via /BIN/GO.PGZ
    aim65.send(">")
    aim65.expect("SD> ", max_steps=5_000_000)

    aim65.send("GO FIB.GOZ\r")
    out_fib = aim65.expect("SD> ", max_steps=30_000_000)
    assert "832040" in out_fib, f"Unexpected GO FIB.GOZ output: {out_fib!r}"

    aim65.send("GO CHAN.GOZ\r")
    out_chan = aim65.expect("SD> ", max_steps=30_000_000)
    assert "385" in out_chan, f"Unexpected GO CHAN.GOZ output: {out_chan!r}"

    aim65.send("\x1b")
    aim65.expect("<", max_steps=5_000_000)


def test_go_os_file_io_3way_and_sddos(aim65, sd_integrity_guard, tmp_path) -> None:
    """3-way test of standard Go 'os' file I/O: go run vs. gozc -run vs. 65C816 SD-DOS."""
    pgz_path = REPO_ROOT / "build" / "cmd" / "GO.PGZ"
    go_src = GO_NEO / "tests" / "phase9" / "01_os_file_io.go"
    if not pgz_path.is_file() or not GOZC_BIN.is_file():
        pytest.skip("GO.PGZ not built; run 'make go-vm os-sd'")

    goz_path = tmp_path / "FILEIO.GOZ"
    _run_cmd([str(GOZC_BIN), "-o", str(goz_path), str(go_src)])

    # 1. Ground truth: real 'go run' in an isolated temp directory
    dir_go = tmp_path / "run_go"
    dir_go.mkdir()
    p_go = subprocess.run(["go", "run", str(go_src)], cwd=str(dir_go), capture_output=True, text=True)
    assert p_go.returncode == 0, f"go run failed:\n{p_go.stdout}\n{p_go.stderr}"
    expected = (p_go.stdout + p_go.stderr).strip()

    # 2. Go Reference VM ('gozc -run') in an isolated temp directory
    dir_ref = tmp_path / "run_ref"
    dir_ref.mkdir()
    p_ref = subprocess.run([str(GOZC_BIN), "-run", str(goz_path)], cwd=str(dir_ref), capture_output=True, text=True)
    assert p_ref.returncode == 0, f"gozc -run failed:\n{p_ref.stdout}\n{p_ref.stderr}"
    ref_out = (p_ref.stdout + p_ref.stderr).strip()
    assert ref_out == expected, f"Ref VM mismatch:\nexpected:\n{expected}\ngot:\n{ref_out}"

    # 3. 65C816 AIM-65 NEO SD-DOS execution
    aim65.boot()
    for fname, payload in (("GO.PGZ", pgz_path.read_bytes()), ("FILEIO.GOZ", goz_path.read_bytes())):
        aim65.write_mem(0x010000, payload)
        end_addr = 0x010000 + len(payload) - 1
        aim65.send("D")
        aim65.expect("FROM=", max_steps=5_000_000)
        aim65.send("01:0000\r")
        aim65.expect("TO=", max_steps=5_000_000)
        aim65.send(f"{end_addr >> 16:02X}:{end_addr & 0xFFFF:04X}\r")
        aim65.expect("F=", max_steps=5_000_000)
        aim65.send(fname + "\r")
        aim65.expect("<", max_steps=10_000_000)

    aim65.send(">")
    aim65.expect("SD> ", max_steps=5_000_000)

    aim65.send("GO FILEIO.GOZ\r")
    out_neo = aim65.expect("SD> ", max_steps=60_000_000)
    norm_neo = out_neo.replace("\r\n", "\n").replace("\r", "\n")
    for line in expected.splitlines():
        assert line in norm_neo, f"Missing {line!r} in 65C816 output:\n{norm_neo}"

    aim65.send("\x1b")
    aim65.expect("<", max_steps=5_000_000)

    # 4. Compile-time diagnostic for unsupported os.O_RDWR
    bad_src = tmp_path / "bad_rdwr.go"
    bad_src.write_text(
        'package main\nimport "os"\nfunc main() { _, _ = os.OpenFile("X.TXT", os.O_RDWR|os.O_CREATE, 0644) }\n',
        encoding="utf-8",
    )
    p_bad = subprocess.run([str(GOZC_BIN), "-o", str(tmp_path / "bad.goz"), str(bad_src)], capture_output=True, text=True)
    assert p_bad.returncode != 0
    assert "O_RDWR" in (p_bad.stdout + p_bad.stderr)
