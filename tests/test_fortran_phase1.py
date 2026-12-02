"""Phase 1 compliance tests for FOR-NEO (host validator + native 65C816 FORT.PGZ)."""

from pathlib import Path
import shutil
import subprocess
import sys
from typing import List

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

REPO_ROOT = Path(__file__).resolve().parent.parent
FORT_HOST = REPO_ROOT / "build" / "fort_host"
FORT_PGZ = REPO_ROOT / "build" / "cmd" / "FORT.PGZ"
FIXTURES_DIR = Path(__file__).resolve().parent / "fortran"

FIXED_FORM_VALID = ("sieve.for", "logic_if.for", "const_fold.for", "implicit_main.for")


def _for_files(subdir: str) -> List[Path]:
    return sorted(
        p for p in (FIXTURES_DIR / subdir).iterdir()
        if p.is_file() and p.suffix.lower() in (".for", ".f")
    )


def _ensure_fort_host() -> Path:
    if not FORT_HOST.is_file():
        subprocess.run(["make", "-C", str(REPO_ROOT / "src" / "cmd" / "fort"), "host"], check=True)
    return FORT_HOST


@pytest.mark.parametrize("src_path", _for_files("valid"), ids=lambda p: p.name)
def test_fortran_valid_fixtures(src_path: Path) -> None:
    """Valid FOR-NEO v1 fixtures must pass syntax and semantic validation."""
    fort = _ensure_fort_host()
    res = subprocess.run([str(fort), "--check", str(src_path)], capture_output=True, text=True)
    assert res.returncode == 0, f"{src_path.name} failed unexpectedly:\n{res.stdout}\n{res.stderr}"
    assert "OK:" in res.stdout


@pytest.mark.parametrize("fname", FIXED_FORM_VALID)
def test_valid_fixtures_accepted_by_gfortran_oracle(fname: str) -> None:
    """Cross-verify that fixed-form FOR-NEO v1 fixtures are legal Fortran in gfortran."""
    gfortran = shutil.which("gfortran")
    if not gfortran:
        pytest.skip("gfortran not installed on host")

    src_path = FIXTURES_DIR / "valid" / fname
    res = subprocess.run(
        [gfortran, "-fsyntax-only", "-ffixed-form", "-std=legacy", str(src_path)],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"gfortran rejected {fname}:\n{res.stderr}"


@pytest.mark.parametrize("src_path", _for_files("unsupported"), ids=lambda p: p.name)
def test_fortran_unsupported_fixtures(src_path: Path) -> None:
    """Valid F77/F90 constructs outside v1 scope must fail cleanly with [UNSUPPORTED]."""
    fort = _ensure_fort_host()
    res = subprocess.run([str(fort), "--check", str(src_path)], capture_output=True, text=True)
    assert res.returncode == 1, f"{src_path.name} should be rejected as UNSUPPORTED, got rc={res.returncode}"
    assert "[UNSUPPORTED]" in res.stdout, f"Expected [UNSUPPORTED] diagnostic, got: {res.stdout}"


@pytest.mark.parametrize("src_path", _for_files("invalid_syntax"), ids=lambda p: p.name)
def test_fortran_invalid_syntax_fixtures(src_path: Path) -> None:
    """Malformed syntax fixtures must fail with [SYNTAX] (not masked by another error)."""
    fort = _ensure_fort_host()
    res = subprocess.run([str(fort), "--check", str(src_path)], capture_output=True, text=True)
    assert res.returncode == 1, f"{src_path.name} should fail syntax check, got rc={res.returncode}"
    assert "[SYNTAX]" in res.stdout, f"Expected [SYNTAX] diagnostic, got: {res.stdout}"


@pytest.mark.parametrize("src_path", _for_files("invalid_sema"), ids=lambda p: p.name)
def test_fortran_invalid_sema_fixtures(src_path: Path) -> None:
    """Semantic violation fixtures must reach semantic checks and fail with [SEMANTIC]."""
    fort = _ensure_fort_host()
    res = subprocess.run([str(fort), "--check", str(src_path)], capture_output=True, text=True)
    assert res.returncode == 1, f"{src_path.name} should fail semantic check, got rc={res.returncode}"
    assert "[SEMANTIC]" in res.stdout, f"Expected [SEMANTIC] diagnostic, got: {res.stdout}"


def test_fort_host_cli_options_and_pgz_derivation(tmp_path: Path) -> None:
    """Verify --help, unknown flag handling, and .FOR -> .PGZ output path derivation."""
    fort = _ensure_fort_host()

    help_res = subprocess.run([str(fort), "--help"], capture_output=True, text=True)
    assert help_res.returncode == 0
    assert "USAGE: FORT" in help_res.stdout

    bad_opt = subprocess.run([str(fort), "--bogus"], capture_output=True, text=True)
    assert bad_opt.returncode == 2

    sieve_copy = tmp_path / "sieve.for"
    shutil.copy2(str(FIXTURES_DIR / "valid" / "sieve.for"), str(sieve_copy))
    run_res = subprocess.run([str(fort), str(sieve_copy)], capture_output=True, text=True)
    assert run_res.returncode == 0, f"Compile failed: {run_res.stdout}"
    out_pgz = tmp_path / "sieve.PGZ"
    assert out_pgz.is_file()
    assert f"WROTE {out_pgz}" in run_res.stdout


def test_fort_pgz_native_execution_on_aim65_neo(tmp_path: Path) -> None:
    """Run native 65C816 FORT.PGZ under SD-DOS on valid, multi-unit, and invalid .FOR files."""
    if not FORT_PGZ.is_file():
        pytest.skip("build/cmd/FORT.PGZ not built")

    sd_img = prepare_clean_sd(tmp_path, "fort_phase1.img")
    write_fat16_root_file(sd_img, b"FORT    PGZ", FORT_PGZ.read_bytes())
    write_fat16_root_file(sd_img, b"SIEVE   FOR", (FIXTURES_DIR / "valid" / "sieve.for").read_bytes())
    write_fat16_root_file(sd_img, b"SUBFNC  FOR", (FIXTURES_DIR / "valid" / "sub_func.for").read_bytes())
    write_fat16_root_file(sd_img, b"BADLBL  FOR", (FIXTURES_DIR / "invalid_sema" / "undef_label.for").read_bytes())

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=5_000_000)

        # 1. Classic fixed-form single-unit check
        aim65.send("RUN FORT -c SIEVE.FOR\r")
        aim65.expect("OK: SIEVE.FOR (1 unit, 1 global)", max_steps=60_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 2. Hybrid free-form multi-unit arena reset check (PROGRAM + SUBROUTINE + FUNCTION)
        aim65.send("RUN FORT -c SUBFNC.FOR\r")
        aim65.expect("OK: SUBFNC.FOR (3 units, 3 globals)", max_steps=70_000_000)
        aim65.expect("SD>", max_steps=10_000_000)

        # 3. Diagnostic formatting & clean exit restore on semantic error
        aim65.send("RUN FORT -c BADLBL.FOR\r")
        aim65.expect("[SEMANTIC] Undefined statement label 999", max_steps=60_000_000)
        aim65.expect("SD>", max_steps=10_000_000)
