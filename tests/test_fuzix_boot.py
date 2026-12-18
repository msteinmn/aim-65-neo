"""End-to-end boot, syscall, and fork/context-switch tests for FUZIX 0.5 on AIM-65 NEO."""

from __future__ import annotations

from pathlib import Path
import re
import shutil
import struct
import subprocess
import pytest

from aim65_neo_sim.cpu.cpu_65c816 import CPU65C816
from aim65_neo_sim.hal.neo.sd_card import SDControllerCPLD
from aim65_neo_sim.hal.neo.uart_xr68m752 import MemoryConsoleAdapter, XR68M752
from aim65_neo_sim.hal.neo.via_6522 import VIA6522
from aim65_neo_sim.memory import MemoryBus

REPO_ROOT = Path(__file__).resolve().parents[1]
FUZIX_DIR = REPO_ROOT / "fuzix"
FUZIX_HEX = FUZIX_DIR / "build" / "fuzix.hex"
KDATA_C = FUZIX_DIR / "upstream" / "fuzix-65816" / "Kernel" / "kdata.c"

SMOUNTED = 0x31C6
BOOT_TTY = 513
PART_LBA = 2048
FS_BLOCKS = 4096
BANNER_TEXT = "Hello from FUZIX /init" + chr(33)


def _ensure_fuzix_hex() -> Path:
    import fcntl
    if FUZIX_HEX.is_file():
        return FUZIX_HEX
    if shutil.which("cc65816") is None:
        pytest.skip("fuzix.hex not found and Calypsi cc65816 is not in PATH")
    with open("/tmp/aim65_neo_fuzix_hex.lock", "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        if FUZIX_HEX.is_file():
            return FUZIX_HEX
        res = subprocess.run(
            ["make", "-C", str(FUZIX_DIR), "kernel"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            pytest.fail("make -C fuzix kernel failed:\n" + res.stdout + "\n" + res.stderr)
    return FUZIX_HEX


def _lookup_syscalls() -> dict[str, int]:
    if not KDATA_C.is_file():
        return {"_exit": 0, "_open": 1, "_write": 8, "_fork": 32}
    kdata = KDATA_C.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"syscall_dispatch\[.*?\]\s*=\s*\{(.*?)\};", kdata, re.S)
    assert match is not None, "Could not locate syscall_dispatch in kdata.c"
    raw = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.S)
    entries = [e.strip() for e in raw.split(",") if e.strip()]
    return {name: idx for idx, name in enumerate(entries)}


def _pack_exec(code: bytearray) -> bytes:
    while len(code) < 64:
        code.append(0xEA)
    hdr = struct.pack(
        "<HBBBBHHHBBBB",
        0x80A8, 3, 2, 0x10, 0,
        16 + len(code), 0, 0,
        0x10, 0xE8, 0, 0,
    )
    return hdr + bytes(code)


def _build_init_binary(syscalls: dict[str, int], banner: bytes) -> bytes:
    path_str = b"/tty1\x00"
    code_len = 31
    path_addr = 0x1010 + code_len
    msg_addr = path_addr + len(path_str)
    code = bytearray()
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, path_addr)
    code += struct.pack("<BH", 0xA0, 2)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00, 0xAA, 0x68])
    code += struct.pack("<BH", 0xF4, len(banner))
    code += struct.pack("<BH", 0xA0, msg_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])
    assert len(code) == code_len
    code += path_str + banner
    return _pack_exec(code)


def _build_fork_init_binary(syscalls: dict[str, int], child_msg: bytes, parent_msg: bytes) -> bytes:
    path_str = b"/tty1\x00"
    code_len = 72
    path_addr = 0x1010 + code_len
    child_addr = path_addr + len(path_str)
    parent_addr = child_addr + len(child_msg)
    fd_slot = 0x10F0
    code = bytearray()
    # fd = open("/tty1", O_RDWR=2, 0); save fd at $01F0
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, path_addr)
    code += struct.pack("<BH", 0xA0, 2)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, fd_slot)
    code += bytes([0x68])
    # pid = fork(0); if (pid != 0) goto parent
    code += struct.pack("<BH", 0xA2, 0)
    code += struct.pack("<BH", 0xA9, syscalls["_fork"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0xC9, 0)
    code += bytes([0xD0, 23])
    # Child (23 bytes): write(fd, child_msg, len); _exit(0)
    code += struct.pack("<BH", 0xF4, len(child_msg))
    code += struct.pack("<BH", 0xAE, fd_slot)
    code += struct.pack("<BH", 0xA0, child_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68])
    code += struct.pack("<BH", 0xA2, 0)
    code += struct.pack("<BH", 0xA9, syscalls.get("__exit", 0))
    code += bytes([0x00, 0x00])
    # Parent: write(fd, parent_msg, len); wai; bra -3
    code += struct.pack("<BH", 0xF4, len(parent_msg))
    code += struct.pack("<BH", 0xAE, fd_slot)
    code += struct.pack("<BH", 0xA0, parent_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])
    assert len(code) == code_len
    code += path_str + child_msg + parent_msg
    return _pack_exec(code)


