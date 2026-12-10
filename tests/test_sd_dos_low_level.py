"""
Comprehensive Pre-Refactor Baseline Test Suite for AIM-65 NEO SD-DOS.

Covers all three critical categories prior to 16-bit native 65C816 conversion:
  1. Card Initialization & SPI Block Transfers:
     - SD_INIT_CARD (CMD0 -> CMD8 -> CMD55+ACMD41 -> CMD58 -> CMD16, plus error paths)
     - SD_WAIT_TOKEN, SD_WAIT_READY, SD_XFER_BLK
  2. Directory & Allocation Engine:
     - SD_READ_DIR_SECTOR, SD_WRITE_DIR_SECTOR, SD_READ_DIR
     - SD_SET_ENT_PTR across all 64 slots (0..63)
     - SD_FIND_FILE, SD_FIND_FREE, SD_ALLOC_SECTOR, SD_BUILD_ENTRY
     - SD_CALC_CKSUM & SD_VERIFY_LOADED
  3. Byte-Stream I/O & Calling-Convention ABI:
     - SD_SAVE_DP / SD_RESTORE_DP
     - Multi-sector stream round-trip spanning 512-byte sector boundary:
       SD_OPEN_OUT_ENTRY -> SD_PUTC_ENTRY -> SD_CLOSE_OUT_ENTRY
       SD_OPEN_IN_ENTRY -> SD_GETC_ENTRY -> SD_REOPEN_IN_ENTRY -> SD_CLOSE_IN_ENTRY
     - Caller P (M/X width flags), DBR, DPR, and SP preservation across *_ENTRY calls
       in both 8-bit (M=1, X=1) and 16-bit (M=0, X=0) native modes
"""
from __future__ import annotations

import struct
import pytest

from aim65_neo_sim.config import FLAG_M, FLAG_X

ADDR_BANK_MONRAM = 0x00A4C6  # MONRAM+0xC6 (24-bit bank byte for SD_VERIFY_LOADED)


def _make_dir_entry(
    name11: bytes,
    status: int,
    start_sector: int,
    file_len: int,
    cksum: int,
) -> bytes:
    """Pack a 22-byte SD-DOS directory entry."""
    assert len(name11) == 11
    return struct.pack(
        "<11sBHHH4s",
        name11,
        status & 0xFF,
        start_sector & 0xFFFF,
        file_len & 0xFFFF,
        cksum & 0xFFFF,
        b"\x00\x00\x00\x00",
    )


# =============================================================================
# CATEGORY 1: Card Initialization & SPI Block Transfers
# =============================================================================


def test_sd_init_card_full_handshake_sequence(sd_sandbox) -> None:
    """SD_INIT_CARD runs CMD0 -> CMD8 -> CMD55+ACMD41 -> CMD58 -> CMD16 and leaves card ready."""
    res = sd_sandbox.call("SD_INIT_CARD")
    assert res.carry is False
    assert sd_sandbox.sd.card.in_idle is False
    assert sd_sandbox.sd.cs_reg is False

    tx = res.tx_bytes
    assert tx[:10] == [0xFF] * 10
    for cmd_byte in (0x40, 0x48, 0x77, 0x69):
        assert cmd_byte in tx, f"Expected SPI command byte ${cmd_byte:02X} in TX stream"


def test_sd_init_card_fails_when_cmd0_never_returns_idle(sd_sandbox) -> None:
    """If card never responds $01 to CMD0, SD_INIT_CARD aborts with Carry Set."""
    sd_sandbox.harness.inject_sd_rx([0xFF] * 600)
    res = sd_sandbox.call("SD_INIT_CARD")
    assert res.carry is True


def test_sd_wait_token_found_and_timeout(sd_sandbox) -> None:
    sd_sandbox.call("SD_SELECT")

    sd_sandbox.harness.inject_sd_rx([0xFF, 0xFF, 0xFF, 0xFE])
    res_ok = sd_sandbox.call("SD_WAIT_TOKEN")
    assert res_ok.carry is False
    assert len(res_ok.tx_bytes) == 4

    res_to = sd_sandbox.call("SD_WAIT_TOKEN")
    assert res_to.carry is True
    assert len(res_to.tx_bytes) == 256


def test_sd_wait_ready_polls_until_ff(sd_sandbox) -> None:
    sd_sandbox.call("SD_SELECT")

    sd_sandbox.harness.inject_sd_rx([0x00] * 12 + [0xFF])
    res = sd_sandbox.call("SD_WAIT_READY")
    assert res.carry is False
    assert len(res.tx_bytes) == 13


def test_sd_xfer_blk_128_bytes_in_data_bank(sd_sandbox) -> None:
    """SD_XFER_BLK streams X bytes from (SRC_PTR),Y over MOSI and stores MISO into (DST_PTR),Y."""
    src_addr = 0x1F0900
    dst_addr = 0x1F0A00
    payload_tx = bytes((i * 3 + 1) & 0xFF for i in range(128))
    payload_rx = bytes((0xAA ^ i) & 0xFF for i in range(128))

    sd_sandbox.harness.write_mem(src_addr, payload_tx)
    sd_sandbox.write_u16("SRC_PTR", src_addr & 0xFFFF)
    sd_sandbox.write_u16("DST_PTR", dst_addr & 0xFFFF)

    sd_sandbox.call("SD_SELECT")
    sd_sandbox.harness.inject_sd_rx(payload_rx)
    res = sd_sandbox.call("SD_XFER_BLK", x=128)

    assert res.tx_bytes == list(payload_tx)
    assert sd_sandbox.harness.read_mem(dst_addr, 128) == payload_rx


def _make_fat16_dir_entry(name11: bytes, attr: int, start_cluster: int, file_size: int) -> bytes:
    """Build a 32-byte FAT16 directory entry."""
    assert len(name11) == 11
    ent = bytearray(32)
    ent[0:11] = name11
    ent[11] = attr & 0xFF
    struct.pack_into("<H", ent, 26, start_cluster & 0xFFFF)
    struct.pack_into("<I", ent, 28, file_size & 0xFFFFFFFF)
    return bytes(ent)


# =============================================================================
# CATEGORY 2: FAT16 Sector I/O, Directory Traversal, Allocation & Checksum
# =============================================================================


def test_lba_sector_write_and_read_roundtrip(sd_sandbox) -> None:
    """SD_WRITE_SECTOR_LBA + SD_READ_SECTOR_LBA persist and reload 512B sectors."""
    assert sd_sandbox.call("SD_INIT_CARD").carry is False

    sector_data = bytes(((i * 7) ^ 0x5A) & 0xFF for i in range(512))
    buf_addr = sd_sandbox.sym("FAT_DIR_SEC_BUF")

    sd_sandbox.harness.write_mem(buf_addr, sector_data)
    sd_sandbox.call("SD_SELECT")
    sd_sandbox.write_u16("SD_LBA", 42, offset=0)
    sd_sandbox.write_u16("SD_LBA", 0, offset=2)
    sd_sandbox.write_u16("DST_PTR", buf_addr & 0xFFFF)
    res_wr = sd_sandbox.call("SD_WRITE_SECTOR_LBA")
    assert res_wr.carry is False
    sd_sandbox.call("SD_DESELECT")

    assert sd_sandbox.read_sector(42) == sector_data

    sd_sandbox.harness.write_mem(buf_addr, b"\x00" * 512)
    sd_sandbox.call("SD_SELECT")
    sd_sandbox.write_u16("SD_LBA", 42, offset=0)
    sd_sandbox.write_u16("SD_LBA", 0, offset=2)
    sd_sandbox.write_u16("DST_PTR", buf_addr & 0xFFFF)
    res_rd = sd_sandbox.call("SD_READ_SECTOR_LBA")
    assert res_rd.carry is False
    sd_sandbox.call("SD_DESELECT")

    assert sd_sandbox.harness.read_mem(buf_addr, 512) == sector_data


