"""End-to-end verification of /bin/ai (Phases 2 & 3) on FUZIX 0.5 (65C816 simulator):
  - MB81(code+1, bss+0, ram+0) header validation AND reloc_count <= 1344
    (NEO_MB_RELOC_CAP in fuzix/platform-neo/main.c — required for safe fork())
  - NEO-MUX Channel 5 TCP loopback to tools/ai_proxy.py --mock (zero internet)
  - CLI --help, connection-refused exit code 2, -1 single-shot, stdin pipe
  - Full 6-tool autonomous agent pipeline (-a -y -1 __MOCK_FULL_TOOLS__):
    write_file -> edit_file -> read_file -> list_dir -> sys_info -> run_shell
  - Interactive REPL: /status, /model ollama:llama3.2, streamed reply, /agent on,
    interactive [y/n] approval gate, multi-step write_file -> run_shell agent loop,
    HTTP 429 error rendering, /clear, /quit
  - Zero leaked SRAM banks verified via /bin/free
"""
from __future__ import annotations

import asyncio
import re
import struct
import sys
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

import ai_proxy  # noqa: E402
from test_fuzix_net import _boot_to_mux_shell  # noqa: E402

AI_BIN = REPO_ROOT / "fuzix" / "userland" / "bin" / "ai.bin"
NEO_MB_RELOC_CAP = 1344


def _extract_free_nums(text: str) -> list[int]:
    """Extract numeric columns from FUZIX /bin/free output, ignoring prompt/command echo."""
    nums: list[int] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("free") or s.startswith("#"):
            continue
        row = [int(x) for x in re.findall(r"\b\d+\b", s)]
        if row:
            nums.extend(row)
    return nums


def _start_mock_proxy(tmp_path: Path):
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

    return holder["port"], _stop


def _wait_cmd_done(con, step_until, marker: str, start_idx: int, max_steps: int = 35_000_000) -> str:
    ok = step_until(lambda: marker in con.tty_text(1)[start_idx:], max_steps=max_steps)
    chunk = con.tty_text(1)[start_idx:]
    assert ok, f"Timed out waiting for {marker!r} in:\n{chunk}"
    return chunk


def test_fuzix_ai_binary_header() -> None:
    assert AI_BIN.is_file(), f"Missing {AI_BIN}; run build_userland.py --batch ai"
    data = AI_BIN.read_bytes()
    magic, _f0, _f1, _f2, hints, a_text, _res, bss_size, load_pg, sz_pg = struct.unpack_from("<HBBBBHHHBB", data, 0)
    assert magic == 0x80A8, f"Bad FUZIX magic: {magic:#x}"
    if hints & 0x80:
        mb_magic, code_extra, ram_extra, reloc_count, _mb_res = struct.unpack_from("<HBBHH", data, a_text)
        assert mb_magic == 0x424D, f"Bad MB81 magic at a_text={a_text:#x}: {mb_magic:#x}"
        assert (code_extra, ram_extra) == (1, 0), f"Unexpected MB81 banks: code+={code_extra}, ram+={ram_extra}"
        assert reloc_count <= NEO_MB_RELOC_CAP, (
            f"/bin/ai has {reloc_count} MB81 relocs > NEO_MB_RELOC_CAP ({NEO_MB_RELOC_CAP}); "
            "fork() requires all relocs to be cached in u_page:$0040..$0FFF"
        )
    else:
        top = 0x1000 + a_text + bss_size
        limit = ((load_pg + sz_pg) << 8) - 0x0C00  # >=3 KiB execve stack/env headroom
        assert top <= limit, f"/bin/ai too big for FUZIX execve: top={top:#x} > {limit:#x}"