def _create_rootfs_sd_image(img_path: Path, init_bin: bytes, extra_files: dict[str, bytes] | None = None) -> None:
    total_sectors = PART_LBA + FS_BLOCKS
    with img_path.open("wb") as f:
        f.truncate(total_sectors * 512)
        mbr = bytearray(512)
        struct.pack_into("<BBBBBBBBII", mbr, 0x1BE, 0x80, 0, 1, 0, 0x7F, 0, 1, 0, PART_LBA, FS_BLOCKS)
        struct.pack_into("<H", mbr, 510, 0xAA55)
        f.seek(0)
        f.write(mbr)

        inodes = bytearray(512)
        struct.pack_into("<HHHHIIIIH", inodes, 64, 0x41ED, 2, 0, 0, 160, 0, 0, 0, 64)
        struct.pack_into("<HHHHIIIIH", inodes, 192, 0x21B6, 1, 0, 0, 0, 0, 0, 0, BOOT_TTY)
        struct.pack_into("<HHHHIIIIH", inodes, 256, 0x61B6, 1, 0, 0, 0, 0, 0, 0, 1)

        rootdir = bytearray(512)
        struct.pack_into("<H30s", rootdir, 0, 1, b".")
        struct.pack_into("<H30s", rootdir, 32, 1, b"..")
        struct.pack_into("<H30s", rootdir, 64, 2, b"init")
        struct.pack_into("<H30s", rootdir, 96, 3, b"tty1")
        struct.pack_into("<H30s", rootdir, 128, 4, b"hda1")

        next_blk = 65
        def _write_file_blocks(ino_idx: int, data: bytes) -> None:
            nonlocal next_blk
            nblks = max(1, (len(data) + 511) // 512)
            assert nblks <= 18, f"File too large for direct blocks: {len(data)}"
            off = ino_idx * 64
            struct.pack_into("<HHHHIIII", inodes, off, 0x81ED, 1, 0, 0, len(data), 0, 0, 0)
            for k in range(nblks):
                blk_no = next_blk
                next_blk += 1
                struct.pack_into("<H", inodes, off + 24 + k * 2, blk_no)
                blk = bytearray(512)
                chunk = data[k * 512 : (k + 1) * 512]
                blk[:len(chunk)] = chunk
                f.seek((PART_LBA + blk_no) * 512)
                f.write(blk)

        _write_file_blocks(2, init_bin)

        next_ino = 5
        dir_off = 160
        if extra_files:
            for fname, fdata in extra_files.items():
                _write_file_blocks(next_ino, fdata)
                struct.pack_into("<H30s", rootdir, dir_off, next_ino, fname.encode("ascii"))
                next_ino += 1
                dir_off += 32
            struct.pack_into("<HHHHIIIIH", inodes, 64, 0x41ED, 2, 0, 0, dir_off, 0, 0, 0, 64)

        sb = bytearray(512)
        free_blocks = [0] + list(range(next_blk, next_blk + 20))
        free_inodes = list(range(next_ino, next_ino + 20))
        struct.pack_into("<HHHH", sb, 0, SMOUNTED, 64, FS_BLOCKS, len(free_blocks))
        for idx, blk in enumerate(free_blocks):
            struct.pack_into("<H", sb, 8 + idx * 2, blk)
        struct.pack_into("<h", sb, 108, len(free_inodes))
        for idx, ino in enumerate(free_inodes):
            struct.pack_into("<H", sb, 110 + idx * 2, ino)
        struct.pack_into("<HH", sb, 216, len(free_blocks) - 1, len(free_inodes))

        f.seek((PART_LBA + 1) * 512)
        f.write(sb)
        f.seek((PART_LBA + 2) * 512)
        f.write(inodes)
        f.seek((PART_LBA + 64) * 512)
        f.write(rootdir)


def _load_intel_hex(hex_path: Path, target) -> None:
    upper = 0
    for raw_line in hex_path.read_text(encoding="ascii").splitlines():
        line = raw_line.strip()
        if not line.startswith(":"):
            continue
        bc = int(line[1:3], 16)
        addr = int(line[3:7], 16)
        rt = int(line[7:9], 16)
        if rt == 0x00:
            data = bytes(int(line[9 + i * 2 : 11 + i * 2], 16) for i in range(bc))
            full = upper + addr
            if hasattr(target, "load_binary"):
                target.load_binary(data, full)
            else:
                for i, b in enumerate(data):
                    if full + i < len(target):
                        target[full + i] = b
        elif rt == 0x04:
            upper = int(line[9:13], 16) << 16
        elif rt == 0x01:
            break


def _boot_fuzix(tmp_path: Path, init_bin: bytes, max_steps: int = 1_200_000, extra_files: dict[str, bytes] | None = None, tty_input: str | None = None, tty_trigger: str | None = None) -> tuple[str, CPU65C816, MemoryBus]:
    hex_path = _ensure_fuzix_hex()
    sd_img = tmp_path / "fuzix_root.img"
    _create_rootfs_sd_image(sd_img, init_bin, extra_files=extra_files)
    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)
    sent_bootdev = False
    sent_tty = False
    for _ in range(max_steps):
        cycles = cpu.step()
        step_cycles = cycles if isinstance(cycles, int) and cycles > 0 else 4
        if hasattr(bus, "tick"):
            bus.tick(step_cycles)
        elif hasattr(via, "tick"):
            via.tick(step_cycles)
        if not sent_bootdev and "bootdev:" in console.full_text():
            console.send_keys("hda1\r")
            sent_bootdev = True
        if tty_input and not sent_tty and (tty_trigger is None or tty_trigger in console.full_text()):
            console.send_keys(tty_input)
            sent_tty = True
        if cpu.halted:
            break
    return console.full_text(), cpu, bus


