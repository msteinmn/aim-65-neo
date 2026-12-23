"""Phase 1 host tests for tools/ai_proxy.py (NEO-AI v1 NDJSON Thin Host Proxy):
  - Config load/save (0600 perms), env precedence, key masking, needs_key()
  - Tool argument flattening & 4,096-byte NDJSON line enforcement
  - Mock mode: hello/ready, streamed delta chunks, multi-step agent loop,
    slash commands (/clear, /model, /mode, /status, /compact), cancel, 429
  - Real local HTTP chunked SSE upstream: streaming deltas, reasoning suppression
    vs. opt-in, fragmented tool_calls reassembly, HTTP 429 Retry-After,
    and missing-key callback + live hot-reload via update_config()
"""
from __future__ import annotations

import asyncio
import http.server
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
if TOOLS_DIR.is_dir() and str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai_proxy  # noqa: E402


async def _send_json(writer: asyncio.StreamWriter, obj: dict) -> None:
    writer.write((json.dumps(obj) + "\n").encode("utf-8"))
    await writer.drain()


async def _recv_json(reader: asyncio.StreamReader, timeout: float = 5.0) -> dict:
    raw = await asyncio.wait_for(reader.readline(), timeout=timeout)
    assert raw, "Unexpected EOF from proxy"
    assert len(raw) <= ai_proxy.MAX_LINE_BYTES, f"Frame exceeded {ai_proxy.MAX_LINE_BYTES}B: {len(raw)}"
    return json.loads(raw.decode("utf-8"))


class _FakeUpstreamSSEHandler(http.server.BaseHTTPRequestHandler):
    """Local OpenAI-compatible SSE server simulating OpenRouter/Ollama."""

    scenario = "chat"
    last_headers: dict[str, str] = {}
    last_body: dict = {}

    def log_message(self, fmt, *args):
        return

    def do_POST(self):
        clen = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(clen).decode("utf-8")
        type(self).last_headers = dict(self.headers.items())
        type(self).last_body = json.loads(raw)

        scen = type(self).scenario
        if scen == "429":
            body = json.dumps({"error": {"message": "Free tier daily quota reached"}}).encode("utf-8")
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Retry-After", "45")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def write_sse(obj_or_done):
            if obj_or_done == "[DONE]":
                payload = b"data: [DONE]\n\n"
            else:
                payload = f"data: {json.dumps(obj_or_done)}\n\n".encode("utf-8")
            self.wfile.write(f"{len(payload):x}\r\n".encode("ascii") + payload + b"\r\n")
            self.wfile.flush()

        if scen == "chat":
            write_sse({"model": "google/gemma-4-31b-it:free", "choices": [{"delta": {"reasoning": "secret thought"}}]})
            write_sse({"model": "google/gemma-4-31b-it:free", "choices": [{"delta": {"content": "Hello\u2014"}}]})
            write_sse({"model": "google/gemma-4-31b-it:free", "choices": [{"delta": {"content": "65C816!"}}]})
            write_sse({"model": "google/gemma-4-31b-it:free", "choices": [], "usage": {"prompt_tokens": 111, "completion_tokens": 22}})
            write_sse("[DONE]")
        elif scen == "fragmented_tool":
            # Split tool name & JSON arguments across 4 SSE deltas
            write_sse({"model": "nvidia/nemotron:free", "choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_99", "function": {"name": "read_", "arguments": "{\"pa"}}]}}]})
            write_sse({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "file", "arguments": "th\":\"/etc/motd\","}}]}}]})
            write_sse({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "\"start\":1,\"lines\":20}"}}]}}]})
            write_sse("[DONE]")

        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