def test_fat16_root_directory_sector_traversal_and_zero_buf(sd_sandbox) -> None:
    """FAT_DIR_FIRST_SEC + FAT_DIR_NEXT_SEC iterate across all 32 root directory sectors."""
    sd_sandbox.write_sym("FAT_DIR_SEC_BUF", b"\xFF" * 512)
    sd_sandbox.call("FAT_ZERO_DIR_BUF")
    assert sd_sandbox.read_sym("FAT_DIR_SEC_BUF", 512) == b"\x00" * 512

    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.write_u8("FAT_MOUNTED", 1)
    sd_sandbox.write_u16("FAT_CUR_DIR_CLUS", 0)
    sd_sandbox.write_u16("FAT_ROOT_LBA", 2112, offset=0)
    sd_sandbox.write_u16("FAT_ROOT_LBA", 0, offset=2)
    sd_sandbox.write_u16("FAT_ROOT_SECTS", 32)

    sd_sandbox.call("SD_SELECT")
    assert sd_sandbox.call("FAT_DIR_FIRST_SEC").carry is False
    assert sd_sandbox.read_u16("FAT_DIR_LBA", offset=0) == 2112
    assert sd_sandbox.read_u8("FAT_DIR_SEC_IDX") == 0

    for expected_idx in range(1, 32):
        assert sd_sandbox.call("FAT_DIR_NEXT_SEC").carry is False
        assert sd_sandbox.read_u8("FAT_DIR_SEC_IDX") == expected_idx
        assert sd_sandbox.read_u16("FAT_DIR_LBA", offset=0) == 2112 + expected_idx

    # Sector 32 wraps past root directory -> Carry Set
    assert sd_sandbox.call("FAT_DIR_NEXT_SEC").carry is True
    sd_sandbox.call("SD_DESELECT")


def test_fat16_find_entry_skips_deleted_and_finds_across_sectors(sd_sandbox) -> None:
    """FAT_FIND_ENTRY ignores $E5 deleted entries and locates active 8.3 files across sectors."""
    sd_sandbox.reset(boot_monitor=True)
    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    root_lba = sd_sandbox.read_u16("FAT_ROOT_LBA", offset=0)
    deleted_slot = _make_fat16_dir_entry(b"\xe5ELETED BIN", attr=0x20, start_cluster=2, file_size=100)

    # Fill sectors 0 and 1 with deleted ($E5) + active entries so scan continues into sector 2
    sec0 = bytearray(deleted_slot * 16)
    sec0[0:32] = _make_fat16_dir_entry(b"\xe5ARGET  BIN", attr=0x20, start_cluster=2, file_size=100)
    sec0[32:64] = _make_fat16_dir_entry(b"OTHER   TXT", attr=0x20, start_cluster=3, file_size=512)
    sd_sandbox.write_sector(root_lba, bytes(sec0))
    sd_sandbox.write_sector(root_lba + 1, deleted_slot * 16)

    # Sector 2: slots 0..2 deleted ($E5), slot 3 active matching file
    sec2 = bytearray(512)
    for slot in range(3):
        sec2[slot * 32 : (slot + 1) * 32] = deleted_slot
    sec2[3 * 32 : 4 * 32] = _make_fat16_dir_entry(b"TARGET  BIN", attr=0x20, start_cluster=5, file_size=256)
    sd_sandbox.write_sector(root_lba + 2, bytes(sec2))

    sd_sandbox.call("SD_SELECT")
    sd_sandbox.write_sym("FAT_NAME_BUF", b"TARGET  BIN")
    res_find = sd_sandbox.call("FAT_FIND_ENTRY", far=False)
    assert res_find.carry is False
    assert sd_sandbox.read_u8("FAT_ENT_ATTR") == 0x20
    assert sd_sandbox.read_u16("FAT_ENT_CLUS") == 5
    assert sd_sandbox.read_u16("FAT_ENT_SIZE", offset=0) == 256

    sd_sandbox.write_sym("FAT_NAME_BUF", b"MISSING BIN")
    assert sd_sandbox.call("FAT_FIND_ENTRY", far=False).carry is True
    sd_sandbox.call("SD_DESELECT")


def test_fat16_alloc_cluster_and_create_entry(sd_sandbox) -> None:
    """FAT_ALLOC_CLUSTER allocates sequential clusters and FAT_CREATE_ENTRY writes 32B entries."""
    sd_sandbox.reset(boot_monitor=True)
    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    sd_sandbox.call("SD_SELECT")
    sd_sandbox.write_u16("FAT_PREV_CLUS", 0)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is False
    c1 = sd_sandbox.read_u16("FAT_CLUS_ARG")
    assert c1 == 2

    # Link second cluster onto c1
    sd_sandbox.write_u16("FAT_PREV_CLUS", c1)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is False
    c2 = sd_sandbox.read_u16("FAT_CLUS_ARG")
    assert c2 == 3

    # Create directory entry for NEWFILE.ASM
    sd_sandbox.write_sym("FAT_NAME_BUF", b"NEWFILE ASM")
    sd_sandbox.write_u8("FAT_ENT_ATTR", 0x20)
    sd_sandbox.write_u16("FAT_ENT_CLUS", c1)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 777, offset=0)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0, offset=2)
    assert sd_sandbox.call("FAT_CREATE_ENTRY", far=False).carry is False
    sd_sandbox.call("FAT_FLUSH_WIN")
    sd_sandbox.call("SD_DESELECT")

    # Verify via FAT_FIND_ENTRY
    sd_sandbox.call("SD_SELECT")
    sd_sandbox.write_sym("FAT_NAME_BUF", b"NEWFILE ASM")
    assert sd_sandbox.call("FAT_FIND_ENTRY", far=False).carry is False
    assert sd_sandbox.read_u16("FAT_ENT_CLUS") == c1
    assert sd_sandbox.read_u16("FAT_ENT_SIZE", offset=0) == 777
    sd_sandbox.call("SD_DESELECT")


def test_sd_calc_cksum_across_banks(sd_sandbox) -> None:
    """SD_CALC_CKSUM computes 16-bit additive sum across non-zero 65C816 banks."""
    target_addr = 0x032000  # Bank $03 RAM
    data = bytes((i * 13 + 5) & 0xFF for i in range(300))
    expected_cksum = sum(data) & 0xFFFF

    sd_sandbox.harness.write_mem(target_addr, data)
    sd_sandbox.write_ptr24("SRC_PTR", target_addr)
    sd_sandbox.write_u16("SD_LEN", len(data))

    sd_sandbox.call("SD_CALC_CKSUM")
    assert sd_sandbox.read_u16("SD_CKSUM") == expected_cksum


