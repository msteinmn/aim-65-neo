#!/usr/bin/env python3
"""Build the AIM-65 NEO OS SD card image (build/os_sd.img) with /BIN/*.PGZ and /MONITOR.S."""

from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests"))

from aim65_neo_sim.testing.harness import AIM65TestHarness
from conftest import DEFAULT_SD_IMG

ROM_DIR = REPO_ROOT / "build" / "rom"
CMD_DIR = REPO_ROOT / "build" / "cmd"
OUT_IMG = REPO_ROOT / "build" / "os_sd.img"
FORT_EXAMPLES_DIR = REPO_ROOT / "examples" / "fortran"
PYTHON_EXAMPLES_DIR = REPO_ROOT / "examples" / "python"
GOZC_BIN = REPO_ROOT / "go_neo" / "build" / "phase2" / "gozc"
GO_EXAMPLES = [
    ("FIB.GOZ",      REPO_ROOT / "go_neo/tests/phase1/01_fib.go"),
    ("RECFIB.GOZ",   REPO_ROOT / "go_neo/tests/phase1/02_rec_fib.go"),
    ("FLOAT32.GOZ",  REPO_ROOT / "go_neo/tests/phase1/04_float32.go"),
    ("SORT.GOZ",     REPO_ROOT / "go_neo/tests/phase4/02_sort.go"),
    ("STRREV.GOZ",   REPO_ROOT / "go_neo/tests/phase4/03_strrev.go"),
    ("STRUCT.GOZ",   REPO_ROOT / "go_neo/tests/phase4/04_struct.go"),
    ("GCSTRESS.GOZ", REPO_ROOT / "go_neo/tests/phase4/07_gc_stress.go"),
    ("CHAN.GOZ",     REPO_ROOT / "go_neo/tests/phase5/05_chan.go"),
    ("FANIN.GOZ",    REPO_ROOT / "go_neo/tests/phase5/08_fanin.go"),
    ("MAPS.GOZ",     REPO_ROOT / "go_neo/tests/phase7/09_maps.go"),
    ("CLOSURES.GOZ", REPO_ROOT / "go_neo/tests/phase7/10_closures.go"),
    ("IFACE.GOZ",    REPO_ROOT / "go_neo/tests/phase7/11_interfaces.go"),
    ("DEFER.GOZ",    REPO_ROOT / "go_neo/tests/phase7/12_defer_panic.go"),
]
MONITOR_SRC = (
    REPO_ROOT
    / "languages"
    / "tools"
    / "AIM-65_Orig_Monitor"
    / "AIM-65 Monitor AIM Assembler Format.s"
)

IMG_SIZE_BYTES = 32 * 1024 * 1024  # 32 MiB FAT16 image


def _fmt24(addr: int) -> str:
    return f"{(addr >> 16) & 0xFF:02X}:{addr & 0xFFFF:04X}"


def _to_83(filename: str) -> bytes:
    """Convert an 8.3 filename (e.g. 'FORT.PGZ') to 11-byte FAT16 directory format."""
    upper = filename.upper()
    if "." in upper:
        stem, ext = upper.split(".", 1)
    else:
        stem, ext = upper, ""
    if not (1 <= len(stem) <= 8) or len(ext) > 3:
        raise ValueError(f"Filename '{filename}' is not valid 8.3")
    return (stem.ljust(8) + ext.ljust(3)).encode("ascii")


def _stage_file(aim65: AIM65TestHarness, dest_path: str, payload: bytes) -> None:
    """Write payload into Bank 05 SRAM and save to FAT16 via Monitor D."""
    assert 1 <= len(payload) <= 0xFFFF, f"{dest_path}: {len(payload)} bytes exceeds 64KB DUMP limit"
    base_addr = 0x050000
    end_addr = base_addr + len(payload) - 1
    aim65.write_mem(base_addr, payload)

    aim65.send("D")
    aim65.expect("FROM=", max_steps=1_000_000)
    aim65.send(_fmt24(base_addr) + "\r")
    aim65.expect("TO=", max_steps=1_000_000)
    aim65.send(_fmt24(end_addr) + "\r")
    aim65.expect("F=", max_steps=1_000_000)
    aim65.send(dest_path + "\r")
    aim65.expect("DONE", max_steps=30_000_000)
    aim65.expect("<", max_steps=1_000_000)


def _alloc_clusters(fat: bytearray, count: int) -> list:
    max_entries = len(fat) // 2
    clusters = []
    for c in range(2, max_entries):
        if struct.unpack_from("<H", fat, c * 2)[0] == 0:
            clusters.append(c)
            if len(clusters) == count:
                break
    if len(clusters) < count:
        raise RuntimeError("FAT16 volume full")
    for i, c in enumerate(clusters):
        nxt = clusters[i + 1] if i + 1 < count else 0xFFFF
        struct.pack_into("<H", fat, c * 2, nxt)
    return clusters


