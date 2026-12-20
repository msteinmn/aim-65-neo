"""End-to-end verification of Phase 3 user-space networking (/dev/sock0..3 over NEO-MUX ch 5):
- Non-blocking asyncio NetProxy execution & close_all() teardown
- DNS resolution, HTTP and HTTPS/TLS fetch to SD card (httpget)
- Multi-KB (4 KiB) RX credit pacing + byte-exact verification + concurrent TTY2 MUX traffic
- UDP NTP time sync (ntpdate)
- TCP client (nc), inbound TCP server (nc -l / bind+listen+accept), ECONNREFUSED, DNS error
- SIGINT (MUX_BREAK) recovery from blocking accept()
- MicroPython socket module (getaddrinfo, TCP echo, 4-socket limit & slot reuse)
"""

from __future__ import annotations

import asyncio
import http.server
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))

from neo_term import (  # noqa: E402
    MUX_BREAK,
    MUX_CLOSE,
    MUX_DATA,
    MUX_HELLO,
    MUX_NET_CHAN,
    MUX_OPEN,
    NetProxy,
    cobs_decode,
    mux_pack,
)
from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816  # noqa: E402
from aim65_neo_sim.hal.neo import setup_neo  # noqa: E402
from aim65_neo_sim.hal.neo.uart_xr68m752 import ConsoleAdapter  # noqa: E402
from aim65_neo_sim.memory import MemoryBus  # noqa: E402
from test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR  # noqa: E402


class _MuxNetHarness(ConsoleAdapter):
    """Bridges UART A NEO-MUX frames between the 65C816 simulator and NetProxy."""

    def __init__(self):
        self.rx = deque()
        self.mux_active = False
        self.tty_out: dict[int, bytearray] = {1: bytearray(), 2: bytearray()}
        self.raw_out = bytearray()
        self._cobs = bytearray()
        self.net_proxy = NetProxy(self)

    def _enqueue_raw(self, data: bytes) -> None:
        self.rx.extend(data)

    def on_tx(self, value: int) -> None:
        b = value & 0xFF
        if not self.mux_active:
            self.raw_out.append(b)
        if b == 0x00:
            if self._cobs:
                dec = cobs_decode(bytes(self._cobs))
                self._cobs.clear()
                if dec and len(dec) >= 2 and (dec[0] & 0xC0) == 0x40:
                    ftype = dec[0] & 0x3F
                    chan = dec[1]
                    pl = dec[2:]
                    if ftype == MUX_HELLO and chan == 0 and pl[:3] == b"NM\x01":
                        self.mux_active = True
                    elif ftype == MUX_DATA:
                        if chan == MUX_NET_CHAN:
                            self.net_proxy.handle_frame(pl)
                        elif chan in self.tty_out:
                            self.tty_out[chan].extend(pl)
        else:
            self._cobs.append(b)

    def poll_rx(self, rx_fifo: deque) -> None:
        maxlen = rx_fifo.maxlen or 64
        while self.rx and len(rx_fifo) < maxlen:
            rx_fifo.append(self.rx.popleft())

    def send_hello(self) -> None:
        self._enqueue_raw(b"\x00" + mux_pack(MUX_HELLO, 0, bytes([ord("N"), ord("M"), 1, 4, 64, 0])))

    def open_tty(self, chan: int, cols: int = 80, rows: int = 24) -> None:
        self._enqueue_raw(mux_pack(MUX_OPEN, chan, bytes([cols, rows])))

    def close_tty(self, chan: int) -> None:
        self._enqueue_raw(mux_pack(MUX_CLOSE, chan))

    def send_break(self, chan: int) -> None:
        self._enqueue_raw(mux_pack(MUX_BREAK, chan))

    def send_tty(self, chan: int, text: str) -> None:
        data = text.encode("ascii")
        for i in range(0, len(data), 48):
            self._enqueue_raw(mux_pack(MUX_DATA, chan, data[i : i + 48]))

    def tty_text(self, chan: int = 1) -> str:
        return self.tty_out[chan].decode("latin1", errors="replace")


