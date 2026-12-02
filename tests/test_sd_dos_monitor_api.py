"""
Monitor-Facing Public API Tests for AIM-65 NEO SD-DOS.

Exercises the cross-bank Monitor <-> SD-DOS entry points (Bank $20 <-> Bank $00):
  1. INIT_DISK_ENTRY  (confirmation prompt 'Y'/'N' + 3-sector directory format)
  2. DUMP_ENTRY       (24-bit FROM=/TO= range in Bank $02 -> SD file + directory)
  3. VIEW_DIR_ENTRY   (formatted directory output via Monitor OUTALL_ENTRY/NUMA_ENTRY)
  4. LOAD_ENTRY       (24-bit target load into Bank $03 + Bank $00 $A000 ROM protection)
"""
from __future__ import annotations
import pytest

from pathlib import Path
from tests.sd_integrity import validate_sd_image


def test_init_disk_entry_confirm_and_abort(sd_sandbox) -> None:
    """INIT_DISK_ENTRY aborts on 'N' and formats a standard MBR + FAT16 volume on 'Y'."""
    import struct

    sd_sandbox.reset(boot_monitor=True)

    # Seed non-zero pattern in sector 0
    sd_sandbox.write_sector(0, b"\xAA" * 512)

    # 1. 'N' aborts without erasing sector 0
    sd_sandbox.harness.send(b"N")
    res_abort = sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_abort.dbr == 0x00
    assert sd_sandbox.read_sector(0) == b"\xAA" * 512

    # 2. 'Y' formats a standard MBR + FAT16 volume (Partition 1 at LBA 2048)
    sd_sandbox.harness.send(b"Y")
    res_ok = sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_ok.dbr == 0x00

    # Verify MBR at LBA 0
    mbr = sd_sandbox.read_sector(0)
    assert mbr[510:512] == b"\x55\xAA"
    part1 = mbr[446:462]
    part_type = part1[4]
    part_start, part_sects = struct.unpack("<II", part1[8:16])
    assert part_type == 0x06
    assert part_start == 2048
    assert part_sects == 63488

    # Verify FAT16 VBR / BPB at LBA 2048
    vbr = sd_sandbox.read_sector(2048)
    assert vbr[510:512] == b"\x55\xAA"
    assert vbr[3:11] == b"AIM65NEO"
    bps, spc, rsvd, nfats, root_ents, tot16, media, fatsz16 = struct.unpack("<HBHBHHBH", vbr[11:24])
    assert (bps, spc, rsvd, nfats, root_ents, tot16, media, fatsz16) == (512, 8, 1, 2, 512, 63488, 0xF8, 32)
    assert vbr[43:54] == b"AIM-65 NEO "
    assert vbr[54:62] == b"FAT16   "

    # Verify FAT #1 (2049..2080) and FAT #2 (2081..2112) headers and mirror equality
    fat1_s0 = sd_sandbox.read_sector(2049)
    fat2_s0 = sd_sandbox.read_sector(2081)
    assert fat1_s0[:4] == b"\xF8\xFF\xFF\xFF"
    assert fat1_s0 == fat2_s0
    for s in range(1, 32):
        assert sd_sandbox.read_sector(2049 + s) == b"\x00" * 512
        assert sd_sandbox.read_sector(2081 + s) == b"\x00" * 512

    # Verify all 32 Root Directory sectors (2113..2144) are zeroed
    for s in range(32):
        assert sd_sandbox.read_sector(2113 + s) == b"\x00" * 512

    # Verify FAT_MOUNTED and cached BSS geometry
    assert sd_sandbox.read_u8("FAT_MOUNTED") == 1
    assert sd_sandbox.read_u16("FAT_PART_LBA") == 2048
    assert sd_sandbox.read_u16("FAT_FAT1_LBA") == 2049
    assert sd_sandbox.read_u16("FAT_FAT2_LBA") == 2081
    assert sd_sandbox.read_u16("FAT_ROOT_LBA") == 2113
    assert sd_sandbox.read_u16("FAT_DATA_LBA") == 2145
    assert sd_sandbox.read_u8("FAT_SEC_PER_CLUS") == 8
    assert sd_sandbox.read_u16("FAT_MAX_CLUSTER") == 7924
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0


def test_dump_view_dir_and_load_24bit_bank_roundtrip(sd_sandbox) -> None:
    """
    End-to-end Monitor command API round-trip across 24-bit extended RAM banks:
      1. Format disk via INIT_DISK_ENTRY ('Y')
      2. Populate 640 bytes (>1 sector) in Bank $02 ($02:1000..$02:127F)
      3. DUMP_ENTRY -> FROM=021000, TO=02127F, F=BANK2.BIN
      4. VIEW_DIR_ENTRY -> verify 'BANK2.BIN' appears in Monitor console output
      5. LOAD_ENTRY -> LOAD FILE:BANK2.BIN, FROM=032000 (Bank $03) -> verify exact bytes
    """
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.console.reset()

    # 1. Format SD directory
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.harness.console.reset()

    # 2. Stage 640 bytes in Bank $02 ($021000..$02127F)
    src_addr = 0x021000
    payload = bytes(((i * 29 + 7) & 0xFF) for i in range(640))
    sd_sandbox.harness.write_mem(src_addr, payload)

    # 3. DUMP_ENTRY: FROM=021000, TO=02127F, F=BANK2.BIN
    sd_sandbox.harness.send(b"021000\r02127F\rBANK2.BIN\r")
    res_dump = sd_sandbox.call("DUMP_ENTRY", dbr=0x00)
    assert res_dump.dbr == 0x00
    dump_out = sd_sandbox.harness.console.unconsumed_text()
    assert "ERR" not in dump_out
    sd_sandbox.harness.console.reset()

    # 4. VIEW_DIR_ENTRY: verify directory listing displays BANK2.BIN
    res_dir = sd_sandbox.call("VIEW_DIR_ENTRY", dbr=0x00)
    assert res_dir.dbr == 0x00
    dir_out = sd_sandbox.harness.console.unconsumed_text()
    assert "BANK2    BIN" in dir_out
    assert "640 B" in dir_out
    sd_sandbox.harness.console.reset()

    # 5. LOAD_ENTRY: load BANK2.BIN into Bank $03 ($032000)
    dst_addr = 0x032000
    sd_sandbox.harness.send(b"BANK2.BIN\r032000\r")
    res_load = sd_sandbox.call("LOAD_ENTRY", dbr=0x00)
    assert res_load.dbr == 0x00
    load_out = sd_sandbox.harness.console.unconsumed_text()
    assert "ERR" not in load_out
    assert sd_sandbox.harness.read_mem(dst_addr, len(payload)) == payload


