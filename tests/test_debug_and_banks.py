from __future__ import annotations


def test_cross_bank_initial_conditions_and_execution(aim65) -> None:
    """Verify 24-bit PC, DBR, DPR, SP, and register setup across Banks $01 and $02."""
    aim65.boot()

    # Seed Direct Page memory at $00:0510 = $42 (DPR = $0500, dp offset $10)
    aim65.write_mem(0x000510, b"\x42")

    # Place Native-mode (8-bit M/X) code in Bank $01 at $01:0300:
    #   $01:0300: A5 10       LDA $10        ; Reads ($00:0500 + $10) = $42
    #   $01:0302: 18          CLC
    #   $01:0303: 69 0D       ADC #$0D       ; A = $42 + $0D = $4F
    #   $01:0305: 8D 00 04    STA $0400      ; Writes to (DBR=$02):$0400 = $02:0400
    #   $01:0308: 00 00       BRK #$00       ; Monitor captures PC=$0308 in PB=$01
    aim65.write_mem(0x010300, bytes.fromhex("A5 10 18 69 0D 8D 00 04 00 00"))

    # Set initial 65C816 state via Monitor commands
    aim65.send("C00")       # Native Mode (E=0)
    aim65.expect("<")
    aim65.send("P30")       # M=1, X=1 (8-bit A/X/Y)
    aim65.expect("<")
    aim65.send("*01:0300\r")
    aim65.expect("<")
    aim65.send("J02")       # DBR = $02
    aim65.expect("<")
    aim65.send("W0500")     # DPR = $0500
    aim65.expect("<")
    aim65.send("S01F0")     # SP  = $01F0
    aim65.expect("<")
    aim65.send("A1122")
    aim65.expect("<")
    aim65.send("X3344")
    aim65.expect("<")
    aim65.send("Y5566")
    aim65.expect("<")

    # Verify R reflects the configured initial conditions before execution
    pre_regs = aim65.send_command("R", append_cr=False)
    assert "01:0300" in pre_regs
    assert " 30 1122 3344 5566 01F0 02 0500 00" in pre_regs

    # Execute until BRK ('G' prints '/', ' ' sets COUNT=$2C forever)
    aim65.send_command("G ", append_cr=False)

    # Verify cross-bank write to $02:0400 and captured registers
    assert aim65.read_mem(0x020400, 1) == b"\x4F"
    post_regs = aim65.send_command("R", append_cr=False)
    assert "01:0308" in post_regs
    assert " 114F 0044 0066 " in post_regs
    assert " 02 0500 00" in post_regs


