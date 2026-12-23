#!/usr/bin/env python3
# ============================================================================
#  AIM-65 NEO · TERMINAL CONCENTRATOR — web client (UI-first build)
#  Est. 1978 · Reborn NEO
#
#  Run:  python3 -m pip install --user aiohttp pyserial
#        python3 neo_term.py --open
#
#  The NEO channelized-serial protocol plugs into SerialTransport later.
#  Everything above that seam (sessions, UI, attach/detach) is already final.
# ============================================================================
import argparse, asyncio, json, os, pty, signal, struct, sys, time, webbrowser
from collections import deque

import aiohttp
from aiohttp import web

VERSION = "1.0 · NEO-MUX v1"
STATIC_DIR    = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SESSIONS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".neo_term_sessions.json")
START   = time.time()

# ---------------------------------------------------------------------------
#  Session + transports
# ---------------------------------------------------------------------------
class Session:
    def __init__(self, mgr, sid, name, mode):
        self.mgr, self.id, self.name, self.mode = mgr, sid, name, mode
        self.created = time.time()
        self.clients = set()
        self.replay  = deque()
        self.replay_bytes = 0
        self.rx = self.tx = 0
        self.cols, self.rows = 80, 24
        self.alive = True
        self.transport = None
        self.port = None
        self.baud = 115200
        self.chan = None
        self.serial_err = ""
        self._tail = b""

    async def emit(self, data: bytes):
        if not data: return
        self.rx += len(data)
        self._tail = (self._tail + data)[-32:]
        self.replay.append(data)
        self.replay_bytes += len(data)
        while self.replay_bytes > 65536 and self.replay:
            self.replay_bytes -= len(self.replay.popleft())
        dead = []
        for ws in self.clients:
            try: await ws.send_bytes(data)
            except Exception: dead.append(ws)
        for ws in dead: self.clients.discard(ws)

    async def control(self, obj):
        msg = json.dumps(obj)
        for ws in list(self.clients):
            try: await ws.send_str(msg)
            except Exception: self.clients.discard(ws)

    def mark_dead(self):
        self.alive = False
        try:
            asyncio.get_running_loop().create_task(
                self.control({"t": "status", "alive": False, "rx": self.rx, "tx": self.tx}))
        except RuntimeError:
            pass

    async def stop(self):
        if self.transport:
            try: await self.transport.stop()
            except Exception: pass
        self.alive = False
        for ws in list(self.clients):
            try:
                await ws.send_str(json.dumps({"t": "closed"}))
                await ws.close()
            except Exception: pass
        self.clients.clear()

    def is_sync_protected(self):
        t = self._tail.rstrip(b"\x00")
        if t.endswith(b"login: ") or t.endswith(b"Password:") or t.endswith(b"Password: "):
            return True
        if self.mode == "serial" and self.mgr.link and not self.mgr.link.mux_active:
            if t.endswith(b"\n<") or t.endswith(b"\r<") or t == b"<":
                return True
        return False

    def meta(self):
        lm = "none"
        if self.mode == "serial" and self.mgr.link:
            lm = "mux" if self.mgr.link.mux_active else "raw"
        return {"id": self.id, "name": self.name, "mode": self.mode,
                "chan": self.chan, "link_mode": lm,
                "alive": self.alive, "rx": self.rx, "tx": self.tx,
                "clients": len(self.clients), "created": self.created}


class PtyTransport:
    """Real local shell — proves the multi-session UX on the Mac today."""
    def __init__(self, session):
        self.s = session; self.fd = None; self.pid = None

    async def start(self):
        import fcntl, termios
        pid, fd = pty.fork()
        if pid == 0:
            os.environ["TERM"] = "xterm-256color"
            shell = os.environ.get("SHELL", "/bin/zsh")
            try: os.execvp(shell, [shell])
            except Exception: os._exit(1)
        self.pid, self.fd = pid, fd
        os.set_blocking(fd, False)
        loop = asyncio.get_running_loop()
        loop.add_reader(fd, self._readable)
        await self.resize(self.s.cols, self.s.rows)

    def _readable(self):
        while True:
            try: data = os.read(self.fd, 65536)
            except BlockingIOError: return
            except OSError: data = b""
            if not data:
                asyncio.get_running_loop().remove_reader(self.fd)
                self.s.mark_dead(); return
            asyncio.create_task(self.s.emit(data))

    async def write(self, data):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, os.write, self.fd, data)

    async def resize(self, cols, rows):
        import fcntl, termios
        if self.fd is not None:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ,
                        struct.pack("HHHH", rows, cols, 0, 0))

    async def stop(self):
        loop = asyncio.get_running_loop()
        if self.fd is not None:
            try: loop.remove_reader(self.fd)
            except Exception: pass
        if self.pid:
            try: os.kill(self.pid, signal.SIGHUP)
            except ProcessLookupError: pass
            try: await loop.run_in_executor(None, os.waitpid, self.pid, 0)
            except ChildProcessError: pass
            try: os.close(self.fd)
            except OSError: pass


# ---------------------------------------------------------------------------
#  NEO-MUX v1 wire codec (Zero-CRC COBS + 0x00 delimiter)
# ---------------------------------------------------------------------------
MUX_VER_MASK   = 0xC0
MUX_VER_1      = 0x40
MUX_TYPE_MASK  = 0x3F

MUX_HELLO      = 0x01
MUX_DATA       = 0x02
MUX_CREDIT     = 0x03
MUX_OPEN       = 0x04
MUX_CLOSE      = 0x05
MUX_RESIZE     = 0x06
MUX_BREAK      = 0x07
MUX_PING       = 0x08
MUX_PONG       = 0x09
MUX_BYE        = 0x0A

MUX_MAX_CHANS   = 4
MUX_NET_CHAN    = 5
MUX_MTU         = 64
MUX_INIT_CREDIT = 96
NET_RX_WINDOW   = 240  # Strictly < devsock.c 255-byte ring capacity
APC_BEACON      = b"\x1b_NEO-MUX 1\x1b\\"


def cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    code_idx = 0
    code = 1
    for b in data:
        if b == 0:
            out[code_idx] = code
            code_idx = len(out)
            out.append(0)
            code = 1
        else:
            out.append(b)
            code += 1
            if code == 0xFF:
                out[code_idx] = code
                code_idx = len(out)
                out.append(0)
                code = 1
    out[code_idx] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes | None:
    if not data:
        return None
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        code = data[i]
        if code == 0:
            return None
        i += 1
        end = i + code - 1
        if end > n:
            return None
        out.extend(data[i:end])
        i = end
        if code < 0xFF and i < n:
            out.append(0)
    return bytes(out)


def mux_pack(ftype: int, chan: int, payload: bytes = b"") -> bytes:
    return cobs_encode(bytes([MUX_VER_1 | (ftype & MUX_TYPE_MASK), chan]) + payload) + b"\x00"