def test_fuzix_boots_and_runs_init_syscalls(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    banner = (BANNER_TEXT + "\r\n").encode("ascii")
    init_bin = _build_init_binary(syscalls, banner)
    output, cpu, _ = _boot_fuzix(tmp_path, init_bin)
    assert "Mounting root fs (root_dev=1, ro): OK" in output, output
    assert "Starting /init" in output, output
    assert BANNER_TEXT in output, output
    assert cpu.pbr == 0x01, cpu.pbr


def test_fuzix_fork_and_context_switch(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin = _build_fork_init_binary(
        syscalls,
        b"Child process running\r\n",
        b"Parent process resumed\r\n",
    )
    output, cpu, _ = _boot_fuzix(tmp_path, init_bin)
    assert "Child process running" in output, output
    assert "Parent process resumed" in output, output
    assert cpu.pbr == 0x01, cpu.pbr


def _build_waitpid_multi_fork_binary(
    syscalls: dict[str, int],
    c1_msg: bytes,
    c2_msg: bytes,
    done_msg: bytes,
) -> tuple[bytes, dict[str, int]]:
    path_str = b"/tty1\x00"
    slots = {
        "fd": 0x1100,
        "pid1": 0x1102,
        "stat1": 0x1104,
        "pid2": 0x1106,
        "stat2": 0x1108,
    }
    code = bytearray()
    # Reserve string addresses after we know code length (144 bytes)
    code_len = 144
    path_addr = 0x1010 + code_len
    c1_addr = path_addr + len(path_str)
    c2_addr = c1_addr + len(c1_msg)
    done_addr = c2_addr + len(c2_msg)

    # fd = open("/tty1", O_RDWR=2, 0)
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, path_addr)
    code += struct.pack("<BH", 0xA0, 2)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, slots["fd"])
    code += bytes([0x68])

    # Fork child 1
    code += struct.pack("<BH", 0xA2, 0)
    code += struct.pack("<BH", 0xA9, syscalls["_fork"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0xC9, 0)
    bne1_pos = len(code)
    code += bytes([0xD0, 0x00])
    # Child 1: write + _exit(42)
    code += struct.pack("<BH", 0xF4, len(c1_msg))
    code += struct.pack("<BH", 0xAE, slots["fd"])
    code += struct.pack("<BH", 0xA0, c1_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68])
    code += struct.pack("<BH", 0xA2, 42)
    code += struct.pack("<BH", 0xA9, syscalls.get("__exit", 0))
    code += bytes([0x00, 0x00])
    code[bne1_pos + 1] = len(code) - (bne1_pos + 2)

    # Fork child 2
    code += struct.pack("<BH", 0xA2, 0)
    code += struct.pack("<BH", 0xA9, syscalls["_fork"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0xC9, 0)
    bne2_pos = len(code)
    code += bytes([0xD0, 0x00])
    # Child 2: write + _exit(7)
    code += struct.pack("<BH", 0xF4, len(c2_msg))
    code += struct.pack("<BH", 0xAE, slots["fd"])
    code += struct.pack("<BH", 0xA0, c2_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68])
    code += struct.pack("<BH", 0xA2, 7)
    code += struct.pack("<BH", 0xA9, syscalls.get("__exit", 0))
    code += bytes([0x00, 0x00])
    code[bne2_pos + 1] = len(code) - (bne2_pos + 2)

    # Reap first child: pid1 = waitpid(-1, &stat1, 0)
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, 0xFFFF)
    code += struct.pack("<BH", 0xA0, slots["stat1"])
    code += struct.pack("<BH", 0xA9, syscalls["_waitpid"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, slots["pid1"])
    code += bytes([0x68])

    # Reap second child: pid2 = waitpid(-1, &stat2, 0)
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, 0xFFFF)
    code += struct.pack("<BH", 0xA0, slots["stat2"])
    code += struct.pack("<BH", 0xA9, syscalls["_waitpid"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, slots["pid2"])
    code += bytes([0x68])

    # Parent done banner + halt
    code += struct.pack("<BH", 0xF4, len(done_msg))
    code += struct.pack("<BH", 0xAE, slots["fd"])
    code += struct.pack("<BH", 0xA0, done_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])

    assert len(code) == code_len, len(code)
    code += path_str + c1_msg + c2_msg + done_msg
    return _pack_exec(code), slots


