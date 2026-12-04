#!/usr/bin/env python3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOZC_DIR = ROOT / "gozc"
VM_DIR = ROOT / "vm"
TEST_DIR = ROOT / "tests" / "phase1"
OUT_DIR = ROOT / "build" / "phase2"
OUT_DIR.mkdir(parents=True, exist_ok=True)

def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"cmd failed: {cmd}\nstdout:\n{p.stdout}\nstderr:\n{p.stderr}")
    return p.stdout + p.stderr

def main():
    gozc_bin = OUT_DIR / "gozc"
    cvm_bin = OUT_DIR / "goz_vm_host"

    run(["go", "build", "-o", str(gozc_bin), "."], cwd=GOZC_DIR)
    run(["cc", "-O2", "-Wall", "-Wextra", "-o", str(cvm_bin),
         str(VM_DIR / "goz_vm.c"), str(VM_DIR / "main_host.c")])

    tests = sorted(TEST_DIR.glob("*.go"))
    passed = 0
    for t in tests:
        goz = OUT_DIR / (t.stem + ".goz")
        expected = run(["go", "run", str(t)])
        run([str(gozc_bin), "-o", str(goz), str(t)])
        ref_out = run([str(gozc_bin), "-run", str(goz)])
        cvm_out = run([str(cvm_bin), str(goz)])

        if expected != ref_out or expected != cvm_out:
            print(f"FAIL {t.name}:")
            print(f"  go run:   {expected!r}")
            print(f"  ref VM:   {ref_out!r}")
            print(f"  C VM:     {cvm_out!r}")
            sys.exit(1)
        print(f"PASS {t.name} ({goz.stat().st_size} B) [3-way] -> {cvm_out.strip()}")
        passed += 1
    print(f"\nPhase 2 Host Gate: {passed}/{len(tests)} 3-way differential tests passed.")

if __name__ == "__main__":
    main()