class MuxController:
    """Single owner of the physical USB-UART or simulator TCP link.

    Supports both Raw mode (AIM-65 Monitor, SD-DOS, early FUZIX boot) and
    NEO-MUX v1 (up to 4 concurrent FUZIX TTY channels with per-channel credits).
    """

    def __init__(self, mgr, port: str, baud: int = 115200):
        self.mgr = mgr
        self.port = port
        self.baud = int(baud)
        self.connected = False
        self.mux_active = False
        self.max_chans = MUX_MAX_CHANS
        self.err = ""

        # Link I/O state (either asyncio TCP stream or dedicated single-owner pyserial loop)
        self._tcp_reader = None
        self._tcp_writer = None
        self._ser = None
        self._stop = False
        self._io_task = None
        self._ping_task = None
        self._tx_queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._tx_task = None

        # Channel table: chan (1..4) -> Session
        self.channels: dict[int, Session] = {}
        self.tx_credit: dict[int, int] = {c: MUX_INIT_CREDIT for c in range(1, MUX_MAX_CHANS + 1)}
        self.tx_pending: dict[int, bytearray] = {c: bytearray() for c in range(1, MUX_MAX_CHANS + 1)}

        # Protocol parsers & keepalive watchdog
        self._raw_tail = bytearray()
        self._cobs_buf = bytearray()
        self._bad_frames = 0
        self._ping_seq = 0
        self._last_rx_ts = 0.0
        self._hello_pending = False
        self.net_proxy = NetProxy(self)
        self._net_task = None

    def alloc_channel(self, preferred: int | None = None) -> int | None:
        if preferred and preferred not in self.channels and 1 <= preferred <= self.max_chans:
            return preferred
        for c in range(1, self.max_chans + 1):
            if c not in self.channels:
                return c
        return None

    def attach(self, chan: int, session: Session):
        self.channels[chan] = session
        session.chan = chan
        self.tx_credit[chan] = MUX_INIT_CREDIT
        self.tx_pending[chan].clear()

    def detach(self, chan: int):
        self.channels.pop(chan, None)
        self.tx_pending[chan].clear()
        if self.mux_active and self.connected:
            self._enqueue_raw(mux_pack(MUX_CLOSE, chan))

    def _enqueue_raw(self, data: bytes):
        if data and not self._stop:
            self._tx_queue.put_nowait(data)

    async def start(self):
        self._stop = False
        self._cobs_buf.clear()
        self._raw_tail.clear()
        self.err = ""
        try:
            if self.port.startswith("socket://"):
                host_port = self.port[len("socket://"):].split("/")[0]
                host, port_s = host_port.rsplit(":", 1)
                for _attempt in range(30):
                    try:
                        self._tcp_reader, self._tcp_writer = await asyncio.open_connection(host, int(port_s))
                        break
                    except OSError:
                        if _attempt == 29:
                            raise
                        await asyncio.sleep(0.1)
                self.connected = True
                self._io_task = asyncio.create_task(self._tcp_read_loop())
                self._tx_task = asyncio.create_task(self._tcp_write_loop())
            else:
                import serial
                loop = asyncio.get_running_loop()
                self._ser = await loop.run_in_executor(
                    None,
                    lambda: serial.serial_for_url(
                        self.port, baudrate=self.baud, timeout=0.02, rtscts=True
                    ),
                )
                self.connected = True
                self._io_task = asyncio.create_task(self._serial_io_loop())
            self._ping_task = asyncio.create_task(self._ping_loop())
            for s in list(self.channels.values()):
                s.alive = True
                s.serial_err = ""
            await self._broadcast_link_status()
        except Exception as e:
            self.connected = False
            self.mux_active = False
            self.err = str(e)
            for s in list(self.channels.values()):
                s.alive = False
                s.serial_err = self.err
            await self._broadcast_link_status()

    async def stop(self, send_bye: bool = False):
        if send_bye and self.mux_active and self.connected:
            try:
                self._enqueue_raw(mux_pack(MUX_BYE, 0))
                await asyncio.sleep(0.05)
            except Exception:
                pass
        self._stop = True
        self.mux_active = False
        self.connected = False
        self.net_proxy.close_all()
        for t in (self._ping_task, self._tx_task, self._io_task):
            if t:
                t.cancel()
        self._ping_task = self._tx_task = self._io_task = None
        if self._tcp_writer:
            try:
                self._tcp_writer.close()
                await self._tcp_writer.wait_closed()
            except Exception:
                pass
            self._tcp_writer = self._tcp_reader = None
        if self._ser:
            ser, self._ser = self._ser, None
            try:
                await asyncio.get_running_loop().run_in_executor(None, ser.close)
            except Exception:
                pass

    async def reconnect(self):
        await self.stop(send_bye=False)
        await self.start()

    async def connect_mux(self):
        if not self.connected:
            return
        self._hello_pending = True
        self._cobs_buf.clear()
        hello = b"\x00" + mux_pack(MUX_HELLO, 0, bytes([ord("N"), ord("M"), 1, MUX_MAX_CHANS, MUX_MTU, 0]))
        self._enqueue_raw(hello)

    async def disconnect_mux(self):
        if self.mux_active and self.connected:
            self._enqueue_raw(mux_pack(MUX_BYE, 0))
            await asyncio.sleep(0.03)
        await self._exit_mux_to_raw(reason="manual")

    async def _exit_mux_to_raw(self, reason: str = "monitor"):
        was_mux = self.mux_active
        self.mux_active = False
        self._hello_pending = False
        self._cobs_buf.clear()
        self._bad_frames = 0
        self.net_proxy.close_all()
        if was_mux:
            await self._broadcast_link_status()
            await self._broadcast_transition("monitor", reason)

    async def send_open(self, chan: int, cols: int, rows: int):
        self.tx_credit[chan] = MUX_INIT_CREDIT
        if self.mux_active and self.connected:
            c = max(1, min(255, int(cols)))
            r = max(1, min(255, int(rows)))
            self._enqueue_raw(mux_pack(MUX_OPEN, chan, bytes([c, r])))

    async def send_resize(self, chan: int, cols: int, rows: int):
        if self.mux_active and self.connected:
            c = max(1, min(255, int(cols)))
            r = max(1, min(255, int(rows)))
            self._enqueue_raw(mux_pack(MUX_RESIZE, chan, bytes([c, r])))

    async def send_break(self, chan: int):
        if not self.connected:
            return
        if self.mux_active:
            self._enqueue_raw(mux_pack(MUX_BREAK, chan))
        else:
            self._enqueue_raw(b"\x03")

    async def _send_raw_paced(self, data: bytes):
        """Drip-feed multi-byte pastes in Raw mode so Monitor/SD-DOS/non-MUX never drop bytes."""
        i = 0
        n = len(data)
        while i < n and self.connected and not self.mux_active:
            end = min(n, i + 16)
            nl = -1
            for sep in (b"\r", b"\n"):
                pos = data.find(sep, i, end)
                if pos != -1 and (nl == -1 or pos < nl):
                    nl = pos
            if nl != -1:
                end = nl + 1
                self._enqueue_raw(data[i:end])
                i = end
                await asyncio.sleep(0.035)
            else:
                self._enqueue_raw(data[i:end])
                i = end
                await asyncio.sleep(0.005)

    async def send_data(self, chan: int, data: bytes):
        if not self.connected or not data:
            return
        if not self.mux_active:
            if chan == 1:
                if len(data) > 16:
                    await self._send_raw_paced(data)
                else:
                    self._enqueue_raw(data)
            return
        self.tx_pending[chan].extend(data)
        self._drain_chan_tx(chan)

    def _drain_chan_tx(self, chan: int):
        buf = self.tx_pending[chan]
        while buf and self.tx_credit[chan] > 0:
            n = min(len(buf), MUX_MTU, self.tx_credit[chan])
            chunk = bytes(buf[:n])
            del buf[:n]
            self.tx_credit[chan] -= n
            self._enqueue_raw(mux_pack(MUX_DATA, chan, chunk))

    async def _tcp_read_loop(self):
        try:
            while not self._stop and self._tcp_reader:
                data = await self._tcp_reader.read(512)
                if not data:
                    break
                await self._on_rx_bytes(data)
        except asyncio.CancelledError:
            return
        except Exception as e:
            self.err = str(e)
        if not self._stop:
            await self._on_link_lost(self.err or "socket closed")

    async def _tcp_write_loop(self):
        try:
            while not self._stop and self._tcp_writer:
                chunk = await self._tx_queue.get()
                self._tcp_writer.write(chunk)
                await self._tcp_writer.drain()
        except asyncio.CancelledError:
            return
        except Exception as e:
            if not self._stop:
                await self._on_link_lost(str(e))

    async def _serial_io_loop(self):
        """Single-owner serial loop: never reads and writes from concurrent threads."""
        loop = asyncio.get_running_loop()
        def _step_io(out_bytes: bytes) -> bytes:
            ser = self._ser
            if not ser:
                return b""
            if out_bytes:
                ser.write(out_bytes)
            waiting = getattr(ser, "in_waiting", 0) or 1
            return ser.read(min(256, max(1, waiting)))

        try:
            while not self._stop and self._ser:
                out = bytearray()
                while not self._tx_queue.empty():
                    out.extend(self._tx_queue.get_nowait())
                data = await loop.run_in_executor(None, _step_io, bytes(out))
                if data:
                    await self._on_rx_bytes(data)
                else:
                    await asyncio.sleep(0.005)
        except asyncio.CancelledError:
            return
        except Exception as e:
            if not self._stop:
                await self._on_link_lost(str(e) or "serial port lost")

    async def _on_link_lost(self, reason: str):
        self.connected = False
        self.mux_active = False
        self.err = reason
        for s in list(self.channels.values()):
            s.mark_dead()
            s.serial_err = reason
        await self._broadcast_link_status()

    async def _ping_loop(self):
        try:
            while not self._stop:
                await asyncio.sleep(1.0)
                if not self.connected or not self.mux_active:
                    continue
                # Note: Do not drop MUX on quiet/slow links (e.g. simulator SD I/O);
                # MUX_BYE or invalid-COBS Monitor reset banners handle Raw fallback.
                self._ping_seq = (self._ping_seq + 1) & 0xFFFF
                self._enqueue_raw(mux_pack(MUX_PING, 0, struct.pack("<H", self._ping_seq)))
        except asyncio.CancelledError:
            return

    async def _on_rx_bytes(self, data: bytes):
        self._last_rx_ts = time.monotonic()
        if not self.mux_active and not self._hello_pending:
            await self._handle_raw_rx(data)
            return

        # In MUX mode (or awaiting HELLO ACK): parse 0x00-delimited COBS frames
        i = 0
        n = len(data)
        while i < n:
            b = data[i]
            i += 1
            if b == 0:
                if self._cobs_buf:
                    raw = bytes(self._cobs_buf)
                    self._cobs_buf.clear()
                    dec = cobs_decode(raw)
                    if dec is not None and len(dec) >= 2 and (dec[0] & MUX_VER_MASK) == MUX_VER_1:
                        self._bad_frames = 0
                        await self._handle_mux_frame(dec)
                    else:
                        if not self.mux_active:
                            # Still waiting for HELLO ACK; pass raw bytes to Chan 1
                            s1 = self.channels.get(1)
                            if s1:
                                await s1.emit(raw)
                        else:
                            self._bad_frames += 1
                            if self._bad_frames >= 3:
                                await self._exit_mux_to_raw(reason="reset")
                                s1 = self.channels.get(1)
                                if s1:
                                    await s1.emit(raw)
            else:
                self._cobs_buf.append(b)
                if len(self._cobs_buf) > 128:
                    # Printable burst (e.g. hardware reset into Monitor <)
                    leaked = bytes(self._cobs_buf)
                    self._cobs_buf.clear()
                    await self._exit_mux_to_raw(reason="reset")
                    s1 = self.channels.get(1)
                    if s1:
                        await s1.emit(leaked)
                    if i < n:
                        await self._handle_raw_rx(data[i:])
                    return

    async def _handle_raw_rx(self, data: bytes):
        s1 = self.channels.get(1)
        combined = bytes(self._raw_tail) + data
        idx = combined.find(APC_BEACON)
        if idx != -1:
            # Emit any text before the APC beacon, strip beacon, auto-enter MUX
            before = combined[:idx]
            after = combined[idx + len(APC_BEACON):]
            self._raw_tail.clear()
            if s1 and before:
                await s1.emit(before)
            await self.connect_mux()
            if after:
                await self._on_rx_bytes(after)
            return

        # Keep up to len(APC_BEACON)-1 trailing bytes if they could start an APC sequence
        keep = 0
        for k in range(min(len(combined), len(APC_BEACON) - 1), 0, -1):
            if APC_BEACON.startswith(combined[-k:]):
                keep = k
                break
        emit_bytes = combined[:-keep] if keep else combined
        self._raw_tail = bytearray(combined[-keep:]) if keep else bytearray()
        if s1 and emit_bytes:
            await s1.emit(emit_bytes)

    async def _handle_mux_frame(self, dec: bytes):
        ftype = dec[0] & MUX_TYPE_MASK
        chan = dec[1]
        pl = dec[2:]

        if ftype == MUX_HELLO and chan == 0 and len(pl) >= 4 and pl[:3] == b"NM\x01":
            was_mux = self.mux_active
            self.mux_active = True
            self._hello_pending = False
            self.max_chans = max(1, min(MUX_MAX_CHANS, pl[3]))
            for c in range(1, MUX_MAX_CHANS + 1):
                self.tx_credit[c] = MUX_INIT_CREDIT
            await self._broadcast_link_status()
            if not was_mux:
                await self._broadcast_transition("fuzix", "mux_hello")
            # Re-open any attached secondary sessions (chan >= 2)
            for c, s in list(self.channels.items()):
                if c >= 2:
                    await self.send_open(c, s.cols, s.rows)
                else:
                    await self.send_resize(c, s.cols, s.rows)
                self._drain_chan_tx(c)
            return

        if not self.mux_active:
            return

        if ftype == MUX_DATA:
            if chan == MUX_NET_CHAN:
                self.net_proxy.handle_frame(pl)
                self._ensure_net_poll()
                return
            target = self.channels.get(chan) if chan >= 1 else self.channels.get(1)
            if target and pl:
                await target.emit(pl)
        elif ftype == MUX_CREDIT and 1 <= chan <= MUX_MAX_CHANS and len(pl) >= 2:
            add_b = struct.unpack_from("<H", pl, 0)[0]
            self.tx_credit[chan] = min(256, self.tx_credit[chan] + add_b)
            self._drain_chan_tx(chan)
        elif ftype == MUX_PONG and chan == 0:
            pass
        elif ftype == MUX_BYE and chan == 0:
            await self._exit_mux_to_raw(reason="bye")

    async def _broadcast_link_status(self):
        os_mode = "fuzix" if self.mux_active else ("monitor" if self.connected else "offline")
        msg = {
            "t": "link_status",
            "ok": self.connected,
            "mode": "mux" if self.mux_active else "raw",
            "os_mode": os_mode,
            "chans": self.max_chans if self.mux_active else 1,
            "used": len(self.channels),
            "err": self.err,
        }
        for s in list(self.channels.values()):
            await s.control(msg)
            await s.control({"t": "serial_status", "ok": self.connected, "err": self.err})
            await s.control({"t": "status", "alive": s.alive, "rx": s.rx, "tx": s.tx,
                             "clients": len(s.clients), "chan": s.chan, "link_mode": msg["mode"]})

    async def _broadcast_transition(self, to_os: str, reason: str):
        ev = {
            "t": "os_transition",
            "to": to_os,
            "reason": reason,
            "chans": self.max_chans if to_os == "fuzix" else 1,
        }
        for s in list(self.channels.values()):
            await s.control(ev)



    def _ensure_net_poll(self):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self.net_proxy.has_active() and (self._net_task is None or self._net_task.done()):
            self._net_task = loop.create_task(self._net_poll_loop())

    async def _net_poll_loop(self):
        try:
            while not self._stop and self.mux_active and self.net_proxy.has_active():
                self.net_proxy.poll_io()
                await asyncio.sleep(0.01)
        except asyncio.CancelledError:
            return