def _write_fat16_file(
    img_path: Path,
    name83: bytes,
    payload: bytes,
    dir_name83: Optional[bytes] = None,
) -> None:
    """Write a file of arbitrary size into FAT16 root or a root-level subdirectory."""
    assert len(name83) == 11, f"Expected 11-byte 8.3 name, got {name83!r}"
    if dir_name83 is not None:
        assert len(dir_name83) == 11, f"Expected 11-byte 8.3 dir name, got {dir_name83!r}"

    with img_path.open("r+b") as f:
        # Read MBR partition 1 StartLBA
        f.seek(446 + 8)
        part_lba = struct.unpack("<I", f.read(4))[0]

        # Read VBR / BPB
        f.seek(part_lba * 512)
        vbr = f.read(512)
        bps = struct.unpack_from("<H", vbr, 11)[0]
        spc = vbr[13]
        rsvd = struct.unpack_from("<H", vbr, 14)[0]
        num_fats = vbr[16]
        root_ents = struct.unpack_from("<H", vbr, 17)[0]
        fat_sz = struct.unpack_from("<H", vbr, 22)[0]
        assert bps == 512, f"Unexpected BytesPerSec: {bps}"

        fat1_off = (part_lba + rsvd) * 512
        root_off = (part_lba + rsvd + num_fats * fat_sz) * 512
        root_secs = (root_ents * 32 + 511) // 512
        data_off = root_off + root_secs * 512
        clus_bytes = spc * 512

        # Read FAT1 and allocate clusters for file payload
        f.seek(fat1_off)
        fat = bytearray(f.read(fat_sz * 512))
        needed = max(1, (len(payload) + clus_bytes - 1) // clus_bytes)
        clusters = _alloc_clusters(fat, needed)

        # Write file data across allocated clusters
        for i, c in enumerate(clusters):
            chunk = payload[i * clus_bytes : (i + 1) * clus_bytes]
            f.seek(data_off + (c - 2) * clus_bytes)
            f.write(chunk)
            if len(chunk) < clus_bytes:
                f.write(b"\x00" * (clus_bytes - len(chunk)))

        # Construct 32-byte FAT16 directory entry
        entry = bytearray(32)
        entry[0:11] = name83
        entry[11] = 0x20  # Archive / regular file
        struct.pack_into("<H", entry, 26, clusters[0])
        struct.pack_into("<I", entry, 28, len(payload))

        f.seek(root_off)
        root_dir = bytearray(f.read(root_ents * 32))

        if dir_name83 is None:
            # Place entry in root directory
            slot_off = None
            for off in range(0, len(root_dir), 32):
                if root_dir[off] in (0x00, 0xE5):
                    slot_off = off
                    break
            if slot_off is None:
                raise RuntimeError("FAT16 root directory full")
            root_dir[slot_off : slot_off + 32] = entry
            f.seek(root_off)
            f.write(root_dir)
        else:
            # Locate subdirectory starting cluster in root directory
            dir_clus = None
            for off in range(0, len(root_dir), 32):
                if root_dir[off : off + 11] == dir_name83 and (root_dir[off + 11] & 0x10):
                    dir_clus = struct.unpack_from("<H", root_dir, off + 26)[0]
                    break
            if dir_clus is None or dir_clus < 2:
                raise RuntimeError(f"FAT16 directory {dir_name83!r} not found")

            # Walk directory cluster chain to find a free 32-byte slot
            placed = False
            last_clus = dir_clus
            clus = dir_clus
            while 2 <= clus < 0xFFF8:
                last_clus = clus
                clus_off = data_off + (clus - 2) * clus_bytes
                f.seek(clus_off)
                dir_buf = bytearray(f.read(clus_bytes))
                for off in range(0, len(dir_buf), 32):
                    if dir_buf[off] in (0x00, 0xE5):
                        dir_buf[off : off + 32] = entry
                        f.seek(clus_off)
                        f.write(dir_buf)
                        placed = True
                        break
                if placed:
                    break
                clus = struct.unpack_from("<H", fat, clus * 2)[0]

            if not placed:
                # Grow subdirectory by one cluster
                new_clus = _alloc_clusters(fat, 1)[0]
                struct.pack_into("<H", fat, last_clus * 2, new_clus)
                dir_buf = bytearray(clus_bytes)
                dir_buf[0:32] = entry
                f.seek(data_off + (new_clus - 2) * clus_bytes)
                f.write(dir_buf)

        # Write updated FAT to all FAT copies
        for fi in range(num_fats):
            f.seek(fat1_off + fi * fat_sz * 512)
            f.write(fat)


def main() -> None:
    pgz_files = sorted(CMD_DIR.glob("*.PGZ"))
    if not pgz_files:
        raise SystemExit(f"[ERROR] No .PGZ binaries found in {CMD_DIR}")
    if not MONITOR_SRC.is_file():
        raise SystemExit(f"[ERROR] Missing monitor source: {MONITOR_SRC}")

    OUT_IMG.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(str(DEFAULT_SD_IMG), str(OUT_IMG))

    large_bin_files = []

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(OUT_IMG)) as aim65:
        aim65.boot()

        # Wipe to a clean FAT16 volume via SD-DOS INIT
        aim65.send(">")
        aim65.expect("SD>")
        aim65.send("INIT\r")
        aim65.expect("ERASE ALL?", max_steps=5_000_000)
        aim65.send("Y")
        aim65.expect("READY", max_steps=150_000_000)
        aim65.expect("SD>", max_steps=5_000_000)

        # Create /FORT for Fortran samples and /BIN for utilities
        aim65.send("MKDIR FORTRAN\r")
        aim65.expect("SD>", max_steps=20_000_000)
        aim65.send("MKDIR EXAMPLES\r")
        aim65.expect("SD>", max_steps=20_000_000)
        aim65.send("MKDIR GO\r")
        aim65.expect("SD>", max_steps=20_000_000)
        aim65.send("MKDIR PYLABS\r")
        aim65.expect("SD>", max_steps=20_000_000)
        aim65.send("MKDIR BIN\r")
        aim65.expect("SD>", max_steps=20_000_000)
        aim65.send("CD BIN\r")
        aim65.expect("SD>", max_steps=10_000_000)

        # Return to Monitor to stage <=64KB files via DUMP
        aim65.send("\x1b")
        aim65.expect("<", max_steps=2_000_000)

        for pgz in pgz_files:
            payload = pgz.read_bytes()
            if len(payload) <= 0xFFFF:
                print(f"[OS-SD] Staging /BIN/{pgz.name} ({len(payload)} bytes)")
                _stage_file(aim65, pgz.name, payload)
            else:
                large_bin_files.append((pgz.name, payload))

    # Stage >64KB /BIN/*.PGZ binaries directly into FAT16 /BIN cluster chain
    for name, payload in large_bin_files:
        print(f"[OS-SD] Staging /BIN/{name} ({len(payload)} bytes, direct FAT16)")
        _write_fat16_file(OUT_IMG, _to_83(name), payload, dir_name83=b"BIN        ")

    if FORT_EXAMPLES_DIR.is_dir():
        for sample in sorted(FORT_EXAMPLES_DIR.glob("*.FOR")):
            payload = sample.read_bytes()
            print(f"[OS-SD] Staging /FORTRAN/{sample.name} ({len(payload)} bytes)")
            _write_fat16_file(OUT_IMG, _to_83(sample.name), payload, dir_name83=b"FORTRAN    ")

    doc_examples_dir = FORT_EXAMPLES_DIR / "docs"
    if doc_examples_dir.is_dir():
        for sample in sorted(doc_examples_dir.glob("*.FOR")):
            payload = sample.read_bytes()
            print(f"[OS-SD] Staging /EXAMPLES/{sample.name} ({len(payload)} bytes)")
            _write_fat16_file(OUT_IMG, _to_83(sample.name), payload, dir_name83=b"EXAMPLES   ")

    if GOZC_BIN.is_file():
        with tempfile.TemporaryDirectory() as tmpdir:
            for name83_str, src_path in GO_EXAMPLES:
                if not src_path.is_file():
                    continue
                out_goz = Path(tmpdir) / name83_str
                subprocess.run(
                    [str(GOZC_BIN), "-o", str(out_goz), str(src_path)],
                    check=True,
                )
                payload = out_goz.read_bytes()
                print(f"[OS-SD] Staging /GO/{name83_str} ({len(payload)} bytes)")
                _write_fat16_file(OUT_IMG, _to_83(name83_str), payload, dir_name83=b"GO         ")

    if PYTHON_EXAMPLES_DIR.is_dir():
        for sample in sorted(PYTHON_EXAMPLES_DIR.glob("*.PY")):
            payload = sample.read_bytes()
            print(f"[OS-SD] Staging /PYLABS/{sample.name} ({len(payload)} bytes)")
            _write_fat16_file(OUT_IMG, _to_83(sample.name), payload, dir_name83=b"PYLABS     ")

    mon_bytes = MONITOR_SRC.read_bytes()
    print(f"[OS-SD] Staging /MONITOR.S ({len(mon_bytes)} bytes)")
    _write_fat16_file(OUT_IMG, b"MONITOR S  ", mon_bytes)

    print(f"[OK] Built OS SD card image: {OUT_IMG}")


if __name__ == "__main__":
    main()