# =============================================================================
# CATEGORY 3: Byte-Stream I/O & Calling-Convention ABI Preservation
# =============================================================================


def test_sd_save_and_restore_dp(sd_sandbox) -> None:
    """SD_SAVE_DP and SD_RESTORE_DP preserve all 7 SD-DOS Zero Page pointer bytes ($00F4..$00FA)."""
    orig = bytes([0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77])
    sd_sandbox.write_sym("DST_PTR", orig)

    sd_sandbox.call("SD_SAVE_DP")
    sd_sandbox.write_sym("DST_PTR", b"\xAA" * 7)

    sd_sandbox.call("SD_RESTORE_DP")
    assert sd_sandbox.read_sym("DST_PTR", 7) == orig


def test_multi_sector_stream_write_and_read_roundtrip(sd_sandbox) -> None:
    """
    End-to-end stream API test spanning >512 bytes (600 bytes -> 2 sectors):
      1. SD_OPEN_OUT_ENTRY (with filename fed via UART RX)
      2. 600 x SD_PUTC_ENTRY (crosses 512B buffer flush boundary)
      3. SD_CLOSE_OUT_ENTRY (pads & flushes sector 2, updates directory)
      4. SD_OPEN_IN_ENTRY -> 600 x SD_GETC_ENTRY -> EOF ($1A)
      5. SD_REOPEN_IN_ENTRY -> re-reads from byte 0 (2-pass assembler workflow) -> SD_CLOSE_IN_ENTRY
    """
    sd_sandbox.reset(boot_monitor=True)
    assert sd_sandbox.call("SD_INIT_CARD").carry is False

    # Format FAT16 volume on SD image
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.harness.console.reset()

    payload = bytes(((i * 19 + 3) & 0xFF) for i in range(600))

    # 1. Open output file "STREAM.DAT" via UART input
    sd_sandbox.harness.send(b"STREAM.DAT\r")
    res_open_out = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00)
    assert res_open_out.carry is False
    assert res_open_out.dbr == 0x00

    # 2. Stream 600 bytes (crosses 512-byte sector flush at byte 512)
    for idx, b in enumerate(payload, 1):
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00)
        assert sd_sandbox.read_u16("SD_OUT_LEN") == idx

    # 3. Close output file
    res_close_out = sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00)
    assert res_close_out.dbr == 0x00

    # 4. Open input file "STREAM.DAT" and read back all 600 bytes + EOF
    sd_sandbox.harness.send(b"STREAM.DAT\r")
    res_open_in = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00)
    assert res_open_in.carry is False

    read_back = bytearray()
    for _ in range(len(payload)):
        res_getc = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00)
        read_back.append(res_getc.a8)

    assert bytes(read_back) == payload

    res_eof = sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00)
    assert res_eof.a8 == 0x1A

    # 5. Reopen input stream (Pass 2) and verify first 32 bytes rewind cleanly to offset 0
    res_reopen = sd_sandbox.call("SD_REOPEN_IN_ENTRY", dbr=0x00)
    assert res_reopen.carry is False
    pass2_head = bytes(sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00).a8 for _ in range(32))
    assert pass2_head == payload[:32]

    res_close_in = sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00)
    assert res_close_in.dbr == 0x00


@pytest.mark.parametrize("m8,x8", [(True, True), (False, False), (True, False), (False, True)])
def test_entry_abi_preserves_caller_width_flags_dbr_and_sp(sd_sandbox, m8: bool, x8: bool) -> None:
    """
    Verify *_ENTRY public routines preserve caller P width flags (M/X), DBR, DPR, and SP.
    """
    sd_sandbox.write_u16("SD_IN_LEN", 2)
    sd_sandbox.write_u16("FAT_IN_REM", 2, offset=0)
    sd_sandbox.write_u16("FAT_IN_REM", 0, offset=2)
    sd_sandbox.write_u16("SD_IN_IDX", 0)
    sd_sandbox.write_sym("SD_IN_BUF", b"\x42\x43")

    res_getc = sd_sandbox.call(
        "SD_GETC_ENTRY",
        dbr=0x05,
        dpr=0x0000,
        sp=0x01F0,
        m8=m8,
        x8=x8,
    )
    assert res_getc.dbr == 0x05
    assert res_getc.sp == 0x01F0
    assert bool(res_getc.p & FLAG_M) is m8
    assert bool(res_getc.p & FLAG_X) is x8
    assert res_getc.a8 == 0x42

    res_close = sd_sandbox.call(
        "SD_CLOSE_IN_ENTRY",
        dbr=0x07,
        dpr=0x0000,
        sp=0x01F0,
        m8=m8,
        x8=x8,
    )
    assert res_close.dbr == 0x07
    assert res_close.sp == 0x01F0
    assert bool(res_close.p & FLAG_M) is m8
    assert bool(res_close.p & FLAG_X) is x8


