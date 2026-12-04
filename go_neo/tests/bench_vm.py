#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SIM_ROOT = REPO_ROOT / "aim65_neo_sim"
ROM_DIR = REPO_ROOT / "build" / "rom"
GO_NEO = REPO_ROOT / "go_neo"
TEST_DIR = GO_NEO / "tests" / "phase1"
BUILD_DIR = GO_NEO / "build" / "phase2"
GOZC_BIN = BUILD_DIR / "gozc"
VM_HEX = BUILD_DIR / "goz_vm_neo.hex"
GOZ_LOAD_ADDR = 0x010000


def _import_harness():
    matches = list(SIM_ROOT.rglob("harness.py"))
    if not matches:
        raise RuntimeError(f"Could not locate harness.py under {SIM_ROOT}")
    harness_py = matches[0]
    # Walk up until directory without __init__.py to find sys.path root
    root = harness_py.parent
    parts = [harness_py.stem]
    while (root / "__init__.py").is_file():
        parts.append(root.name)
        root = root.parent
    sys.path.insert(0, str(root))
    mod = importlib.import_module(".".join(reversed(parts)))
    return mod.AIM65TestHarness


def _load_intel_hex(aim65, hex_path: Path) -> None:
    upper = 0
    for raw_line in hex_path.read_text(encoding="ascii").splitlines():
        line = raw_line.strip()
        if not line:
            continue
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


def _ensure_goz(go_src: Path) -> Path:
    goz_path = BUILD_DIR / f"{go_src.stem}.goz"
    if not goz_path.is_file():
        subprocess.run([str(GOZC_BIN), "-o", str(goz_path), str(go_src)], check=True)
    return goz_path


def main() -> None:
    ap = argparse.ArgumentParser(description="Benchmark Go VM on AIM-65 NEO 65C816 simulator")
    ap.add_argument("--save", type=Path, help="Save results JSON to path")
    ap.add_argument("--compare", type=Path, help="Compare against baseline JSON")
    args = ap.parse_args()

    if not VM_HEX.is_file() or not GOZC_BIN.is_file():
        sys.exit("Go VM not built. Run: make go-vm")

    AIM65TestHarness = _import_harness()
    baseline = json.loads(args.compare.read_text()) if args.compare and args.compare.is_file() else None

    results: dict[str, int] = {}
    tests = sorted(TEST_DIR.glob("*.go"), key=lambda p: p.name)

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=None) as aim65:
        if baseline:
            print(f"{'Benchmark':<18} {'Baseline (instr)':>16} {'Current (instr)':>16} {'Speedup':>10}")
            print("-" * 64)
        else:
            print(f"{'Benchmark':<18} {'65C816 Instr':>16}")
            print("-" * 36)

        for go_src in tests:
            goz_path = _ensure_goz(go_src)
            aim65.boot()
            _load_intel_hex(aim65, VM_HEX)
            aim65.write_mem(GOZ_LOAD_ADDR, goz_path.read_bytes())

            aim65.send("*02:0000\r")
            aim65.expect("<")

            start_steps = aim65.cpu.step_count
            aim65.send_command("G/", append_cr=False, max_steps=30_000_000)
            steps = aim65.cpu.step_count - start_steps
            results[go_src.name] = steps

            if baseline and go_src.name in baseline:
                base = baseline[go_src.name]
                speedup = base / steps if steps else 0.0
                print(f"{go_src.name:<18} {base:>16,} {steps:>16,} {speedup:>9.2f}x")
            else:
                print(f"{go_src.name:<18} {steps:>16,}")

    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        print(f"\nSaved baseline to {args.save}")


if __name__ == "__main__":
    main()