def test_fuzix_waitpid_and_multi_fork(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin, slots = _build_waitpid_multi_fork_binary(
        syscalls,
        b"Child 1 running\r\n",
        b"Child 2 running\r\n",
        b"All children reaped\r\n",
    )
    output, cpu, bus = _boot_fuzix(tmp_path, init_bin)
    assert "Child 1 running" in output, output
    assert "Child 2 running" in output, output
    assert "All children reaped" in output, output
    assert cpu.pbr == 0x01, cpu.pbr

    def read_u16(bank: int, addr: int) -> int:
        base = (bank << 16) + addr
        return bus.ram[base] | (bus.ram[base + 1] << 8)

    pid1 = read_u16(1, slots["pid1"])
    stat1 = read_u16(1, slots["stat1"])
    pid2 = read_u16(1, slots["pid2"])
    stat2 = read_u16(1, slots["stat2"])
    assert {pid1, pid2} == {2, 3}, (pid1, pid2)
    assert {stat1, stat2} == {42 << 8, 7 << 8}, (hex(stat1), hex(stat2))


def _build_preempt_init_binary(syscalls: dict[str, int]) -> tuple[bytes, int]:
    counter_addr = 0x1110
    code = bytearray()
    # pid = fork(0)
    code += struct.pack("<BH", 0xA2, 0)
    code += struct.pack("<BH", 0xA9, syscalls["_fork"])
    code += bytes([0x00, 0x00])
    # Both parent (Bank 1) and child (Bank 2) spin in a pure CPU-bound loop
    # incrementing their own bank-local counter at $0210 with zero syscalls.
    # INC abs ($EE lo hi) + BRA -5 ($80 $FB)
    code += struct.pack("<BH", 0xEE, counter_addr)
    code += bytes([0x80, 0xFB])
    return _pack_exec(code), counter_addr


def test_fuzix_timer_preemption(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin, counter_addr = _build_preempt_init_binary(syscalls)
    output, _, bus = _boot_fuzix(tmp_path, init_bin, max_steps=2_200_000)
    assert "Starting /init" in output, output

    def read_u16(bank: int, addr: int) -> int:
        base = (bank << 16) + addr
        return bus.ram[base] | (bus.ram[base + 1] << 8)

    parent_count = read_u16(1, counter_addr)
    child_count = read_u16(2, counter_addr)
    assert parent_count > 0, f"Parent was never scheduled (child={child_count})"
    assert child_count > 0, f"Child was never scheduled (parent={parent_count})"


def _build_tty_echo_binary(syscalls: dict[str, int]) -> bytes:
    path_str = b"/tty1\x00"
    ready_str = b"READY>\r\n"
    prefix_str = b"ECHO:"
    fd_slot = 0x1100
    n_slot = 0x1102
    buf_addr = 0x1120

    code = bytearray()
    code_len = 85
    path_addr = 0x1010 + code_len
    ready_addr = path_addr + len(path_str)
    prefix_addr = ready_addr + len(ready_str)

    # fd = open("/tty1", O_RDWR=2, 0)
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, path_addr)
    code += struct.pack("<BH", 0xA0, 2)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, fd_slot)
    code += bytes([0x68])

    # write(fd, "READY>\r\n", len)
    code += struct.pack("<BH", 0xF4, len(ready_str))
    code += struct.pack("<BH", 0xAE, fd_slot)
    code += struct.pack("<BH", 0xA0, ready_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68])

    # n = read(fd, buf_addr, 32)
    code += struct.pack("<BH", 0xF4, 32)
    code += struct.pack("<BH", 0xAE, fd_slot)
    code += struct.pack("<BH", 0xA0, buf_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_read"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, n_slot)
    code += bytes([0x68])

    # write(fd, "ECHO:", 5)
    code += struct.pack("<BH", 0xF4, len(prefix_str))
    code += struct.pack("<BH", 0xAE, fd_slot)
    code += struct.pack("<BH", 0xA0, prefix_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68])

    # write(fd, buf_addr, n)
    code += struct.pack("<BH", 0xAD, n_slot)
    code += bytes([0x48])  # PHA (push n as arg2)
    code += struct.pack("<BH", 0xAE, fd_slot)
    code += struct.pack("<BH", 0xA0, buf_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])

    assert len(code) == code_len, len(code)
    code += path_str + ready_str + prefix_str
    return _pack_exec(code)


def test_fuzix_tty_read_and_echo(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin = _build_tty_echo_binary(syscalls)
    hex_path = _ensure_fuzix_hex()
    sd_img = tmp_path / "fuzix_root.img"
    _create_rootfs_sd_image(sd_img, init_bin)

    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)

    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    sent_root = False
    sent_line = False
    for _ in range(1_200_000):
        c = cpu.step()
        via.tick(c if isinstance(c, int) and c > 0 else 4)
        out = console.full_text()
        if not sent_root and "bootdev:" in out:
            console.send_keys("hda1\r")
            sent_root = True
        elif not sent_line and "READY>" in out:
            console.send_keys("hello neo\r")
            sent_line = True
        if cpu.halted:
            break

    output = console.full_text()
    assert "READY>" in output, output
    assert "ECHO:hello neo" in output, output