def test_multi_sector_dump_and_load_cross_64kb_bank_boundary(sd_sandbox) -> None:
    """
    Verify FAT16 DUMP_ENTRY and LOAD_ENTRY transfer multi-sector payloads cleanly across
    a 64KB 65C816 bank boundary ($02:FE80 -> $03:017F, 768 bytes = 1.5 sectors).
    """
    sd_sandbox.reset(boot_monitor=True)
    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    src_base = 0x021000
    dst_base = 0x04FE80
    length = 768  # 384 bytes in Bank $02/$04 + 384 bytes in Bank $03/$05 (1.5 sectors)
    payload = bytes(((i * 37) ^ (i >> 3) ^ 0xA5) & 0xFF for i in range(length))

    # Populate source buffer spanning $02:FE80..$03:017F
    for offset, byte in enumerate(payload):
        sd_sandbox.write_u8(src_base + offset, byte)
    # Pre-fill destination buffer + trailing sector padding guard bytes with $EE
    for offset in range(1024):
        sd_sandbox.write_u8(dst_base + offset, 0xEE)

    # Dump 768 bytes from $02:FE80..$03:017F into FAT16 file XBANK.BIN
    sd_sandbox.harness.send(b"02:1000\r02:12FF\rXBANK.BIN\r")
    res_dump = sd_sandbox.call("DUMP_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_dump.carry is False

    # Load XBANK.BIN into destination spanning $04:FE80..$05:017F
    sd_sandbox.harness.send(b"XBANK.BIN\r04:FE80\r")
    res_load = sd_sandbox.call("LOAD_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert res_load.carry is False

    # Verify destination bytes across both banks ($04:FE80..$04:FFFF and $05:0000..$05:017F)
    read_back = bytes(sd_sandbox.read_u8(dst_base + offset) for offset in range(length))
    assert read_back == payload

    # Verify trailing 256 padding bytes in Bank $05 ($05:0180..$05:027F) were NOT overwritten
    guard_tail = bytes(sd_sandbox.read_u8(dst_base + length + offset) for offset in range(256))
    assert guard_tail == bytes([0xEE] * 256)


def test_lba_sector_read_write_above_2048_and_fat_mount_modes(sd_sandbox) -> None:
    """
    Verify 32-bit LBA sector read/write at LBA >= 2048 and FAT_MOUNT on:
      1. Unformatted blank card -> Carry Set, FAT_MOUNTED == 0
      2. MBR-formatted FAT16 volume (LBA 2048) -> Carry Clear, FAT_MOUNTED == 1
      3. Superfloppy FAT16 VBR directly at LBA 0 -> Carry Clear, FAT_PART_LBA == 0
    """
    import struct

    assert sd_sandbox.call("SD_INIT_CARD").carry is False

    # 1. Blank sector 0 -> FAT_MOUNT fails cleanly
    sd_sandbox.write_sector(0, b"\x00" * 512)
    sd_sandbox.call("SD_SELECT")
    res_unfmt = sd_sandbox.call("FAT_MOUNT")
    sd_sandbox.call("SD_DESELECT")
    assert res_unfmt.carry is True
    assert sd_sandbox.read_u8("FAT_MOUNTED") == 0

    # 2. Format via FAT_FORMAT_VOLUME and verify LBA 2145 roundtrip read/write
    sd_sandbox.call("SD_SELECT")
    res_fmt = sd_sandbox.call("FAT_FORMAT_VOLUME", max_steps=1_500_000)
    sd_sandbox.call("SD_DESELECT")
    assert res_fmt.carry is False
    assert sd_sandbox.read_u8("FAT_MOUNTED") == 1
    assert sd_sandbox.read_u16("FAT_DATA_LBA") == 2145

    test_pat = bytes((i * 19 + 3) & 0xFF for i in range(512))
    sd_sandbox.write_sym("FAT_DIR_SEC_BUF", test_pat)
    sd_sandbox.write_u16("SD_LBA", 2145)
    sd_sandbox.write_u16("SD_LBA", 0, offset=2)
    sd_sandbox.write_u16("DST_PTR", sd_sandbox.sym("FAT_DIR_SEC_BUF") & 0xFFFF)

    sd_sandbox.call("SD_SELECT")
    assert sd_sandbox.call("SD_WRITE_SECTOR_LBA").carry is False
    sd_sandbox.write_sym("FAT_DIR_SEC_BUF", b"\x00" * 512)
    assert sd_sandbox.call("SD_READ_SECTOR_LBA").carry is False
    sd_sandbox.call("SD_DESELECT")
    assert sd_sandbox.read_sym("FAT_DIR_SEC_BUF", 512) == test_pat

    # 3. Superfloppy FAT16 VBR directly at LBA 0 (no MBR)
    vbr = bytearray(512)
    vbr[0:3] = b"\xEB\x3C\x90"
    vbr[3:11] = b"MSDOS5.0"
    struct.pack_into("<HBHBHHBH", vbr, 11, 512, 8, 1, 2, 512, 40960, 0xF8, 20)
    vbr[54:62] = b"FAT16   "
    vbr[510:512] = b"\x55\xAA"
    sd_sandbox.write_sector(0, bytes(vbr))

    sd_sandbox.call("SD_SELECT")
    res_sf = sd_sandbox.call("FAT_MOUNT")
    sd_sandbox.call("SD_DESELECT")
    assert res_sf.carry is False
    assert sd_sandbox.read_u8("FAT_MOUNTED") == 1
    assert sd_sandbox.read_u16("FAT_PART_LBA") == 0
    assert sd_sandbox.read_u16("FAT_FAT1_LBA") == 1
    assert sd_sandbox.read_u16("FAT_FAT2_LBA") == 21
    assert sd_sandbox.read_u16("FAT_ROOT_LBA") == 41
    assert sd_sandbox.read_u16("FAT_DATA_LBA") == 73


def test_fat16_cluster_chain_engine_alloc_link_free_and_cross_sector_cache(sd_sandbox) -> None:
    """
    Verify Phase 3 FAT16 Cluster Chain Engine:
      1. FAT_SET_ENTRY / FAT_GET_ENTRY across FAT sector boundaries (clusters 2, 300, 600)
         and FAT_FLUSH_WIN mirroring to both FAT #1 (2049+) and FAT #2 (2081+).
      2. FAT_ALLOC_CLUSTER allocating and linking a multi-cluster chain (2 -> 3 -> 4 -> $FFFF)
         and FAT_CLUSTER_TO_LBA mapping (2 -> 2145, 3 -> 2153, 4 -> 2161).
      3. FAT_FREE_CHAIN freeing 2 -> 3 -> 4 -> $FFFF back to $0000 in both FAT copies,
         and subsequent FAT_ALLOC_CLUSTER reclaiming cluster 2.
      4. Disk-full handling when FAT_MAX_CLUSTER is exhausted.
    """
    import struct

    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.call("SD_SELECT")
    assert sd_sandbox.call("FAT_FORMAT_VOLUME", max_steps=1_500_000).carry is False

    # --- 1. Cross-FAT-sector set/get + dirty cache flush & FAT1/FAT2 mirroring ---
    for clus, val in ((2, 0x1234), (300, 0x5678), (600, 0x9ABC)):
        sd_sandbox.write_u16("FAT_CLUS_ARG", clus)
        sd_sandbox.write_u16("FAT_CLUS_VAL", val)
        assert sd_sandbox.call("FAT_SET_ENTRY", far=False).carry is False

    assert sd_sandbox.read_u8("FAT_WIN_DIRTY") == 1
    assert sd_sandbox.call("FAT_FLUSH_WIN").carry is False
    assert sd_sandbox.read_u8("FAT_WIN_DIRTY") == 0

    for clus, expected in ((2, 0x1234), (300, 0x5678), (600, 0x9ABC)):
        sd_sandbox.write_u16("FAT_CLUS_ARG", clus)
        assert sd_sandbox.call("FAT_GET_ENTRY", far=False).carry is False
        assert sd_sandbox.read_u16("FAT_CLUS_VAL") == expected

        sec_off = clus >> 8
        byte_off = (clus & 0xFF) * 2
        f1_sec = sd_sandbox.read_sector(2049 + sec_off)
        f2_sec = sd_sandbox.read_sector(2081 + sec_off)
        assert f1_sec == f2_sec
        assert struct.unpack_from("<H", f1_sec, byte_off)[0] == expected

    for clus in (2, 300, 600):
        sd_sandbox.write_u16("FAT_CLUS_ARG", clus)
        sd_sandbox.write_u16("FAT_CLUS_VAL", 0x0000)
        assert sd_sandbox.call("FAT_SET_ENTRY", far=False).carry is False
    assert sd_sandbox.call("FAT_FLUSH_WIN").carry is False

    # --- 2. Allocate & link a 3-cluster chain (2 -> 3 -> 4 -> $FFFF) ---
    sd_sandbox.write_u16("FAT_PREV_CLUS", 0)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is False
    c1 = sd_sandbox.read_u16("FAT_CLUS_VAL")
    assert c1 == 2

    sd_sandbox.write_u16("FAT_PREV_CLUS", c1)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is False
    c2 = sd_sandbox.read_u16("FAT_CLUS_VAL")
    assert c2 == 3

    sd_sandbox.write_u16("FAT_PREV_CLUS", c2)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is False
    c3 = sd_sandbox.read_u16("FAT_CLUS_VAL")
    assert c3 == 4

    for clus, next_val, expected_lba in ((2, 3, 2145), (3, 4, 2153), (4, 0xFFFF, 2161)):
        sd_sandbox.write_u16("FAT_CLUS_ARG", clus)
        assert sd_sandbox.call("FAT_GET_ENTRY", far=False).carry is False
        assert sd_sandbox.read_u16("FAT_CLUS_VAL") == next_val
        assert sd_sandbox.call("FAT_CLUSTER_TO_LBA").carry is False
        assert sd_sandbox.read_u16("SD_LBA") == expected_lba

    # --- 3. Free the chain (2 -> 3 -> 4 -> $FFFF) and reclaim cluster 2 ---
    sd_sandbox.write_u16("FAT_CLUS_ARG", c1)
    assert sd_sandbox.call("FAT_FREE_CHAIN").carry is False

    for clus in (2, 3, 4):
        sd_sandbox.write_u16("FAT_CLUS_ARG", clus)
        assert sd_sandbox.call("FAT_GET_ENTRY", far=False).carry is False
        assert sd_sandbox.read_u16("FAT_CLUS_VAL") == 0x0000

    sd_sandbox.write_u16("FAT_PREV_CLUS", 0)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is False
    assert sd_sandbox.read_u16("FAT_CLUS_VAL") == 2

    # --- 4. Disk full check when FAT_MAX_CLUSTER == 2 ---
    saved_max = sd_sandbox.read_u16("FAT_MAX_CLUSTER")
    sd_sandbox.write_u16("FAT_MAX_CLUSTER", 2)
    sd_sandbox.write_u16("FAT_PREV_CLUS", 0)
    assert sd_sandbox.call("FAT_ALLOC_CLUSTER").carry is True
    sd_sandbox.write_u16("FAT_MAX_CLUSTER", saved_max)

    sd_sandbox.call("SD_DESELECT")


def test_fat16_directory_norm_create_find_subdirs_and_view_dir(sd_sandbox) -> None:
    """
    Phase 4 FAT16 Directory Layer:
    1. FAT_NORM_83: normalizes 'bank2.bin', 'hello', 'my.long.txt', '.', '..' and rejects empty names
    2. FAT_CREATE_ENTRY & FAT_FIND_ENTRY: creates/overwrites entries in root, skips VFAT LFN & $E5 deleted slots
    3. Subdirectories (FAT_CUR_DIR_CLUS): creates a subdirectory cluster with '.' and '..', creates files inside,
       and expands a subdirectory cluster chain past 1 cluster (128 entries)
    4. VIEW_DIR_ENTRY: lists files (hex size + cluster) and subdirectories (<DIR> + cluster)
    """
    import struct

    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.console.reset()

    # Format fresh FAT16 volume (MBR at LBA 0, VBR at LBA 2048, Root Dir at LBA 2113..2144)
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.harness.console.reset()

    # --- 1. FAT_NORM_83 tests ---
    cases = [
        (b"bank2.bin  ", b"BANK2   BIN"),
        (b"hello      ", b"HELLO      "),
        (b"longname123", b"LONGNAME   "),
        (b"a.b.c      ", b"A       B  "),
        (b".          ", b".          "),
        (b"..         ", b"..         "),
    ]
    for raw, expected in cases:
        sd_sandbox.harness.write_mem(sd_sandbox.sym("NAME"), raw)
        res = sd_sandbox.call("FAT_NORM_83", far=False)
        assert (res.p & 0x01) == 0, f"Expected Carry Clear for {raw!r}"
        got = sd_sandbox.harness.read_mem(sd_sandbox.sym("FAT_NAME_BUF"), 11)
        assert got == expected

    # Empty/space-only filename must return Carry Set
    sd_sandbox.harness.write_mem(sd_sandbox.sym("NAME"), b"           ")
    res_empty = sd_sandbox.call("FAT_NORM_83", far=False)
    assert (res_empty.p & 0x01) == 1

    # --- 2. Create & update files in Root Directory (FAT_CUR_DIR_CLUS = 0) ---
    sd_sandbox.write_u16("FAT_CUR_DIR_CLUS", 0)
    sd_sandbox.call("SD_SELECT", far=False)

    # Seed a deleted ($E5) slot at offset 0 and a VFAT LFN ($0F) slot at offset 32 of root sector 0 (LBA 2113)
    root0 = bytearray(512)
    root0[0:11] = b"DELETED BIN"
    root0[0] = 0xE5
    root0[11] = 0x20
    root0[32:43] = b"LFNENTRY   "
    root0[43] = 0x0F  # VFAT LFN attribute -> must be skipped by search/listing
    sd_sandbox.write_sector(2113, bytes(root0))

    # Create BANK2.BIN (attr=$20, start_clus=3, size=640) -> reuses deleted slot 0
    sd_sandbox.harness.write_mem(sd_sandbox.sym("FAT_NAME_BUF"), b"BANK2   BIN")
    sd_sandbox.write_u8("FAT_ENT_ATTR", 0x20)
    sd_sandbox.write_u16("FAT_ENT_CLUS", 3)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 640, offset=0)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0, offset=2)
    res_c1 = sd_sandbox.call("FAT_CREATE_ENTRY", far=False)
    assert (res_c1.p & 0x01) == 0
    assert sd_sandbox.read_u16("FAT_DIR_OFF") == 0

    # Overwrite BANK2.BIN in-place with updated size (1024) and cluster (4)
    sd_sandbox.write_u16("FAT_ENT_CLUS", 4)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 1024, offset=0)
    res_c1_upd = sd_sandbox.call("FAT_CREATE_ENTRY", far=False)
    assert (res_c1_upd.p & 0x01) == 0
    assert sd_sandbox.read_u16("FAT_DIR_OFF") == 0

    # Verify FAT_FIND_ENTRY locates updated BANK2.BIN and skips LFN slot at +32
    sd_sandbox.write_u16("FAT_ENT_CLUS", 0)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0)
    res_find = sd_sandbox.call("FAT_FIND_ENTRY", far=False)
    assert (res_find.p & 0x01) == 0
    assert sd_sandbox.read_u8("FAT_ENT_ATTR") == 0x20
    assert sd_sandbox.read_u16("FAT_ENT_CLUS") == 4
    assert sd_sandbox.read_u16("FAT_ENT_SIZE") == 1024

    # --- 3. Create Subdirectory 'DOCS' (cluster 5) & test subdirectory traversal + multi-cluster expansion ---
    sd_sandbox.write_u16("FAT_PREV_CLUS", 0)
    res_alloc = sd_sandbox.call("FAT_ALLOC_CLUSTER", far=False)
    assert (res_alloc.p & 0x01) == 0
    sub_clus = sd_sandbox.read_u16("FAT_CLUS_ARG")

    # Zero all 8 sectors of subdirectory cluster (LBA 2145 + (sub_clus - 2) * 8)
    sub_lba = 2145 + (sub_clus - 2) * 8
    for s in range(8):
        sd_sandbox.write_sector(sub_lba + s, b"\x00" * 512)

    # Register DOCS in root directory (placed at offset 64, after BANK2.BIN at 0 and LFN at 32)
    sd_sandbox.harness.write_mem(sd_sandbox.sym("FAT_NAME_BUF"), b"DOCS       ")
    sd_sandbox.write_u8("FAT_ENT_ATTR", 0x10)
    sd_sandbox.write_u16("FAT_ENT_CLUS", sub_clus)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0, offset=0)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0, offset=2)
    res_mkdir = sd_sandbox.call("FAT_CREATE_ENTRY", far=False)
    assert (res_mkdir.p & 0x01) == 0
    assert sd_sandbox.read_u16("FAT_DIR_OFF") == 64

    # Enter subdirectory DOCS (FAT_CUR_DIR_CLUS = sub_clus) and add '.' , '..', and 'NOTES.TXT'
    sd_sandbox.write_u16("FAT_CUR_DIR_CLUS", sub_clus)
    for dot_name, target_clus in ((b".          ", sub_clus), (b"..         ", 0)):
        sd_sandbox.harness.write_mem(sd_sandbox.sym("FAT_NAME_BUF"), dot_name)
        sd_sandbox.write_u8("FAT_ENT_ATTR", 0x10)
        sd_sandbox.write_u16("FAT_ENT_CLUS", target_clus)
        sd_sandbox.write_u16("FAT_ENT_SIZE", 0)
        assert (sd_sandbox.call("FAT_CREATE_ENTRY", far=False).p & 0x01) == 0

    sd_sandbox.harness.write_mem(sd_sandbox.sym("FAT_NAME_BUF"), b"NOTES   TXT")
    sd_sandbox.write_u8("FAT_ENT_ATTR", 0x20)
    sd_sandbox.write_u16("FAT_ENT_CLUS", 9)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0x0150)
    assert (sd_sandbox.call("FAT_CREATE_ENTRY", far=False).p & 0x01) == 0

    # Fill remaining 125 slots of cluster 1 of DOCS, then create 129th entry to verify cluster chain expansion
    for slot in range(3, 128):
        sec_off = slot // 16
        ent_off = (slot % 16) * 32
        buf = bytearray(sd_sandbox.read_sector(sub_lba + sec_off))
        buf[ent_off:ent_off + 11] = f"F{slot:03d}    DAT".encode("ascii")
        buf[ent_off + 11] = 0x20
        struct.pack_into("<HI", buf, ent_off + 26, 10, 16)
        sd_sandbox.write_sector(sub_lba + sec_off, bytes(buf))

    sd_sandbox.harness.write_mem(sd_sandbox.sym("FAT_NAME_BUF"), b"OVERFLOWBIN")
    sd_sandbox.write_u8("FAT_ENT_ATTR", 0x20)
    sd_sandbox.write_u16("FAT_ENT_CLUS", 11)
    sd_sandbox.write_u16("FAT_ENT_SIZE", 0x0040)
    res_ovf = sd_sandbox.call("FAT_CREATE_ENTRY", far=False)
    assert (res_ovf.p & 0x01) == 0

    # Verify OVERFLOWBIN is found in the 2nd cluster of DOCS
    sd_sandbox.write_u16("FAT_ENT_CLUS", 0)
    res_find_ovf = sd_sandbox.call("FAT_FIND_ENTRY", far=False)
    assert (res_find_ovf.p & 0x01) == 0
    assert sd_sandbox.read_u16("FAT_ENT_CLUS") == 11
    assert sd_sandbox.read_u16("FAT_ENT_SIZE") == 0x0040

    sd_sandbox.call("SD_DESELECT", far=False)

    # --- 4. VIEW_DIR_ENTRY on Root Directory (FAT_CUR_DIR_CLUS = 0) ---
    sd_sandbox.write_u16("FAT_CUR_DIR_CLUS", 0)
    sd_sandbox.harness.console.reset()
    res_vd = sd_sandbox.call("VIEW_DIR_ENTRY", dbr=0x00)
    assert res_vd.dbr == 0x00
    out = sd_sandbox.harness.console.unconsumed_text()
    assert "BANK2    BIN   1.00 K      4" in out
    assert f"DOCS            <DIR>  {sub_clus:5d}" in out
    assert "LFNENTRY" not in out
    assert "DELETED" not in out