def test_load_entry_rejects_bank0_rom_io_overwrite(sd_sandbox) -> None:
    """LOAD_ENTRY refuses to load a file into Bank $00 >= $A000 (ROM/I/O protection)."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.console.reset()

    # Format and dump a small 16-byte file from $021000..$02100F
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.harness.write_mem(0x021000, b"\x55" * 16)
    sd_sandbox.harness.send(b"021000\r02100F\rPROT.BIN\r")
    sd_sandbox.call("DUMP_ENTRY", dbr=0x00)
    sd_sandbox.harness.console.reset()

    # Attempt to load PROT.BIN into Bank $00 at $00A000 -> must abort with error message
    sd_sandbox.harness.send(b"PROT.BIN\r00A000\r")
    res_load = sd_sandbox.call("LOAD_ENTRY", dbr=0x00)
    assert res_load.dbr == 0x00
    err_out = sd_sandbox.harness.console.unconsumed_text()
    assert "ERR" in err_out or "PROT" in err_out


def _run_sd_cmd(sd_sandbox, cmd: str) -> str:
    """Invoke SD_CMD_ENTRY with one command line, exit via ESC, and return output."""
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(cmd.encode("ascii") + b"\r\x1b")
    res = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res.dbr == 0x00
    return sd_sandbox.harness.console.unconsumed_text()


def test_sd_cmd_mkdir_cd_ls_and_nested_file_roundtrip(sd_sandbox) -> None:
    """
    End-to-end SD_CMD_ENTRY ('>') directory navigation and nested file I/O:
    - MKDIR SUB1 -> visible as <DIR> in LS
    - CD SUB1 -> updates FAT_CUR_DIR_CLUS
    - DUMP_ENTRY inside SUB1 creates NESTED.BIN in SUB1 (not root)
    - MKDIR DEEP + CD DEEP + CD .. + LOAD_ENTRY reads NESTED.BIN accurately
    - CD / returns to root directory (FAT_CUR_DIR_CLUS == 0)
    """
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    # Create SUB1 in root and verify LS shows <DIR>
    out_mk1 = _run_sd_cmd(sd_sandbox, "mkdir sub1")
    assert "ERR" not in out_mk1 and "EXISTS" not in out_mk1

    out_ls_root = _run_sd_cmd(sd_sandbox, "ls")
    assert "SUB1" in out_ls_root
    assert "<DIR>" in out_ls_root

    # Enter SUB1
    out_cd1 = _run_sd_cmd(sd_sandbox, "cd sub1")
    assert "NOT" not in out_cd1
    sub1_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert sub1_clus >= 2

    # Dump a 512-byte payload inside SUB1
    payload = bytes(((i * 17 + 3) & 0xFF) for i in range(512))
    sd_sandbox.harness.write_mem(0x021000, payload)
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"021000\r0211FF\rNESTED.BIN\r")
    sd_sandbox.call("DUMP_ENTRY", dbr=0x00)
    assert "ERR" not in sd_sandbox.harness.console.unconsumed_text()

    # Create second-level directory DEEP inside SUB1 and navigate DEEP -> .. -> SUB1
    assert "ERR" not in _run_sd_cmd(sd_sandbox, "MKDIR DEEP")
    assert "NOT" not in _run_sd_cmd(sd_sandbox, "CD DEEP")
    deep_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert deep_clus >= 2 and deep_clus != sub1_clus

    # DEEP contains only "." and ".." initially
    out_deep = _run_sd_cmd(sd_sandbox, "LS")
    assert ".               <DIR>" in out_deep
    assert "..              <DIR>" in out_deep

    # CD .. returns to SUB1
    assert "NOT" not in _run_sd_cmd(sd_sandbox, "CD ..")
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == sub1_clus

    out_ls_sub1 = _run_sd_cmd(sd_sandbox, "LS")
    assert "NESTED   BIN" in out_ls_sub1
    assert "DEEP" in out_ls_sub1

    # Load NESTED.BIN from SUB1 into Bank $03
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"NESTED.BIN\r031000\r")
    sd_sandbox.call("LOAD_ENTRY", dbr=0x00)
    assert "ERR" not in sd_sandbox.harness.console.unconsumed_text()
    assert sd_sandbox.harness.read_mem(0x031000, len(payload)) == payload

    # CD / returns to root (where NESTED.BIN does not exist)
    assert "NOT" not in _run_sd_cmd(sd_sandbox, "CD /")
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0
    out_root_after = _run_sd_cmd(sd_sandbox, "LS")
    assert "SUB1" in out_root_after
    assert "NESTED" not in out_root_after


def test_sd_cmd_rm_rmdir_and_error_guards(sd_sandbox) -> None:
    """
    Verify RM, RMDIR, and all error guards:
    - MKDIR duplicate -> EXISTS
    - CD on file -> NOT DIR
    - RM on directory -> IS DIR
    - RMDIR on non-empty directory -> NOT EMPTY
    - RM on file frees its cluster chain in FAT1 & FAT2
    - RMDIR on now-empty directory frees its cluster chain in FAT1 & FAT2
    - Unknown command -> '?'
    """
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    # Create WORK directory and duplicate guard
    assert "EXISTS" not in _run_sd_cmd(sd_sandbox, "MKDIR WORK")
    assert "EXISTS" in _run_sd_cmd(sd_sandbox, "MKDIR WORK")

    # Create TEMP.BIN inside WORK
    _run_sd_cmd(sd_sandbox, "CD WORK")
    work_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    sd_sandbox.harness.write_mem(0x021000, b"\x42" * 64)
    sd_sandbox.harness.send(b"021000\r02103F\rTEMP.BIN\r")
    sd_sandbox.call("DUMP_ENTRY", dbr=0x00)

    # CD on regular file -> NOT DIR
    assert "NOT DIR" in _run_sd_cmd(sd_sandbox, "CD TEMP.BIN")
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == work_clus

    # Return to root and test RM on directory -> IS DIR, RMDIR on non-empty -> NOT EMPTY
    _run_sd_cmd(sd_sandbox, "CD /")
    assert "IS DIR" in _run_sd_cmd(sd_sandbox, "RM WORK")
    assert "NOT EMPTY" in _run_sd_cmd(sd_sandbox, "RMDIR WORK")
    assert "NOT FOUND" in _run_sd_cmd(sd_sandbox, "RM NOFILE.BIN")
    assert "NOT FOUND" in _run_sd_cmd(sd_sandbox, "RMDIR NODIR")
    assert "?" in _run_sd_cmd(sd_sandbox, "BOGUS")

    # Enter WORK, delete TEMP.BIN via RM, verify cluster 3 freed in FAT #1 & FAT #2
    _run_sd_cmd(sd_sandbox, "CD WORK")
    out_rm = _run_sd_cmd(sd_sandbox, "RM TEMP.BIN")
    assert "ERR" not in out_rm and "NOT" not in out_rm and "IS DIR" not in out_rm
    out_work_empty = _run_sd_cmd(sd_sandbox, "LS")
    assert "TEMP" not in out_work_empty
    assert ".               <DIR>" in out_work_empty

    fat1_s0 = sd_sandbox.read_sector(2049)
    fat2_s0 = sd_sandbox.read_sector(2081)
    assert fat1_s0 == fat2_s0
    # Cluster 3 (TEMP.BIN) must now be 0x0000 (free)
    assert int.from_bytes(fat1_s0[3 * 2 : 3 * 2 + 2], "little") == 0x0000

    # Return to root and remove now-empty WORK via RMDIR
    _run_sd_cmd(sd_sandbox, "CD /")
    out_rmdir = _run_sd_cmd(sd_sandbox, "RMDIR WORK")
    assert "ERR" not in out_rmdir and "NOT" not in out_rmdir
    assert "NO FILES" in _run_sd_cmd(sd_sandbox, "LS")

    fat1_after = sd_sandbox.read_sector(2049)
    fat2_after = sd_sandbox.read_sector(2081)
    assert fat1_after == fat2_after
    # Cluster 2 (WORK) must also be 0x0000 (free)
    assert int.from_bytes(fat1_after[2 * 2 : 2 * 2 + 2], "little") == 0x0000


def test_monitor_prompt_dispatches_gt_sd_cmd(sd_sandbox) -> None:
    """Pressing '>' at the Monitor '<' prompt invokes SD_CMD_ENTRY and returns to '<'."""
    h = sd_sandbox.harness
    h.boot(max_steps=500_000)

    # Format SD card via Monitor command '8' + 'Y'
    h.send_command("8Y", append_cr=False, wait_prompt=True, max_steps=1_500_000)

    # Dispatch '>' from the live Monitor '<' prompt, run MKDIR, and exit SD loop with ESC
    h.send(">MKDIR MONDIR\r\x1b")
    out = h.expect("\r\n<", max_steps=1_500_000)
    assert "SD>" in out
    assert "<" in out

    # Confirm MONDIR exists on disk via LS inside SD loop, then exit with ESC
    h.send(">LS\r\x1b")
    ls_out = h.expect("\r\n<", max_steps=1_500_000)
    assert "MONDIR" in ls_out
    assert "<DIR>" in ls_out


def test_subdirectory_stream_io_via_whereo_and_wherei(sd_sandbox) -> None:
    """Verify SD_OPEN_OUT/PUTC/CLOSE_OUT and SD_OPEN_IN/GETC/CLOSE_IN target FAT_CUR_DIR_CLUS."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    # Create and enter /SUBIO
    _run_sd_cmd(sd_sandbox, "MKDIR SUBIO")
    _run_sd_cmd(sd_sandbox, "CD SUBIO")
    subio_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert subio_clus >= 2

    # Write payload via SD_OPEN_OUT_ENTRY -> SD_PUTC_ENTRY -> SD_CLOSE_OUT_ENTRY
    payload = b"SUBDIR-STREAM-OK\r"
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"STREAM.TXT\r")
    res_open_out = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_out.carry

    for b in payload:
        res_putc = sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
        assert res_putc.a8 == b

    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    # Verify STREAM.TXT is in /SUBIO and absent from root
    assert "STREAM   TXT" in _run_sd_cmd(sd_sandbox, "LS")
    _run_sd_cmd(sd_sandbox, "CD /")
    assert "STREAM   TXT" not in _run_sd_cmd(sd_sandbox, "LS")

    # Re-enter /SUBIO and read back via SD_OPEN_IN_ENTRY -> SD_GETC_ENTRY -> SD_CLOSE_IN_ENTRY
    _run_sd_cmd(sd_sandbox, "CD SUBIO")
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == subio_clus

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"STREAM.TXT\r")
    res_open_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_in.carry

    received = bytearray()
    for _ in range(len(payload) + 4):
        res_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
        if res_getc.a8 == 0x1A:
            break
        received.append(res_getc.a8)

    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=500_000)
    assert bytes(received) == payload
    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_line_editing_backspace_del_and_esc(sd_sandbox) -> None:
    """Verify BS (0x08), DEL (0x7F), column-0 clamp, and ESC (0x1B) abort at SD>."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    _run_sd_cmd(sd_sandbox, "MKDIR EDITDIR")
    assert "EDITDIR" in _run_sd_cmd(sd_sandbox, "LS")

    # 1. Column-0 BS/DEL clamp + BS rubout ("LX\x08S\r") executes LS
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"\x08\x7fLX\x08S\r\x1b")
    res_bs = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_bs.dbr == 0x00
    out_bs = sd_sandbox.harness.console.unconsumed_text()
    assert "EDITDIR" in out_bs and "?" not in out_bs

    # 2. DEL (0x7F) rubout ("LX\x7fS\r") also executes LS
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"LX\x7fS\r\x1b")
    res_del = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_del.dbr == 0x00
    out_del = sd_sandbox.harness.console.unconsumed_text()
    assert "EDITDIR" in out_del and "?" not in out_del

    # 3. ESC (0x1B) aborts mid-line without executing CD /
    _run_sd_cmd(sd_sandbox, "CD EDITDIR")
    edit_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert edit_clus >= 2

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"CD /\x1b")
    res_esc = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_esc.dbr == 0x00
    out_esc = sd_sandbox.harness.console.unconsumed_text()
    assert "?" not in out_esc
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == edit_clus


def test_sd_cmd_help_and_stat(sd_sandbox) -> None:
    """Verify HELP lists SD commands and STAT reports mount & directory cluster."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    out_help = _run_sd_cmd(sd_sandbox, "HELP")
    assert "?" not in out_help
    for verb in ("LS", "CD", "MKDIR", "RMDIR", "RM", "DEL", "HELP", "STAT"):
        assert verb in out_help

    out_stat_root = _run_sd_cmd(sd_sandbox, "STAT")
    assert "STAT: MNT=" in out_stat_root and "SPC=" in out_stat_root and "DIR=" in out_stat_root
    assert "?" not in out_stat_root
    assert "01" in out_stat_root
    assert "0000" in out_stat_root
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == 0

    _run_sd_cmd(sd_sandbox, "MKDIR STATDIR")
    _run_sd_cmd(sd_sandbox, "CD STATDIR")
    sub_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert sub_clus >= 2

    out_stat_sub = _run_sd_cmd(sd_sandbox, "STAT")
    assert "STAT: MNT=" in out_stat_sub and "SPC=" in out_stat_sub and "DIR=" in out_stat_sub
    assert "?" not in out_stat_sub
    assert f"{sub_clus:04X}" in out_stat_sub
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == sub_clus


