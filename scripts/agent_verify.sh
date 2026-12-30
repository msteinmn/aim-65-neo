#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

MODE="${1:-fast}"
FILTER="${2:-}"
PY="$REPO_ROOT/.venv/bin/python3"

if [[ ! -x "$PY" ]]; then
  echo "[ERROR] $PY not found. Run 'make setup-deps' or symlink .venv first." >&2
  exit 1
fi

run_pytest() {
  local -a args=()
  if "$PY" -c "import xdist" >/dev/null 2>&1; then
    args+=(-n auto)
  fi
  if [[ -n "$FILTER" ]]; then
    args+=(-k "$FILTER")
  fi
  "$PY" -m pytest "$@" "${args[@]}" -q
}

run_make_test() {
  local target="$1"
  if [[ -n "$FILTER" ]]; then
    make "$target" K="$FILTER"
  else
    make "$target"
  fi
}

case "$MODE" in
  parity)
    make parity
    ;;
  math-fast)
    # Fast inner loop: pure Math ROM + clang oracle + Teensy parity (no Fortran/SD rebuild)
    make math-rom calypsi
    run_pytest \
      tests/test_math_rom_phase1.py \
      tests/test_math_rom_phase2.py \
      tests/test_math_rom_phase4_fp.py \
      tests/test_math_rom_phase5_trans.py \
      tests/test_math_rom_teensy_parity.py
    ;;
  math-all)
    # Full Math ROM suite including Fortran-on-SD phase 3
    make math-rom calypsi fort os-sd
    run_pytest tests/test_math_rom_*.py
    ;;
  math-bench)
    # Cycle-accurate Math ROM benchmark via aim65_neo_sim
    make math-rom calypsi
    PYTHONPATH="$REPO_ROOT" "$PY" tests/bench_math_rom.py
    ;;
  calypsi)
    run_make_test test-calypsi
    ;;
  compiler-bugs)
    (cd calypsi/CompilerBugs && ./bug_test.sh)
    ;;
  sddos)
    run_make_test test-sddos
    ;;
  fortran)
    make fort os-sd
    run_pytest tests/test_fortran_*.py
    ;;
  fuzix)
    run_make_test test-fuzix
    ;;
  ai-host)
    # Fast host-only tests for tools/ai_proxy.py and Agent.md (no Fuzix rebuild)
    run_pytest tests/test_ai_*.py
    ;;
  ai)
    # Full in-Fuzix AI agent tests (rebuilds Fuzix first)
    make check-tools dirs neo fuzix
    run_pytest tests/test_ai_*.py tests/test_fuzix_ai.py
    ;;
  go-vm)
    run_make_test test-go-vm
    ;;
  python-vm)
    run_make_test test-python-vm
    ;;
  ubasic)
    run_make_test test-ubasic
    ;;
  asm)
    run_make_test test-asm
    ;;
  cpld-rtl)
    # Fast RTL simulation only (iverilog/vvp, no Docker Quartus)
    make cpld-test
    ;;
  cpld)
    # Full CPLD flow: RTL sim + Docker Quartus synthesis + timing check
    "$REPO_ROOT/scripts/ensure_docker.sh" docker
    make cpld
    ;;
  teensy)
    # Host C++ sim + ARM VFPv5 audit + Teensy pytest suites (no physical HW)
    make teensy-fpu-host teensy-fpu-audit
    run_pytest tests/test_teensy_firmware_cpp.py tests/test_teensy_fpu_device.py
    ;;
  rp2040)
    # Host C++ sim + offline RP2040 compile + display pytest suite (no physical HW)
    make rp2040-jtag-host rp2040-jtag
    run_pytest tests/test_rp2040_display.py
    ;;
  fast)
    run_make_test test
    ;;
  full)
    run_make_test test-full
    ;;
  *)
    echo "Usage: $0 {parity|math-fast|math-all|math-bench|calypsi|compiler-bugs|sddos|fortran|fuzix|ai-host|ai|go-vm|python-vm|ubasic|asm|cpld-rtl|cpld|teensy|rp2040|fast|full} [pytest -k filter]" >&2
    exit 1
    ;;
esac