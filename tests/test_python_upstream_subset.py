from __future__ import annotations

from pathlib import Path
import pytest

pytestmark = pytest.mark.slow

from aim65_neo_sim.testing.harness import AIM65TestHarness
from tests.test_python_machine_m0 import RawReplSession

REPO_ROOT = Path(__file__).resolve().parent.parent
ROM_DIR = REPO_ROOT / "build" / "rom"
OS_SD_IMG = REPO_ROOT / "build" / "os_sd.img"
PYTHON_PGZ = REPO_ROOT / "build" / "cmd" / "PYTHON.PGZ"
MPY_TESTS = REPO_ROOT / "Python" / "micropython" / "tests"

CURATED_TESTS = [
    "basics/int_big1.py",
    "basics/int_big_lshift.py",
    "basics/int_big_rshift.py",
    "basics/generator1.py",
    "basics/gen_yield_from.py",
    "basics/try1.py",
    "basics/try_else_finally.py",
    "basics/try_finally1.py",
    "basics/set_basic.py",
    "basics/set_binop.py",
    "basics/fun_kwargs.py",
    "basics/fun_varargs.py",
    "basics/class_inherit1.py",
    "basics/class_super.py",
    "basics/list_slice.py",
    "basics/dict_views.py",
    "basics/comprehension1.py",
    "basics/string_format.py",
    "basics/bytearray1.py",

]


@pytest.fixture(scope="module")
def upstream_repl() -> RawReplSession:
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


@pytest.mark.parametrize("rel_path", CURATED_TESTS)
def test_curated_upstream_micropython(upstream_repl: RawReplSession, rel_path: str) -> None:
    src_path = MPY_TESTS / rel_path
    if not src_path.is_file():
        pytest.skip(f"Missing upstream test: {rel_path}")

    script = src_path.read_text(encoding="utf-8")
    unsupported_tokens = (
        "import uasyncio",
        "import asyncio",
        "import network",
        "import socket",
        "import usocket",
        "import uctypes",
        "import ffi",
        "import framebuf",
        "import vfs",
        "__import__",
    )
    if any(tok in script for tok in unsupported_tokens):
        pytest.skip(f"Uses unsupported feature in {rel_path}")

    stdout, stderr = upstream_repl.exec_raw(script, max_steps=150_000_000)
    assert stderr == "", f"{rel_path} failed on stderr:\n{stderr}"
    assert stdout is not None
