#!/usr/bin/env python3
"""Build a standalone bootable FUZIX SD card image for AIM-65 NEO.

Compiles all C userland binaries via Calypsi (init, sh, echo, cat, ls) and
formats an MBR + FUZIX v1 root filesystem on partition 1 (hda1) containing:
  /init
  /dev/tty1, /dev/hda1
  /bin/sh, /bin/echo, /bin/cat, /bin/ls
  /etc/motd, /README.txt
"""
from __future__ import annotations

import argparse
import struct
import time
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
UDIR = REPO_ROOT / "fuzix" / "userland"
sys.path.insert(0, str(UDIR))


import subprocess, tempfile

CC_SMALL = [
    "cc65816", "--core=65816", "--code-model=small", "--data-model=small",
    "-O1", "--no-cross-call", "-D__STDC__", "-D__SIZE_T_DEFINED",
    f"-I{REPO_ROOT / 'fuzix' / 'build' / 'libc' / 'include'}",
    f"-I{REPO_ROOT / 'fuzix' / 'upstream' / 'fuzix-65816' / 'Library' / 'include'}",
    f"-I{UDIR}",
]

def _parse_ihex_001010(hex_path: Path) -> bytes:
    mem: dict[int, int] = {}
    base = 0
    for line in hex_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith(":"):
            continue
        count = int(line[1:3], 16)
        addr = int(line[3:7], 16)
        rtype = int(line[7:9], 16)
        if rtype == 0x00:
            for i in range(count):
                mem[base + addr + i] = int(line[9 + 2 * i : 11 + 2 * i], 16)
        elif rtype == 0x04:
            base = int(line[9:13], 16) << 16
        elif rtype == 0x01:
            break
    addrs = sorted(a for a in mem if 0x001010 <= a < 0x00F000)
    assert addrs and addrs[0] == 0x001010, f"Unexpected load address: {[hex(a) for a in addrs[:4]]}"
    end = addrs[-1] + 1
    img = bytearray(end - 0x001010)
    for a in addrs:
        img[a - 0x001010] = mem[a]
    return bytes(img)

def build_small_1000_binary(name: str, src: Path, out_bin: Path | None = None) -> bytes:
    import os
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        objs: list[str] = []
        for s_name in ("crt0.s", "syscalls.s"):
            s_obj = td_p / (s_name + ".o")
            subprocess.run(
                ["as65816", "--core=65816", "--code-model=small", "--data-model=small",
                 "-o", str(s_obj), str(UDIR / s_name)],
                check=True,
            )
            objs.append(str(s_obj))
        obj = td_p / f"{name}.o"
        subprocess.run(
            ["cc65816", "--core=65816", "--code-model=small", "--data-model=small",
             "-O1", "--no-cross-call", f"-I{UDIR}", "-o", str(obj), str(src)],
            check=True,
        )
        objs.append(str(obj))

        scm = td_p / "user_1000.scm"
        scm.write_text(
            "(define memories\n  '( (memory DirectPage (address (#x000600 . #x0006ff)) (type ram)\n"
            "      (section (registers ztiny)))\n"
            "    (memory UserImage (address (#x001010 . #x00bfff)) (type ram)\n"
            "      (section (entry #x001010) code cdata switch data idata data_init_table))\n"
            "    (memory UserBss (address (#x00c000 . #x00efff)) (type ram)\n"
            "      (section zdata bss zbss common))\n"
            "    (base-address _DirectPageStart DirectPage 0)\n  ))\n",
            encoding="utf-8",
        )
        hex_out = td_p / "prog.hex"
        subprocess.run(
            ["ln65816", str(scm), *objs,
             "--cstartup=fuzix_user", "-o", str(hex_out), "--output-format=intel-hex"],
            check=True,
        )
        body = _parse_ihex_001010(hex_out)

    # PROGLOAD = 0x1000 (a_base = 0x10), a_size = 0xE0 (top = 0xF000)
    hdr = struct.pack("<HBBBBHHHBBBB", 0x80A8, 3, 2, 0x10, 0, 16 + len(body), 0, 0x2000, 0x10, 0xE0, 0, 0)
    data = hdr + body
    if out_bin is not None:
        out_bin.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_bin.with_name(f".{out_bin.name}.{os.getpid()}.tmp")
        tmp_out.write_bytes(data)
        tmp_out.replace(out_bin)
    return data


