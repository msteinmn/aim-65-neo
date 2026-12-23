"""Phase 2 tests for read-only AI agent tools (grep, ls/la via list_dir, find, sed):
  - Proxy flag whitelisting & read-only sed script security validation
  - Host-compiled /bin/ai end-to-end auto-approved execution (__MOCK_READONLY_TOOLS__, NO -y!)
  - FUZIX single-bank 0x80A8 binary headroom guard (<= 0xE400)
"""
from __future__ import annotations

import asyncio
import shutil
import socket
import struct
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "tools"
AI_SRC_DIR = ROOT / "fuzix" / "userland" / "ai"
AI_BIN = ROOT / "fuzix" / "userland" / "bin" / "ai.bin"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import ai_proxy  # noqa: E402


@pytest.mark.parametrize(
    "script",
    [
        "1,20p",
        "10,25p; 30q",
        "s/foo/bar/g",
        "s|w|x|gp",
        "s/[wW]/ok/g",
        "/^#/d; /^$/d",
        "1,5{s/a/b/g; p}",
        "y/abc/ABC/",
        "/START/,/END/p",
        "s/foo/bar/2p",
    ],
)
def test_sed_validator_allows_readonly_scripts(script: str) -> None:
    ok, err = ai_proxy.validate_readonly_sed_script(script)
    assert ok, f"Expected valid read-only sed script {script!r}, got: {err}"


@pytest.mark.parametrize(
    "script",
    [
        "",
        "w /tmp/out",
        "1,5w /tmp/out",
        "/foo/W /tmp/out",
        "1p; w /tmp/out",
        "s/foo/bar/w /tmp/out",
        "s/foo/bar/gw /tmp/out",
        "s/foo/bar/e",
        "e id",
        "1r /etc/passwd",
        "s/unterminated",
    ],
)
def test_sed_validator_blocks_write_or_exec_scripts(script: str) -> None:
    ok, _ = ai_proxy.validate_readonly_sed_script(script)
    assert not ok, f"Expected sed script {script!r} to be blocked"


def test_flatten_readonly_tools_and_flag_guards() -> None:
    # list_dir default omits 's' for backwards compatibility (C defaults to -la -- path)
    fr, err = ai_proxy.flatten_tool_call("tc1", "list_dir", {"path": "/tmp"})
    assert err is None and fr == {"t": "tool", "id": "tc1", "name": "list_dir", "path": "/tmp"}

    fr, err = ai_proxy.flatten_tool_call("tc2", "list_dir", {"path": "/bin", "flags": "-lhF"})
    assert err is None and fr["s"].split("\f") == ["-lhF", "--", "/bin"]

    fr, err = ai_proxy.flatten_tool_call("tc3", "list_dir", {"path": "/bin", "flags": "--color"})
    assert fr is None and "unsupported flag" in (err or "")

    # grep
    fr, err = ai_proxy.flatten_tool_call("tc4", "grep", {"pattern": "main", "path": "/usr", "flags": "-inw", "max": 25, "context": 2})
    assert err is None
    assert fr["s"].split("\f") == ["-inw", "-m", "25", "-C", "2", "-e", "main", "--", "/usr"]

    fr, err = ai_proxy.flatten_tool_call("tc5", "grep", {"pattern": "main", "flags": "-P"})
    assert fr is None and "unsupported flag" in (err or "")

    # find
    fr, err = ai_proxy.flatten_tool_call("tc6", "find", {"path": "/usr", "name": "*.c", "iname": True, "type": "f", "maxdepth": 2})
    assert err is None
    assert fr["s"].split("\f") == ["/usr", "-maxdepth", "2", "-type", "f", "-iname", "*.c"]

    fr, err = ai_proxy.flatten_tool_call("tc7", "find", {"path": "-exec"})
    assert fr is None and "must not start with '-'" in (err or "")

    # sed
    fr, err = ai_proxy.flatten_tool_call("tc8", "sed", {"script": "1,5p", "path": "/etc/passwd", "quiet": True})
    assert err is None and fr["s"].split("\f") == ["-n", "-e", "1,5p", "/etc/passwd"]

    fr, err = ai_proxy.flatten_tool_call("tc9", "sed", {"script": "s/a/b/w /tmp/pwn", "path": "/etc/passwd"})
    assert fr is None and "not allowed" in (err or "")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_host_ai_executes_readonly_tools_without_approval_flag(tmp_path: Path) -> None:
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler found")

    ai_host = tmp_path / "ai_host"
    srcs = [
        AI_SRC_DIR / "ai_main.c",
        AI_SRC_DIR / "ai_proto.c",
        AI_SRC_DIR / "ai_render.c",
        AI_SRC_DIR / "ai_tools.c",
    ]
    res = subprocess.run(
        [
            cc, "-DAI_HOST_BUILD", "-D_POSIX_C_SOURCE=200809L", "-std=c99",
            "-Wall", "-Wextra", "-Werror", "-pedantic", "-O2",
            "-o", str(ai_host), *[str(s) for s in srcs],
        ],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Host /bin/ai compile failed:\n{res.stderr}"

    port = _free_port()
    cfg = ai_proxy.AIProxyConfig(proxy_host="127.0.0.1", proxy_port=port, mock=True)
    srv = ai_proxy.AIProxyServer(cfg)

    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def _run_srv() -> None:
        asyncio.set_event_loop(loop)
        loop.run_until_complete(srv.start())
        ready.set()
        loop.run_forever()

    th = threading.Thread(target=_run_srv, daemon=True)
    th.start()
    assert ready.wait(timeout=5.0)
    try:
        # Notice: NO -y flag! All 4 read-only tools must auto-approve and succeed.
        proc = subprocess.run(
            [str(ai_host), "-H", "127.0.0.1", "-p", str(port), "-a", "-1", "--plain", "__MOCK_READONLY_TOOLS__"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
        assert "READONLY_TOOLS_VERIFIED: ls=1 grep=1 find=1 sed=1" in proc.stdout, (
            f"Unexpected output:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    finally:
        fut = asyncio.run_coroutine_threadsafe(srv.stop(), loop)
        fut.result(timeout=3.0)
        loop.call_soon_threadsafe(loop.stop)
        th.join(timeout=3.0)
        loop.close()


def test_fuzix_ai_binary_stays_single_bank_with_headroom() -> None:
    if not AI_BIN.is_file():
        pytest.skip(f"{AI_BIN} not built yet")
    hdr = AI_BIN.read_bytes()[:16]
    magic = struct.unpack_from("<H", hdr, 0)[0]
    base = hdr[4] * 256
    a_text, a_data, a_bss = struct.unpack_from("<HHH", hdr, 6)
    end = base + a_text + a_data + a_bss
    assert magic == 0x80A8, f"Expected single-bank 0x80A8, got 0x{magic:04X}"
    assert end <= 0xE400, f"ai.bin end=0x{end:04X} exceeds 0xE400 (headroom={0xF000 - end} B)"