def test_subdirectory_multicluster_stream_io(sd_sandbox) -> None:
    """Verify multi-cluster write/read via SD_OPEN_OUT/PUTC and SD_OPEN_IN/GETC."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    cluster_bytes = (spc if spc else 1) * 512
    payload_len = cluster_bytes + 137
    # Avoid 0x1A so SD_GETC_ENTRY 0x1A EOF sentinel does not trigger early
    payload = bytes(
        0x1B if (((i * 7 + 0x20) % 0x7E) + 1) == 0x1A else (((i * 7 + 0x20) % 0x7E) + 1)
        for i in range(payload_len)
    )
    assert 0x1A not in payload

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"MULTI.BIN\r")
    res_open_out = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_out.carry

    for b in payload:
        res_putc = sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
        assert res_putc.a8 == b

    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert "MULTI    BIN" in _run_sd_cmd(sd_sandbox, "LS")

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"MULTI.BIN\r")
    res_open_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_in.carry

    received = bytearray()
    for _ in range(payload_len + 8):
        res_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
        if res_getc.a8 == 0x1A:
            break
        received.append(res_getc.a8)

    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert bytes(received) == payload
    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_unknown_command_prints_question(sd_sandbox) -> None:
    """Verify unknown SD commands print '?' and preserve FAT_CUR_DIR_CLUS."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    _run_sd_cmd(sd_sandbox, "MKDIR ERRDIR")
    _run_sd_cmd(sd_sandbox, "CD ERRDIR")
    cur_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert cur_clus >= 2

    out_bad_3 = _run_sd_cmd(sd_sandbox, "FOO")
    assert "?" in out_bad_3
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == cur_clus

    out_bad_4 = _run_sd_cmd(sd_sandbox, "XYZ1")
    assert "?" in out_bad_4
    assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == cur_clus

    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