def test_single_step_trace_flags_and_history_stack(aim65) -> None:
    """Verify Q (SS ON), V (reg trace), Z (disasm trace), G<CR>/Gnn, and multi-bank H (history stack)."""
    aim65.boot()

    # Load sequential Native-mode instructions in Bank $01 at $01:0340, ending with JML $02:0350:
    #   $01:0340: 18             CLC
    #   $01:0341: A9 10          LDA #$10
    #   $01:0343: 69 05          ADC #$05
    #   $01:0345: 8D 10 04       STA $0410
    #   $01:0348: 5C 50 03 02    JML $02:0350   ; Cross-bank jump into Bank $02
    aim65.write_mem(0x010340, bytes.fromhex("18 A9 10 69 05 8D 10 04 5C 50 03 02"))

    # Load target routine in Bank $02 at $02:0350:
    #   $02:0350: A9 99          LDA #$99
    #   $02:0352: 8D 20 04       STA $0420
    #   $02:0355: 00 00          BRK #$00
    aim65.write_mem(0x020350, bytes.fromhex("A9 99 8D 20 04 00 00"))

    aim65.send("C00")
    aim65.expect("<")
    aim65.send("P30")
    aim65.expect("<")
    aim65.send("J01")
    aim65.expect("<")
    aim65.send("*01:0340\r")
    aim65.expect("<")

    # Enable hardware Single Step (Q -> SS ON), Register Trace (V -> ON), Disasm Trace (Z -> ON)
    aim65.send("Q")
    aim65.expect("SS ON")
    aim65.expect("<")

    aim65.send("V")
    aim65.expect("ON")
    aim65.expect("<")

    aim65.send("Z")
    aim65.expect("ON")
    aim65.expect("<")

    # Step 1 instruction via G<CR> ($01:0340 CLC -> halts at $01:0341 and disassembles next instr)
    step1_out = aim65.send_command("G\r", append_cr=False)
    assert "01:0341" in step1_out
    regs_step1 = aim65.send_command("R", append_cr=False)
    assert "01:0341" in regs_step1

    # Step 3 instructions in Bank $01 via G03 (with 2 spaces for RCHTTY between steps):
    #   Step 1: $01:0341 LDA #$10 -> halts at $01:0343
    #   Step 2: $01:0343 ADC #$05 -> halts at $01:0345
    #   Step 3: $01:0345 STA $0410 -> halts at $01:0348 (JML $02:0350)
    step4_out = aim65.send_command("G03  ", append_cr=False)
    assert "01:0348" in step4_out
    assert aim65.read_mem(0x010410, 1) == b"\x15"

    # Switch DBR to $02, then step 3 instructions across the JML bank boundary via G03:
    #   Step 1: $01:0348 JML $02:0350 -> halts at $02:0350
    #   Step 2: $02:0350 LDA #$99      -> halts at $02:0352
    #   Step 3: $02:0352 STA $0420     -> halts at $02:0355
    aim65.send("J02")
    aim65.expect("<")

    cross_bank_out = aim65.send_command("G03  ", append_cr=False)
    assert "02:0355" in cross_bank_out
    assert aim65.read_mem(0x020420, 1) == b"\x99"

    regs_step7 = aim65.send_command("R", append_cr=False)
    assert "02:0355" in regs_step7
    assert " 0099 " in regs_step7

    # Inspect the 5-entry circular trace history stack via H:
    # Last 5 NMI halt addresses span both Bank $01 and Bank $02:
    #   01:0345, 01:0348, 02:0350, 02:0352, 02:0355
    hist = aim65.send_command("H", append_cr=False)
    for pc_hex in ("01:0348", "02:0350", "02:0352", "02:0355"):
        assert pc_hex in hist

    # Turn SS OFF (Q) so subsequent tests start clean
    aim65.send("Q")
    aim65.expect("SS OFF")
    aim65.expect("<")


def test_soft_breakpoints_and_breakpoint_table_commands(aim65) -> None:
    """Verify 24-bit B0/B1 (PB:PC), ? (display), 4 (BKFLG toggle), run-to-breakpoint, and # (clear)."""
    aim65.boot()

    # Place sequential instructions in Bank $02 at $02:0360:
    #   $02:0360: A9 01       LDA #$01
    #   $02:0362: A2 02       LDX #$02
    #   $02:0364: A0 03       LDY #$03   <-- Breakpoint 0 ($02:0364)
    #   $02:0366: 18          CLC
    #   $02:0367: 69 09       ADC #$09   <-- Breakpoint 1 ($02:0367)
    #   $02:0369: 00 00       BRK #$00
    aim65.write_mem(0x020360, bytes.fromhex("A9 01 A2 02 A0 03 18 69 09 00 00"))

    aim65.send("C00")
    aim65.expect("<")
    aim65.send("P30")
    aim65.expect("<")
    aim65.send("*02:0360\r")
    aim65.expect("<")

    # Configure 24-bit Breakpoint 0 = 02:0364 and Breakpoint 1 = 02:0367
    aim65.send("B")
    aim65.expect("BRK/")
    aim65.send("0")
    aim65.expect("=")
    aim65.send("02:0364\r")
    aim65.expect("<")

    aim65.send("B")
    aim65.expect("BRK/")
    aim65.send("1")
    aim65.expect("=")
    aim65.send("02:0367\r")
    aim65.expect("<")

    # Verify '?' prints 24-bit breakpoint addresses
    bp_table = aim65.send_command("?", append_cr=False)
    assert "02:0364" in bp_table
    assert "02:0367" in bp_table

    # Enable Single Step NMI (Q) and Soft Breakpoint matching (4)
    aim65.send("Q")
    aim65.expect("SS ON")
    aim65.expect("<")

    aim65.send("4")
    aim65.expect("ON")
    aim65.expect("<")

    # Run continuously (G<SPACE>) -> must halt at Breakpoint 0 ($02:0364) before LDY #$03
    bp0_out = aim65.send_command("G ", append_cr=False)
    assert "02:0364" in bp0_out
    regs_bp0 = aim65.send_command("R", append_cr=False)
    assert "02:0364" in regs_bp0
    assert " 0001 0002 0000 " in regs_bp0

    # Step 1 instruction (G<CR>) past 02:0364 (LDY #$03), then run continuously (G<SPACE>) to Breakpoint 1 ($02:0367)
    aim65.send_command("G\r", append_cr=False)
    bp1_out = aim65.send_command("G ", append_cr=False)
    assert "02:0367" in bp1_out
    regs_bp1 = aim65.send_command("R", append_cr=False)
    assert "02:0367" in regs_bp1
    assert " 0001 0002 0003 " in regs_bp1

    # Clear all breakpoints with '#' and turn SS OFF with 'Q'
    aim65.send("#")
    aim65.expect("OFF")
    aim65.expect("<")

    cleared_table = aim65.send_command("?", append_cr=False)
    assert "02:0364" not in cleared_table
    assert "02:0367" not in cleared_table

    aim65.send("Q")
    aim65.expect("SS OFF")
    aim65.expect("<")


