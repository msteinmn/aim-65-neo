"""End-to-end 65816 FUZIX NEO-MUX networking tests for multi-bank ubasic (TCP/TLS/UDP)."""
from __future__ import annotations

import http.server
import os
import socket
import ssl
import sys
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = REPO_ROOT / "tests"
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_fuzix_flash_boot import FUZIX_SD_IMAGE  # noqa: E402
from test_fuzix_net import _boot_to_mux_shell, _make_self_signed_cert  # noqa: E402


@pytest.mark.slow
def test_fuzix_ubasic_builtins_and_sockets(tmp_path: Path) -> None:
    """Verify HEX$/INSTR and tcp://, tls:// (DNS+SNI), udp:// over NEO-MUX ch 5."""
    assert FUZIX_SD_IMAGE.is_file(), "Run `python3 fuzix/tools/mk_sdcard.py` first"

    # 1. Local loopback HTTP/1.0 server
    tcp_body = b"HELLO_FROM_UBASIC_TCP_SERVER\n"

    class _HttpHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(tcp_body)))
            self.end_headers()
            self.wfile.write(tcp_body)

        def log_message(self, fmt, *args):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", 0), _HttpHandler)
    http_port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    # 2. Local loopback HTTPS/TLS server (self-signed localhost cert)
    tls_body = b"HELLO_FROM_UBASIC_TLS_SERVER\n"
    cert_path, key_path = _make_self_signed_cert(tmp_path)

    class _TlsHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(tls_body)))
            self.end_headers()
            self.wfile.write(tls_body)

        def log_message(self, fmt, *args):
            pass

    httpsd = http.server.HTTPServer(("127.0.0.1", 0), _TlsHandler)
    srv_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    srv_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    httpsd.socket = srv_ctx.wrap_socket(httpsd.socket, server_side=True)
    https_port = httpsd.server_address[1]
    threading.Thread(target=httpsd.serve_forever, daemon=True).start()

    # 3. Local loopback UDP echo server (short payload <= 53B limit)
    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_sock.bind(("127.0.0.1", 0))
    udp_sock.settimeout(0.2)
    udp_port = udp_sock.getsockname()[1]
    stop_ev = threading.Event()
    udp_seen: list[bytes] = []

    def _udp_loop():
        while not stop_ev.is_set():
            try:
                data, addr = udp_sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            udp_seen.append(data)
            udp_sock.sendto(b"UDP_OK:" + data.strip() + b"\n", addr)

    threading.Thread(target=_udp_loop, daemon=True).start()

    prev_ca = os.environ.get("NEO_TERM_TEST_CA")
    os.environ["NEO_TERM_TEST_CA"] = str(cert_path)
    con = None

    try:
        con, step_until = _boot_to_mux_shell(tmp_path)

        def run_cmd(cmd: str, marker: str, max_steps: int = 45_000_000) -> str:
            start_len = len(con.tty_text(1))
            con.send_tty(1, f'{cmd}; echo {marker[:2]}""{marker[2:]}\r')
            assert step_until(lambda: marker in con.tty_text(1)[start_len:], max_steps=max_steps), (
                f"Timeout waiting for {marker} after `{cmd}`:\n{con.tty_text(1)[start_len:]}"
            )
            return con.tty_text(1)[start_len:]

        def write_bas(path: str, lines: list[str], tag: str) -> None:
            # Keep shell command lines compact by writing 2 lines per invocation
            for i in range(0, len(lines), 2):
                chunk = []
                for j, ln in enumerate(lines[i : i + 2]):
                    op = ">" if (i == 0 and j == 0) else ">>"
                    chunk.append(f"echo '{ln}' {op} {path}")
                run_cmd(" && ".join(chunk), f"{tag}_W{i}")

        # A. Verify HEX$ and INSTR on 65816 FUZIX (SW Math ROM mode too)
        out = run_cmd(
            """ubasic -e 'PRINT "BI:"; HEX$(0); "|"; HEX$(42); "|"; HEX$(255); "|"; HEX$(65535); "|"; INSTR("AIM-65 NEO","NEO"); "|"; INSTR("AIM-65 NEO","XYZ"); "|"; INSTR(4,"ABABAB","AB")'""",
            "UB_BI_DONE",
        )
        assert "BI:0|2A|FF|FFFF|8|0|5" in out, out

        # B. TCP client (tcp://127.0.0.1:<port>) + INSTR() match + EOF(1)
        tcp_bas = [
            f'10 OPEN #1, "tcp://127.0.0.1:{http_port}"',
            '20 PRINT #1, "GET /hello HTTP/1.0"',
            '30 PRINT #1, ""',
            '40 LINE INPUT #1, L$',
            '50 IF INSTR(L$, "HELLO_FROM_UBASIC_TCP") > 0 THEN PRINT "TCP:"; L$',
            '60 IF EOF(1) = 0 THEN GOTO 40',
            '70 CLOSE #1',
            '80 PRINT "TCP_OK_END"',
            '90 END',
        ]
        write_bas("/tmp/ub_tcp.bas", tcp_bas, "TCP")
        out = run_cmd("ubasic /tmp/ub_tcp.bas", "UB_TCP_DONE")
        assert "TCP:HELLO_FROM_UBASIC_TCP_SERVER" in out, out
        assert "TCP_OK_END" in out, out

        # C. TLS client (tls://localhost:<port>) -> DNS resolve + SNI + EOF(1)
        tls_bas = [
            f'10 OPEN #1, "tls://localhost:{https_port}"',
            '20 PRINT #1, "GET /tls HTTP/1.0"',
            '30 PRINT #1, ""',
            '40 LINE INPUT #1, L$',
            '50 IF INSTR(L$, "HELLO_FROM_UBASIC_TLS") > 0 THEN PRINT "TLS:"; L$',
            '60 IF EOF(1) = 0 THEN GOTO 40',
            '70 CLOSE #1',
            '80 PRINT "TLS_OK_END"',
            '90 END',
        ]
        write_bas("/tmp/ub_tls.bas", tls_bas, "TLS")
        out = run_cmd("ubasic /tmp/ub_tls.bas", "UB_TLS_DONE", max_steps=60_000_000)
        assert "TLS:HELLO_FROM_UBASIC_TLS_SERVER" in out, out
        assert "TLS_OK_END" in out, out

        # D. UDP client (udp://127.0.0.1:<port>) -> short datagram round-trip
        udp_bas = [
            f'10 OPEN #1, "udp://127.0.0.1:{udp_port}"',
            '20 PRINT #1, "PING_UB"',
            '30 LINE INPUT #1, U$',
            '40 PRINT "UDP:"; U$',
            '50 CLOSE #1',
            '60 END',
        ]
        write_bas("/tmp/ub_udp.bas", udp_bas, "UDP")
        out = run_cmd("ubasic /tmp/ub_udp.bas", "UB_UDP_DONE")
        assert udp_seen, "UDP server never received a datagram"
        assert "UDP:UDP_OK:PING_UB" in out, (out, udp_seen)
    finally:
        stop_ev.set()
        if con is not None:
            con.net_proxy.close_all()
        httpd.shutdown()
        httpd.server_close()
        httpsd.shutdown()
        httpsd.server_close()
        udp_sock.close()
        if prev_ca is None:
            os.environ.pop("NEO_TERM_TEST_CA", None)
        else:
            os.environ["NEO_TERM_TEST_CA"] = prev_ca
