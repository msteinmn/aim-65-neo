"""Tests for /etc/Agent.md staging, startup loading, -N/--no-agent-md inhibit,
proxy ctx_reset/ctx_add/ctx_done protocol, docs, and single-bank ai.bin header.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import struct
import subprocess
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AI_DIR = ROOT / "fuzix" / "userland" / "ai"
AI_BIN = ROOT / "fuzix" / "userland" / "bin" / "ai.bin"
MK_SD = ROOT / "fuzix" / "tools" / "mk_sdcard.py"
AI_MAN = ROOT / "fuzix" / "man" / "src" / "man1" / "ai.1"
AI_README = AI_DIR / "README.md"
AGENT_MD = AI_DIR / "Agent.md"
TOOLS_DIR = ROOT / "tools"

if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import ai_proxy  # noqa: E402


def _start_mock_proxy_with_capture(tmp_path: Path):
    holder: dict = {}
    ready = threading.Event()

    def _runner():
        async def _main():
            cfg = ai_proxy.AIProxyConfig(
                proxy_host="127.0.0.1",
                proxy_port=0,
                mock=True,
                env_path=tmp_path / ".aim65_ai.env",
            )
            srv = ai_proxy.AIProxyServer(cfg)
            await srv.start()
            holder["srv"] = srv
            holder["port"] = srv.port
            holder["stop"] = asyncio.Event()
            holder["loop"] = asyncio.get_running_loop()
            ready.set()
            await holder["stop"].wait()
            await srv.stop()

        asyncio.run(_main())

    th = threading.Thread(target=_runner, daemon=True)
    th.start()
    assert ready.wait(5.0), "Mock AI proxy failed to start"

    def _stop():
        holder["loop"].call_soon_threadsafe(holder["stop"].set)
        th.join(timeout=5.0)

    return holder, _stop


def test_agent_md_exists_ascii_and_staged() -> None:
    assert AGENT_MD.is_file(), f"Missing {AGENT_MD}"
    raw = AGENT_MD.read_bytes()
    assert 100 < len(raw) <= 16384
    non_ascii = [b for b in raw if b >= 0x80]
    assert not non_ascii, f"Agent.md must be pure 7-bit ASCII for VT100/JSON safety, found {len(non_ascii)} bytes"

    mk_txt = MK_SD.read_text(encoding="utf-8")
    assert '"Agent.md"' in mk_txt and '"userland" / "ai" / "Agent.md"' in mk_txt

    man_txt = AI_MAN.read_text(encoding="utf-8")
    assert "/etc/Agent.md" in man_txt and "--no-agent-md" in man_txt

    rd_txt = AI_README.read_text(encoding="utf-8")
    assert "/etc/Agent.md" in rd_txt and "--no-agent-md" in rd_txt


def test_proxy_ctx_protocol_whitespace_clear_and_cap(tmp_path: Path) -> None:
    async def _run() -> None:
        cfg = ai_proxy.AIProxyConfig(
            proxy_host="127.0.0.1",
            proxy_port=0,
            mock=True,
            env_path=tmp_path / ".aim65_ai.env",
        )
        srv = ai_proxy.AIProxyServer(cfg)
        await srv.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", srv.port)

            async def rpc(obj: dict) -> dict:
                writer.write((json.dumps(obj) + "\n").encode("utf-8"))
                await writer.drain()
                ln = await reader.readline()
                assert ln, "unexpected EOF"
                return json.loads(ln.decode("utf-8"))

            r = await rpc({"t": "hello", "v": 1, "mode": "agent", "cwd": "/root", "cols": 80})
            assert r["t"] == "ready"

            assert (await rpc({"t": "cmd", "op": "ctx_reset", "arg": "/etc/Agent.md"}))["t"] == "info"
            # Preserve leading/trailing whitespace across chunk boundaries
            assert (await rpc({"t": "cmd", "op": "ctx_add", "arg": "line1\n  "}))["t"] == "info"
            assert (await rpc({"t": "cmd", "op": "ctx_add", "arg": "indented\n"}))["t"] == "info"
            done = await rpc({"t": "cmd", "op": "ctx_done"})
            assert done["t"] == "info" and "17B" in done["s"]

            st = await rpc({"t": "cmd", "op": "status"})
            assert "ctx=/etc/Agent.md(17B)" in st["s"]

            sess = next(iter(srv.sessions))
            assert sess.agent_md == "line1\n  indented\n"

            # Injected into system prompt in agent mode, omitted in chat mode
            agent_msgs = sess._build_api_messages()
            assert "line1\n  indented\n" in agent_msgs[0]["content"]
            assert "/etc/Agent.md" in agent_msgs[0]["content"]

            await rpc({"t": "cmd", "op": "mode", "arg": "chat"})
            chat_msgs = sess._build_api_messages()
            assert "line1\n  indented\n" not in chat_msgs[0]["content"]

            # Preserved across /clear
            await rpc({"t": "cmd", "op": "clear"})
            assert sess.agent_md == "line1\n  indented\n"

            # Enforces 16 KiB cap
            await rpc({"t": "cmd", "op": "ctx_reset", "arg": "/etc/Big.md"})
            big = "A" * 5000
            for _ in range(4):
                await rpc({"t": "cmd", "op": "ctx_add", "arg": big})
            assert len(sess.agent_md) == 16384

            writer.close()
            await writer.wait_closed()
        finally:
            await srv.stop()

    asyncio.run(_run())


def test_host_ai_loads_and_inhibits_agent_md(tmp_path: Path) -> None:
    cc = shutil.which("cc") or shutil.which("gcc")
    if not cc:
        pytest.skip("No host C compiler found")

    sample_md = tmp_path / "Agent.md"
    content = AGENT_MD.read_text(encoding="utf-8")
    sample_md.write_text(content, encoding="utf-8")

    bin_path = tmp_path / "ai_host"
    srcs = [AI_DIR / "ai_main.c", AI_DIR / "ai_proto.c", AI_DIR / "ai_render.c", AI_DIR / "ai_tools.c"]
    res = subprocess.run(
        [
            cc, "-std=c99", "-D_POSIX_C_SOURCE=200809L", "-DAI_HOST_BUILD",
            f'-DAI_AGENT_MD_PATH="{sample_md}"',
            "-Wall", "-Wextra", "-O2",
            f"-I{AI_DIR}",
            "-o", str(bin_path), *[str(s) for s in srcs],
        ],
        capture_output=True, text=True,
    )
    assert res.returncode == 0, f"Host ai compile failed:\n{res.stderr}"

    # Verify help lists -N / --no-agent-md
    hp = subprocess.run([str(bin_path), "--help"], capture_output=True, text=True)
    assert hp.returncode == 0 and "-N, --no-agent-md" in hp.stdout

    # 1. Agent mode loads & sends Agent.md, printing path & byte count to stderr
    holder, stop_proxy = _start_mock_proxy_with_capture(tmp_path)
    try:
        p = subprocess.run(
            [str(bin_path), "-H", "127.0.0.1", "-p", str(holder["port"]), "-a", "-1", "--plain", "hello"],
            capture_output=True, text=True, timeout=15,
        )
        assert p.returncode == 0, f"stdout={p.stdout}\nstderr={p.stderr}"
        expected_msg = f"Loaded & sent {sample_md} ({len(content)}B)"
        assert expected_msg in p.stderr, f"Expected {expected_msg!r} in stderr:\n{p.stderr}"
        assert "AIM-65 NEO mock reply" in p.stdout

        # 2. -N inhibits loading & sending
        p2 = subprocess.run(
            [str(bin_path), "-H", "127.0.0.1", "-p", str(holder["port"]), "-a", "-N", "-1", "--plain", "hello"],
            capture_output=True, text=True, timeout=15,
        )
        assert p2.returncode == 0, f"stdout={p2.stdout}\nstderr={p2.stderr}"
        assert "Loaded & sent" not in p2.stderr
        assert "AIM-65 NEO mock reply" in p2.stdout

        # 3. --no-agent-md also inhibits loading & sending
        p3 = subprocess.run(
            [str(bin_path), "-H", "127.0.0.1", "-p", str(holder["port"]), "-a", "--no-agent-md", "-1", "--plain", "hello"],
            capture_output=True, text=True, timeout=15,
        )
        assert p3.returncode == 0
        assert "Loaded & sent" not in p3.stderr

        # 4. Chat mode (no -a) does not load Agent.md
        p4 = subprocess.run(
            [str(bin_path), "-H", "127.0.0.1", "-p", str(holder["port"]), "-1", "--plain", "hello"],
            capture_output=True, text=True, timeout=15,
        )
        assert p4.returncode == 0
        assert "Loaded & sent" not in p4.stderr
    finally:
        stop_proxy()


def test_fuzix_ai_binary_stays_single_bank_after_agent_md() -> None:
    if not AI_BIN.is_file():
        pytest.skip(f"{AI_BIN} not built yet")
    hdr = AI_BIN.read_bytes()[:16]
    magic = struct.unpack_from("<H", hdr, 0)[0]
    base = hdr[4] * 256
    a_text, a_data, a_bss = struct.unpack_from("<HHH", hdr, 6)
    end = base + a_text + a_data + a_bss
    assert magic == 0x80A8, f"ai.bin expected single-bank 0x80A8, got 0x{magic:04X}"
    assert end <= 0xE400, f"ai.bin end=0x{end:04X} exceeds 0xE400 (headroom={0xF000 - end} B)"