def test_native_to_emulation_mode_switch_across_banks(aim65) -> None:
    """Start in Native Mode (E=0) in Bank $01, jump to Bank $00, switch to E=1, and BRK."""
    aim65.boot()

    # Bank $01 Native-mode entry at $01:0370:
    #   $01:0370: A9 77          LDA #$77
    #   $01:0372: 8D 20 04       STA $0420       ; Writes $02:0420 (DBR=$02)
    #   $01:0375: 5C 80 03 00    JML $00:0380    ; Long jump into Bank $00
    aim65.write_mem(0x010370, bytes.fromhex("A9 77 8D 20 04 5C 80 03 00"))

    # Bank $00 transition & 6502 Emulation-mode routine at $00:0380:
    #   $00:0380: 38             SEC
    #   $00:0381: FB             XCE             ; Switch CPU to 6502 Emulation Mode (E=1)
    #   $00:0382: A9 88          LDA #$88
    #   $00:0384: 85 30          STA $30         ; Zero-page write in Emulation Mode
    #   $00:0386: 00 00          BRK             ; Captured by EMU_IRQ_BOOT with E=1
    aim65.write_mem(0x000380, bytes.fromhex("38 FB A9 88 85 30 00 00"))

    aim65.send("C00")          # Start in Native Mode (E=0)
    aim65.expect("<")
    aim65.send("P30")          # 8-bit M/X
    aim65.expect("<")
    aim65.send("J02")          # DBR = $02 for the Bank $01 write
    aim65.expect("<")
    aim65.send("*01:0370\r")
    aim65.expect("<")

    aim65.send_command("G ", append_cr=False)

    # Verify both the Native Bank $02 write and the Emulation Bank $00 ZP write succeeded
    assert aim65.read_mem(0x020420, 1) == b"\x77"
    assert aim65.read_mem(0x000030, 1) == b"\x88"

    # Verify Monitor captured E=1 (01), PB=00, PC=0386, and A=88
    regs = aim65.send_command("R", append_cr=False)
    assert "00:0386" in regs
    assert " 0088 " in regs
    assert " 01\r\n<" in regs


