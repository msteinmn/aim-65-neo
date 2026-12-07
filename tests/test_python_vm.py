from __future__ import annotations

import subprocess
import sys
from pathlib import Path
import pytest

from aim65_neo_sim.testing.harness import AIM65TestHarness

REPO_ROOT = Path(__file__).resolve().parent.parent
ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
PYTHON_PGZ = REPO_ROOT / "build" / "cmd" / "PYTHON.PGZ"
MP_TESTS_DIR = REPO_ROOT / "Python" / "micropython" / "tests"

# Curated core subset of MicroPython's official test suite (basics/ + float/)
CORE_MP_TESTS = [
    "basics/bool1.py",
    "basics/int_constfolding.py",
    "basics/int_divzero.py",
    "basics/int_small.py",
    "basics/int_big1.py",
    "basics/string1.py",
    "basics/string_format.py",
    "basics/bytes.py",
    "basics/list1.py",
    "basics/list_slice.py",
    "basics/tuple1.py",
    "basics/dict1.py",
    "basics/dict_views.py",
    "basics/set_basic.py",
    "basics/for1.py",
    "basics/for_range.py",
    "basics/while1.py",
    "basics/fun_call.py",
    "basics/fun_defargs.py",
    "basics/fun_kwvarargs.py",
    "basics/closure1.py",
    "basics/gen_yield_from.py",
    "basics/try1.py",
    "basics/try_finally1.py",
    "basics/try_reraise.py",
    "basics/class1.py",
    "basics/class_inherit1.py",
    "basics/gc1.py",
    "float/float1.py",
    "float/float2int_fp30.py",
    "float/math_fun.py",
]


def _normalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _run_host_cpython(test_path: Path) -> str:
    p = subprocess.run([sys.executable, str(test_path)], capture_output=True, text=True)
    assert p.returncode == 0, f"Host CPython failed on {test_path.name}:\n{p.stderr}"
    return _normalize(p.stdout)


class RawReplSession:
    """Drives MicroPython in raw REPL mode (Ctrl-A / Ctrl-D) inside AIM65TestHarness."""

    def __init__(self, harness: AIM65TestHarness) -> None:
        self.h = harness

    def enter_raw_repl(self) -> None:
        self.h.send("\x01")
        self.h.expect("raw REPL; CTRL-B to exit\r\n>", max_steps=5_000_000)

    def exec_raw(self, code: str, max_steps: int = 180_000_000) -> tuple[str, str]:
        self.h.send(code + "\x04")
        raw = self.h.expect("\x04>", max_steps=max_steps)
        # Format: OK<stdout>\x04<stderr>\x04>
        if raw.startswith("OK"):
            raw = raw[2:]
        body = raw[:-2]  # strip trailing "\x04>"
        if "\x04" in body:
            stdout, stderr = body.split("\x04", 1)
        else:
            stdout, stderr = body, ""
        return _normalize(stdout), _normalize(stderr)

    def reset_globals(self) -> None:
        cleanup = (
            "import gc\n"
            "for _k in list(globals()):\n"
            "    if _k not in ('__name__', 'gc'):\n"
            "        del globals()[_k]\n"
            "gc.collect()\n"
        )
        _, err = self.exec_raw(cleanup, max_steps=5_000_000)
        assert err == "", f"Failed to reset globals:\n{err}"


@pytest.fixture(scope="module")
def python_repl() -> RawReplSession:
    if not PYTHON_PGZ.is_file() or not OS_SD_IMG.is_file():
        pytest.skip("PYTHON.PGZ or os_sd.img not built; run 'make python-vm os-sd'")

    with AIM65TestHarness.from_rom_dir(str(ROM_DIR), sd_image=str(OS_SD_IMG)) as h:
        h.boot()
        h.send(">")
        h.expect("SD>", max_steps=5_000_000)
        h.send("PYTHON\r")
        h.expect(">>>", max_steps=20_000_000)
        session = RawReplSession(h)
        session.enter_raw_repl()
        yield session


def _outputs_match(got: str, expected: str, float_tol: bool = False) -> bool:
    if got == expected:
        return True
    if not float_tol:
        return False
    import math, re
    num_re = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
    got_lines = got.splitlines()
    exp_lines = expected.splitlines()
    if len(got_lines) != len(exp_lines):
        return False
    for gl, el in zip(got_lines, exp_lines):
        if gl == el:
            continue
        if num_re.split(gl) != num_re.split(el):
            return False
        g_nums = num_re.findall(gl)
        e_nums = num_re.findall(el)
        if len(g_nums) != len(e_nums):
            return False
        for gn, en in zip(g_nums, e_nums):
            if gn == en:
                continue
            gv, ev = float(gn), float(en)
            if gv == 0.0 and ev == 0.0:
                if gn.startswith("-") != en.startswith("-"):
                    return False
            elif not math.isclose(gv, ev, rel_tol=1e-4, abs_tol=1e-6):
                return False
    return True


@pytest.mark.parametrize("rel_path", CORE_MP_TESTS, ids=CORE_MP_TESTS)
def test_micropython_suite(python_repl: RawReplSession, rel_path: str) -> None:
    if not MP_TESTS_DIR.is_dir():
        pytest.skip("Python/micropython/tests not present; run 'make setup-deps'")

    test_path = MP_TESTS_DIR / rel_path
    if not test_path.is_file():
        pytest.skip(f"Test not found in MicroPython checkout: {rel_path}")

    code = test_path.read_text(encoding="utf-8")
    python_repl.reset_globals()
    stdout, stderr = python_repl.exec_raw(code)

    if stdout.strip() == "SKIP":
        pytest.skip(f"{rel_path} reported SKIP on AIM-65 NEO")

    assert stderr == "", f"Uncaught exception in {rel_path}:\n{stderr}"

    exp_path = test_path.with_suffix(".py.exp")
    expected = _normalize(exp_path.read_text(encoding="utf-8")) if exp_path.is_file() else _run_host_cpython(test_path)

    assert _outputs_match(stdout, expected, float_tol=rel_path.startswith("float/")), (
        f"Output mismatch for {rel_path}:\n"
        f"--- expected ---\n{expected}\n"
        f"--- got ---\n{stdout}"
    )


def test_aim65_neo_port_features(python_repl: RawReplSession) -> None:
    """Verify AIM-65 NEO port-specific functionality (float round/int, gc, os)."""
    python_repl.reset_globals()
    code = (
        "import gc, os\n"
        "gc.collect()\n"
        "print(round(3.7), int(3.9), int(-3.9))\n"
        "print(gc.mem_free() > 32768)\n"
        "print(isinstance(os.listdir('/'), list))\n"
    )
    stdout, stderr = python_repl.exec_raw(code)
    assert stderr == "", f"Port test stderr:\n{stderr}"
    assert stdout == "4 3 -3\nTrue\nTrue\n", f"Unexpected port output: {stdout!r}"