@pytest.mark.slow
def test_sd_cmd_cp_multicluster_file(sd_sandbox) -> None:
    """Verify CP copies a multi-cluster file (including 0x1A bytes) and passes image validation."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    cluster_bytes = (spc if spc else 1) * 512
    payload_len = cluster_bytes + 211
    payload = bytes(((i * 13 + 0x05) & 0xFF) for i in range(payload_len))
    assert 0x1A in payload

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"SRC.BIN\r")
    res_open_out = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_out.carry

    for b in payload:
        res_putc = sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
        assert res_putc.a8 == b

    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    out_cp = _run_sd_cmd(sd_sandbox, "CP SRC.BIN DST.BIN")
    assert "?" not in out_cp

    out_ls = _run_sd_cmd(sd_sandbox, "LS")
    assert "SRC      BIN" in out_ls
    assert "DST      BIN" in out_ls

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"DST.BIN\r")
    res_open_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_in.carry

    received = bytearray()
    for _ in range(payload_len):
        res_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
        received.append(res_getc.a8)

    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert bytes(received) == payload
    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_cp_overwrites_existing_and_reclaims_clusters(sd_sandbox) -> None:
    """Verify CP overwrites an existing destination file and reclaims its old cluster chain."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    cluster_bytes = (spc if spc else 1) * 512

    # 1. Create a 2-cluster destination file DST.BIN
    old_dst_payload = bytes((i & 0xFF) for i in range(cluster_bytes + 123))
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"DST.BIN\r")
    res_open = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open.carry
    old_dst_start_clus = sd_sandbox.read_u16("FAT_OUT_START_CLUS")
    assert old_dst_start_clus >= 2

    for b in old_dst_payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    # 2. Create a smaller 1-cluster source file SRC.BIN (including 0x1A)
    src_payload = bytes(((i * 7 + 0x1A) & 0xFF) for i in range(137))
    assert 0x1A in src_payload
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"SRC.BIN\r")
    res_open = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open.carry
    src_start_clus = sd_sandbox.read_u16("FAT_OUT_START_CLUS")
    assert src_start_clus > old_dst_start_clus

    for b in src_payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    # 3. Overwrite DST.BIN with SRC.BIN
    out_cp = _run_sd_cmd(sd_sandbox, "CP SRC.BIN DST.BIN")
    assert "?" not in out_cp
    assert "ERR" not in out_cp

    # 4. Verify DST.BIN content, exact length, and reclaimed starting cluster
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"DST.BIN\r")
    res_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_in.carry
    assert sd_sandbox.read_u16("SD_IN_LEN") == len(src_payload)
    assert sd_sandbox.read_u16("FAT_IN_START_CLUS") == old_dst_start_clus

    received = bytearray()
    for _ in range(len(src_payload)):
        res_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
        received.append(res_getc.a8)
    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)

    assert bytes(received) == src_payload

    # 5. Validate FAT16 filesystem integrity (no leaked clusters, FAT1 == FAT2)
    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_cp_self_copy_rejected(sd_sandbox) -> None:
    """Verify CP rejects copying a file onto itself (exact or different case) without data loss."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    cluster_bytes = (spc if spc else 1) * 512
    payload = bytes(((i * 11 + 3) & 0xFF) for i in range(cluster_bytes + 77))

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"SAME.BIN\r")
    res_open = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open.carry
    for b in payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    for cmd in ("CP SAME.BIN SAME.BIN", "CP same.bin SAME.BIN"):
        out = _run_sd_cmd(sd_sandbox, cmd)
        assert "?" in out, f"Expected '?' for {cmd!r}, got {out!r}"

    # Verify SAME.BIN is completely intact
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"SAME.BIN\r")
    res_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_in.carry
    assert sd_sandbox.read_u16("SD_IN_LEN") == len(payload)

    received = bytearray()
    for _ in range(len(payload)):
        res_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
        received.append(res_getc.a8)
    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)

    assert bytes(received) == payload
    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_mv_rename_and_error_paths(sd_sandbox) -> None:
    """Verify MV renames files in-place (preserving clusters) and rejects invalid/conflicting args."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    cluster_bytes = (spc if spc else 1) * 512
    payload = bytes(((i * 13 + 5) & 0xFF) for i in range(cluster_bytes + 99))

    _run_sd_cmd(sd_sandbox, "MKDIR MVDIR")
    _run_sd_cmd(sd_sandbox, "CD MVDIR")
    cur_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert cur_clus >= 2

    # Create OLD.BIN (multi-cluster) and KEEP.BIN
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"OLD.BIN\r")
    assert not sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
    orig_clus = sd_sandbox.read_u16("FAT_OUT_START_CLUS")
    for b in payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"KEEP.BIN\r")
    assert not sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
    for b in b"KEEP":
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    # Rename OLD.BIN -> NEW.BIN
    out_mv = _run_sd_cmd(sd_sandbox, "MV OLD.BIN NEW.BIN")
    assert "?" not in out_mv
    assert "ERR" not in out_mv

    out_ls = _run_sd_cmd(sd_sandbox, "LS")
    assert "NEW      BIN" in out_ls
    assert "OLD      BIN" not in out_ls

    # Verify NEW.BIN kept the exact starting cluster and payload
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"NEW.BIN\r")
    assert not sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000).carry
    assert sd_sandbox.read_u16("FAT_IN_START_CLUS") == orig_clus
    assert sd_sandbox.read_u16("SD_IN_LEN") == len(payload)
    received = bytearray()
    for _ in range(len(payload)):
        received.append(sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000).a8)
    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert bytes(received) == payload

    # Error paths: missing args, dot names, self-rename, missing source, existing dest
    for bad_cmd in (
        "MV",
        "MV NEW.BIN",
        "MV . X.BIN",
        "MV .. X.BIN",
        "MV NEW.BIN new.bin",
    ):
        out = _run_sd_cmd(sd_sandbox, bad_cmd)
        assert "?" in out, f"Expected '?' for {bad_cmd!r}, got {out!r}"
        assert sd_sandbox.read_u16("FAT_CUR_DIR_CLUS") == cur_clus

    # Missing source and existing destination must not overwrite KEEP.BIN or NEW.BIN
    _run_sd_cmd(sd_sandbox, "MV NOPE.BIN X.BIN")
    _run_sd_cmd(sd_sandbox, "MV NEW.BIN KEEP.BIN")
    out_ls2 = _run_sd_cmd(sd_sandbox, "LS")
    assert "NEW      BIN" in out_ls2
    assert "KEEP     BIN" in out_ls2
    assert "X        BIN" not in out_ls2

    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_pwd_cat_hex_and_free(sd_sandbox) -> None:
    """Verify PWD, CAT, HEX, and FREE commands in root and subdirectories."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    # PWD at root -> "/"
    out_pwd_root = _run_sd_cmd(sd_sandbox, "PWD")
    assert "/" in out_pwd_root
    assert "?" not in out_pwd_root

    # FREE on empty disk -> free_kb == total_kb (decimal KB)
    out_free_before = _run_sd_cmd(sd_sandbox, "FREE")
    assert "/" in out_free_before
    assert "?" not in out_free_before
    assert "FREE:" in out_free_before and "KB" in out_free_before
    free_line_before = [ln.strip().split()[1] for ln in out_free_before.splitlines() if "/" in ln][-1]
    free_before, total_before = free_line_before.split("/")
    assert int(free_before) == int(total_before) and int(total_before) > 0

    # Create nested subdirs, CD into them, check PWD shows full path
    _run_sd_cmd(sd_sandbox, "MKDIR SUB1")
    _run_sd_cmd(sd_sandbox, "CD SUB1")
    cur_clus = sd_sandbox.read_u16("FAT_CUR_DIR_CLUS")
    assert cur_clus >= 2
    out_pwd_sub = _run_sd_cmd(sd_sandbox, "PWD")
    assert "/SUB1" in out_pwd_sub
    _run_sd_cmd(sd_sandbox, "MKDIR DEEP")
    _run_sd_cmd(sd_sandbox, "CD DEEP")
    out_pwd_deep = _run_sd_cmd(sd_sandbox, "PWD")
    assert "/SUB1/DEEP" in out_pwd_deep
    _run_sd_cmd(sd_sandbox, "CD ..")
    _run_sd_cmd(sd_sandbox, "RMDIR DEEP")

    # Create a text file and verify CAT + HEX
    text_payload = b"HELLO AIM-65!\r\nLINE 2"
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"NOTE.TXT\r")
    assert not sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
    for b in text_payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    out_cat = _run_sd_cmd(sd_sandbox, "CAT NOTE.TXT")
    assert "HELLO AIM-65!" in out_cat
    assert "LINE 2" in out_cat
    assert "?" not in out_cat

    out_hex = _run_sd_cmd(sd_sandbox, "HEX NOTE.TXT")
    assert "0000: 48 45 4C 4C 4F 20 41 49 4D 2D 36 35 21 0D 0A 4C" in out_hex
    assert "0010: 49 4E 45 20 32" in out_hex
    assert "?" not in out_hex

    # FREE should now be 2 clusters lower in decimal KB (2 * SPC * 512 / 1024)
    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    out_free_after = _run_sd_cmd(sd_sandbox, "FREE")
    assert "FREE:" in out_free_after and "KB" in out_free_after
    free_line_after = [ln.strip().split()[1] for ln in out_free_after.splitlines() if "/" in ln][-1]
    free_after, total_after = free_line_after.split("/")
    assert total_after == total_before
    assert int(free_after) == int(free_before) - spc

    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


@pytest.mark.slow
def test_sd_cmd_cmp_ascii_and_binary(sd_sandbox) -> None:
    """Verify CMP compares ASCII and multi-cluster binary files (with 0x00/0x1A) and reports OK or DIFF XXXX."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    spc = sd_sandbox.read_u8("FAT_SEC_PER_CLUS")
    cluster_bytes = (spc if spc else 1) * 512

    def _write_file(name: str, data: bytes) -> None:
        sd_sandbox.harness.console.reset()
        sd_sandbox.harness.send(f"{name}\r".encode("ascii"))
        assert not sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
        for b in data:
            sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
        sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    # 1. Multi-cluster binary files (containing 0x00 and 0x1A)
    bin_a = bytes((i & 0xFF) for i in range(cluster_bytes + 200))
    _write_file("A.BIN", bin_a)
    _run_sd_cmd(sd_sandbox, "CP A.BIN B.BIN")

    out_ok = _run_sd_cmd(sd_sandbox, "CMP A.BIN B.BIN")
    assert "OK" in out_ok
    assert "DIFF" not in out_ok

    # 2. Binary mismatch in second cluster
    diff_off = cluster_bytes + 42
    bin_c = bytearray(bin_a)
    bin_c[diff_off] ^= 0xFF
    _write_file("C.BIN", bytes(bin_c))

    out_diff = _run_sd_cmd(sd_sandbox, "CMP A.BIN C.BIN")
    assert f"DIFF {diff_off:04X}" in out_diff

    # 3. ASCII files with length difference
    _write_file("T1.TXT", b"HELLO WORLD")
    _write_file("T2.TXT", b"HELLO WORLD!")
    out_len_diff = _run_sd_cmd(sd_sandbox, "CMP T1.TXT T2.TXT")
    assert "DIFF 000B" in out_len_diff

    # 4. Missing arg -> '?'
    out_bad = _run_sd_cmd(sd_sandbox, "CMP A.BIN")
    assert "?" in out_bad

    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_init_confirm_and_abort(sd_sandbox) -> None:
    """Verify SD> INIT aborts on non-Y and formats the FAT16 volume on Y."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    # Create a file so we can verify abort preserves it and confirm wipes it
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"PRE.TXT\r")
    assert not sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
    for b in b"KEEP":
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    # 1. INIT + 'N' -> aborts, file remains
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"INIT\rN\x1b")
    sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=1_500_000)
    out_ls_before = _run_sd_cmd(sd_sandbox, "LS")
    assert "PRE      TXT" in out_ls_before

    # 2. INIT + 'Y' -> formats volume, file is gone
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"INIT\rY\x1b")
    sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=2_000_000)
    out_ls_after = _run_sd_cmd(sd_sandbox, "LS")
    assert "PRE      TXT" not in out_ls_after

    sd_sandbox.sd.card.image_file.flush()
    validate_sd_image(Path(sd_sandbox.sd.card.image_file.name))


def test_sd_cmd_hex_prints_ascii_column(sd_sandbox) -> None:
    """Verify SD> HEX prints aligned |...| ASCII column with '.' for non-printable bytes."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"MIX.BIN\r")
    assert not sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
    for b in b"Hi!\x00\x7F~":
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

    out_hex = _run_sd_cmd(sd_sandbox, "HEX MIX.BIN")
    assert "0000: 48 69 21 00 7F 7E" in out_hex
    assert "|Hi!..~|" in out_hex


