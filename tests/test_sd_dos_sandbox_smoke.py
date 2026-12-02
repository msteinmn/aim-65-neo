"""
Smoke tests validating:
- Dynamic symbol & BSS resolution from AIM-65-SD-DOS.lst + aim65_neo.txt
- SPI input / fault-injection port (TX log, RX injection, ST_BUSY / ST_TX_FULL / ST_RX_EMPTY / ST_ERR)
- DriverSandbox execution of both near (RTS) and far (RTL) SD-DOS routines
"""
from __future__ import annotations


def test_symbol_resolution_covers_rom_bss_and_dp(sd_sandbox) -> None:
    # Public Far Entry points in Bank $20
    assert (sd_sandbox.sym("DUMP_ENTRY") >> 16) == 0x20
    assert (sd_sandbox.sym("SD_OPEN_OUT_ENTRY") >> 16) == 0x20

    # Internal low-level SPI & FAT16 helpers in Bank $20
    for fn in ("SD_SELECT", "SD_DESELECT", "SD_SEND_BYTE", "SD_RECV_BYTE", "FAT_MOUNT", "FAT_FIND_ENTRY"):
        assert (sd_sandbox.sym(fn) >> 16) == 0x20

    # Bank $1F BSS workspace variables
    for var in ("NAME", "SD_LEN", "SD_CKSUM", "FAT_DIR_SEC_BUF", "FAT_WIN_BUF", "SD_OUT_BUF", "SD_IN_BUF"):
        assert (sd_sandbox.sym(var) >> 16) == 0x1F

    # Bank $00 Direct Page pointers
    assert sd_sandbox.sym("DST_PTR") == 0x0000F4
    assert sd_sandbox.sym("SRC_PTR") == 0x0000F6
    assert sd_sandbox.sym("ZP_ENT_PTR") == 0x0000F9


def test_sd_select_and_deselect_respect_st_busy(sd_sandbox) -> None:
    # Force 4 ST_BUSY polls before SD_SELECT can assert CS
    sd_sandbox.harness.force_sd_busy_polls(4)
    res_sel = sd_sandbox.call("SD_SELECT")
    assert sd_sandbox.sd.enable_reg is True
    assert sd_sandbox.sd.cs_reg is True
    assert sd_sandbox.sd.busy_polls_remaining == 0
    assert res_sel.sp == 0x01FF

    # Force 3 ST_BUSY polls before SD_DESELECT releases CS
    sd_sandbox.harness.force_sd_busy_polls(3)
    res_des = sd_sandbox.call("SD_DESELECT")
    assert sd_sandbox.sd.enable_reg is True
    assert sd_sandbox.sd.cs_reg is False
    assert sd_sandbox.sd.busy_polls_remaining == 0
    assert res_des.sp == 0x01FF


def test_spi_byte_primitives_and_fault_injection(sd_sandbox) -> None:
    sd_sandbox.call("SD_SELECT")

    # 1. SD_SEND_BYTE waits through forced TX_FULL polls and pushes MOSI byte
    sd_sandbox.harness.force_sd_tx_full_polls(3)
    sd_sandbox.call("SD_SEND_BYTE", a=0x51)
    assert sd_sandbox.sd.tx_full_polls_remaining == 0
    assert sd_sandbox.harness.sd_tx_log[-1]["tx"] == 0x51
    assert sd_sandbox.harness.sd_tx_log[-1]["cs"] is True
    # Drain the MISO byte produced by SD_SEND_BYTE
    sd_sandbox.sd.rx_fifo.clear()

    # 2. SD_RECV_BYTE clocks out $FF, waits through forced RX_EMPTY polls, and returns injected MISO byte
    sd_sandbox.harness.inject_sd_rx([0xA5])
    sd_sandbox.harness.force_sd_rx_empty_polls(2)
    res_rx = sd_sandbox.call("SD_RECV_BYTE")
    assert res_rx.tx_bytes == [0xFF]
    assert res_rx.a8 == 0xA5
    assert sd_sandbox.sd.rx_empty_polls_remaining == 0

    # 3. SD_CHK_ERR detects ST_ERR, returns C=1, clears error, and preserves EN/CS
    res_clean = sd_sandbox.call("SD_CHK_ERR")
    assert res_clean.carry is False

    sd_sandbox.harness.set_sd_error(True)
    res_err = sd_sandbox.call("SD_CHK_ERR")
    assert res_err.carry is True
    assert sd_sandbox.sd.sd_error is False


def test_fat_norm_83_and_far_close_in_entry(sd_sandbox) -> None:
    # Verify FAT_NORM_83 converts 'hello.bas' -> 'HELLO   BAS' into FAT_NAME_BUF
    sd_sandbox.write_sym("NAME", b"hello.bas\x00\x00")
    res_norm = sd_sandbox.call("FAT_NORM_83")
    assert res_norm.carry is False
    assert sd_sandbox.read_sym("FAT_NAME_BUF", 11) == b"HELLO   BAS"

    # Verify far RTL call/return & DBR restoration on SD_CLOSE_IN_ENTRY
    res_far = sd_sandbox.call("SD_CLOSE_IN_ENTRY", dbr=0x03)
    assert res_far.dbr == 0x03
    assert res_far.sp == 0x01FF