class NetProxy:
    """Host-side TCP/UDP/DNS/TLS proxy over NEO-MUX Channel 5.

    Offloads blocking CONNECT, TLS_CONNECT, and RESOLVE calls to the asyncio
    executor when running inside the web server so TTY I/O never stalls, and
    falls back to synchronous execution when invoked from non-async tests.
    """

    def __init__(self, link: MuxController):
        self.link = link
        self.socks: dict[int, object] = {}
        self.listeners: dict[int, object] = {}
        self.rx_credit: dict[int, int] = {}
        self.pending_accept: dict[int, list[tuple[object, tuple[str, int]]]] = {}
        self._inflight: dict[int, object] = {}
        self._slot_gen: dict[int, int] = {}

    def has_active(self) -> bool:
        return bool(self.socks or self.listeners or self._inflight)

    def _bump_gen(self, slot: int) -> int:
        g = self._slot_gen.get(slot, 0) + 1
        self._slot_gen[slot] = g
        return g

    def _close_slot_objs(self, slot: int) -> None:
        self._bump_gen(slot)
        for d in (self.socks, self.listeners, self._inflight):
            s = d.pop(slot, None)
            if s:
                try:
                    s.close()
                except OSError:
                    pass
        self.rx_credit.pop(slot, None)
        q = self.pending_accept.pop(slot, None)
        if q:
            for conn, _ in q:
                try:
                    conn.close()
                except OSError:
                    pass

    def close_all(self) -> None:
        for slot in list(set(self.socks) | set(self.listeners) | set(self._inflight) | set(self.pending_accept)):
            self._close_slot_objs(slot)

    def _send_ev(self, ev: int, slot: int, arg0: int = 0, arg1: int = 0, payload: bytes = b"") -> None:
        pkt = bytes([ev & 0xFF, slot & 0xFF, arg0 & 0xFF, arg1 & 0xFF]) + payload[:60]
        self.link._enqueue_raw(mux_pack(MUX_DATA, MUX_NET_CHAN, pkt))

    @staticmethod
    def _map_exc(exc: BaseException) -> int:
        if isinstance(exc, ConnectionRefusedError):
            return 49
        if isinstance(exc, TimeoutError):
            return 48
        return 5

    def _run_maybe_async(self, slot: int, op: int, gen: int, work_fn, on_ok) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop is None:
            try:
                res = work_fn()
            except BaseException as exc:
                self._inflight.pop(slot, None)
                if self._slot_gen.get(slot, 0) == gen:
                    self._send_ev(0x81, slot, op, self._map_exc(exc))
                return
            self._inflight.pop(slot, None)
            if self._slot_gen.get(slot, 0) == gen:
                on_ok(res)
            return

        async def _runner():
            try:
                res = await loop.run_in_executor(None, work_fn)
            except BaseException as exc:
                self._inflight.pop(slot, None)
                if self._slot_gen.get(slot, 0) == gen and not self.link._stop and self.link.mux_active:
                    self._send_ev(0x81, slot, op, self._map_exc(exc))
                return
            self._inflight.pop(slot, None)
            if self._slot_gen.get(slot, 0) != gen or self.link._stop or not self.link.mux_active:
                if hasattr(res, "close"):
                    try:
                        res.close()
                    except OSError:
                        pass
                return
            on_ok(res)
            self.link._ensure_net_poll()

        loop.create_task(_runner())

    def handle_frame(self, pl: bytes) -> None:
        import select, socket, ssl, struct
        if len(pl) < 4:
            return
        op, slot, arg0, arg1 = pl[0], pl[1], pl[2], pl[3]
        body = pl[4:]
        try:
            if op == 0x01:  # OPEN
                self._close_slot_objs(slot)
                sock_type = socket.SOCK_DGRAM if arg0 == 2 else socket.SOCK_STREAM
                s = socket.socket(socket.AF_INET, sock_type)
                s.setblocking(False)
                self.socks[slot] = s
                self.rx_credit[slot] = NET_RX_WINDOW
                self._send_ev(0x81, slot, op, 0)
            elif op == 0x02:  # CLOSE
                self._close_slot_objs(slot)
            elif op == 0x03 and len(body) >= 6:  # CONNECT
                ip = socket.inet_ntoa(body[:4])
                port = struct.unpack("!H", body[4:6])[0]
                s = self.socks.pop(slot)
                gen = self._slot_gen.get(slot, 0)
                self._inflight[slot] = s

                def _do_connect():
                    s.setblocking(True)
                    s.settimeout(10.0)
                    s.connect((ip, port))
                    s.setblocking(False)
                    return s

                def _ok_connect(sock_obj):
                    self.socks[slot] = sock_obj
                    self._send_ev(0x81, slot, op, 0)

                self._run_maybe_async(slot, op, gen, _do_connect, _ok_connect)
            elif op == 0x04 and len(body) >= 7:  # TLS_CONNECT
                ip = socket.inet_ntoa(body[:4])
                port = struct.unpack("!H", body[4:6])[0]
                sni_len = body[6]
                sni = body[7:7 + sni_len].decode("ascii", errors="ignore") or ip
                old = self.socks.pop(slot, None)
                if old:
                    try:
                        old.close()
                    except OSError:
                        pass
                gen = self._slot_gen.get(slot, 0)
                raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                self._inflight[slot] = raw

                def _do_tls():
                    raw.settimeout(10.0)
                    raw.connect((ip, port))
                    cafile = os.environ.get("NEO_TERM_TEST_CA")
                    ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()
                    tls = ctx.wrap_socket(raw, server_hostname=sni)
                    tls.setblocking(False)
                    return tls

                def _ok_tls(tls_obj):
                    self.socks[slot] = tls_obj
                    self.rx_credit[slot] = NET_RX_WINDOW
                    self._send_ev(0x81, slot, op, 0)

                self._run_maybe_async(slot, op, gen, _do_tls, _ok_tls)
            elif op == 0x05 and len(body) >= 6:  # BIND
                ip = socket.inet_ntoa(body[:4])
                port = struct.unpack("!H", body[4:6])[0]
                s = self.socks[slot]
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((ip, port))
                self._send_ev(0x81, slot, op, 0)
            elif op == 0x06:  # LISTEN
                s = self.socks.pop(slot)
                s.listen(max(1, arg0))
                self.listeners[slot] = s
                self.pending_accept[slot] = []
                self._send_ev(0x81, slot, op, 0)
            elif op == 0x07:  # ACCEPT
                child = arg0
                q = self.pending_accept.get(slot) or []
                if not q:
                    self._send_ev(0x81, slot, op, 4)
                    return
                conn, addr = q.pop(0)
                conn.setblocking(False)
                self._close_slot_objs(child)
                self.socks[child] = conn
                self.rx_credit[child] = NET_RX_WINDOW
                peer = socket.inet_aton(addr[0]) + struct.pack("!H", addr[1])
                self._send_ev(0x81, slot, op, 0, peer)
            elif op == 0x08:  # SEND (strictly ordered per slot)
                s = self.socks[slot]
                mv = memoryview(body)
                sent = 0
                while sent < len(mv):
                    try:
                        n = s.send(mv[sent:])
                        if n <= 0:
                            break
                        sent += n
                    except (BlockingIOError, ssl.SSLWantWriteError):
                        select.select([], [s], [], 0.05)
                    except ssl.SSLWantReadError:
                        select.select([s], [], [], 0.05)
                self._send_ev(0x86, slot, 0, 0, struct.pack("<H", len(body)))
            elif op == 0x09 and len(body) >= 7:  # SENDTO
                ip = socket.inet_ntoa(body[:4])
                port = struct.unpack("!H", body[4:6])[0]
                dlen = body[6]
                self.socks[slot].sendto(body[7:7 + dlen], (ip, port))
            elif op == 0x0A:  # RESOLVE
                host = body.split(b"\x00", 1)[0].decode("ascii", errors="ignore")
                gen = self._slot_gen.get(slot, 0)
                self._inflight[slot] = object()

                def _do_resolve():
                    ip_s = socket.gethostbyname(host)
                    return socket.inet_aton(ip_s)

                def _ok_resolve(ip_bytes):
                    self._send_ev(0x81, slot, op, 0, ip_bytes)

                self._run_maybe_async(slot, op, gen, _do_resolve, _ok_resolve)
            elif op == 0x0B and len(body) >= 2:  # CREDIT (65816 RX freed)
                add_b = struct.unpack("<H", body[:2])[0]
                self.rx_credit[slot] = min(NET_RX_WINDOW, self.rx_credit.get(slot, 0) + add_b)
        except BaseException as exc:
            self._send_ev(0x81, slot, op, self._map_exc(exc))

    def poll_io(self) -> None:
        import socket, ssl, struct
        for slot, srv in list(self.listeners.items()):
            try:
                conn, addr = srv.accept()
                self.pending_accept.setdefault(slot, []).append((conn, addr))
                self._send_ev(0x85, slot)
            except BlockingIOError:
                pass
            except OSError:
                pass
        for slot, s in list(self.socks.items()):
            if slot in self._inflight:
                continue
            cred = self.rx_credit.get(slot, NET_RX_WINDOW)
            if cred <= 0:
                continue
            try:
                if getattr(s, "type", socket.SOCK_STREAM) == socket.SOCK_DGRAM:
                    data, addr = s.recvfrom(min(54, cred))
                    if data:
                        hdr = socket.inet_aton(addr[0]) + struct.pack("!H", addr[1])
                        self.rx_credit[slot] = max(0, cred - len(hdr) - len(data))
                        self._send_ev(0x83, slot, 0, 0, hdr + data)
                else:
                    data = s.recv(min(60, cred))
                    if data == b"":
                        self.socks.pop(slot, None)
                        self._send_ev(0x84, slot, 0, 0)
                    elif data:
                        self.rx_credit[slot] = max(0, cred - len(data))
                        self._send_ev(0x82, slot, 0, 0, data)
            except (BlockingIOError, socket.timeout, ssl.SSLWantReadError, ssl.SSLWantWriteError):
                pass
            except ssl.SSLZeroReturnError:
                self.socks.pop(slot, None)
                self._send_ev(0x84, slot, 0, 0)
            except ConnectionResetError:
                self.socks.pop(slot, None)
                self._send_ev(0x84, slot, 0, 54)
            except OSError:
                pass


class MuxChannelTransport:
    """Per-session transport attached to a single NEO-MUX channel (1..4)."""

    def __init__(self, session: Session, link: MuxController, chan: int):
        self.s = session
        self.link = link
        self.chan = chan

    async def start(self):
        self.link.attach(self.chan, self.s)
        if not self.link.connected and not self.link._io_task:
            await self.link.start()
        else:
            self.s.alive = self.link.connected
            self.s.serial_err = self.link.err
        if self.link.mux_active and self.chan >= 2:
            await self.link.send_open(self.chan, self.s.cols, self.s.rows)

    async def reconnect(self):
        await self.link.reconnect()

    async def write(self, data: bytes):
        await self.link.send_data(self.chan, data)

    async def resize(self, c: int, r: int):
        await self.link.send_resize(self.chan, c, r)

    async def send_break(self):
        await self.link.send_break(self.chan)

    async def stop(self):
        self.link.detach(self.chan)
        if not self.link.channels:
            await self.link.stop(send_bye=True)
            if self.s.mgr.link is self.link:
                self.s.mgr.link = None


class Manager:
    def __init__(self):
        self.sessions: dict[str, Session] = {}
        self.counter = 0
        self.sync = False
        self.link: MuxController | None = None

    @property
    def serial_busy(self) -> bool:
        if not self.link:
            return False
        if not self.link.mux_active:
            return len(self.link.channels) >= 1
        return len(self.link.channels) >= self.link.max_chans

    async def create(self, mode, name, port=None, baud=115200):
        self.counter += 1
        sid = os.urandom(3).hex()
        if mode == "serial":
            if self.link is None:
                if not port:
                    raise web.HTTPBadRequest(text="port required")
                self.link = MuxController(self, port, int(baud))
            else:
                if not self.link.mux_active and len(self.link.channels) >= 1:
                    raise web.HTTPConflict(
                        text="Link is in RAW mode (1 session). Boot FUZIX or click MUX to open channels 2-4."
                    )
                port = self.link.port
                baud = self.link.baud
            chan = self.link.alloc_channel()
            if chan is None:
                raise web.HTTPConflict(text=f"All {self.link.max_chans} NEO-MUX channels are in use")
            name = name or f"TTY {chan}"
            s = Session(self, sid, name, mode)
            s.port, s.baud, s.chan = port, int(baud), chan
            s.transport = MuxChannelTransport(s, self.link, chan)
        else:
            name = name or f"TTY {self.counter}"
            s = Session(self, sid, name, mode)
            s.port, s.baud = port, int(baud)
            if mode == "shell":
                s.transport = PtyTransport(s)
            else:
                raise web.HTTPBadRequest(text="bad mode (expected 'serial' or 'shell')")

        self.sessions[sid] = s
        try:
            await s.transport.start()
        except Exception as e:
            if mode == "serial":
                s.alive = False
                s.serial_err = str(e)
            else:
                del self.sessions[sid]
                raise web.HTTPBadRequest(text=str(e))
        self._save()
        return s

    async def destroy(self, sid):
        s = self.sessions.pop(sid, None)
        if s:
            await s.stop()
        self._save()

    async def route_input(self, origin: Session, data: bytes):
        if self.sync:
            targets = [s for s in self.sessions.values()
                       if s is origin or not s.is_sync_protected()]
        else:
            targets = [origin]
        for s in targets:
            if s.alive and s.transport:
                s.tx += len(data)
                try:
                    await s.transport.write(data)
                except Exception:
                    s.mark_dead()

    async def status_loop(self):
        while True:
            await asyncio.sleep(1.0)
            for s in list(self.sessions.values()):
                if s.clients:
                    await s.control({
                        "t": "status", "alive": s.alive,
                        "rx": s.rx, "tx": s.tx, "clients": len(s.clients),
                        "chan": s.chan,
                        "link_mode": ("mux" if (self.link and self.link.mux_active) else "raw")
                                     if s.mode == "serial" else "none",
                    })

    def link_meta(self):
        if not self.link:
            return {"ok": False, "mode": "none", "os_mode": "offline", "port": None, "chans": 0, "used": 0, "err": ""}
        os_mode = "fuzix" if self.link.mux_active else ("monitor" if self.link.connected else "offline")
        return {
            "ok": self.link.connected,
            "mode": "mux" if self.link.mux_active else "raw",
            "os_mode": os_mode,
            "port": self.link.port,
            "chans": self.link.max_chans if self.link.mux_active else 1,
            "used": len(self.link.channels),
            "err": self.link.err,
        }

    def _save(self):
        try:
            data = {
                "sync": self.sync,
                "sessions": [
                    {"name": s.name, "mode": s.mode, "port": s.port, "baud": s.baud}
                    for s in self.sessions.values()
                    if not (s.mode == "serial" and s.chan and s.chan > 1)
                ],
            }
            with open(SESSIONS_FILE, "w") as f:
                json.dump(data, f, indent=1)
        except Exception:
            pass

    def _load(self):
        try:
            with open(SESSIONS_FILE) as f:
                data = json.load(f)
            self.sync = bool(data.get("sync"))
            return data.get("sessions", [])
        except Exception:
            return []


# ---------------------------------------------------------------------------
#  HTTP / WebSocket handlers
# ---------------------------------------------------------------------------
async def h_index(req):
    html = INDEX_HTML
    if (os.path.isfile(os.path.join(STATIC_DIR, "xterm.min.js")) and
            os.path.isfile(os.path.join(STATIC_DIR, "xterm.min.css"))):
        html = html.replace(
            "https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.min.css",
            "/static/xterm.min.css",
        ).replace(
            "https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.min.js",
            "/static/xterm.min.js",
        )
    return web.Response(text=html, content_type="text/html")

async def h_state(req):
    m = req.app["mgr"]
    aip = req.app.get("ai_proxy")
    return web.json_response({
        "sessions": [s.meta() for s in m.sessions.values()],
        "sync": m.sync,
        "serial_busy": m.serial_busy,
        "link": m.link_meta(),
        "ai": aip.public_status() if aip else None,
        "uptime": int(time.time() - START),
        "version": VERSION,
    })

async def h_create(req):
    body = await req.json()
    s = await req.app["mgr"].create(
        body.get("mode", "shell"),
        body.get("name", "").strip(),
        body.get("port"),
        body.get("baud", 115200),
    )
    return web.json_response(s.meta())

async def h_delete(req):
    await req.app["mgr"].destroy(req.match_info["sid"])
    return web.json_response({"ok": True})

async def h_rename(req):
    s = req.app["mgr"].sessions.get(req.match_info["sid"])
    if not s:
        raise web.HTTPNotFound()
    s.name = (await req.json()).get("name", s.name)[:24]
    await s.control({"t": "meta", "name": s.name})
    req.app["mgr"]._save()
    return web.json_response(s.meta())