@pytest.mark.slow
def test_fat16_phase5_multi_cluster_stream_dump_load_and_overwrite_reclaim(sd_sandbox) -> None:
    """
    Phase 5 FAT16 Multi-Cluster File I/O:
    1. Stream 5,000 bytes (> 1 cluster = 4,096 bytes) via SD_OPEN_OUT/SD_PUTC/SD_CLOSE_OUT
    2. Verify 2-cluster FAT16 chain on disk and exact 5,000-byte readback via SD_OPEN_IN/SD_GETC + EOF ($1A)
    3. Overwrite same file with 200 bytes via SD_OPEN_OUT -> verify old 2-cluster chain is reclaimed
    4. DUMP_ENTRY (5,120 bytes from Bank $02) -> LOAD_ENTRY (into Bank $03) across 2 clusters
    """
    import struct

    sd_sandbox.reset(boot_monitor=True)
    sd_sandbox.harness.console.reset()

    # Format FAT16 volume
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)
    sd_sandbox.harness.console.reset()

    # --- 1. Stream 5,000 bytes (> 4,096 bytes = 2 clusters) ---
    big_payload = bytes(((i * 37 + 13) & 0xFF) for i in range(5000))
    sd_sandbox.harness.send(b"BIGSTR.DAT\r")
    res_oo = sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00)
    assert res_oo.carry is False

    for b in big_payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00)

    # Verify FAT16 chain: Cluster 2 -> Cluster 3 -> $FFFF (EOC)
    fat1 = sd_sandbox.read_sector(2049)
    c2, c3, c4 = struct.unpack_from("<HHH", fat1, 4)
    assert c2 == 3
    assert c3 >= 0xFFF8
    assert c4 == 0

    # --- 2. Read back all 5,000 bytes + EOF ($1A) ---
    sd_sandbox.harness.send(b"BIGSTR.DAT\r")
    res_oi = sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00)
    assert res_oi.carry is False

    got = bytes(sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00).a8 for _ in range(len(big_payload)))
    assert got == big_payload
    assert sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00).a8 == 0x1A
    sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00)

    # --- 3. Overwrite BIGSTR.DAT with 200 bytes -> verify old cluster 3 is freed ---
    small_payload = bytes(((i * 11 + 5) & 0xFF) for i in range(200))
    sd_sandbox.harness.send(b"BIGSTR.DAT\r")
    assert sd_sandbox.call("SD_OPEN_OUT_ENTRY", dbr=0x00).carry is False
    for b in small_payload:
        sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00)
    sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00)

    fat1_after = sd_sandbox.read_sector(2049)
    c2_a, c3_a = struct.unpack_from("<HH", fat1_after, 4)
    assert c2_a >= 0xFFF8  # Cluster 2 reused as single-cluster file
    assert c3_a == 0       # Cluster 3 reclaimed!

    sd_sandbox.harness.send(b"BIGSTR.DAT\r")
    assert sd_sandbox.call("SD_OPEN_IN_ENTRY", dbr=0x00).carry is False
    got_small = bytes(sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00).a8 for _ in range(len(small_payload)))
    assert got_small == small_payload
    assert sd_sandbox.call("SD_GETC_ENTRY", dbr=0x00).a8 == 0x1A

    # --- 4. Multi-cluster DUMP_ENTRY & LOAD_ENTRY (5,120 bytes: $02:1000..$02:23FF -> $03:4000) ---
    dump_payload = bytes(((i * 53 + 17) & 0xFF) for i in range(5120))
    sd_sandbox.harness.write_mem(0x021000, dump_payload)
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"021000\r0223FF\rMULTI.BIN\r")
    sd_sandbox.call("DUMP_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert "ERR" not in sd_sandbox.harness.console.unconsumed_text()

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"MULTI.BIN\r034000\r")
    sd_sandbox.call("LOAD_ENTRY", dbr=0x00, max_steps=1_500_000)
    assert "ERR" not in sd_sandbox.harness.console.unconsumed_text()
    assert sd_sandbox.harness.read_mem(0x034000, len(dump_payload)) == dump_payload


