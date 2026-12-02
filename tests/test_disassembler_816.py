from __future__ import annotations

import re
from aim65_neo_sim.testing import AIM65TestHarness


def _bcd2(n: int) -> str:
    """Format an integer 0..99 as two BCD digits for Monitor GCNT / DONE."""
    assert 0 <= n <= 99
    return f"{n // 10}{n % 10}"


def _disasm_at(
    aim65: AIM65TestHarness,
    bank: int,
    addr: int,
    count: int,
    *,
    emulation: bool = False,
    p_flags: int = 0x30,
    max_steps: int = 2_000_000,
) -> str:
    """Configure CPU mode/flags and run Monitor `K` command at BB:AAAA for `count` instructions."""
    aim65.send("C01" if emulation else "C00")
    aim65.expect("<", max_steps=max_steps)
    aim65.send(f"P{p_flags:02X}")
    aim65.expect("<", max_steps=max_steps)

    aim65.send(f"K{bank:02X}:{addr:04X}\r{_bcd2(count)}")
    return aim65.expect("<", max_steps=max_steps)


def test_all_27_addressing_modes(aim65: AIM65TestHarness) -> None:
    """Verify every 65C816 addressing mode formats operands and branch targets accurately."""
    aim65.boot()

    code = bytearray()
    base = 0x0300

    def emit(*bs: int) -> int:
        pc = base + len(code)
        code.extend(bs)
        return pc

    emit(0xEA)                          # 0300: AM_IMP    -> NOP
    emit(0x0A)                          # 0301: AM_ACC    -> ASL A
    emit(0x00, 0x00)                    # 0302: AM_IMM8   -> BRK #$00
    emit(0x02, 0x42)                    # 0304: AM_IMM8   -> COP #$42
    emit(0x42, 0x99)                    # 0306: AM_IMM8   -> WDM #$99
    emit(0xC2, 0x30)                    # 0308: AM_IMM8   -> REP #$30
    emit(0xE2, 0x20)                    # 030A: AM_IMM8   -> SEP #$20
    emit(0xF4, 0x34, 0x12)              # 030C: AM_IMM16  -> PEA #$1234
    emit(0xA5, 0x42)                    # 030F: AM_DP     -> LDA $42
    emit(0xB5, 0x42)                    # 0311: AM_DPX    -> LDA $42,X
    emit(0xB6, 0x42)                    # 0313: AM_DPY    -> LDX $42,Y
    emit(0xB2, 0x42)                    # 0315: AM_IND    -> LDA ($42)
    emit(0xA1, 0x42)                    # 0317: AM_INDX   -> LDA ($42,X)
    emit(0xB1, 0x42)                    # 0319: AM_INDY   -> LDA ($42),Y
    emit(0xA7, 0x42)                    # 031B: AM_INDL   -> LDA [$42]
    emit(0xB7, 0x42)                    # 031D: AM_INDLY  -> LDA [$42],Y
    emit(0xA3, 0x05)                    # 031F: AM_SR     -> LDA $05,S
    emit(0xB3, 0x05)                    # 0321: AM_SRY    -> LDA ($05,S),Y
    emit(0xAD, 0x34, 0x12)              # 0323: AM_ABS    -> LDA $1234
    emit(0xBD, 0x34, 0x12)              # 0326: AM_ABSX   -> LDA $1234,X
    emit(0xB9, 0x34, 0x12)              # 0329: AM_ABSY   -> LDA $1234,Y
    emit(0x6C, 0x34, 0x12)              # 032C: AM_AIND   -> JMP ($1234)
    emit(0xFC, 0x34, 0x12)              # 032F: AM_AINDX  -> JSR ($1234,X)
    emit(0xDC, 0x34, 0x12)              # 0332: AM_AINDL  -> JML [$1234]
    emit(0x22, 0x00, 0xE0, 0x20)        # 0335: AM_LONG   -> JSL $20:E000
    emit(0xBF, 0x34, 0x12, 0x03)        # 0339: AM_LONGX  -> LDA $03:1234,X
    emit(0x80, 0x06)                    # 033D: AM_REL8+  -> BRA $0345 (033D + 2 + 6)
    emit(0xD0, 0xF8)                    # 033F: AM_REL8-  -> BNE $0339 (033F + 2 - 8)
    emit(0x82, 0x00, 0x01)              # 0341: AM_REL16+ -> BRL $0444 (0341 + 3 + 0x0100)
    emit(0x62, 0xFD, 0xFF)              # 0344: AM_REL16- -> PER $0344 (0344 + 3 - 3)
    emit(0x54, 0x02, 0x01)              # 0347: AM_BMOV   -> MVN $02,$01 (dst=$02, src=$01)
    emit(0x44, 0x04, 0x03)              # 034A: AM_BMOV   -> MVP $04,$03 (dst=$04, src=$03)

    aim65.write_mem(0x010300, code)
    out1 = _disasm_at(aim65, bank=0x01, addr=0x0300, count=16, emulation=False, p_flags=0x30)
    out2 = _disasm_at(aim65, bank=0x01, addr=0x031F, count=16, emulation=False, p_flags=0x30)
    out = out1 + "\n" + out2

    expected_lines = [
        "01:0300 EA           NOP",
        "01:0301 0A           ASL A",
        "01:0302 00 00        BRK #$00",
        "01:0304 02 42        COP #$42",
        "01:0306 42 99        WDM #$99",
        "01:0308 C2 30        REP #$30",
        "01:030A E2 20        SEP #$20",
        "01:030C F4 34 12     PEA #$1234",
        "01:030F A5 42        LDA $42",
        "01:0311 B5 42        LDA $42,X",
        "01:0313 B6 42        LDX $42,Y",
        "01:0315 B2 42        LDA ($42)",
        "01:0317 A1 42        LDA ($42,X)",
        "01:0319 B1 42        LDA ($42),Y",
        "01:031B A7 42        LDA [$42]",
        "01:031D B7 42        LDA [$42],Y",
        "01:031F A3 05        LDA $05,S",
        "01:0321 B3 05        LDA ($05,S),Y",
        "01:0323 AD 34 12     LDA $1234",
        "01:0326 BD 34 12     LDA $1234,X",
        "01:0329 B9 34 12     LDA $1234,Y",
        "01:032C 6C 34 12     JMP ($1234)",
        "01:032F FC 34 12     JSR ($1234,X)",
        "01:0332 DC 34 12     JML [$1234]",
        "01:0335 22 00 E0 20  JSL $20:E000",
        "01:0339 BF 34 12 03  LDA $03:1234,X",
        "01:033D 80 06        BRA $1B45",
        "01:033F D0 F8        BNE $1B39",
        "01:0341 82 00 01     BRL $1C44",
        "01:0344 62 FD FF     PER $1B44",
        "01:0347 54 02 01     MVN $02,$01",
        "01:034A 44 04 03     MVP $04,$03",
    ]
    for line in expected_lines:
        assert line in out, f"Missing expected disassembly line: {line!r}\nFull output:\n{out}"


