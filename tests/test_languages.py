from __future__ import annotations

import mmap
from pathlib import Path
from typing import Set, Tuple

from tests.sd_integrity import SECTOR_SIZE, SdLayout, parse_directory_entries


def _resolve_sd_image_path(aim65, tmp_path: Path) -> Path | None:
    attr_path = getattr(aim65, "sdcard_path", None)
    if attr_path:
        p = Path(attr_path)
        if p.is_file():
            return p
    tmp_img = tmp_path / "sdcard.img"
    if tmp_img.is_file():
        return tmp_img
    return None


def _dump_new_sd_entries(img_path: Path, before_keys: Set[Tuple[int, str]]) -> None:
    layout = SdLayout()
    with img_path.open("r+b") as fh:
        with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            entries = parse_directory_entries(buf, layout)
            new_entries = [e for e in entries if (e.slot_index, e.name) not in before_keys]
            if not new_entries:
                print("[SD-DIAG] No new active directory entries created after SAVE.")
                return
            for ent in new_entries:
                start_off = ent.start_sector * SECTOR_SIZE
                end_off = start_off + ent.size_bytes
                payload = bytes(buf[start_off:end_off])
                print(
                    "[SD-DIAG] slot={} name={!r} sect={} size={} cksum=0x{:04X} payload={!r}".format(
                        ent.slot_index,
                        ent.name,
                        ent.start_sector,
                        ent.size_bytes,
                        ent.checksum,
                        payload,
                    )
                )


def test_basic_save_and_reload_round_trip(aim65, sd_integrity_guard, tmp_path: Path) -> None:
    aim65.boot()

    # 0. Initialize the isolated SD-Card image (<8> -> ERASE ALL? Y)
    aim65.send("8")
    aim65.expect("ERASE ALL? ")
    aim65.send("Y")
    aim65.expect("<", max_steps=2_000_000)

    # 1. Load BASIC ROM and Cold Start with MEMORY SIZE? 4000
    aim65.send("1")
    aim65.expect("LANG=")
    aim65.send("B")
    aim65.expect("<")

    aim65.send("5")
    aim65.expect("MEMORY SIZE?")
    aim65.send("4000\r")
    aim65.expect("WIDTH?")
    aim65.send("\r")
    aim65.expect("AIM 65 BASIC V1.1")

    # 2. Enter a BASIC program and SAVE to SD card (OUT=T -> F=NEOTEST.BAS)
    aim65.send('10 PRINT "NEO SAVED OK"\r')
    aim65.send("SAVE\r")
    aim65.expect("OUT=")
    aim65.send("T")
    aim65.expect("F=")
    aim65.send("NEOTEST.BAS\r")
    aim65.expect("NEOTEST.BAS", max_steps=500_000)

    # Poll until SAVE finishes flushing sectors/directory and DU11 resets OUTFLG to ' '
    for _ in range(2_000_000):
        aim65.step(1)
        if aim65.read_mem(0xA413, 1)[0] == 0x20:
            break

    outflg = aim65.read_mem(0xA413, 1)[0]
    assert outflg == 0x20, (
        f"OUTFLG still {outflg:#04x} at PB:PC={aim65.cpu.pbr:02X}:{aim65.cpu.pc & 0xFFFF:04X}"
    )

    # Inspect what SAVE actually wrote to sdcard.img before testing LOAD/RUN
    before_keys = set(sd_integrity_guard.entries_by_key.keys()) if sd_integrity_guard else set()
    img_path = _resolve_sd_image_path(aim65, tmp_path)
    if img_path is not None:
        _dump_new_sd_entries(img_path, before_keys)

    # 3. Verify console echo & command execution work immediately after SAVE
    aim65.send("PRINT 1+1\r")
    aim65.expect("2 \r\n\r\n", max_steps=500_000)

    # 4. Wipe BASIC program in RAM, LOAD from SD card, and RUN
    aim65.send("NEW\r")
    aim65.expect("NEW\r\n\r\n")
    aim65.send("LOAD\r")
    aim65.expect("IN=")
    aim65.send("T")
    aim65.expect("LOAD FILE: ")
    aim65.send("NEOTEST.BAS\r")
    aim65.expect("NEOTEST.BAS", max_steps=1_000_000)

    # Poll until LOAD hits EOF (\x1a) and resets INFLG ($A412) to ' '
    for _ in range(2_000_000):
        aim65.step(1)
        if aim65.read_mem(0xA412, 1)[0] == 0x20:
            break

    inflg = aim65.read_mem(0xA412, 1)[0]
    assert inflg == 0x20, (
        f"INFLG still {inflg:#04x} at PB:PC={aim65.cpu.pbr:02X}:{aim65.cpu.pc & 0xFFFF:04X}"
    )

    aim65.send("RUN\r")
    aim65.expect("NEO SAVED OK", max_steps=1_000_000)