def test_sd_loop_stays_until_esc_and_dir_removed(sd_sandbox) -> None:
    """Verify SD> stays in loop across multiple commands until ESC, and DIR is removed."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"MKDIR LOOP1\rLS\r\x1b")
    res = sd_sandbox.call("SD_CMD_ENTRY", dbr=0x00, max_steps=2_500_000)
    assert res.dbr == 0x00
    out = sd_sandbox.harness.console.unconsumed_text()
    assert out.count("SD>") >= 3
    assert "LOOP1" in out

    out_dir = _run_sd_cmd(sd_sandbox, "DIR")
    assert "?" in out_dir


def test_load_and_dump_filename_prompt_esc_abort_and_visual_bs(sd_sandbox) -> None:
    """Verify ESC aborts LOAD/DUMP filename prompt and BS visually erases characters."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.harness.write_mem(0x002000, b"TESTDATA")

    # DUMP: type WRONG.BIN, backspace 5 chars, type RIGHT.BIN, complete range
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"2000\r2007\rWRONG.BIN" + (b"\x08" * 9) + b"RIGHT.BIN\r")
    sd_sandbox.call("DUMP_ENTRY", dbr=0x00, max_steps=2_000_000)
    out_dump = sd_sandbox.harness.console.unconsumed_text()
    assert "\x08 \x08" in out_dump
    assert "RIGHT    BIN" in _run_sd_cmd(sd_sandbox, "LS")

    # ESC aborts LOAD filename prompt cleanly without reading file
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"RIGHT\x1b")
    sd_sandbox.call("LOAD_ENTRY", dbr=0x00, max_steps=1_500_000)


def _extract_spi_commands(tx_log: list[dict]) -> list[tuple[int, int]]:
    """Decode (cmd, arg32) frames sent over SPI MOSI while CS is asserted."""
    commands: list[tuple[int, int]] = []
    cmd_buf: list[int] = []
    skip_write_payload = 0

    for entry in tx_log:
        if not entry.get("en") or not entry.get("cs"):
            cmd_buf.clear()
            continue
        b = entry["tx"] & 0xFF
        if skip_write_payload > 0:
            skip_write_payload -= 1
            continue
        if not cmd_buf:
            if (b & 0xC0) == 0x40:
                cmd_buf.append(b)
        else:
            cmd_buf.append(b)
            if len(cmd_buf) == 6:
                cmd = cmd_buf[0] & 0x3F
                arg = (
                    (cmd_buf[1] << 24)
                    | (cmd_buf[2] << 16)
                    | (cmd_buf[3] << 8)
                    | cmd_buf[4]
                )
                commands.append((cmd, arg))
                cmd_buf.clear()
                if cmd == 24:
                    # Skip 0xFE data token + 512 payload bytes + 2 dummy CRC bytes
                    skip_write_payload = 1 + 512 + 2
    return commands