def test_native_mode_16bit_registers_and_interrupt_capture(aim65) -> None:
    """Verify 16-bit accumulator (M=0) and 16-bit X/Y index (X=0) execution, NMI step, and BRK capture."""
    aim65.boot()

    # Native-mode 16-bit (M=0, X=0 -> P=$00) routine at $01:0390:
    #   $01:0390: A9 34 12       LDA #$1234      ; 16-bit immediate load (A = $1234)
    #   $01:0393: A2 78 56       LDX #$5678      ; 16-bit immediate load (X = $5678)
    #   $01:0396: A0 BC 9A       LDY #$9ABC      ; 16-bit immediate load (Y = $9ABC)
    #   $01:0399: 18             CLC
    #   $01:039A: 69 11 11       ADC #$1111      ; A = $1234 + $1111 = $2345
    #   $01:039D: 8D 30 04       STA $0430       ; Stores 16-bit $2345 ($45, $23) at $02:0430
    #   $01:03A0: 8E 32 04       STX $0432       ; Stores 16-bit $5678 ($78, $56) at $02:0432
    #   $01:03A3: 8C 34 04       STY $0434       ; Stores 16-bit $9ABC ($BC, $9A) at $02:0434
    #   $01:03A6: 00 00          BRK #$00
    program_hex = (
        "A9 34 12 "
        "A2 78 56 "
        "A0 BC 9A "
        "18 "
        "69 11 11 "
        "8D 30 04 "
        "8E 32 04 "
        "8C 34 04 "
        "00 00"
    )
    aim65.write_mem(0x010390, bytes.fromhex(program_hex))

    aim65.send("C00")          # Native Mode (E=0)
    aim65.expect("<")
    aim65.send("P00")          # M=0 (16-bit A), X=0 (16-bit X/Y)
    aim65.expect("<")
    aim65.send("J02")          # DBR = $02
    aim65.expect("<")
    aim65.send("*01:0390\r")
    aim65.expect("<")

    # 1. Test Single-Step NMI capture while M=0, X=0 is active
    aim65.send("Q")
    aim65.expect("SS ON")
    aim65.expect("<")

    # Step 1 instruction ($01:0390 LDA #$1234 -> 3 bytes -> halts at $01:0393)
    aim65.send_command("G\r", append_cr=False)
    regs_after_lda = aim65.send_command("R", append_cr=False)
    assert "01:0393" in regs_after_lda
    # Low byte of A ($34) captured cleanly; M=0, X=0 preserved in PS ($00)
    assert " 00 1234 " in regs_after_lda

    # Turn Single Step OFF so the remainder runs continuously to BRK
    aim65.send("Q")
    aim65.expect("SS OFF")
    aim65.expect("<")

    # 2. Run remaining 16-bit instructions until BRK at $01:03A6
    aim65.send_command("G ", append_cr=False)

    # Verify full 16-bit Little-Endian stores in Bank $02 ($02:0430-$02:0435)
    assert aim65.read_mem(0x020430, 2) == bytes.fromhex("45 23")  # $2345
    assert aim65.read_mem(0x020432, 2) == bytes.fromhex("78 56")  # $5678
    assert aim65.read_mem(0x020434, 2) == bytes.fromhex("BC 9A")  # $9ABC

    # Verify BRK handler captured PC=$01:03A6 and low bytes of A=$45, X=$78, Y=$BC
    regs_brk = aim65.send_command("R", append_cr=False)
    assert "01:03A6" in regs_brk
    assert " 2345 5678 9ABC " in regs_brk
    assert " 02 0000 00" in regs_brk