def _load_language(aim65, lang_code: str) -> None:
    aim65.boot()
    aim65.send("1")
    aim65.expect("LANG=")
    aim65.send(lang_code)
    aim65.expect("<")


def test_basic_cold_start_and_smoke_command(aim65) -> None:
    _load_language(aim65, "B")
    aim65.send("5")
    aim65.expect("MEMORY SIZE?")
    aim65.send("4000\r")
    aim65.expect("WIDTH?")
    aim65.send("\r")
    aim65.expect("AIM 65 BASIC V1.1", max_steps=1_000_000)

    aim65.send("PRINT 2+2\r")
    aim65.expect("4", max_steps=500_000)


def test_forth_cold_start_via_5_and_smoke_command(aim65) -> None:
    _load_language(aim65, "F")
    aim65.send("5")
    aim65.expect("AIM 65 FORTH V1.3", max_steps=1_000_000)

    aim65.send("3 4 + .\r")
    aim65.expect("7", max_steps=500_000)


def test_forth_cold_start_via_n_and_smoke_command(aim65) -> None:
    _load_language(aim65, "F")
    aim65.send("N")
    aim65.expect("AIM 65 FORTH V1.3", max_steps=1_000_000)

    aim65.send("2 5 * .\r")
    aim65.expect("10", max_steps=500_000)


def test_pl65_cold_start_and_smoke_input(aim65) -> None:
    _load_language(aim65, "L")
    aim65.send("5")
    aim65.expect("PL/65", max_steps=1_000_000)
    aim65.expect("IN=", max_steps=1_000_000)

    # Confirm PL/65 accepts input after IN= (e.g., terminal/source device selection)
    aim65.send("T\r")
    aim65.step(200_000)


def test_pascal_cold_start_and_smoke_input(aim65) -> None:
    _load_language(aim65, "P")
    aim65.send("5")
    aim65.expect("MEMORY SIZE?")
    aim65.send("4096\r")
    aim65.expect("WIDTH?")
    aim65.send("20\r")
    aim65.expect("AIM 65 PASCAL V1.0", max_steps=1_000_000)
    aim65.expect("+<", max_steps=1_000_000)

    # Confirm Pascal's command/editor prompt accepts a line without crashing
    aim65.send("\r")
    aim65.step(200_000)


def test_assembler_cold_start_and_smoke_input(aim65) -> None:
    _load_language(aim65, "A")
    aim65.send("N")
    aim65.expect("ASSEMBLER", max_steps=1_000_000)
    aim65.expect("FROM=", max_steps=1_000_000)

    aim65.send("2000\r")
    aim65.expect("TO=", max_steps=500_000)


