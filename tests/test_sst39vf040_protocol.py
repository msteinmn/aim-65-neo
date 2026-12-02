import pytest

from aim65_neo_sim.memory import FLASH_SIZE, SST39VF040State


def _unlock_sdp(chip: SST39VF040State, flash: bytearray, base_offset: int = 0) -> None:
    chip.write_byte(flash, base_offset + 0x5555, 0xAA)
    chip.write_byte(flash, base_offset + 0x2AAA, 0x55)


def test_sst39vf040_byte_program_and_dq6_toggle():
    chip = SST39VF040State()
    flash = bytearray([0xFF] * 0x10000)

    _unlock_sdp(chip, flash)
    assert chip.state == SST39VF040State.UNLOCK2
    chip.write_byte(flash, 0x5555, 0xA0)
    assert chip.state == SST39VF040State.PROGRAM

    target = 0x1234
    chip.write_byte(flash, target, 0x3C)
    assert chip.state == SST39VF040State.IDLE
    assert chip.bytes_programmed == 1
    assert chip.protocol_errors == 0
    assert flash[target] == 0x3C

    # Two polling reads toggle DQ6 (bit 0x40), third read returns settled byte
    r1 = chip.read_byte(flash, target)
    r2 = chip.read_byte(flash, target)
    r3 = chip.read_byte(flash, target)
    assert chip.poll_reads_left == 0
    assert (r1 & 0x40) != (r2 & 0x40)
    assert r3 == 0x3C


def test_sst39vf040_program_only_clears_bits_without_erase():
    chip = SST39VF040State()
    flash = bytearray([0xFF] * 0x10000)
    flash[0x0100] = 0xF0

    _unlock_sdp(chip, flash)
    chip.write_byte(flash, 0x5555, 0xA0)
    chip.write_byte(flash, 0x0100, 0x3C)  # Attempt to set bit 2 (0x04) without sector erase

    assert flash[0x0100] == 0xF0 & 0x3C  # Only 1->0 bits clear (0x30)
    assert chip.bytes_programmed == 1
    assert chip.protocol_errors == 0


def test_sst39vf040_4kb_sector_erase_aligns_and_restores_ff():
    chip = SST39VF040State()
    flash = bytearray([0x55] * 0x10000)

    _unlock_sdp(chip, flash)
    chip.write_byte(flash, 0x5555, 0x80)
    assert chip.state == SST39VF040State.ERASE_SETUP
    chip.write_byte(flash, 0x5555, 0xAA)
    assert chip.state == SST39VF040State.ERASE_U1
    chip.write_byte(flash, 0x2AAA, 0x55)
    assert chip.state == SST39VF040State.ERASE_U2

    # Unaligned offset inside sector 0x2000..0x2FFF
    chip.write_byte(flash, 0x2ABC, 0x30)
    assert chip.state == SST39VF040State.IDLE
    assert chip.sector_erases == 1
    assert chip.erased_sectors == [0x2000]
    assert chip.protocol_errors == 0

    assert all(b == 0xFF for b in flash[0x2000:0x3000])
    assert flash[0x1FFF] == 0x55
    assert flash[0x3000] == 0x55


def test_sst39vf040_cmd_addr_masks_upper_bits():
    chip = SST39VF040State()
    flash = bytearray([0xFF] * FLASH_SIZE)

    # 0x8000 + 0x5555 and 0x18000 + 0x2AAA mask to 0x5555 and 0x2AAA
    chip.write_byte(flash, 0x8000 + 0x5555, 0xAA)
    chip.write_byte(flash, 0x18000 + 0x2AAA, 0x55)
    chip.write_byte(flash, 0x28000 + 0x5555, 0xA0)
    chip.write_byte(flash, 0x24010, 0xA5)

    assert chip.protocol_errors == 0
    assert chip.bytes_programmed == 1
    assert flash[0x24010] == 0xA5


@pytest.mark.parametrize(
    "bad_writes",
    [
        [(0x5555, 0x90)],                                        # Bad UNLOCK1 data
        [(0x1234, 0xAA)],                                        # Bad UNLOCK1 address
        [(0x5555, 0xAA), (0x2AAA, 0x54)],                        # Bad UNLOCK2 data
        [(0x5555, 0xAA), (0x5555, 0x55)],                        # Bad UNLOCK2 address
        [(0x5555, 0xAA), (0x2AAA, 0x55), (0x5555, 0xFF)],        # Bad cmd after unlock
        [(0x5555, 0xAA), (0x2AAA, 0x55), (0x5555, 0x80),
         (0x5555, 0xAA), (0x2AAA, 0x55), (0x2000, 0x10)],        # Unsupported chip erase 0x10
    ],
)
def test_sst39vf040_invalid_sequences_record_error_and_reset(bad_writes):
    chip = SST39VF040State()
    flash = bytearray([0xFF] * 0x10000)

    for addr, val in bad_writes:
        chip.write_byte(flash, addr, val)

    assert chip.protocol_errors >= 1
    assert chip.state == SST39VF040State.IDLE
    assert chip.sector_erases == 0
    assert chip.bytes_programmed == 0