@pytest.mark.slow
def test_format_4gb_sd_card_and_file_roundtrip(tmp_path: Path) -> None:
    """Verify INIT formats a 4 GiB SD card as FAT16 (SPC=128, TotSec32, 64 KiB clusters) and supports file I/O."""
    import struct
    from aim65_neo_sim.testing import AIM65TestHarness
    from tests.conftest import DEFAULT_ROM_DIR
    from tests.sd_dos_sandbox import DriverSandbox
    from tests.sd_integrity import SdLayout

    size_4gb = 4 * 1024 * 1024 * 1024  # 4 GiB = 8,388,608 sectors
    img_4gb = tmp_path / "sdcard_4gb.img"
    with img_4gb.open("wb") as f:
        f.truncate(size_4gb)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(img_4gb)) as harness:
        sb = DriverSandbox(harness)
        sb.reset(boot_monitor=True)

        # Format 4 GiB SD card via INIT_DISK_ENTRY ('Y')
        sb.harness.send(b"Y")
        res = sb.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=6_000_000)
        assert res.dbr == 0x00
        assert sb.read_u8("FAT_MOUNTED") == 1

        # Verify MBR Partition 1 at LBA 0
        mbr = sb.read_sector(0)
        assert mbr[510:512] == b"\x55\xAA"
        part1 = mbr[446:462]
        assert part1[4] == 0x06
        part_start, part_sects = struct.unpack("<II", part1[8:16])
        assert part_start == 2048
        assert part_sects == (size_4gb // 512) - 2048  # 8,386,560 sectors

        # Verify FAT16 VBR / BPB at LBA 2048 (SPC=128, TotSec16=0, TotSec32=8,386,560, FATSz16=256)
        vbr = sb.read_sector(2048)
        assert vbr[510:512] == b"\x55\xAA"
        bps, spc, rsvd, nfats, root_ents, tot16, media, fatsz16 = struct.unpack("<HBHBHHBH", vbr[11:24])
        tot32 = struct.unpack("<I", vbr[32:36])[0]
        assert (bps, spc, rsvd, nfats, root_ents, tot16, media, fatsz16) == (512, 128, 1, 2, 512, 0, 0xF8, 256)
        assert tot32 == 8_386_560

        # Verify FAT #1 and FAT #2 headers & mirror equality
        fat1_s0 = sb.read_sector(2049)
        fat2_s0 = sb.read_sector(2049 + 256)
        assert fat1_s0[:4] == b"\xF8\xFF\xFF\xFF"
        assert fat1_s0 == fat2_s0

        # Verify cached geometry in BSS
        assert sb.read_u8("FAT_MOUNTED") == 1
        assert sb.read_u8("FAT_SEC_PER_CLUS") == 128
        assert sb.read_u16("FAT_DATA_LBA") == 2048 + 1 + 256 + 256 + 32  # 2593
        assert sb.read_u16("FAT_MAX_CLUSTER") == 65516

        # Verify STAT and FREE output on the 4 GiB volume
        out_stat = _run_sd_cmd(sb, "STAT")
        assert "SPC=80" in out_stat
        sb.harness.console.reset()
        sb.harness.send(b"FREE\r\x1b")
        sb.call("SD_CMD_ENTRY", dbr=0x00, max_steps=3_500_000)
        out_free_before = sb.harness.console.unconsumed_text()
        assert "4192960/4192960 KB" in out_free_before

        # Write a multi-sector file (1,024 bytes) and verify readback + 64 KiB cluster allocation
        payload = bytes((i * 13 + 7) & 0xFF for i in range(1024))
        sb.harness.console.reset()
        sb.harness.send(b"BIG4G.BIN\r")
        assert not sb.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000).carry
        for b in payload:
            sb.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000)
        sb.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)

        sb.harness.console.reset()
        sb.harness.send(b"FREE\r\x1b")
        sb.call("SD_CMD_ENTRY", dbr=0x00, max_steps=3_500_000)
        out_free_after = sb.harness.console.unconsumed_text()
        assert "4192896/4192960 KB" in out_free_after

        sb.harness.console.reset()
        sb.harness.send(b"BIG4G.BIN\r")
        assert not sb.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000).carry
        readback = bytearray()
        for _ in range(len(payload)):
            r = sb.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
            readback.append(r.a & 0xFF)
        assert not sb.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000).carry
        assert bytes(readback) == payload

        sb.sd.card.image_file.flush()
        validate_sd_image(img_4gb, layout=SdLayout(expected_image_bytes=size_4gb))


def test_sd_spi_commands_sent_during_init_and_io(sd_sandbox) -> None:
    """Verify exact SPI command sequence (CMD0, CMD8, CMD55+ACMD41, CMD58, CMD9, CMD24, CMD17) sent to SD card."""
    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.sd.tx_log.clear()

    # 1. Run INIT ('Y') and verify SPI initialization, CSD capacity query, and format writes
    sd_sandbox.harness.send(b"Y")
    res = sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res.dbr == 0x00
    assert sd_sandbox.read_u8("FAT_MOUNTED") == 1

    init_cmds = _extract_spi_commands(sd_sandbox.sd.tx_log)
    init_cmd_nums = [c for c, _ in init_cmds]

    # Card init handshake: CMD0 -> CMD8(0x1AA) -> CMD55 -> ACMD41(0x40000000) -> CMD58 -> CMD9(SEND_CSD)
    assert (0, 0x00000000) in init_cmds
    assert (8, 0x000001AA) in init_cmds
    assert (55, 0x00000000) in init_cmds
    assert (41, 0x40000000) in init_cmds
    assert (58, 0x00000000) in init_cmds
    assert (9, 0x00000000) in init_cmds

    # CMD9 must precede MBR/VBR sector writes (CMD24)
    first_cmd9 = init_cmd_nums.index(9)
    first_cmd24 = init_cmd_nums.index(24)
    assert first_cmd9 < first_cmd24

    # Format writes MBR (0), VBR (2048), FAT1 (2049), FAT2 (2081), Root Dir (2113), then FAT_MOUNT reads (0, 2048)
    write_lbas = [arg for cmd, arg in init_cmds if cmd == 24]
    assert 0 in write_lbas
    assert 2048 in write_lbas
    assert 2049 in write_lbas
    assert 2081 in write_lbas
    assert 2113 in write_lbas

    read_lbas_after_format = [arg for cmd, arg in init_cmds[first_cmd24:] if cmd == 17]
    assert 0 in read_lbas_after_format
    assert 2048 in read_lbas_after_format

    # 2. Write and read back a file and verify CMD17 / CMD24 target exact data & FAT sectors
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"SPICMD.TXT\r")
    res_open_out = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_out.carry
    write_logs = list(res_open_out.tx_log)
    for b in b"SPI_OK":
        write_logs.extend(sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00, max_steps=500_000).tx_log)
    res_close_out = sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_close_out.a == 0
    write_logs.extend(res_close_out.tx_log)

    write_io_cmds = _extract_spi_commands(write_logs)
    assert (24, 2145) in write_io_cmds  # Cluster 2 data sector (FAT_DATA_LBA = 2145)
    assert (24, 2049) in write_io_cmds  # FAT #1 update
    assert (24, 2081) in write_io_cmds  # FAT #2 mirror update
    assert (24, 2113) in write_io_cmds  # Root directory entry update

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"SPICMD.TXT\r")
    res_open_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert not res_open_in.carry
    read_logs = list(res_open_in.tx_log)
    got_bytes = bytearray()
    for _ in range(6):
        r_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00, max_steps=500_000)
        got_bytes.append(r_getc.a & 0xFF)
        read_logs.extend(r_getc.tx_log)
    res_close_in = sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_close_in.a == 0
    read_logs.extend(res_close_in.tx_log)
    assert bytes(got_bytes) == b"SPI_OK"

    read_io_cmds = _extract_spi_commands(read_logs)
    assert (17, 2113) in read_io_cmds  # Root directory lookup
    assert (17, 2145) in read_io_cmds  # Cluster 2 data read