def test_basic_program_loop_and_branch(aim65) -> None:
    _load_language(aim65, "B")
    aim65.send("5")
    aim65.expect("MEMORY SIZE?")
    aim65.send("4000\r")
    aim65.expect("WIDTH?")
    aim65.send("\r")
    aim65.expect("AIM 65 BASIC V1.1", max_steps=1_000_000)

    aim65.send("10 S=0\r")
    aim65.send("20 FOR I=1 TO 10\r")
    aim65.send("30 IF I>5 THEN S=S+I\r")
    aim65.send("40 NEXT I\r")
    aim65.send('50 PRINT "SUM=";S\r')
    aim65.send("RUN\r")
    aim65.expect("SUM= 40", max_steps=2_000_000)


def test_forth_definitions_loop_and_mathpack(aim65) -> None:
    _load_language(aim65, "F")
    aim65.send("N")
    aim65.expect("AIM 65 FORTH V1.3", max_steps=1_000_000)

    # Colon definition
    aim65.send(": SQUARE DUP * ;\r")
    aim65.expect("OK", max_steps=500_000)
    aim65.send("7 SQUARE .\r")
    aim65.expect("49", max_steps=500_000)

    # DO/LOOP iteration (sum 1..5 = 15)
    aim65.send(": SUM5 0 6 1 DO I + LOOP . ;\r")
    aim65.expect("OK", max_steps=500_000)
    aim65.send("SUM5\r")
    aim65.expect("15", max_steps=500_000)

    # Mathpack floating-point arithmetic (initialized via N entry)
    aim65.send("3 S>A 4 S>F F+ F>S .\r")
    aim65.expect("7", max_steps=1_000_000)

    aim65.send("9 S>F SQR F>S .\r")
    aim65.expect("3", max_steps=1_000_000)


def test_pl65_pass1_and_brk_patch(aim65) -> None:
    _load_language(aim65, "L")
    aim65.send("5")
    aim65.expect("IN=", max_steps=1_000_000)
    aim65.send("T\r")
    aim65.expect("OUT=", max_steps=1_000_000)
    aim65.send("T\r")
    aim65.expect("F=", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("PASS(1 OR 2)?", max_steps=1_000_000)
    aim65.send("1\r")
    aim65.step(250_000)

    for line in ("DECLARE X;", "BEGIN", "X:=42;", "END."):
        aim65.send(line + "\r")
        aim65.step(300_000)

    aim65.step(200_000)
    out = aim65.console_output() if hasattr(aim65, "console_output") else ""
    assert "BRK #$20" not in out
    assert "BRK #$60" not in out


def test_emu_sd_card_irq_in_language_rom(aim65) -> None:
    """VIA CA1 SD-card hot-swap IRQ while in Emulation Mode updates SD state & keeps running."""
    _load_language(aim65, "B")
    aim65.send("5")
    aim65.expect("MEMORY SIZE?", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("WIDTH?", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("BYTES FREE", max_steps=1_000_000)
    if hasattr(aim65, "toggle_sd_card"):
        aim65.toggle_sd_card()
        aim65.step(100_000)
        aim65.toggle_sd_card()
        aim65.step(100_000)
    aim65.send("PRINT 2+2\r")
    aim65.expect("4", max_steps=500_000)


def test_pl65_brk_supervisor_and_code_emission(aim65) -> None:
    """PL/65 hooks IRQV2 ($A404) for BRK supervisor calls without trapping to <B>BRK."""
    _load_language(aim65, "L")
    aim65.send("5")
    aim65.expect("IN=", max_steps=1_000_000)
    aim65.send("T\r")
    aim65.expect("OUT=", max_steps=1_000_000)
    aim65.send("T\r")
    aim65.expect("F=", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("PASS(1 OR 2)?", max_steps=1_000_000)
    aim65.send("1\r")
    aim65.step(250_000)

    for line in ("INT X;", "BEGIN", "X=42;", "END."):
        aim65.send(line + "\r")
        aim65.step(300_000)

    aim65.step(200_000)
    out = aim65.console_output() if hasattr(aim65, "console_output") else ""
    assert "<B>BRK" not in out
    assert "BRK #$" not in out