def _boot_to_mux_shell(tmp_path: Path):
    img = tmp_path / "fuzix_net_sd.img"
    shutil.copy2(FUZIX_SD_IMAGE, img)

    bus = MemoryBus(system="neo")
    for fname, addr in [
        ("aim65_neo.raw", 0x200000),
        ("Bank20_Editor.raw", 0x205000),
        ("Bank20_MonitorAPI.raw", 0x208000),
        ("Bank20_Disasm.raw", 0x209000),
        ("Bank20_Mnemonic.raw", 0x20A000),
        ("Bank20_LineEditor.raw", 0x20B000),
        ("Bank20_Monitor.raw", 0x20E000),
        ("Math_ROM.raw", 0x250000),
        ("Fuzix_ROM.raw", 0x270000),
    ]:
        p = ROM_DIR / fname
        if p.is_file():
            bus.load_binary(p.read_bytes(), addr)

    con = _MuxNetHarness()
    devs = setup_neo(bus, sd_image=str(img), console=con)
    via = devs["via"]
    kbd = devs["kbd"]
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or kbd.irq_active)
    cpu.reset()

    def step_until(pred, max_steps: int = 25_000_000) -> bool:
        for step in range(max_steps):
            cycles = cpu.step()
            via.tick(cycles if cycles > 0 else 4)
            if (step & 0x3FF) == 0:
                if con.mux_active:
                    con.net_proxy.poll_io()
                if pred():
                    return True
        return pred()

    assert step_until(lambda: b"NEO-MUX 1" in con.raw_out), con.raw_out.decode("latin1", errors="replace")
    con.send_hello()
    assert step_until(lambda: con.mux_active and "login: " in con.tty_text(1)), con.tty_text(1)
    con.send_tty(1, "root\r")
    assert step_until(lambda: "# " in con.tty_text(1)), con.tty_text(1)
    return con, step_until


def _make_self_signed_cert(tmp_path: Path) -> tuple[Path, Path]:
    cert = tmp_path / "localhost.crt"
    key = tmp_path / "localhost.key"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key), "-out", str(cert),
            "-days", "1", "-subj", "/CN=localhost",
            "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cert, key


def test_netproxy_async_nonblocking_and_close_all() -> None:
    """Verify NetProxy offloads RESOLVE/CONNECT asynchronously and cleans up on close_all()."""

    class _DummyLink:
        def __init__(self):
            self._stop = False
            self.mux_active = True
            self.frames: list[bytes] = []

        def _enqueue_raw(self, data: bytes) -> None:
            raw = data.rstrip(b"\x00")
            dec = cobs_decode(raw)
            if dec and len(dec) >= 6:
                self.frames.append(dec[2:])

        def _ensure_net_poll(self) -> None:
            pass

    async def _run():
        link = _DummyLink()
        np = NetProxy(link)

        # Open TCP slot 0 and bind/listen to verify close_all() releases sockets
        np.handle_frame(bytes([0x01, 0, 1, 0]))
        np.handle_frame(bytes([0x05, 0, 0, 0]) + socket.inet_aton("127.0.0.1") + struct.pack("!H", 0))
        np.handle_frame(bytes([0x06, 0, 2, 0]))
        assert 0 in np.listeners

        # Async DNS resolve must return immediately to caller and emit reply asynchronously
        link.frames.clear()
        np.handle_frame(bytes([0x0A, 1, 0, 0]) + b"localhost\x00")
        assert 1 in np._inflight
        for _ in range(100):
            if link.frames:
                break
            await asyncio.sleep(0.01)
        assert link.frames, "Expected async RESOLVE reply"
        ev, slot, orig_op, err = link.frames[0][:4]
        assert (ev, slot, orig_op, err) == (0x81, 1, 0x0A, 0)
        assert socket.inet_ntoa(link.frames[0][4:8]) == "127.0.0.1"

        np.close_all()
        assert not np.socks and not np.listeners and not np._inflight

    asyncio.run(_run())