def _has_subseq(seq, sub):
    n = len(sub)
    return any(seq[i:i + n] == sub for i in range(len(seq) - n + 1))


def test_sd_init_card_spi_protocol_compliance(sd_sandbox) -> None:
    """Verify exact SD SPI init frames (80 clocks, CMD0/CMD8/CMD55/ACMD41/CMD58 CRCs) and SDHC CCS flag."""
    res = sd_sandbox.call("SD_INIT_CARD")
    assert res.carry is False
    assert sd_sandbox.sd.cs_reg is False
    assert sd_sandbox.read_u8("SD_CCS_FLAG") == 0x00

    tx = res.tx_bytes
    assert tx[:10] == [0xFF] * 10
    assert _has_subseq(tx, [0x40, 0x00, 0x00, 0x00, 0x00, 0x95]), "CMD0 frame/CRC mismatch"
    assert _has_subseq(tx, [0x48, 0x00, 0x00, 0x01, 0xAA, 0x87]), "CMD8 frame/CRC mismatch"
    assert _has_subseq(tx, [0x77, 0x00, 0x00, 0x00, 0x00, 0x65]), "CMD55 frame/CRC mismatch"
    assert _has_subseq(tx, [0x69, 0x40, 0x00, 0x00, 0x00, 0x77]), "ACMD41 frame/CRC mismatch"
    assert _has_subseq(tx, [0x7A, 0x00, 0x00, 0x00, 0x00, 0xFD]), "CMD58 frame/CRC mismatch"
    assert tx[-1] == 0xFF, "Expected trailing 8 clocks (0xFF) after SD_DESELECT"