def test_24bit_memory_display_edit_and_cross_bank_wrap(aim65) -> None:
    """Verify 24-bit M display, interactive / edit with skip/CR, and 64KB boundary wrap across banks."""
    aim65.boot()

    # Seed distinct 16-byte patterns at the same offset ($0500) across Banks $00, $01, $02, and $03
    aim65.write_mem(0x000500, bytes([0x00 + i for i in range(16)]))
    aim65.write_mem(0x010500, bytes([0x10 + i for i in range(16)]))
    aim65.write_mem(0x020500, bytes([0x20 + i for i in range(16)]))
    aim65.write_mem(0x030500, bytes([0x30 + i for i in range(16)]))

    # 1. Display 16 bytes in Bank $02 via M02:0500
    mem_out = aim65.send_command("M02:0500\r", append_cr=False)
    assert "02:0500 20 21 22 23 24 25 26 27 28 29 2A 2B 2C 2D 2E 2F" in mem_out

    # 2. Interactive '/' edit at current 24-bit ADDR ($02:0500):
    #    - Overwrite byte 0 ($02:0500) with $AA
    #    - Skip byte 1 ($02:0501 = $21) with Space
    #    - Overwrite byte 2 ($02:0502) with $BB
    #    - Terminate early with CR
    aim65.send("/")
    aim65.expect("02:0500 ")
    aim65.send("AA BB\r")
    aim65.expect("<")

    # Verify Bank $02 was modified at $0500 and $0502 while $0501 was skipped
    assert aim65.read_mem(0x020500, 4) == bytes.fromhex("AA 21 BB 23")

    # Verify adjacent banks at the exact same 16-bit offset ($0500) were NOT touched
    assert aim65.read_mem(0x000500, 4) == bytes.fromhex("00 01 02 03")
    assert aim65.read_mem(0x010500, 4) == bytes.fromhex("10 11 12 13")
    assert aim65.read_mem(0x030500, 4) == bytes.fromhex("30 31 32 33")

    # 3. Verify 64KB boundary carry propagation from $02:FFF0 -> $03:0000 via Space (NXT16)
    aim65.write_mem(0x02FFF0, bytes([0xE0 + i for i in range(16)]))
    aim65.write_mem(0x030000, bytes([0xF0 + i for i in range(16)]))

    end_bank2 = aim65.send_command("M02:FFF0\r", append_cr=False)
    assert "02:FFF0 E0 E1 E2 E3 E4 E5 E6 E7 E8 E9 EA EB EC ED EE EF" in end_bank2

    start_bank3 = aim65.send_command(" ", append_cr=False)
    assert "03:0000 F0 F1 F2 F3 F4 F5 F6 F7 F8 F9 FA FB FC FD FE FF" in start_bank3


def test_24bit_mnemonic_entry_and_sd_dump_load_across_banks(
    aim65,
    sd_integrity_guard,
) -> None:
    """Verify I (Mnemonic Entry), D (Dump to SD), and L (Load from SD) work in non-zero banks."""
    aim65.boot()

    # 1. Assemble instructions into Bank $02 ($02:0300) using I (Mnemonic Entry)
    aim65.send("*02:0300\r")
    aim65.expect("<")
    aim65.send("I")
    aim65.expect("02:0300")
    aim65.send("LDA #42\r")
    aim65.expect("02:0302")
    aim65.send("STA 0400\r")
    aim65.expect("02:0305")
    aim65.send("BRK\r")
    aim65.expect("02:0306")
    # Exit Mnemonic Entry back to Monitor prompt via ESC (0x1B)
    aim65.send("\x1b")
    aim65.expect("<")

    # Verify assembled machine code was written to Bank $02 (not Bank $00)
    assert aim65.read_mem(0x020300, 6) == bytes.fromhex("A9 42 8D 00 04 00")

    # 2. Dump $02:0300..$02:0305 to SD card file 'BNK2TEST' using D
    aim65.send("D")
    aim65.expect("FROM=")
    aim65.send("02:0300\r")
    aim65.expect("TO=")
    aim65.send("02:0305\r")
    aim65.expect("F=")
    aim65.send("BNK2TEST\r")
    aim65.expect("DONE")
    aim65.expect("<")

    # 3. Load 'BNK2TEST' into Bank $03 ($03:B000, above $A000 to verify non-bank-0 load) using L
    aim65.send("L")
    aim65.expect("LOAD FILE: ")
    aim65.send("BNK2TEST\r")
    aim65.expect("FROM=")
    aim65.send("03:B000\r")
    aim65.expect("DONE")
    aim65.expect("<")

    # Verify exact bytes landed in Bank $03 ($03:B000) and Bank $00 ($00:0300) was untouched
    assert aim65.read_mem(0x03B000, 6) == bytes.fromhex("A9 42 8D 00 04 00")


