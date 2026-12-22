"""Phase 4 FOR-NEO FUZIX integration & SD-DOS fixture reuse test suite.

Reuses the existing SD-DOS Fortran 77 fixtures (tests/fortran/{valid,invalid_*,unsupported})
against --target=fuzix, verifies Bank $25 Math ROM JSL emission, executes reused SD-DOS
programs plus transcendentals/COMMON/DATA/FORMAT inside a single FUZIX simulator session
under both SW Math ROM and Teensy 4.1 HW FPU modes, and checks native /bin/fort parity.
"""
from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_BIN = REPO_ROOT / "fuzix" / "userland" / "bin" / "fort.bin"
FIXTURES_DIR = REPO_ROOT / "tests" / "fortran"


def _fort_sources_mtime() -> float:
    fort_dir = REPO_ROOT / "src" / "cmd" / "fort"
    return max(
        p.stat().st_mtime
        for p in list(fort_dir.glob("*.c")) + list(fort_dir.glob("*.h"))
    )


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file() or FORT_HOST.stat().st_mtime < _fort_sources_mtime():
        subprocess.run(
            ["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"],
            check=True,
        )
    return FORT_HOST


def _run_gfortran(tmp_path: Path, stem: str, src_path: Path) -> str | None:
    gf = shutil.which("gfortran")
    if not gf:
        return None
    exe = tmp_path / f"{stem}_gf"
    c = subprocess.run(
        [gf, "-std=legacy", "-w", str(src_path), "-o", str(exe)],
        capture_output=True,
        text=True,
    )
    if c.returncode != 0:
        return None
    r = subprocess.run([str(exe)], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        return None
    return r.stdout


def test_fuzix_valid_fixtures_compile_to_80a8(tmp_path: Path) -> None:
    """Every SD-DOS valid fixture in tests/fortran/valid/*.for compiles cleanly for FUZIX."""
    fort = _ensure_fort_host()
    valid_files = sorted((FIXTURES_DIR / "valid").glob("*.for"))
    assert valid_files, "No valid fixtures found under tests/fortran/valid"

    for src in valid_files:
        out = tmp_path / f"{src.stem}.bin"
        res = subprocess.run(
            [str(fort), "--target=fuzix", str(src), "-o", str(out)],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"{src.name} failed:\n{res.stdout}\n{res.stderr}"
        blob = out.read_bytes()
        assert len(blob) > 16, f"{src.name} output too small"
        assert blob[:2] == b"\xa8\x80", f"{src.name} bad 0x80A8 magic: {blob[:2]!r}"
        # FUZIX 0x80A8 header: magic(2), cpu(1), feat(1), base(1), hints(1), text(2), data(2), bss(2), entry(1)...
        base_page = blob[4]
        text_size = struct.unpack_from("<H", blob, 6)[0]
        assert base_page == 0x10, f"{src.name} unexpected base page {base_page:#x}"
        assert text_size > 0, f"{src.name} empty text size"


def test_fuzix_invalid_and_unsupported_diagnostics(tmp_path: Path) -> None:
    """Invalid syntax/semantic and unsupported SD-DOS fixtures fail identically on FUZIX."""
    fort = _ensure_fort_host()
    groups = [
        ("invalid_syntax", "[SYNTAX]"),
        ("invalid_sema", "[SEMANTIC]"),
        ("unsupported", "[UNSUPPORTED]"),
    ]
    checked = 0
    for subdir, expected_tag in groups:
        for src in sorted((FIXTURES_DIR / subdir).glob("*.for")):
            out_pgz = tmp_path / f"{src.stem}.pgz"
            out_fuz = tmp_path / f"{src.stem}.bin"
            r_pgz = subprocess.run(
                [str(fort), str(src), str(out_pgz)],
                capture_output=True,
                text=True,
            )
            r_fuz = subprocess.run(
                [str(fort), "--target=fuzix", str(src), "-o", str(out_fuz)],
                capture_output=True,
                text=True,
            )
            assert r_fuz.returncode != 0, f"{src.name} unexpectedly succeeded for FUZIX"
            assert r_fuz.returncode == r_pgz.returncode, f"{src.name} rc mismatch"
            assert expected_tag in r_fuz.stdout or expected_tag in r_fuz.stderr, (
                f"{src.name} missing {expected_tag}: {r_fuz.stdout!r} {r_fuz.stderr!r}"
            )
            assert not out_fuz.exists(), f"{src.name} left partial output behind"
            checked += 1
    assert checked >= 20


def test_fuzix_math_rom_jsl_emitted(tmp_path: Path) -> None:
    """FUZIX-compiled Fortran REAL math calls Bank $25 Math ROM via JSL ($22 xx xx $25)."""
    fort = _ensure_fort_host()
    src = tmp_path / "mrom_chk.for"
    out = tmp_path / "mrom_chk.bin"
    src.write_text(
        "      PROGRAM MROMCK\n"
        "      REAL A, B, C\n"
        "      A = SQRT(2.0)\n"
        "      B = SIN(0.5) + COS(0.5)\n"
        "      C = EXP(1.0) + ALOG(2.0) + ATAN2(1.0, 1.0)\n"
        "      PRINT *, A, B, C\n"
        "      END\n",
        encoding="ascii",
    )
    res = subprocess.run(
        [str(fort), "--target=fuzix", str(src), "-o", str(out)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"compile failed:\n{res.stdout}\n{res.stderr}"
    blob = out.read_bytes()
    # Verify JSL $250030 (FSQRT), $250038 (FSIN), $25003C (FCOS), $250044 (FEXP), $250048 (FLOG), $250054 (FATAN2)
    for vec_lo in (0x30, 0x38, 0x3C, 0x44, 0x48, 0x54):
        sig = bytes([0x22, vec_lo, 0x00, 0x25])
        assert sig in blob, f"Expected JSL $2500{vec_lo:02X} not found in FUZIX binary"
    # Binary should stay compact (no ~6 KiB embedded software transcendental library)
    assert len(blob) < 6144, f"Unexpectedly large binary ({len(blob)} B); Math ROM not used?"


def _run_fuzix_commands(
    sd_img: Path,
    commands: list[str],
    enable_teensy_fpu: bool = True,
    max_steps: int = 180_000_000,
) -> list[str]:
    """Boot FUZIX once and execute each shell command separated by unique sentinel markers."""
    from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
    from aim65_neo_sim.hal.neo import setup_neo
    from aim65_neo_sim.hal.neo.teensy_fpu import FPU_BASE, TeensyFPUDevice
    from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter
    from aim65_neo_sim.memory import MemoryBus
    from tests.test_fuzix_flash_boot import ROM_DIR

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
    if enable_teensy_fpu:
        bus.register_device(TeensyFPUDevice(base=FPU_BASE, name="TEENSY_FPU"))
    via = devs["via"]
    kbd = devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    outputs: list[str] = []
    logged_in = False
    cmd_idx = -1
    mark = 0

    for step in range(max_steps):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue
        txt = console.full_text()
        tail = txt[mark:]
        if not logged_in:
            if "login: " in tail:
                mark = len(txt)
                console.send_keys("root\r")
                logged_in = True
            continue

        if cmd_idx == -1:
            if tail.endswith("$ ") or tail.endswith("# "):
                cmd_idx = 0
                mark = len(txt)
                console.send_keys(f"{commands[cmd_idx]}\r")
            continue

        if ("\n" in tail or "\r" in tail) and (
            tail.endswith("\n$ ") or tail.endswith("\r$ ")
            or tail.endswith("\n# ") or tail.endswith("\r# ")
        ):
            outputs.append(tail[:-2])
            cmd_idx += 1
            if cmd_idx >= len(commands):
                return outputs
            mark = len(txt)
            console.send_keys(f"{commands[cmd_idx]}\r")

    raise AssertionError(
        f"Timed out at cmd_idx={cmd_idx}/{len(commands)} "
        f"(cmd={commands[cmd_idx] if 0 <= cmd_idx < len(commands) else None!r}):\n"
        f"{console.full_text()[-1200:]!r}"
    )


def _strip_cmd_echo(raw_out: str, cmd_prefix: str) -> str:
    """Drop the echoed command line and normalize CR/LF."""
    lines = raw_out.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    if lines and cmd_prefix in lines[0]:
        lines = lines[1:]
    return "\n".join(lines).strip()


@pytest.mark.slow
def test_fuzix_reused_sddos_suite_sw_and_hw_fpu(tmp_path: Path) -> None:
    """Run reused SD-DOS Fortran fixtures + transcendentals (SW & Teensy HW FPU) + native /bin/fort."""
    from tests.test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR

    if not FUZIX_SD_IMAGE.is_file() or not (ROM_DIR / "Fuzix_ROM.raw").is_file():
        pytest.skip("ROMs or build/fuzix_sd.img not built")
    if not FORT_BIN.is_file():
        pytest.skip("fuzix/userland/bin/fort.bin not built")

    fort = _ensure_fort_host()

    # 1. Cross-compile 5 executable SD-DOS fixtures from tests/fortran/valid/
    reused_stems = ["sieve", "sub_func", "logic_if", "format_io", "implicit_main"]
    fpu_bin = REPO_ROOT / "fuzix" / "userland" / "bin" / "fpu.bin"
    extra_bins: dict[str, bytes] = {
        "fort": FORT_BIN.read_bytes(),
        "fpu": fpu_bin.read_bytes(),
    }
    gf_outputs: dict[str, str | None] = {}

    for stem in reused_stems:
        src = FIXTURES_DIR / "valid" / f"{stem}.for"
        out = tmp_path / f"{stem}.bin"
        subprocess.run(
            [str(fort), "--target=fuzix", str(src), "-o", str(out)],
            check=True,
            capture_output=True,
            text=True,
        )
        extra_bins[stem] = out.read_bytes()
        gf_outputs[stem] = _run_gfortran(tmp_path, stem, src)

    # 2. Build scientific/transcendentals + COMMON/DATA + FORMAT + internal I/O test
    math_src = tmp_path / "mathfpu.for"
    math_bin = tmp_path / "mathfpu.bin"
    math_src.write_text(
        "      PROGRAM MATHFP\n"
        "      COMMON /BLK/ BASE\n"
        "      REAL BASE, A, B, C, D, E, F, G, H\n"
        "      INTEGER*4 BIG\n"
        "      CHARACTER*16 BUF\n"
        "      DATA BASE /2.0/\n"
        "      BIG = 100000\n"
        "      BIG = BIG * 3 + 456\n"
        "      A = SQRT(BASE * 8.0)\n"
        "      B = SIN(0.5)**2 + COS(0.5)**2\n"
        "      C = EXP(1.0)\n"
        "      D = ALOG(C)\n"
        "      E = ALOG10(1000.0)\n"
        "      F = ATAN2(1.0, 1.0) * 4.0\n"
        "      G = TAN(0.0) + ATAN(0.0)\n"
        "      H = A + D + E\n"
        "      WRITE(BUF, 100) BIG\n"
        "  100 FORMAT('BIG=', I6)\n"
        "      PRINT *, BUF\n"
        "      PRINT *, 'VALS', A, B, C, D, E, F, G, H\n"
        "      END\n",
        encoding="ascii",
    )
    subprocess.run(
        [str(fort), "--target=fuzix", str(math_src), "-o", str(math_bin)],
        check=True,
        capture_output=True,
        text=True,
    )
    extra_bins["mathfpu"] = math_bin.read_bytes()

    # 3. Package SD image with all binaries + sieve.for for native on-target /bin/fort parity
    tools_dir = str(REPO_ROOT / "fuzix" / "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    from mk_sdcard import build_sd_image

    sieve_bytes = (FIXTURES_DIR / "valid" / "sieve.for").read_bytes()
    sd_copy = tmp_path / "fuzix_fort_p4.img"
    build_sd_image(
        sd_copy,
        fs_blocks=4096,
        extra_bins=extra_bins,
        extra_files={"sieve.for": sieve_bytes},
        include_man=False,
    )

    cmds = [
        "/bin/sieve",
        "/bin/sub_func",
        "/bin/logic_if",
        "/bin/format_io",
        "/bin/implicit_main",
        "/bin/fpu off",
        "/bin/mathfpu",
        "/bin/fpu on",
        "/bin/fpu status",
        "/bin/mathfpu",
        "/bin/fort /sieve.for -o /tmp/sieve_nat",
        "/tmp/sieve_nat",
    ]
    res = _run_fuzix_commands(sd_copy, cmds, enable_teensy_fpu=True)

    # 4. Verify each reused SD-DOS fixture against gfortran (whitespace-normalized)
    for idx, stem in enumerate(reused_stems):
        got = _strip_cmd_echo(res[idx], f"/bin/{stem}")
        assert got, f"/bin/{stem} produced empty output"
        ref = gf_outputs[stem]
        if ref is not None:
            got_compact = "".join(got.split())
            ref_compact = "".join(ref.split())
            assert got_compact == ref_compact, (
                f"Parity mismatch for {stem}.for:\n"
                f"  FUZIX:    {got!r}\n"
                f"  gfortran: {ref!r}"
            )

    # 5. Verify native on-target /bin/fort compiles real 1.7KB SD-DOS sieve.for identically
    nat_compile_out = _strip_cmd_echo(res[10], "/bin/fort")
    assert "WROTE /tmp/sieve_nat" in nat_compile_out, repr(nat_compile_out)
    sieve_host_out = _strip_cmd_echo(res[0], "/bin/sieve")
    sieve_nat_out = _strip_cmd_echo(res[11], "/tmp/sieve_nat")
    assert sieve_nat_out == sieve_host_out, (
        f"Native vs host sieve mismatch:\n  native={sieve_nat_out!r}\n  host={sieve_host_out!r}"
    )

    # 6. Verify SW Math ROM and Teensy 4.1 HW FPU both produce accurate results and match
    fpu_status = _strip_cmd_echo(res[8], "/bin/fpu status")
    assert "HW (Teensy 4.1 FPU)" in fpu_status, repr(fpu_status)

    expected_floats = [4.0, 1.0, math.e, 1.0, 3.0, math.pi, 0.0, 8.0]
    for label, res_idx in (("SW", 6), ("HW", 9)):
        out = _strip_cmd_echo(res[res_idx], "/bin/mathfpu")
        assert "BIG=300456" in out, f"{label} mode missing BIG=300456: {out!r}"
        m = re.search(r"VALS\s*(.+)", out)
        assert m, f"{label} mode missing VALS line: {out!r}"
        vals = [float(x) for x in re.findall(r"[-+]?\d+\.\d+(?:[Ee][-+]?\d+)?", m.group(1))]
        assert len(vals) == len(expected_floats), f"{label} mode parsed {vals!r} from {out!r}"
        for idx, (got_v, exp_v) in enumerate(zip(vals, expected_floats)):
            assert math.isclose(got_v, exp_v, rel_tol=1e-3, abs_tol=1e-3), (
                f"{label} mode val[{idx}] mismatch: got {got_v}, expected {exp_v} (raw={out!r})"
            )
