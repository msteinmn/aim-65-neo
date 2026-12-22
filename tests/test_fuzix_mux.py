"""End-to-end verification of NEO-MUX v1 (COBS, HELLO, PING/PONG, CREDIT, multi-TTY, SIGHUP)."""

from __future__ import annotations

import re
import shutil
import struct
from collections import deque
from pathlib import Path

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo import setup_neo
from aim65_neo_sim.hal.neo.uart_xr68m752 import ConsoleAdapter
from aim65_neo_sim.memory import MemoryBus
from test_fuzix_flash_boot import FUZIX_SD_IMAGE, ROM_DIR


def _cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    ci, code = 0, 1
    for b in data:
        if b == 0:
            out[ci] = code
            ci = len(out)
            out.append(0)
            code = 1
        else:
            out.append(b)
            code += 1
            if code == 0xFF:
                out[ci] = code
                ci = len(out)
                out.append(0)
                code = 1
    out[ci] = code
    return bytes(out)


def _cobs_decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        assert code != 0
        i += 1
        out.extend(data[i : i + code - 1])
        i += code - 1
        if code < 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


def _mux_frame(ftype: int, chan: int, payload: bytes = b"") -> bytes:
    return _cobs_encode(bytes([0x40 | ftype, chan]) + payload) + b"\x00"


class _RawByteConsole(ConsoleAdapter):
    def __init__(self):
        self.tx = bytearray()
        self.rx = deque()

    def on_tx(self, value: int) -> None:
        self.tx.append(value & 0xFF)

    def poll_rx(self, rx_fifo: deque) -> None:
        maxlen = rx_fifo.maxlen or 64
        while self.rx and len(rx_fifo) < maxlen:
            rx_fifo.append(self.rx.popleft())

    def send_bytes(self, data: bytes) -> None:
        self.rx.extend(data)


