#!/usr/bin/env python3
from __future__ import annotations
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

UDIR = Path(__file__).resolve().parent


def _parse_ihex(hex_path: Path) -> tuple[int, bytes]:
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
    # Keep only UserImage ($1010..$EFFF)
    addrs = sorted(a for a in mem if 0x1010 <= a < 0xF000)
    assert addrs and addrs[0] == 0x1010, f"Unexpected load address: {addrs[:4]}"
    end = addrs[-1] + 1
    img = bytearray(end - 0x1010)
    for a in addrs:
        img[a - 0x1010] = mem[a]
    return 0x1010, bytes(img)


def build_fuzix_c_binary(c_sources: list[Path], out_bin: Path | None = None) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        objs: list[str] = []
        for s_name in ("crt0.s", "syscalls.s"):
            obj = td_p / (s_name + ".o")
            subprocess.run(
                ["as65816", "--core=65816", "--code-model=small", "--data-model=small",
                 "-o", str(obj), str(UDIR / s_name)],
                check=True,
            )
            objs.append(str(obj))
        for src in c_sources:
            obj = td_p / (src.stem + ".o")
            subprocess.run(
                ["cc65816", "--core=65816", "--code-model=small", "--data-model=small",
                 "-O1", "--no-cross-call", f"-I{UDIR}", "-o", str(obj), str(src)],
                check=True,
            )
            objs.append(str(obj))
        hex_out = td_p / "prog.hex"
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
        subprocess.run(
            ["ln65816", str(scm), *objs,
             "--cstartup=fuzix_user", "-o", str(hex_out), "--output-format=intel-hex"],
            check=True,
        )
        _, body = _parse_ihex(hex_out)
        hdr = struct.pack(
            "<HBBBBHHHBBBB",
            0x80A8, 3, 2, 0x10, 0,
            16 + len(body), 0, 0x2000,
            0x10, 0xE0, 0, 0,
        )
        data = hdr + body
        if out_bin is not None:
            out_bin.write_bytes(data)
        return data


if __name__ == "__main__":
    srcs = [Path(a) for a in sys.argv[1:-1]]
    out = Path(sys.argv[-1])
    b = build_fuzix_c_binary(srcs, out)
    print(f"[OK] Built {out} ({len(b)} bytes)")
