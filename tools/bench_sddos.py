#!/usr/bin/env python3
"""
Phase 5 Instruction-Count & SPI Sector Traffic Profiler for AIM-65 NEO SD-DOS.
Measures CPU instruction counts and LBA-classified SPI CMD17/CMD24 traffic across:
  1. Monitor DUMP (16 KB RAM -> FAT16)
  2. Monitor LOAD (16 KB FAT16 -> RAM)
  3. .PGZ execution: WC on 6 KB file
  4. DIFF on two 6 KB files (concurrent SD_IN_BUF + SD_IN2_BUF)
  5. PATCH on 6 KB file (concurrent read + write + cluster alloc)
  6. SED -i on 6 KB file (concurrent read + write + cluster alloc)
"""
from __future__ import annotations

import shutil
import struct
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for main_py in REPO_ROOT.joinpath("aim65_neo_sim").rglob("__main__.py"):
    pkg_parent = main_py.parent.parent
    if (pkg_parent / "aim65_neo_sim" / "testing").is_dir():
        sys.path.insert(0, str(pkg_parent))
        break

from aim65_neo_sim.testing import AIM65TestHarness

ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"


def parse_fat16_layout(img_path: Path) -> dict[str, int]:
    """Read MBR + FAT16 BPB from the SD image to map LBAs to FAT / RootDir / Data."""
    with img_path.open("rb") as f:
        mbr = f.read(512)
        part_lba = struct.unpack_from("<I", mbr, 446 + 8)[0]
        f.seek(part_lba * 512)
        vbr = f.read(512)
    rsvd = struct.unpack_from("<H", vbr, 14)[0]
    num_fats = vbr[16]
    root_entries = struct.unpack_from("<H", vbr, 17)[0]
    sec_per_fat = struct.unpack_from("<H", vbr, 22)[0]
    fat_start = part_lba + rsvd
    fat_end = fat_start + num_fats * sec_per_fat
    root_sectors = (root_entries * 32 + 511) // 512
    root_start = fat_end
    data_start = root_start + root_sectors
    return {
        "part_lba": part_lba,
        "fat_start": fat_start,
        "fat_end": fat_end,
        "root_start": root_start,
        "data_start": data_start,
    }


def decode_spi_io(tx_log: list[dict], layout: dict[str, int]) -> dict[str, int]:
    """Parse SPI TX stream into exact CMD17/CMD24 LBAs classified as FAT / Dir / Data."""
    state = "IDLE"
    cmd_buf: list[int] = []
    skip_bytes = 0
    reads: list[int] = []
    writes: list[int] = []

    for entry in tx_log:
        b = entry["tx"]
        if not entry.get("cs"):
            state = "IDLE"
            cmd_buf.clear()
            skip_bytes = 0
            continue

        if state == "SKIP_DATA":
            skip_bytes -= 1
            if skip_bytes <= 0:
                state = "IDLE"
            continue

        if state == "WAIT_WR_TOKEN":
            if b == 0xFE:
                state = "SKIP_DATA"
                skip_bytes = 514  # 512 data bytes + 2 CRC bytes
            continue

        if state == "CMD":
            cmd_buf.append(b)
            if len(cmd_buf) == 6:
                cmd = cmd_buf[0] & 0x3F
                lba = (
                    (cmd_buf[1] << 24)
                    | (cmd_buf[2] << 16)
                    | (cmd_buf[3] << 8)
                    | cmd_buf[4]
                )
                cmd_buf.clear()
                if cmd == 17:
                    reads.append(lba)
                    state = "IDLE"
                elif cmd == 24:
                    writes.append(lba)
                    state = "WAIT_WR_TOKEN"
                else:
                    state = "IDLE"
            continue

        # IDLE
        if b == 0xFF:
            continue
        if (b & 0xC0) == 0x40:
            cmd_buf = [b]
            state = "CMD"

    def classify(lbas: list[int]) -> tuple[int, int, int, int]:
        fat = root = data = other = 0
        for lba in lbas:
            if layout["fat_start"] <= lba < layout["fat_end"]:
                fat += 1
            elif layout["root_start"] <= lba < layout["data_start"]:
                root += 1
            elif lba >= layout["data_start"]:
                data += 1
            else:
                other += 1
        return fat, root, data, other

    r_fat, r_root, r_data, r_oth = classify(reads)
    w_fat, w_root, w_data, w_oth = classify(writes)
    return {
        "cmd17": len(reads),
        "cmd24": len(writes),
        "r_fat": r_fat,
        "r_root": r_root,
        "r_data": r_data,
        "r_oth": r_oth,
        "w_fat": w_fat,
        "w_root": w_root,
        "w_data": w_data,
        "w_oth": w_oth,
        "r_fat_uniq": len({x for x in reads if layout["fat_start"] <= x < layout["fat_end"]}),
        "w_fat_uniq": len({x for x in writes if layout["fat_start"] <= x < layout["fat_end"]}),
    }