async def h_sync(req):
    req.app["mgr"].sync = bool((await req.json()).get("on"))
    req.app["mgr"]._save()
    return web.json_response({"sync": req.app["mgr"].sync})

async def h_mux(req):
    m = req.app["mgr"]
    if not m.link:
        raise web.HTTPBadRequest(text="no active serial link")
    body = await req.json()
    act = body.get("action")
    if act == "connect":
        await m.link.connect_mux()
    elif act == "disconnect":
        await m.link.disconnect_mux()
    return web.json_response(m.link_meta())

async def h_ports(req):
    try:
        from serial.tools.list_ports import comports
        ports = [{"device": p.device, "desc": p.description} for p in comports()]
    except Exception:
        ports = []
    return web.json_response(ports)

async def h_ai_get(req):
    aip = req.app.get("ai_proxy")
    if not aip:
        return web.json_response({"running": False, "needs_key": False})
    return web.json_response(aip.public_status())

async def h_ai_set(req):
    aip = req.app.get("ai_proxy")
    if not aip:
        raise web.HTTPBadRequest(text="AI proxy is disabled")
    body = await req.json()
    status = aip.update_config(body, persist=bool(body.get("persist", True)))
    return web.json_response(status)

async def h_ws(req):
    s = req.app["mgr"].sessions.get(req.match_info["sid"])
    if not s:
        raise web.HTTPNotFound()
    ws = web.WebSocketResponse(heartbeat=20)
    await ws.prepare(req)
    s.clients.add(ws)
    await ws.send_str(json.dumps({"t": "hello", **s.meta(), "cols": s.cols, "rows": s.rows}))
    if s.replay:
        await ws.send_bytes(b"".join(s.replay))
    try:
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.BINARY:
                await req.app["mgr"].route_input(s, msg.data)
            elif msg.type == aiohttp.WSMsgType.TEXT:
                try:
                    obj = json.loads(msg.data)
                except ValueError:
                    continue
                t = obj.get("t")
                if t == "resize":
                    s.cols, s.rows = int(obj["cols"]), int(obj["rows"])
                    if s.transport:
                        try:
                            await s.transport.resize(s.cols, s.rows)
                        except Exception:
                            pass
                elif t == "ping":
                    await ws.send_str(json.dumps({"t": "pong", "ms": obj.get("ms")}))
                elif t == "reconnect":
                    if s.mode == "serial" and s.transport:
                        await s.transport.reconnect()
                elif t == "break":
                    if s.mode == "serial" and s.transport:
                        await s.transport.send_break()
                elif t == "mux_connect" and req.app["mgr"].link:
                    await req.app["mgr"].link.connect_mux()
                elif t == "mux_disconnect" and req.app["mgr"].link:
                    await req.app["mgr"].link.disconnect_mux()
    finally:
        s.clients.discard(ws)
    return ws

# ---------------------------------------------------------------------------
#  Frontend — single embedded page
# ---------------------------------------------------------------------------
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AIM-65 NEO · Terminal Concentrator</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='6' fill='%230a0d12'/><rect x='6' y='10' width='20' height='12' rx='2' fill='%23ffb454'/></svg>">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=Space+Grotesk:wght@500;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.min.css">
<script src="https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.min.js"></script>
<style>
:root{
  --bg:#0a0d12; --bg2:#0d1118; --panel:#10161f; --panel2:#131b26;
  --line:rgba(255,255,255,.07); --line2:rgba(255,255,255,.12);
  --txt:#d9e0ea; --dim:#8b96a6; --faint:#5c6675;
  --acc:#57e389; --acc2:#2fbf71; --amber:#ffb454; --red:#ff5340; --green:#69db7c; --cyan:#5cd6ff;
  --mono:'IBM Plex Mono',ui-monospace,Menlo,monospace;
  --sans:'Space Grotesk',Inter,system-ui,sans-serif;
}
*{box-sizing:border-box;margin:0;padding:0}
html,body{height:100%}
body{background:var(--bg);color:var(--txt);font-family:var(--sans);overflow:hidden;
  display:flex;flex-direction:column}
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
  background:
    radial-gradient(1200px 600px at 70% -10%,rgba(87,227,137,.05),transparent 60%),
    linear-gradient(rgba(255,255,255,.025) 1px,transparent 1px),
    linear-gradient(90deg,rgba(255,255,255,.025) 1px,transparent 1px);
  background-size:auto,44px 44px,44px 44px}
.micro{font-family:var(--mono);font-size:10px;letter-spacing:.22em;
  text-transform:uppercase;color:var(--dim)}
button{font-family:var(--mono);cursor:pointer;background:none;border:none;color:var(--txt)}

/* ---------- header ---------- */
header{position:relative;z-index:2;display:flex;align-items:center;gap:18px;
  padding:12px 20px;border-bottom:1px solid var(--line);background:rgba(13,17,24,.85);}
.brand{display:flex;align-items:baseline;gap:10px;font-weight:700;font-size:19px;letter-spacing:.02em}
.brand .chip{font-family:var(--mono);font-size:11px;font-weight:600;color:#0a0d12;
  background:var(--acc);padding:3px 8px;border-radius:4px;letter-spacing:.14em;
  box-shadow:0 0 18px rgba(87,227,137,.35)}
.brand em{font-style:normal;font-weight:500;font-size:13px;color:var(--dim)}
.tag{margin-left:4px}
header .right{margin-left:auto;display:flex;align-items:center;gap:14px}
.pill{display:flex;align-items:center;gap:7px;font-family:var(--mono);font-size:11px;
  letter-spacing:.12em;padding:5px 12px;border:1px solid var(--line2);border-radius:99px;color:var(--dim)}
.pill .dot{width:7px;height:7px;border-radius:50%;background:var(--green);
  box-shadow:0 0 8px var(--green);}.pill.off .dot{background:var(--red);box-shadow:0 0 8px var(--red)}
.ospill{display:none;align-items:center;gap:8px;font-family:var(--mono);font-size:11px;
  font-weight:600;letter-spacing:.12em;padding:5px 12px;border-radius:99px;border:1px solid var(--line2)}
.ospill.fuzix{display:flex;color:#0a0d12;background:var(--acc);border-color:var(--acc);
  box-shadow:0 0 16px rgba(87,227,137,.28)}
.ospill.monitor{display:flex;color:var(--amber);background:rgba(255,180,84,.12);
  border-color:rgba(255,180,84,.55);box-shadow:0 0 14px rgba(255,180,84,.14)}
.ospill.offline{display:flex;color:var(--red);background:rgba(255,83,64,.10);border-color:rgba(255,83,64,.4)}
.ospill .osdot{width:7px;height:7px;border-radius:50%;background:currentColor}
#toast{position:fixed;top:64px;left:50%;transform:translateX(-50%) translateY(-10px);z-index:60;
  opacity:0;pointer-events:none;transition:opacity .22s,transform .22s;font-family:var(--mono);
  font-size:12px;letter-spacing:.06em;padding:10px 18px;border-radius:10px;border:1px solid var(--line2);
  background:rgba(16,22,31,.96);box-shadow:0 12px 36px rgba(0,0,0,.6);max-width:92vw;text-align:center}
#toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
#toast.fuzix{border-color:var(--acc);color:var(--acc)}
#toast.monitor{border-color:var(--amber);color:var(--amber)}
@keyframes pulse{50%{opacity:.45}}
#clock{font-family:var(--mono);font-size:12px;color:var(--acc);letter-spacing:.1em}

/* ---------- toolbar ---------- */
#toolbar{position:relative;z-index:2;display:flex;align-items:stretch;gap:10px;
  padding:8px 16px;border-bottom:1px solid var(--line);background:var(--bg2)}
#tabs{display:flex;gap:6px;overflow-x:auto;flex:1;scrollbar-width:none}
#tabs::-webkit-scrollbar{display:none}
.tab{display:flex;align-items:center;gap:8px;padding:7px 12px;border-radius:8px;
  border:1px solid transparent;font-family:var(--mono);font-size:12px;color:var(--dim);
  white-space:nowrap;transition:all .15s}
.tab:hover{background:var(--panel);color:var(--txt);transform:translateY(-1px)}
.tab.active{background:var(--panel2);border-color:var(--line2);color:var(--txt);
  box-shadow:inset 0 -2px 0 var(--acc)}
.tab .dot{width:6px;height:6px;border-radius:50%;background:var(--green)}
.tab.dead .dot{background:var(--red)}
.tab .mode{font-size:9px;letter-spacing:.14em;color:var(--faint)}
.tab .x{color:var(--faint);padding:0 2px;border-radius:4px;font-size:13px}
.tab .x:hover{color:var(--red);background:rgba(255,83,64,.12)}
#newbtn{padding:7px 14px;border-radius:8px;border:1px dashed var(--line2);
  color:var(--acc);font-size:13px;transition:all .15s}
#newbtn:hover{border-color:var(--acc);background:rgba(87,227,137,.08)}
.tools{display:flex;align-items:center;gap:8px}
.seg{display:flex;border:1px solid var(--line2);border-radius:8px;overflow:hidden}
.seg button{padding:7px 11px;font-size:12px;color:var(--dim);border-right:1px solid var(--line)}
.seg button:last-child{border-right:none}
.seg button.on{background:var(--panel2);color:var(--acc)}
.tbtn{padding:7px 12px;border:1px solid var(--line2);border-radius:8px;font-size:11px;
  letter-spacing:.12em;color:var(--dim);transition:all .15s}
.tbtn:hover{color:var(--txt);border-color:var(--acc)}
.tbtn.on{color:#0a0d12;background:var(--acc);border-color:var(--acc);font-weight:600;
  box-shadow:0 0 14px rgba(87,227,137,.3)}

/* ---------- stage / panes ---------- */
#stage{position:relative;z-index:1;flex:1;display:grid;gap:10px;padding:12px 16px;min-height:0}
#stage.tabs{grid-template-columns:1fr}
#stage.split{grid-template-columns:1fr 1fr}
#stage.grid{grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr}
.pane{display:flex;flex-direction:column;min-height:0;min-width:0;border-radius:12px;
  border:1px solid var(--line);background:var(--panel);overflow:hidden;
  transition:border-color .2s, box-shadow .2s}
.pane.focus{border-color:rgba(87,227,137,.55);
  box-shadow:0 0 0 1px rgba(87,227,137,.25),0 8px 40px rgba(0,0,0,.5)}
body.sync-on .pane{border-color:rgba(47,191,113,.4)}
.pane-head{display:flex;align-items:center;gap:10px;padding:8px 12px;
  border-bottom:1px solid var(--line);background:var(--panel2)}
.pane-head .dot{width:7px;height:7px;border-radius:50%;background:var(--green);
  box-shadow:0 0 7px var(--green)}
.pane.dead .pane-head .dot{background:var(--red);box-shadow:0 0 7px var(--red)}
.pane-head .name{font-family:var(--mono);font-size:12px;font-weight:600;letter-spacing:.06em}
.pane-head .name input{background:var(--bg);border:1px solid var(--acc);color:var(--txt);
  font:inherit;width:110px;padding:1px 5px;border-radius:4px;outline:none}
.pane-head .badge{font-family:var(--mono);font-size:9px;letter-spacing:.18em;
  color:var(--acc);border:1px solid rgba(87,227,137,.35);padding:2px 7px;border-radius:4px}
.pane.raw-os .pane-head .badge{color:var(--amber);border-color:rgba(255,180,84,.55);background:rgba(255,180,84,.08)}
.pane.parked .pane-head .badge{color:var(--amber);border-color:rgba(255,180,84,.4)}
.pane.dead .pane-head .badge{color:var(--red);border-color:rgba(255,83,64,.4)}
.parked-overlay{display:none;position:absolute;inset:0;z-index:10;background:rgba(10,13,18,.84);
  backdrop-filter:blur(2px);flex-direction:column;align-items:center;justify-content:center;
  text-align:center;padding:24px;gap:10px}
.pane.parked .parked-overlay{display:flex}
.parked-overlay .po-title{font-family:var(--mono);font-size:13px;font-weight:600;
  letter-spacing:.14em;color:var(--amber)}
.parked-overlay .po-desc{font-size:13px;color:var(--dim);max-width:360px;line-height:1.55}
.pane-head .stats{margin-left:auto;font-family:var(--mono);font-size:10px;color:var(--faint);
  letter-spacing:.08em}
.pane-head .act{color:var(--faint);font-size:13px;padding:2px 6px;border-radius:5px}
.pane-head .act:hover{color:var(--txt);background:rgba(255,255,255,.06)}
.pane-head .act.close:hover{color:var(--red);background:rgba(255,83,64,.12)}
.pane-head .act.copy,.pane-head .act.paste{font-size:9px;letter-spacing:.14em}
.tab.activity{box-shadow:inset 0 -2px 0 var(--cyan)}
.pane.activity{box-shadow:0 0 0 1px rgba(92,214,255,.35),0 0 16px rgba(92,214,255,.10)}
.term-body{flex:1;min-height:0;padding:8px 4px 4px 10px;position:relative}
body.crt .term-body::after{content:"";position:absolute;inset:0;pointer-events:none;
  background:repeating-linear-gradient(0deg,rgba(0,0,0,.16) 0 1px,transparent 1px 3px);
  mix-blend-mode:multiply}
.term-body .xterm{height:100%}

/* ---------- empty hero ---------- */
#hero{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;
  justify-content:center;gap:18px;text-align:center;padding:20px}