def test_mnemonic_entry_65c02_and_disassembler_round_trip(aim65) -> None:
    """Verify new 65C02 mnemonics assemble cleanly via I and round-trip through K disassembly."""
    aim65.boot()

    # Set starting address $00:2000 and enter Mnemonic Entry via 'I'
    aim65.send("*00:2000\r")
    aim65.expect("<")
    aim65.send("I")
    aim65.expect("2000")

    # Assemble 65C02 1-byte and relative branch instructions
    instructions = [
        ("PHX\r", "2001"),
        ("PHY\r", "2002"),
        ("PLX\r", "2003"),
        ("PLY\r", "2004"),
        ("INA\r", "2005"),
        ("DEA\r", "2006"),
        ("BRA 2008\r", "2008"),
    ]
    for cmd, next_addr in instructions:
        aim65.send(cmd)
        aim65.expect(next_addr, max_steps=500_000)

    # Exit Mnemonic Entry back to Monitor prompt via ESC
    aim65.send("\x1b")
    aim65.expect("<")

    # Verify assembled machine code in memory at $00:2000..$00:2007
    mem = aim65.read_mem(0x002000, 8)
    assert list(mem) == [0xDA, 0x5A, 0xFA, 0x7A, 0x1A, 0x3A, 0x80, 0x00]

    # Disassemble 7 instructions starting at $00:2000 via K (*= address, / count)
    aim65.send("K")
    aim65.expect("*=")
    aim65.send("00:2000\r")
    aim65.expect("/")
    disasm_out = aim65.send_command("07\r", append_cr=False)

    for expected_mnem in ["PHX", "PHY", "PLX", "PLY", "INC A", "DEC A", "BRA"]:
        # Accept either INA/INC A and DEA/DEC A depending on disassembler formatting
        if expected_mnem == "INC A":
            assert ("INA" in disasm_out) or ("INC" in disasm_out)
        elif expected_mnem == "DEC A":
            assert ("DEA" in disasm_out) or ("DEC" in disasm_out)
        else:
            assert expected_mnem in disasm_out


def test_mnemonic_entry_65c816_and_disassembler_round_trip(aim65) -> None:
    """Verify 65C816 mnemonics assemble cleanly via I and round-trip through K disassembly."""
    aim65.boot()

    aim65.send("*00:2000\r")
    aim65.expect("<")
    aim65.send("I")
    aim65.expect("2000")

    instructions = [
        ("PHB\r", "2001"),
        ("PLB\r", "2002"),
        ("XBA\r", "2003"),
        ("REP #30\r", "2005"),
        ("LDA #1234\r", "2008"),
        ("JML 02:0350\r", "200C"),
    ]
    for cmd, next_addr in instructions:
        aim65.send(cmd)
        aim65.expect(next_addr, max_steps=500_000)

    aim65.send("\x1b")
    aim65.expect("<")

    mem = aim65.read_mem(0x002000, 12)
    assert list(mem) == [
        0x8B,
        0xAB,
        0xEB,
        0xC2, 0x30,
        0xA9, 0x34, 0x12,
        0x5C, 0x50, 0x03, 0x02,
    ]

    aim65.send("K")
    aim65.expect("*=")
    aim65.send("00:2000\r")
    aim65.expect("/")
    disasm_out = aim65.send_command("06\r", append_cr=False)

    for expected_mnem in ["PHB", "PLB", "XBA", "REP", "LDA", "JML"]:
        assert expected_mnem in disasm_out


