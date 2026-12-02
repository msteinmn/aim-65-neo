"""Regression tests for SD-DOS directory listing (FAT_VIEW_DIR) beyond entry #7."""

from pathlib import Path
import pytest

from conftest import AIM65TestHarness, DEFAULT_ROM_DIR
from fortran_sd_helpers import prepare_clean_sd, write_fat16_root_file

REPO_ROOT = Path(__file__).resolve().parents[1]
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"


def test_ls_preserves_filenames_past_256_byte_sector_boundary(tmp_path: Path) -> None:
    """Entries #8..#13 (offsets $100..$1A0) must not wrap XH=0 into entries #0..#5."""
    sd_img = prepare_clean_sd(tmp_path, "dir_list.img")
    names = [
        ("ALPHA01", "TXT"),
        ("BRAVO02", "TXT"),
        ("CHARL03", "TXT"),
        ("DELTA04", "TXT"),
        ("ECHO005", "TXT"),
        ("FOXTR06", "TXT"),
        ("GOLF007", "TXT"),
        ("HOTEL08", "TXT"),
        ("INDIA09", "DAT"),  # entry 8  ($100)
        ("JULIE10", "DAT"),  # entry 9  ($120)
        ("KILO011", "DAT"),  # entry 10 ($140)
        ("LIMA012", "DAT"),  # entry 11 ($160)
        ("MIKE013", "BIN"),  # entry 12 ($180)
        ("NOVEM14", "BIN"),  # entry 13 ($1A0)
    ]
    for stem, ext in names:
        name83 = (stem.ljust(8) + ext.ljust(3)).encode("ascii")
        write_fat16_root_file(sd_img, name83, b"test\n")

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(sd_img)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("LS\r")
        out = aim65.expect("SD>", max_steps=10_000_000)

    for stem, ext in names:
        expected = f"{stem.ljust(8)} {ext}"
        assert expected in out, f"Missing or corrupted entry {expected!r} in LS output:\n{out}"


def test_os_sd_ls_bin_lists_all_commands_cleanly() -> None:
    """Verify LS BIN/ on build/os_sd.img lists all 12 PGZ commands without truncation."""
    if not OS_SD_IMG.is_file():
        pytest.skip("build/os_sd.img not built (run 'make os-sd')")

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(OS_SD_IMG)) as aim65:
        aim65.boot()
        aim65.send(">")
        aim65.expect("SD>", max_steps=3_000_000)
        aim65.send("LS BIN/\r")
        out = aim65.expect("SD>", max_steps=10_000_000)

    expected_cmds = [
        "CUT      PGZ",
        "DIFF     PGZ",
        "FIND     PGZ",
        "FLASHRAW PGZ",
        "GREP     PGZ",
        "HEAD     PGZ",
        "MORE     PGZ",
        "PATCH    PGZ",
        "SED      PGZ",
        "TAIL     PGZ",
        "WC       PGZ",
        "FORT     PGZ",
    ]
    for cmd in expected_cmds:
        assert cmd in out, f"Missing {cmd!r} in LS BIN/ output:\n{out}"
