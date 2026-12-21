"""End-to-end on-target FUZIX verification of the native 65C816 toolchain (as, ld, nm, osize, dumprelocs)."""
from __future__ import annotations

import sys
from pathlib import Path
import pytest

from tests.test_fuzix_boot import (
    _ensure_fuzix_hex,
    _load_intel_hex,
    MemoryBus,
    MemoryConsoleAdapter,
    XR68M752,
    VIA6522,
    SDControllerCPLD,
    CPU65C816,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
BIN_DIR = REPO_ROOT / "fuzix" / "userland" / "bin"

MAIN_S = """\
        .65c816
        .export _start
        .code
_start:
        .smart
        sep     #$30
        ldx     #$00
copy_loop:
        lda     f:banner,x
        beq     copy_done
        sta     f:outbuf,x
        inx
        bra     copy_loop
copy_done:
        jsl     fmt_bank
        rep     #$30
        lda     #$0025
        pha
        ldy     #outbuf
        ldx     #$0001
        lda     #$0008
        brk     #$00
        plx
        ldx     #$0000
        lda     #$0000
        brk     #$00
        .data
banner:
        .ascii  "NEO-816-NATIVE:BANK="
        .byte   0
        .bss
        .export outbuf
outbuf:
        .ds     48
"""

HELPER_S = """\
        .65c816
        .export fmt_bank
        .code
fmt_bank:
        .smart
        sep     #$30
        phk
        pla
        sta     zp_bank
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        jsr     hex_nib
        sta     f:outbuf+20
        lda     zp_bank
        and     #$0f
        jsr     hex_nib
        sta     f:outbuf+21
        ; Verify kernel 0x5243 loader patched #^fmt_bank to match live PBR!
        lda     #^fmt_bank
        cmp     zp_bank
        bne     bad_reloc
        ldy     #$00
tag_loop:
        lda     [dp_ptr],y
        beq     tag_done
        tyx
        sta     f:outbuf+22,x
        iny
        bra     tag_loop
bad_reloc:
        lda     #$3f
        sta     f:outbuf+22
tag_done:
        rtl

hex_nib:
        cmp     #$0a
        bcc     is_dig
        clc
        adc     #$37
        rts
is_dig:
        clc
        adc     #$30
        rts

        .PrePtr:
        .code
        ; Initialize 24-bit direct-page pointer [dp_ptr] from .long ptr_tag
init_dp:
        rts

        .data
tag_str:
        .ascii  " [REL_BANK=OK]"
        .byte   10, 0
        .export tag_far
tag_far:
        .long   tag_str
        .zp
zp_bank:
        .ds     1
dp_ptr:
        .ds     3
"""

# Patch HELPER_S to load [dp_ptr] from 24-bit relocated .long tag_far before reading [dp_ptr],y
HELPER_S = """\
        .65c816
        .export fmt_bank
        .code
fmt_bank:
        .smart
        sep     #$30
        phk
        pla
        sta     zp_bank
        lsr     a
        lsr     a
        lsr     a
        lsr     a
        jsr     hex_nib
        sta     f:outbuf+20
        lda     zp_bank
        and     #$0f
        jsr     hex_nib
        sta     f:outbuf+21
        ; Load 24-bit relocated pointer from .data (.long tag_str) into Bank-0 ZP [dp_ptr]
        lda     f:tag_far
        sta     dp_ptr
        lda     f:tag_far+1
        sta     dp_ptr+1
        lda     f:tag_far+2
        sta     dp_ptr+2
        ; Verify kernel 0x5243 loader patched BOTH #^fmt_bank and .long tag_str bank byte to live PBR!
        lda     #^fmt_bank
        cmp     zp_bank
        bne     bad_reloc
        lda     dp_ptr+2
        cmp     zp_bank
        bne     bad_reloc
        ldy     #$00
tag_loop:
        lda     [dp_ptr],y
        beq     tag_done
        tyx
        sta     f:outbuf+22,x
        iny
        bra     tag_loop
bad_reloc:
        lda     #$45
        sta     f:outbuf+22
        lda     #$0a
        sta     f:outbuf+23
tag_done:
        rtl

hex_nib:
        cmp     #$0a
        bcc     is_dig
        clc
        adc     #$37
        rts
is_dig:
        clc
        adc     #$30
        rts

        .data
tag_str:
        .ascii  " [REL_BANK=OK]"
        .byte   10, 0
tag_far:
        .long   tag_str
        .zp
zp_bank:
        .ds     1
dp_ptr:
        .ds     3
"""


def _build_toolchain_sd(tmp_path: Path) -> Path:
    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    needed = ("sh", "ls", "cat", "rm", "cmp", "as", "ld", "nm", "osize", "dumprelocs")
    extra_bins: dict[str, bytes] = {}
    for p in sorted(BIN_DIR.glob("*.bin")):
        extra_bins[p.stem] = p.read_bytes()
    for tool in needed:
        assert tool in extra_bins, f"Missing {tool}.bin in {BIN_DIR} — run build_userland.py --batch {tool}"

    extra_files = {
        "/src/main.s": MAIN_S.encode("ascii"),
        "/src/helper.s": HELPER_S.encode("ascii"),
    }
    sd_img = tmp_path / "asm_toolchain_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra_bins, extra_files=extra_files)
    return sd_img


def _run_session(sd_img: Path, cmds: list[str], max_steps: int = 80_000_000, stall_limit: int = 20_000_000) -> str:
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

    cpu_step = cpu.step
    via_tick = via.tick
    full_text = console.full_text
    send_keys = console.send_keys

    sent_bootdev = False
    sent_login = False
    cmd_idx = 0
    num_cmds = len(cmds)
    last_out_len = 0
    last_progress_step = 0

    for step in range(max_steps):
        cycles = cpu_step()
        via_tick(cycles if cycles > 0 else 4)
        if step & 0x3FF:
            continue
        out = full_text()
        cur_len = len(out)
        if cur_len != last_out_len:
            last_out_len = cur_len
            last_progress_step = step
        elif step - last_progress_step > stall_limit:
            pytest.fail(
                f"FUZIX stalled for {stall_limit} steps at cmd {cmd_idx}/{num_cmds} "
                f"(PC=${cpu.pc:06X}). Recent console:\n{out[-800:]}"
            )

        if not sent_bootdev and "bootdev:" in out:
            send_keys("hda1\r")
            sent_bootdev = True
            last_progress_step = step
        elif sent_bootdev and not sent_login and "login: " in out:
            send_keys("root\r")
            sent_login = True
        elif sent_login and cmd_idx < num_cmds and out.count("# ") > cmd_idx:
            send_keys(cmds[cmd_idx] + "\r")
            cmd_idx += 1
            last_progress_step = step
        if cmd_idx >= num_cmds and out.count("# ") > num_cmds:
            break
        if cpu.halted:
            break

    return full_text()


@pytest.mark.slow
def test_native_65c816_asm_link_and_exec_on_fuzix(tmp_path: Path) -> None:
    """Assemble, inspect, partial-link, final-link, and execute a multi-file 65C816 binary natively on FUZIX."""
    sd_img = _build_toolchain_sd(tmp_path)
    cmds = [
        "cd /src",
        "as main.s && echo AS_MAIN_OK",
        "as helper.s && echo AS_HELPER_OK",
        "osize main.o helper.o && echo OSIZE_OK",
        "nm main.o helper.o && echo NM_OK",
        "dumprelocs helper.o && echo DUMPRELOCS_OK",
        "ld -r -o merged.o main.o helper.o && echo LDR_OK",
        "ld -m hello.map -o hello main.o helper.o && echo LD_DIRECT_OK",
        "ld -o hello_r merged.o && echo LD_MERGED_OK",
        "cmp hello hello_r && echo CMP_IDENTICAL_OK",
        "./hello; echo EXIT_DIRECT:$?",
        "./hello_r; echo EXIT_MERGED:$?",
    ]
    out = _run_session(sd_img, cmds)
    print(out)

    for token in (
        "AS_MAIN_OK",
        "AS_HELPER_OK",
        "OSIZE_OK",
        "NM_OK",
        "DUMPRELOCS_OK",
        "LDR_OK",
        "LD_DIRECT_OK",
        "LD_MERGED_OK",
        "CMP_IDENTICAL_OK",
        "EXIT_DIRECT:0",
        "EXIT_MERGED:0",
    ):
        assert token in out, f"Missing {token!r} in console output:\n{out}"

    # Verify the natively-assembled 65C816 binary ran in a relocated user bank (>= 02) and verified REL_BANK + .long + [dp],y!
    import re
    matches = re.findall(r"NEO-816-NATIVE:BANK=([0-9A-F]{2}) \[REL_BANK=OK\]", out)
    assert len(matches) == 2, f"Expected 2 successful native executions in output, got {matches}:\n{out}"
    bank_num = int(matches[0], 16)
    assert bank_num >= 2, f"Expected execution in relocated user bank >= 2, got bank {bank_num}"


MB_DEFS_INC = """\
SYS_EXIT  .equ 0
SYS_WRITE .equ 8
SYS_FORK  .equ 32
SYS_WAIT  .equ 55
"""

MB_MAIN_S = """\
        .include "defs.inc"
        .export _start
        .code
_start:
        ; Fork first so BOTH parent and child exercise MB81 Bank 0 <-> Bank 1 relocations
        rep     #$30
        ldx     #$0000          ; flags = 0 (required by FUZIX SYS_FORK)
        lda     #SYS_FORK
        brk     #$00
        cmp     #$0000
        beq     is_child
        pha                     ; save child pid
        jsl     far_parent
        ; waitpid(child_pid, &mb_status, 0) so child finishes printing before shell prompt
        rep     #$30
        plx                     ; X = child pid
        lda     #$0000
        pha                     ; options = 0
        ldy     #mb_status
        lda     #SYS_WAIT
        brk     #$00
        plx                     ; pop options
        bra     do_exit
is_child:
        jsl     far_child
do_exit:
        rep     #$30
        ldx     #$0000
        lda     #SYS_EXIT
        brk     #$00

        .align  16
        .export print_b0
print_b0:
        rep     #$30
        lda     #$0018
        pha
        ldy     #mb_out
        ldx     #$0001
        lda     #SYS_WRITE
        brk     #$00
        plx
        rtl

        .bss
        .export mb_out
mb_out:
        .ds     32
mb_status:
        .ds     2

        .bank   1
        .export far_parent
        .export far_child
far_parent:
        sep     #$30
        ldx     #$00
fp_loop:
        lda     f:msg_parent,x
        beq     fp_done
        sta     f:mb_out,x
        inx
        bra     fp_loop
fp_done:
        phk
        pla
        cmp     #^far_parent
        bne     fp_err
        jsl     print_b0
        rtl
fp_err:
        lda     #$3f
        sta     f:mb_out
        jsl     print_b0
        rtl

far_child:
        sep     #$30
        ldx     #$00
fc_loop:
        lda     f:msg_child,x
        beq     fc_done
        sta     f:mb_out,x
        inx
        bra     fc_loop
fc_done:
        phk
        pla
        cmp     #^far_child
        bne     fc_err
        jsl     print_b0
        rtl
fc_err:
        lda     #$3f
        sta     f:mb_out
        jsl     print_b0
        rtl

msg_parent:
        .ascii  "MB81-FORK:PARENT-B1-OK!"
        .byte   10, 0
msg_child:
        .ascii  "MB81-FORK:CHILD--B1-OK!"
        .byte   10, 0
"""


@pytest.mark.slow
def test_native_mb81_multibank_and_fork_on_fuzix(tmp_path: Path) -> None:
    """Assemble, link, and execute a multi-bank MB81 (0x424D) binary with .include, .align, .bank 1, and fork()."""
    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    extra_bins = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}
    extra_files = {
        "/mb/defs.inc": MB_DEFS_INC.encode("ascii"),
        "/mb/mbtest.s": MB_MAIN_S.encode("ascii"),
    }
    sd_img = tmp_path / "asm_mb81_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra_bins, extra_files=extra_files)

    cmds = [
        "cd /mb",
        "as mbtest.s && echo AS_MB_OK",
        "osize mbtest.o && echo OSIZE_MB_OK",
        "ld -o mbtest mbtest.o && echo LD_MB_OK",
        "./mbtest; echo MB_EXIT:$?",
    ]
    out = _run_session(sd_img, cmds)
    print(out)

    for token in (
        "AS_MB_OK",
        "OSIZE_MB_OK",
        "LD_MB_OK",
        "MB81-FORK:PARENT-B1-OK!",
        "MB81-FORK:CHILD--B1-OK!",
        "MB_EXIT:0",
    ):
        assert token in out, f"Missing {token!r} in console output:\n{out}"