#hero h1{font-size:clamp(26px,4vw,44px);font-weight:700;letter-spacing:-.01em;
  background:linear-gradient(120deg,var(--txt) 40%,var(--acc));
  -webkit-background-clip:text;background-clip:text;color:transparent}
#hero p{color:var(--dim);max-width:520px;line-height:1.6;font-size:15px}
#hero .row{display:flex;gap:12px;margin-top:8px}
.big{padding:12px 22px;border-radius:10px;font-size:13px;letter-spacing:.1em;transition:all .15s}
.big.primary{background:var(--acc);color:#0a0d12;font-weight:600;
  box-shadow:0 0 24px rgba(87,227,137,.3)}
.big.primary:hover{background:var(--acc2);transform:translateY(-2px)}
.big.ghost{border:1px solid var(--line2);color:var(--txt)}
.big.ghost:hover{border-color:var(--acc);color:var(--acc)}

/* ---------- status bar ---------- */
#statusbar{position:relative;z-index:2;display:flex;align-items:center;gap:20px;
  padding:7px 20px;border-top:1px solid var(--line);background:var(--bg2);
  font-family:var(--mono);font-size:10.5px;letter-spacing:.12em;color:var(--faint)}
#statusbar b{color:var(--dim);font-weight:400}
#statusbar .acc{color:var(--acc)}
#statusbar .grow{flex:1}
#sb-sync{display:none;color:var(--acc2)}
body.sync-on #sb-sync{display:inline}

/* ---------- modals ---------- */
.modal{position:fixed;inset:0;z-index:50;display:none;align-items:center;justify-content:center;
  background:rgba(5,7,10,.7);}.modal.open{display:flex}
.card{width:min(560px,92vw);background:var(--panel);border:1px solid var(--line2);
  border-radius:16px;padding:26px 28px;box-shadow:0 30px 80px rgba(0,0,0,.6);
  animation:pop .18s ease-out}
@keyframes pop{from{transform:scale(.96);opacity:0}}
.card h2{font-size:20px;margin:6px 0 18px}
.field{margin-bottom:16px}
.field label{display:block;margin-bottom:7px}
.field input[type=text],.field input[type=password],.field select{width:100%;background:var(--bg);color:var(--txt);
  border:1px solid var(--line2);border-radius:8px;padding:9px 12px;font-family:var(--mono);
  font-size:13px;outline:none}
.field input:focus,.field select:focus{border-color:var(--acc)}
.modecards{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.modecard{border:1px solid var(--line2);border-radius:10px;padding:13px;cursor:pointer;
  transition:all .15s}
.modecard:hover{border-color:var(--dim)}
.modecard.sel{border-color:var(--acc);background:rgba(87,227,137,.07);
  box-shadow:0 0 0 1px rgba(87,227,137,.3)}
.modecard .t{font-family:var(--mono);font-size:12px;font-weight:600;letter-spacing:.14em;
  color:var(--acc);margin-bottom:6px}
.modecard .d{font-size:11.5px;color:var(--dim);line-height:1.45}
.card .row{display:flex;gap:10px;justify-content:flex-end;margin-top:22px}
.themecards{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}
.themecard{border:1px solid var(--line2);border-radius:10px;padding:12px;cursor:pointer;text-align:center}
.themecard.sel{border-color:var(--acc);box-shadow:0 0 0 1px rgba(87,227,137,.3)}
.themecard .swatch{font-family:var(--mono);font-size:15px;padding:8px;border-radius:6px;
  background:var(--bg);margin-bottom:8px}
.themecard .n{font-family:var(--mono);font-size:10px;letter-spacing:.16em;color:var(--dim)}
.toggle{display:flex;align-items:center;justify-content:space-between;padding:9px 0;
  border-bottom:1px solid var(--line);font-size:13px;color:var(--dim)}
.toggle input{accent-color:var(--acc);width:16px;height:16px}
input[type=range]{accent-color:var(--acc);width:100%}
#cdnwarn{display:none;position:fixed;top:0;left:0;right:0;z-index:99;background:var(--red);
  color:#fff;font-family:var(--mono);font-size:12px;padding:8px;text-align:center}
#aibtn.warn{border-color:#ffb454;color:#ffb454;background:rgba(255,180,84,.12)}
#aibtn.ok{border-color:rgba(87,227,137,.45);color:var(--acc)}
#m-ai .ai-note{font-size:12px;color:var(--dim);line-height:1.5;margin-top:6px}
#m-ai .ai-note a{color:var(--acc);text-decoration:none}
#m-ai .ai-note a:hover{text-decoration:underline}
#m-ai .ai-banner{display:none;margin-bottom:14px;padding:10px 12px;border-radius:8px;
  border:1px solid rgba(255,180,84,.55);background:rgba(255,180,84,.1);color:#ffd294;font-size:12.5px}
#m-ai .ai-btn{font-family:var(--mono);font-size:11.5px;letter-spacing:.08em;padding:9px 15px;
  border-radius:8px;border:1px solid var(--line2);background:var(--bg);color:var(--txt);cursor:pointer}
#m-ai .ai-btn:hover{border-color:var(--acc);color:var(--acc)}
#m-ai .ai-btn.pri{background:var(--acc);color:#04140b;border-color:var(--acc);font-weight:700}
#m-ai .ai-btn.pri:hover{filter:brightness(1.08);color:#04140b}
</style>
</head>
<body class="crt">
<div id="cdnwarn">xterm.js failed to load from CDN — check network or vendor the files locally.</div>

<div id="toast"></div>
<header>
  <div class="brand"><span class="chip">NEO</span>AIM-65 NEO<em>Terminal Concentrator</em></div>
  <span class="micro tag">Est. 1978 · Reborn NEO</span>
  <div class="right">
    <div class="ospill" id="ospill" title="Active AIM-65 NEO operating system mode (Monitor/SD-DOS and FUZIX are mutually exclusive)"><span class="osdot"></span><span id="ostext">MONITOR / SD-DOS · RAW</span></div>
    <button class="tbtn" id="muxbtn" style="display:none" title="Manually switch between FUZIX NEO-MUX v1 and Monitor/SD-DOS RAW mode">ATTACH MUX</button>
    <button class="tbtn" id="aibtn" style="display:none" title="Configure AI Proxy (OpenRouter key or local Ollama) for FUZIX /bin/ai">AI</button>
    <div class="pill" id="linkpill"><span class="dot"></span><span id="linktext">LINK</span></div>
    <span id="clock">--:--:--</span>
  </div>
</header>

<div id="toolbar">
  <div id="tabs"></div>
  <button id="muxnewbtn" class="tbtn" style="display:none;margin-right:4px" title="Open next FUZIX NEO-MUX TTY channel (TTY2-4)">+ FUZIX TTY</button>
  <button id="newbtn" title="New session (Ctrl+Alt+T)">+ NEW</button>
  <div class="tools">
    <div class="seg" id="layoutseg">
      <button data-l="tabs" title="Single view">▭</button>
      <button data-l="split" title="Split (2)">◫</button>
      <button data-l="grid" title="Grid (4)">⊞</button>
    </div>
    <button class="tbtn" id="syncbtn" title="Broadcast keys to all sessions (Ctrl+Alt+B)">SYNC</button>
    <button class="tbtn" id="themebtn" title="Cycle phosphor theme">◐</button>
    <button class="tbtn" id="setbtn" title="Settings">⚙</button>
  </div>
</div>

<div id="stage" class="tabs">
  <div id="hero">
    <span class="micro">Terminal Concentrator · Multi-Session TTY</span>
    <h1>Nothing between you<br>and the silicon.</h1>
    <p>Each session is an independent TTY. Open several, arrange them side by side,
       and walk the machine at your own pace — down to a single step.</p>
    <div class="row">
      <button class="big primary" onclick="openNew('serial')">CONNECT NEO SERIAL →</button>
      <button class="big ghost" onclick="quickCreate('shell')">LOCAL MAC SHELL</button>
    </div>
  </div>
</div>

<div id="statusbar">
  <span>MODE <b id="sb-mode">—</b></span>
  <span>Σ RX <b class="acc" id="sb-rx">0</b></span>
  <span>Σ TX <b class="acc" id="sb-tx">0</b></span>
  <span><b id="sb-sess">0 SESS</b></span>
  <span id="sb-sync">⚠ SYNC BROADCAST</span>
  <span class="grow"></span>
  <span>RTT <b id="sb-rtt">—</b></span>
  <span>UP <b id="sb-up">0s</b></span>
  <span class="acc" id="sb-ver"></span>
</div>

<!-- ai proxy settings modal -->
<div class="modal" id="m-ai"><div class="card" style="max-width:520px">
  <span class="micro">FUZIX /bin/ai · Host Proxy (127.0.0.1:<span id="ai-port-lbl">8799</span>)</span>
  <h2>AI Backend &amp; API Key</h2>
  <div class="ai-banner" id="ai-banner"></div>
  <div class="field"><label class="micro">Provider</label>
    <select id="ai-provider">
      <option value="openrouter">OpenRouter — Free open-source models (openrouter/free)</option>
      <option value="ollama">Ollama — Local offline models on this computer</option>
      <option value="openai">OpenAI-Compatible — Groq, Cerebras, OpenAI, etc.</option>
    </select>
  </div>
  <div id="ai-grp-openrouter">
    <div class="field"><label class="micro">OpenRouter API Key <span id="ai-or-hint" style="color:var(--acc)"></span></label>
      <input type="password" id="ai-or-key" placeholder="sk-or-v1-... (leave blank to keep saved key)" autocomplete="off">
      <div class="ai-note">Need a free key (no credit card)? Get one at <a href="https://openrouter.ai/keys" target="_blank" rel="noopener noreferrer">openrouter.ai/keys ↗</a></div>
    </div>
    <div class="field"><label class="micro">OpenRouter Model</label>
      <input type="text" id="ai-or-model" value="openrouter/free" placeholder="openrouter/free">
    </div>
  </div>
  <div id="ai-grp-ollama" style="display:none">
    <div class="field"><label class="micro">Ollama Host URL</label>
      <input type="text" id="ai-ol-host" value="http://127.0.0.1:11434">
    </div>
    <div class="field"><label class="micro">Ollama Model</label>
      <input type="text" id="ai-ol-model" value="qwen2.5-coder:7b">
    </div>
  </div>
  <div id="ai-grp-openai" style="display:none">
    <div class="field"><label class="micro">Base URL</label>
      <input type="text" id="ai-oa-url" value="https://api.openai.com/v1">
    </div>
    <div class="field"><label class="micro">API Key <span id="ai-oa-hint" style="color:var(--acc)"></span></label>
      <input type="password" id="ai-oa-key" placeholder="sk-... (leave blank to keep saved key)" autocomplete="off">
    </div>
    <div class="field"><label class="micro">Model</label>
      <input type="text" id="ai-oa-model" value="gpt-4o-mini">
    </div>
  </div>
  <div class="ai-note">Keys are saved host-only in <code id="ai-env-path">~/.aim65_ai.env</code> (chmod 0600) and never touch the FUZIX SD card.</div>
  <div class="row">
    <button class="ai-btn" id="ai-use-ollama" type="button">Use Local Ollama</button>
    <button class="ai-btn" id="ai-cancel" type="button">Skip for now</button>
    <button class="ai-btn pri" id="ai-save" type="button">Save &amp; Activate</button>
  </div>
</div></div>

<!-- new session modal -->
<div class="modal" id="m-new"><div class="card">
  <span class="micro">Sessions</span><h2>Open a new TTY</h2>
  <div class="field"><label class="micro">Name</label>
    <input type="text" id="n-name" placeholder="TTY n" maxlength="24"></div>
  <div class="field"><label class="micro">Transport</label>
    <div class="modecards">
      <div class="modecard sel" data-m="serial"><div class="t">SERIAL (AIM-65 NEO)</div>
        <div class="d">USB-UART or simulator link. Runs either Monitor/SD-DOS (RAW, 1 console) or FUZIX (NEO-MUX v1: 4 TTYs + Ch5 TCP/IP) — mutually exclusive.</div></div>
      <div class="modecard" data-m="shell"><div class="t">LOCAL MAC SHELL</div>
        <div class="d">Native host shell via PTY. Run build tools, local HTTP servers, or nc alongside FUZIX.</div></div>
    </div></div>
  <div class="field" id="serialfields" style="display:none">
    <label class="micro">Port · Baud</label>
    <div style="display:flex;gap:10px">
      <select id="n-port" style="flex:1"></select>
      <select id="n-baud">
        <option>9600</option><option>19200</option><option>38400</option>
        <option>57600</option><option selected>115200</option><option>230400</option>
        <option>460800</option><option>921600</option>
      </select></div></div>
  <div class="row">
    <button class="big ghost" onclick="closeModals()">CANCEL</button>
    <button class="big primary" id="n-create">OPEN SESSION →</button>
  </div>
</div></div>