def _build_sd_write_readback_binary(syscalls: dict[str, int]) -> bytes:
    root_str = b"/hda1\x00"
    tty_str = b"/tty1\x00"
    file_str = b"/out.txt\x00"
    payload = b"SD write OK\r\n"
    tty_fd = 0x1100
    file_fd = 0x1102
    n_slot = 0x1104
    buf_addr = 0x1120

    code = bytearray()
    code_len = 130
    root_addr = 0x1010 + code_len
    tty_addr = root_addr + len(root_str)
    file_addr = tty_addr + len(tty_str)
    pay_addr = file_addr + len(file_str)

    # _umount("/hda1", MS_REMOUNT=128) -> switch rootfs from ro to rw
    code += struct.pack("<BH", 0xA2, root_addr)
    code += struct.pack("<BH", 0xA0, 128)
    code += struct.pack("<BH", 0xA9, syscalls["_umount"])
    code += bytes([0x00, 0x00])

    # tty_fd = open("/tty1", O_RDWR=2, 0)
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, tty_addr)
    code += struct.pack("<BH", 0xA0, 2)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, tty_fd)
    code += bytes([0x68])

    # file_fd = open("/out.txt", O_RDWR|O_CREAT|O_TRUNC = 0x0302, 0644 = 0x01A4)
    code += struct.pack("<BH", 0xF4, 0x01A4)
    code += struct.pack("<BH", 0xA2, file_addr)
    code += struct.pack("<BH", 0xA0, 0x0302)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, file_fd)
    code += bytes([0x68])

    # write(file_fd, payload, len(payload))
    code += struct.pack("<BH", 0xF4, len(payload))
    code += struct.pack("<BH", 0xAE, file_fd)
    code += struct.pack("<BH", 0xA0, pay_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68])

    # close(file_fd)
    code += struct.pack("<BH", 0xAE, file_fd)
    code += struct.pack("<BH", 0xA9, syscalls["_close"])
    code += bytes([0x00, 0x00])

    # sync()
    code += struct.pack("<BH", 0xA9, syscalls["_sync"])
    code += bytes([0x00, 0x00])

    # file_fd = open("/out.txt", O_RDONLY=0, 0)
    code += struct.pack("<BH", 0xF4, 0)
    code += struct.pack("<BH", 0xA2, file_addr)
    code += struct.pack("<BH", 0xA0, 0)
    code += struct.pack("<BH", 0xA9, syscalls["_open"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, file_fd)
    code += bytes([0x68])

    # n = read(file_fd, buf_addr, 32)
    code += struct.pack("<BH", 0xF4, 32)
    code += struct.pack("<BH", 0xAE, file_fd)
    code += struct.pack("<BH", 0xA0, buf_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_read"])
    code += bytes([0x00, 0x00])
    code += struct.pack("<BH", 0x8D, n_slot)
    code += bytes([0x68])

    # write(tty_fd, buf_addr, n)
    code += struct.pack("<BH", 0xAD, n_slot)
    code += bytes([0x48])
    code += struct.pack("<BH", 0xAE, tty_fd)
    code += struct.pack("<BH", 0xA0, buf_addr)
    code += struct.pack("<BH", 0xA9, syscalls["_write"])
    code += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])

    assert len(code) == code_len, len(code)
    code += root_str + tty_str + file_str + payload
    return _pack_exec(code)


def test_fuzix_sd_file_write_and_readback(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin = _build_sd_write_readback_binary(syscalls)
    output, _, _ = _boot_fuzix(tmp_path, init_bin)
    assert "SD write OK" in output, output
    img_bytes = (tmp_path / "fuzix_root.img").read_bytes()
    assert b"SD write OK\r\n" in img_bytes


def _build_pipe_brk_binary(syscalls: dict[str, int]) -> bytes:
    hda1_str = b"/hda1\x00"
    tty_str = b"/tty1\x00"
    pipe_msg = b"PIPE_OK\r\n"
    tty_fd = 0x1100
    brk_ptr = 0x1102
    pipe_fds = 0x1110  # [0]=read fd, [2]=write fd
    n_slot = 0x1114
    buf_addr = 0x1120

    def assemble(data_base: int) -> bytearray:
        hda1_addr = data_base
        tty_addr = hda1_addr + len(hda1_str)
        pmsg_addr = tty_addr + len(tty_str)
        c = bytearray()

        # _umount("/hda1", 128) -> rw rootfs (required by _pipe)
        c += struct.pack("<BH", 0xA2, hda1_addr)
        c += struct.pack("<BH", 0xA0, 128)
        c += struct.pack("<BH", 0xA9, syscalls["_umount"])
        c += bytes([0x00, 0x00])

        # tty_fd = open("/tty1", O_RDWR=2, 0)
        c += struct.pack("<BH", 0xF4, 0)
        c += struct.pack("<BH", 0xA2, tty_addr)
        c += struct.pack("<BH", 0xA0, 2)
        c += struct.pack("<BH", 0xA9, syscalls["_open"])
        c += bytes([0x00, 0x00])
        c += struct.pack("<BH", 0x8D, tty_fd)
        c += bytes([0x68])

        # p = sbrk(0x0100)
        c += struct.pack("<BH", 0xA2, 0x0100)
        c += struct.pack("<BH", 0xA9, syscalls["_sbrk"])
        c += bytes([0x00, 0x00])
        c += struct.pack("<BH", 0x8D, brk_ptr)

        # Write "BRK:" into newly allocated heap at *brk_ptr and print it
        c += bytes([0xAA])  # TAX (X = oldbrk)
        c += struct.pack("<BH", 0xA9, 0x5242)  # "BR"
        c += struct.pack("<BH", 0x9D, 0x0000)  # STA 0,X
        c += struct.pack("<BH", 0xA9, 0x3A4B)  # "K:"
        c += struct.pack("<BH", 0x9D, 0x0002)  # STA 2,X
        c += struct.pack("<BH", 0xF4, 4)
        c += struct.pack("<BH", 0xAE, tty_fd)
        c += struct.pack("<BH", 0xAC, brk_ptr)
        c += struct.pack("<BH", 0xA9, syscalls["_write"])
        c += bytes([0x00, 0x00, 0x68])

        # pipe(pipe_fds)
        c += struct.pack("<BH", 0xA2, pipe_fds)
        c += struct.pack("<BH", 0xA9, syscalls["_pipe"])
        c += bytes([0x00, 0x00])

        # fork(flags=0)
        c += struct.pack("<BH", 0xA2, 0)
        c += struct.pack("<BH", 0xA9, syscalls["_fork"])
        c += bytes([0x00, 0x00])
        c += struct.pack("<BH", 0xC9, 0x0000)
        bne_pos = len(c)
        c += bytes([0xD0, 0x00])  # BNE parent

        # Child: write(pipe_fds[1], pipe_msg, len), exit(0)
        c += struct.pack("<BH", 0xF4, len(pipe_msg))
        c += struct.pack("<BH", 0xAE, pipe_fds + 2)
        c += struct.pack("<BH", 0xA0, pmsg_addr)
        c += struct.pack("<BH", 0xA9, syscalls["_write"])
        c += bytes([0x00, 0x00, 0x68])
        c += struct.pack("<BH", 0xA2, 0)
        c += struct.pack("<BH", 0xA9, syscalls["__exit"])
        c += bytes([0x00, 0x00])

        # Parent: close(pipe_fds[1]), n = read(pipe_fds[0], buf, 32), write(tty_fd, buf, n), halt
        parent_pos = len(c)
        c[bne_pos + 1] = parent_pos - (bne_pos + 2)
        c += struct.pack("<BH", 0xAE, pipe_fds + 2)
        c += struct.pack("<BH", 0xA9, syscalls["_close"])
        c += bytes([0x00, 0x00])
        c += struct.pack("<BH", 0xF4, 32)
        c += struct.pack("<BH", 0xAE, pipe_fds)
        c += struct.pack("<BH", 0xA0, buf_addr)
        c += struct.pack("<BH", 0xA9, syscalls["_read"])
        c += bytes([0x00, 0x00])
        c += struct.pack("<BH", 0x8D, n_slot)
        c += bytes([0x68])
        c += struct.pack("<BH", 0xAD, n_slot)
        c += bytes([0x48])
        c += struct.pack("<BH", 0xAE, tty_fd)
        c += struct.pack("<BH", 0xA0, buf_addr)
        c += struct.pack("<BH", 0xA9, syscalls["_write"])
        c += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])
        return c

    code_len = len(assemble(0x1010))
    code = assemble(0x1010 + code_len)
    code += hda1_str + tty_str + pipe_msg
    return _pack_exec(code)


