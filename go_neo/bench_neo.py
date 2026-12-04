#!/usr/bin/env python3
"""Measure exact 65C816 simulator instruction/cycle counts for core Go benchmarks."""
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from aim65_neo_sim.testing import AIM65TestHarness
from tests.conftest import DEFAULT_ROM_DIR
from tests.test_go_vm import _load_intel_hex, GOZ_LOAD_ADDR

GOZC = REPO / "go_neo/build/phase2/gozc"
VM_HEX = REPO / "go_neo/build/phase2/goz_vm_neo.hex"
PGZ = REPO / "build/cmd/GO.PGZ"

BENCHMARKS = [
    ("01_fib.go",         REPO / "go_neo/tests/phase1/01_fib.go"),
    ("02_rec_fib.go",     REPO / "go_neo/tests/phase1/02_rec_fib.go"),
    ("02_sort.go",        REPO / "go_neo/tests/phase4/02_sort.go"),
    ("03_strrev.go",      REPO / "go_neo/tests/phase4/03_strrev.go"),
    ("04_float32.go",     REPO / "go_neo/tests/phase1/04_float32.go"),
    ("07_gc_stress.go",   REPO / "go_neo/tests/phase4/07_gc_stress.go"),
    ("05_chan.go",        REPO / "go_neo/tests/phase5/05_chan.go"),
    ("09_maps.go",        REPO / "go_neo/tests/phase7/09_maps.go"),
    ("10_closures.go",    REPO / "go_neo/tests/phase7/10_closures.go"),
    ("11_interfaces.go",  REPO / "go_neo/tests/phase7/11_interfaces.go"),
    ("12_defer_panic.go", REPO / "go_neo/tests/phase7/12_defer_panic.go"),
]

print(f"/BIN/GO.PGZ size: {PGZ.stat().st_size} bytes\n")
print(f"{'Benchmark':<20} {'GOZ Bytes':>9} {'65C816 Steps':>14} {'Est ms @ 8MHz':>14}")
print("-" * 62)

with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR)) as h:
    for label, src in BENCHMARKS:
        goz = REPO / "go_neo/build/phase2" / (src.stem + ".goz")
        subprocess.run([str(GOZC), "-o", str(goz), str(src)], check=True)
        goz_bytes = goz.read_bytes()

        h.boot()
        _load_intel_hex(h, VM_HEX)
        h.write_mem(GOZ_LOAD_ADDR, goz_bytes)
        h.send("*02:0000\r")
        h.expect("<")

        s0 = h.cpu.step_count
        h.send_command("G/", append_cr=False, max_steps=30_000_000)
        s1 = h.cpu.step_count
        steps = s1 - s0
        est_ms = (steps * 4.0) / 8000.0
        print(f"{label:<20} {len(goz_bytes):>9} {steps:>14,} {est_ms:>13.2f}")