def stage_file(h: AIM65TestHarness, filename: str, data: bytes) -> None:
    """Write bytes into Bank $05 SRAM and save to FAT16 via Monitor D command."""
    h.write_mem(0x050000, data)
    h.send("D")
    h.expect("FROM=", max_steps=500_000)
    h.send("05:0000\r")
    h.expect("TO=", max_steps=500_000)
    h.send(f"05:{len(data) - 1:04X}\r")
    h.expect("F=", max_steps=500_000)
    h.send(f"{filename}\r")
    h.expect("DONE", max_steps=10_000_000)
    h.expect("<", max_steps=500_000)


def run_profile() -> None:
    if not OS_SD_IMG.exists():
        raise SystemExit("build/os_sd.img missing — run `make os-sd` first")

    layout = parse_fat16_layout(OS_SD_IMG)

    with tempfile.TemporaryDirectory() as td:
        img = Path(td) / "os_sd.img"
        shutil.copy2(OS_SD_IMG, img)

        with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(img)) as h:
            h.boot()

            # 1. Monitor DUMP (16 KB = 32 data sectors)
            payload_16k = bytes(((i * 73) ^ (i >> 4)) & 0xFF for i in range(16384))
            h.sd.tx_log.clear()
            s0 = h.cpu.step_count
            stage_file(h, "BENCH16K.BIN", payload_16k)
            dump_steps = h.cpu.step_count - s0
            dump_spi = decode_spi_io(h.sd.tx_log, layout)

            # 2. Monitor LOAD (16 KB = 32 data sectors)
            h.sd.tx_log.clear()
            s0 = h.cpu.step_count
            h.send("L")
            h.expect("LOAD FILE:", max_steps=500_000)
            h.send("BENCH16K.BIN\r")
            h.expect("FROM=", max_steps=500_000)
            h.send("06:0000\r")
            h.expect("<", max_steps=10_000_000)
            load_steps = h.cpu.step_count - s0
            load_spi = decode_spi_io(h.sd.tx_log, layout)
            assert bytes(h.read_mem(0x060000, len(payload_16k))) == payload_16k, "LOAD verify mismatch!"

            # Stage two 6 KB (12-sector) text files + unified diff
            lines_a = [f"LINE {i:04d}: ALPHA BETA GAMMA DELTA EPSILON ZETA\n" for i in range(135)]
            lines_b = list(lines_a)
            lines_b[40] = "LINE 0040: ALPHA BETA MODIFIED_ONE DELTA EPSILON ZETA\n"
            lines_b[110] = "LINE 0110: ALPHA BETA MODIFIED_TWO DELTA EPSILON ZETA\n"
            text_a = "".join(lines_a).encode("ascii")
            text_b = "".join(lines_b).encode("ascii")
            patch_txt = (
                "--- FILEA.TXT\n"
                "+++ FILEB.TXT\n"
                "@@ -41,1 +41,1 @@\n"
                "-LINE 0040: ALPHA BETA GAMMA DELTA EPSILON ZETA\n"
                "+LINE 0040: ALPHA BETA MODIFIED_ONE DELTA EPSILON ZETA\n"
                "@@ -111,1 +111,1 @@\n"
                "-LINE 0110: ALPHA BETA GAMMA DELTA EPSILON ZETA\n"
                "+LINE 0110: ALPHA BETA MODIFIED_TWO DELTA EPSILON ZETA\n"
            ).encode("ascii")

            stage_file(h, "FILEA.TXT", text_a)
            stage_file(h, "FILEB.TXT", text_b)
            stage_file(h, "FIX.PAT", patch_txt)

            # Enter SD-DOS shell ('>' -> SD>)
            h.send(">")
            h.expect("SD>", max_steps=2_000_000)

            def run_shell(cmd: str, max_steps: int = 40_000_000):
                h.sd.tx_log.clear()
                t0 = h.cpu.step_count
                h.send(cmd + "\r")
                out = h.expect("SD>", max_steps=max_steps)
                steps = h.cpu.step_count - t0
                spi = decode_spi_io(h.sd.tx_log, layout)
                return steps, spi, out

            # 3. .PGZ Load & Execute: WC FILEA.TXT
            wc_steps, wc_spi, wc_out = run_shell("WC FILEA.TXT")

            # 4. DIFF FILEA.TXT FILEB.TXT (2 concurrent input slots)
            diff_steps, diff_spi, diff_out = run_shell("DIFF FILEA.TXT FILEB.TXT")

            # 5. PATCH FILEA.TXT FIX.PAT (concurrent read + write + cluster alloc)
            patch_steps, patch_spi, patch_out = run_shell("PATCH FILEA.TXT FIX.PAT")

            # 6. SED -i 's/MODIFIED/UPDATED/g' FILEA.TXT (concurrent read + write + cluster alloc)
            sed_steps, sed_spi, sed_out = run_shell("SED -i 's/MODIFIED/UPDATED/g' FILEA.TXT")

    rows = [
        ("Monitor DUMP (16 KB)", dump_steps, dump_spi),
        ("Monitor LOAD (16 KB)", load_steps, load_spi),
        ("WC FILEA.TXT (6 KB)", wc_steps, wc_spi),
        ("DIFF FILEA FILEB (2x6 KB)", diff_steps, diff_spi),
        ("PATCH FILEA FIX.PAT (6 KB)", patch_steps, patch_spi),
        ("SED -i FILEA (6 KB)", sed_steps, sed_spi),
    ]

    print("\n=== AIM-65 NEO SD-DOS Phase 5 Benchmark & LBA-Classified SPI Profile ===")
    hdr = (
        f"{'Workload':<26} | {'CPU Insns':>10} | {'CMD17':>5} {'CMD24':>5} | "
        f"{'Data R/W':>9} | {'FAT R/W (uniq)':>16} | {'Dir R/W':>7} | {'Meta %':>6}"
    )
    print(hdr)
    print("-" * len(hdr))
    for name, steps, spi in rows:
        tot = spi["cmd17"] + spi["cmd24"]
        meta = spi["r_fat"] + spi["w_fat"] + spi["r_root"] + spi["w_root"] + spi["r_oth"] + spi["w_oth"]
        meta_pct = (100.0 * meta / tot) if tot else 0.0
        fat_str = f"{spi['r_fat']}R/{spi['w_fat']}W ({spi['r_fat_uniq']}/{spi['w_fat_uniq']})"
        data_str = f"{spi['r_data']}R/{spi['w_data']}W"
        dir_str = f"{spi['r_root']}R/{spi['w_root']}W"
        print(
            f"{name:<26} | {steps:>10,} | {spi['cmd17']:>5} {spi['cmd24']:>5} | "
            f"{data_str:>9} | {fat_str:>16} | {dir_str:>7} | {meta_pct:5.1f}%"
        )

    print("\n--- Command Output Sanity Check ---")
    for label, out in [("WC", wc_out), ("DIFF", diff_out), ("PATCH", patch_out), ("SED -i", sed_out)]:
        first_lines = " | ".join(line.strip() for line in out.splitlines() if line.strip())[:110]
        print(f"  {label:<6}: {first_lines}")


if __name__ == "__main__":
    run_profile()
