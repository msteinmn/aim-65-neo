from __future__ import annotations


def test_cold_boot_banner_and_default_registers(aim65) -> None:
    banner = aim65.boot()
    assert "ROCKWELL AIM 65" in banner

    regs = aim65.send_command("R", append_cr=False)
    assert "PB:**** PS AAAA XXXX YYYY SSSS DB DPPP EE" in regs
    assert "00:0000 00 0000 0000 0000 01FF 00 0000 00" in regs


def test_modify_all_65c816_registers_native_mode(aim65) -> None:
    aim65.boot()

    # '*' accepts xx:xxxx, xxxx, or xxx
    aim65.send("*01:2345\r")
    aim65.expect("<")

    # Set P, A, X, Y (each reads 2 hex digits after '=' and returns to '<')
    aim65.send("P30")
    aim65.expect("<")
    aim65.send("A1234")
    aim65.expect("<")
    aim65.send("X5678")
    aim65.expect("<")
    aim65.send("Y9ABC")
    aim65.expect("<")

    # Set 16-bit SP -> 02FE, 8-bit DBR -> 03, 16-bit DPR -> 0400
    aim65.send("S02FE")
    aim65.expect("<")
    aim65.send("J03")
    aim65.expect("<")
    aim65.send("W0400")
    aim65.expect("<")

    regs = aim65.send_command("R", append_cr=False)
    assert "01:2345 30 1234 5678 9ABC 02FE 03 0400 00" in regs


def test_emulation_mode_enforces_stack_page1_and_bank0(aim65) -> None:
    aim65.boot()

    aim65.send("*02:4567\r")
    aim65.expect("<")
    aim65.send("S03AA")
    aim65.expect("<")

    # Switching C -> 01 (Emulation Mode) must clamp PBR -> 00 and SH -> 01
    aim65.send("C01")
    aim65.expect("<")

    regs = aim65.send_command("R", append_cr=False)
    assert "00:4567" in regs
    assert "01AA" in regs
    assert " 01\r\n<" in regs