def test_fuzix_ai_chat_agent_tools_and_no_bank_leak(tmp_path: Path) -> None:
    port, stop_proxy = _start_mock_proxy(tmp_path)
    try:
        con, step_until = _boot_to_mux_shell(tmp_path)

        # Baseline free memory
        pos = len(con.tty_text(1))
        con.send_tty(1, "free\r")
        out_free0 = _wait_cmd_done(con, step_until, "# ", pos)
        nums0 = _extract_free_nums(out_free0)
        assert nums0, f"Could not parse /bin/free output:\n{out_free0}"

        # 1. --help & connection refused (exit code 2)
        pos = len(con.tty_text(1))
        con.send_tty(1, "ai -h\r")
        out = _wait_cmd_done(con, step_until, "# ", pos)
        assert "Usage: ai [options]" in out

        pos = len(con.tty_text(1))
        con.send_tty(1, "ai -H 127.0.0.1 -p 1 -1 hi; echo RC=$?\r")
        out = _wait_cmd_done(con, step_until, "# ", pos)
        assert "cannot connect" in out and "RC=2" in out

        # 2. Single-shot -1 and piped stdin
        pos = len(con.tty_text(1))
        con.send_tty(1, f"ai -H 127.0.0.1 -p {port} -1 HelloNEO\r")
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=45_000_000)
        assert "AIM-65 NEO mock reply (openrouter/free): HelloNEO" in out

        pos = len(con.tty_text(1))
        con.send_tty(1, f"echo PRINT_OK | ai -H 127.0.0.1 -p {port} -1 --plain Check:\r")
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=45_000_000)
        marker = "AIM-65 NEO mock reply (openrouter/free): Check:"
        assert marker in out and "PRINT_OK" in out.split(marker, 1)[1]

        # 3. Full 6-tool autonomous agent pipeline (-a -y -1 __MOCK_FULL_TOOLS__):
        #    write_file -> edit_file -> read_file -> list_dir -> sys_info -> run_shell
        pos = len(con.tty_text(1))
        con.send_tty(1, f"ai -H 127.0.0.1 -p {port} -a -y -1 __MOCK_FULL_TOOLS__\r")
        out = _wait_cmd_done(con, step_until, "# ", pos, max_steps=90_000_000)
        assert "[TOOL] write_file: /tmp/ai_demo.sh" in out
        assert "[TOOL] edit_file: /tmp/ai_demo.sh" in out
        assert "  - OLD_VAL=6" in out
        assert "[TOOL] read_file: /tmp/ai_demo.sh" in out
        assert "[TOOL] list_dir: /tmp" in out
        assert "[TOOL] sys_info" in out
        assert "[TOOL] run_shell: sh /tmp/ai_demo.sh" in out
        assert "FULL_TOOLS_VERIFIED: RESULT=42" in out, out

        # 4. Interactive REPL: slash commands + interactive [y/n] approval gate + 429 + /quit
        pos = len(con.tty_text(1))
        con.send_tty(1, f"ai -H 127.0.0.1 -p {port}\r")
        _wait_cmd_done(con, step_until, "ai>", pos, max_steps=40_000_000)

        for cmd, expected in [
            ("/status\r", "model=openrouter/free"),
            ("/model ollama:llama3.2\r", "Active backend: ollama / llama3.2"),
            ("/agent on\r", "Mode: agent"),
            ("HiFuzix\r", "AIM-65 NEO mock reply (llama3.2): HiFuzix"),
            ("__MOCK_429__\r", "[ERR 429]"),
            ("/clear\r", "History cleared"),
        ]:
            pos = len(con.tty_text(1))
            con.send_tty(1, cmd)
            out = _wait_cmd_done(con, step_until, expected, pos, max_steps=45_000_000)
            assert expected in out
            _wait_cmd_done(con, step_until, "ai>", pos, max_steps=20_000_000)

        # Interactive __MOCK_AGENT__ (write_file + run_shell) with explicit 'y' confirmations
        pos = len(con.tty_text(1))
        con.send_tty(1, "__MOCK_AGENT__\r")
        _wait_cmd_done(con, step_until, "Allow?", pos, max_steps=45_000_000)
        pos = len(con.tty_text(1))
        con.send_tty(1, "y\r")  # approve write_file /tmp/ai_hi.txt
        _wait_cmd_done(con, step_until, "Allow?", pos, max_steps=45_000_000)
        pos = len(con.tty_text(1))
        con.send_tty(1, "y\r")  # approve run_shell cat /tmp/ai_hi.txt
        out = _wait_cmd_done(con, step_until, "ai>", pos, max_steps=60_000_000)
        assert "Verified agent output: HELLO FROM 65C816 AGENT" in out, out

        pos = len(con.tty_text(1))
        con.send_tty(1, "/quit\r")
        _wait_cmd_done(con, step_until, "# ", pos, max_steps=20_000_000)

        # 5. Clean up temp files & verify zero SRAM bank leak
        pos = len(con.tty_text(1))
        con.send_tty(1, "rm -f /tmp/ai_hi.txt /tmp/ai_demo.sh; free\r")
        out_free1 = _wait_cmd_done(con, step_until, "# ", pos)
        nums1 = _extract_free_nums(out_free1)
        assert nums1 == nums0, f"Memory leak detected: before={nums0}, after={nums1}\n{out_free0}\n{out_free1}"
    finally:
        stop_proxy()
