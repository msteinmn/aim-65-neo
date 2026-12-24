#!/usr/bin/env python3
"""Compile and link upstream FUZIX C applications against FUZIX libc.a (Calypsi 65C816 --data-model=large)."""
from __future__ import annotations
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "upstream" / "fuzix-65816"
UDIR = ROOT / "userland"
LIBC_DIR = ROOT / "build" / "libc"
APP_BUILD = ROOT / "build" / "apps"

PROGLOAD = 0x1000
ENTRY_OFF = 0x1010

CC_FLAGS = [
    "cc65816", "--core=65816", "--code-model=large", "--data-model=large",
    "-O1", "--no-cross-call", "-D__STDC__", "-D__SIZE_T_DEFINED",
    "-Wno-return-type", "-Wno-pointer-sign", "-Wno-empty-body",
    "-Wno-parentheses",
    "-Wno-string-plus-int", "-Wno-missing-declarations",
    f"-I{LIBC_DIR / 'include'}",
    f"-I{UPSTREAM / 'Library' / 'include'}",
]


def _parse_ihex(hex_path: Path, bank: int) -> tuple[int, int, bytes]:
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
    lo = (bank << 16) | ENTRY_OFF
    hi = (bank << 16) | 0xF000
    addrs = sorted(a for a in mem if lo <= a < hi)
    if not addrs or addrs[0] != lo:
        raise RuntimeError(f"Unexpected load address for bank {bank}: {[hex(a) for a in addrs[:4]]}")
    end = addrs[-1] + 1
    img = bytearray(end - lo)
    for a in addrs:
        img[a - lo] = mem[a]
    return ENTRY_OFF, end & 0xFFFF, bytes(img)