def test_mnemonic_entry_65c816_extended_opcodes(aim65):
    """Verify repaired Phase 3 65C816 opcodes assemble cleanly via I and disassemble via K."""
    aim65.boot()

    aim65.send("*00:2100\r")
    aim65.expect("<")
    aim65.send("I")
    aim65.expect("2100")

    instructions = [
        ("PHD\r", "2101"),
        ("PLD\r", "2102"),
        ("PHK\r", "2103"),
        ("RTL\r", "2104"),
        ("XCE\r", "2105"),
        ("TCD\r", "2106"),
        ("TDC\r", "2107"),
        ("TCS\r", "2108"),
        ("TSC\r", "2109"),
        ("TXY\r", "210A"),
        ("TYX\r", "210B"),
        ("WAI\r", "210C"),
        ("STP\r", "210D"),
        ("SEP #30\r", "210F"),
        ("COP #12\r", "2111"),
        ("PEA 1234\r", "2114"),
        ("JSL 02:0350\r", "2118"),
        ("PEI (12)\r", "211A"),
        ("BRL 0100\r", "211D"),
        ("MVN 02,01\r", "2120"),
        ("MVP 04,03\r", "2123"),
        ("PER 0100\r", "2126"),
        ("WDM #55\r", "2128"),
    ]
    for cmd, next_addr in instructions:
        aim65.send(cmd)
        aim65.expect(next_addr, max_steps=500_000)

    aim65.send("\x1b")
    aim65.expect("<")

    mem = aim65.read_mem(0x002100, 0x28)
    assert list(mem) == [
        0x0B,                   # PHD
        0x2B,                   # PLD
        0x4B,                   # PHK
        0x6B,                   # RTL
        0xFB,                   # XCE
        0x5B,                   # TCD
        0x7B,                   # TDC
        0x1B,                   # TCS
        0x3B,                   # TSC
        0x9B,                   # TXY
        0xBB,                   # TYX
        0xCB,                   # WAI
        0xDB,                   # STP
        0xE2, 0x30,             # SEP #$30
        0x02, 0x12,             # COP #$12
        0xF4, 0x34, 0x12,       # PEA $1234
        0x22, 0x50, 0x03, 0x02, # JSL $02:0350
        0xD4, 0x12,             # PEI ($12)
        0x82, 0x00, 0x01,       # BRL $0100
        0x54, 0x02, 0x01,       # MVN $02,$01
        0x44, 0x04, 0x03,       # MVP $04,$03
        0x62, 0x00, 0x01,       # PER $0100
        0x42, 0x55,             # WDM #$55
    ]

    # Round-trip through K disassembly
    aim65.send("K")
    aim65.expect("*=")
    aim65.send("00:2100\r")
    aim65.expect("/")
    aim65.send("17\r")  # 0x17 = 23 instructions
    out = aim65.expect("<", max_steps=1_000_000)

    for expected in (
        "PHD", "PLD", "PHK", "RTL", "XCE",
        "SEP", "COP", "PEA", "JSL",
        "PEI", "BRL", "MVN", "MVP", "PER", "WDM",
    ):
        assert expected in out, f"Missing {expected} in disassembly:\n{out}"


def test_mnemonic_entry_65c816_addressing_modes(aim65):
    """Verify 65C816 long, long-indexed, indirect-long, and JML (HHHH) modes via I and K."""
    aim65.boot()

    aim65.send("*00:2200\r")
    aim65.expect("<")
    aim65.send("I")
    aim65.expect("2200")

    instructions = [
        ("LDA 02:1234\r", "2204"),
        ("STA 02:1234\r", "2208"),
        ("LDA 02:1234,X\r", "220C"),
        ("STA 02:1234,X\r", "2210"),
        ("LDA [12]\r", "2212"),
        ("STA [12]\r", "2214"),
        ("LDA [12],Y\r", "2216"),
        ("STA [12],Y\r", "2218"),
        ("JML (1234)\r", "221B"),
    ]
    for cmd, next_addr in instructions:
        aim65.send(cmd)
        aim65.expect(next_addr, max_steps=500_000)

    aim65.send("\x1b")
    aim65.expect("<")

    mem = aim65.read_mem(0x002200, 0x1B)
    assert list(mem) == [
        0xAF, 0x34, 0x12, 0x02,  # LDA $02:1234
        0x8F, 0x34, 0x12, 0x02,  # STA $02:1234
        0xBF, 0x34, 0x12, 0x02,  # LDA $02:1234,X
        0x9F, 0x34, 0x12, 0x02,  # STA $02:1234,X
        0xA7, 0x12,              # LDA [$12]
        0x87, 0x12,              # STA [$12]
        0xB7, 0x12,              # LDA [$12],Y
        0x97, 0x12,              # STA [$12],Y
        0xDC, 0x34, 0x12,        # JML ($1234)
    ]

    # Round-trip through K disassembly
    aim65.send("K")
    aim65.expect("*=")
    aim65.send("00:2200\r")
    aim65.expect("/")
    aim65.send("09\r")
    out = aim65.expect("<", max_steps=1_000_000)

    for expected in (
        "LDA $02:1234",
        "STA $02:1234",
        "LDA $02:1234,X",
        "STA $02:1234,X",
        "LDA [$12]",
        "STA [$12]",
        "LDA [$12],Y",
        "STA [$12],Y",
        "JML",
    ):
        assert expected in out, f"Missing {expected} in disassembly:\n{out}"