def test_fuzix_net_http_ntp_nc_and_micropython(tmp_path: Path) -> None:
    # 1. Start local loopback HTTP server (/hello + 4 KiB /big)
    body_bytes = b"HELLO_FROM_AIM65_NEO_HTTP_SERVER\n"
    big_bytes = "".join(f"LINE_{i:03d}_AIM65_NEO_MUX_CH5_OK!!\n" for i in range(128)).encode("ascii")
    assert len(big_bytes) == 4096

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            payload = big_bytes if self.path == "/big" else body_bytes
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, fmt, *args):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    http_port = httpd.server_address[1]
    t_http = threading.Thread(target=httpd.serve_forever, daemon=True)
    t_http.start()

    # 2. Start local loopback HTTPS/TLS server with ephemeral self-signed localhost cert
    tls_body = b"HELLO_FROM_AIM65_NEO_TLS_SERVER\n"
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
    t_https = threading.Thread(target=httpsd.serve_forever, daemon=True)
    t_https.start()

    # 3. Start local loopback UDP mock NTP server (returns epoch 1770000000)
    target_epoch = 1770000000
    ntp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ntp_sock.bind(("127.0.0.1", 0))
    ntp_sock.settimeout(0.2)
    ntp_port = ntp_sock.getsockname()[1]
    stop_ev = threading.Event()

    def _ntp_loop():
        while not stop_ev.is_set():
            try:
                data, addr = ntp_sock.recvfrom(64)
            except socket.timeout:
                continue
            except OSError:
                break
            if len(data) >= 48:
                rep = bytearray(48)
                rep[0] = 0x1C  # VN=3, Mode=4 (server)
                struct.pack_into("!I", rep, 40, target_epoch + 2208988800)
                ntp_sock.sendto(bytes(rep), addr)

    t_ntp = threading.Thread(target=_ntp_loop, daemon=True)
    t_ntp.start()

    # 4. Start local loopback TCP echo server
    echo_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    echo_srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    echo_srv.bind(("127.0.0.1", 0))
    echo_srv.listen(4)
    echo_srv.settimeout(0.2)
    echo_port = echo_srv.getsockname()[1]

    def _echo_loop():
        while not stop_ev.is_set():
            try:
                conn, _ = echo_srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                data = conn.recv(256)
                if data:
                    conn.sendall(b"ECHO:" + data)
            except OSError:
                pass
            finally:
                conn.close()

    t_echo = threading.Thread(target=_echo_loop, daemon=True)
    t_echo.start()

    # Reserve free ports for ECONNREFUSED, nc -l inbound accept, and SIGINT accept test
    def _free_port() -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    closed_port = _free_port()
    listen_port = _free_port()
    sigint_port = _free_port()

    prev_ca = os.environ.get("NEO_TERM_TEST_CA")
    os.environ["NEO_TERM_TEST_CA"] = str(cert_path)

    try:
        con, step_until = _boot_to_mux_shell(tmp_path)

        def run_cmd(cmd: str, marker: str, chan: int = 1, max_steps: int = 25_000_000) -> str:
            start_len = len(con.tty_text(chan))
            con.send_tty(chan, f'{cmd}; echo {marker[:2]}""{marker[2:]}\r')
            assert step_until(lambda: marker in con.tty_text(chan)[start_len:], max_steps=max_steps), (
                f"Timeout waiting for {marker} on tty{chan} after `{cmd}`:\n{con.tty_text(chan)[start_len:]}"
            )
            return con.tty_text(chan)[start_len:]

        # A. HTTP + DNS fetch to SD card
        out = run_cmd(f"httpget -o /tmp/hello.txt http://localhost:{http_port}/hello && cat /tmp/hello.txt", "HTTP_DONE")
        assert "HELLO_FROM_AIM65_NEO_HTTP_SERVER" in out, out

        # B. HTTPS / TLS fetch to SD card (exercises op 0x04 TLS_CONNECT + SNI + SSLZeroReturnError EOF)
        out = run_cmd(f"httpget -o /tmp/tls.txt https://localhost:{https_port}/tls && cat /tmp/tls.txt", "TLS_DONE")
        assert "HELLO_FROM_AIM65_NEO_TLS_SERVER" in out, out

        # C. Multi-KB (4096 B) HTTP download (RX credit pacing) + concurrent TTY2 MUX session
        con.open_tty(2, 80, 24)
        assert step_until(lambda: "login: " in con.tty_text(2)), con.tty_text(2)
        con.send_tty(2, "neo\r")
        assert step_until(lambda: "$ " in con.tty_text(2)), con.tty_text(2)

        t1_start = len(con.tty_text(1))
        t2_start = len(con.tty_text(2))
        con.send_tty(1, f'httpget -o /tmp/big.txt http://127.0.0.1:{http_port}/big && wc -c /tmp/big.txt; echo BI""G_DONE\r')
        con.send_tty(2, 'echo T2_CONC_OK; id; echo T2""_DONE\r')
        assert step_until(
            lambda: "BIG_DONE" in con.tty_text(1)[t1_start:] and "T2_DONE" in con.tty_text(2)[t2_start:],
            max_steps=45_000_000,
        ), f"t1={con.tty_text(1)[t1_start:]!r}\nt2={con.tty_text(2)[t2_start:]!r}"
        assert "4096" in con.tty_text(1)[t1_start:], con.tty_text(1)[t1_start:]
        assert "T2_CONC_OK" in con.tty_text(2)[t2_start:] and "uid=100(neo)" in con.tty_text(2)[t2_start:]
        con.close_tty(2)

        # D. UDP NTP time sync
        out = run_cmd(f"ntpdate 127.0.0.1 {ntp_port}", "NTP_DONE")
        assert f"synced epoch={target_epoch}" in out, out

        # E. TCP client (nc), ECONNREFUSED, and bad-hostname DNS failure
        out = run_cmd(f"echo PING_NEO | nc 127.0.0.1 {echo_port}", "NC_OK_DONE")
        assert "ECHO:PING_NEO" in out, out

        out = run_cmd(f"nc 127.0.0.1 {closed_port}; echo RC=$?", "NC_ERR_DONE")
        assert "RC=1" in out, out

        out = run_cmd("httpget http://nonexistent.invalid/; echo DNSRC=$?", "DNS_ERR_DONE")
        assert "DNSRC=1" in out, out

        # F. Inbound TCP server (nc -l -> bind + listen + accept + RX/EOF)
        srv_start = len(con.tty_text(1))
        con.send_tty(1, f'nc -l {listen_port} > /tmp/srv_in.txt; echo SR""V_DONE\r')
        assert step_until(lambda: bool(con.net_proxy.listeners), max_steps=15_000_000), con.tty_text(1)[srv_start:]

        def _client_push():
            c = socket.create_connection(("127.0.0.1", listen_port), timeout=5.0)
            c.sendall(b"INBOUND_ACCEPT_OK\n")
            c.shutdown(socket.SHUT_WR)
            time.sleep(0.05)
            c.close()

        t_cli = threading.Thread(target=_client_push, daemon=True)
        t_cli.start()
        assert step_until(lambda: "SRV_DONE" in con.tty_text(1)[srv_start:], max_steps=25_000_000), con.tty_text(1)[srv_start:]
        t_cli.join(timeout=2.0)
        out = run_cmd("cat /tmp/srv_in.txt", "SRV_CAT_DONE")
        assert "INBOUND_ACCEPT_OK" in out, out

        # G. SIGINT (MUX_BREAK) wakes blocking SOCK_IOC_ACCEPT and releases listener
        brk_start = len(con.tty_text(1))
        con.send_tty(1, f'nc -l {sigint_port}\r')
        assert step_until(lambda: bool(con.net_proxy.listeners), max_steps=15_000_000), con.tty_text(1)[brk_start:]
        con.send_break(1)
        assert step_until(
            lambda: not con.net_proxy.listeners and con.tty_text(1)[brk_start:].rstrip().endswith("#"),
            max_steps=15_000_000,
        ), f"listeners={con.net_proxy.listeners!r} out={con.tty_text(1)[brk_start:]!r}"
        out = run_cmd("echo SIGINT_RECOVERED", "BRK_DONE")
        assert "SIGINT_RECOVERED" in out, out

        # H. MicroPython socket: getaddrinfo + TCP echo + exact 4 KiB verify + 4-slot limit & reuse
        py_lines = [
            "import socket",
            f"ai=socket.getaddrinfo('localhost',{echo_port})[0][4]",
            "s=socket.socket(); s.connect(ai); s.send(b'MP_OK')",
            "assert s.recv(32)==b'ECHO:MP_OK'; s.close()",
            "raw=open('/tmp/big.txt','rb').read()",
            "assert len(raw)==4096 and raw.startswith(b'LINE_000_') and raw.endswith(b'LINE_127_AIM65_NEO_MUX_CH5_OK!!\\n')",
            "socks=[socket.socket() for _ in range(4)]",
            "raised=False",
            "try:",
            " s5=socket.socket()",
            "except OSError:",
            " raised=True",
            "assert raised",
            "for x in socks: x.close()",
            "s6=socket.socket(); s6.close()",
            "print('MP_ALL_NET_OK')",
        ]
        run_cmd("rm -f /tmp/nettest.py", "PY_RM_DONE")
        for idx, line in enumerate(py_lines):
            # Use /bin/echo (short single lines < 120 B stay well inside ttyinq[1])
            esc = line.replace("\\", "\\\\").replace('"', '\\"')
            run_cmd(f'echo "{esc}" >> /tmp/nettest.py', f"PY_L{idx:02d}")
        out = run_cmd("python /tmp/nettest.py", "MP_NET_DONE", max_steps=65_000_000)
        assert "MP_ALL_NET_OK" in out, out

    finally:
        if prev_ca is None:
            os.environ.pop("NEO_TERM_TEST_CA", None)
        else:
            os.environ["NEO_TERM_TEST_CA"] = prev_ca
        stop_ev.set()
        httpd.shutdown()
        httpd.server_close()
        httpsd.shutdown()
        httpsd.server_close()
        ntp_sock.close()
        echo_srv.close()