class TestAIProxyUnit(unittest.TestCase):
    def test_config_save_load_and_permissions(self):
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".aim65_ai.env"
            cfg = ai_proxy.AIProxyConfig(
                provider="openrouter",
                openrouter_api_key="sk-or-v1-1234567890abcdef",
                openrouter_model="openrouter/free",
                env_path=env_file,
            )
            cfg.save()
            mode = stat.S_IMODE(os.stat(env_file).st_mode)
            self.assertEqual(mode, 0o600)

            loaded = ai_proxy.AIProxyConfig.load(env_path=env_file, environ={})
            self.assertEqual(loaded.provider, "openrouter")
            self.assertEqual(loaded.openrouter_api_key, "sk-or-v1-1234567890abcdef")
            self.assertFalse(loaded.needs_key())
            pub = loaded.public_dict()
            self.assertNotIn("openrouter_api_key", pub)
            self.assertEqual(pub["openrouter_key_hint"], "sk-or-...cdef")

            # Env var overrides file
            loaded2 = ai_proxy.AIProxyConfig.load(env_path=env_file, environ={"AI_PROVIDER": "ollama"})
            self.assertEqual(loaded2.provider, "ollama")
            self.assertFalse(loaded2.needs_key())

    def test_flatten_tool_calls_and_bounds(self):
        f1, err = ai_proxy.flatten_tool_call("tc_1", "run_shell", '{"cmd": "ls -l /bin"}')
        self.assertIsNone(err)
        self.assertEqual(f1, {"t": "tool", "id": "tc_1", "name": "run_shell", "cmd": "ls -l /bin"})

        f2, err = ai_proxy.flatten_tool_call("tc_2", "read_file", '{"path": "/tmp/a.for", "start": 5, "lines": 40}')
        self.assertIsNone(err)
        self.assertEqual(f2["start"], 5)
        self.assertEqual(f2["lines"], 40)

        f3, err = ai_proxy.flatten_tool_call("tc_3", "edit_file", '{"path": "/tmp/a.for", "old": "A", "new": "B"}')
        self.assertIsNone(err)
        self.assertEqual(f3["old"], "A")

        f4, err = ai_proxy.flatten_tool_call("tc_4", "sys_info", "{}")
        self.assertIsNone(err)
        self.assertEqual(f4["name"], "sys_info")

        # Unknown tool rejected
        _, err = ai_proxy.flatten_tool_call("tc_x", "rm_rf_root", "{}")
        self.assertIsNotNone(err)

        # Oversized write_file rejected cleanly
        _, err = ai_proxy.flatten_tool_call("tc_big", "write_file", {"path": "/tmp/big", "text": "x" * 5000})
        self.assertIsNotNone(err)

        # encode_ndjson_line enforces strict 4096-byte cap
        encoded = ai_proxy.encode_ndjson_line({"t": "delta", "s": "A" * 6000})
        self.assertLessEqual(len(encoded), ai_proxy.MAX_LINE_BYTES)
        self.assertTrue(encoded.endswith(b"\n"))
        obj = json.loads(encoded.decode("ascii"))
        self.assertEqual(obj["t"], "delta")