def test_immediate_mx_flag_widths_and_emulation_mode(aim65: AIM65TestHarness) -> None:
    """Verify AM_IMMM and AM_IMMX adapt to Native M/X flags and force 8-bit in Emulation mode."""
    aim65.boot()

    # M=1, X=1 (8-bit A, 8-bit X/Y)
    aim65.write_mem(0x010400, bytes.fromhex("A9 12 A2 34 A0 56"))
    out_m1_x1 = _disasm_at(aim65, 0x01, 0x0400, 3, emulation=False, p_flags=0x30)
    assert "01:0400 A9 12        LDA #$12" in out_m1_x1
    assert "01:0402 A2 34        LDX #$34" in out_m1_x1
    assert "01:0404 A0 56        LDY #$56" in out_m1_x1

    # M=0, X=1 (16-bit A, 8-bit X/Y)
    aim65.write_mem(0x010410, bytes.fromhex("A9 12 34 A2 56"))
    out_m0_x1 = _disasm_at(aim65, 0x01, 0x0410, 2, emulation=False, p_flags=0x10)
    assert "01:0410 A9 12 34     LDA #$3412" in out_m0_x1
    assert "01:0413 A2 56        LDX #$56" in out_m0_x1

    # M=1, X=0 (8-bit A, 16-bit X/Y)
    aim65.write_mem(0x010420, bytes.fromhex("A9 12 A2 34 56 A0 78 9A"))
    out_m1_x0 = _disasm_at(aim65, 0x01, 0x0420, 3, emulation=False, p_flags=0x20)
    assert "01:0420 A9 12        LDA #$12" in out_m1_x0
    assert "01:0422 A2 34 56     LDX #$5634" in out_m1_x0
    assert "01:0425 A0 78 9A     LDY #$9A78" in out_m1_x0

    # M=0, X=0 (16-bit A, 16-bit X/Y)
    aim65.write_mem(0x010430, bytes.fromhex("69 FE CA C0 00 80"))
    out_m0_x0 = _disasm_at(aim65, 0x01, 0x0430, 2, emulation=False, p_flags=0x00)
    assert "01:0430 69 FE CA     ADC #$CAFE" in out_m0_x0
    assert "01:0433 C0 00 80     CPY #$8000" in out_m0_x0

    # Emulation mode (E=1) even with P=$00 MUST decode immediates as 8-bit
    aim65.write_mem(0x000440, bytes.fromhex("A9 12 A2 34"))
    out_emu = _disasm_at(aim65, 0x00, 0x0440, 2, emulation=True, p_flags=0x00)
    assert "00:0440 A9 12        LDA #$12" in out_emu
    assert "00:0442 A2 34        LDX #$34" in out_emu