def _parse_bss_end(lst_path: Path, bss_start: int) -> int:
    text = lst_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^\s*UserBss\s+([0-9a-fA-F]+)-([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+\S+\s+\S+\s+([0-9a-fA-F]+)", text, re.M)
    if m:
        start = int(m.group(1), 16) & 0xFFFF
        size = int(m.group(3), 16)
        free = int(m.group(4), 16)
        return start + (size - free)
    return bss_start


def _parse_mem_end(lst_path: Path, mem_name: str, default_end: int) -> int:
    text = lst_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(rf"^\s*{mem_name}\s+([0-9a-fA-F]+)-([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+\S+\s+\S+\s+([0-9a-fA-F]+)", text, re.M)
    if m:
        start = int(m.group(1), 16) & 0xFFFF
        size = int(m.group(3), 16)
        free = int(m.group(4), 16)
        return start + (size - free)
    return default_end


def _write_scm(path: Path, bank: int, code_end: int, data_start: int, data_end: int, bss_start: int, bss_end: int = 0xEFFF) -> None:
    b = bank << 16
    scm = f"""(define memories
  '(
    (memory DirectPage (address (#x000600 . #x0006ff)) (type ram)
      (section (registers ztiny)))

    (memory UserImage (address (#x{b | ENTRY_OFF:06x} . #x{b | code_end:06x})) (type ram)
      (section (entry #x{b | ENTRY_OFF:06x}) code farcode cdata cfar switch))

    (memory UserData (address (#x{b | data_start:06x} . #x{b | data_end:06x})) (type ram)
      (section data far))

    (memory UserBss (address (#x{b | bss_start:06x} . #x{b | bss_end:06x})) (type ram)
      (section zdata zfar bss zbss common))

    (base-address _DirectPageStart DirectPage 0)
  ))
"""
    path.write_text(scm, encoding="utf-8")


def _link_bank(td_p: Path, tag: str, bank: int, code_end: int, data_start: int, data_end: int, bss_start: int, objs: list[str], libs: list[str], lst_path: Path | None = None, quiet: bool = False) -> tuple[int, bytes]:
    scm = td_p / f"{tag}.scm"
    hex_p = td_p / f"{tag}.hex"
    _write_scm(scm, bank, code_end=code_end, data_start=data_start, data_end=data_end, bss_start=bss_start, bss_end=0xEFFF)
    cmd = [
        "ln65816", str(scm), *objs, *libs,
        "--hosted", "--no-data-init-table-section",
        "--cstartup=fuzix_libc", "-o", str(hex_p), "--output-format=intel-hex",
    ]
    if lst_path is not None:
        cmd += ["--list-file", str(lst_path)]
    subprocess.run(cmd, check=True, capture_output=quiet, text=quiet)
    _, end_off, body = _parse_ihex(hex_p, bank)
    return end_off, body


def _diff_relocs(body1: bytes, body2: bytes) -> list[int]:
    if len(body1) != len(body2):
        raise RuntimeError(f"Bank 1 vs Bank 2 image length mismatch: {len(body1)} vs {len(body2)}")
    relocs = []
    for i, (b1, b2) in enumerate(zip(body1, body2)):
        if b1 != b2:
            if b1 == 1 and b2 == 2:
                relocs.append(ENTRY_OFF + i)
            else:
                raise RuntimeError(f"Unexpected diff at 0x{ENTRY_OFF + i:04X}: bank1=0x{b1:02X}, bank2=0x{b2:02X}")
    return relocs


def build_app(name: str, c_sources: list[Path], out_bin: Path, extra_libs: list[Path] | None = None, extra_cflags: list[str] | None = None) -> dict:
    APP_BUILD.mkdir(parents=True, exist_ok=True)
    out_bin.parent.mkdir(parents=True, exist_ok=True)
    libc_a = LIBC_DIR / "libc.a"
    crt0_o = APP_BUILD / "crt0_libc.o"
    subprocess.run(
        ["as65816", "--core=65816", "--code-model=large", "--data-model=large",
         "-o", str(crt0_o), str(UDIR / "crt0_libc.s")],
        check=True,
    )

    objs = [str(crt0_o)]
    for src in c_sources:
        src = Path(src)
        obj = APP_BUILD / f"{name}_{src.stem}.o"
        cflags = [f for f in CC_FLAGS if f != "-O1"] + [f for f in (extra_cflags or []) if f != "-O0"] if (extra_cflags and "-O0" in extra_cflags) else CC_FLAGS + (extra_cflags or [])
        subprocess.run(cflags + ["-o", str(obj), str(src)], check=True)
        objs.append(str(obj))

    libtc_a = LIBC_DIR / "libtermcap.a"
    libs = [str(p) for p in (extra_libs or [])]
    if libtc_a.is_file():
        libs.append(str(libtc_a))
    libs.append(str(libc_a))
    lst_final = APP_BUILD / f"{name}.lst"

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        # Pass 1: measure code_end, data_size, and relocation count at Bank 1 & Bank 2
        lst_p1 = td_p / "p1.lst"
        p1_splits = ((0xB000, 0xC800), (0xC000, 0xD800), (0x8000, 0x9000), (0x7000, 0x8800), (0x9000, 0xA800), (0x9C00, 0xA000), (0xA800, 0xAC00), (0xB600, 0xBA00), (0xC000, 0xC400))
        for p1_code_end, p1_data_end in p1_splits:
            try:
                _, b1 = _link_bank(td_p, "p1_b1", 1, p1_code_end - 1, p1_code_end, p1_data_end - 1, p1_data_end, objs, libs, lst_path=lst_p1, quiet=True)
                _, b2 = _link_bank(td_p, "p1_b2", 2, p1_code_end - 1, p1_code_end, p1_data_end - 1, p1_data_end, objs, libs, quiet=True)
                break
            except subprocess.CalledProcessError as exc:
                if (p1_code_end, p1_data_end) == p1_splits[-1]:
                    if exc.stdout:
                        sys.stderr.write(exc.stdout)
                    if exc.stderr:
                        sys.stderr.write(exc.stderr)
                    raise
        relocs1 = _diff_relocs(b1, b2)
        reloc_bytes = len(relocs1) * 2 + 6
        code_end = (_parse_mem_end(lst_p1, "UserImage", ENTRY_OFF) + 1) & ~1
        data_end_p1 = _parse_mem_end(lst_p1, "UserData", p1_code_end)
        data_size = max(0, data_end_p1 - p1_code_end)
        data_start = code_end
        bss_start = (data_start + data_size + reloc_bytes + 15) & ~1

        # Pass 2: tight link at Bank 1 & Bank 2 with contiguous UserImage + UserData
        end_b1, body1 = _link_bank(td_p, "p2_b1", 1, data_start - 1, data_start, bss_start - 1, bss_start, objs, libs, lst_path=lst_final)
        end_b2, body2 = _link_bank(td_p, "p2_b2", 2, data_start - 1, data_start, bss_start - 1, bss_start, objs, libs)
        relocs = _diff_relocs(body1, body2)
        reloc_tbl = struct.pack(f"<{len(relocs)}HHHH", *relocs, data_start, len(relocs), 0x5243)

        if end_b1 + len(reloc_tbl) > bss_start:
            raise RuntimeError(f"Pass 2 image+reloc grew past bss_start: 0x{end_b1 + len(reloc_tbl):04x} > 0x{bss_start:04x}")

        pad_len = bss_start - (ENTRY_OFF + len(body1) + len(reloc_tbl))
        full_body = body1 + bytes(pad_len) + reloc_tbl

        bss_end = _parse_bss_end(lst_final, bss_start)
        bss_size = max(0, bss_end - bss_start)
        # PROGLOAD = 0x1000, a_size = 0xE0 -> top = (0x10 + 0xE0) << 8 = 0xF000
        hdr = struct.pack(
            "<HBBBBHHHBBBB",
            0x80A8, 3, 2, 0x10, 0,
            16 + len(full_body), 0, bss_size,
            0x10, 0xE0, 0, 0,
        )
        out_bin.write_bytes(hdr + full_body)
        return {
            "name": name,
            "file_bytes": 16 + len(full_body),
            "img_end": bss_start,
            "bss_size": bss_size,
            "brk_init": bss_start + bss_size,
            "relocs": len(relocs),
            "lst": lst_final,
        }




def _parse_ihex_multibank(hex_path: Path, base_bank: int, num_banks: int) -> dict[int, tuple[int, int, bytes]]:
    """Parse Intel HEX records across logical banks 0..num_banks-1 starting at base_bank."""
    by_lb: dict[int, dict[int, int]] = {lb: {} for lb in range(num_banks)}
    upper = 0
    for raw in hex_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line.startswith(":"):
            continue
        cnt = int(line[1:3], 16)
        addr = int(line[3:7], 16)
        rtype = int(line[7:9], 16)
        data = bytes.fromhex(line[9 : 9 + cnt * 2])
        if rtype == 4:
            upper = ((data[0] << 8) | data[1]) << 16
        elif rtype == 2:
            upper = ((data[0] << 8) | data[1]) << 4
        elif rtype == 0:
            for k, b in enumerate(data):
                full = upper + addr + k
                bk = (full >> 16) & 0xFF
                lb = bk - base_bank
                if 0 <= lb < num_banks:
                    by_lb[lb][full & 0xFFFF] = b
        elif rtype == 1:
            break

    out: dict[int, tuple[int, int, bytes]] = {}
    for lb, mem in by_lb.items():
        if not mem:
            out[lb] = (0, 0, b"")
            continue
        lo = ENTRY_OFF if lb == 0 else min(mem)
        hi = max(mem) + 1
        buf = bytearray(hi - lo)
        for a, v in mem.items():
            if a >= lo:
                buf[a - lo] = v
        out[lb] = (lo, hi, bytes(buf))
    return out


def _parse_mem_usage(lst_path: Path, mem_name: str, default_start: int) -> tuple[int, int]:
    """Return (start_off, used_bytes) for a named memory region in ln65816 .lst output."""
    text = lst_path.read_text(encoding="utf-8", errors="replace")
    m = re.search(
        rf"^\s*{re.escape(mem_name)}\s+([0-9a-fA-F]+)-([0-9a-fA-F]+)\s+([0-9a-fA-F]+)\s+\S+\s+\S+\s+([0-9a-fA-F]+|none)",
        text,
        re.M,
    )
    if not m:
        return default_start, 0
    start = int(m.group(1), 16) & 0xFFFF
    size = int(m.group(3), 16)
    free = 0 if m.group(4) == "none" else int(m.group(4), 16)
    return start, max(0, size - free)


def _write_mb_scm(
    path: Path,
    base_bank: int,
    bank0_img_end: int,
    bank0_bss_start: int,
    num_code_extra: int,
    num_bss_extra: int,
    bank0_bss_end: int = 0xEFFF,
) -> None:
    b0 = base_bank << 16
    b0_bss_secs = "zdata bss zbss common" if num_bss_extra > 0 else "zdata zfar bss zbss common"
    lines = [
        "(define memories",
        "  '(",
        "    (memory DirectPage (address (#x000600 . #x0006ff)) (type ram)",
        "      (section (registers ztiny)))",
        "",
        f"    (memory UserImage0 (address (#x{b0 | ENTRY_OFF:06x} . #x{b0 | bank0_img_end:06x})) (type ram)",
        f"      (section (entry #x{b0 | ENTRY_OFF:06x}) code cdata switch data farcode cfar far))",
        "",
        f"    (memory UserBss0 (address (#x{b0 | bank0_bss_start:06x} . #x{b0 | bank0_bss_end:06x})) (type ram)",
        f"      (section {b0_bss_secs}))",
    ]
    for k in range(1, num_code_extra + 1):
        bk = (base_bank + k) << 16
        lines += [
            "",
            f"    (memory CodeBank{k} (address (#x{bk:06x} . #x{bk | 0xffef:06x})) (type ram)",
            "      (section farcode cfar far cdata switch))",
        ]
    for j in range(num_bss_extra):
        lb = num_code_extra + 1 + j
        bk = (base_bank + lb) << 16
        lines += [
            "",
            f"    (memory BssBank{lb} (address (#x{bk:06x} . #x{bk | 0xffef:06x})) (type ram)",
            "      (section zfar))",
        ]
    lines += [
        "",
        "    (base-address _DirectPageStart DirectPage 0)",
        "  ))",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _link_multibank(
    td_p: Path,
    tag: str,
    base_bank: int,
    bank0_img_end: int,
    bank0_bss_start: int,
    num_code_extra: int,
    num_bss_extra: int,
    objs: list[str],
    libs: list[str],
    lst_path: Path | None = None,
    quiet: bool = False,
) -> dict[int, tuple[int, int, bytes]]:
    scm = td_p / f"{tag}.scm"
    hex_p = td_p / f"{tag}.hex"
    _write_mb_scm(scm, base_bank, bank0_img_end, bank0_bss_start, num_code_extra, num_bss_extra)
    cmd = [
        "ln65816", str(scm), *objs, *libs,
        "--hosted", "--no-data-init-table-section",
        "--cstartup=fuzix_libc", "-o", str(hex_p), "--output-format=intel-hex",
    ]
    if lst_path is not None:
        cmd += ["--list-file", str(lst_path)]
    subprocess.run(cmd, check=True, capture_output=quiet, text=quiet)
    return _parse_ihex_multibank(hex_p, base_bank, 1 + num_code_extra + num_bss_extra)


def build_app_multibank(
    name: str,
    c_sources: list[Path],
    out_bin: Path,
    num_code_extra: int,
    num_bss_extra: int = 0,
    num_ram_extra: int = 0,
    extra_libs: list[Path] | None = None,
    extra_cflags: list[str] | None = None,
    extra_objs: list[Path] | None = None,
) -> dict:
    """Build a multi-bank FUZIX 0x80A8 binary with MB81 extension trailer.

    Logical bank layout:
      0                                   : entry + Bank 0 code/data + Bank 0 BSS/heap ($1000..$EFFF)
      1 .. num_code_extra                 : extra farcode/cfar/far banks (loaded from file)
      num_code_extra+1 .. code_extra      : extra zfar BSS banks (0 bytes on disk, zeroed on load)
      code_extra+1 .. total_extra         : pure RAM heap/GC banks (0 bytes on disk, zeroed on load)
    """
    code_extra = num_code_extra + num_bss_extra
    total_extra = code_extra + num_ram_extra
    if total_extra < 1 or total_extra > 14:
        raise ValueError(f"total_extra must be in 1..14, got {total_extra}")

    APP_BUILD.mkdir(parents=True, exist_ok=True)
    out_bin.parent.mkdir(parents=True, exist_ok=True)
    libc_a = LIBC_DIR / "libc.a"
    crt0_o = APP_BUILD / "crt0_libc.o"
    subprocess.run(
        ["as65816", "--core=65816", "--code-model=large", "--data-model=large",
         "-o", str(crt0_o), str(UDIR / "crt0_libc.s")],
        check=True,
    )

    objs = [str(crt0_o)]
    for src in c_sources:
        obj = APP_BUILD / f"{name}_{src.stem}.o"
        if src.suffix == ".s":
            asm_incs = [f for f in (extra_cflags or []) if f.startswith("-I") or f.startswith("-D")]
            subprocess.run(
                ["as65816", "--core=65816", "--code-model=large", "--data-model=large"]
                + asm_incs + ["-o", str(obj), str(src)],
                check=True,
            )
        else:
            subprocess.run(CC_FLAGS + (extra_cflags or []) + ["-o", str(obj), str(src)], check=True)
        objs.append(str(obj))
    if extra_objs:
        objs.extend(str(o) for o in extra_objs)

    libtc_a = LIBC_DIR / "libtermcap.a"
    libs = [str(p) for p in (extra_libs or [])]
    if libtc_a.is_file():
        libs.append(str(libtc_a))
    libs.append(str(libc_a))
    lst_final = APP_BUILD / f"{name}.lst"

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        # Pass 1: find Bank 0 image end using a conservative Bank 0 BSS split
        p1 = None
        for b0_split in (0xC000, 0xD000, 0xA000, 0x8000):
            try:
                p1 = _link_multibank(td_p, "mb_p1", 0x01, b0_split - 1, b0_split, num_code_extra, num_bss_extra, objs, libs, quiet=True)
                break
            except subprocess.CalledProcessError as exc:
                if b0_split == 0x8000:
                    if exc.stdout:
                        sys.stderr.write(exc.stdout)
                    if exc.stderr:
                        sys.stderr.write(exc.stderr)
                    raise
        assert p1 is not None
        _, b0_end1, _ = p1[0]
        b0_bss_start = (b0_end1 + 1) & ~1

        # Pass 2: tight link at base_bank 0x01 (Pass A) and 0x11 (Pass B)
        pa = _link_multibank(td_p, "mb_p2a", 0x01, b0_bss_start - 1, b0_bss_start, num_code_extra, num_bss_extra, objs, libs, lst_path=lst_final)
        pb = _link_multibank(td_p, "mb_p2b", 0x11, b0_bss_start - 1, b0_bss_start, num_code_extra, num_bss_extra, objs, libs)

        lo0, hi0, body0 = pa[0]
        if len(body0) != len(pb[0][2]):
            raise RuntimeError(f"Bank 0 length mismatch: {len(body0)} vs {len(pb[0][2])}")

        # Diff every populated bank (0..num_code_extra) to collect 3-byte (src_lb<<4|dst_lb, off) relocs
        relocs: list[tuple[int, int, int]] = []
        for lb in range(1 + num_code_extra):
            lo_a, hi_a, buf_a = pa[lb]
            lo_b, hi_b, buf_b = pb[lb]
            if lo_a != lo_b or len(buf_a) != len(buf_b):
                raise RuntimeError(f"Logical bank {lb} mismatch: ({lo_a:#x},{len(buf_a)}) vs ({lo_b:#x},{len(buf_b)})")
            for idx, (va, vb) in enumerate(zip(buf_a, buf_b)):
                if va != vb:
                    if vb - va == 0x10 and 1 <= va <= 1 + code_extra:
                        dst_lb = va - 1
                        relocs.append((lb, dst_lb, lo_a + idx))
                    else:
                        raise RuntimeError(
                            f"Unexpected diff in bank {lb} at 0x{lo_a + idx:04X}: A=0x{va:02X}, B=0x{vb:02X}"
                        )

        # Parse Bank 0 BSS and extra BSS banks
        _, b0_bss_len = _parse_mem_usage(lst_final, "UserBss0", b0_bss_start)
        pad0 = b0_bss_start - (ENTRY_OFF + len(body0))
        full_body0 = body0 + bytes(max(0, pad0))

        # Assemble MB81 extension trailer
        mb_hdr = struct.pack("<HBBHH", 0x424D, code_extra, num_ram_extra, len(relocs), 0)
        descs = bytearray()
        payloads = bytearray()
        for lb in range(1, code_extra + 1):
            if lb <= num_code_extra:
                lo_k, _, buf_k = pa[lb]
                descs.extend(struct.pack("<HHHH", lo_k, len(buf_k), 0, 0))
                payloads.extend(buf_k)
            else:
                bss_st, bss_ln = _parse_mem_usage(lst_final, f"BssBank{lb}", 0)
                descs.extend(struct.pack("<HHHH", 0, 0, bss_st, bss_ln))

        reloc_bytes = bytearray()
        for slb, dlb, roff in relocs:
            reloc_bytes.extend(struct.pack("<BH", ((slb & 0x0F) << 4) | (dlb & 0x0F), roff))

        # Standard 16-byte 0x80A8 header (a_hints = 0x80 | total_extra)
        a_text0 = 16 + len(full_body0)
        hdr = struct.pack(
            "<HBBBBHHHBBBB",
            0x80A8, 3, 2, 0x10, 0x80 | total_extra,
            a_text0, 0, b0_bss_len,
            0x10, 0xE0, 0, 0,
        )
        final_blob = hdr + full_body0 + mb_hdr + bytes(descs) + bytes(payloads) + bytes(reloc_bytes)
        out_bin.write_bytes(final_blob)
        return {
            "name": name,
            "file_bytes": len(final_blob),
            "total_banks": 1 + total_extra,
            "code_extra": code_extra,
            "ram_extra": num_ram_extra,
            "bank0_end": b0_bss_start,
            "bank0_bss": b0_bss_len,
            "relocs": len(relocs),
            "lst": lst_final,
        }


SH_SRCS = [
    f"Applications/V7/cmd/sh/{f}" for f in (
        "args.c", "blok.c", "builtin.c", "cmd.c", "ctype.c", "error.c",
        "expand.c", "fault.c", "io.c", "macro.c", "main.c", "msg.c",
        "name.c", "print.c", "service.c", "setbrk.c", "stak.c",
        "string.c", "word.c", "xec.c", "glob.c",
    )
]
READLINE_SRCS = [
    "Library/libs/readline.c",
    "Library/libs/readline_fn.c",
]

CORE_MANIFEST: list[tuple[str, list[str]]] = [
    # Filesystem & navigation
    ("ls",       ["LOCAL:ls.c"]),
    ("cat",      ["Applications/util/cat.c"]),
    ("cp",       ["Applications/util/cp.c"]),
    ("rm",       ["Applications/util/rm.c"]),
    ("mkdir",    ["Applications/util/mkdir.c"]),
    ("rmdir",    ["Applications/util/rmdir.c"]),
    ("chmod",    ["Applications/util/chmod.c"]),
    ("touch",    ["Applications/util/touch.c"]),
    ("pwd",      ["Applications/util/pwd.c"]),
    ("df",       ["Applications/util/df.c"]),
    ("du",       ["Applications/util/du.c"]),
    ("sync",     ["Applications/util/sync.c"]),
    # Text & pipe filters
    ("echo",     ["Applications/util/echo.c"]),
    ("wc",       ["Applications/util/wc.c"]),
    ("grep",     ["LOCAL:grep.c"]),
    ("sed",      ["Applications/util/sed.c"]),
    ("awk",      ["LOCAL:awk/awk_num.c", "LOCAL:awk/awk_lex.c", "LOCAL:awk/awk_parse.c", "LOCAL:awk/awk_rt.c", "LOCAL:awk/awk_vm.c", "LOCAL:awk/awk_main.c"], [f"-I{UPSTREAM.parent.parent / 'userland' / 'awk'}"], ["libm.a"], (1, 0, 0)),
    ("sort",     ["Applications/util/sort.c"]),
    ("uniq",     ["Applications/util/uniq.c"]),
    ("tr",       ["Applications/util/tr.c"]),
    ("head",     ["Applications/util/head.c"]),
    ("tail",     ["Applications/util/tail.c"]),
    ("tee",      ["Applications/util/tee.c"]),
    ("cut",      ["Applications/util/cut.c"]),
    ("cmp",      ["Applications/util/cmp.c"]),
    # Shell & system tools
    ("test",     ["Applications/V7/cmd/test.c"]),
    ("true",     ["Applications/util/true.c"]),
    ("false",    ["Applications/util/false.c"]),
    ("sleep",    ["Applications/util/sleep.c"]),
    ("uname",    ["Applications/util/uname.c"]),
    ("env",      ["Applications/util/env.c"]),
    ("basename", ["Applications/util/basename.c"]),
    ("dirname",  ["Applications/util/dirname.c"]),
    ("ps",       ["Applications/util/ps.c"]),
    ("kill",     ["Applications/util/kill.c"]),
    ("free",     ["Applications/util/free.c"]),
    ("uptime",   ["Applications/util/uptime.c"]),
    ("stty",     ["Applications/util/stty.c"]),
    ("od",       ["Applications/util/od.c"]),
    # Shells
    ("sh",       SH_SRCS),
    ("fsh",      SH_SRCS + READLINE_SRCS, ["-DBUILD_FSH"]),
    # Additional utilities
    ("ed",        ["Applications/util/ed.c"]),
    ("more",      ["Applications/util/more.c"]),
    ("man",       ["Applications/util/man.c"]),
    ("marksman",  ["Applications/util/marksman.c"], ["-O0"]),
    ("apropos",   ["LOCAL:apropos.c"]),
    ("whatis",    ["LOCAL:whatis.c"]),
    ("ubasic",    ["LOCAL:ubasic/ubx.c", "LOCAL:ubasic/ubasic.c", "LOCAL:ubasic/tokenizer.c", "LOCAL:ubasic/store.c", "LOCAL:ubasic/stream.c"], None, ["libm.a", "libsocket.a"], (1, 0, 0)),
    # Native 65C816 assembler & linker suite
    ("as",        ["LOCAL:asm/as0.c", "LOCAL:asm/as1-6502.c", "LOCAL:asm/as2.c", "LOCAL:asm/as3.c", "LOCAL:asm/as4.c", "LOCAL:asm/as6-6502.c"], ["-DTARGET_6502"], None, (1, 0, 0)),
    ("ld",        ["LOCAL:asm/ld.c"], ["-DTARGET_6502"]),
    ("nm",        ["LOCAL:asm/nm.c"], ["-DTARGET_6502"]),
    ("osize",     ["LOCAL:asm/osize.c"], ["-DTARGET_6502"]),
    ("dumprelocs",["LOCAL:asm/dumprelocs.c"], ["-DTARGET_6502"]),
    ("ar",        [
        "Applications/ar/append.c",
        "Applications/ar/ar.c",
        "LOCAL:ar/archive.c",
        "Applications/ar/contents.c",
        "Applications/ar/delete.c",
        "Applications/ar/extract.c",
        "Applications/ar/misc.c",
        "Applications/ar/move.c",
        "Applications/ar/print.c",
        "Applications/ar/replace.c",
        "Applications/ar/strmode.c",
    ], [f"-I{UPSTREAM / 'Applications' / 'ar'}"]),
    ("make",      ["LOCAL:make/make.c"]),
    ("dd",        ["Applications/util/dd.c"]),
    ("tar",       ["Applications/util/tar.c"]),
    ("which",     ["Applications/util/which.c"]),
    ("xargs",     ["Applications/util/xargs.c"]),
    ("tree",      ["Applications/util/tree.c"]),
    ("date",      ["Applications/util/date.c"]),
    ("cal",       ["Applications/util/cal.c"]),
    ("id",        ["Applications/util/id.c"]),
    ("whoami",    ["Applications/util/whoami.c"]),
    ("seq",       ["Applications/util/seq.c"]),
    ("sum",       ["Applications/util/sum.c"]),
    ("cksum",     ["Applications/util/cksum.c"]),
    ("fgrep",     ["Applications/util/fgrep.c"]),
    ("mount",     ["Applications/util/mount.c"]),
    ("umount",    ["Applications/util/umount.c"]),
    ("fsck",      ["Applications/util/fsck.c"]),
    ("fsck-fuzix",["Applications/util/fsck-fuzix.c"]),
    # Milestone 2 interactive, system & FAT16 bridge toolkit
    ("vile",      ["Applications/util/vile.c"]),
    ("fleamacs",  ["Applications/util/fleamacs.c"]),
    ("nano", [
        "../../userland/nano/main.c",
        "../../userland/nano/gapbuf.c",
        "../../userland/nano/term.c",
        "../../userland/nano/view.c",
        "../../userland/nano/file_io.c",
    ], [f"-I{UPSTREAM.parent.parent / 'userland' / 'nano'}"], None, (0, 0, 8)),
    ("less",      ["Applications/util/less.c"]),
    ("clear",     ["Applications/V7/cmd/clear.c"]),
    ("diff",      ["Applications/V7/cmd/diff.c"]),
    ("mkfs",      ["Applications/util/mkfs.c"]),
    ("chmem",     ["Applications/util/chmem.c"]),
    ("reboot",    ["Applications/util/reboot.c"]),
    ("setdate",   ["Applications/util/setdate.c"]),
    ("dosread",   ["Applications/util/dosread.c"]),
    ("find",      ["LOCAL:find.c"]),
    ("expr",      ["LOCAL:expr.c"]),
    ("fpu",       ["LOCAL:fpu.c"], None, ["libm.a"]),
    ("nc",        ["LOCAL:nc.c"], None, ["libsocket.a"]),
    ("ntpdate",   ["LOCAL:ntpdate.c"], None, ["libsocket.a"]),
    ("httpget",   ["LOCAL:httpget.c"], None, ["libsocket.a"]),
    ("ai",        ["LOCAL:ai/ai_main.c", "LOCAL:ai/ai_proto.c", "LOCAL:ai/ai_render.c", "LOCAL:ai/ai_tools.c"], None, ["libsocket.a"]),
    ("passwd",    ["Applications/util/passwd.c"]),
    ("su",        ["Applications/util/su.c"]),
    ("sudo",      ["LOCAL:sudo.c"]),
    ("who",       ["Applications/util/who.c"]),
    ("fort", [
        "../../../src/cmd/fort/main.c",
        "../../../src/cmd/fort/lexer.c",
        "../../../src/cmd/fort/symtab.c",
        "../../../src/cmd/fort/parser.c",
        "../../../src/cmd/fort/sema.c",
        "../../../src/cmd/fort/codegen65816.c",
        "../../../src/cmd/fort/cg_num32.c",
        "../../../src/cmd/fort/pgz_writer.c",
        "../../../src/cmd/fort/fuzix_writer.c",
    ], [
        f"-I{UPSTREAM.parents[2] / 'src' / 'cmd' / 'fort'}",
        "-DFORT_TARGET_FUZIX",
        "-DFORT_ON_FUZIX",
    ], None, (3, 1, 0)),
    ("go", [
        "../../../go_neo/vm/main_fuzix.c",
        "../../../go_neo/vm/goz_vm.c",
        "../../../go_neo/vm/maps.c",
        "../../../go_neo/vm/vm_asm_fuzix.s",
    ], [
        f"-I{UPSTREAM.parents[2] / 'go_neo' / 'vm'}",
        f"-I{UPSTREAM.parents[2] / 'fuzix' / 'libm'}",
        f"-I{UPSTREAM.parents[2] / 'build' / 'calypsi'}",
        "-DFUZIX_NEO",
    ], ["libm.a"], (1, 0, 6)),

]


def build_batch(selected: list[str] | None = None) -> int:
    bin_dir = UDIR / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    ok, fail = [], []
    for entry in CORE_MANIFEST:
        name, rel_srcs = entry[0], entry[1]
        extra_cflags = entry[2] if len(entry) > 2 else None
        extra_libs = [LIBC_DIR / l for l in entry[3]] if len(entry) > 3 and entry[3] else None
        mb_cfg = entry[4] if len(entry) > 4 else None
        if selected and name not in selected:
            continue
        srcs = [(UDIR / s[len("LOCAL:"):]) if s.startswith("LOCAL:") else (UPSTREAM / s) for s in rel_srcs]
        out = bin_dir / f"{name}.bin"
        try:
            if mb_cfg:
                nc, nb, nr = mb_cfg
                info = build_app_multibank(
                    name, srcs, out,
                    num_code_extra=nc, num_bss_extra=nb, num_ram_extra=nr,
                    extra_libs=extra_libs, extra_cflags=extra_cflags,
                )
                print(
                    f"[OK]   {name:10s} {info.get('file_bytes', out.stat().st_size):6d}B "
                    f"multibank(code+{nc},bss+{nb},ram+{nr}) "
                    f"bss={info.get('bss_size', info.get('b0_bss_size', 0)):5d}B "
                    f"relocs={info.get('relocs', 0)}"
                )
            else:
                info = build_app(name, srcs, out, extra_libs=extra_libs, extra_cflags=extra_cflags)
                print(
                    f"[OK]   {name:10s} {info['file_bytes']:6d}B "
                    f"bss={info['bss_size']:5d}B relocs={info['relocs']}"
                )
            ok.append(name)
        except Exception as exc:
            print(f"[FAIL] {name:10s} -> {exc}")
            fail.append(name)
    print(f"\nBatch summary: {len(ok)} succeeded, {len(fail)} failed" + (f" ({', '.join(fail)})" if fail else ""))
    return 1 if fail else 0


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--batch":
        sys.exit(build_batch(sys.argv[2:] or None))
    cli_args = sys.argv[1:]
    cli_libs = []
    while cli_args and cli_args[0] in ("--lm", "-lm"):
        cli_libs.append(LIBC_DIR / "libm.a")
        cli_args = cli_args[1:]
    if len(cli_args) < 3:
        print("Usage: build_userland.py [--lm] <name> <out.bin> <src1.c> [src2.c ...]")
        print("       build_userland.py --batch [cmd1 cmd2 ...]")
        sys.exit(2)
    info = build_app(cli_args[0], [Path(p) for p in cli_args[2:]], Path(cli_args[1]), extra_libs=cli_libs or None)
    print(
        f"[OK] {info['name']}: file={info['file_bytes']}B "
        f"(0x1000..0x{info['img_end']:04X}), bss={info['bss_size']}B "
        f"(u_break=0x{info['brk_init']:04X}), relocs={info['relocs']}"
    )