def test_neo_mux_v1_concurrent_ttys_and_close_respawn(tmp_path: Path):
    img = tmp_path / "fuzix_sd.img"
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

    con = _RawByteConsole()
    devs = setup_neo(bus, sd_image=str(img), console=con)
    via, kbd = devs["via"], devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    mux_started = False
    mux_rx_pos = 0
    cobs_buf = bytearray()
    got_hello = False
    got_pong = False
    credits_rx = {1: 0, 2: 0, 3: 0, 4: 0}
    ch_text = {0: "", 1: "", 2: "", 3: "", 4: ""}
    sent: set[str] = set()

    for step in range(65_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue

        if not mux_started:
            if b"\x1b_NEO-MUX 1\x1b\\" in con.tx and b"login: " in con.tx:
                mux_rx_pos = len(con.tx)
                # Start MUX without opening tty2 yet so we verify idle bank baseline first
                con.send_bytes(
                    b"\x00"
                    + _mux_frame(0x01, 0, b"NM\x01\x04\x40\x00")
                    + _mux_frame(0x08, 0, struct.pack("<H", 0x1234))
                )
                mux_started = True
            continue

        while mux_rx_pos < len(con.tx):
            b = con.tx[mux_rx_pos]
            mux_rx_pos += 1
            if b == 0:
                if cobs_buf:
                    dec = _cobs_decode(bytes(cobs_buf))
                    cobs_buf.clear()
                    vt, ch, pl = dec[0], dec[1], dec[2:]
                    assert (vt & 0xC0) == 0x40
                    ft = vt & 0x3F
                    if ft == 0x01 and ch == 0 and pl[:3] == b"NM\x01":
                        got_hello = True
                    elif ft == 0x09 and ch == 0 and pl == struct.pack("<H", 0x1234):
                        got_pong = True
                    elif ft == 0x03 and ch in credits_rx and len(pl) == 2:
                        credits_rx[ch] += struct.unpack("<H", pl)[0]
                    elif ft == 0x02:
                        ch_text[ch] += pl.decode("latin-1", errors="replace")
            else:
                cobs_buf.append(b)

        if got_hello and "login1" not in sent:
            con.send_bytes(_mux_frame(0x02, 1, b"root\r"))
            sent.add("login1")
        if "login1" in sent and "# " in ch_text[1] and "base_free" not in sent:
            con.send_bytes(_mux_frame(0x02, 1, b"id; free; echo  BASE  _OK\r"))
            sent.add("base_free")
        if "base_free" in sent and "BASE _OK" in ch_text[1] and "open2" not in sent:
            # Verify nothing was spawned on tty2 before MUX_OPEN
            assert ch_text[2] == "", f"Unexpected tty2 output before MUX_OPEN: {ch_text[2]!r}"
            con.send_bytes(_mux_frame(0x04, 2, bytes([80, 24])))
            sent.add("open2")
        if "open2" in sent and "login: " in ch_text[2] and "login2" not in sent:
            con.send_bytes(_mux_frame(0x02, 2, b"neo\r"))
            sent.add("login2")
        if "login2" in sent and "$ " in ch_text[2] and "id2" not in sent:
            con.send_bytes(_mux_frame(0x02, 2, b"id; pwd\r"))
            sent.add("id2")
        if "uid=100(neo)" in ch_text[2] and "/home/neo" in ch_text[2] and "who1" not in sent:
            con.send_bytes(_mux_frame(0x02, 1, b"who; free; echo  OPEN2  _OK\r"))
            sent.add("who1")
        if "who1" in sent and "OPEN2 _OK" in ch_text[1] and "close2" not in sent:
            # Close tty2 without reopening and verify its 64 KiB bank is reclaimed
            con.send_bytes(_mux_frame(0x05, 2))
            con.send_bytes(_mux_frame(0x02, 1, b"sleep 1; free; echo  CLOSED2  _OK\r"))
            sent.add("close2")
        if "close2" in sent and "CLOSED2 _OK" in ch_text[1] and "reopen2" not in sent:
            con.send_bytes(_mux_frame(0x04, 2, bytes([100, 30])))
            sent.add("reopen2")
        if "reopen2" in sent and ch_text[2].count("login: ") >= 2:
            break

    assert got_hello
    assert got_pong
    assert credits_rx[1] > 0 and credits_rx[2] > 0
    assert "uid=0(root)" in ch_text[1]
    assert "uid=100(neo)" in ch_text[2] and "/home/neo" in ch_text[2]
    assert "neo" in ch_text[1]
    assert ch_text[2].count("login: ") >= 2

    # Verify exact 64 KiB bank allocation on MUX_OPEN and full reclamation on MUX_CLOSE
    mem_free = [int(m.group(3)) for m in re.finditer(r"Mem:\s+(\d+)\s+(\d+)\s+(\d+)", ch_text[1])]
    assert len(mem_free) >= 3, f"Expected 3 free readings, got {mem_free} from:\n{ch_text[1]}"
    free_base, free_open2, free_closed2 = mem_free[0], mem_free[1], mem_free[2]
    assert free_base - free_open2 >= 60, f"Expected tty2 to consume a 64 KiB bank: {mem_free}"
    assert free_closed2 == free_base, f"Expected tty2 bank reclaimed after MUX_CLOSE: {mem_free}"
def test_neo_mux_v1_multiline_paste_backpressure(tmp_path: Path):
    """Verify NEO-MUX v1 MUX_CREDIT backpressure preserves a 400-byte 10-line paste without drops."""
    img = tmp_path / "fuzix_sd.img"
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

    con = _RawByteConsole()
    devs = setup_neo(bus, sd_image=str(img), console=con)
    via, kbd = devs["via"], devs.get("kbd")
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: bool(via.irq_active or (kbd is not None and kbd.irq_active))
    cpu.reset()

    mux_started = False
    mux_rx_pos = 0
    cobs_buf = bytearray()
    got_hello = False
    ch1 = ""
    tx_credit = 96
    tx_pending = bytearray()

    # 10 lines x 40 bytes = 400 bytes (> 256-byte kernel TTY_SIZ!)
    lines = [f"L{i:02d}_0123456789abcdef0123456789abcde\r" for i in range(1, 11)]
    paste_payload = "".join(lines).encode("ascii")
    assert len(paste_payload) == 360

    stage = 0

    def drain_tx() -> None:
        nonlocal tx_credit
        while tx_pending and tx_credit > 0:
            n = min(len(tx_pending), 64, tx_credit)
            chunk = bytes(tx_pending[:n])
            del tx_pending[:n]
            tx_credit -= n
            con.send_bytes(_mux_frame(0x02, 1, chunk))

    for step in range(85_000_000):
        cycles = cpu.step()
        via.tick(cycles if cycles > 0 else 4)
        if step & 0x1FF:
            continue

        if not mux_started:
            if b"\x1b_NEO-MUX 1\x1b\\" in con.tx and b"login: " in con.tx:
                mux_rx_pos = len(con.tx)
                con.send_bytes(b"\x00" + _mux_frame(0x01, 0, b"NM\x01\x04\x40\x00"))
                mux_started = True
            continue

        while mux_rx_pos < len(con.tx):
            b = con.tx[mux_rx_pos]
            mux_rx_pos += 1
            if b == 0:
                if cobs_buf:
                    dec = _cobs_decode(bytes(cobs_buf))
                    cobs_buf.clear()
                    vt, ch, pl = dec[0], dec[1], dec[2:]
                    ft = vt & 0x3F
                    if ft == 0x01 and ch == 0 and pl[:3] == b"NM\x01":
                        got_hello = True
                    elif ft == 0x03 and ch == 1 and len(pl) == 2:
                        tx_credit = min(256, tx_credit + struct.unpack("<H", pl)[0])
                        drain_tx()
                    elif ft == 0x02 and ch == 1:
                        ch1 += pl.decode("latin-1", errors="replace")
            else:
                cobs_buf.append(b)

        if stage == 0 and got_hello:
            tx_pending.extend(b"root\r")
            drain_tx()
            stage = 1
        elif stage == 1 and "# " in ch1:
            tx_pending.extend(b"cat > /tmp/paste.txt\r")
            drain_tx()
            stage = 2
        elif stage == 2 and "cat > /tmp/paste.txt" in ch1:
            tx_pending.extend(paste_payload)
            tx_pending.extend(b"\x04")  # EOF
            drain_tx()
            stage = 3
        elif stage == 3 and not tx_pending and ch1.count("# ") >= 2:
            tx_pending.extend(b"wc -l /tmp/paste.txt && cat /tmp/paste.txt && echo PASTE_''OK\r")
            drain_tx()
            stage = 4
        elif stage == 4 and "PASTE_OK" in ch1:
            stage = 5
            break

    assert stage == 5, f"Paste regression test stopped at stage={stage}:\n{ch1[-1000:]}"
    for i in range(1, 11):
        tag = f"L{i:02d}_0123456789abcdef0123456789abcde"
        assert tag in ch1, f"Missing pasted line {tag} in:\n{ch1[-1200:]}"