def test_fuzix_pipe_and_brk(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin = _build_pipe_brk_binary(syscalls)
    output, _, _ = _boot_fuzix(tmp_path, init_bin)
    assert "BRK:PIPE_OK" in output, output


def _build_execve_init_binary(syscalls: dict[str, int]) -> bytes:
    tty_str = b"/tty1\x00"
    child_str = b"/child\x00"
    arg1_str = b"ARG1\x00"
    argv_tbl = 0x1100
    envp_tbl = 0x1110

    def assemble(data_base: int) -> bytearray:
        tty_addr = data_base
        child_addr = tty_addr + len(tty_str)
        arg1_addr = child_addr + len(child_str)
        c = bytearray()

        # open("/tty1", O_RDWR=2, 0) -> fd 0 (inherited by /child)
        c += struct.pack("<BH", 0xF4, 0)
        c += struct.pack("<BH", 0xA2, tty_addr)
        c += struct.pack("<BH", 0xA0, 2)
        c += struct.pack("<BH", 0xA9, syscalls["_open"])
        c += bytes([0x00, 0x00, 0x68])

        # Build argv = ["/child", "ARG1", NULL] and envp = [NULL]
        c += struct.pack("<BH", 0xA9, child_addr)
        c += struct.pack("<BH", 0x8D, argv_tbl)
        c += struct.pack("<BH", 0xA9, arg1_addr)
        c += struct.pack("<BH", 0x8D, argv_tbl + 2)
        c += struct.pack("<BH", 0xA9, 0)
        c += struct.pack("<BH", 0x8D, argv_tbl + 4)
        c += struct.pack("<BH", 0x8D, envp_tbl)

        # execve("/child", argv_tbl, envp_tbl)
        c += struct.pack("<BH", 0xF4, envp_tbl)
        c += struct.pack("<BH", 0xA2, child_addr)
        c += struct.pack("<BH", 0xA0, argv_tbl)
        c += struct.pack("<BH", 0xA9, syscalls["_execve"])
        c += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])
        return c

    code_len = len(assemble(0x1010))
    code = assemble(0x1010 + code_len)
    code += tty_str + child_str + arg1_str
    return _pack_exec(code)