<!-- settings modal -->
<div class="modal" id="m-set"><div class="card">
  <span class="micro">Console</span><h2>Settings</h2>
  <div class="field"><label class="micro">Phosphor theme</label>
    <div class="themecards">
      <div class="themecard" data-t="amber"><div class="swatch" style="color:#ffb454">A> _</div><div class="n">AMBER LED</div></div>
      <div class="themecard" data-t="green"><div class="swatch" style="color:#57e389">A> _</div><div class="n">GREEN CRT</div></div>
      <div class="themecard" data-t="paper"><div class="swatch" style="color:#e8e4d8">A> _</div><div class="n">THERMAL</div></div>
    </div></div>
  <div class="field"><label class="micro">Font size · <span id="fs-val">14</span>px</label>
    <input type="range" id="s-font" min="11" max="22" step="1"></div>
  <div class="toggle"><span>CRT scanlines</span><input type="checkbox" id="s-crt"></div>
  <div class="toggle"><span>Local echo (raw serial)</span><input type="checkbox" id="s-echo"></div>
  <div class="toggle"><span>Audible bell</span><input type="checkbox" id="s-bell"></div>
  <div class="field" style="margin-top:16px"><label class="micro">Scrollback lines</label>
    <select id="s-scroll"><option>1000</option><option selected>5000</option><option>20000</option></select></div>
  <div class="field"><label class="micro">Paste pacing — chunk chars · delay ms (fsh-friendly)</label>
    <div style="display:flex;gap:10px">
      <input type="number" id="s-pchunk" min="1" max="512" style="flex:1;background:var(--bg);color:var(--txt);border:1px solid var(--line2);border-radius:8px;padding:9px 12px;font-family:var(--mono);font-size:13px">
      <input type="number" id="s-pdelay" min="0" max="500" style="flex:1;background:var(--bg);color:var(--txt);border:1px solid var(--line2);border-radius:8px;padding:9px 12px;font-family:var(--mono);font-size:13px">
    </div></div>
  <div class="row"><button class="big primary" onclick="closeModals()">DONE</button></div>
</div></div>

<script>
'use strict';
if (!window.Terminal) document.getElementById('cdnwarn').style.display = 'block';

/* ---------- state ---------- */
const S = {
  sessions: [], active: localStorage.getItem('neo.active') || null,
  layout: localStorage.getItem('neo.layout') || 'tabs',
  sync: false, uptime: 0, version: '',
  set: Object.assign({theme:'green',font:14,crt:true,echo:false,bell:false,scroll:5000,pasteChunk:64,pasteDelay:15},
    JSON.parse(localStorage.getItem('neo.set2') || '{}'))
};
const terms = new Map();
const enc = new TextEncoder();
const $ = id => document.getElementById(id);

const THEMES = {
  amber:{background:'#0c1016',foreground:'#ffb454',cursor:'#ffd28a',cursorAccent:'#0c1016',
    selectionBackground:'rgba(255,180,84,.22)',black:'#1a212b',red:'#ff5340',green:'#8fd66b',
    yellow:'#ffd28a',blue:'#6fb3ff',magenta:'#e08fff',cyan:'#5cd6ff',white:'#e8ddc8',
    brightBlack:'#5c6675',brightRed:'#ff8a7a',brightGreen:'#b8f096',brightYellow:'#ffe4b8',
    brightBlue:'#a3ceff',brightMagenta:'#efb8ff',brightCyan:'#a8e8ff',brightWhite:'#fff6e6'},
  green:{background:'#0a120c',foreground:'#57e389',cursor:'#a5f0c5',cursorAccent:'#0a120c',
    selectionBackground:'rgba(87,227,137,.22)',black:'#14201a',red:'#ff6b5e',green:'#7ee787',
    yellow:'#e3d37a',blue:'#6fb3ff',magenta:'#e08fff',cyan:'#5cd6ff',white:'#d8e8d8',
    brightBlack:'#4e6355',brightRed:'#ff9a8f',brightGreen:'#b8f096',brightYellow:'#f2e6a8',
    brightBlue:'#a3ceff',brightMagenta:'#efb8ff',brightCyan:'#a8e8ff',brightWhite:'#f2fff2'},
  paper:{background:'#12100c',foreground:'#e8e4d8',cursor:'#fff6e6',cursorAccent:'#12100c',
    selectionBackground:'rgba(232,228,216,.2)',black:'#26221a',red:'#ff5340',green:'#8fd66b',
    yellow:'#ffb454',blue:'#6fb3ff',magenta:'#e08fff',cyan:'#5cd6ff',white:'#e8e4d8',
    brightBlack:'#6b6455',brightRed:'#ff8a7a',brightGreen:'#b8f096',brightYellow:'#ffd28a',
    brightBlue:'#a3ceff',brightMagenta:'#efb8ff',brightCyan:'#a8e8ff',brightWhite:'#fffdf6'}
};
const THEME_ORDER = ['green','amber','paper'];

/* Dependency-free fit: measure the rendered cell, fall back to a probe span. */
function fitTerm(term, body) {
  try {
    let cw = 0, ch = 0;
    const core = term._core;
    const dims = core && core._renderService && core._renderService.dimensions;
    if (dims) {
      if (dims.css && dims.css.cell) { cw = dims.css.cell.width; ch = dims.css.cell.height; }
      else { cw = dims.actualCellWidth; ch = dims.actualCellHeight; }
    }
    if (!cw || !ch) {
      const probe = document.createElement('span');
      probe.style.cssText = 'position:absolute;visibility:hidden;white-space:pre;' +
        "font-family:'IBM Plex Mono',Menlo,monospace;font-size:" + term.options.fontSize + 'px';
      probe.textContent = 'W'.repeat(32);
      body.appendChild(probe);
      const r = probe.getBoundingClientRect();
      cw = r.width / 32; ch = r.height || term.options.fontSize * 1.2;
      probe.remove();
    }
    if (!cw || !ch) return;
    const cs = getComputedStyle(body);
    const w = body.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    const h = body.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const cols = Math.max(2, Math.floor(w / cw));
    const rows = Math.max(2, Math.floor(h / ch));
    if (cols !== term.cols || rows !== term.rows) term.resize(cols, rows);
  } catch (e) {}
}

const sleep = ms => new Promise(r => setTimeout(r, ms));
const activity = new Set();
function markActivity(id) {
  if (activity.has(id)) return;
  activity.add(id);
  const pane = document.querySelector('.pane[data-id="' + id + '"]');
  if (pane) pane.classList.add('activity');
  const tab = document.querySelector('.tab[data-id="' + id + '"]');
  if (tab) tab.classList.add('activity');
}
function clearActivity(id) {
  activity.delete(id);
  const pane = document.querySelector('.pane[data-id="' + id + '"]');
  if (pane) pane.classList.remove('activity');
  const tab = document.querySelector('.tab[data-id="' + id + '"]');
  if (tab) tab.classList.remove('activity');
}

/* ---------- api ---------- */
async function api(path, opts) {
  const r = await fetch(path, opts);
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}
const post = (p, b) => api(p, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(b)});

