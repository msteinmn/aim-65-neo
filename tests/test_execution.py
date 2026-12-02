from __future__ import annotations


def test_execute_native_mode_program_and_brk_capture(aim65) -> None:
    aim65.boot()

    # Load Native-mode (8-bit M/X via P=$30) machine code at $00:0300:
    #   $0300: A9 5A       LDA #$5A
    #   $0302: A2 11       LDX #$11
    #   $0304: A0 22       LDY #$22
    #   $0306: 8D 00 04    STA $0400
    #   $0309: 00 00       BRK #$00   (Monitor IRQ_BRK backs up PC by 2 -> $0309)
    aim65.write_mem(0x000300, bytes.fromhex("A9 5A A2 11 A0 22 8D 00 04 00 00"))

    aim65.send("C00")
    aim65.expect("<")
    aim65.send("P30")
    aim65.expect("<")
    aim65.send("*0300\r")
    aim65.expect("<")

    aim65.send_command("G/", append_cr=False)

    # Verify memory side effect and captured 65C816 registers
    assert aim65.read_mem(0x000400, 1) == b"\x5A"
    regs = aim65.send_command("R", append_cr=False)
    assert "00:0309" in regs
    assert " 005A 0011 0022 " in regs
    assert " 00\r\n<" in regs


def test_execute_emulation_mode_program_and_brk_capture(aim65) -> None:
    aim65.boot()

    # Load 6502 Emulation-mode machine code at $00:0320:
    #   $0320: A9 A5       LDA #$A5
    #   $0322: 85 20       STA $20
    #   $0324: 00 00       BRK        (Monitor IRQ_BRK backs up PC by 2 -> $0324)
    aim65.write_mem(0x000320, bytes.fromhex("A9 A5 85 20 00 00"))

    aim65.send("C01")
    aim65.expect("<")
    aim65.send("*0320\r")
    aim65.expect("<")

    aim65.send_command("G/", append_cr=False)

    assert aim65.read_mem(0x000020, 1) == b"\xA5"
    regs = aim65.send_command("R", append_cr=False)
    assert "00:0324" in regs
    assert " 00A5 " in regs
    assert " 01\r\n<" in regs