def _extract_guide_examples() -> dict[str, bytes]:
    import re
    md = (REPO_ROOT / "web" / "docs" / "Fuzix_UNIX" / "Assembler" / "AIM-65_NEO_Assembler_Programmers_Guide.md").read_text(encoding="utf-8")
    pat = re.compile(r"\*\*`([A-Za-z0-9_.-]+)`\*\*[^\n]*\n```asm\n(.*?)\n```", re.S)
    extracted = {f"/ex/{name}": body.encode("ascii") + b"\n" for name, body in pat.findall(md)}
    expected = {"/ex/fuzix_sys.inc", "/ex/sum16.s", "/ex/main24.s", "/ex/helper24.s", "/ex/multibank.s"}
    assert set(extracted) == expected, f"Guide examples mismatch: {sorted(extracted)}"
    return extracted


@pytest.mark.slow
def test_programmers_guide_examples_on_fuzix(tmp_path: Path) -> None:
    """Extract, assemble, link, and execute all three Programmer's Guide examples directly on FUZIX."""
    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    extra_bins = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}
    extra_files = _extract_guide_examples()
    sd_img = tmp_path / "asm_guide_sd.img"
    build_sd_image(sd_img, fs_blocks=4096, extra_bins=extra_bins, extra_files=extra_files)

    cmds = [
        "cd /ex",
        "as sum16.s && ld -o sum16 sum16.o",
        "./sum16; echo EX1_EXIT:$?",
        "as main24.s && as helper24.s",
        "ld -m demo24.map -o demo24 main24.o helper24.o",
        "./demo24; echo EX2_EXIT:$?",
        "as multibank.s && ld -R 1 -o multibank multibank.o",
        "./multibank; echo EX3_EXIT:$?",
    ]
    out = _run_session(sd_img, cmds, max_steps=160_000_000, stall_limit=30_000_000)
    print(out)

    for token in (
        "SUM_HEX=0xA ",
        "EX1_EXIT:0",
        "24-BIT: FAR-PTR-OK!",
        "EX2_EXIT:0",
        "EX3_EXIT:0",
    ):
        assert token in out, f"Missing {token!r} in console output:\n{out}"
    assert out.count("HELLO FROM BANK1") == 2, f"Expected parent + forked child output:\n{out}"