PART_LBA = 2048
SMOUNTED = 12742
BOOT_TTY = (2 << 8) | 1  # major 2, minor 1 (/dev/tty1)
HDA_DEV  = (0 << 8) | 0  # major 0, minor 0 (/dev/hda)
HDA1_DEV = (0 << 8) | 1  # major 0, minor 1 (/dev/hda1)
HDA2_DEV = (0 << 8) | 2  # major 0, minor 2 (/dev/hda2)
HDA3_DEV = (0 << 8) | 3  # major 0, minor 3 (/dev/hda3)
HDA4_DEV = (0 << 8) | 4  # major 0, minor 4 (/dev/hda4)

S_IFDIR = 0x4000
S_IFREG = 0x8000
S_IFCHR = 0x2000
S_IFBLK = 0x6000


def build_sd_image(
    out_path: Path,
    fs_blocks: int = 8192,
    extra_bins: dict[str, bytes] | None = None,
    extra_files: dict[str, bytes] | None = None,
    include_man: bool | None = None,
) -> None:
    if not (64 <= fs_blocks <= 65535):
        raise ValueError(f"fs_blocks={fs_blocks} out of FUZIX 16-bit blk512 range (64..65535)")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print("[1/3] Compiling FUZIX C userland binaries with Calypsi...")
    bins: dict[str, bytes] = {}
    eb_keys = set(extra_bins.keys()) if extra_bins else set()
    from build_userland import build_app, LIBC_DIR
    init_login_src = UDIR / "init_login.c"
    init_bin_path = UDIR / "init.bin"
    build_app("init", [init_login_src], init_bin_path)
    bins["init"] = init_bin_path.read_bytes()
    print(f"      - {'init':6s} -> {init_bin_path.relative_to(REPO_ROOT)} ({len(bins['init'])} bytes, large-model inittab+login)")

    for name in ("sh", "echo", "cat", "ls"):
        if name in eb_keys:
            continue
        src = UDIR / f"{name}.c"
        if name == "ls":
            # Modernized ls.c links against FUZIX libc (built by build_userland.py)
            prebuilt = UDIR / "bin" / "ls.bin"
            if not prebuilt.is_file() or prebuilt.stat().st_mtime < src.stat().st_mtime:
                build_app("ls", [src], prebuilt)
            data = prebuilt.read_bytes()
            magic = struct.unpack_from("<H", data, 0)[0]
            assert magic == 0x80A8, f"{name}.bin bad magic: {magic:#x}"
            bins[name] = data
            print(f"      - {name:6s} -> {prebuilt.relative_to(REPO_ROOT)} ({len(data)} bytes, large-model)")
            continue
        out_bin = UDIR / f"{name}.bin"
        data = build_small_1000_binary(name, src, out_bin)
        magic = struct.unpack_from("<H", data, 0)[0]
        assert magic == 0x80A8, f"{name}.bin bad magic: {magic:#x}"
        bins[name] = data
        print(f"      - {name:6s} -> {out_bin.relative_to(REPO_ROOT)} ({len(data)} bytes, magic=0x{magic:04X})")

    print(f"[2/3] Formatting FUZIX filesystem ({fs_blocks} blocks @ 512B)...")
    inode_blocks = min(512, max(62, fs_blocks // 64))
    first_data_blk = 2 + inode_blocks  # block 64

    inodes = bytearray(inode_blocks * 512)
    data_blocks: dict[int, bytes] = {}

    next_ino = 1  # 1-based; inode 1 is root dir
    next_blk = first_data_blk

    def alloc_ino() -> int:
        nonlocal next_ino
        ino = next_ino
        next_ino += 1
        assert ino < inode_blocks * 8, "Out of inodes"
        return ino

    def alloc_blk(payload: bytes = b"") -> int:
        nonlocal next_blk
        b = next_blk
        next_blk += 1
        assert b < fs_blocks, "Out of filesystem blocks"
        buf = bytearray(512)
        buf[: len(payload)] = payload[:512]
        data_blocks[b] = bytes(buf)
        return b

    def write_inode(ino: int, mode: int, nlink: int, size: int, blks: list[int], uid: int = 0, gid: int = 0) -> None:
        assert len(blks) <= 18 + 256 + 256 * 256, f"File exceeds double-indirect limit ({len(blks)} blocks)"
        off = ino * 64
        ts = int(time.time())
        struct.pack_into("<HHHHIIII", inodes, off, mode, nlink, uid, gid, size, ts, ts, ts)
        for idx, b in enumerate(blks[:18]):
            struct.pack_into("<H", inodes, off + 24 + idx * 2, b)
        if len(blks) > 18:
            ind_buf = bytearray(512)
            for idx, b in enumerate(blks[18 : 18 + 256]):
                struct.pack_into("<H", ind_buf, idx * 2, b)
            ind_blk = alloc_blk(bytes(ind_buf))
            struct.pack_into("<H", inodes, off + 24 + 18 * 2, ind_blk)
        if len(blks) > 18 + 256:
            dind_buf = bytearray(512)
            rem = blks[18 + 256 :]
            for mid_idx in range(0, len(rem), 256):
                mid_buf = bytearray(512)
                for idx, b in enumerate(rem[mid_idx : mid_idx + 256]):
                    struct.pack_into("<H", mid_buf, idx * 2, b)
                mid_blk = alloc_blk(bytes(mid_buf))
                struct.pack_into("<H", dind_buf, (mid_idx // 256) * 2, mid_blk)
            dind_blk = alloc_blk(bytes(dind_buf))
            struct.pack_into("<H", inodes, off + 24 + 19 * 2, dind_blk)

    def make_reg_file(content: bytes, mode: int = S_IFREG | 0o755) -> int:
        ino = alloc_ino()
        nblks = max(1, (len(content) + 511) // 512) if len(content) > 0 else 0
        blks = [alloc_blk(content[k * 512 : (k + 1) * 512]) for k in range(nblks)]
        write_inode(ino, mode, 1, len(content), blks)
        return ino

    def make_dev_node(mode: int, rdev: int) -> int:
        ino = alloc_ino()
        write_inode(ino, mode, 1, 0, [rdev])
        return ino

    def pack_dir_entries(entries: list[tuple[int, str]]) -> tuple[int, list[int]]:
        raw = bytearray()
        for e_ino, e_name in entries:
            entry = bytearray(32)
            struct.pack_into("<H30s", entry, 0, e_ino, e_name.encode("ascii"))
            raw.extend(entry)
        nblks = max(1, (len(raw) + 511) // 512)
        blks = [alloc_blk(bytes(raw[k * 512 : (k + 1) * 512])) for k in range(nblks)]
        return len(raw), blks

    # Reserve root inode 1 and subdirectories
    root_ino = alloc_ino()  # 1
    bin_ino = alloc_ino()   # 2
    dev_ino = alloc_ino()   # 3
    etc_ino = alloc_ino()   # 4
    tmp_ino = alloc_ino()   # 5

    # Populate files and devices
    init_ino = make_reg_file(bins["init"], S_IFREG | 0o755)

    dev_tty_ino  = make_dev_node(S_IFCHR | 0o666, (2 << 8) | 0)
    dev_tty1_ino = make_dev_node(S_IFCHR | 0o666, (2 << 8) | 1)
    dev_tty2_ino = make_dev_node(S_IFCHR | 0o666, (2 << 8) | 2)
    dev_tty3_ino = make_dev_node(S_IFCHR | 0o666, (2 << 8) | 3)
    dev_tty4_ino = make_dev_node(S_IFCHR | 0o666, (2 << 8) | 4)
    dev_tty5_ino = make_dev_node(S_IFCHR | 0o666, (2 << 8) | 5)
    dev_hda_ino  = make_dev_node(S_IFBLK | 0o660, HDA_DEV)
    dev_hda1_ino = make_dev_node(S_IFBLK | 0o660, HDA1_DEV)
    dev_hda2_ino = make_dev_node(S_IFBLK | 0o660, HDA2_DEV)
    dev_hda3_ino = make_dev_node(S_IFBLK | 0o660, HDA3_DEV)
    dev_hda4_ino = make_dev_node(S_IFBLK | 0o660, HDA4_DEV)
    dev_hda_logical = [(make_dev_node(S_IFBLK | 0o660, (0 << 8) | m), f"hda{m}") for m in range(5, 16)]
    dev_null_ino = make_dev_node(S_IFCHR | 0o666, 0x0400)
    dev_zero_ino = make_dev_node(S_IFCHR | 0o666, 0x0402)
    dev_proc_ino = make_dev_node(S_IFCHR | 0o444, 0x0403)
    dev_rtc_ino  = make_dev_node(S_IFCHR | 0o644, 0x0405)
    dev_sock_inos = [make_dev_node(S_IFCHR | 0o666, (5 << 8) | m) for m in range(4)]
    dev_dosA_ino = make_dev_node(S_IFBLK | 0o660, HDA1_DEV)
    dev_dosB_ino = make_dev_node(S_IFBLK | 0o660, HDA2_DEV)

    eb = extra_bins or {}
    sh_ino = make_reg_file(eb.get("sh") or bins["sh"], S_IFREG | 0o755)
    echo_ino = make_reg_file(eb.get("echo") or bins["echo"], S_IFREG | 0o755)
    cat_ino = make_reg_file(eb.get("cat") or bins["cat"], S_IFREG | 0o755)
    ls_ino = make_reg_file(eb.get("ls") or bins["ls"], S_IFREG | 0o755)

    motd_ino = make_reg_file(
        b"Welcome to FUZIX 0.5 on AIM-65 NEO (W65C816S / Calypsi C)!\r\n"
        b"Try: ls, ls /bin, echo hello, cat /README.txt\r\n",
        S_IFREG | 0o644,
    )
    readme_ino = make_reg_file(
        b"AIM-65 NEO FUZIX Standalone SD Image\r\n"
        b"Kernel and userland compiled independently with Calypsi 65816.\r\n",
        S_IFREG | 0o644,
    )

    # Write subdirectories
    bin_entries = [
        (bin_ino, "."),
        (root_ino, ".."),
        (sh_ino, "sh"),
        (echo_ino, "echo"),
        (cat_ino, "cat"),
        (ls_ino, "ls"),
    ]
    built_inos: dict[str, int] = {
        "init": init_ino, "sh": sh_ino, "echo": echo_ino, "cat": cat_ino, "ls": ls_ino,
    }
    if extra_bins:
        for bname, bdata in extra_bins.items():
            if bname in built_inos:
                continue
            b_ino = make_reg_file(bdata, S_IFREG | (0o4755 if bname in ("su", "passwd", "sudo") else 0o755))
            built_inos[bname] = b_ino
            bin_entries.append((b_ino, bname))
    # Hard links for multi-call / standard aliases
    link_pairs = [
        ("la", "ls"),
        ("mv", "cp"), ("ln", "cp"), ("[", "test"),
        ("vi", "vile"), ("ue", "fleamacs"),
        ("halt", "reboot"), ("shutdown", "reboot"),
        ("dosdir", "dosread"), ("doswrite", "dosread"), ("dosdel", "dosread"),
        ("python3", "python"),
        ("login", "init"),
        ("getty", "init"),
    ]
    extra_links_by_ino: dict[int, int] = {}
    for alias, target in link_pairs:
        if target in built_inos:
            t_ino = built_inos[target]
            bin_entries.append((t_ino, alias))
            extra_links_by_ino[t_ino] = extra_links_by_ino.get(t_ino, 0) + 1
    bin_sz, bin_blks = pack_dir_entries(bin_entries)
    write_inode(bin_ino, S_IFDIR | 0o755, 2, bin_sz, bin_blks)
    for t_ino, inc in extra_links_by_ino.items():
        # Bump i_nlink (offset +2, uint16 LE) at slot t_ino * 64
        off = t_ino * 64 + 2
        cur_nlink = struct.unpack_from("<H", inodes, off)[0]
        struct.pack_into("<H", inodes, off, cur_nlink + inc)

    dev_sz, dev_blks = pack_dir_entries([
        (dev_ino, "."),
        (root_ino, ".."),
        (dev_tty_ino,  "tty"),
        (dev_tty1_ino, "tty1"),
        (dev_tty2_ino, "tty2"),
        (dev_tty3_ino, "tty3"),
        (dev_tty4_ino, "tty4"),
        (dev_tty5_ino, "tty5"),
        (dev_hda_ino, "hda"),
        (dev_hda1_ino, "hda1"),
        (dev_hda2_ino, "hda2"),
        (dev_hda3_ino, "hda3"),
        (dev_hda4_ino, "hda4"),
        *dev_hda_logical,
        (dev_null_ino, "null"),
        (dev_zero_ino, "zero"),
        (dev_proc_ino, "proc"),
        (dev_rtc_ino, "rtc"),
        (dev_sock_inos[0], "sock0"), (dev_sock_inos[1], "sock1"),
        (dev_sock_inos[2], "sock2"), (dev_sock_inos[3], "sock3"),
        (dev_dosA_ino, "dosA"),
        (dev_dosB_ino, "dosB"),
    ])
    write_inode(dev_ino, S_IFDIR | 0o755, 2, dev_sz, dev_blks)

    inittab_ino = make_reg_file(
        b"# AIM-65 NEO /etc/inittab\n"
        b"01:123:respawn:getty -L -h /dev/tty1\n"
        b"02:123:ondemand:getty -h /dev/tty2\n"
        b"03:123:ondemand:getty -h /dev/tty3\n"
        b"04:123:ondemand:getty -h /dev/tty4\n"
        b"05:123:ondemand:getty -h /dev/tty5\n",
        S_IFREG | 0o644,
    )
    issue_ino = make_reg_file(
        b"\r\nFUZIX 0.5 on AIM-65 NEO (W65C816S)\r\n",
        S_IFREG | 0o644,
    )
    passwd_ino = make_reg_file(
        b"root::0:0:root:/root:/bin/fsh\n"
        b"neo::100:100:NEO User:/home/neo:/bin/fsh\n",
        S_IFREG | 0o644,
    )
    group_ino = make_reg_file(
        b"root:x:0:root\n"
        b"neo:x:100:neo\n",
        S_IFREG | 0o644,
    )
    profile_ino = make_reg_file(
        b"PATH=/bin:/usr/bin:.\nCTTY=/dev/tty1\nTERM=vt100\nexport PATH CTTY TERM\n",
        S_IFREG | 0o644,
    )
    termcap_ino = make_reg_file(
        (
            "vt100|vt100-am|dec vt100:\\\n"
            "\t:am:bs:mi:ms:xn:xo:co#80:li#24:it#8:\\\n"
            "\t:cl=\\E[H\\E[2J:cm=\\E[%i%d;%dH:ce=\\E[K:cd=\\E[J:\\\n"
            "\t:ho=\\E[H:up=\\E[A:do=^J:nd=\\E[C:le=^H:sr=\\EM:\\\n"
            "\t:so=\\E[7m:se=\\E[m:us=\\E[4m:ue=\\E[m:md=\\E[1m:me=\\E[m:\\\n"
            "\t:ku=\\E[A:kd=\\E[B:kr=\\E[C:kl=\\E[D:kb=^H:\\\n"
            "\t:cs=\\E[%i%d;%dr:al=\\E[L:dl=\\E[M:\n"
            "ansi|ansi-bbs|xterm|linux:\\\n"
            "\t:tc=vt100:\n"
        ).encode("ascii"),
        S_IFREG | 0o644,
    )
    mtab_ino = make_reg_file(
        b"/dev/hda1 / fuzix rw 0 0\n",
        S_IFREG | 0o644,
    )
    etc_entries = [
        (etc_ino, "."),
        (root_ino, ".."),
        (inittab_ino, "inittab"),
        (issue_ino, "issue"),
        (motd_ino, "motd"),
        (passwd_ino, "passwd"),
        (group_ino, "group"),
        (profile_ino, "profile"),
        (mtab_ino, "mtab"),
        (termcap_ino, "termcap"),
    ]
    agent_md_path = REPO_ROOT / "fuzix" / "userland" / "ai" / "Agent.md"
    if agent_md_path.is_file():
        agent_md_ino = make_reg_file(agent_md_path.read_bytes(), S_IFREG | 0o644)
        etc_entries.append((agent_md_ino, "Agent.md"))
    etc_sz, etc_blks = pack_dir_entries(etc_entries)
    write_inode(etc_ino, S_IFDIR | 0o755, 2, etc_sz, etc_blks)

    tmp_sz, tmp_blks = pack_dir_entries([
        (tmp_ino, "."),
        (root_ino, ".."),
    ])
    write_inode(tmp_ino, S_IFDIR | 0o777, 2, tmp_sz, tmp_blks)

    usr_ino = alloc_ino()
    usr_inc_ino = alloc_ino()
    inc_entries = [
        (usr_inc_ino, "."),
        (usr_ino, ".."),
    ]
    for inc_name, inc_path in [
        ("math_syms.inc", REPO_ROOT / "build" / "calypsi" / "math_syms.inc"),
        ("math.h", REPO_ROOT / "fuzix" / "libm" / "math.h"),
        ("neo_math.h", REPO_ROOT / "fuzix" / "libm" / "neo_math.h"),
    ]:
        if inc_path.is_file():
            f_ino = make_reg_file(inc_path.read_bytes(), S_IFREG | 0o644)
            inc_entries.append((f_ino, inc_name))
    usr_inc_sz, usr_inc_blks = pack_dir_entries(inc_entries)
    write_inode(usr_inc_ino, S_IFDIR | 0o755, 2, usr_inc_sz, usr_inc_blks)

    usr_lib_ino = alloc_ino()
    usr_lib_py_ino = alloc_ino()
    usr_lib_py_sz, usr_lib_py_blks = pack_dir_entries([
        (usr_lib_py_ino, "."),
        (usr_lib_ino, ".."),
    ])
    write_inode(usr_lib_py_ino, S_IFDIR | 0o755, 2, usr_lib_py_sz, usr_lib_py_blks)

    makemacros_ino = make_reg_file(
        b"# /usr/lib/makemacros - AIM-65 NEO FUZIX default make macros\n"
        b".SUFFIXES: .o .s .c\n"
        b"SHELL\t= /bin/sh\n"
        b"RM\t= rm -f\n"
        b"AR\t= ar\n"
        b"ARFLAGS\t= rc\n"
        b"AS\t= as\n"
        b"ASFLAGS\t=\n"
        b"LD\t= ld\n"
        b"LDFLAGS\t=\n"
        b"CC\t= cc\n"
        b"CFLAGS\t= -O\n",
        S_IFREG | 0o644,
    )
    makeactions_ino = make_reg_file(
        b"# /usr/lib/makeactions - AIM-65 NEO FUZIX default suffix rules\n"
        b".s.o:\n"
        b"\t$(AS) $(ASFLAGS) -o $@ $<\n"
        b".c.o:\n"
        b"\t$(CC) $(CFLAGS) -c $<\n",
        S_IFREG | 0o644,
    )
    usr_lib_sz, usr_lib_blks = pack_dir_entries([
        (usr_lib_ino, "."),
        (usr_ino, ".."),
        (usr_lib_py_ino, "python"),
        (makemacros_ino, "makemacros"),
        (makeactions_ino, "makeactions"),
    ])
    write_inode(usr_lib_ino, S_IFDIR | 0o755, 3, usr_lib_sz, usr_lib_blks)

    # /usr/man/{man1..8,cat1..8} + optional whatis index
    usr_man_ino = alloc_ino()
    usr_man_entries = [
        (usr_man_ino, "."),
        (usr_ino, ".."),
    ]
    man_tree: dict[str, dict[str, bytes]] = {}
    man_subdir_count = 0
    if (include_man if include_man is not None else (fs_blocks >= 8192)):
        upstream_man2 = REPO_ROOT / "fuzix" / "upstream" / "fuzix-65816" / "Applications" / "man2"
        if upstream_man2.is_dir():
            sec_map = man_tree.setdefault("man2", {})
            for mf in sorted(upstream_man2.iterdir()):
                if mf.is_file() and not mf.name.startswith("."):
                    sec_map[mf.name] = mf.read_bytes()

        for root_dir in [
            REPO_ROOT / "fuzix" / "build" / "man",
            REPO_ROOT / "fuzix" / "man" / "src",
        ]:
            if root_dir.is_dir():
                for sub in sorted(root_dir.iterdir()):
                    if sub.is_dir() and (sub.name.startswith("man") or sub.name.startswith("cat")):
                        sec_map = man_tree.setdefault(sub.name, {})
                        for mf in sorted(sub.iterdir()):
                            if mf.is_file() and not mf.name.startswith("."):
                                sec_map[mf.name] = mf.read_bytes()

        man_subdir_count = 0
        for sec_name in sorted(man_tree.keys()):
            files_map = man_tree[sec_name]
            if not files_map:
                continue
            sec_ino = alloc_ino()
            sec_entries = [(sec_ino, "."), (usr_man_ino, "..")]
            for fname in sorted(files_map.keys()):
                f_ino = make_reg_file(files_map[fname], S_IFREG | 0o644)
                sec_entries.append((f_ino, fname))
            sec_sz, sec_blks = pack_dir_entries(sec_entries)
            write_inode(sec_ino, S_IFDIR | 0o755, 2, sec_sz, sec_blks)
            usr_man_entries.append((sec_ino, sec_name))
            man_subdir_count += 1

        for whatis_candidate in [
            REPO_ROOT / "fuzix" / "build" / "man" / "whatis",
            REPO_ROOT / "fuzix" / "man" / "src" / "whatis",
        ]:
            if whatis_candidate.is_file():
                w_ino = make_reg_file(whatis_candidate.read_bytes(), S_IFREG | 0o644)
                usr_man_entries.append((w_ino, "whatis"))
                break

    usr_man_sz, usr_man_blks = pack_dir_entries(usr_man_entries)
    write_inode(usr_man_ino, S_IFDIR | 0o755, 2 + man_subdir_count, usr_man_sz, usr_man_blks)

    usr_sz, usr_blks = pack_dir_entries([
        (usr_ino, "."),
        (root_ino, ".."),
        (usr_inc_ino, "include"),
        (usr_lib_ino, "lib"),
        (usr_man_ino, "man"),
    ])
    write_inode(usr_ino, S_IFDIR | 0o755, 5, usr_sz, usr_blks)

    # Optional pre-staged files (e.g. '/mptests/basics/bool1.py' -> bytes)
    root_dir_ino = alloc_ino()
    root_dir_sz, root_dir_blks = pack_dir_entries([
        (root_dir_ino, "."),
        (root_ino, ".."),
    ])
    write_inode(root_dir_ino, S_IFDIR | 0o755, 2, root_dir_sz, root_dir_blks, uid=0, gid=0)

    home_ino = alloc_ino()
    home_neo_ino = alloc_ino()
    neo_sz, neo_blks = pack_dir_entries([
        (home_neo_ino, "."),
        (home_ino, ".."),
    ])
    write_inode(home_neo_ino, S_IFDIR | 0o755, 2, neo_sz, neo_blks, uid=100, gid=100)

    home_sz, home_blks = pack_dir_entries([
        (home_ino, "."),
        (root_ino, ".."),
        (home_neo_ino, "neo"),
    ])
    write_inode(home_ino, S_IFDIR | 0o755, 3, home_sz, home_blks, uid=0, gid=0)

    root_sub_inos: dict[str, int] = {
        "bin": bin_ino,
        "dev": dev_ino,
        "etc": etc_ino,
        "home": home_ino,
        "root": root_dir_ino,
        "tmp": tmp_ino,
        "usr": usr_ino,
    }
    root_extra_entries: list[tuple[int, str]] = []
    if extra_files:
        # Group POSIX paths like '/mptests/basics/bool1.py' under root subdirectories
        tree: dict[str, dict[str, bytes]] = {}
        for raw_path, content in sorted(extra_files.items()):
            parts = [p for p in raw_path.strip("/").split("/") if p]
            if not parts:
                continue
            if len(parts) == 1:
                f_ino = make_reg_file(content, S_IFREG | 0o644)
                root_extra_entries.append((f_ino, parts[0]))
            else:
                top_dir = parts[0]
                rel = "/".join(parts[1:])
                tree.setdefault(top_dir, {})[rel] = content

        def build_subtree(dir_name: str, parent_ino: int, files_map: dict[str, bytes]) -> int:
            d_ino = alloc_ino()
            entries: list[tuple[int, str]] = [(d_ino, "."), (parent_ino, "..")]
            sub_groups: dict[str, dict[str, bytes]] = {}
            sub_nlink = 2
            for rel, blob in sorted(files_map.items()):
                if "/" in rel:
                    sub_d, rest = rel.split("/", 1)
                    sub_groups.setdefault(sub_d, {})[rest] = blob
                else:
                    f_ino = make_reg_file(blob, S_IFREG | 0o644)
                    entries.append((f_ino, rel))
            for sub_d, sub_map in sorted(sub_groups.items()):
                c_ino = build_subtree(sub_d, d_ino, sub_map)
                entries.append((c_ino, sub_d))
                sub_nlink += 1
            d_sz, d_blks = pack_dir_entries(entries)
            write_inode(d_ino, S_IFDIR | 0o755, sub_nlink, d_sz, d_blks)
            return d_ino

        for top_dir, sub_map in sorted(tree.items()):
            if top_dir in root_sub_inos:
                continue
            d_ino = build_subtree(top_dir, root_ino, sub_map)
            root_sub_inos[top_dir] = d_ino

    root_entries: list[tuple[int, str]] = [
        (root_ino, "."),
        (root_ino, ".."),
        (init_ino, "init"),
    ]
    for dname, dino in root_sub_inos.items():
        root_entries.append((dino, dname))
    root_entries.extend([
        (readme_ino, "README.txt"),
    ])
    root_entries.extend(root_extra_entries)
    root_sz, root_blks = pack_dir_entries(root_entries)
    write_inode(root_ino, S_IFDIR | 0o755, 2 + len(root_sub_inos), root_sz, root_blks)

    # Build FUZIX superblock with chained free-block lists so full disk is writable
    # FUZIX s_free[50] holds up to 50 block numbers; s_free[0] links to next 50-block free-list block (or 0).
    all_free_blks = list(range(next_blk, fs_blocks))
    total_free_blks = len(all_free_blks)

    chain_head: list[int] = [0]
    idx = 0
    while idx < len(all_free_blks):
        if len(chain_head) < 50:
            chain_head.append(all_free_blks[idx])
            idx += 1
        else:
            # Spill current 50-entry list into the next free block
            link_blk = all_free_blks[idx]
            idx += 1
            spill = bytearray(512)
            struct.pack_into("<H", spill, 0, len(chain_head))
            for k, bno in enumerate(chain_head):
                struct.pack_into("<H", spill, 2 + k * 2, bno)
            data_blocks[link_blk] = bytes(spill)
            chain_head = [link_blk]

    max_inodes = inode_blocks * 8
    all_free_inos = list(range(next_ino, max_inodes))
    sb_free_inos = all_free_inos[:50]

    sb = bytearray(512)
    struct.pack_into("<HHHH", sb, 0, SMOUNTED, first_data_blk, fs_blocks, len(chain_head))
    for k, bno in enumerate(chain_head):
        struct.pack_into("<H", sb, 8 + k * 2, bno)
    struct.pack_into("<h", sb, 108, len(sb_free_inos))
    for k, ino in enumerate(sb_free_inos):
        struct.pack_into("<H", sb, 110 + k * 2, ino)
    now = int(time.time())
    # offset 210: s_fmod (2 = FMOD_CLEAN), 211: s_timeh, 212..215: s_time
    struct.pack_into("<BBI", sb, 210, 2, (now >> 32) & 0xFF, now & 0xFFFFFFFF)
    struct.pack_into("<HH", sb, 216, total_free_blks, len(all_free_inos))

    print(f"[3/3] Writing SD card image -> {out_path} ...")
    total_sectors = PART_LBA + fs_blocks
    with out_path.open("wb") as f:
        f.truncate(total_sectors * 512)

        mbr = bytearray(512)
        struct.pack_into("<BBBBBBBBII", mbr, 0x1BE, 0x80, 0, 1, 0, 0x7F, 0, 1, 0, PART_LBA, fs_blocks)
        struct.pack_into("<H", mbr, 510, 0xAA55)
        f.seek(0)
        f.write(mbr)

        f.seek((PART_LBA + 1) * 512)
        f.write(sb)

        f.seek((PART_LBA + 2) * 512)
        f.write(inodes)

        for bno, payload in data_blocks.items():
            f.seek((PART_LBA + bno) * 512)
            f.write(payload)

    size_kb = (total_sectors * 512) // 1024
    print(f"[OK] Built {out_path} ({size_kb} KiB, {next_ino - 1} inodes used, {total_free_blks} free blocks)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build bootable AIM-65 NEO FUZIX SD card image.")
    ap.add_argument("-o", "--output", type=Path, default=REPO_ROOT / "build" / "fuzix_sd.img",
                    help="Output SD image path (default: build/fuzix_sd.img)")
    ap.add_argument("--blocks", type=int, default=65535,
                    help="Filesystem size in 512-byte blocks (default: 65535 = 32 MiB max FUZIX blk512 partition)")
    args = ap.parse_args()
    extra: dict[str, bytes] = {}
    bin_dir = UDIR / "bin"
    if bin_dir.is_dir():
        for p in sorted(bin_dir.glob("*.bin")):
            extra[p.stem] = p.read_bytes()
    for name in ("v7ls", "v7sh"):
        p = UDIR / f"{name}.bin"
        if p.exists() and name not in extra:
            extra[name] = p.read_bytes()
    build_sd_image(args.output, fs_blocks=args.blocks, extra_bins=extra)


if __name__ == "__main__":
    main()