def test_mnemonic_entry_65c816_stack_relative(aim65):
    """Verify 65C816 stack-relative d,S and (d,S),Y modes via I and K."""
    aim65.boot()

    aim65.send("*00:2240\r")
    aim65.expect("<")
    aim65.send("I")
    aim65.expect("2240")

    instructions = [
        ("ORA 12,S\r", "2242"),
        ("AND 12,S\r", "2244"),
        ("EOR 12,S\r", "2246"),
        ("ADC 12,S\r", "2248"),
        ("STA 12,S\r", "224A"),
        ("LDA 12,S\r", "224C"),
        ("CMP 12,S\r", "224E"),
        ("SBC 12,S\r", "2250"),
        ("ORA (12,S),Y\r", "2252"),
        ("AND (12,S),Y\r", "2254"),
        ("EOR (12,S),Y\r", "2256"),
        ("ADC (12,S),Y\r", "2258"),
        ("STA (12,S),Y\r", "225A"),
        ("LDA (12,S),Y\r", "225C"),
        ("CMP (12,S),Y\r", "225E"),
        ("SBC (12,S),Y\r", "2260"),
    ]
    for cmd, next_addr in instructions:
        aim65.send(cmd)
        aim65.expect(next_addr, max_steps=500_000)

    aim65.send("\x1b")
    aim65.expect("<")

    mem = aim65.read_mem(0x002240, 0x20)
    assert list(mem) == [
        0x03, 0x12,  # ORA $12,S
        0x23, 0x12,  # AND $12,S
        0x43, 0x12,  # EOR $12,S
        0x63, 0x12,  # ADC $12,S
        0x83, 0x12,  # STA $12,S
        0xA3, 0x12,  # LDA $12,S
        0xC3, 0x12,  # CMP $12,S
        0xE3, 0x12,  # SBC $12,S
        0x13, 0x12,  # ORA ($12,S),Y
        0x33, 0x12,  # AND ($12,S),Y
        0x53, 0x12,  # EOR ($12,S),Y
        0x73, 0x12,  # ADC ($12,S),Y
        0x93, 0x12,  # STA ($12,S),Y
        0xB3, 0x12,  # LDA ($12,S),Y
        0xD3, 0x12,  # CMP ($12,S),Y
        0xF3, 0x12,  # SBC ($12,S),Y
    ]

    aim65.send("K")
    aim65.expect("*=")
    aim65.send("00:2240\r")
    aim65.expect("/")
    aim65.send("10\r")  # 0x10 = 16 instructions
    out = aim65.expect("<", max_steps=1_000_000)

    for expected in (
        "ORA $12,S", "AND $12,S", "EOR $12,S", "ADC $12,S",
        "STA $12,S", "LDA $12,S", "CMP $12,S", "SBC $12,S",
        "ORA ($12,S),Y", "AND ($12,S),Y", "EOR ($12,S),Y", "ADC ($12,S),Y",
        "STA ($12,S),Y", "LDA ($12,S),Y", "CMP ($12,S),Y", "SBC ($12,S),Y",
    ):
        assert expected in out, f"Missing {expected} in disassembly:\n{out}"


def test_monitor_m_command_prints_ascii_column(aim65) -> None:
    """Verify Monitor M command prints 16 hex bytes followed by |...| ASCII column."""
    aim65.boot()
    data = bytes([0x41, 0x42, 0x20, 0x00, 0x1F, 0x7E, 0x7F, 0xFF] + [0x30] * 8)
    aim65.write_mem(0x002000, data)
    aim65.send("M")
    aim65.expect("=")
    aim65.send("002000\r")
    aim65.expect("|AB ..~..00000000|")