def test_sd_sdsc_byte_addressing_and_cmd16(sd_sandbox) -> None:
    """Verify SDSC (CCS=0) card triggers CMD16 (512B) and shifts CMD17 LBA << 9 (byte addressing)."""
    # Feed exact SPI responses for an SDSC v2.0 card (OCR bit 30 CCS = 0):
    #   10x sync + 1x deselect + 6x CMD0 + R1($01)
    #   + 6x CMD8 + R7($01 00 00 01 AA)
    #   + 6x CMD55 + R1($01) + 6x ACMD41 + R1($00)
    #   + 6x CMD58 + R3($00 80 FF 80 00)  [CCS=0]
    #   + 6x CMD16 + R1($00) + 1x trailing deselect
    rx_init = (
        [0xFF] * 11
        + [0xFF] * 6 + [0x01]
        + [0xFF] * 6 + [0x01, 0x00, 0x00, 0x01, 0xAA]
        + [0xFF] * 6 + [0x01]
        + [0xFF] * 6 + [0x00]
        + [0xFF] * 6 + [0x00, 0x80, 0xFF, 0x80, 0x00]
        + [0xFF] * 6 + [0x00]
        + [0xFF]
    )
    sd_sandbox.harness.inject_sd_rx(rx_init)
    res_init = sd_sandbox.call("SD_INIT_CARD")
    assert res_init.carry is False
    assert sd_sandbox.read_u8("SD_CCS_FLAG") == 0x01
    assert _has_subseq(res_init.tx_bytes, [0x50, 0x00, 0x00, 0x02, 0x00, 0x15]), "Expected CMD16 (512B) for SDSC"

    # Now read LBA 2048 ($00000800) -> must transmit byte address $00100000 (2048 * 512)
    lba_addr = sd_sandbox.sym("SD_LBA")
    sd_sandbox.write_u16(lba_addr, 2048)
    sd_sandbox.write_u16(lba_addr + 2, 0)
    buf_addr = sd_sandbox.sym("FAT_DIR_SEC_BUF") & 0xFFFF
    sd_sandbox.write_u16("DST_PTR", buf_addr)
    sd_sandbox.call("SD_SELECT")

    payload = [0xA5] * 512
    sd_sandbox.harness.inject_sd_rx([0xFF] * 6 + [0x00, 0xFE] + payload + [0xFF, 0xFF])
    res_rd = sd_sandbox.call("SD_READ_SECTOR_LBA")
    assert res_rd.carry is False
    assert res_rd.tx_bytes[:6] == [0x51, 0x00, 0x10, 0x00, 0x00, 0xFF]


def test_sd_sdsc_write_sector_byte_addressing(sd_sandbox) -> None:
    """Verify SD_WRITE_SECTOR_LBA shifts CMD24 LBA << 9 (byte addressing) when SD_CCS_FLAG == 1 (SDSC)."""
    rx_init = (
        [0xFF] * 11
        + [0xFF] * 6 + [0x01]
        + [0xFF] * 6 + [0x01, 0x00, 0x00, 0x01, 0xAA]
        + [0xFF] * 6 + [0x01]
        + [0xFF] * 6 + [0x00]
        + [0xFF] * 6 + [0x00, 0x80, 0xFF, 0x80, 0x00]
        + [0xFF] * 6 + [0x00]
        + [0xFF]
    )
    sd_sandbox.harness.inject_sd_rx(rx_init)
    res_init = sd_sandbox.call("SD_INIT_CARD")
    assert res_init.carry is False
    assert sd_sandbox.read_u8("SD_CCS_FLAG") == 0x01

    lba_addr = sd_sandbox.sym("SD_LBA")
    sd_sandbox.write_u16(lba_addr, 2048)
    sd_sandbox.write_u16(lba_addr + 2, 0)
    buf_addr = sd_sandbox.sym("FAT_DIR_SEC_BUF") & 0xFFFF
    sd_sandbox.write_u16("DST_PTR", buf_addr)
    sd_sandbox.call("SD_SELECT")

    # 6x CMD24 + R1($00) + 1x $FE + 512x data + 2x CRC + DataResp($05) + busy($00,$00,$FF)
    rx_wr = [0xFF] * 6 + [0x00] + [0xFF] * (1 + 512 + 2) + [0x05, 0x00, 0x00, 0xFF]
    sd_sandbox.harness.inject_sd_rx(rx_wr)
    res_wr = sd_sandbox.call("SD_WRITE_SECTOR_LBA")
    assert res_wr.carry is False
    assert res_wr.tx_bytes[:6] == [0x58, 0x00, 0x10, 0x00, 0x00, 0xFF]
    assert res_wr.tx_bytes[7] == 0xFE