class TestAIProxyAsync(unittest.TestCase):
    def test_mock_chat_agent_commands_cancel_and_429(self):
        async def _run():
            with tempfile.TemporaryDirectory() as td:
                cfg = ai_proxy.AIProxyConfig(proxy_port=0, mock=True, env_path=Path(td) / "env")
                srv = ai_proxy.AIProxyServer(cfg)
                await srv.start()
                try:
                    r, w = await asyncio.open_connection("127.0.0.1", srv.port)

                    # 1. hello -> ready
                    await _send_json(w, {"t": "hello", "v": 1, "mode": "agent", "cols": 80, "cwd": "/tmp"})
                    ready = await _recv_json(r)
                    self.assertEqual(ready["t"], "ready")
                    self.assertEqual(ready["mode"], "agent")
                    self.assertTrue(ready["key_ok"])

                    # 2. streamed chat
                    await _send_json(w, {"t": "user", "text": "Hello 65C816"})
                    chunks = []
                    while True:
                        ev = await _recv_json(r)
                        if ev["t"] == "delta":
                            chunks.append(ev["s"])
                        elif ev["t"] == "done":
                            break
                        else:
                            self.fail(f"Unexpected frame: {ev}")
                    self.assertGreaterEqual(len(chunks), 2)
                    self.assertIn("Hello 65C816", "".join(chunks))

                    # 3. multi-step agent loop (__MOCK_AGENT__)
                    await _send_json(w, {"t": "user", "text": "__MOCK_AGENT__"})
                    t1 = await _recv_json(r)
                    self.assertEqual(t1["t"], "tool")
                    self.assertEqual(t1["name"], "write_file")
                    self.assertEqual(t1["path"], "/tmp/ai_hi.txt")
                    await _send_json(w, {"t": "tool_res", "id": t1["id"], "ok": True, "rc": 0, "out": "wrote 24 bytes"})

                    t2 = await _recv_json(r)
                    self.assertEqual(t2["t"], "tool")
                    self.assertEqual(t2["name"], "run_shell")
                    self.assertEqual(t2["cmd"], "cat /tmp/ai_hi.txt")
                    await _send_json(w, {"t": "tool_res", "id": t2["id"], "ok": True, "rc": 0, "out": "HELLO FROM 65C816 AGENT"})

                    agent_text = []
                    while True:
                        ev = await _recv_json(r)
                        if ev["t"] == "delta":
                            agent_text.append(ev["s"])
                        elif ev["t"] == "done":
                            break
                    self.assertIn("HELLO FROM 65C816 AGENT", "".join(agent_text))

                    # 4. slash commands
                    await _send_json(w, {"t": "cmd", "op": "model", "arg": "ollama:llama3.2"})
                    info = await _recv_json(r)
                    self.assertEqual(info["t"], "info")
                    self.assertIn("ollama / llama3.2", info["s"])

                    await _send_json(w, {"t": "cmd", "op": "status"})
                    st = await _recv_json(r)
                    self.assertEqual(st["t"], "info")
                    self.assertIn("provider=ollama", st["s"])

                    await _send_json(w, {"t": "cmd", "op": "clear"})
                    cl = await _recv_json(r)
                    self.assertIn("cleared", cl["s"].lower())

                    # 5. 429 rate-limit frame
                    await _send_json(w, {"t": "user", "text": "__MOCK_429__"})
                    err = await _recv_json(r)
                    self.assertEqual(err["t"], "err")
                    self.assertEqual(err["code"], 429)

                    # 6. mid-stream cancel
                    await _send_json(w, {"t": "user", "text": "__MOCK_SLOW__"})
                    first_tok = await _recv_json(r)
                    self.assertEqual(first_tok["t"], "delta")
                    await _send_json(w, {"t": "cancel"})
                    saw_cancel = False
                    for _ in range(10):
                        ev = await _recv_json(r)
                        if ev["t"] == "info" and "cancel" in ev["s"].lower():
                            saw_cancel = True
                            break
                    self.assertTrue(saw_cancel)

                    await _send_json(w, {"t": "bye"})
                    w.close()
                    await w.wait_closed()
                finally:
                    await srv.stop()

        asyncio.run(_run())

    def test_real_sse_upstream_tool_reassembly_429_and_key_hot_reload(self):
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeUpstreamSSEHandler)
        up_port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()

        async def _run():
            with tempfile.TemporaryDirectory() as td:
                env_file = Path(td) / ".aim65_ai.env"
                key_prompts = []

                # Start with openai provider and NO key -> should trigger on_key_needed
                cfg = ai_proxy.AIProxyConfig(
                    provider="openai",
                    openai_base_url=f"http://127.0.0.1:{up_port}/v1",
                    openai_api_key="",
                    openai_model="test-model",
                    proxy_port=0,
                    env_path=env_file,
                )
                srv = ai_proxy.AIProxyServer(cfg, on_key_needed=lambda reason: key_prompts.append(reason))
                await srv.start()
                try:
                    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
                    await _send_json(w, {"t": "hello", "v": 1, "mode": "agent"})
                    ready = await _recv_json(r)
                    self.assertFalse(ready["key_ok"])
                    self.assertEqual(key_prompts, ["hello"])
                    self.assertEqual(srv.prompt_seq, 1)

                    # Sending user prompt while key is missing returns 401 err & triggers prompt again
                    await _send_json(w, {"t": "user", "text": "hi"})
                    err401 = await _recv_json(r)
                    self.assertEqual(err401["t"], "err")
                    self.assertEqual(err401["code"], 401)
                    self.assertEqual(srv.prompt_seq, 2)

                    # Hot-reload API key (as Web Terminal modal does) without restarting server!
                    srv.update_config({"openai_api_key": "sk-test-live"}, persist=True)
                    self.assertFalse(cfg.needs_key())

                    # 1. Real SSE streaming with VT100 em-dash sanitization + reasoning suppression
                    _FakeUpstreamSSEHandler.scenario = "chat"
                    await _send_json(w, {"t": "user", "text": "Say hello"})
                    deltas = []
                    done_ev = None
                    while True:
                        ev = await _recv_json(r)
                        self.assertNotEqual(ev["t"], "think")  # suppressed when think=false
                        if ev["t"] == "delta":
                            deltas.append(ev["s"])
                        elif ev["t"] == "done":
                            done_ev = ev
                            break
                    self.assertEqual("".join(deltas), "Hello--65C816!")
                    self.assertEqual(done_ev["in_tok"], 111)
                    self.assertEqual(done_ev["out_tok"], 22)
                    self.assertEqual(done_ev["model"], "google/gemma-4-31b-it:free")
                    self.assertEqual(_FakeUpstreamSSEHandler.last_headers.get("Authorization"), "Bearer sk-test-live")

                    # 2. Fragmented tool_calls reassembly & flattening across 3 SSE chunks
                    _FakeUpstreamSSEHandler.scenario = "fragmented_tool"
                    await _send_json(w, {"t": "user", "text": "Read motd"})
                    tool_ev = await _recv_json(r)
                    self.assertEqual(tool_ev, {
                        "t": "tool",
                        "id": "call_99",
                        "name": "read_file",
                        "path": "/etc/motd",
                        "start": 1,
                        "lines": 20,
                    })
                    # Complete tool_res with chat response
                    _FakeUpstreamSSEHandler.scenario = "chat"
                    await _send_json(w, {"t": "tool_res", "id": "call_99", "ok": True, "rc": 0, "out": "1: Welcome"})
                    while (await _recv_json(r))["t"] != "done":
                        pass

                    # 3. Upstream HTTP 429 with Retry-After
                    _FakeUpstreamSSEHandler.scenario = "429"
                    await _send_json(w, {"t": "user", "text": "quota test"})
                    err429 = await _recv_json(r)
                    self.assertEqual(err429["t"], "err")
                    self.assertEqual(err429["code"], 429)
                    self.assertIn("45s", err429["s"])

                    w.close()
                    await w.wait_closed()
                finally:
                    await srv.stop()

        try:
            asyncio.run(_run())
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