def _build_execve_child_binary(syscalls: dict[str, int]) -> bytes:
    prefix_str = b"EXEC:"
    arg1_ptr = 0x1100

    def assemble(data_base: int) -> bytearray:
        prefix_addr = data_base
        c = bytearray()

        # On entry, X = udata.u_isp ([argc, argv, envp...])
        c += struct.pack("<BH", 0xBD, 0x0000)  # LDA 0,X (argc)
        c += struct.pack("<BH", 0xC9, 0x0002)  # CMP #2
        c += bytes([0xF0, 0x03, 0xCB, 0x80, 0xFD])  # BEQ +3; else WAI/BRA
        c += struct.pack("<BH", 0xBD, 0x0002)  # LDA 2,X (argv)
        c += bytes([0xAA])                     # TAX (X = argv)
        c += struct.pack("<BH", 0xBD, 0x0002)  # LDA 2,X (argv[1])
        c += struct.pack("<BH", 0x8D, arg1_ptr)

        # write(0, "EXEC:", 5)
        c += struct.pack("<BH", 0xF4, len(prefix_str))
        c += struct.pack("<BH", 0xA2, 0)
        c += struct.pack("<BH", 0xA0, prefix_addr)
        c += struct.pack("<BH", 0xA9, syscalls["_write"])
        c += bytes([0x00, 0x00, 0x68])

        # write(0, argv[1], 4)
        c += struct.pack("<BH", 0xF4, 4)
        c += struct.pack("<BH", 0xA2, 0)
        c += struct.pack("<BH", 0xAC, arg1_ptr)
        c += struct.pack("<BH", 0xA9, syscalls["_write"])
        c += bytes([0x00, 0x00, 0x68, 0xCB, 0x80, 0xFD])
        return c

    code_len = len(assemble(0x1010))
    code = assemble(0x1010 + code_len)
    code += prefix_str
    return _pack_exec(code)


def test_fuzix_execve_with_argv(tmp_path: Path) -> None:
    syscalls = _lookup_syscalls()
    init_bin = _build_execve_init_binary(syscalls)
    child_bin = _build_execve_child_binary(syscalls)
    output, _, _ = _boot_fuzix(tmp_path, init_bin, extra_files={"child": child_bin})
    assert "EXEC:ARG1" in output, output


def test_fuzix_c_userland_init(tmp_path: Path) -> None:
    import sys
    sys.path.insert(0, str(Path("fuzix/userland").resolve()))
    from build_bin import build_fuzix_c_binary

    init_bin = build_fuzix_c_binary([Path("fuzix/userland/init_test.c")])
    assert len(init_bin) <= 18 * 512, f"init_test.bin too large for 1-block test rootfs: {len(init_bin)}"
    output, _, _ = _boot_fuzix(tmp_path, init_bin)
    assert "C_INIT_OK" in output, output
    assert "C_CHILD_OK" in output, output
    assert "C_FORK_OK" in output, output


def test_fuzix_c_shell(tmp_path: Path) -> None:
    import sys
    sys.path.insert(0, str(Path("fuzix/userland").resolve()))
    from build_bin import build_fuzix_c_binary

    sh_bin = build_fuzix_c_binary([Path("fuzix/userland/sh.c")])
    echo_bin = build_fuzix_c_binary([Path("fuzix/userland/echo.c")])
    output, _, _ = _boot_fuzix(
        tmp_path,
        sh_bin,
        extra_files={"echo": echo_bin},
        tty_input="/echo hello fuzix\rexit\r",
        tty_trigger="SH_READY",
        max_steps=3_000_000,
    )
    assert "SH_READY" in output, output
    assert "hello fuzix" in output, output
    assert "SH_BYE" in output, output


def test_fuzix_standalone_sd_image(tmp_path: Path) -> None:
    import sys
    sys.path.insert(0, str(Path("fuzix/tools").resolve()))
    from mk_sdcard import build_sd_image

    sd_img = tmp_path / "standalone_sd.img"
    build_sd_image(sd_img, fs_blocks=512)

    hex_path = _ensure_fuzix_hex()
    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    cmds = ["ls /bin\r", "cat /README.txt\r", "echo standalone_ok\r"]
    for _ in range(25_000_000):
        cycles = cpu.step()
        step_cycles = cycles if isinstance(cycles, int) and cycles > 0 else 4
        if hasattr(bus, "tick"):
            bus.tick(step_cycles)
        elif hasattr(via, "tick"):
            via.tick(step_cycles)
        out = console.full_text()
        if not sent_bootdev and "bootdev:" in out:
            console.send_keys("hda1\r")
            sent_bootdev = True
        elif sent_bootdev and not sent_login and "login: " in out:
            console.send_keys("root\r")
            sent_login = True
        elif sent_login and cmd_idx < len(cmds) and out.count("$ ") > cmd_idx:
            console.send_keys(cmds[cmd_idx])
            cmd_idx += 1
        if "standalone_ok" in out and out.count("$ ") >= 4:
            break
        if cpu.halted:
            break

    output = console.full_text()
    assert "AIM-65 NEO FUZIX userland init" in output, output
    assert "SH_READY" in output, output
    assert "cat" in output and "echo" in output, output
    assert "AIM-65 NEO FUZIX Standalone SD Image" in output, output
    assert "standalone_ok" in output, output