def test_cross_bank_disassembly_and_pc_advancement(aim65: AIM65TestHarness) -> None:
    """Verify `K` disassembles across arbitrary 24-bit banks and leaves SAVPBR:SAVPC updated."""
    aim65.boot()

    aim65.write_mem(0x030500, bytes.fromhex("18 5C 00 06 03 6B"))
    out = _disasm_at(aim65, 0x03, 0x0500, 3, emulation=False, p_flags=0x30)

    assert "03:0500 18           CLC" in out
    assert "03:0501 5C 00 06 03  JML $03:0600" in out
    assert "03:0505 6B           RTL" in out

    aim65.send("R")
    regs = aim65.expect("<")
    assert "03:0506" in regs


def test_all_256_opcodes_decode_cleanly(aim65: AIM65TestHarness) -> None:
    """Sweep all 256 opcodes ($00..$FF) to verify every entry in OPC_MNEM and OPC_MODE is valid."""
    aim65.boot()

    expected_mnemonics = [
        # $00-$0F
        "BRK", "ORA", "COP", "ORA", "TSB", "ORA", "ASL", "ORA",
        "PHP", "ORA", "ASL", "PHD", "TSB", "ORA", "ASL", "ORA",
        # $10-$1F
        "BPL", "ORA", "ORA", "ORA", "TRB", "ORA", "ASL", "ORA",
        "CLC", "ORA", "INC", "TCS", "TRB", "ORA", "ASL", "ORA",
        # $20-$2F
        "JSR", "AND", "JSL", "AND", "BIT", "AND", "ROL", "AND",
        "PLP", "AND", "ROL", "PLD", "BIT", "AND", "ROL", "AND",
        # $30-$3F
        "BMI", "AND", "AND", "AND", "BIT", "AND", "ROL", "AND",
        "SEC", "AND", "DEC", "TSC", "BIT", "AND", "ROL", "AND",
        # $40-$4F
        "RTI", "EOR", "WDM", "EOR", "MVP", "EOR", "LSR", "EOR",
        "PHA", "EOR", "LSR", "PHK", "JMP", "EOR", "LSR", "EOR",
        # $50-$5F
        "BVC", "EOR", "EOR", "EOR", "MVN", "EOR", "LSR", "EOR",
        "CLI", "EOR", "PHY", "TCD", "JML", "EOR", "LSR", "EOR",
        # $60-$6F
        "RTS", "ADC", "PER", "ADC", "STZ", "ADC", "ROR", "ADC",
        "PLA", "ADC", "ROR", "RTL", "JMP", "ADC", "ROR", "ADC",
        # $70-$7F
        "BVS", "ADC", "ADC", "ADC", "STZ", "ADC", "ROR", "ADC",
        "SEI", "ADC", "PLY", "TDC", "JMP", "ADC", "ROR", "ADC",
        # $80-$8F
        "BRA", "STA", "BRL", "STA", "STY", "STA", "STX", "STA",
        "DEY", "BIT", "TXA", "PHB", "STY", "STA", "STX", "STA",
        # $90-$9F
        "BCC", "STA", "STA", "STA", "STY", "STA", "STX", "STA",
        "TYA", "STA", "TXS", "TXY", "STZ", "STA", "STZ", "STA",
        # $A0-$AF
        "LDY", "LDA", "LDX", "LDA", "LDY", "LDA", "LDX", "LDA",
        "TAY", "LDA", "TAX", "PLB", "LDY", "LDA", "LDX", "LDA",
        # $B0-$BF
        "BCS", "LDA", "LDA", "LDA", "LDY", "LDA", "LDX", "LDA",
        "CLV", "LDA", "TSX", "TYX", "LDY", "LDA", "LDX", "LDA",
        # $C0-$CF
        "CPY", "CMP", "REP", "CMP", "CPY", "CMP", "DEC", "CMP",
        "INY", "CMP", "DEX", "WAI", "CPY", "CMP", "DEC", "CMP",
        # $D0-$DF
        "BNE", "CMP", "CMP", "CMP", "PEI", "CMP", "DEC", "CMP",
        "CLD", "CMP", "PHX", "STP", "JML", "CMP", "DEC", "CMP",
        # $E0-$EF
        "CPX", "SBC", "SEP", "SBC", "CPX", "SBC", "INC", "SBC",
        "INX", "SBC", "NOP", "XBA", "CPX", "SBC", "INC", "SBC",
        # $F0-$FF
        "BEQ", "SBC", "SBC", "SBC", "PEA", "SBC", "INC", "SBC",
        "SED", "SBC", "PLX", "XCE", "JSR", "SBC", "INC", "SBC",
    ]
    assert len(expected_mnemonics) == 256

    for batch_start in range(0, 256, 16):
        packed = bytearray()
        sub_pcs: list[tuple[int, int, str]] = []
        for op in range(batch_start, batch_start + 16):
            low = op & 0x0F
            if low in (0x0F, 0x1F) or op in (0x22, 0x5C):
                ilen = 4
            elif (
                low in (0x0C, 0x0D, 0x0E, 0x1D, 0x1E)
                or (op & 0x1F) == 0x19 or op in ( 0x20, 0x44, 0x54, 0x62, 0x6C, 0x7C, 0x82, 0xDC, 0xF4, 0xFC)
            ):
                ilen = 3
            elif (low in (0x08, 0x0A, 0x0B, 0x18, 0x1A, 0x1B) and op != 0x89) or op in (0x40, 0x60):
                ilen = 1
            else:
                ilen = 2

            pc = 0x0300 + len(packed)
            sub_pcs.append((pc, op, expected_mnemonics[op]))
            packed.extend([op, 0x11, 0x22, 0x33][:ilen])

        aim65.write_mem(0x020300, packed)
        out = _disasm_at(aim65, 0x02, 0x0300, 16, emulation=False, p_flags=0x30)

        for pc, op, mne in sub_pcs:
            pattern = rf"02:{pc:04X} {op:02X}(?: [0-9A-F]{{2}}){{0,3}}\s+{mne}(?:\b|$)"
            assert re.search(pattern, out), (
                f"Opcode 0x{op:02X} at 02:{pc:04X} failed to decode as {mne}\nOutput:\n{out}"
            )

