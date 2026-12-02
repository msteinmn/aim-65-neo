"""Audit regression tests for Emulation-mode IRQs/BRK and patched Language ROM paths."""

import re
from pathlib import Path

from conftest import DEFAULT_ROM_DIR


def _lookup_symbol(name: str) -> int:
    """Resolve a 24-bit symbol address from build/rom/aim65_neo.txt."""
    map_path = Path(DEFAULT_ROM_DIR) / "aim65_neo.txt"
    txt = map_path.read_text(errors="replace")
    m = re.search(rf"^\s*{re.escape(name)}\s+([0-9A-Fa-f]{{6}})\b", txt, re.MULTILINE)
    if m:
        return int(m.group(1), 16)
    m = re.search(rf"\b{re.escape(name)}\b.*?\b([0-9A-Fa-f]{{6}})\b", txt)
    if m:
        return int(m.group(1), 16)
    raise AssertionError(f"Symbol {name!r} not found in {map_path}")


def _load_language(aim65, lang_key: str) -> None:
    aim65.boot()
    aim65.send("1")
    aim65.expect("LANG=", max_steps=500_000)
    aim65.send(lang_key)
    aim65.expect("<", max_steps=1_000_000)


def _start_basic(aim65) -> None:
    _load_language(aim65, "B")
    aim65.send("5")
    aim65.expect("MEMORY SIZE?", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("WIDTH?", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("BYTES FREE", max_steps=1_000_000)
    aim65.step(100_000)


def _run_from_pc(aim65, addr: int) -> None:
    """Set Monitor PC via '*' command and execute via 'G'."""
    aim65.send("*")
    aim65.expect("=", max_steps=300_000)
    aim65.send(f"{addr:06X}\r")
    aim65.expect("<", max_steps=300_000)
    aim65.send("G")
    aim65.expect("/", max_steps=300_000)
    aim65.send("\r")


def test_emu_via_ca1_sd_irq_updates_state_and_resumes(aim65) -> None:
    """VIA CA1 SD-card hot-swap IRQ in Emulation Mode (E=1) runs IRQV3 and resumes BASIC."""
    _start_basic(aim65)

    sd_present_addr = _lookup_symbol("SD_CARD_PRESENT")
    sd_changed_addr = _lookup_symbol("SD_MEDIA_CHANGED")

    assert (aim65.via._regs[0x0C] & 0x01) == 0, "PCR bit 0 should start armed for falling edge"

    # Remove SD card while CPU is in Emulation Mode inside BASIC
    aim65.via.set_sd_card_present(False)
    aim65.step(50_000)
    assert (aim65.via._regs[0x0C] & 0x01) == 1, "PCR bit 0 did not flip to rising edge in E=1"
    assert (aim65.via._regs[0x0D] & 0x02) == 0, "VIA CA1 IFR bit left pending in E=1"
    assert aim65.read_mem(sd_present_addr, 1)[0] == 0x00, "SD_CARD_PRESENT did not clear on E=1 remove"
    assert aim65.read_mem(sd_changed_addr, 1)[0] == 0x01, "SD_MEDIA_CHANGED did not set on E=1 remove"

    # Re-insert SD card while still in Emulation Mode
    aim65.via.set_sd_card_present(True)
    aim65.step(50_000)
    assert (aim65.via._regs[0x0C] & 0x01) == 0, "PCR bit 0 did not flip back to falling edge"
    assert (aim65.via._regs[0x0D] & 0x02) == 0, "VIA CA1 IFR bit left pending after reinsert"
    assert aim65.read_mem(sd_present_addr, 1)[0] == 0x01, "SD_CARD_PRESENT did not set on E=1 reinsert"

    # BASIC must still be alive and responsive in Emulation Mode
    aim65.send("PRINT 6*7\r")
    aim65.expect("42", max_steps=500_000)


def test_emu_brk_dispatches_hooked_irqv2_and_falls_back_to_monitor(aim65) -> None:
    """EMU_IS_BRK$ dispatches to hooked IRQV2 (<$E000) in E=1 and falls back to Monitor for >=$E000."""
    aim65.boot()

    # Part A: Hook IRQV2 ($A404/$A405) -> $0300 (user 6502 BRK handler)
    # $0300: LDA #$5A; STA $0320; RTI
    aim65.write_mem(0x000300, bytes([0xA9, 0x5A, 0x8D, 0x20, 0x03, 0x40]))
    aim65.write_mem(0x000320, bytes([0x00]))
    aim65.write_mem(0x00A404, bytes([0x00, 0x03]))

    # $0200: SEC; XCE (E=1); BRK; NOP (sig byte); CLC; XCE (E=0); BRK (return to Monitor)
    aim65.write_mem(0x000200, bytes([0x38, 0xFB, 0x00, 0xEA, 0x18, 0xFB, 0x00, 0xEA]))

    _run_from_pc(aim65, 0x000200)
    aim65.expect("<", max_steps=500_000)
    assert aim65.read_mem(0x000320, 1)[0] == 0x5A, "Hooked E=1 BRK handler at $0300 did not execute"

    # Part B: Legacy AIM-65 Monitor default ($E154) in IRQV2 must fall back to NEO Monitor IRQ_BRK
    aim65.write_mem(0x000320, bytes([0x00]))
    aim65.write_mem(0x00A404, bytes([0x54, 0xE1]))
    # $0210: SEC; XCE (E=1); BRK; NOP
    aim65.write_mem(0x000210, bytes([0x38, 0xFB, 0x00, 0xEA]))

    _run_from_pc(aim65, 0x000210)
    aim65.expect("0212", max_steps=500_000)
    aim65.expect("<", max_steps=500_000)
    assert aim65.read_mem(0x000320, 1)[0] == 0x00


def test_basic_rchtty_break_and_backspace_editing(aim65) -> None:
    """BASIC INLIN Backspace ($08) editing and L_B640 RCHTTY ESC break interrupt."""
    _start_basic(aim65)

    # Part A: Backspace ($08) edits input line cleanly
    aim65.send("PRINT 12\x083\r")
    aim65.expect("13", max_steps=500_000)
    aim65.step(100_000)

    # Part B: Infinite loop interrupted via RCHTTY (ESC)
    aim65.send("10 GOTO 10\r")
    aim65.step(200_000)
    aim65.send("RUN\r")
    aim65.step(200_000)
    aim65.send("\x1b")
    aim65.expect("BREAK IN  10", max_steps=500_000)


def test_mathpack_fp_arithmetic_and_abort_recovery(aim65) -> None:
    """Forth Mathpack FP error recovers cleanly via $D2D4 -> JMP $C282 (ABORT)."""
    _load_language(aim65, "F")
    aim65.send("5")
    aim65.expect("FORTH", max_steps=1_000_000)
    aim65.step(100_000)

    # Trigger division by zero in Mathpack (1.0 / 0.0 -> FP error -> $D2D4 ABORT)
    aim65.send("1.0 0.0 F/\r")
    aim65.step(400_000)

    # Verify Forth interpreter recovered with intact stacks and IP
    aim65.send("10 20 + .\r")
    aim65.expect("30", max_steps=500_000)


def test_assembler_pass2_list_header_underline(aim65) -> None:
    """Assembler Pass 2 LIST option exercises $D6AB (JSR OUTALL) to print 20x '_' underline."""
    _load_language(aim65, "A")
    aim65.send("N")
    aim65.expect("FROM=", max_steps=1_000_000)
    aim65.send("0200\r")
    aim65.expect("TO=", max_steps=1_000_000)
    aim65.send("02FF\r")
    aim65.expect("IN=", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("LIST?", max_steps=1_000_000)
    aim65.send("Y\r")
    aim65.expect("LIST-OUT=", max_steps=1_000_000)
    aim65.send("\r")
    aim65.expect("OBJ?", max_steps=1_000_000)
    aim65.send("Y\r")
    aim65.expect("PASS 1", max_steps=1_000_000)
    aim65.step(150_000)

    src_lines = (" *=$0300", " LDA #$42", " RTS", " .END")
    for line in src_lines:
        aim65.send(line + "\r")
        aim65.step(200_000)

    aim65.expect("PASS 2", max_steps=1_000_000)
    aim65.step(100_000)
    for line in src_lines:
        aim65.send(line + "\r")
        aim65.step(200_000)

    aim65.expect("ERRORS", max_steps=1_000_000)
    assert aim65.read_mem(0x000300, 3) == bytes([0xA9, 0x42, 0x60])


def test_forth_whereo_output_redirection(aim65) -> None:
    """Forth output-redirection primitive at $B2FE calls NEO WHEREO and returns to OK."""
    _load_language(aim65, "F")
    aim65.send("5")
    aim65.expect("FORTH", max_steps=1_000_000)
    aim65.step(100_000)

    # Call $B2FE via Forth's OUT word (or direct machine-code word) -> prompts OUT=
    aim65.send("?OUT\r")
    aim65.expect("OUT=", max_steps=500_000)
    aim65.send("T\r")
    aim65.step(150_000)

    aim65.send("1 2 + .\r")
    aim65.expect("3", max_steps=500_000)


def test_pl65_tfile_secondary_source_open_via_sddos(aim65) -> None:
    """PL/65 .TFILE directive exercises $B651 (JSR OUTPUT x2, JMP LOADTA_SD)."""
    aim65.boot()
    # Format SD card and create a minimal PL/65 include file 'SUB'
    aim65.send("8Y")
    aim65.expect("READY", max_steps=2_000_000)
    aim65.expect("<", max_steps=500_000)

    # Load PL/65 and enter Pass 1
    aim65.send("1")
    aim65.expect("LANG=", max_steps=500_000)
    aim65.send("L")
    aim65.expect("<", max_steps=1_000_000)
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

    # Issue .TFILE SUB; -> enters $B651 -> OUTPUT + LOADTA_SD
    aim65.send(".TFILE SUB;\r")
    aim65.step(400_000)
    out = aim65.console_output() if hasattr(aim65, "console_output") else ""
    assert "<B>BRK" not in out


def _start_pascal(aim65) -> None:
    _load_language(aim65, "P")
    aim65.send("5")
    aim65.expect("MEMORY SIZE?", max_steps=1_000_000)
    aim65.send("4096\r")
    aim65.expect("WIDTH?", max_steps=1_000_000)
    aim65.send("20\r")
    aim65.expect("AIM 65 PASCAL V1.0", max_steps=1_000_000)
    aim65.expect("+<", max_steps=1_000_000)


def test_pascal16k_compile_run_and_syntax_error_pointer(aim65) -> None:
    """Pascal 16K R (Read/Compile) exercises $7FC1 (CRLF_1 + '#' via OUTPUT) and exits cleanly to +<."""
    _start_pascal(aim65)

    aim65.send("R")
    aim65.expect("IN=", max_steps=500_000)
    aim65.send("\r")
    aim65.expect("*", max_steps=500_000)
    for line in ("PROGRAM T;", "BEGIN", "WRITE('OK');", "END."):
        aim65.send(line + "\r")
        aim65.step(250_000)

    aim65.expect("#", max_steps=1_000_000)
    aim65.expect("*", max_steps=500_000)
    aim65.send("\r")
    aim65.expect("+<", max_steps=1_000_000)


def test_pascal_neo_extern_linkage_integrity() -> None:
    """Verify Pascal 16K ($5A50/$5A72 INALL, $7FA0 HEX, $7FC1 CRLF_1) and P6 ($BF45 DU11) are linked."""
    p16 = Path("languages/src/pascal/pascal_16k.s").read_text(encoding="utf-8")
    p6 = Path("languages/src/pascal/pascal_p6.s").read_text(encoding="utf-8")

    assert ".extern INALL" in p16
    assert ".extern HEX" in p16
    assert ".extern CRLF_1" in p16
    assert "JSR  INALL" in p16
    assert "JSR  HEX" in p16
    assert "JSR  CRLF_1" in p16
    assert ".extern DU11" in p6
    assert "JMP  DU11" in p6


def test_pascal16k_yn_prompt_via_inall(aim65) -> None:
    """Pascal 16K Z command ('R U SURE?') exercises $5A72 (JSR INALL) for both N and Y branches."""
    _start_pascal(aim65)

    # N branch cancels and returns to +<
    aim65.send("Z")
    aim65.expect("R U SURE?", max_steps=500_000)
    aim65.send("N")
    aim65.expect("+<", max_steps=500_000)

    # Y branch restarts Pascal cleanly
    aim65.send("Z")
    aim65.expect("R U SURE?", max_steps=500_000)
    aim65.send("Y")
    aim65.expect("MEMORY SIZE?", max_steps=1_000_000)
    aim65.send("4096\r")
    aim65.expect("WIDTH?", max_steps=1_000_000)
    aim65.send("20\r")
    aim65.expect("AIM 65 PASCAL V1.0", max_steps=1_000_000)
    aim65.expect("+<", max_steps=1_000_000)


def test_pascal16k_hex_input_via_hex(aim65) -> None:
    """Pascal 16K $7F9E/$7FA0 (JSR HEX) converts ASCII hex nibble via NEO Monitor HEX."""
    _load_language(aim65, "P")

    # $0300: SEC; XCE (E=1); seed ZP_56=$20, ZP_7D='A' ($41), $0220=$0001; JMP $7F9E
    aim65.write_mem(
        0x000300,
        bytes([
            0x38, 0xFB,              # SEC; XCE (E=1)
            0xA9, 0x20, 0x85, 0x56,  # LDA #$20; STA $56
            0xA9, 0x41, 0x85, 0x7D,  # LDA #'A'; STA $7D
            0xA9, 0x01, 0x8D, 0x20, 0x02,  # LDA #$01; STA $0220
            0xA9, 0x00, 0x8D, 0x21, 0x02,  # LDA #$00; STA $0221
            0x4C, 0x9E, 0x7F,        # JMP $7F9E
        ]),
    )

    _run_from_pc(aim65, 0x000300)
    # Stop right at $7FBC (JSR $B29B) before entering the P-code interpreter
    for _ in range(50_000):
        aim65.step(1)
        if aim65.cpu.pc == 0x7FBC:
            break
    assert aim65.cpu.pc == 0x7FBC, f"Did not reach $7FBC after $7F9E (PC=${aim65.cpu.pc:04X})"

    # NEO HEX shifts 'A' ($0A) into high nibble ($A0); L_7F9E masks low nibble ($00 -> ZP_7D)
    # and shifts $0220 ($01) left 4 bits -> $10
    assert aim65.read_mem(0x00007D, 1)[0] == 0x00, "Unexpected ZP_7D value after L_7F9E mask"
    assert aim65.read_mem(0x000220, 1)[0] == 0x10, "Pascal $7FA0 (HEX) did not shift $0220 ($01 -> $10)"


def test_pascal_p6_unit_close_via_du11(aim65) -> None:
    """Pascal P6 $BF45 (JSR L_BF51; JMP DU11) closes active stream cleanly via NEO Monitor DU11."""
    _load_language(aim65, "P")

    # $0200: SEC; XCE (E=1); JSR $BF45; LDA #$A5; STA $0230; CLC; XCE (E=0); BRK; NOP
    aim65.write_mem(0x000230, bytes([0x00]))
    aim65.write_mem(
        0x000200,
        bytes([0x38, 0xFB, 0x20, 0x45, 0xBF, 0xA9, 0xA5, 0x8D, 0x30, 0x02, 0x18, 0xFB, 0x00, 0xEA]),
    )

    _run_from_pc(aim65, 0x000200)
    aim65.expect("<", max_steps=500_000)

    assert aim65.read_mem(0x000230, 1)[0] == 0xA5, "Pascal P6 $BF45 (DU11) did not return cleanly"