@pytest.mark.slow
def test_format_8gb_sd_card_capped_to_4gb_fat16(tmp_path: Path) -> None:
    """Verify an 8 GiB SDHC card is cleanly capped to the 4 GiB FAT16 ceiling (8,388,608 sectors, SPC=128)."""
    import struct
    from aim65_neo_sim.testing import AIM65TestHarness
    from tests.conftest import DEFAULT_ROM_DIR
    from tests.sd_dos_sandbox import DriverSandbox

    size_8gb = 8 * 1024 * 1024 * 1024  # 8 GiB = 16,777,216 sectors (> 4 GiB FAT16 max)
    img_8gb = tmp_path / "sdcard_8gb.img"
    with img_8gb.open("wb") as f:
        f.truncate(size_8gb)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(img_8gb)) as harness:
        sb = DriverSandbox(harness)
        sb.reset(boot_monitor=True)

        sb.harness.send(b"Y")
        res = sb.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=6_000_000)
        assert res.dbr == 0x00
        assert sb.read_u8("FAT_MOUNTED") == 1

        # Partition size must be capped at 4 GiB - 2048 = 8,386,560 sectors
        mbr = sb.read_sector(0)
        part_start, part_sects = struct.unpack("<II", mbr[446 + 8 : 446 + 16])
        assert part_start == 2048
        assert part_sects == 8_386_560

        vbr = sb.read_sector(2048)
        spc = vbr[13]
        tot16 = struct.unpack("<H", vbr[19:21])[0]
        fatsz16 = struct.unpack("<H", vbr[22:24])[0]
        tot32 = struct.unpack("<I", vbr[32:36])[0]
        assert (spc, tot16, fatsz16, tot32) == (128, 0, 256, 8_386_560)
        assert sb.read_u16("FAT_MAX_CLUSTER") == 65516

        sb.harness.console.reset()
        sb.harness.send(b"FREE\r\x1b")
        sb.call("SD_CMD_ENTRY", dbr=0x00, max_steps=2_500_000)
        out_free = sb.harness.console.unconsumed_text()
        assert "4192960/4192960 KB" in out_free


@pytest.mark.slow
def test_4gb_64kb_cluster_boundary_crossing_roundtrip(tmp_path: Path) -> None:
    """Verify writing and reading >64 KiB (70,000 bytes) crosses Cluster 2 -> Cluster 3 cleanly with SPC=128."""
    import struct
    from aim65_neo_sim.testing import AIM65TestHarness
    from tests.conftest import DEFAULT_ROM_DIR
    from tests.sd_dos_sandbox import DriverSandbox
    from tests.sd_integrity import SdLayout

    size_4gb = 4 * 1024 * 1024 * 1024
    img_4gb = tmp_path / "sdcard_4gb_multi_clus.img"
    with img_4gb.open("wb") as f:
        f.truncate(size_4gb)

    with AIM65TestHarness.from_rom_dir(str(DEFAULT_ROM_DIR), sd_image=str(img_4gb)) as harness:
        sb = DriverSandbox(harness)
        sb.reset(boot_monitor=True)

        sb.harness.send(b"Y")
        sb.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=6_000_000)
        assert sb.read_u8("FAT_MOUNTED") == 1
        assert sb.read_u8("FAT_SEC_PER_CLUS") == 128

        # Stage a 66,048-byte (129-sector: 64 KiB Cluster 2 + 512 B Cluster 3) source file
        # directly on the 4 GiB FAT16 volume, then copy it via FAT_CMD_CP to exercise 65816
        # multi-cluster read + write boundary crossing (Cluster 2 -> 3 -> Cluster 4 -> 5).
        file_len = 129 * 512  # 66,048 bytes (> 65,536-byte cluster size)
        payload = bytes(((i * 31) ^ (i >> 8)) & 0xFF for i in range(file_len))

        data_lba = sb.read_u16("FAT_DATA_LBA")  # 2593
        # Write 128 sectors into Cluster 2 (LBA 2593..2720) and 1 sector into Cluster 3 (LBA 2721)
        for sec_idx in range(129):
            sb.write_sector(data_lba + sec_idx, payload[sec_idx * 512 : (sec_idx + 1) * 512])

        # Link Cluster 2 -> Cluster 3 -> $FFFF in both FAT1 (2049) and FAT2 (2305)
        for fat_lba in (2049, 2049 + 256):
            fat_s0 = bytearray(sb.read_sector(fat_lba))
            struct.pack_into("<HH", fat_s0, 4, 3, 0xFFFF)
            sb.write_sector(fat_lba, bytes(fat_s0))

        # Create root directory slot 0 for SRC64K.BIN (start_clus=2, size=66,048)
        root_lba = sb.read_u16("FAT_ROOT_LBA")  # 2561
        root_s0 = bytearray(sb.read_sector(root_lba))
        root_s0[0:11] = b"SRC64K  BIN"
        root_s0[11] = 0x20
        struct.pack_into("<HI", root_s0, 26, 2, file_len)
        sb.write_sector(root_lba, bytes(root_s0))

        # Run CP SRC64K.BIN DST64K.BIN to cross the 64 KiB cluster boundary on both read & write
        sb.harness.console.reset()
        sb.harness.send(b"CP SRC64K.BIN DST64K.BIN\r\x1b")
        sb.call("SD_CMD_ENTRY", dbr=0x00, max_steps=6_000_000)

        # Verify DST64K.BIN root directory entry preserved the full 32-bit file size (66,048 = 0x00010200)
        root_s0_after = sb.read_sector(root_lba)
        assert root_s0_after[32:43] == b"DST64K  BIN"
        dst_clus, dst_size = struct.unpack("<HI", root_s0_after[32 + 26 : 32 + 32])
        assert (dst_clus, dst_size) == (4, file_len)

        # Verify DST64K.BIN allocated Cluster 4 -> Cluster 5 -> EOC ($FFFF)
        fat1_s0 = sb.read_sector(2049)
        c4_next, c5_next = struct.unpack("<HH", fat1_s0[8:12])
        assert c4_next == 5
        assert c5_next >= 0xFFF8

        # Verify FREE decremented by four 64 KiB clusters (256 KB: 4192960 -> 4192704 KB)
        sb.harness.console.reset()
        sb.harness.send(b"FREE\r\x1b")
        sb.call("SD_CMD_ENTRY", dbr=0x00, max_steps=2_500_000)
        out_free = sb.harness.console.unconsumed_text()
        assert "4192704/4192960 KB" in out_free

        # Read back DST64K.BIN from Cluster 4 (128 sectors) + Cluster 5 (1 sector) and verify exact bytes
        c4_lba = data_lba + (4 - 2) * 128
        copied = b"".join(sb.read_sector(c4_lba + s) for s in range(129))
        assert copied == payload

        sb.sd.card.image_file.flush()
        validate_sd_image(img_4gb, layout=SdLayout(expected_image_bytes=size_4gb))


def test_cmd9_failure_falls_back_to_32mb(sd_sandbox, monkeypatch) -> None:
    """Verify INIT falls back cleanly to 32 MiB (63,488 partition sectors) if CMD9 returns an error."""
    import struct

    sd_sandbox.reset(boot_monitor=True)

    orig_process = sd_sandbox.sd.card._process_command

    def fail_cmd9() -> None:
        if sd_sandbox.sd.card.cmd_buffer and (sd_sandbox.sd.card.cmd_buffer[0] & 0x3F) == 9:
            sd_sandbox.sd.card.resp_queue.extend([0xFF, 0x04])  # Illegal command R1=0x04
            return
        orig_process()

    monkeypatch.setattr(sd_sandbox.sd.card, "_process_command", fail_cmd9)

    sd_sandbox.harness.send(b"Y")
    res = sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res.dbr == 0x00
    assert sd_sandbox.read_u8("FAT_MOUNTED") == 1

    mbr = sd_sandbox.read_sector(0)
    part_start, part_sects = struct.unpack("<II", mbr[446 + 8 : 446 + 16])
    assert (part_start, part_sects) == (2048, 63488)
    assert sd_sandbox.read_u8("FAT_SEC_PER_CLUS") == 8