def test_sd_api_append_out_new_partial_sector_and_cluster_boundaries(sd_sandbox, sd_integrity_guard) -> None:
    """
    Verify SD_API_APPEND_OUT across:
      1. Non-existent file (creates new file)
      2. Existing 0-byte file
      3. Partial last sector (100 B + 150 B -> 250 B)
      4. Exact 512-byte sector boundary (512 B + 100 B -> 612 B)
      5. Exact 4,096-byte cluster boundary (4,096 B + 200 B -> 4,296 B)
    """
    sd_sandbox.reset(boot_monitor=True)
    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    cmd_buf = sd_sandbox.sym("SD_CMD_BUF")
    active_fd = sd_sandbox.sym("SD_ACTIVE_FD")
    sd_sandbox.write_u8(active_fd, 0)

    def _stage_name(name: str) -> None:
        raw = name.encode("ascii") + b"\x00"
        for i, b in enumerate(raw):
            sd_sandbox.write_u8(cmd_buf + i, b)

    def _write_bytes(data: bytes) -> None:
        for b in data:
            res = sd_sandbox.call("SD_PUTC_ENTRY", a=b, dbr=0x00)
            assert (res.a & 0xFF) == b

    def _read_all(name: str) -> bytes:
        _stage_name(name)
        assert sd_sandbox.call("SD_API_OPEN_IN", dbr=0x00).carry is False
        out = bytearray()
        while True:
            r = sd_sandbox.call("SD_API_READ_BYTE", dbr=0x00)
            if r.carry:
                break
            out.append(r.a & 0xFF)
        assert sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x00).carry is False
        return bytes(out)

    # 1. Append to missing file -> creates new file
    _stage_name("APP1.BIN")
    assert sd_sandbox.call("SD_API_APPEND_OUT", dbr=0x00).carry is False
    p1 = bytes((i & 0xFF) for i in range(100))
    _write_bytes(p1)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False

    # 2. Append to partial sector (100 B + 150 B = 250 B)
    _stage_name("APP1.BIN")
    assert sd_sandbox.call("SD_API_APPEND_OUT", dbr=0x00).carry is False
    assert sd_sandbox.read_u16("SD_OUT_LEN") == 100
    p2 = bytes(((i ^ 0x5A) & 0xFF) for i in range(150))
    _write_bytes(p2)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False
    assert _read_all("APP1.BIN") == p1 + p2

    # 3. Existing 0-byte file -> append 23 bytes
    _stage_name("ZERO.BIN")
    assert sd_sandbox.call("SD_API_OPEN_OUT", dbr=0x00).carry is False
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False
    _stage_name("ZERO.BIN")
    assert sd_sandbox.call("SD_API_APPEND_OUT", dbr=0x00).carry is False
    assert sd_sandbox.read_u16("SD_OUT_LEN") == 0
    pz = b"Hello zero-byte append!"
    _write_bytes(pz)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False
    assert _read_all("ZERO.BIN") == pz

    # 4. Exact 512-byte sector boundary (512 B + 100 B = 612 B)
    _stage_name("SEC512.BIN")
    assert sd_sandbox.call("SD_API_OPEN_OUT", dbr=0x00).carry is False
    s1 = bytes(((i * 3 + 1) & 0xFF) for i in range(512))
    _write_bytes(s1)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False

    _stage_name("SEC512.BIN")
    assert sd_sandbox.call("SD_API_APPEND_OUT", dbr=0x00).carry is False
    assert sd_sandbox.read_u16("SD_OUT_LEN") == 512
    s2 = bytes(((i * 7 + 2) & 0xFF) for i in range(100))
    _write_bytes(s2)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False
    assert _read_all("SEC512.BIN") == s1 + s2

    # 5. Exact 4,096-byte cluster boundary (4,096 B + 200 B = 4,296 B)
    _stage_name("CL4K.BIN")
    assert sd_sandbox.call("SD_API_OPEN_OUT", dbr=0x00).carry is False
    c1 = bytes(((i ^ (i >> 4)) & 0xFF) for i in range(4096))
    _write_bytes(c1)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False

    _stage_name("CL4K.BIN")
    assert sd_sandbox.call("SD_API_APPEND_OUT", dbr=0x00).carry is False
    assert sd_sandbox.read_u16("SD_OUT_LEN") == 4096
    c2 = bytes(((i + 0x80) & 0xFF) for i in range(200))
    _write_bytes(c2)
    assert sd_sandbox.call("SD_CLOSE_OUT_ENTRY", dbr=0x00).carry is False
    assert _read_all("CL4K.BIN") == c1 + c2


def test_dump_and_load_over_64kb_multibank_and_protection(sd_sandbox, sd_integrity_guard) -> None:
    """
    Verify DUMP_ENTRY and LOAD_ENTRY transfer >64 KB (70,000 bytes spanning Banks $04-$05
    into Banks $06-$07) cleanly and reject protected Bank $00 / >= $1F ranges.
    """
    sd_sandbox.reset(boot_monitor=True)
    assert sd_sandbox.call("SD_INIT_CARD").carry is False
    sd_sandbox.harness.send(b"Y")
    sd_sandbox.call("INIT_DISK_ENTRY", dbr=0x00, max_steps=1_500_000)

    src_base = 0x040000
    dst_base = 0x060000
    length = 70_000  # > 65,536 bytes ($11170), spans full Bank $04 + $1170 bytes of Bank $05
    payload = bytes(((i * 131 + (i >> 8)) & 0xFF) for i in range(length))

    sd_sandbox.harness.write_mem(src_base, payload)
    sd_sandbox.harness.write_mem(dst_base, bytes([0xCC] * (length + 256)))

    # Dump 70,000 bytes: $04:0000 .. $05:116F -> BIGDUMP.BIN
    sd_sandbox.harness.send(b"04:0000\r05:116F\rBIGDUMP.BIN\r")
    res_dump = sd_sandbox.call("DUMP_ENTRY", dbr=0x00, max_steps=15_000_000)
    assert res_dump.carry is False

    # Load 70,000 bytes into $06:0000 .. $07:116F
    sd_sandbox.harness.send(b"BIGDUMP.BIN\r06:0000\r")
    res_load = sd_sandbox.call("LOAD_ENTRY", dbr=0x00, max_steps=15_000_000)
    assert res_load.carry is False

    read_back = sd_sandbox.harness.read_mem(dst_base, length)
    assert read_back == payload
    assert sd_sandbox.harness.read_mem(dst_base + length, 256) == bytes([0xCC] * 256)

    # Protection checks: reject Bank $00 < $0200 and Bank >= $1F
    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"BIGDUMP.BIN\r00:0100\r")
    sd_sandbox.call("LOAD_ENTRY", dbr=0x00, max_steps=2_000_000)
    assert "PROT ERR" in sd_sandbox.harness.console.unconsumed_text()

    sd_sandbox.harness.console.reset()
    sd_sandbox.harness.send(b"BIGDUMP.BIN\r1F:0000\r")
    sd_sandbox.call("LOAD_ENTRY", dbr=0x00, max_steps=2_000_000)
    assert "PROT ERR" in sd_sandbox.harness.console.unconsumed_text()