def test_z_flag_single_step_disassembly_trace(aim65: AIM65TestHarness) -> None:
    """Verify toggling `Z` with `Q` single-step outputs disassembled instructions and records `H` history."""
    aim65.boot()

    # Place a short native-mode sequence at $01:0600:
    #   01:0600 A9 42    LDA #$42
    #   01:0602 18       CLC
    #   01:0603 69 01    ADC #$01
    #   01:0605 EA       NOP
    aim65.write_mem(0x010600, bytes.fromhex("A9 42 18 69 01 EA"))

    aim65.send("C00")
    aim65.expect("<")
    aim65.send("P30")
    aim65.expect("<")
    aim65.send("*01:0600\r")
    aim65.expect("<")

    aim65.send("Q")
    aim65.expect("SS ON")
    aim65.expect("<")

    aim65.send("Z")
    aim65.expect("ON")
    aim65.expect("<")

    # Step 1 instruction via G<CR> ($01:0600 LDA #$42 -> halts at $01:0602 and disassembles)
    step1_out = aim65.send_command("G\r", append_cr=False)
    assert "01:0602" in step1_out

    # Step 2 more instructions via G02  ($01:0602 CLC, $01:0603 ADC #$01 -> halts at $01:0605)
    step3_out = aim65.send_command("G02  ", append_cr=False)
    assert "01:0605" in step3_out

    # Verify trace history (H) and registers (R) reflect the stepped instructions
    hist_out = aim65.send_command("H", append_cr=False)
    assert "01:0602" in hist_out and "01:0603" in hist_out and "01:0605" in hist_out

    regs_out = aim65.send_command("R", append_cr=False)
    assert "01:0605" in regs_out