def test_fuzix_v7ls_large_model(tmp_path: Path) -> None:
    import sys
    sys.path.insert(0, str(Path("fuzix/tools").resolve()))
    from mk_sdcard import build_sd_image

    v7ls_bin = Path("fuzix/userland/bin/ls.bin")
    if not v7ls_bin.exists():
        v7ls_bin = Path("fuzix/userland/v7ls.bin")
    assert v7ls_bin.exists(), "Run `make fuzix` to build fuzix/userland/bin/ls.bin first"

    sd_img = tmp_path / "v7ls_sd.img"
    build_sd_image(sd_img, fs_blocks=512, extra_bins={"v7ls": v7ls_bin.read_bytes()})

    hex_path = _ensure_fuzix_hex()
    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    cmds = ["v7ls -l /\r", "echo v7ls_done\r"]
    for _ in range(25_000_000):
        cycles = cpu.step()
        step_cycles = cycles if isinstance(cycles, int) and cycles > 0 else 4
        if hasattr(bus, "tick"):
            bus.tick(step_cycles)
        elif hasattr(via, "tick"):
            via.tick(step_cycles)
        out = console.full_text()
        if not sent_bootdev and "bootdev:" in out:
            console.send_keys("hda1\r")
            sent_bootdev = True
        elif sent_bootdev and not sent_login and "login: " in out:
            console.send_keys("root\r")
            sent_login = True
        elif sent_login and cmd_idx < len(cmds) and out.count("$ ") > cmd_idx:
            console.send_keys(cmds[cmd_idx])
            cmd_idx += 1
        if "v7ls_done" in out and out.count("$ ") >= 3:
            break
        if cpu.halted:
            break

    output = console.full_text()
    print("\n--- V7LS CONSOLE OUTPUT ---\n" + output + "\n---------------------------")
    assert "SH_READY" in output, output
    assert "README.txt" in output, output
    assert "root" in output, output
    assert "v7ls_done" in output, output


def test_fuzix_v7sh_bourne_shell(tmp_path: Path) -> None:
    import sys
    sys.path.insert(0, str(Path("fuzix/tools").resolve()))
    from mk_sdcard import build_sd_image

    v7sh_bin = Path("fuzix/userland/bin/sh.bin")
    if not v7sh_bin.exists():
        v7sh_bin = Path("fuzix/userland/v7sh.bin")
    v7ls_bin = Path("fuzix/userland/bin/ls.bin")
    if not v7ls_bin.exists():
        v7ls_bin = Path("fuzix/userland/v7ls.bin")
    assert v7sh_bin.exists(), "Run `make fuzix` to build fuzix/userland/bin/sh.bin first"
    assert v7ls_bin.exists(), "Run `make fuzix` to build fuzix/userland/bin/ls.bin first"

    sd_img = tmp_path / "v7sh_sd.img"
    build_sd_image(
        sd_img,
        fs_blocks=1024,
        extra_bins={
            "v7sh": v7sh_bin.read_bytes(),
            "v7ls": v7ls_bin.read_bytes(),
        },
    )

    hex_path = _ensure_fuzix_hex()
    bus = MemoryBus(system="neo")
    console = MemoryConsoleAdapter()
    uart = XR68M752(base=0xA900, console=console, host_terminal=False)
    via = VIA6522(base=0xA800)
    sd = SDControllerCPLD(base=0xA0E0, image_path=str(sd_img))
    bus.register_device(uart)
    bus.register_device(via)
    bus.register_device(sd)
    _load_intel_hex(hex_path, bus)
    cpu = CPU65C816(bus)
    bus.set_cpu(cpu)
    cpu.irq_check = lambda: via.irq_active
    cpu.reset()
    cpu.pc = bus.ram[0xFFFC] | (bus.ram[0xFFFD] << 8)

    sent_bootdev = False
    sent_login = False
    sent_v7sh = False
    cmd_idx = 0
    cmds = [
        "X=neo; /bin/echo var_$X\r",
        "/bin/v7ls /\r",
        "/bin/echo redir_ok > /sh_out\r",
        "/bin/cat /sh_out\r",
        "/bin/v7ls / | /bin/cat\r",
        "/bin/echo v7sh_done\r",
    ]
    for step in range(25_000_000):
        cycles = cpu.step()
        step_cycles = cycles if isinstance(cycles, int) and cycles > 0 else 4
        if hasattr(bus, "tick"):
            bus.tick(step_cycles)
        elif hasattr(via, "tick"):
            via.tick(step_cycles)
        if step & 0xFFF:
            continue
        out = console.full_text()
        if not sent_bootdev and "bootdev:" in out:
            console.send_keys("hda1\r")
            sent_bootdev = True
        elif sent_bootdev and not sent_login and "login: " in out:
            console.send_keys("root\r")
            sent_login = True
        elif sent_login and not sent_v7sh and "$ " in out:
            console.send_keys("/bin/v7sh\r")
            sent_v7sh = True
        elif sent_v7sh and cmd_idx < len(cmds) and out.count("# ") > cmd_idx:
            console.send_keys(cmds[cmd_idx])
            cmd_idx += 1
        if cmd_idx >= len(cmds) and out.count("# ") > len(cmds):
            break
        if cpu.halted:
            break

    output = console.full_text()
    print("\n--- V7SH CONSOLE OUTPUT ---\n" + output + "\n---------------------------")
    assert "var_neo" in output, output
    assert "README.txt" in output, output
    assert "cannot create" not in output, output
    assert "cannot open /sh_out" not in output, output
    assert "cannot make pipe" not in output, output
    assert "\nredir_ok" in output, output
    assert "v7sh_done" in output, output