/* ---------- terminal wrapper ---------- */
class Term {
  constructor(meta) {
    this.meta = meta; this.destroyed = false; this.ws = null; this.retry = 0;
    this.log = []; this.logLen = 0; this.dec = new TextDecoder();
    this.buildDom();
    this.term = new Terminal({
      fontFamily:"'IBM Plex Mono',Menlo,monospace", fontSize:S.set.font,
      theme:THEMES[S.set.theme], scrollback:S.set.scroll, cursorBlink: false,
      cursorStyle:'bar', allowProposedApi:true,
      bellStyle:S.set.bell ? 'sound' : 'none', macOptionIsMeta:true
    });
    this.term.open(this.body);
    this.term.attachCustomKeyEventHandler(ev => {
      if (ev.type === 'keydown') {
        const isMac = navigator.platform.toUpperCase().indexOf('MAC') >= 0;
        const copyCombo = isMac ? ev.metaKey : (ev.ctrlKey && ev.shiftKey);
        if (copyCombo && (ev.key === 'c' || ev.key === 'C') && this.term.hasSelection()) {
          this.copySelection(); ev.preventDefault(); return false;
        }
      }
      return true;
    });
    if (this.term.textarea) {
      this.term.textarea.addEventListener('paste', ev => {
        ev.preventDefault();
        ev.stopImmediatePropagation();
        this.pasteText(ev.clipboardData.getData('text'));
      }, true);
    }
    this.term.onData(d => this.sendInput(d));
    this.term.onResize(r => this.sendCtl({t:'resize', cols:r.cols, rows:r.rows}));
    this.connect();
  }
  buildDom() {
    const p = document.createElement('div');
    p.className = 'pane'; p.dataset.id = this.meta.id;
    p.innerHTML =
      '<div class="pane-head"><span class="dot"></span>' +
      '<span class="name"></span><span class="badge"></span>' +
      '<span class="stats"></span>' +
      '<button class="act copy" title="Copy selection">COPY</button>' +
      '<button class="act paste" title="Paste clipboard">PASTE</button>' +
      '<button class="act brk" title="Send BREAK / Ctrl-C">BRK</button>' +
      '<button class="act recon" title="Reconnect serial port">⟳</button>' +
      '<button class="act dl" title="Export log">⤓</button>' +
      '<button class="act close" title="Close session">✕</button></div>' +
      '<div class="term-body"><div class="parked-overlay">' +
      '<div class="po-title">MONITOR / SD-DOS ACTIVE (RAW MODE)</div>' +
      '<div class="po-desc">Monitor/SD-DOS and FUZIX cannot run concurrently. ' +
      'Secondary FUZIX channels (TTY2–TTY4) and Channel 5 TCP/IP are paused and will resume automatically when FUZIX boots.</div>' +
      '</div></div>';
    this.pane = p;
    this.body = p.querySelector('.term-body');
    this.nameEl = p.querySelector('.name');
    this.nameEl.textContent = this.meta.name;
    p.querySelector('.badge').textContent = this.meta.mode.toUpperCase();
    p.addEventListener('mousedown', () => setActive(this.meta.id));
    p.querySelector('.close').onclick = e => { e.stopPropagation(); closeSession(this.meta.id); };
    p.querySelector('.dl').onclick = e => { e.stopPropagation(); this.exportLog(); };
    p.querySelector('.copy').onclick = e => { e.stopPropagation(); this.copySelection(); };
    p.querySelector('.paste').onclick = e => { e.stopPropagation(); this.pasteFromClipboard(); };
    p.querySelector('.brk').onclick = e => { e.stopPropagation(); this.sendCtl({t:'break'}); };
    p.querySelector('.brk').style.display = (this.meta.mode === 'serial') ? '' : 'none';
    p.querySelector('.recon').onclick = e => { e.stopPropagation(); this.sendCtl({t:'reconnect'}); };
    p.querySelector('.recon').style.display = (this.meta.mode === 'serial') ? '' : 'none';
    this.nameEl.ondblclick = () => this.rename();
    $('stage').appendChild(p);
  }
  rename() {
    const cur = this.meta.name;
    const inp = document.createElement('input');
    inp.value = cur; inp.maxLength = 24;
    this.nameEl.textContent = ''; this.nameEl.appendChild(inp); inp.focus(); inp.select();
    const done = async commit => {
      const v = inp.value.trim();
      if (commit && v && v !== cur) {
        try { await api('/api/sessions/' + this.meta.id,
          {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name:v})});
          this.meta.name = v;
        } catch(e) {}
      }
      this.nameEl.textContent = this.meta.name; renderTabs();
    };
    inp.onkeydown = e => { if (e.key==='Enter') done(true); if (e.key==='Escape') done(false); e.stopPropagation(); };
    inp.onblur = () => done(true);
  }
  connect() {
    if (this.destroyed) return;
    const proto = location.protocol === 'https:' ? 'wss' : 'ws';
    const ws = new WebSocket(proto + '://' + location.host + '/ws/' + this.meta.id);
    ws.binaryType = 'arraybuffer';
    this.ws = ws;
    ws.onopen = () => { this.retry = 0; setLink(true); this.fitSoon(); };
    ws.onmessage = ev => {
      if (typeof ev.data === 'string') {
        const m = JSON.parse(ev.data);
        if (m.t === 'hello') { this.meta = {...this.meta, ...m}; this.refreshHead(); }
        else if (m.t === 'status') { Object.assign(this.meta, m); this.refreshHead(); statusBar(); }
        else if (m.t === 'meta') { this.meta.name = m.name; this.nameEl.textContent = m.name; renderTabs(); }
        else if (m.t === 'pong') { $('sb-rtt').textContent = (Date.now() - m.ms) + 'ms'; }
        else if (m.t === 'link_status') {
          S.link = {...(S.link||{}), ...m};
          updateMuxUi();
          for (const t of terms.values()) {
            if (t.meta.mode === 'serial') { t.meta.link_mode = m.mode; t.refreshHead(); }
          }
          statusBar();
        }
        else if (m.t === 'os_transition') { showTransition(m); }
        else if (m.t === 'serial_status') {
          if (!m.ok && m.err) this.pane.querySelector('.stats').textContent = m.err.slice(0, 30);
          this.refreshHead();
        }
        else if (m.t === 'closed') { this.destroyed = true; refresh(); }
      } else {
        const u8 = new Uint8Array(ev.data);
        this.term.write(u8);
        if (this.meta.id !== S.active) markActivity(this.meta.id);
        const txt = this.dec.decode(u8, {stream:true});
        this.log.push(txt); this.logLen += txt.length;
        while (this.logLen > 262144 && this.log.length > 1) this.logLen -= this.log.shift().length;
      }
    };
    ws.onclose = () => {
      if (this.destroyed) return;
      setLink(false);
      this.retry = Math.min(this.retry + 1, 6);
      setTimeout(() => this.connect(), 400 * this.retry);
    };
  }
  sendInput(d) {
    if (S.set.echo && this.meta.mode === 'serial') this.term.write(d);
    if (this.ws && this.ws.readyState === 1) this.ws.send(enc.encode(d));
  }
  sendCtl(o) { if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(o)); }
  refreshHead() {
    this.pane.classList.toggle('dead', !this.meta.alive);
    const isSerial = this.meta.mode === 'serial';
    const isMux = isSerial && this.meta.link_mode === 'mux';
    const isParked = isSerial && !isMux && this.meta.chan && this.meta.chan >= 2;
    this.pane.classList.toggle('raw-os', isSerial && !isMux && !isParked);
    this.pane.classList.toggle('parked', isParked);
    let lbl = 'MAC SHELL';
    if (isSerial) {
      if (isMux && this.meta.chan) lbl = 'FUZIX · TTY' + this.meta.chan;
      else if (isParked) lbl = 'FUZIX TTY' + this.meta.chan + ' · PAUSED';
      else lbl = 'MONITOR / RAW';
    }
    this.pane.querySelector('.badge').textContent = this.meta.alive
      ? lbl : (isSerial ? 'NO LINK' : 'EXITED');
    this.pane.querySelector('.stats').textContent =
      '↓' + fmt(this.meta.rx) + ' ↑' + fmt(this.meta.tx);
  }
  fitSoon() { requestAnimationFrame(() => fitTerm(this.term, this.body)); }
  applySettings() {
    this.term.options.fontSize = S.set.font;
    this.term.options.theme = THEMES[S.set.theme];
    this.term.options.scrollback = S.set.scroll;
    this.term.options.bellStyle = S.set.bell ? 'sound' : 'none';
    this.fitSoon();
  }
  exportLog() {
    const blob = new Blob([this.log.join('')], {type:'text/plain'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = this.meta.name.replace(/\s+/g,'_') + '.log';
    a.click(); URL.revokeObjectURL(a.href);
  }
  copySelection() {
    const sel = this.term.getSelection();
    if (sel && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(sel).catch(() => {});
    }
  }
  async pasteFromClipboard() {
    try {
      const text = await navigator.clipboard.readText();
      this.pasteText(text);
    } catch (e) {
      alert('Clipboard read blocked. Click inside the terminal first, or allow clipboard access for localhost.');
    }
  }
  async pasteText(text) {
    if (!text) return;
    const lines = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n').split('\n');
    const chunk = Math.max(1, S.set.pasteChunk | 0);
    const delay = (this.meta.mode === 'serial' && this.meta.link_mode === 'mux') ? 0 : Math.max(0, S.set.pasteDelay | 0);
    for (let i = 0; i < lines.length; i++) {
      const line = lines[i];
      for (let j = 0; j < line.length; j += chunk) {
        this.sendInput(line.slice(j, j + chunk));
        if (delay) await sleep(delay);
      }
      if (i < lines.length - 1) {
        this.sendInput('\r');
        if (delay) await sleep(delay * 2);
      }
    }
    this.term.focus();
  }
  destroy() {
    this.destroyed = true;
    try { this.ws && this.ws.close(); } catch(e) {}
    this.term.dispose(); this.pane.remove();
  }
}

/* ---------- layout & tabs ---------- */
function visibleIds() {
  const ids = S.sessions.map(s => s.id);
  if (!ids.length) return [];
  let idx = Math.max(0, ids.indexOf(S.active));
  if (S.layout === 'tabs') return [ids[idx]];
  const n = S.layout === 'split' ? 2 : 4;
  const page = Math.floor(idx / n) * n;
  return ids.slice(page, page + n);
}
function applyLayout() {
  const stage = $('stage');
  stage.className = S.layout;
  const vis = new Set(visibleIds());
  for (const [id, t] of terms) {
    const show = vis.has(id);
    t.pane.style.display = show ? 'flex' : 'none';
    t.pane.classList.toggle('focus', id === S.active);
    if (show) t.fitSoon();
  }
  $('hero').style.display = S.sessions.length ? 'none' : 'flex';
  document.querySelectorAll('#layoutseg button').forEach(b =>
    b.classList.toggle('on', b.dataset.l === S.layout));
  const at = terms.get(S.active);
  if (at && vis.has(S.active)) setTimeout(() => at.term.focus(), 30);
  localStorage.setItem('neo.layout', S.layout);
}
function renderTabs() {
  const el = $('tabs'); el.innerHTML = '';
  S.sessions.forEach((s, i) => {
    const b = document.createElement('button');
    b.dataset.id = s.id;
    b.className = 'tab' + (s.id === S.active ? ' active' : '') + (s.alive ? '' : ' dead') + (activity.has(s.id) ? ' activity' : '');
    b.innerHTML = '<span class="dot"></span><span>' + esc(s.name) +
      '</span><span class="mode">' + s.mode.toUpperCase() + '</span><span class="x">✕</span>';
    b.onclick = () => setActive(s.id);
    b.querySelector('.x').onclick = e => { e.stopPropagation(); closeSession(s.id); };
    b.title = 'Alt+' + (i + 1);
    el.appendChild(b);
  });
}
function setActive(id) {
  S.active = id; localStorage.setItem('neo.active', id);
  clearActivity(id);
  renderTabs(); applyLayout(); statusBar();
}
const esc = s => s.replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fmt = n => n > 1048576 ? (n/1048576).toFixed(1)+'M' : n > 1024 ? (n/1024).toFixed(1)+'K' : n;

/* ---------- reconcile with server ---------- */
async function refresh() {
  let st;
  try { st = await api('/api/state'); setLink(true); }
  catch(e) { setLink(false); return; }
  S.sessions = st.sessions; S.sync = st.sync; S.uptime = st.uptime; S.version = st.version; S.link = st.link || null;
  updateMuxUi();
  document.body.classList.toggle('sync-on', S.sync);
  $('syncbtn').classList.toggle('on', S.sync);
  const live = new Set(st.sessions.map(s => s.id));
  for (const [id, t] of terms) if (!live.has(id)) { t.destroy(); terms.delete(id); }
  document.querySelectorAll('#stage .pane').forEach(p => {
    if (!terms.has(p.dataset.id)) p.remove();
  });
  for (const s of st.sessions) {
    if (!terms.has(s.id)) {
      try { terms.set(s.id, new Term(s)); }
      catch (e) {
        document.querySelectorAll('.pane[data-id="' + s.id + '"]').forEach(n => n.remove());
        console.error('Term init failed', e);
      }
    } else { const t = terms.get(s.id); Object.assign(t.meta, s); t.refreshHead(); }
  }
  if (!live.has(S.active)) S.active = st.sessions.length ? st.sessions[0].id : null;
  renderTabs(); applyLayout(); statusBar();
}
let toastTimer = null;
function showTransition(ev) {
  const el = $('toast');
  if (!el) return;
  if (ev.to === 'fuzix') {
    el.className = 'fuzix show';
    el.textContent = 'OS TRANSITION → FUZIX ACTIVE · NEO-MUX v1 (' + (ev.chans || 4) + ' TTYs + Ch5 TCP/IP enabled)';
  } else {
    el.className = 'monitor show';
    const why = ev.reason === 'bye' ? ' (reboot / BYE)' : (ev.reason === 'reset' ? ' (hardware reset)' : '');
    el.textContent = 'OS TRANSITION → MONITOR / SD-DOS (RAW)' + why + ' · Secondary TTYs & TCP/IP paused';
  }
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 5200);
}
function statusBar() {
  const cur = S.sessions.find(s => s.id === S.active);
  let modeTxt = '—';
  if (cur) {
    if (cur.mode === 'serial') {
      modeTxt = (cur.link_mode === 'mux') ? ('FUZIX MUX · TTY' + (cur.chan || 1) + ' + NET') : 'MONITOR / SD-DOS · RAW';
    } else {
      modeTxt = 'LOCAL MAC SHELL';
    }
  }
  $('sb-mode').textContent = modeTxt;
  $('sb-rx').textContent = fmt(S.sessions.reduce((a,s) => a + s.rx, 0));
  $('sb-tx').textContent = fmt(S.sessions.reduce((a,s) => a + s.tx, 0));
  $('sb-sess').textContent = S.sessions.length + ' SESS · ' +
    S.sessions.reduce((a,s) => a + s.clients, 0) + ' VIEW';
  $('sb-up').textContent = S.uptime + 's';
  $('sb-ver').textContent = 'NEO-TERM ' + S.version;
}
function updateMuxUi() {
  const l = S.link;
  const mb = $('muxbtn'), nb = $('muxnewbtn'), op = $('ospill'), ot = $('ostext');
  if (!l || l.mode === 'none') {
    mb.style.display = 'none'; nb.style.display = 'none';
    op.className = 'ospill';
    return;
  }
  mb.style.display = '';
  if (!l.ok) {
    op.className = 'ospill offline';
    ot.textContent = 'NEO LINK OFFLINE';
    mb.style.display = 'none';
    nb.style.display = 'none';
    return;
  }
  if (l.mode === 'mux') {
    op.className = 'ospill fuzix';
    ot.textContent = 'FUZIX · MUX ' + l.chans + 'CH + TCP/IP';
    mb.textContent = 'DROP TO RAW';
    mb.classList.remove('on');
    nb.style.display = (l.used < l.chans) ? '' : 'none';
  } else {
    op.className = 'ospill monitor';
    ot.textContent = 'MONITOR / SD-DOS · RAW (1 CH)';
    mb.textContent = 'ATTACH FUZIX MUX';
    mb.classList.remove('on');
    nb.style.display = 'none';
  }
}
$('muxbtn').onclick = async () => {
  if (!S.link) return;
  const action = S.link.mode === 'mux' ? 'disconnect' : 'connect';
  try { await post('/api/mux', {action}); setTimeout(refresh, 250); } catch(e) {}
};
$('muxnewbtn').onclick = async () => {
  try {
    const s = await post('/api/sessions', {mode:'serial'});
    if (S.layout === 'tabs') S.layout = 'split';
    await refresh(); setActive(s.id);
  } catch(e) { alert('Open TTY failed: ' + e.message); }
};
function setLink(on) {
  $('linkpill').classList.toggle('off', !on);
  $('linktext').textContent = on ? 'LINK UP' : 'LINK DOWN';
}

/* ---------- session actions ---------- */
async function quickCreate(mode) {
  try { const s = await post('/api/sessions', {mode}); await refresh(); setActive(s.id); }
  catch(e) { alert('Create failed: ' + e.message); }
}
async function closeSession(id) {
  const s = S.sessions.find(x => x.id === id);
  if (s && s.alive && !confirm('Close "' + s.name + '"? The shell will be terminated.')) return;
  try { await api('/api/sessions/' + id, {method:'DELETE'}); } catch(e) {}
  refresh();
}

/* ---------- modals ---------- */
function closeModals() { document.querySelectorAll('.modal').forEach(m => m.classList.remove('open')); }
document.querySelectorAll('.modal').forEach(m =>
  m.addEventListener('mousedown', e => { if (e.target === m) closeModals(); }));

let newMode = 'serial';
async function openNew(defaultMode) {
  const mode = (defaultMode === 'shell') ? 'shell' : 'serial';
  $('n-name').value = '';
  document.querySelectorAll('.modecard').forEach(c =>
    c.classList.toggle('sel', c.dataset.m === mode));
  newMode = mode;
  $('serialfields').style.display = (mode === 'serial' && !(S.link && S.link.mode === 'mux')) ? 'block' : 'none';
  $('m-new').classList.add('open'); $('n-name').focus();
  try {
    const ports = await api('/api/ports');
    $('n-port').innerHTML = ports.map(p =>
      '<option value="' + esc(p.device) + '">' + esc(p.device) + '</option>').join('') ||
      '<option value="">(no ports)</option>';
  } catch(e) {}
}
document.querySelectorAll('.modecard').forEach(c => c.onclick = () => {
  newMode = c.dataset.m;
  document.querySelectorAll('.modecard').forEach(x => x.classList.toggle('sel', x === c));
  $('serialfields').style.display = (newMode === 'serial' && !(S.link && S.link.mode === 'mux')) ? 'block' : 'none';
});
$('n-create').onclick = async () => {
  const body = {mode:newMode, name:$('n-name').value.trim()};
  if (newMode === 'serial') { body.port = $('n-port').value; body.baud = +$('n-baud').value; }
  try { const s = await post('/api/sessions', body); closeModals(); await refresh(); setActive(s.id); }
  catch(e) { alert('Create failed: ' + e.message); }
};
$('newbtn').onclick = openNew;