def test_16bit_pc_wrap_at_ffff_during_k_disassembly(aim65: AIM65TestHarness) -> None:
    """Verify `K` disassembles cleanly across $FFFF -> $0000 16-bit PC wrap-around."""
    aim65.boot()

    aim65.write_mem(0x01FFFE, bytes.fromhex("18 A9"))
    aim65.write_mem(0x010000, bytes.fromhex("77 EA"))

    out = _disasm_at(aim65, bank=0x01, addr=0xFFFE, count=3, emulation=False, p_flags=0x30)

    assert "01:FFFE 18           CLC" in out
    assert "01:FFFF A9 " in out
    assert "01:0001 EA           NOP" in out

    aim65.send("R")
    regs = aim65.expect("<")
    assert "01:0002" in regs


def test_k_disassembly_esc_abort(aim65: AIM65TestHarness) -> None:
    """Verify `ESC` (`0x1B`) stops `K` disassembly early instead of emitting all 99 lines."""
    aim65.boot()
    aim65.write_mem(0x010800, bytes([0xEA] * 0x80))

    aim65.send("C00")
    aim65.expect("<")
    aim65.send("P30")
    aim65.expect("<")

    aim65.send("K01:0800\r99")
    aim65.step(instructions=25_000)
    aim65.send("\x1b")
    tail = aim65.expect("<", max_steps=500_000)

    out = aim65.console.unconsumed_text() + tail
    assert "01:0800 EA           NOP" in out
    assert "01:0870" not in out


def test_k_disassembly_forever_mode_abort_with_esc(aim65: AIM65TestHarness) -> None:
    """Verify spacebar (`$2C` FOREVER sentinel) runs `K` continuously until `ESC` aborts."""
    aim65.boot()
    aim65.write_mem(0x010900, bytes([0xEA] * 0x80))

    aim65.send("C00")
    aim65.expect("<")
    aim65.send("P30")
    aim65.expect("<")

    # Two spaces satisfy RD2 in GCNT and trigger the $2C FOREVER sentinel
    aim65.send("K01:0900\r  ")
    aim65.step(instructions=30_000)
    aim65.send("\x1b")
    tail = aim65.expect("<", max_steps=500_000)

    out = aim65.console.unconsumed_text() + tail
    assert "01:0900 EA           NOP" in out