@pytest.fixture(scope="module")
def host_asm_bins(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Compile host versions of as, ld, nm, osize, and dumprelocs once per module."""
    import subprocess

    asm_dir = REPO_ROOT / "fuzix" / "userland" / "asm"
    out_dir = tmp_path_factory.mktemp("asm_host_bins")
    bins: dict[str, Path] = {}

    as_srcs = [
        asm_dir / "as0.c",
        asm_dir / "as1-6502.c",
        asm_dir / "as2.c",
        asm_dir / "as3.c",
        asm_dir / "as4.c",
        asm_dir / "as6-6502.c",
    ]
    as_bin = out_dir / "as"
    subprocess.run(
        [
            "cc", "-O2", "-Wall", "-Wno-unused-variable", "-Wno-unused-function",
            "-DTARGET_6502", f"-I{asm_dir}", *map(str, as_srcs), "-o", str(as_bin),
        ],
        check=True,
    )
    bins["as"] = as_bin

    for tool in ("ld", "nm", "osize", "dumprelocs"):
        tool_bin = out_dir / tool
        subprocess.run(
            [
                "cc", "-O2", "-Wall", "-Wno-unused-variable", "-Wno-unused-function",
                "-DTARGET_6502", f"-I{asm_dir}", str(asm_dir / f"{tool}.c"), "-o", str(tool_bin),
            ],
            check=True,
        )
        bins[tool] = tool_bin
    return bins


def _make_posix_ar(path: Path, members: list[tuple[str, bytes]]) -> None:
    """Write a minimal deterministic POSIX ar archive (no __.SYMDEF member)."""
    out = bytearray(b"!<arch>\n")
    for name, data in members:
        hdr = f"{name + '/':<16}{'0':<12}{'0':<6}{'0':<6}{'100644':<8}{len(data):<10}`\n".encode("ascii")
        assert len(hdr) == 60
        out.extend(hdr)
        out.extend(data)
        if len(data) & 1:
            out.append(0x0A)
    path.write_bytes(bytes(out))


def test_host_65c816_isa_and_addressing_modes(host_asm_bins: dict[str, Path], tmp_path: Path) -> None:
    """Verify W65C816S instruction encodings, addressing modes, prefixes, and .smart tracking."""
    import subprocess

    src = tmp_path / "isa.s"
    obj = tmp_path / "isa.o"
    raw = tmp_path / "isa.bin"
    src.write_text(
        """\
        .code
_start:
        jmp     $1234
        jmp     ($1234)
        jmp     ($1234,x)
        jml     f:$123456
        jml     [$1234]
        jsl     f:$123456
        jsr     $1234
        jsr     ($1234,x)
        lda     $03,s
        sta     $05,s
        lda     ($03,s),y
        sta     ($07,s),y
        lda     [$12]
        sta     [$14]
        lda     [$12],y
        sta     [$14],y
        lda     f:$123456
        lda     f:$123456,x
        sta     f:$020304
        sta     f:$020304,x
        lda     @$42
        lda     |$0042
        lda     f:$000042
        ldx     @$10,y
        stx     @$10,y
        ldx     $10,y
        lda     $10,y
        ora     $10,y
        brl     after_brl
        nop
        nop
after_brl:
        per     after_per
after_per:
        pea     $1234
        pei     ($42)
        rep     #$30
        lda     #$1234
        ldx     #$5678
        sep     #$20
        lda     #$9a
        ldy     #$bcde
        sep     #$10
        ldx     #$7f
        mvn     $01, $02
        mvp     $03, $04
        lda     #<$123456
        lda     #>$123456
        lda     #^$123456
        .long   $123456
        .byte   $aa, $bb
        .align  4
        .byte   $cc
""",
        encoding="ascii",
    )

    r = subprocess.run([str(host_asm_bins["as"]), "-o", str(obj), str(src)], capture_output=True, text=True)
    assert r.returncode == 0, f"as failed:\n{r.stdout}\n{r.stderr}"
    r = subprocess.run([str(host_asm_bins["ld"]), "-b", "-C", "0x0000", "-o", str(raw), str(obj)], capture_output=True, text=True)
    assert r.returncode == 0, f"ld -b failed:\n{r.stdout}\n{r.stderr}"

    expected = bytes([
        0x4C, 0x34, 0x12,             # jmp $1234
        0x6C, 0x34, 0x12,             # jmp ($1234)
        0x7C, 0x34, 0x12,             # jmp ($1234,x)
        0x5C, 0x56, 0x34, 0x12,       # jml f:$123456
        0xDC, 0x34, 0x12,             # jml [$1234]
        0x22, 0x56, 0x34, 0x12,       # jsl f:$123456
        0x20, 0x34, 0x12,             # jsr $1234
        0xFC, 0x34, 0x12,             # jsr ($1234,x)
        0xA3, 0x03,                   # lda $03,s
        0x83, 0x05,                   # sta $05,s
        0xB3, 0x03,                   # lda ($03,s),y
        0x93, 0x07,                   # sta ($07,s),y
        0xA7, 0x12,                   # lda [$12]
        0x87, 0x14,                   # sta [$14]
        0xB7, 0x12,                   # lda [$12],y
        0x97, 0x14,                   # sta [$14],y
        0xAF, 0x56, 0x34, 0x12,       # lda f:$123456
        0xBF, 0x56, 0x34, 0x12,       # lda f:$123456,x
        0x8F, 0x04, 0x03, 0x02,       # sta f:$020304
        0x9F, 0x04, 0x03, 0x02,       # sta f:$020304,x
        0xA5, 0x42,                   # lda @$42
        0xAD, 0x42, 0x00,             # lda |$0042
        0xAF, 0x42, 0x00, 0x00,       # lda f:$000042
        0xB6, 0x10,                   # ldx @$10,y
        0x96, 0x10,                   # stx @$10,y
        0xBE, 0x10, 0x00,             # ldx $10,y (abs,y)
        0xB9, 0x10, 0x00,             # lda $10,y (abs,y)
        0x19, 0x10, 0x00,             # ora $10,y
        0x82, 0x02, 0x00,             # brl after_brl
        0xEA, 0xEA,                   # nop; nop
        0x62, 0x00, 0x00,             # per after_per
        0xF4, 0x34, 0x12,             # pea $1234
        0xD4, 0x42,                   # pei ($42)
        0xC2, 0x30,                   # rep #$30
        0xA9, 0x34, 0x12,             # lda #$1234
        0xA2, 0x78, 0x56,             # ldx #$5678
        0xE2, 0x20,                   # sep #$20
        0xA9, 0x9A,                   # lda #$9a
        0xA0, 0xDE, 0xBC,             # ldy #$bcde
        0xE2, 0x10,                   # sep #$10
        0xA2, 0x7F,                   # ldx #$7f
        0x54, 0x02, 0x01,             # mvn $01, $02 (dst first)
        0x44, 0x04, 0x03,             # mvp $03, $04 (dst first)
        0xA9, 0x56,                   # lda #<$123456
        0xA9, 0x34,                   # lda #>$123456
        0xA9, 0x12,                   # lda #^$123456
        0x56, 0x34, 0x12,             # .long $123456
        0xAA, 0xBB, 0x00, 0x00, 0x00, 0xCC,  # .byte $aa,$bb + .align 4 + .byte $cc
    ])
    actual = raw.read_bytes()
    assert actual == expected, f"Encoding mismatch:\nactual   ({len(actual)}B): {actual.hex(' ')}\nexpected ({len(expected)}B): {expected.hex(' ')}"


def test_host_0x5243_mb81_and_partial_link(host_asm_bins: dict[str, Path], tmp_path: Path) -> None:
    """Verify ld -r parity, 0x5243 Bank-0 exclusion, and MB81 (0x424D) 3-byte cross-bank relocs."""
    import struct
    import subprocess

    # 1. Single-bank 0x5243 + Bank-0 (ZP / ABSOLUTE) exclusion + ld -r parity
    (tmp_path / "defs.inc").write_text("KERN_VEC .equ $008000\n", encoding="ascii")
    s1 = tmp_path / "sb_main.s"
    s2 = tmp_path / "sb_sub.s"
    s1.write_text(
        """\
        .include "defs.inc"
        .export _start
        .code
_start:
        jsl     helper
        lda     #^helper
        lda     f:msg_d
        lda     f:zp_v
        jsl     KERN_VEC
        .data
msg_d:
        .byte   1, 2
        .zp
zp_v:
        .ds     1
""",
        encoding="ascii",
    )
    s2.write_text(
        """\
        .export helper
        .code
helper:
        rtl
""",
        encoding="ascii",
    )
    o1, o2, ro = tmp_path / "sb1.o", tmp_path / "sb2.o", tmp_path / "sbr.o"
    b_dir, b_mer = tmp_path / "sb_dir.neo", tmp_path / "sb_mer.neo"
    for s, o in ((s1, o1), (s2, o2)):
        r = subprocess.run([str(host_asm_bins["as"]), "-o", str(o), str(s)], capture_output=True, text=True)
        assert r.returncode == 0, f"{r.stdout}\n{r.stderr}"
    subprocess.run([str(host_asm_bins["ld"]), "-r", "-o", str(ro), str(o1), str(o2)], check=True)
    subprocess.run([str(host_asm_bins["ld"]), "-o", str(b_dir), str(o1), str(o2)], check=True)
    subprocess.run([str(host_asm_bins["ld"]), "-o", str(b_mer), str(ro)], check=True)
    blob = b_dir.read_bytes()
    assert blob == b_mer.read_bytes(), "Direct link and ld -r link differ!"

    magic, _cpu, _feat, base_pg, hints, a_text, _ad, _ab, entry_off, _as, _ch, _zp = struct.unpack("<HBBBBHHHBBBB", blob[:16])
    assert (magic, base_pg, hints, entry_off) == (0x80A8, 0x10, 0x00, 0x10)
    tr_magic, = struct.unpack("<H", blob[a_text - 2 : a_text])
    tr_cnt, = struct.unpack("<H", blob[a_text - 4 : a_text - 2])
    assert tr_magic == 0x5243 and tr_cnt == 3, f"Expected 3 relocs (jsl, #^, f:msg_d), got {tr_cnt}"

    # 2. Check inspection utilities on merged object
    for util in ("nm", "osize", "dumprelocs"):
        r = subprocess.run([str(host_asm_bins[util]), str(ro)], capture_output=True, text=True)
        assert r.returncode == 0, f"{util} failed:\n{r.stdout}\n{r.stderr}"
    assert " Z " in subprocess.run([str(host_asm_bins["osize"]), str(ro)], capture_output=True, text=True).stdout

    # 3. Multi-bank MB81 (0x424D) with -R 1 and symbolic MVN
    mb_s = tmp_path / "mb.s"
    mb_o = tmp_path / "mb.o"
    mb_b = tmp_path / "mb.neo"
    mb_s.write_text(
        """\
        .export _start
        .code
_start:
        jsl     far_fn
        .bss
dst_b0:
        .ds     4
        .bank   1
        .export far_fn
far_fn:
        lda     f:_start
        lda     #^far_fn
        mvn     ^src_b1, ^dst_b0
        rtl
src_b1:
        .byte   1, 2
""",
        encoding="ascii",
    )
    subprocess.run([str(host_asm_bins["as"]), "-o", str(mb_o), str(mb_s)], check=True)
    subprocess.run([str(host_asm_bins["ld"]), "-R", "1", "-o", str(mb_b), str(mb_o)], check=True)
    mblob = mb_b.read_bytes()
    magic, _cpu, _feat, _bp, hints, a_text, *_ = struct.unpack("<HBBBBHHHBBBB", mblob[:16])
    assert magic == 0x80A8 and hints == (0x80 | 2)
    mb_magic, c_extra, r_extra, rel_cnt, resv = struct.unpack("<HBBHH", mblob[a_text : a_text + 8])
    assert (mb_magic, c_extra, r_extra, rel_cnt, resv) == (0x424D, 1, 1, 5, 0)
    _loff, plen, _bs, _bl = struct.unpack("<HHHH", mblob[a_text + 8 : a_text + 16])
    rel_off = a_text + 16 + plen
    recs = [struct.unpack("<BH", mblob[rel_off + 3 * i : rel_off + 3 * (i + 1)]) for i in range(rel_cnt)]
    assert recs == [(0x01, 0x1013), (0x10, 0x0003), (0x11, 0x0005), (0x10, 0x0007), (0x11, 0x0008)], recs


def test_host_archive_library_rescan(host_asm_bins: dict[str, Path], tmp_path: Path) -> None:
    """Verify ld rescans POSIX ar archives so out-of-order intra-library deps resolve."""
    import subprocess

    s_main = tmp_path / "m.s"
    s_a = tmp_path / "a.s"
    s_b = tmp_path / "b.s"
    s_main.write_text("        .export _start\n        .code\n_start: jsl fn_a\n        rtl\n", encoding="ascii")
    s_a.write_text("        .export fn_a\n        .code\nfn_a:   jsl fn_b\n        rtl\n", encoding="ascii")
    s_b.write_text("        .export fn_b\n        .code\nfn_b:   rtl\n", encoding="ascii")

    o_main, o_a, o_b = tmp_path / "m.o", tmp_path / "a.o", tmp_path / "b.o"
    for s, o in ((s_main, o_main), (s_a, o_a), (s_b, o_b)):
        subprocess.run([str(host_asm_bins["as"]), "-o", str(o), str(s)], check=True)

    lib_a = tmp_path / "libtest.a"
    # Intentionally put b.o BEFORE a.o so pass 1 skips b.o and pass 2 must pick it up
    _make_posix_ar(lib_a, [("b.o", o_b.read_bytes()), ("a.o", o_a.read_bytes())])
    out = tmp_path / "from_lib.neo"
    r = subprocess.run([str(host_asm_bins["ld"]), "-o", str(out), str(o_main), str(lib_a)], capture_output=True, text=True)
    assert r.returncode == 0, f"Archive rescan failed:\n{r.stdout}\n{r.stderr}"

    # Also verify BSD #1/<len> extended member names (>15 chars), __.SYMDEF skipping, -P/-l, and LDLIB
    def _bsd_ar_member(name: str, payload: bytes) -> bytes:
        nb = name.encode("ascii")
        if len(nb) > 15:
            ext = nb + (b"\x00" * ((4 - (len(nb) % 4)) % 4))
            body = ext + payload
            field = f"#1/{len(ext)}".ljust(16).encode("ascii")
        else:
            body = payload
            field = name.ljust(16).encode("ascii")
        hdr = field + b"0           0     0     100644  " + f"{len(body):<10d}".encode("ascii") + b"`\n"
        return hdr + body + (b"\n" if (len(body) & 1) else b"")

    libdir = tmp_path / "mylibs"
    libdir.mkdir()
    bsd_lib = libdir / "libbsdext.a"
    bsd_lib.write_bytes(
        b"!<arch>\n"
        + _bsd_ar_member("__.SYMDEF", b"\x00\x00\x00\x00")
        + _bsd_ar_member("very_long_member_name_beta.o", o_b.read_bytes())
        + _bsd_ar_member("very_long_member_name_alpha.o", o_a.read_bytes())
    )
    out_p = tmp_path / "from_p_l.neo"
    r_p = subprocess.run(
        [str(host_asm_bins["ld"]), "-o", str(out_p), str(o_main), "-P", str(libdir), "-lbsdext"],
        capture_output=True, text=True,
    )
    assert r_p.returncode == 0, f"ld -P/-l with BSD #1/ archive failed:\n{r_p.stdout}\n{r_p.stderr}"
    import os
    env = dict(os.environ, LDLIB=f"/nonexistent:{libdir}")
    out_env = tmp_path / "from_ldlib.neo"
    r_e = subprocess.run(
        [str(host_asm_bins["ld"]), "-o", str(out_env), str(o_main), "-lbsdext"],
        capture_output=True, text=True, env=env,
    )
    assert r_e.returncode == 0, f"ld LDLIB lookup failed:\n{r_e.stdout}\n{r_e.stderr}"


def test_host_error_paths(host_asm_bins: dict[str, Path], tmp_path: Path) -> None:
    """Verify negative/error diagnostics for truncation collision, bad mode, CPU gate, undef sym, and bank overflows."""
    import subprocess

    def run_as(name: str, text: str) -> subprocess.CompletedProcess[str]:
        s = tmp_path / f"{name}.s"
        o = tmp_path / f"{name}.o"
        s.write_text(text, encoding="ascii")
        return subprocess.run([str(host_asm_bins["as"]), "-o", str(o), str(s)], capture_output=True, text=True)

    # 1. 16-char symbol truncation collision
    r = run_as("trunc", "        .code\nlong_symbol_name_alpha: nop\nlong_symbol_name_beta: nop\n")
    assert r.returncode != 0 and "truncation collision" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr

    # 2. Illegal addressing mode (STA #imm)
    r = run_as("badmode", "        .code\n        sta     #$12\n")
    assert r.returncode != 0, "Expected sta #$12 to fail"
    # 2b. Illegal 65C816 class-1 dp,y (LDA @$10,y)
    r = run_as("baddpy", "        .code\n        lda     @$10,y\n")
    assert r.returncode != 0, "Expected lda @$10,y to fail in 65C816 mode"

    # 3. CPU restriction (.6502 rejects 65C816 jsl)
    r = run_as("badcpu", "        .6502\n        .code\n        jsl     $011000\n")
    assert r.returncode != 0, "Expected .6502 jsl to fail"

    # 4. Undefined symbol in ld
    r = run_as("undef", "        .code\n        jsl     no_such_symbol\n")
    assert r.returncode == 0
    r_ld = subprocess.run([str(host_asm_bins["ld"]), "-o", str(tmp_path / "u.neo"), str(tmp_path / "undef.o")], capture_output=True, text=True)
    assert r_ld.returncode != 0, "Expected undefined symbol link failure"

    # 5. Bank 0 overflow (> $F000)
    r = run_as("ovf0", "        .code\n        nop\n        .bss\n        .ds     $e100\n")
    assert r.returncode == 0
    r_ld = subprocess.run([str(host_asm_bins["ld"]), "-o", str(tmp_path / "o0.neo"), str(tmp_path / "ovf0.o")], capture_output=True, text=True)
    assert r_ld.returncode != 0 and "0xF000" in (r_ld.stdout + r_ld.stderr), r_ld.stdout + r_ld.stderr

    # 6. Extra bank overflow (> $FFF0)
    r = run_as("ovf1", "        .code\n        nop\n        .bank   1\n        .ds     $fff1\n")
    assert r.returncode == 0
    r_ld = subprocess.run([str(host_asm_bins["ld"]), "-o", str(tmp_path / "o1.neo"), str(tmp_path / "ovf1.o")], capture_output=True, text=True)
    assert r_ld.returncode != 0 and "0xFFF0" in (r_ld.stdout + r_ld.stderr), r_ld.stdout + r_ld.stderr

    # 7. Undefined scoped & numeric local labels
    r = run_as("undef_loc", "        .code\nfn:\n        bra     .missing\n")
    assert r.returncode != 0 and "undefined local label" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("undef_numf", "        .code\n        bra     9f\n")
    assert r.returncode != 0 and "9f" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("undef_numb", "        .code\n        bra     9b\n")
    assert r.returncode != 0 and "9b" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr

    # 8. Macro error diagnostics (duplicate, unterminated, stray .endm, recursion limit)
    r = run_as("dup_mac", "        .macro m1\n        nop\n        .endm\n        .macro m1\n        nop\n        .endm\n")
    assert r.returncode != 0 and "duplicate macro" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("unterm_mac", "        .macro m2\n        nop\n")
    assert r.returncode != 0 and "unterminated .macro" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("stray_endm", "        .code\n        .endm\n")
    assert r.returncode != 0 and ".endm" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("rec_mac", "        .macro loopm\n        loopm\n        .endm\n        .code\n        loopm\n")
    assert r.returncode != 0 and "nested too deeply" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr

    # 9. >10-char intra-scope local-label truncation collision & macro error context
    r = run_as("loc_trunc", "        .code\nfn:\n.loop_count_alpha: nop\n.loop_count_beta: nop\n")
    assert r.returncode != 0 and "truncation collision" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("mac_ctx", "        .macro bad_mac\n        sta #$12\n        .endm\n        .code\n        bad_mac\n")
    assert r.returncode != 0 and "in macro 'bad_mac'" in (r.stdout + r.stderr), r.stdout + r.stderr

    # 10. Conditional assembly errors & missing -l library
    r = run_as("unterm_if", "        .code\n        .if 1\n        nop\n")
    assert r.returncode != 0 and "unterminated .if" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("dup_else", "        .code\n        .if 1\n        .else\n        .else\n        .endif\n")
    assert r.returncode != 0 and "duplicate .else" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r = run_as("stray_endif", "        .code\n        .endif\n")
    assert r.returncode != 0 and "unexpected .endif" in (r.stdout + r.stderr).lower(), r.stdout + r.stderr
    r_ld = subprocess.run([str(host_asm_bins["ld"]), "-o", str(tmp_path / "ml.neo"), "-lno_such_lib"], capture_output=True, text=True)
    assert r_ld.returncode != 0 and "cannot find -lno_such_lib" in (r_ld.stdout + r_ld.stderr), r_ld.stdout + r_ld.stderr


def test_host_local_labels_and_macros(host_asm_bins: dict[str, Path], tmp_path: Path) -> None:
    """Verify numeric & scoped local labels, macro scope preservation, comment-safe macros, .asciiz, and .if/.ifdef/.ifndef."""
    import subprocess

    inc = tmp_path / "guard.inc"
    inc.write_text(
        """        .ifndef GUARD_INC
GUARD_INC .equ  1
FLAG_ON   .equ  1
        .endif
""",
        encoding="ascii",
    )

    src = tmp_path / "mac_local.s"
    obj = tmp_path / "mac_local.o"
    raw = tmp_path / "mac_local.bin"
    src.write_text(
        r"""        .65c816
        .include "guard.inc"
        .include "guard.inc"

        .macro  add_imm val
        clc                     ; comment with \val and \1 must stay untouched
        adc     #\val
        .endm

        .macro  bump_twice a, b
        add_imm \1
        add_imm \b
        .endm

        .macro  skip_if_zero
        beq     _sk\@_
        inx
_sk\@_:
        .endm

        .macro  def_byte_sym prefix, val
\prefix\()_tag:
        .byte   \val
        .endm

        .code
        .a8
        .i8
fn_one:
        lda     #1010b
.loop:
        skip_if_zero
        dex
        bne     .loop
        bra     .done
        nop
.done:
1:      iny
        beq     1f
        bra     1b
1:      skip_if_zero
fn_two:
.loop:
        .ifdef  FLAG_ON
        bump_twice $03, $05
        .else
        .byte   $FF
        .endif
        .if     0
        .byte   $EE
        .ifdef  NEVER
        .byte   $DD
        .endif
        .else
        .ifdef  add_imm
        beq     .loop
        .endif
        .endif
        rts
        def_byte_sym neo, $42
        .asciiz "OK"
""",
        encoding="ascii",
    )
    r_as = subprocess.run([str(host_asm_bins["as"]), "-o", str(obj), str(src)], capture_output=True, text=True)
    assert r_as.returncode == 0, f"as failed:\n{r_as.stdout}\n{r_as.stderr}"
    r_ld = subprocess.run([str(host_asm_bins["ld"]), "-b", "-C", "0", "-o", str(raw), str(obj)], capture_output=True, text=True)
    assert r_ld.returncode == 0, f"ld -b failed:\n{r_ld.stdout}\n{r_ld.stderr}"

    expected = bytes([
        0xA9, 0x0A,              # lda #1010b (binary literal preserved)
        0xF0, 0x01, 0xE8,        # .loop (fn_one): skip_if_zero #1 (macro label does NOT clobber .loop scope!)
        0xCA,                    # dex
        0xD0, 0xFA,              # bne .loop (-6 back to skip_if_zero #1)
        0x80, 0x01,              # bra .done (+1 over nop)
        0xEA,                    # nop
        0xC8,                    # 1: iny
        0xF0, 0x02,              # beq 1f (+2 over bra 1b)
        0x80, 0xFB,              # bra 1b (-5 to iny)
        0xF0, 0x01, 0xE8,        # 1: skip_if_zero #2
        0x18, 0x69, 0x03,        # fn_two .loop: add_imm $03 (.ifdef FLAG_ON true)
        0x18, 0x69, 0x05,        # add_imm $05
        0xF0, 0xF8,              # beq .loop (.if 0/.else + .ifdef add_imm true)
        0x60,                    # rts
        0x42,                    # neo_tag: .byte $42
        0x4F, 0x4B, 0x00,        # .asciiz "OK"
    ])
    got = raw.read_bytes()
    assert got == expected, f"Mismatch:\ngot: {got.hex()}\nexp: {expected.hex()}"


def test_host_advanced_directives_and_15banks(host_asm_bins: dict[str, Path], tmp_path: Path) -> None:
    """Verify -I, .incbin, .rept/.endr, macro-shadow warning, .bank 0..15, dup global error, headroom, and nm/osize on .a archives."""
    import struct
    import subprocess

    # 1. -I include path, .incbin (full + offset/count), nested .rept/.endr, .rept 0, .rept in .macro, shadow warning
    incdir = tmp_path / "incdir"
    incdir.mkdir()
    (incdir / "defs.inc").write_text("MAGIC_VAL .equ $5A\n", encoding="ascii")
    (incdir / "blob.bin").write_bytes(bytes([0x10, 0x20, 0x30, 0x40, 0x50, 0x60]))

    src = tmp_path / "adv.s"
    obj = tmp_path / "adv.o"
    raw = tmp_path / "adv.bin"
    src.write_text(
        r"""        .65c816
        .include "defs.inc"

        .macro  nop
        .byte   $AA
        .endm

        .macro  emit_n cnt, val
        .rept   \cnt
        .byte   \val
        .endr
        .endm

        .code
        .byte   MAGIC_VAL
        .incbin "blob.bin", 2, 3
        .incbin "blob.bin", 5
        .rept   2
        .rept   3
        .byte   $11
        .endr
        .endr
        .rept   0
        .byte   $FF
        .endr
        emit_n  2, $22
        nop
""",
        encoding="ascii",
    )
    r_as = subprocess.run(
        [str(host_asm_bins["as"]), "-I", str(incdir), "-o", str(obj), str(src)],
        capture_output=True, text=True,
    )
    assert r_as.returncode == 0, f"as -I failed:\n{r_as.stdout}\n{r_as.stderr}"
    assert "warning: macro 'nop' shadows opcode or directive" in r_as.stderr, r_as.stderr

    r_ld = subprocess.run(
        [str(host_asm_bins["ld"]), "-b", "-C", "0", "-o", str(raw), str(obj)],
        capture_output=True, text=True,
    )
    assert r_ld.returncode == 0, f"ld -b failed:\n{r_ld.stdout}\n{r_ld.stderr}"
    expected = bytes([0x5A, 0x30, 0x40, 0x50, 0x60, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x22, 0x22, 0xAA])
    assert raw.read_bytes() == expected, f"got {raw.read_bytes().hex()}, exp {expected.hex()}"

    # Unterminated .rept and stray .endr error paths
    for tag, body, needle in [
        ("unterm_rept", "        .code\n        .rept 2\n        nop\n", "unterminated .rept"),
        ("stray_endr", "        .code\n        .endr\n", "unexpected .endr"),
    ]:
        p = tmp_path / f"{tag}.s"
        p.write_text(body, encoding="ascii")
        re = subprocess.run([str(host_asm_bins["as"]), "-o", str(tmp_path / f"{tag}.o"), str(p)], capture_output=True, text=True)
        assert re.returncode != 0 and needle in (re.stdout + re.stderr).lower(), re.stdout + re.stderr

    # 2. .bank 10 and .bank 15 (5-bit segment IDs / REL_SEG_HI=0x40) across as, ld -N, ld -r, nm, osize, dumprelocs
    b15_s = tmp_path / "b15.s"
    b15_o = tmp_path / "b15.o"
    b15_r = tmp_path / "b15_r.o"
    b15_neo = tmp_path / "b15.neo"
    b15_map = tmp_path / "b15.map"
    b15_s.write_text(
        """        .65c816
        .export _start
        .export fn_b10
        .export fn_b15
        .code
_start:
        jsl     fn_b10
        jsl     fn_b15
        rtl
        .bank   10
fn_b10:
        lda     f:tbl_b15
        rtl
        .bank15
fn_b15:
        nop
        rtl
tbl_b15:
        .byte   $77
""",
        encoding="ascii",
    )
    subprocess.run([str(host_asm_bins["as"]), "-o", str(b15_o), str(b15_s)], check=True)
    subprocess.run([str(host_asm_bins["ld"]), "-r", "-o", str(b15_r), str(b15_o)], check=True)
    r_mb = subprocess.run(
        [str(host_asm_bins["ld"]), "-t", "-m", str(b15_map), "-o", str(b15_neo), str(b15_r)],
        capture_output=True, text=True,
    )
    assert r_mb.returncode == 0, f"15-bank MB81 link failed:\n{r_mb.stdout}\n{r_mb.stderr}"
    assert "; NEO Bank 0:" in r_mb.stdout and "headroom=" in r_mb.stdout, r_mb.stdout
    map_txt = b15_map.read_text(encoding="ascii")
    assert "; NEO Bank 0:" in map_txt and "; NEO MB81: code_extra=15" in map_txt, map_txt
    assert " E fn_b10" in map_txt and " J fn_b15" in map_txt, map_txt

    img = b15_neo.read_bytes()
    magic, _, _, _, a_hints, a_text = struct.unpack_from("<HBBBBH", img, 0)
    assert magic == 0x80A8 and a_hints == (0x80 | 15)
    mb_magic, code_extra, ram_extra, nrel = struct.unpack_from("<HBBH", img, a_text)
    assert mb_magic == 0x424D and code_extra == 15 and ram_extra == 0 and nrel == 3

    # Check nm, osize, and dumprelocs decode banks 10 ('E') and 15 ('J')
    r_nm = subprocess.run([str(host_asm_bins["nm"]), str(b15_o)], capture_output=True, text=True, check=True)
    assert " E fn_b10" in r_nm.stdout and " J fn_b15" in r_nm.stdout, r_nm.stdout
    r_os = subprocess.run([str(host_asm_bins["osize"]), str(b15_o)], capture_output=True, text=True, check=True)
    assert ": E " in r_os.stdout and ": J " in r_os.stdout, r_os.stdout
    r_dr = subprocess.run([str(host_asm_bins["dumprelocs"]), str(b15_o)], capture_output=True, text=True, check=True)
    assert r_dr.returncode == 0 and "fn_b15" in r_dr.stdout, r_dr.stdout

    # 3. Duplicate global symbol error in ld (must fail non-zero and name both object files)
    d1_s = tmp_path / "dup1.s"
    d2_s = tmp_path / "dup2.s"
    d1_o = tmp_path / "dup1.o"
    d2_o = tmp_path / "dup2.o"
    d1_s.write_text("        .export clash_sym\n        .code\nclash_sym: nop\n", encoding="ascii")
    d2_s.write_text("        .export clash_sym\n        .code\nclash_sym: rts\n", encoding="ascii")
    subprocess.run([str(host_asm_bins["as"]), "-o", str(d1_o), str(d1_s)], check=True)
    subprocess.run([str(host_asm_bins["as"]), "-o", str(d2_o), str(d2_s)], check=True)
    r_dup = subprocess.run(
        [str(host_asm_bins["ld"]), "-o", str(tmp_path / "dup.neo"), str(d1_o), str(d2_o)],
        capture_output=True, text=True,
    )
    assert r_dup.returncode != 0, "Expected duplicate global symbol link to fail"
    assert "multiply defined" in r_dup.stderr and "dup1.o" in r_dup.stderr and "dup2.o" in r_dup.stderr, r_dup.stderr

    # 4. Direct lib.a archive inspection in nm and osize (BSD #1/<len> long name + __.SYMDEF skipping)
    def _bsd_member(name: str, payload: bytes) -> bytes:
        nb = name.encode("ascii")
        if len(nb) > 15:
            ext = nb + (b"\x00" * ((4 - (len(nb) % 4)) % 4))
            body = ext + payload
            field = f"#1/{len(ext)}".ljust(16).encode("ascii")
        else:
            body = payload
            field = name.ljust(16).encode("ascii")
        hdr = field + b"0           0     0     100644  " + f"{len(body):<10d}".encode("ascii") + b"`\n"
        return hdr + body + (b"\n" if (len(body) & 1) else b"")

    ar_p = tmp_path / "libinspect.a"
    ar_p.write_bytes(
        b"!<arch>\n"
        + _bsd_member("__.SYMDEF", b"\x00\x00\x00\x00")
        + _bsd_member("super_long_archive_member.o", b15_o.read_bytes())
    )
    r_nm_a = subprocess.run([str(host_asm_bins["nm"]), str(ar_p)], capture_output=True, text=True)
    assert r_nm_a.returncode == 0, f"nm on .a failed:\n{r_nm_a.stdout}\n{r_nm_a.stderr}"
    assert "libinspect.a(super_long_archive_member.o):" in r_nm_a.stdout, r_nm_a.stdout
    assert " J fn_b15" in r_nm_a.stdout, r_nm_a.stdout

    r_os_a = subprocess.run([str(host_asm_bins["osize"]), str(ar_p)], capture_output=True, text=True)
    assert r_os_a.returncode == 0, f"osize on .a failed:\n{r_os_a.stdout}\n{r_os_a.stderr}"
    assert "libinspect.a(super_long_archive_member.o): J " in r_os_a.stdout, r_os_a.stdout


@pytest.mark.slow
def test_fuzix_asm_man_pages_on_fuzix(tmp_path: Path) -> None:
    """Verify man(1) and whatis(1) render as, ld, nm, osize, and dumprelocs pages on FUZIX."""
    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    extra_bins = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}
    assert "man" in extra_bins and "marksman" in extra_bins and "whatis" in extra_bins
    sd_img = tmp_path / "asm_man_sd.img"
    build_sd_image(sd_img, fs_blocks=8192, extra_bins=extra_bins, include_man=True)

    cmds = [
        "man as | cat",
        "man ld | cat",
        "man nm | cat",
        "man osize | cat",
        "man dumprelocs | cat",
        "man ar | cat",
        "man make | cat",
        "whatis as",
        "whatis ar",
        "whatis make",
    ]
    out = _run_session(sd_img, cmds, max_steps=140_000_000, stall_limit=30_000_000)
    print(out)

    for phrase in (
        "AIM-65 NEO native 65C816 assembler",
        "LOCAL LABELS & MACROS",
        "AIM-65 NEO 24-bit 65C816 linker",
        "list symbols from 65C816 object files",
        "display segment sizes of 65C816 object files",
        "disassemble object segment bytes",
        "create and maintain static object archives",
        "maintain and rebuild program targets",
    ):
        assert phrase in out, f"Missing {phrase!r} in man output:\n{out}"


@pytest.mark.slow
def test_native_make_ar_macros_and_local_labels_on_fuzix(tmp_path: Path) -> None:
    """Verify native /bin/make (lib.a(member.o) timestamps, .s.o, $(ASFLAGS)), /bin/ar (#1/ long member), /bin/as (2-bank MB81, -I, .incbin, .rept, macros, .ifndef), nm/osize on .a, and ld -P/-l/-m headroom on FUZIX."""
    sys.path.insert(0, str((REPO_ROOT / "fuzix" / "tools").resolve()))
    from mk_sdcard import build_sd_image

    makefile_txt = (
        "ASFLAGS = -I inc\n"
        "all: mactest\n"
        "libneo.a(long_string_helper.o): long_string_helper.o\n"
        "\t$(AR) $(ARFLAGS) libneo.a long_string_helper.o\n"
        "mactest: main.o libneo.a(long_string_helper.o)\n"
        "\t$(LD) -m map.txt -t -o mactest main.o -P . -lneo\n"
        "clean:\n"
        "\t$(RM) *.o libneo.a mactest map.txt\n"
    )
    macros_inc = (
        "        .ifndef MACROS_INC\n"
        "MACROS_INC .equ 1\n"
        "        .macro sys_write buf, len\n"
        "        rep #$30\n"
        "        lda #\\len\n"
        "        pha\n"
        "        ldy #\\buf\n"
        "        ldx #$0001\n"
        "        lda #$0008\n"
        "        brk #$00\n"
        "        plx\n"
        "        .endm\n"
        "        .macro bump_char dst\n"
        "        lda f:\\dst\n"
        "        beq _skip\\@\n"
        "        inc a\n"
        "        sta f:\\dst\n"
        "_skip\\@:\n"
        "        .endm\n"
        "        .endif\n"
    )
    libstr_s = (
        '        .include "macros.inc"\n'
        '        .include "macros.inc"\n'
        "        .export copy_msg\n"
        "        .code\n"
        "copy_msg:\n"
        "        sep #$30\n"
        "        ldx #$00\n"
        ".loop:\n"
        "        lda f:src_msg,x\n"
        "        beq 1f\n"
        "        sta f:dst_buf,x\n"
        "        inx\n"
        "        bra .loop\n"
        "1:      rtl\n"
        "        .data\n"
        "src_msg:\n"
        '        .incbin "prefix.bin", 1, 14\n'
        '        .asciiz "0\\n"\n'
    )
    main_s = (
        '        .include "macros.inc"\n'
        "        .export _start\n"
        "        .export dst_buf\n"
        "        .code\n"
        "_start:\n"
        "        jsl copy_msg\n"
        "        sep #$30\n"
        "        .rept 2\n"
        "        bump_char dst_buf+14\n"
        "        .endr\n"
        "        sys_write dst_buf, 16\n"
        "        ldx #$0000\n"
        "        lda #$0000\n"
        "        brk #$00\n"
        "        .bss\n"
        "dst_buf:\n"
        "        .ds 24\n"
    )

    extra_bins = {p.stem: p.read_bytes() for p in sorted(BIN_DIR.glob("*.bin"))}
    assert "ar" in extra_bins and "make" in extra_bins and "as" in extra_bins and "ld" in extra_bins
    extra_files = {
        "/src/Makefile": makefile_txt.encode("ascii"),
        "/src/inc/macros.inc": macros_inc.encode("ascii"),
        "/src/inc/prefix.bin": b"XMAKE-AR-MACRO-Y",
        "/src/long_string_helper.s": libstr_s.encode("ascii"),
        "/src/main.s": main_s.encode("ascii"),
    }
    sd_img = tmp_path / "make_ar_sd.img"
    build_sd_image(sd_img, fs_blocks=8192, extra_bins=extra_bins, extra_files=extra_files)

    cmds = [
        "cd /src",
        "make",
        "ar t libneo.a",
        "nm libneo.a",
        "osize libneo.a",
        "head -3 map.txt",
        "./mactest ; echo RC=$?",
        "make -q ; echo UTD=$?",
        "sleep 2 && touch long_string_helper.o && make -q ; echo STALE=$?",
        "make clean && ls",
    ]
    out = _run_session(sd_img, cmds, max_steps=220_000_000, stall_limit=45_000_000)
    print(out)
    assert "long_string_helper.o" in out, f"ar t missing long_string_helper.o:\n{out}"
    assert "libneo.a(long_string_helper.o):" in out, f"nm/osize direct archive inspection missing:\n{out}"
    assert "; NEO Bank 0:" in out and "headroom=" in out, f"ld headroom missing in map.txt:\n{out}"
    assert "MAKE-AR-MACRO-2" in out, f"Expected binary output MAKE-AR-MACRO-2:\n{out}"
    assert "RC=0" in out, f"Expected RC=0:\n{out}"
    assert "UTD=0" in out, f"Expected make -q archive-member up-to-date exit 0:\n{out}"
    assert "STALE=2" in out, f"Expected make -q archive-member stale exit 2 after touch:\n{out}"