function openSettings() {
  $('s-font').value = S.set.font; $('fs-val').textContent = S.set.font;
  $('s-crt').checked = S.set.crt; $('s-echo').checked = S.set.echo;
  $('s-bell').checked = S.set.bell; $('s-scroll').value = S.set.scroll;
  $('s-pchunk').value = S.set.pasteChunk; $('s-pdelay').value = S.set.pasteDelay;
  document.querySelectorAll('.themecard').forEach(c =>
    c.classList.toggle('sel', c.dataset.t === S.set.theme));
  $('m-set').classList.add('open');
}
function saveSet() {
  localStorage.setItem('neo.set2', JSON.stringify(S.set));
  document.body.classList.toggle('crt', S.set.crt);
  for (const t of terms.values()) t.applySettings();
}
$('setbtn').onclick = openSettings;
$('s-font').oninput = e => { S.set.font = +e.target.value; $('fs-val').textContent = e.target.value; saveSet(); };
$('s-crt').onchange = e => { S.set.crt = e.target.checked; saveSet(); };
$('s-echo').onchange = e => { S.set.echo = e.target.checked; saveSet(); };
$('s-bell').onchange = e => { S.set.bell = e.target.checked; saveSet(); };
$('s-scroll').onchange = e => { S.set.scroll = +e.target.value; saveSet(); };
$('s-pchunk').onchange = e => { S.set.pasteChunk = Math.max(1, +e.target.value || 64); saveSet(); };
$('s-pdelay').onchange = e => { S.set.pasteDelay = Math.max(0, +e.target.value || 0); saveSet(); };
document.querySelectorAll('.themecard').forEach(c => c.onclick = () => {
  S.set.theme = c.dataset.t;
  document.querySelectorAll('.themecard').forEach(x => x.classList.toggle('sel', x === c));
  saveSet();
});
$('themebtn').onclick = () => {
  const i = THEME_ORDER.indexOf(S.set.theme);
  S.set.theme = THEME_ORDER[(i + 1) % THEME_ORDER.length]; saveSet();
};

/* ---------- toolbar ---------- */
document.querySelectorAll('#layoutseg button').forEach(b =>
  b.onclick = () => { S.layout = b.dataset.l; applyLayout(); });
$('syncbtn').onclick = async () => {
  try { await post('/api/sync', {on: !S.sync}); refresh(); } catch(e) {}
};

/* ---------- AI Proxy settings & OpenRouter key prompt ---------- */
(function(){
  let aiState = null, lastPromptSeq = 0, autoPrompted = false;
  function syncAiGroups() {
    const p = $('ai-provider').value;
    $('ai-grp-openrouter').style.display = (p === 'openrouter') ? 'block' : 'none';
    $('ai-grp-ollama').style.display = (p === 'ollama') ? 'block' : 'none';
    $('ai-grp-openai').style.display = (p === 'openai') ? 'block' : 'none';
  }
  function openAiModal(bannerMsg) {
    if (!aiState) return;
    $('ai-port-lbl').textContent = aiState.proxy_port || 8799;
    $('ai-provider').value = aiState.provider || 'openrouter';
    $('ai-or-key').value = '';
    $('ai-or-hint').textContent = aiState.has_openrouter_key ? ('(saved: ' + aiState.openrouter_key_hint + ')') : '(not set)';
    $('ai-or-model').value = aiState.openrouter_model || 'openrouter/free';
    $('ai-ol-host').value = aiState.ollama_host || 'http://127.0.0.1:11434';
    $('ai-ol-model').value = aiState.ollama_model || 'qwen2.5-coder:7b';
    $('ai-oa-url').value = aiState.openai_base_url || 'https://api.openai.com/v1';
    $('ai-oa-key').value = '';
    $('ai-oa-hint').textContent = aiState.has_openai_key ? ('(saved: ' + aiState.openai_key_hint + ')') : '(not set)';
    $('ai-oa-model').value = aiState.openai_model || 'gpt-4o-mini';
    if (aiState.env_path) $('ai-env-path').textContent = aiState.env_path;
    const b = $('ai-banner');
    if (bannerMsg) { b.textContent = bannerMsg; b.style.display = 'block'; }
    else { b.style.display = 'none'; }
    syncAiGroups();
    $('m-ai').classList.add('open');
    if ($('ai-provider').value === 'openrouter' && !aiState.has_openrouter_key) $('ai-or-key').focus();
  }
  async function pollAi() {
    try {
      const st = await api('/api/ai/config');
      if (!st || !st.running) { $('aibtn').style.display = 'none'; return; }
      aiState = st;
      const btn = $('aibtn');
      btn.style.display = 'inline-block';
      if (st.needs_key) {
        btn.textContent = 'AI · SET KEY';
        btn.classList.add('warn'); btn.classList.remove('ok');
      } else {
        btn.textContent = 'AI · ' + (st.mock ? 'MOCK' : String(st.provider || 'ready').toUpperCase());
        btn.classList.remove('warn'); btn.classList.add('ok');
      }
      const isModalOpen = $('m-ai').classList.contains('open');
      if (st.needs_key && st.prompt_seq > lastPromptSeq) {
        lastPromptSeq = st.prompt_seq;
        if (!isModalOpen) openAiModal('FUZIX /bin/ai needs an OpenRouter API key to connect. Paste your free key below or switch to local Ollama.');
      } else if (st.needs_key && !autoPrompted && !sessionStorage.getItem('neo.ai.dismissed')) {
        autoPrompted = true;
        if (!isModalOpen) openAiModal('No OpenRouter API key is configured yet for FUZIX /bin/ai. Add a free key below, switch to local Ollama, or skip for now.');
      }
    } catch(e) {}
  }
  $('ai-provider').onchange = syncAiGroups;
  $('aibtn').onclick = () => openAiModal(aiState && aiState.needs_key ? 'Configure an OpenRouter API key or switch to local Ollama to enable FUZIX /bin/ai.' : '');
  $('ai-cancel').onclick = () => { sessionStorage.setItem('neo.ai.dismissed', '1'); closeModals(); };
  $('ai-use-ollama').onclick = async () => {
    try {
      aiState = await post('/api/ai/config', {
        provider: 'ollama',
        ollama_host: $('ai-ol-host').value.trim() || 'http://127.0.0.1:11434',
        ollama_model: $('ai-ol-model').value.trim() || 'qwen2.5-coder:7b',
      });
      closeModals(); pollAi();
    } catch(e) { alert('Save failed: ' + e.message); }
  };
  $('ai-save').onclick = async () => {
    const p = $('ai-provider').value;
    const payload = {
      provider: p,
      openrouter_model: $('ai-or-model').value.trim() || 'openrouter/free',
      ollama_host: $('ai-ol-host').value.trim() || 'http://127.0.0.1:11434',
      ollama_model: $('ai-ol-model').value.trim() || 'qwen2.5-coder:7b',
      openai_base_url: $('ai-oa-url').value.trim() || 'https://api.openai.com/v1',
      openai_model: $('ai-oa-model').value.trim() || 'gpt-4o-mini',
    };
    const orKey = $('ai-or-key').value.trim();
    if (orKey) payload.openrouter_api_key = orKey;
    const oaKey = $('ai-oa-key').value.trim();
    if (oaKey) payload.openai_api_key = oaKey;
    if (p === 'openrouter' && !orKey && !(aiState && aiState.has_openrouter_key)) {
      alert('Please paste your OpenRouter API key, or click "Use Local Ollama".');
      $('ai-or-key').focus(); return;
    }
    try {
      aiState = await post('/api/ai/config', payload);
      sessionStorage.removeItem('neo.ai.dismissed');
      closeModals(); pollAi();
    } catch(e) { alert('Save failed: ' + e.message); }
  };
  setTimeout(pollAi, 400);
  setInterval(pollAi, 3000);
})();

/* ---------- shortcuts ---------- */
window.addEventListener('keydown', e => {
  const tag = (e.target.tagName || '').toLowerCase();
  if (tag === 'input' || tag === 'textarea' || e.target.isContentEditable) return;
  if (e.altKey && !e.ctrlKey && !e.metaKey && e.code.startsWith('Digit')) {
    const i = +e.code.slice(5) - 1;
    if (S.sessions[i]) { setActive(S.sessions[i].id); e.preventDefault(); }
    return;
  }
  if (e.ctrlKey && e.altKey) {
    if (e.code === 'KeyT') { openNew(); e.preventDefault(); }
    else if (e.code === 'KeyW') { if (S.active) closeSession(S.active); e.preventDefault(); }
    else if (e.code === 'KeyL') {
      const o = ['tabs','split','grid'];
      S.layout = o[(o.indexOf(S.layout) + 1) % 3]; applyLayout(); e.preventDefault();
    }
    else if (e.code === 'KeyB') { $('syncbtn').click(); e.preventDefault(); }
  }
});

/* ---------- timers ---------- */
setInterval(refresh, 3000);
setInterval(() => {
  $('clock').textContent = new Date().toTimeString().slice(0, 8);
  S.uptime++; $('sb-up').textContent = S.uptime + 's';
}, 1000);
setInterval(() => {
  const t = terms.get(S.active);
  if (t) t.sendCtl({t:'ping', ms: Date.now()});
}, 5000);
new ResizeObserver(() => { for (const id of visibleIds()) { const t = terms.get(id); if (t) t.fitSoon(); } })
  .observe($('stage'));

document.body.classList.toggle('crt', S.set.crt);
refresh();
</script>
</body>
</html>
"""

# ---------------------------------------------------------------------------
#  App wiring
# ---------------------------------------------------------------------------
def build_app(auto_serial=None, auto_mux=False, ai_proxy_port=8799, enable_ai_proxy=True, ai_mock=False):
    app = web.Application()
    mgr = Manager()
    app["mgr"] = mgr
    app["ai_proxy"] = None
    app.router.add_get("/", h_index)
    if os.path.isdir(STATIC_DIR):
        app.router.add_static("/static", STATIC_DIR)
    app.router.add_get("/api/state", h_state)
    app.router.add_post("/api/sessions", h_create)
    app.router.add_delete("/api/sessions/{sid}", h_delete)
    app.router.add_patch("/api/sessions/{sid}", h_rename)
    app.router.add_post("/api/sync", h_sync)
    app.router.add_post("/api/mux", h_mux)
    app.router.add_get("/api/ports", h_ports)
    app.router.add_get("/api/ai/config", h_ai_get)
    app.router.add_post("/api/ai/config", h_ai_set)
    app.router.add_get("/ws/{sid}", h_ws)

    async def on_start(app):
        app["status_task"] = asyncio.create_task(mgr.status_loop())
        if enable_ai_proxy:
            try:
                tools_dir = os.path.dirname(os.path.abspath(__file__))
                if tools_dir not in sys.path:
                    sys.path.insert(0, tools_dir)
                import ai_proxy as _ai_proxy
                aicfg = _ai_proxy.AIProxyConfig.load()
                if ai_proxy_port is not None:
                    aicfg.proxy_port = int(ai_proxy_port)
                if ai_mock:
                    aicfg.mock = True
                aip = _ai_proxy.AIProxyServer(aicfg)
                await aip.start()
                app["ai_proxy"] = aip
                state_s = "KEY NEEDED (configure in Web UI)" if aicfg.needs_key() else ("MOCK" if aicfg.mock else f"{aicfg.provider}/{aicfg.active_model()}")
                print(f"  [AI-PROXY] 127.0.0.1:{aip.port} -> {state_s}")
            except Exception as e:
                print(f"  [WARN] AI proxy failed to start: {e}")
        saved = mgr._load()
        if auto_serial:
            try:
                await mgr.create("serial", "NEO TTY 1", port=auto_serial, baud=115200)
                if auto_mux and mgr.link:
                    await mgr.link.connect_mux()
            except Exception as e:
                print(f"[WARN] auto-serial failed: {e}")
        for entry in saved:
            emode = entry.get("mode", "shell")
            # Ignore removed demo sessions and deduplicate serial when --auto-serial is active
            if emode == "demo" or (auto_serial and emode == "serial"):
                continue
            try:
                await mgr.create(emode, entry.get("name", ""),
                                 entry.get("port"), entry.get("baud", 115200))
            except Exception:
                pass

    async def on_shutdown(app):
        app["status_task"].cancel()
        aip = app.get("ai_proxy")
        if aip:
            await aip.stop()
        for sid in list(mgr.sessions):
            await mgr.destroy(sid)
        if mgr.link:
            await mgr.link.stop(send_bye=True)

    app.on_startup.append(on_start)
    app.on_shutdown.append(on_shutdown)
    return app


def main():
    ap = argparse.ArgumentParser(description="AIM-65 NEO Terminal Concentrator")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8650)
    ap.add_argument("--open", action="store_true", help="open browser")
    ap.add_argument("--auto-serial", type=str, default=None, help="Auto-open a serial/TCP session (e.g. socket://127.0.0.1:9650)")
    ap.add_argument("--mux", action="store_true", help="Immediately attempt NEO-MUX v1 hot-attach handshake")
    ap.add_argument("--ai-proxy-port", type=int, default=8799, help="Local TCP port for FUZIX /bin/ai proxy (default 8799)")
    ap.add_argument("--no-ai-proxy", action="store_true", help="Disable embedded FUZIX /bin/ai host proxy")
    ap.add_argument("--ai-mock", action="store_true", help="Run embedded AI proxy in offline mock mode")
    args = ap.parse_args()
    url = f"http://{args.host}:{args.port}"
    print("\x1b[32m  ┌──────────────────────────────────────────────┐")
    print("  │  AIM-65 NEO · TERMINAL CONCENTRATOR (MUX v1) │")
    print("  │  Est. 1978 · Reborn NEO                      │")
    print(f"  │  {url:<43s}│")
    print("  └──────────────────────────────────────────────┘\x1b[0m")
    if args.open:
        import threading
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    web.run_app(
        build_app(
            args.auto_serial,
            args.mux,
            ai_proxy_port=args.ai_proxy_port,
            enable_ai_proxy=not args.no_ai_proxy,
            ai_mock=args.ai_mock,
        ),
        host=args.host,
        port=args.port,
        print=None,
    )


if __name__ == "__main__":
    main()