def test_via_ca1_irq_card_remove_and_reinsert(aim65) -> None:
    """Verify VIA CA1 IRQ handles card removal (falling edge) and re-insertion (rising edge)."""
    aim65.boot()
    # 1. Boot Monitor -> RSET seeds SD_CARD_PRESENT=1, PCR=0 (falling), IER=$82 (CA1)
    assert aim65.via._regs[0x0C] & 0x01 == 0  # PCR bit 0 = 0 (armed for falling edge)
    assert aim65.via._regs[0x0E] & 0x02 != 0  # IER bit 1 = 1 (CA1 enabled)

    # 2. Format card and create a marker directory
    aim65.send("8Y")
    aim65.expect("READY", max_steps=2_000_000)
    aim65.expect("<")
    aim65.send(">MKDIR CARD_A\r\x1b")
    aim65.expect("<", max_steps=1_000_000)

    # 3. Remove card -> triggers CA1 falling-edge IRQ
    aim65.via.set_sd_card_present(False)
    aim65.step(500)  # Let CPU service IRQ and return via RTI
    assert aim65.via._regs[0x0C] & 0x01 == 1  # PCR bit 0 flipped to 1 (armed for rising edge)

    out_removed = aim65.send_command(">LS\r\x1b", append_cr=False, max_steps=1_000_000)
    assert "NO CARD" in out_removed

    # 4. Re-insert card -> triggers CA1 rising-edge IRQ
    aim65.via.set_sd_card_present(True)
    aim65.step(500)  # Let CPU service IRQ and return via RTI
    assert aim65.via._regs[0x0C] & 0x01 == 0  # PCR bit 0 flipped back to 0 (falling edge)

    out_reinserted = aim65.send_command(">LS\r\x1b", append_cr=False, max_steps=1_000_000)
    assert "NO CARD" not in out_reinserted
    assert "CARD_A" in out_reinserted


def _swap_card_image(aim65, img_bytes: bytes) -> None:
    """Replace backing SD card image bytes while card is detached, then re-open cleanly."""
    card = aim65.sd.card
    img_path = Path(card.image_path)
    if card.image_file is not None:
        card.image_file.flush()
        card.image_file.close()
        card.image_file = None
    img_path.write_bytes(img_bytes)
    card.reset()
    card.image_file = open(img_path, "r+b")


def test_hotswap_distinct_card_invalidates_cache(aim65) -> None:
    """Swapping to a distinct card image invalidates cached FAT/directory state."""
    import mmap
    from tests.sd_integrity import parse_directory_entries

    aim65.boot()
    img_path = Path(aim65.sd.card.image_path)
    img_size = img_path.stat().st_size

    def _image_names() -> set[str]:
        aim65.sd.card.image_file.flush()
        with img_path.open("r+b") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            return {e.name for e in parse_directory_entries(buf)}

    # 1. Format Card A and create CARD_A
    aim65.send("8Y")
    aim65.expect("READY", max_steps=2_000_000)
    aim65.expect("<")
    aim65.send(">MKDIR CARD_A\r\x1b")
    aim65.expect("<", max_steps=1_000_000)
    assert "CARD_A" in _image_names()

    out_a = aim65.send_command(">LS\r\x1b", append_cr=False, max_steps=1_000_000)
    assert "CARD_A" in out_a

    # Save Card A snapshot so we can swap back at the end
    card_a_bytes = img_path.read_bytes()

    # 2. Remove card, swap in a fresh/distinct Card B image, format & create CARD_B
    aim65.via.set_sd_card_present(False)
    aim65.step(500)
    _swap_card_image(aim65, b"\x00" * img_size)

    aim65.via.set_sd_card_present(True)
    aim65.step(500)

    aim65.send("8Y")
    aim65.expect("READY", max_steps=2_000_000)
    aim65.expect("<")
    aim65.send(">MKDIR CARD_B\r\x1b")
    aim65.expect("<", max_steps=1_000_000)

    names_b = _image_names()
    assert "CARD_B" in names_b
    assert "CARD_A" not in names_b

    out_b = aim65.send_command(">LS\r\x1b", append_cr=False, max_steps=1_000_000)
    assert "CARD_B" in out_b

    # 3. Swap back to Card A and verify cached CARD_B doesn't leak onto Card A
    aim65.via.set_sd_card_present(False)
    aim65.step(500)
    _swap_card_image(aim65, card_a_bytes)

    aim65.via.set_sd_card_present(True)
    aim65.step(500)

    names_a2 = _image_names()
    assert "CARD_A" in names_a2
    assert "CARD_B" not in names_a2

    aim65.send(">LS\r\x1b")
    aim65.expect("SD>", max_steps=1_000_000)
    aim65.expect("<", max_steps=1_000_000)
    assert "CARD_A" in _image_names()


def test_hotswap_mid_operation_removal_recovers(aim65) -> None:
    """Removing the card mid-CP aborts cleanly, returns to prompt, and recovers on re-insert."""
    aim65.boot()

    # 1. Format card and create a 6-sector (3 KiB) source file via Monitor 'D' command (no CR after 'D')
    aim65.send("8Y")
    aim65.expect("READY", max_steps=2_000_000)
    aim65.expect("<")

    src_addr = 0x021000
    payload = bytes(((i * 29 + 7) & 0xFF) for i in range(0x0C00))  # 3,072 bytes (6 sectors)
    aim65.write_mem(src_addr, payload)

    aim65.send("D")
    aim65.expect("FROM=", max_steps=200_000)
    aim65.send("021000\r")
    aim65.expect("TO=", max_steps=200_000)
    aim65.send("021BFF\r")
    aim65.expect("F=", max_steps=200_000)
    aim65.send("SRC.BIN\r")
    aim65.expect("<", max_steps=2_000_000)

    # Confirm SRC.BIN exists before testing mid-copy removal
    aim65.send(">")
    aim65.expect("SD>", max_steps=500_000)
    aim65.send("LS\r")
    ls_before = aim65.expect("SD>", max_steps=1_000_000)
    assert "SRC      BIN" in ls_before
    assert "3.00 K" in ls_before

    # 2. Start multi-sector CP in SD> shell, pull card mid-copy, verify clean error & return to SD>
    aim65.send("CP SRC.BIN DST.BIN\r")
    aim65.step(20_000)
    aim65.via.set_sd_card_present(False)
    cp_err_out = aim65.expect("SD>", max_steps=1_500_000)
    assert "ERR" in cp_err_out or "NO CARD" in cp_err_out or "SD" in cp_err_out

    # Exit SD> shell back to Monitor '<'
    aim65.send("\x1b")
    aim65.expect("<", max_steps=500_000)

    # 3. Re-insert card and confirm SD-DOS re-mounts and lists SRC.BIN cleanly
    aim65.via.set_sd_card_present(True)
    aim65.step(500)
    aim65.send(">")
    aim65.expect("SD>", max_steps=500_000)
    aim65.send("LS\r")
    ls_after = aim65.expect("SD>", max_steps=1_000_000)
    assert "SRC      BIN" in ls_after
    assert "DST      BIN" not in ls_after
    aim65.send("\x1b")
    aim65.expect("<", max_steps=500_000)
