;=============================================================================
; AIM-65 NEO MONITOR, Rev B, November 2026
;=============================================================================
;
; Target system : AIM-65 NEO, AIM-65 compatible 6502 monitor
; CPU           : WDC 65C816 in 65C02 emulation mode
; Main I/O      : $A800-$A83F, 64B, 65C22 VIA
;                 $A840-$A87F, 64B, Teensy 4.1
;                 $A900-$A9FF, 256B, UART XR16M752 UART with Ports A and B.
;=============================================================================

                #include "AIM-65-Monitor-RevB-equates.h"

        .extern SD_CARD_PRESENT, SD_MEDIA_CHANGED, FAT_MOUNTED
        .extern FAT_FREE_VALID, FAT_WIN_DIRTY, FAT_CUR_DIR_CLUS, FAT_WIN_SEC
                .extern INIT_UART, OUTTTY_B, GETTTY_B, GETTTY, GETKY, KBD_IRQ_CAPTURE_EMU, KBD_IRQ_CAPTURE_NAT
                .extern RTC_READ_REG, RTC_WRITE_REG
                .extern SD_API_OPEN_IN, SD_API_OPEN_OUT, SD_API_APPEND_OUT, SD_API_READ_BYTE
                .extern SD_API_UNLINK, SD_API_RENAME, SD_API_FREE
                .extern SD_API_MKDIR, SD_API_RMDIR, SD_API_CHDIR, SD_API_GETCWD
                .extern SD_API_OPENDIR, SD_API_READDIR, SD_API_SEEK
                .public CALYPSI_WARM_START, CALYPSI_SYS_INFO
                .public CALYPSI_UART_PUTC, CALYPSI_UART_GETC, CALYPSI_UART_POLL
                .public CALYPSI_RTC_GET, CALYPSI_RTC_SET
                .public CALYPSI_SD_OPEN_IN, CALYPSI_SD_OPEN_OUT, CALYPSI_SD_OPEN_APPEND
                .public CALYPSI_SD_READ_BYTE, CALYPSI_SD_WRITE_BYTE
                .public CALYPSI_SD_CLOSE_IN, CALYPSI_SD_CLOSE_OUT
                .public CALYPSI_SD_UNLINK, CALYPSI_SD_RENAME, CALYPSI_SD_FREE
                .public CALYPSI_SD_MKDIR, CALYPSI_SD_RMDIR, CALYPSI_SD_CHDIR, CALYPSI_SD_GETCWD
                .public CALYPSI_SD_OPENDIR, CALYPSI_SD_READDIR, CALYPSI_SD_SEEK, CALYPSI_FLASH_BURN

                .extern CMD_T, CMD_C, I2C_WRITE_BYTE

                .extern LOAD_ENTRY, DUMP_ENTRY, SD_CMD_BUF
                .extern VIEW_DIR_ENTRY, INIT_DISK_ENTRY, SD_CMD_ENTRY, UART_XFER_ENTRY
               .extern FUZIX_AUTO_BOOT_ENTRY

                .extern SD_OPEN_OUT_ENTRY, SD_PUTC_ENTRY, SD_CLOSE_OUT_ENTRY
                .extern SD_OPEN_IN_ENTRY,  SD_GETC_ENTRY, SD_CLOSE_IN_ENTRY
                .extern SD_REOPEN_IN_ENTRY, RTI_RESTORE_MODE
                .extern editor_boot, editor_warm, editor_warm_boot

                .extern LINE_EDIT_ENTRY, LINE_REENTR_ENTRY, MNEENT_ENTRY, DISASM_ENTRY
                .extern editor_mread_rewind, editor_mread_getc

                .public DISASM, REGQ

                .public KEP, QM, REDOUT, MEMERR, PSL, DONE, GCNT, ED_GETC, BSNEW_BASIC
                .public REG1, PCLLD, OUTALL, WRAX
                .public CGPC1, ADDIN, READ_RUB, NXTADD, LDAY, BLANK2, CLR
                .public SADDR, HEX, PACK, WRITAZ, EQUAL, READ, LL, DU13, DU11
                .public COMIN, PROMPT, FROM, TO, WHEREI, WHEREO, RCHTTY

                .public FROM_ENTRY, TO_ENTRY, BLANK, CRLF, CRLF_1, NUMA
                .public OUTPUT, OUTPUT_ENTRY, RD2, PHXY, PLXY
                .public ADDRS1_ENTRY, OUTALL_ENTRY, TOPNO, MREAD, ADDRS1
                .public LL_ENTRY, GETTTY_ENTRY, LL_ENTRY, READ_ENTRY
                .public IRQ_BRK, IRQV3, IRQV3_EMU

                .public WHEREO_ENTRY
                .public WHEREI_ENTRY
                .public INALL_ENTRY
                .public IO_RESET_ENTRY
                .public RSET, NMIV1, IRQV1, LOADTA_SD, OUTCK1_SD, CUREAD_NEO, CRCK, INALL

; ===========================================================================
;  MONITOR COMMAND REFERENCE
; ===========================================================================
;  Single-key commands available at the '>' prompt:
;
;   E  = Enter line editor
;   T  = Re-enter line editor
;   R  = Show 65C816 registers (PB:PC PS AAAA XXXX YYYY SSSS DB DPPP EE)
;   M  = Display 16 bytes of memory (24-bit BB:AAAA address)
;   SP = Show next 16 addresses (wraps across 64KB bank boundaries)
;   G  = Go (execute) at PB:PC with optional step count
;   /  = Alter current memory location (24-bit BB:AAAA)
;   L  = Load object file from SD-Card to memory (24-bit BB:AAAA)
;   D  = Dump memory range to SD-Card file (24-bit BB:AAAA)
;   N  = 6502 Two-Pass Assembler (Emulation Mode, Bank $00)
;   *  = Alter 24-bit Program Counter & Bank (BB:AAAA)
;   A  = Alter Accumulator (16-bit hex in Native Mode; 8-bit in Emulation)
;   X  = Alter Index Register X (16-bit hex in Native Mode; 8-bit in Emulation)
;   Y  = Alter Index Register Y (16-bit hex in Native Mode; 8-bit in Emulation)
;   P  = Alter Processor Status Register (8-bit hex)
;   S  = Alter 16-bit Stack Pointer (SH:SL; SH=$01 in Emulation Mode)
;   B  = Set 24-bit breakpoint address (BB:AAAA)
;   ?  = Show 24-bit breakpoint addresses
;   #  = Clear all breakpoints
;   H  = Show 24-bit trace history stack (PB:PC)
;   V  = Toggle register display during single-step trace
;   Z  = Toggle disassembler trace
;   I  = Mnemonic instruction entry / mini-assembler (24-bit PB:PC)
;   K  = Disassemble memory (24-bit BB:AAAA)
;   1  = Switch language (B=Basic, A=Asm, F=Forth, P=Pascal, L=PL/65)
;   2  = Screen Editor cold entry
;   3  = Screen Editor warm re-entry
;   4  = Enable/disable software breakpoints
;   5  = BASIC entry (cold start)
;   6  = BASIC re-entry (warm start)
;   7  = View SD-Card Directory
;   8  = Initialize / format SD-Card
;   9  = User hook -> KEYF3 at $A892
;   Q  = Toggle software single-step NMI
;   U  = Toggle hardware BRK trap
;   O  = Toggle slow clock mode
;   F  = Toggle Flash write enable
;   C  = Change CPU Emulation Mode flag (00=Native 65C816, 01=Emulation 6502)
;   J  = Change 8-bit Data Bank Register (DBR)
;   W  = Change 16-bit Direct Page Register (DPR)
;   T  = Set current RTC date & time
;   0  = Display current RTC date & time
; ===========================================================================

;=============================================================================
; SECTION 11 — INTERRUPTS DISPATCH VECTORS
;=============================================================================
;
; Control arrives here through the CPU vectors at $FFFA-$FFFF.
;
; NMIV1 and IRQV1 are fixed ROM entry points. They immediately jump through
; user changeable RAM vectors. This allows user code
; to redirect interrupt handling.
;
; After Reset:
;   NMIV2 points to NMIV3
;   IRQV2 points to IRQV3
;=============================================================================

;=============================================================================
; MONITOR ROM START ($200000 - $20FFFF)
;=============================================================================
               .section monitor_code, text

NMIV1:         JMP (NMIV2)     ; NMI dispatch through RAM vector to NMIV3
IRQV1:         JMP (IRQV2)     ; IRQ/BRK dispatch through RAM vector to IRQV3

; SINGLE STEP ENTRY POINT (NMI)
; NMI saves P, PC on the stack
NMIV3:         PHK             ; Push PBR ($00) without touching A, B, X, Y
               PLB             ; Force DBR = $00 for Monitor RAM ($A4xx)
               SEP #0x30       ; 8-bit A, X, Y (SAVAH/SAVXH/SAVYH captured in NAT_NMI_BOOT)
               STA SAVA        ; Save low byte of C (A)
               XBA
               STA SAVAH       ; Save high byte of C (B)
               CLD
               STX SAVX        ; Save low byte of X
               STY SAVY        ; Save low byte of Y
               PLA             ; Pull CPU P-Register
               STA SAVPS       ; Save it
               PLA             ; Pull PCL
               STA SAVPC       ; SAVPC follows Little Endian (Low)(High)
               PLA             ; Pull PCH
               STA SAVPC+1
               PLA             ; Pull PBR
               STA SAVPBR      ; Save for 24-bit PC restore

               ; Capture 16-bit Stack Pointer (SH:SL) & switch Monitor stack to Page 1
               TSC             ; A = 16-bit SP (B=SH, A=SL)
               STA SAVS        ; Save SL
               XBA
               STA SAVSH       ; Save SH
               LDA #0x01
               XBA             ; B=$01, A=SL
               TCS             ; Monitor stack now safely in $01:SL

               ; Capture 16-bit Direct Page Register (DPR)
               TDC             ; A = 16-bit DPR (B=DPH, A=DPL)
               STA SAVDPR      ; Save DPR Low
               XBA
               STA SAVDPR+1    ; Save DPR High

; TRACE THE 24-BIT ADDRESS (PB:PC)
               LDY HISTP       ; GET WORD POINTER TO HISTORY STACK (0, 2, 4, 6, 8)
               LDA SAVPC+1     ; SAVE HALT ADDR IN HISTORY STACK
               STA HIST,Y      ; HIST follows Big Endian (High)(Low) - human readable
               LDA SAVPC
               STA HIST+1,Y
               TYA
               LSR A           ; A = slot index (0..4)
               TAX
               LDA SAVPBR      ; SAVE PROGRAM BANK IN HISTORY BANK STACK
               STA HIST_BANK,X
               JSR NHIS        ; UPDATE HISTORY POINTER (PART OF H Command)
               LDA BKFLG       ; SOFT BRAKS ON?
               BEQ NMI5$       ; NO, DON'T CHCK BRKPOINT LIST

; SEE IF WE HIT A SOFT BREAKPOINT (PART OF NMIV3 — 24-bit PB:PC match)
               LDY #3          ; Y = Breakpoint slot index (3 down to 0)
               LDX #7          ; X = Word offset into BKS (7 down to 1)
CKB2$          LDA BKS,X       ; GET HIGH BYTE OF NEXT BREAKPOINT
               DEX
               CMP SAVPC+1     ; COMPARE TO SAVED PROGRAM COUNTER HIGH
               BNE CKB1$
               LDA BKS,X       ; GET LOW BYTE OF NEXT BREAKPOINT
               CMP SAVPC       ; COMPARE TO SAVED PROGRAM COUNTER LOW
               BNE CKB1$
               LDA BKS_BANK,Y  ; GET BANK BYTE OF NEXT BREAKPOINT
               CMP SAVPBR      ; COMPARE TO SAVED PROGRAM BANK
               BNE CKB1$
               BRA NMI4$       ; 24-BIT MATCH -> TRAP TO MONITOR (IRQ2)
CKB1$          DEX
               DEY
               BPL CKB2$       ; MORE TO GO
               BRA NMI5$       ; NO MATCH -> CHECK STEP COUNT
NMI4$          JMP IRQ2

NMI5$          JSR DONE        ; COUNT =0?
               BEQ NMI4$       ; YES, TRAP TO MONITOR
               JSR RCHTTY      ; CHK IF HE WANTS TO ITNERR
               BCS NMI4$       ; ESC / Ctrl-C -> TRAP TO MONITOR
               JMP GOBK        ; NOT DONE-RESUME EXECUTION


; **************************************************
; POWER UP AND RESET ENTRY POINT (RST TRANSFERS HERE)
; **************************************************

RSET:          CLD             ; CLEAR DEC MODE
               SEI             ; DISABLE INTERRUPTS
               CLC
               XCE             ; Ensure 65C816 Native Mode (E=0)
               REP #0x10       ; 16-bit Index registers (X=0)
               SEP #0x20       ; 8-bit Accumulator (M=1)
               LDX ##0x01FF    ; INIT FULL 16-BIT STACK POINTER ($00:01FF)
               TXS
               SEP #0x30       ; Restore 8-bit A, X, Y (M=1, X=1)
               STX SAVS        ; ALSO INIT SAVED STACK PTR LOW BYTE ($FF)
               LDA #0x00
               PHA
               PLB             ; Ensure DBR = $00
               STZ ADDR_BANK   ; Init 24-bit address bank to 0
               STZ DEFAULT_BANK ; Default bank for 16-bit entry = 0
               STZ SAVPBR      ; Saved Program Bank Register = 0

; ---------------------------------------------------------------
; CHECK FOR WARM VS COLD RESET
; Compare INTAB3 (default values) with NMIV2 (current vectors).
; If they differ, it's a cold start (power up).
; If they match, it's a warm reset (preserve some state).
; ---------------------------------------------------------------
               LDA INTAB3      ; CHECK IF NMIV2 HAS BEEN CHANGED
               CMP NMIV2       ; IF IT HAS THEN ASSUME A COLD
               BNE RSET_1$     ; START AND INITIALIZE EVERYTHING
               LDA INTAB3+1
               CMP NMIV2+1
               BNE RSET_1$
               LDX #11         ; THEY ARE EQUAL, IT'S A WARM RESET
               BNE RSET_2$
RSET_1$
                ; --- Initialize Saved 65C816 User Registers (Cold Reset Only) ---
               LDA #0x00
               STA SAVE_EMU    ; Default: Native Mode (E=0)
               STA SAVDBR      ; Default: Data Bank $00
               STA SAVDPR      ; Default: Direct Page $0000
               STA SAVDPR+1
               LDA #0x01
               STA SAVSH       ; Default: Stack High $01 ($01xx)
               LDX #0          ; INIT EVERYTHING (POWER UP)
RSET_2$        LDA INTAB3,X
               STA NMIV2,X
               INX
               CPX #14
               BCC RSET_2$

; ---------------------------------------------------------------
; Safe default for command '9' user hook KEYF3 ($A892).
;
; Command 9 dispatch loads the word at KEYF3/KEYF3+1 into JUMP,
; then executes JMP (JUMP).
;
; Put an RTS in the spare byte at KEYF3RTS and make KEYF3 point
; to it. An un-programmed command '9' will then simply return to
; the monitor command loop.
; ---------------------------------------------------------------
               ; Initialize 24-bit Native User IRQ Vector (IRQV4_FAR at $00:A4EA)
               JSL RSET_INIT_IRQV4_FAR

               LDA #0x60       ; RTS opcode
               STA KEYF3RTS    ; store RTS at $A894

               LDA #.byte0 KEYF3RTS
               STA KEYF3       ; KEYF3 vector low byte

               LDA #.byte1 KEYF3RTS
               STA KEYF3+1     ; KEYF3 vector high byte

; ---------------------------------------------------------------
; INIT Softswitch Registers in the CPLD
; CONFIG_REG_1 ($A000): Bit 0 = RAM_EN_E000 (1), Bit 1 = MON_WP (1) -> $03
; CONFIG_REG_2 ($A040): Default $00
; Both are write-only, so keep RAM shadow copies in sync.
; ---------------------------------------------------------------
               LDA #0x03        ; Keep $00E000-$00FFFF mapped to SRAM & write-protected
               STA CFG1_SHADOW  ; Local shadow copy of Config_Reg_1
               STA CONFIG_REG_1

               LDA #0x00        ; Config_Reg_2 HW reset default
               STA CPLD_SHADOW  ; Local shadow copy of Config_Reg_2
               STA CONFIG_REG_2

; ---------------------------------------------------------------
; SYSTEM PERIPHERAL INITIALIZATION
; 1. Initialize 65C22 VIA ($A800-$A80F)
;    - Port A & Port B all inputs (PA6 = Schmitt-inverted SD Card Detect)
;    - Disable and clear all VIA interrupt sources before CLI
; 2. Initialize XR16M752 DUART (Ports A & B)
; ---------------------------------------------------------------
               LDA #0x00
               STA DDRA        ; Port A all inputs (PA6 = SD Card Detect)
               STA DDRB        ; Port B all inputs
               STA ACR         ; Disable shift reg & timer free-run
               LDA #0x7F
               STA IER         ; Disable all 65C22 VIA interrupts
               STA IFR         ; Clear any pending 65C22 interrupt flags

               ; Seed SD_CARD_PRESENT from PA6 and arm CA1 for the opposite edge
               LDA DRA
               AND #0x40
               BEQ RSET_SD_ABS$
               LDA #0x01
               STA long:SD_CARD_PRESENT
               LDA #0x00       ; Card present -> arm CA1 falling edge (removal)
               BRA RSET_SD_PCR$
RSET_SD_ABS$:  LDA #0x00
               STA long:SD_CARD_PRESENT
               LDA #0x01       ; Card absent -> arm CA1 rising edge (insertion)
RSET_SD_PCR$:  STA PCR
               LDA #0x01
               STA long:SD_MEDIA_CHANGED
               LDA #0x00
               STA long:FAT_MOUNTED
               LDA #0x02
               STA IFR         ; Clear any stale CA1 flag
               LDA #0x82       ; Enable CA1 IRQ (Bit 7=Set, Bit 1=CA1)
               STA IER

               JSR INIT_UART   ; Call new UART driver init
               JSL FUZIX_AUTO_BOOT_ENTRY ; Auto-boot Flash FUZIX if FUZIX SD card present

; ---------------------------------------------------------------
; ENABLE INTERRUPTS
; ---------------------------------------------------------------
               CLI             ; CLEAR INTERRUPT MASK

; ---------------------------------------------------------------
; DISPLAY & OUTPUT INITIALIZATION
; ---------------------------------------------------------------
               JSR CRLF       ; CLEAR DISPLAY (Monitor Routine)

; ---------------------------------------------------------------
; PRINT WELCOME MESSAGE
; Iterates through POMSG until null terminator ($00),
; sending each char via OUTTTY (UART Port A).
; ---------------------------------------------------------------
               LDY #0          ; INDEX Y = 0
RSET_3$        LDA POMSG,Y     ; LOAD NEXT CHAR FROM MSG
               BEQ RSET_4$     ; IF NULL TERMINATOR, DONE
               JSR OUTTTY      ; SEND CHAR VIA UART
               INY             ; INC INDEX
               BNE RSET_3$     ; LOOP BACK
RSET_4$        JSR CRLF        ; SEND CARRIAGE RETURN + LINE FEED
               JSR CRLF        ; EXTRA BLANK LINE

; ---------------------------------------------------------------
; ENTER MAIN MONITOR LOOP
; ---------------------------------------------------------------
               JMP START       ; JUMP TO STANDARD MONITOR STARTUP

POMSG          .asciz "  ROCKWELL AIM 65"

;=============================================================================
; INITIALIZATION TABLE FOR MONITOR RAM
INTAB3:        .word NMIV3         ; NMI Vector
               .word IRQV3         ; IRQ Vector
               .word OUTDIS        ; Display linkage vector

               .byte 0x00          ; REGF Register display flag single-step
               .byte 0x00          ; DISFLG Disassembly flag for single-step
               .byte 0x00          ; BKFLG Enable/disable soft breakpoints
               .byte 0x80          ; PRIFLG Enable/disable printer
               .byte 0x0D          ; INFLG Input device flag
               .byte 0x0D          ; OUTFLG Output device flag
               .byte 0x00          ; HISTP History pointer for single-step
               .byte 0x00          ; CURPOS Display pointer
;=============================================================================

;=============================================================================
; HARDWARE IRQ ENTRY POINT (Vector $FFEE -> IRQ_BOOT -> IRQV1 -> IRQV2)
;=============================================================================
IRQV3_EMU:     ; Emulation Mode (E=1) IRQ: service VIA CA1 & capture IRQ4B CH9350 (zero XCE)
               PHP
               PHA
               LDA long:IFR
               AND #0x02       ; Bit 1 = CA1 interrupt flag
               BNE IRQV3_SD_CD
               JSR KBD_IRQ_CAPTURE_EMU
               PLA
               PLP
               RTI

IRQV3:         ; Native Mode (E=0) IRQ: service VIA CA1, else JML to Bank $20 dispatcher
               PHP
               SEP #0x20       ; 8-bit A (preserves B in native mode)
               PHA
               LDA long:IFR
               AND #0x02       ; Bit 1 = CA1 interrupt flag
               BNE IRQV3_SD_CD
               PLA
               PLP
               JMP long:IRQV3_DISPATCH_FAR

IRQV3_SD_CD:  LDA #0x02
               STA long:IFR    ; Acknowledge CA1 interrupt
               LDA long:PCR
               EOR #0x01       ; Flip CA1 edge select for next insert/remove
               STA long:PCR

               ; Update SD-DOS media state in Bank $1F
               LDA long:DRA
               AND #0x40       ; PA6: 1=present, 0=absent
               BEQ IRQV3_SD_OUT$
               LDA #0x01
               BRA IRQV3_SD_SET$
IRQV3_SD_OUT$: LDA #0x00
IRQV3_SD_SET$: STA long:SD_CARD_PRESENT
               LDA #0x01
               STA long:SD_MEDIA_CHANGED
               LDA #0x00
               STA long:FAT_MOUNTED
               STA long:FAT_FREE_VALID
               STA long:FAT_WIN_DIRTY
               STA long:FAT_CUR_DIR_CLUS
               STA long:FAT_CUR_DIR_CLUS+1
               LDA #0xFF
               STA long:FAT_WIN_SEC
               STA long:FAT_WIN_SEC+1
               STA long:FAT_WIN_SEC+2
               STA long:FAT_WIN_SEC+3

               PLA
               PLP
               RTI

;=============================================================================
; SOFTWARE BREAKPOINT ENTRY POINT (Vector $FFE6 -> BRK_BOOT -> IRQ_BRK)
; Native Mode BRK pushes: PBR, PCH, PCL, P (4 bytes)
;=============================================================================
IRQ_BRK:       PHK             ; Push PBR ($00) without touching A, B, X, Y
               PLB             ; Force DBR = $00 so Monitor RAM ($A4xx) is accessed
               SEP #0x30       ; 8-bit A, X, Y (SAVAH/SAVXH/SAVYH captured in NAT_BRK_BOOT)
               STA SAVA        ; Save low byte of C (A)
               XBA
               STA SAVAH       ; Save high byte of C (B)
               CLD             ; Ensure Decimal Mode is OFF
               STX SAVX        ; Save low byte of X
               STY SAVY        ; Save low byte of Y
               PLA             ; Pop P (Status)
               STA SAVPS       ; Save Status Register to RAM

               ; Adjust Program Counter: BRK pushes PC+2; SBC #2 points to BRK opcode
               PLA             ; Pop PCL from Stack
               SEC
               SBC #2          ; Point back to BRK opcode (use #1 for signature byte)
               STA SAVPC

               PLA             ; Pop PCH
               SBC #0
               STA SAVPC+1

               PLA             ; Pop PBR (Program Bank Register, native mode)
               STA SAVPBR      ; Save for 24-bit PC restore

               TSX             ; Get Current Stack Pointer (low byte)
               STX SAVS        ; Save Stack Pointer to RAM

IRQ2:          JSR REGQ        ; Display Registers & Disassemble current instruction
               JMP START

;=============================================================================
; Language ROMs run in emulation mode, e.g. to preserve page zero wrap-arounds
;=============================================================================
BASIEN:         SEC
                XCE                     ; E=1 (6502 Emulation Mode: M=1, X=1, S=$01xx)
                JMP BASIEN_ENTRY        ; Cold start

BASIRE:         SEC
                XCE                     ; E=1
                JMP BASIRE_ENTRY        ; Warm re-entry

ASSEM:          SEC
                XCE                     ; E=1
                JMP ASSEM_ENTRY         ; Assembler entry

;=============================================================================
; COMMAND LOOP
;=============================================================================
; THIS ROUTINE WILL GET A CHR WITH '<>' FROM UART & THEN GO TO THE RESPECTIVE COMMAND
START:         CLC
               XCE             ; Restore 65C816 Native Mode (E=0)
               SEP #0x30       ; Enforce 8-bit A, X, Y (M=1, X=1)
               CLD             ; Clear Dec Mode
               JSR CRLF        ; Print CR/LF, Enter Main Loop

STA1:          LDA #0x3C       ; Load '<' character (Prompt start)
               JSR OUTPUT      ; Send to Terminal
               JSR READ        ; Read Character from Keyboard/UART (with Echo)
               CMP #0x10       ; DLE ($10) -> check for UART transfer magic?
               BNE STA1_NORM$
               JSL UART_XFER_ENTRY ; C=0: handled -> START; C=1: non-STX byte in A
               BCC START
STA1_NORM$:    JSR RED2        ; READ & ECHO WITHOUT CURSOR
               PHA             ; Save Input Char
               LDA #'>'        ; Load '>' character (Prompt end)
               JSR OUTPUT      ; Send to Terminal
               PLA             ; Retrieve Input Char

               LDX #MCNT       ; Load Max Command Index
START_1$       CMP COMB,X      ; Compare Input Char against Command List
               BEQ CMD_FOUND   ; Match Found -> Execute Command
               DEX             ; Decrement Index
               BPL START_1$    ; Loop while Index >= 0

; IS BAD COMMAND
               JSR QM          ; Print '?' Error Message
COMIN:         CLC
               XCE             ; Restore 65C816 Native Mode (E=0)
               SEP #0x30       ; Enforce 8-bit A, X, Y (M=1, X=1)
               CLD             ; Clear Decimal Mode
               PHK
               PLB             ; Guarantee DBR = $00 on abort from Bank $20
               JSR DU11        ; Close SD output file if open
               JSR DU13        ; Close SD input file if open
               JSR LL          ; Print Newline/Reset Output Device

               ; Should a user program have corrupted the stack, we restore it here
               REP #0x10       ; 16-bit X
               LDA SAVS        ; Low byte of saved stack pointer
               XBA
               LDA #0x01       ; High byte = $01 (Page 1 hardware stack)
               XBA
               TAX
               TXS             ; S = $0100 | SAVS
               SEP #0x10       ; Back to 8-bit X
               BRA START       ; Return to Prompt

; HAVE VALID COMMAND
CMD_FOUND:     TXA             ; Convert Index to Byte Offset
               ASL A           ; Multiply by 2 (Word Address)
               TAX             ; Use as Index into MONCOM table
               LDA MONCOM,X    ; Fetch Low Byte of Routine Address
               STA JUMP        ; Store in Indirect Jump Vector
               LDA MONCOM+1,X  ; Fetch High Byte of Routine Address
               STA JUMP+1      ; Store in Indirect Jump Vector
               JSR JMPR$       ; Call Routine via Indirect Jump
                               ; Note: Commands usually RTS back here.
               BRA START       ; Always return to Prompt after command completion

JMPR$          JMP (JUMP)      ; Perform Indirect Jump to Command Routine

; ***** VALID COMMANDS ******
MCNT           .equ 42         ; MAX INDEX for COMMANDS
COMB           .ascii "ETRMG/LDN*AXYPS "
               .ascii "B?#HVZIK123456789"
               .ascii "QUOFCJWT0>"
;
MONCOM         .word EDIT,REENTR,REG,MEM,GO             ; E, T, R, M, G
               .word CHNGG,LOAD,DUMP,ASSEM,CGPC,CGA     ; /, L, D, N, *, A
               .word CGX,CGY,CGPS,CGS,NXT16,BRKA        ; X, Y, P, S, B, space
               .word SHOW,CLRBK,SHIS,REGT,TRACE         ; ?, #, H, V, Z
               .word MNEENT,KDISA                       ; I, K
               .word LANGSW,EDITOR_ENTRY,EDITOR_WARM    ; 1, 2, 3
               .word BRKK,BASIEN,BASIRE                 ; 4, 5, 6
               .word VIEW_DIR                           ; View SD-Card Directory 7
               .word INIT_DISK                          ; Init SD-Card 8
               .word KEYF3                              ; USER DEFINED FUNCTION 9
               .word CMD_Q, CMD_U, CMD_O, CMD_F         ; Toggle ConfigReg2
               .word CGEMU, CGDBR, CGDPR                ; C (E-flag), J (DBR), W (DPR)
               .word CMD_T, CMD_C                       ; See Time (T), Set Time (0)
               .word SD_CMD                             ; SD-DOS Shell Command >

; ============================================================================
; COMMAND: R - DISPLAY SAVED REGISTERS (65C816 Full Saved State)
; ----------------------------------------------------------------------------
; DESCRIPTION: Displays the contents of the saved CPU registers:
;              PB:**** PS AA XX YY SSSS DB DPPP EE
;              (Program Bank, PC, Status, A, X, Y, 16-bit SP, Data Bank,
;               16-bit Direct Page, Emulation Flag)
; INPUT:       SAVPBR, SAVPC, SAVPS, SAVA, SAVX, SAVY, SAVSH, SAVS,
;              SAVDBR, SAVDPR, SAVE_EMU
; OUTPUT:      Prints register values to active output device (OUTFLG)
; CLOBBERS:    A, X, Y, ADDR, ADDR_BANK, CKSUM (via WRITAD/NUMA/MEM1)
; ============================================================================
REG:           JSR CRLF         ; Clear line / Print CR+LF
               LDY #M4-M1       ; Load offset for header message
               JSR KEP          ; Print header message
               JSR CRLF         ; Newline after header

REG1:          JSR BLANK        ; Print leading space
               LDA SAVPBR       ; Print 2-digit Program Bank (aligns with header)
               JSR NUMA
               LDA #':'         ; Print colon separator
               JSR OUTALL

               LDY #SAVPC-ADDR  ; Calculate offset (Required by WRITAD)
               JSR WRITAD       ; Print 16-bit PC value

               ; --- Print Processor Status (PS) ---
               JSR BLANK
               LDA SAVPS
               JSR NUMA

               ; --- Print 16-Bit Accumulator C (SAVAH:SAVA) ---
               JSR BLANK
               LDA SAVAH
               JSR NUMA
               LDA SAVA
               JSR NUMA

               ; --- Print 16-Bit Index Register X (SAVXH:SAVX) ---
               JSR BLANK
               LDA SAVXH
               JSR NUMA
               LDA SAVX
               JSR NUMA

               ; --- Print 16-Bit Index Register Y (SAVYH:SAVY) ---
               JSR BLANK
               LDA SAVYH
               JSR NUMA
               LDA SAVY
               JSR NUMA

               ; --- Print 16-Bit Stack Pointer (SH:SL) ---

               ; --- Print 16-Bit Stack Pointer (SH:SL) ---
               JSR BLANK        ; Separator space
               LDA SAVSH        ; Stack Pointer High Byte
               JSR NUMA
               LDA SAVS         ; Stack Pointer Low Byte
               JSR NUMA

               ; --- Print Data Bank Register (DB) ---
               JSR BLANK        ; Separator space
               LDA SAVDBR       ; Data Bank Register
               JSR NUMA

               ; --- Print 16-Bit Direct Page Register (DPR) ---
               JSR BLANK        ; Separator space
               LDA SAVDPR+1     ; Direct Page High Byte
               JSR NUMA
               LDA SAVDPR       ; Direct Page Low Byte
               JSR NUMA

               ; --- Print 65C816 Emulation Mode Flag (E) ---
               JSR BLANK        ; Separator space
               LDA SAVE_EMU     ; 0x01 = Emulation (E=1), 0x00 = Native (E=0)
               JMP NUMA         ; Print EE as 2 hex digits and return

; ============================================================================
; COMMAND: M - DISPLAY MEMORY CONTENTS
; ----------------------------------------------------------------------------
; DESCRIPTION: Prompts for a start address and displays 16 bytes of memory
;              per line in hexadecimal format. Allows stepping through memory.
; INPUT:       User enters Start Address via ADDIN
; OUTPUT:      Prints 16 hex bytes per line to active output device
; CLOBBERS:    A, X, Y, ADDR, DIBUFF (if used by OUTALL), Flags
; NOTE:        Uses LDAY to simulate indirect addressing for non-ZP access.
;              Exits when user presses Escape or completes requested count.
; ============================================================================
MEM:           JSR ADDIN        ; Prompt user and get 4-digit Hex Address
               BCS MEM3         ; If error (invalid hex), return immediately

MEIN:          LDX #16          ; Set counter: 16 bytes per line (MC-65 width)

MEM1:          LDY #0           ; Initialize byte index within line

MEM2$          JSR BLANK        ; Print separator space
               LDA #.byte0 ADDR ; Load Low Byte of current address
               JSR LDAY         ; Simulate LDA (Addr),Y -> Loads mem(Addr+Y) into A
               JSR NUMA         ; Convert A to 2 ASCII Hex chars and Output

               INY              ; Increment byte index
               DEX              ; Decrement line counter
               BNE MEM2$        ; Loop until 16 bytes are printed

               ; Print ASCII representation: "  |................|"
               TYA              ; Save byte count (16) into X
               TAX
               JSR BLANK
               JSR BLANK
               LDA #'|'
               JSR OUTPUT
               LDY #0
MEM_ASC$:      LDA #.byte0 ADDR
               JSR LDAY
               CMP #0x20
               BCC MEM_DOT$
               CMP #0x7F
               BCC MEM_OUT$
MEM_DOT$:      LDA #'.'
MEM_OUT$:      JSR OUTPUT
               INY
               DEX
               BNE MEM_ASC$
               LDA #'|'
               JSR OUTPUT

MEM3           RTS              ; Return to Monitor Command Loop


; ============================================================================
; COMMAND: G - START USER PROGRAM OR RESUME EXECUTION (SINGLE STEP / RUN)
; ----------------------------------------------------------------------------
; DESCRIPTION: Initiates execution of the user program starting at SAVPC.
;              Implements a "Synthetic RTI" to start the program.
;              Uses the same RTI to restore the CPU
;              state saved during a BRK instruction or /NMI/IRQ. Supports both
;              continuous execution and single-stepping modes
; INPUT:       SAVPC = Program Counter Low Byte
;              SAVPC+1 = Program Counter High Byte
;              SAVPS = Processor Status Register
;              SAVA, SAVX, SAVY = General Purpose Registers
;              SAVS = Stack Pointer
;              REGF = Flag: If non-zero, display registers before each step
;              DISFLG = Flag: If non-zero, disassemble current instruction
; OUTPUT:      None (Transfers control to user code via RTI)
; CLOBBERS:    All Registers (A, X, Y, SP, PC, P) are restored from RAM
; NOTE:        This routine does NOT return to the monitor loop normally.
;              It exits via RTI. Control only returns to the monitor if the
;              user program hits a breakpoint (BRK), ends, or in single-step
;              the user presses ESCAPE (handled in NMIV3/IRQV3 logic).
; ============================================================================

; --- Entry Point: Parse Count and Prepare ---
GO:            JSR PSL          ; Print '/' separator
               JSR GCNT         ; Get optional line/instruction count (stored in COUNT)
               JSR CRLF         ; Newline
               BRA GOBK1        ; Jump directly to resume logic (skip initial display check)

; --- Main Execution Loop (Called repeatedly during Single Step) ---
; This label is targeted by the NMI handler when stepping is active.
GOBK:          LDA REGF         ; Check if Register Display flag is set
               BEQ GOBK0$       ; If clear, skip register dump

               JSR REG1         ; Display all saved registers (PC, PS, A, X, Y, SP)
               JSR CRLF         ; Newline after register dump

GOBK0$         JSR RCHTTY       ; Poll UART for user input (Escape or Space)
                                ; - Escape ($1B): Aborts to Monitor (COMIN)
                                ; - Space ($20): Continues execution
                                ; - Other keys: Ignored, loops until Esc/Space
               BCC GOBK0_CONT$
               BRL COMIN       ; Abort to Monitor on ESC / Ctrl-C
GOBK0_CONT$
               LDA DISFLG       ; Check if Disassembly flag is set
               BEQ GOBK1        ; If clear, skip disassembly

               JSR DISASM       ; Disassemble the instruction at current SAVPC
               JSR CRLF         ; Newline after disassembly

; --- Synthetic RTI Construction & Resume ---
GOBK1:         SEI              ; Disable IRQs while switching SP / DPR / DBR
               CLD
               SEP #0x30        ; Ensure 8-bit A, X, Y while building stack frame

               ; Step 1: Restore 16-Bit Stack Pointer (SAVSH:SAVS)
               LDA SAVE_EMU     ; Check if resuming into Emulation Mode (E=1)
               BEQ GOBK1_NAT$
               LDA #0x01        ; Emulation Mode forces Stack High = $01 ($01xx)
               STA SAVSH
GOBK1_NAT$:    LDA SAVSH        ; Load Stack Pointer High Byte
               XBA              ; Move to B (high byte of 16-bit C accumulator)
               LDA SAVS         ; Load Stack Pointer Low Byte into A
               TCS              ; Transfer 16-bit C -> Stack Pointer (SH:SL)

               ; Step 2: Construct Native Mode RTI Frame on User Stack
               ; Native RTI expects stack top-to-bottom: (P) (PCL) (PCH) (PBR)
               ; Push in reverse order: PBR, PCH, PCL, P.
               LDA SAVPBR       ; Load Program Bank Register
               PHA              ; Push PBR (popped last by Native RTI)

               LDA SAVPC+1      ; Load High Byte of Program Counter
               PHA              ; Push PCH

               LDA SAVPC        ; Load Low Byte of Program Counter
               PHA              ; Push PCL

               LDA SAVPS        ; Load Processor Status Register
               PHA              ; Push P (popped first by RTI; sets user M/X/I flags)

               ; Step 3: Restore 16-Bit Direct Page Register (SAVDPR)
               LDA SAVDPR+1     ; Load Direct Page High Byte
               XBA              ; Move to B
               LDA SAVDPR       ; Load Direct Page Low Byte into A
               TCD              ; Transfer 16-bit C -> Direct Page Register (DPR)

; Step 4: Restore 16-Bit Index Registers (X, Y), Data Bank (DBR), and 16-Bit C (B:A)
               LDA SAVYH        ; Push 16-bit Y (YH then YL) while in 8-bit mode
               PHA
               LDA SAVY
               PHA
               LDA SAVXH        ; Push 16-bit X (XH then XL)
               PHA
               LDA SAVX
               PHA
               REP #0x10        ; 16-bit X/Y (X=0)
               PLX              ; Restore full 16-bit X (XH:XL)
               PLY              ; Restore full 16-bit Y (YH:YL)

               LDA SAVDBR       ; Load User Data Bank Register
               PHA              ; Push User DBR onto User Stack
               LDA SAVAH        ; Load User Accumulator High Byte (B)
               XBA              ; Move to B
               LDA SAVA         ; Load User Accumulator Low Byte (A)
               PLB              ; Pop User DBR into DBR (DBR is now user bank!)

               ; Step 5: Return From Interrupt (Restores E-Flag + Pops Frame)
               JMP long:RTI_RESTORE_MODE


; ============================================================================
; COMMAND: / - ALTER MEMORY CONTENTS INTERACTIVELY
; ----------------------------------------------------------------------------
; DESCRIPTION: Prompts the user to enter two hexadecimal digits for each of
;              16 consecutive memory locations starting at ADDR.
;              Supports skipping entries (Space) and terminating early (CR).
;              Verifies writes via SADDR (Store and Check).
; INPUT:       ADDR = Starting address
; OUTPUT:      Prints hex values, prompts for input, updates memory
; CLOBBERS:    A, X, Y, ADDR, CKSUM, DIBUFF (via RD2/NUMA)
; NOTE:        Falls through to MEMERR if a write verification fails.
; ============================================================================
CHNGG:         JSR BLANK        ; Print leading space
               JSR WRITAZ       ; Display current start address in Hex

CHNG1          JSR BLANK        ; Separator before next byte entry
               JSR RD2          ; Read 2 ASCII chars -> Pack into 1 Byte in A
                                ; Carry Set if CR/Space/Dot detected

               BCC CH2$         ; If Carry Clear, valid Hex pair received

               CMP #' '         ; Was it Space? (Skip this location)
               BNE CH3          ; No -> Must be CR (End of line/command)

               ; --- Skip Logic ---
               JSR BLANK        ; Print placeholder space
               BRA CH4          ; Advance index without writing

CH2$           ; --- Write & Verify Logic ---
               JSR SADDR        ; Store A into (ADDR+Y) and Compare back
                                ; Z Flag = 1 if Success, 0 if Fail
               BEQ CH4          ; Success -> Continue loop
               JMP MEMERR       ; Failure -> Report error and abort

CH4            INY              ; Increment byte offset within line
               CPY #16          ; Have we processed 16 bytes?
               BNE CHNG1        ; No -> Loop for next byte

CH3            ; --- End of Line / Command Termination ---
               JSR NXTADD       ; Add Y (number of processed bytes) to ADDR
               JSR CRLF         ; Send CR+LF to output device
               JMP STA1         ; Return to Monitor Command Loop (Stub)

; ============================================================================
; SUBROUTINE: NXTADD - ADVANCE ADDRESS POINTER BY Y
; ----------------------------------------------------------------------------
; DESCRIPTION: Adds the value in Y to the 16-bit address stored in ADDR.
;              Handles carry propagation from Low Byte to High Byte.
; INPUT:       Y = Offset to add
;              ADDR = Base Address (Low/High)
; OUTPUT:      ADDR updated with new value
; CLOBBERS:    A, Flags
; ============================================================================
NXTADD:        TYA              ; Move Index Y to Accumulator
               CLC              ; Clear Carry for addition
               ADC ADDR         ; Add Low Byte
               STA ADDR         ; Store new Low Byte
               BCC NXTA1$       ; If no carry, done
               INC ADDR+1       ; Increment High Byte
               BNE NXTA1$       ; If High Byte didn't wrap to 0, done
               INC ADDR_BANK    ; Increment Bank Byte (crossed 64KB boundary)
NXTA1$         RTS              ; Return to Caller

; ============================================================================
; SUBROUTINE: WRITAZ / WRITAD - DISPLAY CURRENT ADDRESS
; ----------------------------------------------------------------------------
; DESCRIPTION: Prints the 16-bit value in ADDR+Y as 4 hexadecimal digits.
;              Used by R, /, and M commands
; INPUT:       ADDR = Base address for index
; OUTPUT:      Sends 4 ASCII chars via OUTALL
; CLOBBERS:    A, X, Y, Flags
; NOTE:        WRITAD has Y already set (R Command)
; ============================================================================
WRITAZ:        LDY #0           ; Start with Low Byte index
               LDA ADDR_BANK    ; Check if bank byte is non-zero
               BEQ WRITA_16$    ; Bank 0 -> print classic 4-digit format
               JSR NUMA         ; Print bank byte as 2 hex digits
               LDA #':'         ; Print colon separator
               JSR OUTALL       ; (Use OUTALL so it goes to current output device)
WRITA_16$      LDA ADDR+1       ; Load High Byte of ADDR
               LDX ADDR         ; Load Low Byte into X
               JMP WRAX         ; Print A (High) and X (Low) as Hex

WRITAD:        LDA ADDR+1,Y     ; Load High Byte at offset Y
               LDX ADDR,Y       ; Load Low Byte at offset Y
               JMP WRAX         ; Print A (High) and X (Low) as Hex


; ============================================================================
; HELPER: ADDS1 - INCREMENT S1 POINTER - USED BY THE EDITOR
; ----------------------------------------------------------------------------
; INPUT:       S1 = Current Address
; OUTPUT:      S1 = S1 + 1
; CLOBBERS:    None (Internal temp usage)
; ============================================================================
ADDS1:         INC S1           ; Increment Low Byte
               BNE ADD1$        ; If not overflow, done
               INC S1+1         ; Overflow: Increment High Byte
ADD1$          RTS

; ============================================================================
; COMMANDS: *, P, A, X, Y, S, J, W, C - ALTER SAVED 65C816 CPU REGISTERS
; ----------------------------------------------------------------------------
;   *  : Alter Program Counter & Bank (24-bit PB:PC via ADDIN)
;   P  : Alter Processor Status Register (8-bit hex input)
;   A  : Alter 16-bit Accumulator C = B:A (4-digit hex in Native Mode; 2-digit in Emulation)
;   X  : Alter 16-bit Index Register X (4-digit hex in Native Mode; 2-digit in Emulation)
;   Y  : Alter 16-bit Index Register Y (4-digit hex in Native Mode; 2-digit in Emulation)
;   S  : Alter 16-bit Stack Pointer SH:SL (4-digit hex input; SH=$01 if E=1)
;   J  : Alter Data Bank Register DBR (8-bit hex input)
;   W  : Alter 16-bit Direct Page Register DPR (4-digit hex input)
;   C  : Alter CPU Emulation Flag E (00=Native, 01=Emulation)
; ============================================================================

; --- Command '*' : Set Program Counter (and Program Bank) ---
CGPC:          JSR ADDIN        ; Prompt for and read 16/24-bit Hex Address into ADDR/ADDR_BANK
               BCS CGPC_ERR     ; If invalid input, handle error
CGPC0          JSR CGPC1        ; Transfer ADDR -> SAVPC & ADDR_BANK -> SAVPBR
               JMP CRLF         ; Print newline and return to monitor loop
CGPC_ERR       JMP GOERR        ; Jump to common error handler

; Helper: Copy 24-bit ADDR to SAVPC (and ADDR_BANK to SAVPBR)
CGPC1          LDA ADDR+1       ; Load High Byte of entered address
               STA SAVPC+1      ; Store to SAVPC High Byte
               LDA ADDR         ; Load Low Byte of entered address
               STA SAVPC        ; Store to SAVPC Low Byte
               LDA SAVE_EMU     ; Check if Emulation Mode (E=1) is active
               BNE CGPC1_EMU$
               LDA ADDR_BANK    ; Native Mode -> allow full 24-bit Program Bank
               STA SAVPBR
               RTS
CGPC1_EMU$:    STZ SAVPBR       ; Emulation Mode -> Program Bank is always $00
               RTS

; --- Command 'A' : Set Accumulator (16-bit in Native Mode, 8-bit in Emulation Mode) ---
CGA:           LDX #0           ; Slot 0 -> SAVA / SAVAH
               BRA CGREG16

; --- Command 'X' : Set Index Register X (16-bit in Native Mode, 8-bit in Emulation Mode) ---
CGX:           LDX #1           ; Slot 1 -> SAVX / SAVXH
               BRA CGREG16

; --- Command 'Y' : Set Index Register Y (16-bit in Native Mode, 8-bit in Emulation Mode) ---
CGY:           LDX #2           ; Slot 2 -> SAVY / SAVYH
               BRA CGREG16

; Shared helper for A (X=0), X (X=1), Y (X=2):
; - Native Mode (SAVE_EMU == 0): reads 4 hex digits into SAVAH+X (high) and SAVA+X (low)
; - Emulation Mode (SAVE_EMU != 0): reads 2 hex digits into SAVA+X and clears SAVAH+X
CGREG16:       JSR EQUAL        ; Print "=" prompt character
               LDA SAVE_EMU     ; Check Emulation Flag (0=Native, 1=Emulation)
               BNE CGREG8$
               JSR RD4          ; Read 4 hex digits into ADDR+1 (High) and ADDR (Low)
               BCS CG_ERR
               LDA ADDR
               STA SAVA,X       ; Store Low Byte (SAVA, SAVX, or SAVY)
               LDA ADDR+1
               STA SAVAH,X      ; Store High Byte (SAVAH, SAVXH, or SAVYH)
               RTS
CGREG8$:       JSR RD2          ; Emulation Mode -> read 2 hex digits (8-bit register)
               BCS CG_ERR
               STA SAVA,X       ; Store Low Byte
               STZ SAVAH,X      ; Clear High Byte ($00)
               RTS

; --- Command 'S' : Set 16-Bit Stack Pointer (SAVSH:SAVS) ---
CGS:           JSR EQUAL        ; Print "=" prompt character
               JSR RD4          ; Read 4 hex digits into ADDR (Low) / ADDR+1 (High)
               BCS CG_ERR       ; Invalid input -> retry via GOERR
               LDA ADDR
               STA SAVS         ; Store Stack Pointer Low (SL)
               LDA SAVE_EMU     ; Check if Emulation Mode (E=1) is active
               BNE CGS_EMU$
               LDA ADDR+1
               STA SAVSH        ; Native Mode -> store full Stack Pointer High (SH)
               RTS
CGS_EMU$:      LDA #0x01        ; Emulation Mode -> Stack High is always $01 ($01xx)
               STA SAVSH
               RTS


; --- Command 'P' : Set Processor Status ---
CGPS:          LDX #0           ; Index 0 corresponds to SAVPS offset
               BRA CGALL        ; Branch always to shared logic

; --- Command 'J' : Set Data Bank Register (SAVDBR) ---
CGDBR:         JSR EQUAL        ; Print "=" prompt character
               JSR RD2          ; Read 2 hex digits into A
               BCS CG_ERR
               STA SAVDBR       ; Store Data Bank Register
               RTS

; --- Command 'W' : Set 16-Bit Direct Page Register (SAVDPR) ---
CGDPR:         JSR EQUAL        ; Print "=" prompt character
               JSR RD4          ; Read 4 hex digits into ADDR (Low) / ADDR+1 (High)
               BCS CG_ERR
               LDA ADDR
               STA SAVDPR       ; Store Direct Page Low
               LDA ADDR+1
               STA SAVDPR+1     ; Store Direct Page High
               RTS

; --- Command 'C' : Set CPU Emulation Mode Flag (SAVE_EMU: 00 or 01) ---
CGEMU:         JSR EQUAL        ; Print "=" prompt character
               JSR RD2          ; Read 2 hex digits into A
               BCS CG_ERR
               CMP #0x02        ; Reject values >= 2 (only 00 or 01 valid)
               BCS CG_ERR
               STA SAVE_EMU
               BEQ CGEMU_DONE$  ; If 00 (Native), keep SAVSH and SAVPBR as-is
               LDA #0x01        ; If 01 (Emulation), enforce 6502 hardware constraints:
               STA SAVSH        ;   SH = $01 ($0100-$01FF stack)
               STZ SAVPBR       ;   PBR = $00 (Bank 0 execution)
CGEMU_DONE$:   RTS

CG_ERR:        JMP GOERR        ; Common error handler ('?' and retry)

; ============================================================================
; SHARED LOGIC: READ HEX AND STORE TO REGISTER SLOT (PS, A, X, Y)
; ============================================================================
CGALL:         JSR EQUAL        ; Print "=" prompt character
               JSR RD2          ; Read 2 ASCII chars, validate, pack into byte in A
               BCS GOERR        ; If Carry Set (Error), jump to retry handler
               STA SAVPS,X      ; Store packed byte into correct register slot
               RTS              ; Return to Monitor Loop

; ============================================================================
; HELPER: RD4 - READ 4 HEX DIGITS INTO ADDR+1 (HIGH) AND ADDR (LOW)
; ============================================================================
RD4:           JSR RD2          ; Read high byte (first 2 hex digits)
               BCS RD4_ERR$
               STA ADDR+1
               JSR RD2          ; Read low byte (next 2 hex digits)
               BCS RD4_ERR$
               STA ADDR
               CLC
RD4_ERR$:      RTS

; ============================================================================
; ERROR HANDLER: RETRY ON INVALID INPUT
; ----------------------------------------------------------------------------
; DESCRIPTION: Called when RD2 fails (e.g., non-hex char or premature CR).
;              Prints "?" and re-executes the current register alteration
;              command by jumping back to CGALL with the same X index.
; INPUT:       None (Preserves X from previous call)
; OUTPUT:      Loops until valid input is received
; CLOBBERS:    A, Flags
; ============================================================================
GOERR:         JSR QM           ; Print "?" error indicator
               BRA CGALL        ; Branch Always back to CGALL to retry

; ============================================================================
; COMMAND: SPACE - SHOW NEXT 16 MEMORY LOCATIONS
; ----------------------------------------------------------------------------
; DESCRIPTION: Advances the current memory address pointer by 16 bytes and
;              displays the contents of the new block. This allows the user
;              to "page down" through memory during an M (Memory Display)
;              or / (Alter Memory) session without re-entering addresses.
; INPUT:       ADDR = Current base address (updated by NXTADD)
; OUTPUT:      Prints 16 hex bytes starting at the new ADDR
; CLOBBERS:    A, X, Y, ADDR, CKSUM
; NOTE:        Falls through to MEIN (part of MEM command logic) to perform
;              the actual display loop. Reuses the standard 16-byte-per-line
;              formatting routine.
; ============================================================================
NXT16:         JSR BLANK        ; Print leading space separator
               LDY #16          ; Load offset: Advance pointer by 16 bytes
               JSR NXTADD       ; Add Y to ADDR (Updates ADDR -> ADDR + 16)
               JSR WRITAZ       ; Print the new Start Address in Hex
               JMP MEIN         ; Jump into MEM display loop to dump next 16 bytes

; ******* We could change this to insert BRK into the code and therefore be
;         able to run to a BRK instruction without requiring SS to be on.
; ============================================================================
; COMMAND: B - SET SOFT BREAKPOINT ADDRESS
; ----------------------------------------------------------------------------
; DESCRIPTION: Stores a 16-bit address in the Breakpoint List (BKS) for
;              software comparison during Single Step execution.
;              NOTE: This command does NOT modify user code or configure
;              hardware comparators. It relies on the CPLD's Single Step
;              feature to trigger an NMI after every instruction, allowing
;              the Monitor (NMIV3) to compare SAVPC against this list.
; INPUT:       User enters Break Number (0-3) and 4-digit Hex Address.
; OUTPUT:      Updates BKS array ($A4xx).
; CLOBBERS:    A, X, Y, ADDR, Flags
; CONSTRAINTS:
;   1. Only 4 breakpoints supported (Indices 0-3).
;   2. Addresses are stored as Low Byte at BKS+Offset, High Byte at BKS+Offset+1.
;   3. For breakpoints to work, Single Step MUST be enabled via the CPLD
;      soft-switch when 'G' is executed. If SS is off, these addresses are
;      ignored because the CPU never returns to the Monitor.
; ============================================================================
BRKA:          LDY #M8-M1       ; Load offset for "BRK" message string
               JSR KEP          ; Print "BRK" prompt
BRK1           JSR PSL          ; Print "/" separator
               JSR REDOUT       ; Read one character from input device
                                ; Expecting ASCII digit '0', '1', '2', or '3'
               SEC              ; Set Carry for subtraction
               SBC #0x30        ; Convert ASCII digit to binary value
                                ; '0'($30)->$00, '1'($31)->$01, etc.
               BMI BKERR$       ; If result < 0 (char < '0'), it's invalid
               CMP #4           ; Check if value >= 4
               BMI BKOK$        ; If value < 4 (i.e., 0, 1, 2, 3), it's valid
BKERR$         JSR QM           ; Print "?" error indicator
               BRA BRK1         ; Branch Always back to retry reading number

BKOK$          PHA              ; Save breakpoint slot index (0-3) on stack
               JSR ADDIN        ; Prompt for and read 16/24-bit Hex Address into ADDR_BANK:ADDR
                                ; Returns Carry Set if invalid input/format
               PLA              ; Retrieve saved slot index (0-3) from stack
               BCS BK02$        ; If ADDIN failed (Carry Set), skip storage and return
               TAX              ; X = slot index (0-3)
               LDA ADDR_BANK    ; Load Bank Byte of entered address
               STA BKS_BANK,X   ; Store in Breakpoint Bank List
               TXA
               ASL A            ; A = slot index * 2 (0, 2, 4, 6)
               TAX              ; X = word offset into BKS
               LDA ADDR         ; Load Low Byte of entered address
               STA BKS,X        ; Store in Breakpoint List (Base + Offset)
               LDA ADDR+1       ; Load High Byte of entered address
               STA BKS+1,X      ; Store in Breakpoint List (Base + Offset + 1)
BK02$          RTS              ; Return to Monitor Command Loop


; ============================================================================
; COMMAND: ? - DISPLAY CURRENT BREAKPOINT TABLE
; ----------------------------------------------------------------------------
; DESCRIPTION: Prints the addresses of all 4 configured software breakpoints
;              stored in the BKS array.
; INPUT:       None (Reads global BKS array)
; OUTPUT:      Prints 4 lines, each containing a 16-bit Hex address prefixed
;              by a space. Format: " XXXX"
; CLOBBERS:    A, X, Y, Flags
; NOTE:        Iterates through indices 0, 2, 4, 6 of the BKS array.
; ============================================================================
SHOW:          LDY #0           ; Y = word offset into BKS (0, 2, 4, 6)
               JSR CRLF         ; Print newline before listing

SH1$           JSR BLANK        ; Print leading space separator
               TYA
               LSR A            ; A = slot index (0..3)
               TAX
               LDA BKS_BANK,X   ; Load Bank Byte of BP(index)
               JSR NUMA         ; Print 2-digit hex Bank
               LDA #':'
               JSR OUTALL       ; Print ':' separator

               ; Load 16-bit Breakpoint Address from RAM
               LDX BKS,Y        ; Load Low Byte of BP(index) into X
               LDA BKS+1,Y      ; Load High Byte of BP(index) into A
               JSR WRAX         ; Print High then Low as 4 hex digits

               INY              ; Increment word offset by 2
               INY
               CPY #8           ; Processed all 4 slots (offsets 0-7)?
               BNE SH1$         ; If not done, loop back
               RTS              ; Return to Monitor Command Loop


; ============================================================================
; COMMAND: H - DISPLAY EXECUTION TRACE HISTORY
; ----------------------------------------------------------------------------
; DESCRIPTION: Shows the last 5 program counter values recorded during
;              single-stepping. The history is stored in a
;              circular buffer (HIST). This helps debug infinite loops or
;              unexpected jumps by showing the path taken.
; INPUT:       None (Reads global HIST array and HISTP pointer)
; OUTPUT:      Prints 5 lines, each containing a 16-bit Hex address.
;              Oldest entry at bottom, newest at top (depending on iteration).
; CLOBBERS:    A, X, Y, Flags, STIY+2 (temp counter)
; NOTE:        Uses NHIS helper to traverse the circular buffer backwards.
;              HIST stores Big Endian (High)(Low) for readability.
; ============================================================================
SHIS:          LDX #5           ; Set counter for 5 entries to display
               STX STIY+2       ; Store counter in temp RAM location

SHI1$          LDY HISTP        ; Load current History Pointer (0, 2, 4, 6, 8)

               JSR CRLF         ; Newline for each entry
               JSR BLANK        ; Leading space

               TYA
               LSR A            ; A = slot index (0..4)
               TAX
               LDA HIST_BANK,X  ; Load Bank byte for this history entry
               JSR NUMA         ; Print 2-digit hex Bank
               LDA #':'
               JSR OUTALL       ; Print ':' separator

               LDA HIST,Y       ; Load High byte of PC
               JSR NUMA         ; Convert to ASCII Hex and Output

               LDA HIST+1,Y     ; Load Low byte of PC
               JSR NUMA         ; Convert to ASCII Hex and Output

               ; --- Move to Next Entry in Ring ---
               JSR NHIS         ; Update Pointer in ring buffer

               DEC STIY+2       ; Decrement display counter
               BNE SHI1$        ; If more entries to show, loop
               RTS              ; Return to Monitor Command Loop


; ============================================================================
; HELPER: NHIS - ADVANCE HISTORY POINTER (Circular Buffer Walk)
; ----------------------------------------------------------------------------
; DESCRIPTION: Increments the History Pointer (HISTP) modulo 10.
;              Used by 'H' command to iterate through the history log.
; INPUT:       Y = Current Index into HIST array
; OUTPUT:      Y = Next Index (wrapped around at 10)
;              HISTP = Updated Global Pointer
; CLOBBERS:    A, Y, Flags
; ============================================================================
NHIS:          INY              ; Increment Index by 1
               INY              ; Increment Index by 1 (Total +2, moving to next word)

               CPY #10          ; Have we reached the end of the 10-byte buffer?
               BNE NH1$         ; No -> Skip wraparound

               LDY #0           ; Yes -> Wrap around to start of buffer

NH1$           STY HISTP        ; Save new pointer position to RAM
               RTS              ; Return to caller



; ============================================================================
; COMMAND: V - TOGGLE REGISTER DISPLAY FLAG (REGF)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles the flag that controls whether CPU registers are
;              displayed before each step/resume in the G command.
; INPUT:       None
; OUTPUT:      Prints "ON" or "OFF" status via KEP
; CLOBBERS:    A, X, Y, Flags, MONRAM,X (REGF location)
; NOTE:        Uses the shared TOGL subroutine.
; ============================================================================
REGT:          LDX #.byte0 REGF ; Load Low Byte of REGF address into X
               BRA TOGL         ; Branch Always to Shared Toggle Logic

; ============================================================================
; COMMAND: Z - TOGGLE DISASSEMBLY TRACE FLAG (DISFLG)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles the flag that controls whether the next instruction
;              is disassembled and displayed before execution in the G command.
; INPUT:       None
; OUTPUT:      Prints "ON" or "OFF" status via KEP
; CLOBBERS:    A, X, Y, Flags, MONRAM,X (DISFLG location)
; NOTE:        Uses the shared TOGL subroutine.
; ============================================================================
TRACE:         LDX #.byte0 DISFLG ; Load Low Byte of DISFLG address into X
               BRA TOGL           ; Branch Always to Shared Toggle Logic

; ============================================================================
; COMMAND: 4 - TOGGLE SOFT BREAKPOINT ENABLE FLAG (BKFLG)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles the global enable flag for software breakpoints.
;              When ON, the NMI handler checks SAVPC against the BKS list.
; INPUT:       None
; OUTPUT:      Prints "ON" or "OFF" status via KEP
; CLOBBERS:    A, X, Y, Flags, MONRAM,X (BKFLG location)
; NOTE:        Falls through to TOGL.
; ============================================================================
BRKK:          LDX #.byte0 BKFLG  ; Load Low Byte of BKFLG address into X
               ; Falls through to TOGL

; ============================================================================
; SUBROUTINE: TOGL - GENERIC FLAG TOGGLE UTILITY
; ----------------------------------------------------------------------------
; DESCRIPTION: Reads the byte at memory location pointed to by X (MONRAM+X).
;              If it is zero, sets it to non-zero (using ROR/SEC trick) and
;              prints "ON". If it is non-zero, clears it to zero and prints
;              "OFF". This allows a single routine to handle multiple boolean
;              flags located anywhere in Monitor RAM.
; INPUT:       X = Offset from MONRAM base ($A400 + X)
; OUTPUT:      Prints "ON" or "OFF" message
; CLOBBERS:    A, Y, Flags, MONRAM,X
; ============================================================================
TOGL:          LDA MONRAM,X     ; Load Current Flag State
               BEQ TOGL1        ; If Zero (OFF), branch to Turn ON logic

               ; --- TURN OFF ---
                                ; Prepare Zero
               STZ MONRAM,X     ; Store Zero to clear flag
BRK3:          LDY #M7-M1       ; Load offset for "OFF" message string
BRK2           JMP KEP          ; Print message and return to caller

TOGL1          ; --- TURN ON ---
               SEC              ; Set Carry Flag (Bit 0 = 1)
               ROR MONRAM,X     ; Rotate Right Memory Location
                                ; Bit 7 becomes 1 (from Carry).
                                ; Original bits shift right.
                                ; Result is guaranteed Non-Zero.
               LDY #M6-M1       ; Load offset for "ON" message string
               BRA BRK2         ; Branch Always to Print "ON"


; ============================================================================
; COMMAND: Q - TOGGLE SOFTWARE SINGLE STEP NMI (CPLD Bit 1)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles STEP_NMI_EN.
;              MUTUAL EXCLUSION: If turning ON, it automatically turns OFF
;              the Hardware BRK Trap (Bit 2) to prevent conflicts.
; INPUT:       None
; OUTPUT:      Prints "SS ON" or "SS OFF"
; CLOBBERS:    A, Y, Flags
; ============================================================================
CMD_Q:         LDA #BIT_STEP_EN    ; $02
               LDY #M_SS_ON-M1     ; " SS ON"
               LDX #M_SS_OFF-M1    ; " SS OFF"
               ; Fall through to CPLD_TOGGLE

; ============================================================================
; SUBROUTINE: CPLD_TOGGLE
; INPUT:  A = Bit Mask ($01,$02,$04,$08)
;         Y = Offset for "ON" message
;         X = Offset for "OFF" message
; OUTPUT: Prints message, updates HW.
; CLOBBERS: A, Flags, MASK_TMP, CPLD_SHADOW, CONFIG_REG_2
; PRESERVES: None required (Monitor loop resets context).
; ============================================================================
CPLD_TOGGLE:
               STA MASK_TMP        ; Save Bit Mask to ZP
               LDA CPLD_SHADOW     ; Load Current State
               EOR MASK_TMP        ; Toggle Bit
               BEQ SAVE_TO_HW$     ; If 0, bit is now OFF
                                   ; Handle Mutual Exclusion for
                                   ; Step($02)/Trap($04)
               CMP #0x02           ; Did we just turn ON Step?
               BEQ CLR_BRK$
               CMP #0x04           ; Did we just turn ON Trap?
               BEQ CLR_STEP$
               BRA SAVE_TO_HW$
CLR_BRK$
               AND #0xFB           ; Clear Bit 2 (Trap) from A
               BRA SAVE_TO_HW$
CLR_STEP$
               AND #0xFD           ; Clear Bit 1 (Step) from A
                                   ; No exclusions when turning OFF
SAVE_TO_HW$
               STA CPLD_SHADOW     ; Update Shadow
               STA CONFIG_REG_2    ; Update Hardware
                                   ; Select Message based on current state of the bit
               LDA CPLD_SHADOW
               AND MASK_TMP
               BEQ PRINT_OFF$
               JSR KEP             ; Y already contains "ON" message offset
               RTS
PRINT_OFF$                         ; X contains "OFF" message offset. Move to Y for KEP.
               TXA
               TAY
               JSR KEP
               RTS

; ============================================================================
; COMMAND: U - TOGGLE HARDWARE BRK TRAP (CPLD Bit 2)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles BRK_TRAP_EN.
;              MUTUAL EXCLUSION: If turning ON, it automatically turns OFF
;              the Software Single Step NMI (Bit 1) to prevent conflicts.
; INPUT:       None
; OUTPUT:      Prints "TRAP ON" or "TRAP OFF"
; CLOBBERS:    A, Y, Flags
; ============================================================================
CMD_U:         LDA #BIT_BRK_EN     ; $04
               LDY #M_TRAP_ON-M1   ; " TRAP ON"
               LDX #M_TRAP_OFF-M1  ; " TRAP OFF"
               BRA CPLD_TOGGLE
;
; ============================================================================
; COMMAND: O - TOGGLE SLOW CLOCK MODE (CPLD Bit 3)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles SLOW_MODE_EN.
;              ON (1): User code runs at ~1Hz. Monitor runs full speed.
;              OFF (0): Full speed everywhere.
; INPUT:       None
; OUTPUT:      Prints "SLOW ON" or "SLOW OFF"
; CLOBBERS:    A, Y, Flags
; ============================================================================
CMD_O:         LDA #BIT_SLOW_EN    ; $08
               LDY #M_SLOW_ON-M1   ; "SLOW ON"
               LDX #M_SLOW_OFF-M1  ; "SLOW OFF"
               BRA CPLD_TOGGLE
;
; ============================================================================
; COMMAND: F - TOGGLE FLASH WRITE ENABLE (CPLD Bit 0)
; ----------------------------------------------------------------------------
; DESCRIPTION: Toggles FLASH_WR_EN.
;              WARNING: Incorrect usage may corrupt firmware.
;              Default is OFF (0).
; INPUT:       None
; OUTPUT:      Prints "FLASH EN" or "FLASH DIS"
; CLOBBERS:    A, Y, Flags
; ============================================================================
CMD_F:         LDA #BIT_FLASH_EN   ; $01
               LDY #M_FLASH_EN-M1  ; "FLASH EN"
               LDX #M_FLASH_DIS-M1 ; "FLASH DIS"
               BRA CPLD_TOGGLE

; ============================================================================
; COMMAND: # - CLEAR ALL BREAKPOINTS
; ----------------------------------------------------------------------------
; DESCRIPTION: Writes zeros to all 4 breakpoint slots in the BKS array,
;              effectively disabling all soft breakpoints. Also toggles the
;              BKFLG to "OFF" for consistency.
; INPUT:       None
; OUTPUT:      BKS(0..7) = $00. Prints "OFF".
; CLOBBERS:    A, X, Flags
; NOTE:        Clears 8 bytes total (4 words * 2 bytes/word).
; ============================================================================
CLRBK:         LDA #0           ; Load Zero
               LDX #7           ; Clear 8 bytes of BKS (4 x 16-bit addresses)
RS20$          STA BKS,X
               DEX
               BPL RS20$
               LDX #3           ; Clear 4 bytes of BKS_BANK (4 bank bytes)
RS21$          STA BKS_BANK,X
               DEX
               BPL RS21$
               STZ BKFLG        ; Ensure soft breakpoints flag is OFF

               JMP BRK3         ; Print "OFF" and return

; ============================================================================
; COMMAND: K - DISASSEMBLE MEMORY (TRACE)
; ----------------------------------------------------------------------------
; DESCRIPTION: Disassembles a specified number of instructions starting from
;              the current Program Counter (SAVPC). It updates SAVPC to point
;              to the next instruction after each disassembly, allowing for
;              continuous stepping through code. Supports interruption via
;              Escape key and respects the instruction count limit set by GCNT.
; INPUT:       User enters Start Address (via ADDIN/CGPC0) and Count (via GCNT).
; OUTPUT:      Prints disassembled instructions to active output device.
;              Updates SAVPC to point to the next instruction location.
; CLOBBERS:    A, X, Y, SAVPC, LENGTH, Flags
; NOTE:        This command is often used in conjunction with Single Step mode
;              or as a standalone "Trace" utility to view code flow without
;              executing it. The LENGTH variable is updated by the DISASM
;              routine to indicate the size of the decoded instruction.
; ============================================================================
KDISA:         LDA #'*'         ; Prompt character for start address
               JSR OUTPUT       ; Send prompt to output device
               JSR ADDIN        ; Read 4-digit Hex Address into ADDR
               BCS KDISA        ; If invalid input, retry prompt

               JSR CGPC0        ; Transfer ADDR -> SAVPC (Set PC to start loc)

               JSR PSL          ; Print '/' separator
               JSR GCNT         ; Get Instruction Count (stores in COUNT/DONE logic)
               JSR CRLF         ; Newline before first instruction
               JMP JD2$         ; Jump directly to first disassembly step

; --- Main Disassembly Loop ---
JD1$           JSR RCHTTY       ; Poll UART for Escape/Space keys
                                ; - Escape: Aborts to Monitor (COMIN)
                                ; - Space: Continues loop
               BCC JD1_CONT$
               BRL COMIN       ; Abort disassembly to Monitor
JD1_CONT$
               JSR DONE         ; Check if instruction count has reached zero
               BEQ JD4$         ; If count == 0, exit loop and return

JD2$           JSR DISASM       ; Call Disassembler Engine
                                ; - Reads opcode at SAVPC
                                ; - Decodes mnemonic and operands
                                ; - Outputs formatted string to OUTALL
                                ; - Updates global variable LENGTH with
                                ;   the byte-size of the current instruction

               ; --- Advance Program Pointer ---
               LDA SAVPC        ; Load Low Byte of Current PC
               SEC              ; Set Carry for addition (+1 for next instr)
               ADC dp:LENGTH    ; Add length of just-disassembled instruction
               STA SAVPC        ; Store new Low Byte back to SAVPC
               BCC JD3$         ; If no carry out of low byte, skip high inc
               INC SAVPC+1      ; Increment High Byte of PC

JD3$           JSR CRLF         ; Print Carriage Return + Line Feed
                                ; Ensures clean separation between instructions
               BRA JD1$         ; Loop back to check count/interrupts

JD4$           RTS              ; Return to Monitor Command Loop


; ============================================================================
; COMMAND: 1 - COPY LANGUAGE ROM FROM FLASH INTO BANK 0 SRAM
; ----------------------------------------------------------------------------
; Prompts "LANG=" and copies the chosen Language ROM image from Flash
; ($21xxxx-$24xxxx) into its Bank 0 SRAM execution window:
;   B = BASIC           ($21:B000 -> $00:B000,  8 KB)
;   A = Assembler       ($21:D000 -> $00:D000,  4 KB)
;   F = Forth+Mathpack  ($22:B000 -> $00:B000, 12 KB)
;   L = PL/65           ($23:B000 -> $00:B000,  8 KB)
;   P = Pascal (all)    ($24:4000 -> $00:4000, 16 KB + $24:B000 -> $00:B000, 4 KB)
; ============================================================================
LANGSW:         LDY #M_LANG-M1
                JSR KEPR                ; Print "LANG=" and read uppercase char in A
                JSR OUTPUT              ; Echo selected language key

                CMP #'B'
                BEQ LSW_BASIC$
                CMP #'A'
                BEQ LSW_ASM$
                CMP #'F'
                BEQ LSW_FORTH$
                CMP #'L'
                BEQ LSW_PL65$
                CMP #'P'
                BEQ LSW_PASCAL$
                JMP QM                  ; Invalid selection -> print '?'

LSW_BASIC$:     LDA #0x21               ; Source Flash Bank $21
                LDX #0xB0               ; $B000
                LDY #0x20               ; 8 KB ($2000)
                BRA LSW_DO_COPY$

LSW_ASM$:       LDA #0x21               ; Source Flash Bank $21
                LDX #0xD0               ; $D000
                LDY #0x10               ; 4 KB ($1000)
                BRA LSW_DO_COPY$

LSW_FORTH$:     LDA #0x22               ; Source Flash Bank $22 (Forth + Mathpack)
                LDX #0xB0               ; $B000-$DFFF
                LDY #0x30               ; 12 KB ($3000)
                BRA LSW_DO_COPY$

LSW_PL65$:      LDA #0x23               ; Source Flash Bank $23
                LDX #0xB0               ; $B000
                LDY #0x20               ; 8 KB ($2000)
                BRA LSW_DO_COPY$

LSW_PASCAL$:    LDA #0x24               ; Copy 16 KB Pascal P2-P5 ($24:4000 -> $00:4000)
                LDX #0x40               ; $4000
                LDY #0x40               ; 16 KB ($4000)
                JSR FLASH_TO_B0
                LDA #0x24               ; Copy 4 KB Pascal P6 ($24:B000 -> $00:B000)
                LDX #0xB0               ; $B000
                LDY #0x10               ; 4 KB ($1000)
                ; Fall through to LSW_DO_COPY$

LSW_DO_COPY$:   JSR FLASH_TO_B0
                JMP CRLF

; ============================================================================
; HELPER: FLASH_TO_B0 - Copy Page-Aligned ROM Block from Flash Bank to Bank $00
; ----------------------------------------------------------------------------
; Input (8-bit M=1, X=1, Native Mode E=0, DBR=$00):
;   A = Source Flash bank ($21..$24)
;   X = Page-aligned start high byte ($40 for $4000, $B0 for $B000, $D0 for $D000)
;   Y = Page-aligned byte length high byte ($10 = 4KB, $20 = 8KB, $30 = 12KB, $40 = 16KB)
; Preserves: DBR = $00, M=1, X=1
; ============================================================================
FLASH_TO_B0:    ; Build 6-byte MVN routine in INBUF ($A4B2-$A4B7):
                ;   +0: $8B        (PHB - save DBR=$00 AFTER JSR return addr)
                ;   +1: $54        (MVN opcode)
                ;   +2: $00        (Destination bank = $00)
                ;   +3: src_bank   (Source Flash bank in A)
                ;   +4: $AB        (PLB - restore DBR = $00)
                ;   +5: $60        (RTS - returns to Bank 0 caller)
                STA INBUF+3             ; Store source Flash bank
                LDA #0x8B               ; PHB
                STA INBUF
                LDA #0x54               ; MVN opcode
                STA INBUF+1
                LDA #0x00               ; Destination bank = $00
                STA INBUF+2
                LDA #0xAB               ; PLB
                STA INBUF+4
                LDA #0x60               ; RTS
                STA INBUF+5

                ; Build 16-bit start address (start_hi << 8) in C
                TXA                     ; Start high byte -> A
                XBA                     ; Move to B (high byte of 16-bit C)
                LDA #0x00               ; Low byte = $00 -> C = start_hi:$00
                REP #0x20               ; 16-bit A (M=0) BEFORE PHA so 2 bytes are pushed!
                PHA                     ; Push 16-bit start address onto stack
                SEP #0x20               ; Back to 8-bit A (M=1) to read Y

                ; Build 16-bit byte count - 1 ((len_hi << 8) - 1) in C
                TYA                     ; Length high byte -> A
                XBA                     ; Move to B
                LDA #0x00               ; Low byte = $00 -> C = len_hi:$00
                REP #0x30               ; 16-bit A, X, Y (M=0, X=0)
                DEC A                   ; A = byte_count - 1 for MVN
                PLX                     ; Pull full 16-bit start address into X
                TXY                     ; Y = 16-bit dest offset (start_hi:$00)

                JSR INBUF               ; Execute PHB / MVN / PLB / RTS in Bank 0 RAM

                SEP #0x30               ; Restore 8-bit A, X, Y (M=1, X=1)
                RTS


;=============================================================================
; SUBROUTINES / HELPERS FOR Commands
;=============================================================================

; ============================================================================
; SUBROUTINE: GCNT - GET # OF LINES COUNT FOR GO-COMMAND, LIST-COMMAND
; ----------------------------------------------------------------------------
; Reads a decimal number from the input device.
; Stores the result in the global variable 'COUNT'.
;
; Special Cases:
;   - If <SPACE> ($20) is pressed: COUNT becomes $2C (Decimal 44).
;     This acts as the "FOREVER" / "RUN TO END" flag for commands like LST/DUMP.
;   - If <CR> ($0D) is pressed: COUNT becomes $01.
;     This typically means "Process exactly one item" or default behavior.
;   - Otherwise: The packed hex value read by RD2 is stored directly.
; Input: None
; Output: # of lines stored in binary in COUNT
; Clobbers: A, X, Y
; ============================================================================
GCNT:          JSR RD2         ; READ TWO CHR & PACK THEM INTO ONE BYTE
               BCC GCN1$
               EOR #0x0C        ; (SPACE)---> $2C ,(CR)----> $01
GCN1$          STA COUNT
               RTS

; ============================================================================
; SUBROUTINE: DONE - CHECK AND DECREMENT OPERATION COUNT
; ----------------------------------------------------------------------------
; DESCRIPTION:
;   Checks the global 'COUNT' variable to determine if a multi-line operation
;   (such as LIST, DUMP, or DISASSEMBLE) should continue or terminate.
;
;   The 'COUNT' variable holds a BCD-encoded number representing the remaining
;   lines/records to process. Special sentinel values control flow:
;     - $2C : "FOREVER" / Infinite Loop (triggered by SPACEBAR input).
;     - $00 : End of Operation (returns Zero Flag set).
; ============================================================================
DONE:          LDA COUNT       ; Load current operation count
               CMP #0x2C       ; Check for "FOREVER" sentinel ($2C)
               BEQ DON1$       ; If forever, skip decrement and return

               SED             ; Enter Decimal Mode for BCD subtraction
               SEC             ; Set Carry for subtraction
               SBC #1          ; Subtract 1 from COUNT
               CLD             ; Exit Decimal Mode (Restore Binary)
               STA COUNT       ; Save updated count back to memory
               RTS             ; Return (A holds old count, Z reflects result)

DON1$          LDA #0x2C       ; Reload "FOREVER" sentinel into A
               RTS             ; Return with Z=0 (since $2C != 0)

FROM:          LDY #M1-M1      ; PRINT 'FROM='
               BEQ TO1

TO:            LDY #M3-M1      ; PRINT 'TO='
TO1            JSR KEP
               JMP ADDNE       ; GET ADDRESS

; ============================================================================
; SUBROUTINE: KEP - PRINT MESSAGE FROM TABLE
; ----------------------------------------------------------------------------
; DESCRIPTION: Outputs characters from the message table starting at
;              index Y until a byte with MSB=1 is encountered. The MSB is
;              stripped before output, serving as an end-of-string marker.
; INPUT:       Y = Offset from M1 base address
; OUTPUT:      None (Side effect: Prints to active output device via OUTPUT)
; PRESERVES:   X (Y is modified during execution)
; ============================================================================
KEP:           LDA M1,Y        ; Load next character from message table
               PHA             ; Save original byte (with MSB flag)
               AND #0x7F       ; Strip off MSB (data mask)
               JSR OUTPUT      ; Send character to output device
               INY             ; Advance to next character in table
               PLA             ; Retrieve saved original byte
               BPL KEP         ; If MSB was 0, continue loop; else return
               RTS             ; Return when terminator found

; ============================================================================
; SUBROUTINES: PROMPT, QM, EQUAL, PSL, BLANK2, BLANK
; PRINT ASTERISK, HASH, EQUAL, SLASH, SPACE TO TERMINAL
; ----------------------------------------------------------------------------
; DESCRIPTION: Outputs '*', '#', '=', '/', ' ' to the terminal. Used as
;              a standard prompt indicator.
; INPUT:       None
; OUTPUT:      Sends character via OUTPUT routine
; SIDE EFFECTS: Modifies A, preserves X, Y
; ============================================================================
PROMPT:        LDA #'*'         ; Load asterisk character
PROMPT_1       JMP OUTPUT       ; Send to terminal (shared entry point)

QM:            LDA #'?'         ; Load question mark
               BRA PROMPT_1     ; Always branch to PROMPT_1 (print '?')

EQUAL:         LDA #'='         ; Load equals sign
               BRA PROMPT_1     ; Always branch to PROMPT_1 (print '=')

PSL:           LDA #'/'         ; Load '/' character
               BRA PROMPT_1     ; Always branch to PROMPT_1 (print '/')

BLANK2:        LDA #' '         ; TWO SPACES
               JSR OUTPUT
BLANK:         LDA #' '         ; Load SPACE
               BNE PROMPT_1     ; JMP OUTPUT

; ============================================================================
; SUBROUTINE: WHEREI - SET ACTIVE INPUT DEVICE
; ----------------------------------------------------------------------------
; DESCRIPTION: Prompts the user to select an input source (e.g., SD-Card,
;              or User Routine). Stores the selected character in INFLG.
;              If 'U' is selected, it invokes the user-defined input setup
;              routine via the UIN vector.
; INPUT:       None (Prompts via KEP/KEPR)
; OUTPUT:      INFLG = Selected Device Character
; CLOBBERS:    A, Y
; NOTE:        Requires UIN vector ($A888) to be initialized if 'U' is used.
; ============================================================================
WHEREI:        LDY #M9-M1      ; Load offset for "IN= " message
               JSR KEPR        ; Print prompt and read one char from KB/TTY
               STA INFLG       ; Store selected device ID in global flag

               ; Check if SD-Card INPUT
               CMP #'T'
               BNE WHRI_U$
               JSR SD_OPEN_IN
               BCC WHRI_OK$
               LDA #' '         ; Open failed -> revert INFLG to Keyboard
               STA INFLG
WHRI_OK$:      RTS

WHRI_U$        CMP #'U'        ; Did user select "User" routine?
               BNE WHE3$       ; No, just return with new setting

               CLC             ; Clear Carry (Signal successful init needed?)
               JMP (UIN)       ; Jump indirect to User Input Setup Vector
                               ; (UIN points to $0108/$0109 in RAM)
WHE3$          RTS             ; Return to caller

; ============================================================================
; SUBROUTINE: WHEREO - SET ACTIVE OUTPUT DEVICE
; ----------------------------------------------------------------------------
; DESCRIPTION: Prompts the user to select an output destination (e.g., Terminal,
;              Printer, or User Routine). Stores the selected character in OUTFLG.
;              If 'U' is selected, it invokes the user-defined output setup
;              routine via the UOUT vector. Otherwise, sends a CR/LF
; INPUT:       None (Prompts via KEP/KEPR)
; OUTPUT:      OUTFLG = Selected Device Character
; CLOBBERS:    A, Y
; NOTE:        Requires UOUT vector ($A88A) to be initialized if 'U' is used.
; ============================================================================
WHEREO:        LDY #M10-M1     ; Load offset for "OUT= " message
               JSR KEPR        ; Print prompt and read one char from KB/TTY
               STA OUTFLG      ; Store selected device ID in global flag

               ; Check for SD-Disk output
               CMP #'T'
               BNE WHRO_U$
               JSR SD_OPEN_OUT
               BCC WHRO_OK$
               LDA #' '         ; Open failed -> revert OUTFLG to Terminal
               STA OUTFLG
WHRO_OK$       RTS

WHRO_U$        CMP #'U'        ; Did user select "User" routine?
               BNE WHRO4$      ; No, fall through to default init

               CLC             ; Clear Carry (Signal init needed, no CHR)
               JMP (UOUT)      ; Jump indirect to User Output Setup Vector
                               ; (UOUT points to $A88A/$A88B in RAM)
WHRO4$         JMP CRLF        ; Default: Send CR+LF

; ============================================================================
; SUBROUTINE: OUTALL - ROUTE CHARACTER TO ACTIVE OUTPUT DEVICE
; ----------------------------------------------------------------------------
; DESCRIPTION: Dispatches the byte in Accumulator (A) to the output device
;              specified by the global flag 'OUTFLG'. Supports User Routines,
;              Terminal/Display, or Null Device ('X').
; INPUT:       A = Character to output
;              OUTFLG = Active Device ID ('U'=User, 'X'=Null, Others=Terminal)
; OUTPUT:      Character sent to selected device
; CLOBBERS:    A, Flags (via CMP/JMP side effects)
; NOTES:
;   1. If OUTFLG='U': Jumps indirectly to UOUT vector. The user routine MUST
;      consume the stacked argument (PHA was executed before jump).
;   2. If OUTFLG='X': Discards the character (PLA/RTS).
;   3. Default: Routes to OUTPUT routine (Terminal/UART).
; ============================================================================
OUTALL:        PHA              ; Push full 8-bit char onto stack (preserves A for dispatch)
               LDA OUTFLG       ; Load active output device flag

               ; --- Check for SD-Disk output ---
               CMP #'T'
               BNE OUTA_U$
               PLA              ; Restore full 8-bit byte (with bit 7 intact!)
               JMP SD_PUTC      ; Tail-call Bank 0 wrapper

               ; --- Check for User Defined Routine ---
OUTA_U$        CMP #'U'         ; Is target "User"?
               BNE OUTA4$       ; No, check next option
               SEC              ; Set Carry
                                ; (Signal to user that CHR is on stack)
               JMP (UOUT)       ; Jump to User Output Vector ($010A/$010B)
                                ; NOTE: User routine must PLA the character!

               ; --- Check for Null Device (Eat It) ---
OUTA4$         CMP #'X'         ; Is target "None/Eat"?
               BNE OUT1$        ; No, route to terminal
               PLA              ; Pop char (discard it)
               RTS              ; Return silently

               ; --- Route to Terminal/Default ---
OUT1$          PLA              ; Pop char back into A
               AND #0x7F        ; Strip MSB so high-bit chars become clean ASCII
               JMP OUTPUT       ; Tail-call to standard output handler

; ============================================================================
; SUBROUTINE: CRLF - SEND CARRIAGE RETURN AND LINE FEED
; ----------------------------------------------------------------------------
; DESCRIPTION: Outputs a CR ($0D) followed by an LF ($0A) to the active
;              output device defined in OUTFLG.
; INPUT:       None
; OUTPUT:      Sends 2 characters via OUTALL
; CLOBBERS:    A
; ============================================================================
CRLF:
CRLF_1:        LDA #CR          ; Load Carriage Return ($0D)
               JSR OUTALL       ; Send CR to active device
               LDA #LF          ; Load Line Feed ($0A)
               JMP OUTALL       ; Send LF and return to caller (Tail Call)

; ============================================================================
; SUBROUTINE: WRAX - WRITE ACCUMULATOR AND X REGISTER AS HEX
; ----------------------------------------------------------------------------
; DESCRIPTION: Prints the contents of A and X as four hexadecimal digits
;              (AA XX) to the active output device. Useful for register dumps.
; INPUT:       A = First byte, X = Second byte
; OUTPUT:      Sends 4 ASCII characters via OUTALL
; CLOBBERS:    A, Y (via NUMA/NOUT), Flags
; NOTE:        Calls NUMA twice. The first call prints A, the second prints X.
; ============================================================================
WRAX:          JSR NUMA         ; Print Accumulator (A) as 2 hex chars
               TXA              ; Transfer X to A
               JMP NUMA         ; Print former X value (now in A) as 2 hex chars

; ============================================================================
; SUBROUTINE: NUMA - CONVERT BYTE TO TWO ASCII HEX DIGITS AND OUTPUT
; ----------------------------------------------------------------------------
; DESCRIPTION: Takes the byte in A, splits it into high and low nibbles,
;              converts each to its ASCII representation ('0'-'9', 'A'-'F'),
;              and sends them to the output device via OUTALL.
; INPUT:       A = Byte to convert ($00-$FF)
; OUTPUT:      Sends 2 ASCII characters via OUTALL
; CLOBBERS:    A, Flags
; INTERNAL:    Uses NOUT helper for nibble conversion.
; ============================================================================
NUMA:          PHA              ; Save original byte (low nibble source)
               LSR A            ; Shift right 4 times to isolate High Nibble
               LSR A
               LSR A
               LSR A
               JSR NOUT         ; Convert High Nibble to ASCII and Output

               PLA              ; Restore original byte
               AND #0x0F        ; Mask off upper bits, keep Low Nibble

; FALL THROUGH TO NOUT FOR LOW NIBBLE CONVERSION

; ============================================================================
; HELPER: NOUT - CONVERT 4-BIT NIBBLE TO ASCII AND SEND
; ----------------------------------------------------------------------------
; DESCRIPTION: Converts the lower 4 bits of A into an ASCII character
;              representing a hex digit (0-9, A-F) and outputs it.
; INPUT:       A = Nibble value ($00-$0F)
; OUTPUT:      Sends 1 ASCII character via OUTALL
; CLOBBERS:    A, Flags
; LOGIC:       Adds $30 ('0'). If result > '9' ($39), adds 6 more to reach 'A'.
; ============================================================================
NOUT:          CLC              ; Clear Carry for clean addition
               ADC #0x30        ; Add ASCII offset for '0'
               CMP #0x3A        ; Compare with ':' (one past '9')
               BCC LT10$        ; If < ':', it's 0-9, skip adjustment
               ADC #0x06        ; Else, add 6 to shift from ':' range to 'A'-'F'
LT10$          JMP OUTALL       ; Send character to active output device

; ============================================================================
; SUBROUTINE: RD2 - READ TWO HEX DIGITS AND PACK INTO ONE BYTE
; ----------------------------------------------------------------------------
; DESCRIPTION: Reads two ASCII characters from the input device, validates
;              them as hexadecimal digits (0-9, A-F), and packs them into a
;              single byte (High Nibble = 1st Char, Low Nibble = 2nd Char).
;              Handles special cases for Space, CR, and Dot.
; INPUT:       None (Reads from active input device via REDOUT)
; OUTPUT:      A = Packed Byte ($00-$FF)
;              Carry Clear (CLC) on Success.
;              Carry Set (SEC) if Input was Space, CR, Dot, or Invalid Hex.
; CLOBBERS:    A, X, Y, Flags
; NOTES:       Used primarily by memory alteration commands (/ and .) to
;              enter hex values quickly. '.' is treated equivalent to ' '.
; ============================================================================
RD2:           JSR REDOUT       ; Read first character (with echo/rubout)
               CMP #0xD         ; Is it Carriage Return?
               BEQ RSPAC        ; Yes -> Signal "Done/Space" condition

               CMP #' '         ; Is it Space?
               BEQ RSPAC        ; Yes -> Signal "Skip/Default" condition

               CMP #'.'         ; Is it Dot?
               BNE RD1$         ; No -> Proceed to pack
               LDA #0x20        ; Yes -> Treat as Space
               BRA RSPAC        ; Branch always to signal Space condition

RD1$           JSR HEX          ; 1st char -> Clears STIY+2 and sets High Nibble!
               BCS RSPAC        ; If invalid hex digit, signal error/space

               JSR REDOUT       ; Read second character
               JMP PACK         ; Pack 2nd char into Low Nibble and return
                               ; (PACK sets CLC on success, SEC on failure)

; ============================================================================
; SUBROUTINE: HEX - CONVERT ASCII CHAR AND PLACE IN HIGH NIBBLE OF BYTE
; ----------------------------------------------------------------------------
; DESCRIPTION: Converts ASCII character in A ('0'-'9', 'A'-'F', 'a'-'f')
;              into a 4-bit nibble, places it into the HIGH nibble of STIY+2,
;              and returns the partial byte in A.
; INPUT:       A = ASCII Character
; OUTPUT:      A = STIY+2 = (Nibble << 4)
;              Carry Clear (CLC) on Success
;              Carry Set (SEC) via RSPAC on Invalid Hex Character
; CLOBBERS:    A, Flags, STIY+2
; ============================================================================
HEX:           STZ STIY+2          ; Reset accumulator byte to $00
               JSR HEX_TO_NIBBLE   ; Convert ASCII -> binary ($00-$0F)
               BCS RSPAC           ; If invalid, exit with Carry Set
               ASL A               ; Shift nibble to upper 4 bits
               ASL A
               ASL A
               ASL A
               STA STIY+2          ; Store in High Nibble of STIY+2
               CLC                 ; Return Success
               RTS

; ============================================================================
; SUBROUTINE: PACK - CONVERT ASCII CHAR AND MERGE INTO LOW NIBBLE OF BYTE
; ----------------------------------------------------------------------------
; DESCRIPTION: Converts ASCII character in A, merges it with the existing
;              high nibble in STIY+2, and returns the full 8-bit byte in A.
; INPUT:       A = ASCII Character
;              STIY+2 = Previous High Nibble (from HEX or earlier PACK)
; OUTPUT:      A = STIY+2 = (STIY+2 & $F0) | Nibble
;              Carry Clear (CLC) on Success
;              Carry Set (SEC) via RSPAC on Invalid Hex Character
; CLOBBERS:    A, Flags, STIY+2
; ============================================================================
PACK:          JSR HEX_TO_NIBBLE   ; Convert ASCII -> binary ($00-$0F)
               BCS RSPAC           ; If invalid, exit with Carry Set
               ORA STIY+2          ; Merge new low nibble with saved high nibble
               STA STIY+2          ; Store combined byte back
               CLC                 ; Return Success
               RTS

; ============================================================================
; HELPER: RSPAC - SIGNAL ERROR OR DELIMITER
; ============================================================================
RSPAC:         SEC                 ; Carry Set = Error / Non-Hex
               RTS

; ============================================================================
; ROUTINE: ADDIN - Prompt and Read Hex Address
; OUTPUT: Carry = 0 on Success (Address in ADDR/ADDR+1)
;         Carry = 1 on Syntax Error (prints '@')
; ============================================================================
ADDIN:          JSR EQUAL           ; Print "=" prompt
ADDNE:          LDY #0              ; Y = Character index into INBUF

; --- Step 1: Read and buffer up to 8 characters ---
ADDN1:          JSR GETTTY          ; Get raw byte in A (UART Read)
                AND #0x7F           ; Strip parity/high bit

                ; --- Check Escape (Abort to Prompt) ---
                CMP #ESCAPE         ; Is it ESC ($1B)?
                BEQ ADDN_ESC$       ; Yes -> Abort command immediately

                ; --- Convert lowercase to uppercase ---
                CMP #'a'
                BCC ADDN_UPPER$
                CMP #'z'+1
                BCS ADDN_UPPER$
                AND #0x5F            ; Force Uppercase
                ; --- Check Line Terminators ---
ADDN_UPPER$     CMP #0x0D            ; Carriage Return?
                BEQ ADDN_DONE$
                CMP #0x0A            ; Line Feed?
                BEQ ADDN1
                CMP #' '            ; Space?
                BEQ ADDN_DONE$

                ; --- Check Rubout / Backspace ---
                CMP #0x08            ; Backspace (BS)?
                BEQ ADDN_RUB$
                CMP #0x7F            ; Delete (DEL)?
                BEQ ADDN_RUB$

                ; --- Normal Character Handling ---
                CPY #8              ; Limit address input to 8 characters
                BCS ADDN1           ; Ignore extra characters beyond buffer limit

                STA INBUF,Y         ; Store into line buffer
                INY                 ; Advance buffer pointer
                JSR OUTPUT          ; Echo character to console
                BRA ADDN1

ADDN_ESC$       JMP COMIN           ; Abort to Monitor Command Loop

; --- Rubout Handler ---
ADDN_RUB$       CPY #0
                BEQ ADDN1           ; At start of line, nothing to erase
                DEY                 ; Step back in buffer
                LDA #0x08            ; Send Backspace
                JSR OUTPUT
                LDA #' '            ; Erase character on terminal
                JSR OUTPUT
                LDA #0x08            ; Reposition cursor
                JSR OUTPUT
                BRA ADDN1

; --- Step 2: Terminate Input ---
ADDN_DONE$      TYA
                BNE PARSE_ADDR      ; If characters were typed, parse them

                ; --- Empty Input: Default to $0200 (Bank 0) ---
                LDA #0x00
                STA ADDR
                STA ADDR_BANK       ; Clear bank byte for empty input
                LDA #0x02
                STA ADDR+1
                STA CKSUM           ; Indicate we got an address
                CLC                 ; Success
                RTS

; ============================================================================
; ROUTINE: PARSE_ADDR - Parse Hex String in INBUF into ADDR (24-bit)
; ----------------------------------------------------------------------------
; Accepts the following formats:
;   1-4 hex digits         -> 16-bit address, ADDR_BANK = DEFAULT_BANK (0)
;   5-6 hex digits         -> 24-bit: upper nibbles = bank, lower 4 = offset
;   BB:XXXX  or BKBB:XXXX  -> Explicit bank:offset (colon separator)
; INPUT:  Y = Number of valid characters entered (already uppercased in INBUF)
; OUTPUT: Carry = 0 (ADDR + ADDR_BANK loaded)
;         Carry = 1 (Invalid hex character encountered)
; ============================================================================
PARSE_ADDR:     STY CPIY+3          ; Save total input length
                STZ ADDR            ; Initialize 24-bit result = $00:0000
                STZ ADDR+1
                STZ ADDR_BANK

                ; --- Step 1: Scan for colon separator ---
                LDX #0
SCAN_COLON$     CPX CPIY+3          ; Reached end of input?
                BCS NO_COLON$       ; Yes -> no colon found
                LDA INBUF,X
                CMP #':'
                BEQ FOUND_COLON$
                INX
                BRA SCAN_COLON$

; --- No colon: check length for 16-bit vs 24-bit ---
NO_COLON$       LDY CPIY+3          ; Restore character count
                CPY #5              ; 5 or 6 digits -> 24-bit
                BCS PARSE_24$

                ; 1-4 digits -> 16-bit parse, bank = DEFAULT_BANK
                LDA DEFAULT_BANK
                STA ADDR_BANK
                LDY #0
PARSE_16$       LDA INBUF,Y
                JSR HEX_TO_NIBBLE
                BCS PARSE_ERR$
                PHA
                LDX #4
SHIFT_16$       ASL ADDR
                ROL ADDR+1
                DEX
                BNE SHIFT_16$
                PLA
                ORA ADDR
                STA ADDR
                INY
                CPY CPIY+3
                BCC PARSE_16$
                BRA PARSE_OK$

                ; 5-6 digits -> shift all into ADDR_BANK:ADDR+1:ADDR
PARSE_24$       LDY #0
PARSE_24L$      LDA INBUF,Y
                JSR HEX_TO_NIBBLE
                BCS PARSE_ERR$
                PHA
                LDX #4
SHIFT_24$       ASL ADDR
                ROL ADDR+1
                ROL ADDR_BANK
                DEX
                BNE SHIFT_24$
                PLA
                ORA ADDR
                STA ADDR
                INY
                CPY CPIY+3
                BCC PARSE_24L$

PARSE_OK$       STZ CKSUM           ; Mark that an address was entered
                CLC                 ; Return Success
                RTS

PARSE_ERR$      LDA #'@'
                JSR OUTPUT          ; Print '@'
                JSR CRLF            ; New line
                SEC                 ; Flag error
                RTS

; --- Colon found at position X: parse bank:offset ---
FOUND_COLON$    ; Check for optional "BK" prefix
                CPX #3              ; Need at least 3 chars before colon for "BKnn"
                BCC NO_PREFIX$
                LDA INBUF
                CMP #'B'
                BNE NO_PREFIX$
                LDA INBUF+1
                CMP #'K'
                BNE NO_PREFIX$
                ; "BK" prefix found -> bank digits start at position 2
                LDY #2
                BRA PARSE_BANK$

NO_PREFIX$      LDY #0              ; Bank digits start at position 0

                ; Parse bank hex digits (from Y up to X-1)
PARSE_BANK$     CPY CPIY+3          ; Safety check
                BCS PARSE_ERRC$     ; -> error
                TXA                 ; X = colon position
                STA CPIY+2          ; Save colon position temporarily
BANK_LOOP$      CPY CPIY+2          ; Reached colon?
                BCS BANK_DONE$
                LDA INBUF,Y
                JSR HEX_TO_NIBBLE
                BCS PARSE_ERRC$     ; -> error
                PHA
                ASL ADDR_BANK       ; Shift bank left 4 bits
                ASL ADDR_BANK
                ASL ADDR_BANK
                ASL ADDR_BANK
                PLA
                ORA ADDR_BANK
                STA ADDR_BANK
                INY
                BRA BANK_LOOP$

BANK_DONE$      ; Parse offset after colon (position X+1 to end)
                LDX CPIY+2          ; X = colon position
                INX                 ; Skip past colon
                LDY CPIY+3          ; Y = total length
                STY CPIY+2          ; End marker
OFFSET_LOOP$    CPX CPIY+2
                BCS PARSE_OKC$
                LDA INBUF,X
                JSR HEX_TO_NIBBLE
                BCS PARSE_ERRC$
                PHA
                LDY #4
SHIFT_OFF$      ASL ADDR
                ROL ADDR+1
                DEY
                BNE SHIFT_OFF$
                PLA
                ORA ADDR
                STA ADDR
                INX
                BRA OFFSET_LOOP$

PARSE_OKC$      STZ CKSUM           ; Mark that an address was entered
                CLC
                RTS

PARSE_ERRC$     LDA #'@'
                JSR OUTPUT
                JSR CRLF
                SEC
                RTS

; ============================================================================
; HELPER: HEX_TO_NIBBLE - Convert ASCII char in A to 4-bit binary
; OUTPUT: Carry = 0: Valid nibble in A ($00-$0F)
;         Carry = 1: Not a valid hex character
; ============================================================================
HEX_TO_NIBBLE:  CMP #'0'
                BCC NIB_FAIL$       ; < '0'
                CMP #'9'+1
                BCC NIB_DIGIT$      ; '0' through '9'
                CMP #'A'
                BCC NIB_FAIL$       ; ':' through '@'
                CMP #'F'+1
                BCC NIB_HEX_UPPER$  ; 'A' through 'F'
                CMP #'a'
                BCC NIB_FAIL$       ; 'G' through '`'
                CMP #'f'+1
                BCS NIB_FAIL$       ; > 'f'

                ; And in lowercase:
                SEC
                SBC #0x57            ; 'a' ($61) - $57 = $0A
                CLC
                RTS

NIB_HEX_UPPER$  SEC                 ; Ensure Carry=1 for exact subtraction
                SBC #0x37            ; 'A' ($41) - $37 = $0A
                CLC
                RTS

NIB_DIGIT$      SEC
                SBC #'0'            ; '0' ($30) - $30 = $00
                CLC
                RTS

NIB_FAIL$       SEC                 ; Flag error
                RTS

; ============================================================================
; SUBROUTINE: MEMERR - REPORT MEMORY WRITE FAILURE
; ----------------------------------------------------------------------------
; DESCRIPTION: Outputs a Carriage Return, increments the current address
;              pointer (ADDR) by Y, prints "MEM FAIL", displays the failed
;              address, and returns to the main command loop. Used when
;              SADDR detects that memory is not writable at the target location.
; INPUT:       ADDR = Address of failure, Y = Offset to add to ADDR
; OUTPUT:      Prints error message and address via KEP/WRITAZ
; CLOBBERS:    A, X, Y, Flags
; NOTE:        Does not return to caller; jumps directly to COMIN (Monitor Loop).
; ============================================================================
MEMERR:        JSR CRLF         ; New line for clean output
               JSR NXTADD       ; Increment ADDR by Y (point to next/fail loc)
               LDY #M11-M1      ; Load offset for " MEM FAIL" message string
               JSR KEP          ; Print the error message
               JSR WRITAZ       ; Print the 16-bit address in hex
               JMP COMIN        ; Return to main monitor command loop

; ============================================================================
; SUBROUTINE: CLR - RESET DISPLAY POINTER
; ----------------------------------------------------------------------------
; DESCRIPTION: Sets the global display cursor position (CURPOS) to zero.
;              This effectively resets the text editor/viewer to the beginning
;              of the current line or buffer.
; INPUT:       None
; OUTPUT:      CURPOS = 0
; CLOBBERS:    A
; NOTE:        Despite the name, this only clears the *pointer*, not the
;              actual video RAM or printer buffers.
; ============================================================================
CLR:           STZ CURPOS       ; Reset Display Cursor Position Pointer
               RTS              ; Return to caller

; ============================================================================
; HELPER: PCLLD - SET UP POINTER FOR DISASSEMBLER
; ----------------------------------------------------------------------------
PCLLD:         LDA #.byte0 SAVPC   ; Low-byte offset of SAVPC in MONRAM ($1A)
                                   ; Falls through to LDAY

; ============================================================================
; HELPERS: SAVE_DST_PTR / REST_DST_PTR
; ----------------------------------------------------------------------------
; DESCRIPTION: Saves and restores Zero Page DST_PTR (2 bytes) in Monitor RAM
;              without clobbering A, X, Y, or CPU status flags (Z, N, C).
; ============================================================================
;SAVE_DST_PTR:  PHA                     ; Preserve A
;               LDA dp:DST_PTR
;               STA DST_PTR_SAV
;               LDA dp:DST_PTR+1
;               STA DST_PTR_SAV+1
;               PLA                     ; Restore A
;               RTS

;REST_DST_PTR:  PHP                     ; Preserve caller's Z, N, C flags!
;               PHA                     ; Preserve A (data byte read/written)
;               LDA DST_PTR_SAV
;               STA dp:DST_PTR
;               LDA DST_PTR_SAV+1
;               STA dp:DST_PTR+1
;               PLA                     ; Restore A
;               PLP                     ; Restore caller's Z, N, C flags!
;               RTS

; ============================================================================
; SUBROUTINE: LDAY - LOAD VIA POINTER, WITH 24-BIT SUPPORT FOR ADDR
; ----------------------------------------------------------------------------
; INPUT:       A = Low byte offset in MONRAM of pointer
;              Y = Offset index
; OUTPUT:      A = Byte read from (Pointer)+Y (Z, N flags reflect byte read)
; NOTE:        When pointer is ADDR ($1C offset), uses [dp:MON_PTR],Y for
;              24-bit long indirect addressing across all banks.
;              For all other pointers (e.g. SAVPC), uses (dp:DST_PTR),Y.
; ============================================================================
LDAY:
               STY CPIY+3              ; Save Y index
               CMP #.byte0 ADDR       ; Is this pointer ADDR ($1C)?
               BNE LDAY_16$            ; No -> use classic 16-bit indirect

               ; --- 24-bit path: load via [dp:MON_PTR],Y ---
               TAY
               LDA MONRAM,Y            ; Fetch ADDR low byte
               STA dp:MON_PTR
               LDA MONRAM+1,Y          ; Fetch ADDR+1 high byte
               STA dp:MON_PTR+1
               LDA ADDR_BANK           ; Fetch bank byte
               STA dp:MON_PTR+2
               LDY CPIY+3              ; Restore Y index
               LDA [dp:MON_PTR],Y      ; 24-bit long indirect read
               RTS

               ; --- Classic 16-bit path for non-ADDR pointers ---
LDAY_16$       TAY
               LDA MONRAM,Y            ; Fetch pointer low byte
               STA dp:DST_PTR
               LDA MONRAM+1,Y          ; Fetch pointer high byte
               STA dp:DST_PTR+1
               LDY CPIY+3              ; Restore Y index
               LDA (dp:DST_PTR),Y      ; Read memory via ZP pointer (sets Z, N)
               RTS

; ============================================================================
; SUBROUTINE: SADDR - STORE TO & VERIFY ADDRESS (24-bit)
; ----------------------------------------------------------------------------
; DESCRIPTION: Stores A into [ADDR_BANK:ADDR]+Y via long indirect and reads
;              it back to verify the write.
;              Returns Z=1 on success, Z=0 on write failure (ROM/missing RAM).
; ============================================================================
SADDR:
               PHA                     ; Preserve byte to write
               LDA ADDR                ; Copy ADDR into MON_PTR (24-bit)
               STA dp:MON_PTR
               LDA ADDR+1
               STA dp:MON_PTR+1
               LDA ADDR_BANK
               STA dp:MON_PTR+2

               PLA                     ; Restore data byte
               STA [dp:MON_PTR],Y      ; Store via 24-bit long indirect
               CMP [dp:MON_PTR],Y      ; Read back and compare (Sets Z=1 if matched)
               RTS

; ============================================================================
; SUBROUTINE: PHXY - SAVE X AND Y REGISTERS TO RAM
; ----------------------------------------------------------------------------
; DESCRIPTION: Stores the current values of the X and Y registers into
;              dedicated Monitor RAM locations. This is a simplified, safe
;              replacement for the original stack-swapping trick. It preserves
;              the Accumulator (A) because STX/STY do not modify it.
; INPUT:       None (Reads X, Y)
; OUTPUT:      SAVX_M = Value of X
;              SAVY_M = Value of Y
; CLOBBERS:    None
; NOTE:        Must be paired with PLXY to restore context
; ============================================================================
PHXY:          STX SAVX_M      ; Store X Register to RAM
               STY SAVY_M      ; Store Y Register to RAM
               RTS             ; Return to Caller

; ============================================================================
; SUBROUTINE: PLXY - RESTORE X AND Y REGISTERS FROM RAM
; ----------------------------------------------------------------------------
; DESCRIPTION: Loads the X and Y registers from the dedicated Monitor RAM
;              locations previously saved by PHXY. Like PHXY, this preserves
;              the Accumulator (A) because LDX/LDY do not modify it.
; INPUT:       SAVX_M = Saved X Value
;              SAVY_M = Saved Y Value
; OUTPUT:      X = Restored from RAM
;              Y = Restored from RAM
; CLOBBERS:    A is PRESERVED. Flags (Z, N) are updated based on loaded values.
; ============================================================================
PLXY:          LDX SAVX_M      ; Load X Register from RAM
               LDY SAVY_M      ; Load Y Register from RAM
               RTS             ; Return to Caller

; ============================================================================
; SUBROUTINE: OUTDIS - DIRECT DISPLAY OUTPUT HANDLER
; ----------------------------------------------------------------------------
; DESCRIPTION: Sends characters directly to the SPI display via the RP2040
;              I2C slave. Replaces the old buffered DILINK vector.
; INPUT:       A = Character to output ($00-$FF)
; OUTPUT:      None (Side effect: Byte sent to I2C bus)
; PRESERVES:   A, X, Y (via stack save/restore)
; CLOBBERS:    Internal flags, CURPOS
; NOTE:        Requires INIT_UART (Channel B) and I2C_WRITE_BYTE to be ready.
; ============================================================================
OUTDIS:        PHA              ; Save Accumulator (Character)
               JSR PHXY         ; Save X, Y Registers (Protect context)

               CMP #CR          ; Check for Carriage Return ($0D)
               BEQ MCOUT_CR$    ; If CR, handle line reset

               CMP #0x8D         ; Check for CR with MSB set ($8D, from CKER?)
               BEQ MCOUT_CLR$    ; Treat as Clear Screen / Reset Pointer

               ; --- Normal Printable Character ---
               PLA              ; Restore Character into A
               LDX #RP2040_ADDR_7B ; Load 7-bit Target I2C Address
               JSR I2C_WRITE_BYTE ; Send character to RP2040

               JMP MCOUT_DONE$  ; Skip to cleanup

MCOUT_CR$      ; --- Handle Carriage Return ---
                                ; Reset Column Pointer
               STZ CURPOS       ; Store new position

               ; OPTIONAL: If your RP2040 needs a literal CR sent to it:
               ; PLA              ; Restore A (which is $0D)
               ; LDX #RP2040_ADDR_W
               ; JSR I2C_WRITE_BYTE
               ; LDA #LF          ; Also send Line Feed?
               ; LDX #RP2040_ADDR_W
               ; JSR I2C_WRITE_BYTE

               JMP MCOUT_DONE$  ; Done processing this char

MCOUT_CLR$     ; --- Handle Clear/Reset Command ($8D) ---
               JSR CLR          ; Call standard Monitor Clear Routine
                               ; (Resets CURPOS and potentially clears screen
                               ; if CLR is modified to send an ESC command)
               JMP MCOUT_DONE$

MCOUT_DONE$    JMP PLXY         ; Restore X, Y Registers

; ============================================================================
; SUBROUTINE: OUTTTY / OUTPUT - SEND CHARACTER TO UART CHANNEL A
; ----------------------------------------------------------------------------
; DESCRIPTION: Transmits the byte in Accumulator (A) to the serial port via
;              polling. It waits for the Transmit Holding Register (THR) to be
;              empty before writing. X and Y registers are preserved
; INPUT:       A = Character to send ($00-$7F)
; OUTPUT:      None (Side effect: Byte sent to UART TX line)
; PRESERVES:   A, X, Y
; NOTES:       'OUTPUT' is an alias label for compatibility with older code.
;              The routine uses a local loop 'UART_WAIT' to poll LSR Bit 5.
; ============================================================================
OUTPUT:                            ; Alias entry point
OUTTTY:        AND #0x7F           ; Mask MSB
               PHA                 ; Save data byte onto stack
               JSR PHXY            ; Push X & Y to RAM (preserve context)

               LDY #REG_LSR        ; Load register

UART_WAIT$     LDA UART_A,Y        ; Read Line Status Register (Offset 5)
               AND #0x20           ; Mask Bit 5 (THR Empty)
               BEQ UART_WAIT$      ; Loop until THR is ready

               PLA                 ; Retrieve saved data byte from stack
               LDY #REG_THR_RHR
               STA UART_A,Y        ; Write to Transmit Holding Register (Offset 0)
               JSR PLXY            ; Restore X & Y before optional I2C mirror

               PHA                 ; Preserve A across display mirror check
               LDA DISP_EN         ; Mirror to RP2040 SPI display if present
               BEQ OUTTTY_DONE$
               PLA                 ; Restore char in A
               PHX
               LDX #RP2040_ADDR_7B
               JSR I2C_WRITE_BYTE  ; Stack-safe: preserves A, X, Y
               PLX
               RTS
OUTTTY_DONE$:  PLA
               RTS

; GETTTY and GETKY are resident in Bank $00 MonitorROM (src/AIM-65-KBD.s)

; ============================================================================
; SUBROUTINE: INALL - GET A CHAR FORM CURRENT INPUT DEVICE (SET ON INFL)
; Description: Checks possible Input channels and initiate input of a
;              character from the selected channel
; Input: None
; Output: A = Received Character
; Preserves: X, Y
; ============================================================================
INALL:         LDA INFLG
               CMP #'T'        ; SD-Card input
               BNE INALL_0$
               JMP SD_GETC     ; Tail-call Bank 0 wrapper
INALL_0$       CMP #'M'        ; MEMORY FOR ASM?
               BNE INALL_1$
               JMP MREAD
INALL_1$       CMP #'U'        ; USER ROUTINE?
               BNE INALL_2$
               SEC             ; SET FLG FOR NORMAL INPUT
               JMP (UIN)
;
INALL_2$       JSR     READ            ; Read 1 char from terminal
               CMP     #0x7F           ; Normalize macOS/terminal DEL ($7F) -> BS ($08)
               BNE     INALL_3$
               LDA     #RUB
INALL_3$       CMP     #RUB            ; Is it Backspace ($08)?
               BEQ     RED3            ; Yes -> Return $08 in A without echoing yet
               JMP     RED2            ; Normal char -> Echo (except CR) and return in A


; ============================================================================
; SUBROUTINE: ED_GETC - READ CASE-PRESERVING CHAR FOR TEXT EDITOR INPUT
; ----------------------------------------------------------------------------
; Reads a byte directly from UART_A (preserving lowercase 'a'-'z'), handles
; ESCAPE abort to Monitor, normalizes DEL ($7F) -> RUB ($08), and echoes
; printable characters (including CR? No, CR is handled by INO2).
; Preserves X and Y.
; ============================================================================
ED_GETC:       LDA INFLG           ; Check if reading from SD-Card ('T')
               CMP #'T'
               BNE ED_GETC_TTY$
               JMP SD_GETC         ; Read from SD-Card (returns $1A->CR + closes on EOF)

ED_GETC_TTY$:  JSR PHXY
               JSR GETTTY          ; Read raw byte from UART_A (preserves X, Y)
               JSR PLXY
               AND #0x7F           ; Strip parity bit (keep full 7-bit ASCII case!)
               CMP #ESCAPE         ; ESC ($1B)?
               BEQ ED_ESC$         ; Abort to Monitor command loop
               CMP #0x7F           ; Normalize macOS/terminal DEL ($7F) -> RUB ($08)
               BNE ED_CHK_RUB$
               LDA #RUB
ED_CHK_RUB$:   CMP #RUB            ; Backspace ($08)?
               BEQ ED_RET$         ; Return $08 without echoing yet (INO2 handles visual BS)
               CMP #CR             ; Carriage Return ($0D)?
               BEQ ED_RET$         ; Return $0D without echoing (INO2/CRLF handles it)
               CMP #LF             ; Line Feed ($0A)?
               BEQ ED_RET$         ; Return $0A without echoing (INO2 ignores it)
               JMP OUTPUT          ; Echo printable char (preserving case!) and return in A

ED_ESC$:       JMP COMIN           ; Abort to Monitor command loop
ED_RET$:       RTS

; ============================================================================
; SUBROUTINE: READ_RUB - READ CHARACTER WITH RUBOUT/DELETE SUPPORT
; ----------------------------------------------------------------------------
; DESCRIPTION: Reads a character from the active input device. If the user
;              presses Backspace ($08) or Delete ($7F), it echoes a visual
;              feedback (slash/backspace sequence) and decrements the internal
;              line index Y, allowing the caller to overwrite the previous
;              character in their buffer. It loops until a valid non-rubout
;              character is received.
; INPUT:       None (Uses global INFLG for device selection)
; OUTPUT:      A = Valid Character Received
;              Y = Current Index Position (decremented on rubout)
; PRESERVES:   X (via READ subroutine)
; CLOBBERS:    A, Y, Flags
; NOTE:        The caller must initialize Y=0 before calling this routine
;              if starting a new line. BSNEW handles the visual backspace
;              logic specific to Terminal output.
; ============================================================================
READ_RUB1      JSR BSNEW        ; Echo Backspace/Slash to indicate deletion
READ_RUB:      JSR READ         ; Read one char from active input device
               CMP #RUB         ; Is it Backspace ($08)?
               BEQ READ_RUB2$   ; Yes -> Handle Rubout
               CMP #0x7F        ; Is it Delete ($7F)?
               BNE RED2         ; No -> Normal Character, go to Echo/Return

; --- RUBOUT / DELETE HANDLING ---
READ_RUB2$     DEY              ; Decrement line index Y
               BPL READ_RUB1    ; If Y >= 0, loop back to read next char
               INY              ; If Y < 0, reset Y to 0 (start of line)
               JMP READ_RUB     ; Retry reading first character

; --- NORMAL CHARACTER HANDLING ---
RED2           CMP #CR          ; Is it Carriage Return?
               BEQ RED3         ; Yes -> Do not echo CR, just return
               JMP OUTPUT       ; No -> Echo character to output device
RED3           RTS              ; Return with Character in A

; ============================================================================
; SUBROUTINE: KEPR - PRINT MESSAGE THEN READ INPUT
; ----------------------------------------------------------------------------
; DESCRIPTION: Prints a null-terminated or MSB-terminated message string
;              pointed to by Y offset from M1, then reads one character
;              from the input device (without rubout support).
; INPUT:       Y = Offset into Message Table (M1)
; OUTPUT:      A = Character Read
; CLOBBERS:    A, Y, Flags
; ============================================================================
KEPR:          JSR KEP          ; Print message string
               JMP READ         ; Read one char (tail call)

; ============================================================================
; SUBROUTINE: REDOUT - READ AND ECHO ONE CHAR
; ----------------------------------------------------------------------------
; DESCRIPTION: Reads a single character and echoes it to the output device,
;              unless it is a Carriage Return. This is used for prompts where
;              immediate visual feedback is required but no editing capability
;              (rubout) is needed.
; INPUT:       None
; OUTPUT:      A = Character Read
; CLOBBERS:    A, Flags
; ============================================================================
REDOUT:        JSR READ         ; Read char
               CMP #CR          ; Check for Carriage Return
               BEQ REDO1$       ; If CR, skip echo
               JMP OUTPUT       ; Else, echo char and return
REDO1$         RTS              ; Return without echoing CR


; ============================================================================
; SUBROUTINE: LL - RESET I/O TO TERMINAL DEFAULTS
; ----------------------------------------------------------------------------
; DESCRIPTION: Forces both input and output devices to the default terminal
;              setting (Carriage Return, which maps to Keyboard/TTY). This
;              overrides any previous 'IN=' or 'OUT=' selections. Commonly
;              called at startup or after an error recovery to ensure a known
;              state for user interaction.
; INPUT:       None
; OUTPUT:      INFLG = CR ($0D)  -> Input from Terminal
;              OUTFLG = CR ($0D) -> Output to Terminal
; CLOBBERS:    A
; NOTE:        The value $0D ('CR') is used as a sentinel for "Default Term".
; ============================================================================
LL:            LDA #CR          ; Load Carriage Return ($0D)
               STA INFLG        ; Set Input Device Flag to Terminal
               STA OUTFLG       ; Set Output Device Flag to Terminal
               RTS              ; Return to Caller

; ============================================================================
; SUBROUTINE: RCHEK - NON-BLOCKING BREAK-KEY CHECK
; ----------------------------------------------------------------------------
; DESCRIPTION: Polls UART_A once without blocking.
;              Returns C = 1 if ESC ($1B) or Ctrl-C ($03) was pressed,
;              or C = 0 immediately if no break key is waiting.
; PRESERVES:   X, Y
; ============================================================================
RCHTTY:
RCHEK:          JSR     GETKY           ; Non-blocking poll (preserves X, Y)
                BEQ     RCHEK_NONE$     ; A = 0 -> no key waiting -> C = 0
                AND     #0x7F           ; Mask to 7-bit ASCII
                CMP     #ESCAPE         ; ESC ($1B)?
                BEQ     RCHEK_BRK$
                CMP     #0x03           ; Ctrl-C ($03)?
                BEQ     RCHEK_BRK$
RCHEK_NONE$:    CLC                     ; No break key -> Carry Clear
                RTS
RCHEK_BRK$:     SEC                     ; Break key detected -> Carry Set
                RTS

; ============================================================================
; SUBROUTINE: READ - READ CHAR WITH ESCAPE DETECTION & REG PRESERVATION
; ----------------------------------------------------------------------------
; DESCRIPTION: Reads a single character from the UART. Preserves X and Y
;              registers across the call. Strips parity bit (MSB). If the
;              resulting character is ESCAPE, it aborts to the monitor loop.
; INPUT:       None
; OUTPUT:      A = Character Read (Parity stripped, $00-$7F)
; PRESERVES:   X, Y (via PHXY/PLXY)
; CLOBBERS:    A, Flags
; NOTE:        Unlike RCHTTY, this blocks until a valid non-Escape char is
;              received OR an Escape triggers an abort. It is the standard
;              low-level read primitive for interactive prompts.
; ============================================================================
READ:          JSR PHXY         ; Save X and Y Registers to RAM
               JSR GETTTY       ; Read raw byte from UART Channel A
               JSR PLXY         ; Restore X and Y Registers from RAM
               AND #0x7F        ; Strip Parity Bit (Force MSB to 0)
               CMP #ESCAPE      ; Check if user pressed Escape
               BEQ REA2         ; Escape Pressed -> Jump to Monitor Loop

               ; --- Convert 'a'-'z' ($61-$7A) to 'A'-'Z' ($41-$5A) ---
               CMP #'a'
               BCC REA1         ; < 'a' -> already uppercase or symbol
               CMP #'z'+1
               BCS REA1         ; > 'z' -> not a lowercase letter
               AND #0x5F         ; Clear bit 5: 'a' ($61) -> 'A' ($41)

REA1           RTS              ; Return with Uppercase Char in A

REA2           JMP COMIN        ; Escape Pressed -> Jump to Monitor Loop

; ============================================================================
; SUBROUTINE: BSNEW - HANDLE BACKSPACE / RUBOUT ECHO
; ----------------------------------------------------------------------------
; DESCRIPTION: Sends a Backspace character ($08) to the active output device
;              and decrements the current display cursor position (CURPOS).
;              This provides visual feedback when the user presses Delete or
;              Backspace during text input, effectively "removing" the last
;              character from the view. It does NOT modify the actual data
;              buffer; that is handled by the caller (e.g., READ_RUB).
; INPUT:       None (Reads global CURPOS)
; OUTPUT:      None (Side effect: Sends $08 via OUTPUT, updates CURPO2)
; CLOBBERS:    A, X, Flags
; NOTE:        If CURPOS is already 0, it skips the decrement to prevent
;              underflow below zero. Uses absolute addressing for speed.
; ============================================================================
BSNEW:         LDA #RUB         ; Load Backspace Character ($08)
               JSR OUTPUT       ; Send to Active Output Device (TTY/LCD)

               LDX CURPOS       ; Load Current Cursor Position Index
               BEQ BSNEW_SKIP$  ; If Position is 0, do not decrement further

               DEC CURPOS       ; Decrement Cursor Position

BSNEW_SKIP$    RTS              ; Return to Caller


; ============================================================================
; MONITOR -> BANK $20 FIRMWARE (SD-DOS & EDITOR) FAR CALL SHIMS
; Callee owns DBR (SYS_ENTER/SYS_EXIT sets DBR = $1F and restores DBR = $00).
; ============================================================================

LOAD:           JSL LOAD_ENTRY
                RTS

DUMP:           JSL DUMP_ENTRY
                RTS

REGQ:           LDA REGF        ; Check register display flag
                BEQ DISASM
                JSR REG1        ; Display 65C816 saved registers
                JSR CRLF
DISASM:         JSL DISASM_ENTRY
                RTS

MNEENT:         JSL MNEENT_ENTRY
                RTS

EDIT:           JSL LINE_EDIT_ENTRY
                RTS

REENTR:         JSL LINE_REENTR_ENTRY
                RTS

; Resident Bank $00 helpers used by Emulation-mode Language ROMs (ASM, PL/65) & INALL
TOPNO:          JSL long:editor_mread_rewind
                LDA dp:TEXT
                LDX dp:TEXT+1
                STA dp:NOWLN
                STX dp:NOWLN+1
                RTS

MREAD:          JSL long:editor_mread_getc
                RTS

ADDRS1:         LDA ADDR
                LDX ADDR+1
                STA S1
                STX S1+1
                RTS

VIEW_DIR:       JSL VIEW_DIR_ENTRY
                RTS

INIT_DISK:      JSL INIT_DISK_ENTRY
                RTS

SD_CMD:         JSL SD_CMD_ENTRY
                RTS

; --- Native Editor Entries ($204000 / $204004) ---
EDITOR_ENTRY:   JSL editor_boot         ; entry.s sets DBR = System_BSS ($1F) & restores $00
                RTS

EDITOR_WARM:    JSL editor_warm_boot    ; entry.s sets DBR = System_BSS ($1F) & restores $00
                RTS

; ============================================================================
; MONITOR FAR WRAPPERS FOR SD-DOS STREAMING (Bank $00 <-> Bank $1F)
; Preserves caller E-mode (Native E=0 or Emulation E=1), M/X width, DBR, A, and C.
; ============================================================================

; --- 1. SD_OPEN_OUT (Called from WHEREO when OUTFLG == 'T') ---
SD_OPEN_OUT:    PHP                     ; Save caller M/X width (if E=0)
                SEC
                XCE                     ; C = caller E flag (1=Emulation, 0=Native)
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0) for Bank $1F SD-DOS
                SEP #0x30               ; 8-bit A/X/Y
                PHB
                JSL SD_OPEN_OUT_ENTRY   ; SYS_ENTER sets DBR=$1F, returns C=0 OK / C=1 Err
                PLB
                BCS SOO_WRAP_ERR$
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode (if E=1, forces M=1, X=1)
                PLP                     ; Restore caller M/X width (if E=0)
                CLC                     ; Propagate C=0 (success)
                RTS
SOO_WRAP_ERR$:  PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                SEC                     ; Propagate C=1 (error)
                RTS

; --- 2. SD_PUTC (Called from OUTALL when OUTFLG == 'T') ---
SD_PUTC:        PHP                     ; Save caller M/X width (A untouched)
                SEC
                XCE                     ; C = caller E flag (A untouched)
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0)
                SEP #0x30               ; 8-bit A/X/Y (preserves low byte of A)
                PHB                     ; Save caller DBR
                JSL SD_PUTC_ENTRY       ; SYS_ENTER preserves A & sets DBR=$1F
                PLB                     ; Restore caller DBR
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                RTS

; --- 3. SD_CLOSE_OUT (Called from DU11 when OUTFLG == 'T') ---
SD_CLOSE_OUT:   PHP                     ; Save caller M/X width
                SEC
                XCE                     ; C = caller E flag
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0)
                SEP #0x30               ; 8-bit A/X/Y
                PHB                     ; Save caller DBR
                JSL SD_CLOSE_OUT_ENTRY  ; SYS_ENTER sets DBR=$1F
                PLB                     ; Restore caller DBR
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                RTS

; --- 4. SD_OPEN_IN (Called from WHEREI when INFLG == 'T') ---
SD_OPEN_IN:     PHP                     ; Save caller M/X width
                SEC
                XCE                     ; C = caller E flag
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0)
                SEP #0x30               ; 8-bit A/X/Y
                PHB
                JSL SD_OPEN_IN_ENTRY    ; SYS_ENTER sets DBR=$1F, returns C=0 OK / C=1 Err
                PLB
                BCS SOI_WRAP_ERR$
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                CLC                     ; Propagate C=0 (success)
                RTS
SOI_WRAP_ERR$:  PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                SEC                     ; Propagate C=1 (error)
                RTS

; --- 5. SD_GETC (Called from INALL when INFLG == 'T') ---
SD_GETC:        PHP                     ; Save caller M/X width
                SEC
                XCE                     ; C = caller E flag
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Stay in Native Mode (E=0) across JSR SD_GETC_RAW / SD_CLOSE_IN
                SEP #0x30               ; 8-bit A/X/Y so CMP/STA INFLG are always 8-bit
                JSR SD_GETC_RAW
                CMP #0x1A               ; End of file from SD_GETC_ENTRY?
                BEQ SGC_EOF_MON
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode (low byte of A intact)
                PLP                     ; Restore caller M/X width
                RTS

SD_GETC_RAW:    PHP                     ; Save caller M/X width
                SEC
                XCE                     ; C = caller E flag
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0)
                SEP #0x30               ; 8-bit A/X/Y
                PHB
                JSL SD_GETC_ENTRY       ; SYS_ENTER sets DBR=$1F, returns byte or $1A in A
                PLB
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode (low byte of A intact)
                PLP                     ; Restore caller M/X width
                RTS

SGC_EOF_MON:    LDA #' '                ; Reset input device back to Keyboard/UART
                STA INFLG               ; ($A412) -> ends BASIC LOAD stream
                JSR SD_CLOSE_IN         ; Close SD input stream (safe in E=0)
                LDA #0x1A               ; Return $1A (EOF) so BASIC L_B36A calls DU13!
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode (low byte of A intact)
                PLP                     ; Restore caller M/X width
                RTS

; --- 6. SD_CLOSE_IN (Called from DU13 / SGC_EOF_MON when INFLG == 'T') ---
SD_CLOSE_IN:    PHP                     ; Save caller M/X width
                SEC
                XCE                     ; C = caller E flag
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0)
                SEP #0x30               ; 8-bit A/X/Y
                PHB
                JSL SD_CLOSE_IN_ENTRY   ; SYS_ENTER sets DBR=$1F
                PLB
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                RTS

; --- 7. SD_REOPEN_IN (Called from LOADTA_SD for Assembler Pass 2) ---
SD_REOPEN_IN:   PHP                     ; Save caller M/X width
                SEC
                XCE                     ; C = caller E flag
                PHP                     ; Save caller E flag in C
                CLC
                XCE                     ; Enter Native Mode (E=0)
                SEP #0x30               ; 8-bit A/X/Y
                PHB                     ; Save caller DBR
                JSL SD_REOPEN_IN_ENTRY  ; SYS_ENTER sets DBR=$1F, returns C=0 OK / C=1 Err
                PLB                     ; Restore caller DBR
                BCS SRI_ERR_RET$
                PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                CLC                     ; Propagate C=0 (success)
                RTS
SRI_ERR_RET$:   PLP                     ; Pull caller E flag into C
                XCE                     ; Restore caller E mode
                PLP                     ; Restore caller M/X width
                SEC                     ; Propagate C=1 (error)
                RTS

; ==============================================================================
; Far Entry Trampolines for Bank $20 Callers (SD-DOS & Editor -> Monitor)
; Preserves caller DBR and 8/16-bit register width (M/X flags in P).
; ==============================================================================
OUTPUT_ENTRY:   PHP                     ; Save caller M/X width
                SEP #0x30
                PHB
                PHA
                LDA #0x00
                PHA
                PLB                     ; DBR = $00 for Monitor RAM/IO
                PLA
                JSR OUTPUT
                PLB                     ; Restore caller DBR
                PLP                     ; Restore caller M/X width
                RTL

OUTALL_ENTRY:   PHP
                SEP #0x30
                PHB
                PHA
                LDA #0x00
                PHA
                PLB
                PLA
                JSR OUTALL
                PLB
                PLP
                RTL

INALL_ENTRY:    PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB                     ; DBR = $00 (Monitor RAM)
                LDA INFLG
                CMP #'T'
                BNE INALL_E_STD$
                JSR SD_GETC_RAW         ; Returns byte or $1A (EOF) in 8-bit A
                BRA INALL_E_RET$
INALL_E_STD$:   JSR INALL
INALL_E_RET$:   PLB                     ; Restore caller DBR
                PLP                     ; Restore caller M/X width (low byte of A intact)
                RTL

FROM_ENTRY:     PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR FROM
                PLB
                BCS FE_SEC$
                PLP                     ; Restore caller M/X width
                CLC                     ; Return Carry Clear
                RTL
FE_SEC$:        PLP                     ; Restore caller M/X width
                SEC                     ; Return Carry Set
                RTL

TO_ENTRY:       PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR TO
                PLB
                BCS TE_SEC$
                PLP                     ; Restore caller M/X width
                CLC                     ; Return Carry Clear
                RTL
TE_SEC$:        PLP                     ; Restore caller M/X width
                SEC                     ; Return Carry Set
                RTL

LL_ENTRY:       PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR LL
                PLB
                PLP
                RTL

GETTTY_ENTRY:   PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR GETTTY
                PLB
                PLP                     ; Low byte of A holds returned char
                RTL

READ_ENTRY:     PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR READ
                PLB
                PLP                     ; Low byte of A holds returned char
                RTL

ADDRS1_ENTRY:   PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR ADDRS1
                PLB
                PLP
                RTL

WHEREO_ENTRY:   PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR WHEREO
                LDA OUTFLG              ; Return active output flag in low byte of A
                PLB
                PLP
                RTL

WHEREI_ENTRY:   PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                JSR WHEREI
                LDA INFLG               ; Return active input flag in low byte of A
                PLB
                PLP
                RTL

IO_RESET_ENTRY: PHP
                SEP #0x30
                PHB
                LDA #0x00
                PHA
                PLB
                LDA #' '
                STA OUTFLG
                STA INFLG
                PLB
                PLP
                RTL


;=============================================================================
; MONITOR MESSAGE TABLE
;=============================================================================
; Important:
;   Monitor routines print messages using a Y offset from M1
;
;       LDY #M5-M1
;       JSR KEP
;
; Message termination:
;   Messages are terminated by setting bit 7 of the last character.
;   The KEP routine outputs characters until it sees a byte with MSB = 1.
;=============================================================================
M1:             .ascii "FROM"
                .byte EQS                  ; "FROM=" prompt
M3:             .ascii "TO"
                .byte EQS                  ; "TO=" prompt
M4:             .ascii " PB:**** PS AAAA XXXX YYYY SSSS DB DPPP E"
                .byte 'E' | 0x80
M5:             .ascii "MORE"
                .byte 0xBF                 ; "MORE?" prompt ('?' | 0x80)
M6:             .ascii "ON"
                .byte 0xA0                 ; "ON " (' ' | 0x80)
M7:             .ascii "OF"
                .byte 0xC6                 ; "OFF" ('F' | 0x80)
M8:             .ascii "BR"
                .byte 0xCB                 ; "BRK" ('K' | 0x80)
M9:             .ascii "IN"
                .byte EQS                  ; "IN=" input device prompt
M10:            .ascii "OUT"
                .byte EQS                  ; "OUT=" output device prompt
M11:            .ascii " MEM FAIL"
                .byte 0xA0                 ; Memory write failure message (' ' | 0x80)

M_SS_ON:        .ascii "SS O"
                .byte 0xCE                 ; Single Step NMI Enabled ('N' | 0x80)
M_SS_OFF:       .ascii "SS OF"
                .byte 0xC6                 ; Single Step NMI Disabled ('F' | 0x80)
M_TRAP_ON:      .ascii "TRAP O"
                .byte 0xCE                 ; Hardware BRK Trap Enabled ('N' | 0x80)
M_TRAP_OFF:     .ascii "TRAP OF"
                .byte 0xC6                 ; Hardware BRK Trap Disabled ('F' | 0x80)
M_SLOW_ON:      .ascii "SLOW O"
                .byte 0xCE                 ; Slow Clock Mode Enabled ('N' | 0x80)
M_SLOW_OFF:     .ascii "SLOW OF"
                .byte 0xC6                 ; Slow Clock Mode Disabled ('F' | 0x80)
M_FLASH_EN:     .ascii "FLASH E"
                .byte 0xCE                 ; Flash Write Enable Activated ('N' | 0x80)
M_FLASH_DIS:    .ascii "FLASH DI"
                .byte 0xD3                 ; Flash Write Disable Restored ('S' | 0x80)
M_LANG:         .ascii "LANG"
                .byte EQS                  ; "LANG=" prompt


;=============================================================================
;  MONITOR ENTRY POINTS (always present in monitor ROM $E000–$FFFF)
;=============================================================================
;OUTPUT          .equ $E97A      ; Output char in A to active device
;CRLF            .equ $E9F0      ; Output CR+LF (+NULL to TTY)
;CRLOW           .equ $EA13      ; CRLF to terminal only (preserves OUTFLG)
;READ            .equ $E93C      ; Read one char from TTY, preserve X,Y
;READ_RUB        .equ $E95F      ; Read with backspace/delete, uses Y as index
;REDOUT          .equ $E973      ; Read and echo one char
;QM              .equ $E7D4      ; Print '?'
;EQUAL           .equ $E7D8      ; Print '='
;BLANK           .equ $E83E      ; Print space
;NUMA            .equ $EA46      ; Print byte in A as 2 hex chars
;WRAX            .equ $EA42      ; Print A then X as 4 hex chars
;LL              .equ $E8FE      ; Reset INFLG/OUTFLG to terminal
;COMIN           .equ $E1A1      ; Return to monitor command loop
;START           .equ $E182      ; Monitor start (prompt '<')
;PHXY            .equ $EB9E      ; Push X,Y onto stack
;PLXY            .equ $EBAC      ; Pull X,Y from stack
;SAVS            .equ $A424      ; Saved stack pointer (monitor RAM)

CRCK:            JSR CRLF
                 CLC
                 RTS

; --- In DU11 / DU13: support SAVE / LOAD e.g. Basic ---
DU11:          LDA OUTFLG
               CMP #'T'
               BNE DU11_DONE$
               JSR SD_CLOSE_OUT
               LDA #' '
               STA OUTFLG
DU11_DONE$:    RTS

DU13:          LDA INFLG
               CMP #'T'
               BNE DU13_DONE$
               JSR SD_CLOSE_IN
               LDA #' '
               STA INFLG
DU13_DONE$:    RTS

BSNEW_BASIC:   PHX                     ; Preserve BASIC's input buffer index X
               JSR     BSNEW           ; Send $08 (RUB) & decrement CURPOS
               LDA     #' '            ; Erase deleted character on terminal
               JSR     OUTPUT
               LDA     #RUB            ; Move cursor back onto blanked cell
               JSR     OUTPUT
               PLX                     ; Restore BASIC's input buffer index X
               RTS
;
CUREAD_NEO:    JSR     READ            ; Read 1 char from terminal (no echo)
               CMP     #0x7F           ; Normalize macOS/terminal DEL ($7F) -> BS ($08)
               BNE     CUREAD_DONE$
               LDA     #RUB
CUREAD_DONE$:  RTS


; ============================================================================
; SUBROUTINE: LOADTA_SD - RE-OPEN SD INPUT FILE FOR ASSEMBLER PASS 2
; ----------------------------------------------------------------------------
; Called via LOADTA ($FF83) by Assembler ROM at L_DFCC between Pass 1 & Pass 2.
; Re-opens the previously opened SD input file from sector 0 without prompting.
; ============================================================================
LOADTA_SD:      JSR SD_REOPEN_IN        ; Re-open existing NAME in Bank 3 from sector 0
                BCC LDTA_OK$
                LDA #' '                ; Open failed -> revert INFLG to Keyboard
                STA INFLG
LDTA_OK$:       RTS

;
OUTCK1_SD:      PHA                     ; so that Assembler writes proper obj code to SD
                LDA     OUTFLG
                CMP     #'T'
                BNE     OCK1_ASC$
                PLA
                JMP     OUTALL      ; Raw byte to SD-Card (like original TOBYTE)
OCK1_ASC$:      PLA
                JMP     NUMA        ; 2 ASCII hex chars to TTY / User


; ==============================================================================
; CALYPSI C RUNTIME API WRAPPERS (Called via fixed JMP long table at $00FF00)
; Contract:
;   - Caller enters in Native Mode (E=0) with M=0 (16-bit A) and X=0 (16-bit X/Y)
;   - Preserves caller Direct Page (D) and Data Bank (DBR) via PHD/PHB ... PLB/PLD
;   - Enforces REP #0x30 (16-bit A/X/Y) on RTL
;   - Zero-extends 8-bit return values into 16-bit C (B=0)
; ==============================================================================

                .extern MON_FAR_OUTPUT, MON_FAR_GETTTY, MON_FAR_GETKY
                .extern MON_FAR_RTC_READ, MON_FAR_RTC_WRITE
                .section monitor_api_far, text

; Vector 0 ($00FF00): Warm return to Monitor '<' command loop
CALYPSI_WARM_START:
                SEI
                CLC
                XCE
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                CLI
                JMP long:START

; Vector 1 ($00FF04): System info -> returns C = RAM banks (32), X = ROM rev ($0B01)
CALYPSI_SYS_INFO:
                LDX ##0x0B01
                LDA ##0x0020
                CLC
                RTL

; Vector 2 ($00FF08): Direct UART TX (A = char, blocking, no OUT= prompt)
CALYPSI_UART_PUTC:
                PHD
                PHB
                SEP #0x30
                PHA                     ; Save byte to transmit
                LDA #0x00
                PHA
                PLB                     ; DBR = $00
                LDA #0x00
                XBA
                LDA #0x00
                TCD                     ; D = $0000
                PLA
                JSL MON_FAR_OUTPUT              ; Direct UART_A blocking TX
                REP #0x30
                AND ##0x00FF
                PLB
                PLD
                CLC
                RTL

; Vector 3 ($00FF0C): Direct UART RX (blocking, no IN= prompt, no ESC abort)
CALYPSI_UART_GETC:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL MON_FAR_GETTTY              ; Direct UART_A blocking RX
                REP #0x30
                AND ##0x00FF
                PLB
                PLD
                CLC
                RTL

; Vector 4 ($00FF10): Non-blocking UART RX poll (C=0 if empty, C=1 + char in A if ready)
CALYPSI_UART_POLL:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL MON_FAR_GETKY               ; A=0 (Z=1) if empty, else char in A
                BEQ CUP_EMPTY$
                REP #0x30
                AND ##0x00FF
                PLB
                PLD
                SEC
                RTL
CUP_EMPTY$:     REP #0x30
                LDA ##0x0000
                PLB
                PLD
                CLC
                RTL

; Vector 5 ($00FF14): Read DS3231M RTC into Bank $00 RTC_SEC_RAM..RTC_YR_RAM (7 bytes BCD)
CALYPSI_RTC_GET:
                PHD
                PHB
                PHX
                PHY
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                LDX #0
CRG_LOOP$:      PHX
                TXY                     ; Reg 0..6 (SEC, MIN, HOUR, DAY, DATE, MONTH, YEAR)
                LDX #DS3231_ADDR_R
                JSL MON_FAR_RTC_READ
                PLX
                STA RTC_SEC_RAM,X
                INX
                CPX #7
                BNE CRG_LOOP$
                REP #0x30
                PLY
                PLX
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL

; Vector 6 ($00FF18): Write 7 BCD bytes from Bank $00 RTC_SEC_RAM..RTC_YR_RAM to DS3231M
CALYPSI_RTC_SET:
                PHD
                PHB
                PHX
                PHY
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                LDX #0
CRS_LOOP$:      PHX
                LDA RTC_SEC_RAM,X
                TXY
                LDX #DS3231_ADDR_W
                JSL MON_FAR_RTC_WRITE
                PLX
                INX
                CPX #7
                BNE CRS_LOOP$
                REP #0x30
                PLY
                PLX
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL

; Vector 7 ($00FF1C): Open SD file for reading (filename staged in Bank $1F NAME)
CALYPSI_SD_OPEN_IN:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_OPEN_IN
                BCS CSOI_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSOI_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 8 ($00FF20): Open/create SD file for writing (filename staged in Bank $1F NAME)
CALYPSI_SD_OPEN_OUT:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_OPEN_OUT
                BCS CSOO_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSOO_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 24 ($00FF7C): Open/append SD file for writing (path in Bank $1F SD_CMD_BUF)
CALYPSI_SD_OPEN_APPEND:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_APPEND_OUT
                BCS CSOA_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSOA_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 9 ($00FF24): Read 1 byte from open SD input stream (A = byte 0..255, or C=1 on EOF)
CALYPSI_SD_READ_BYTE:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_READ_BYTE
                BCS CSRB_EOF$
                REP #0x30
                AND ##0x00FF
                PLB
                PLD
                CLC
                RTL
CSRB_EOF$:      REP #0x30
                LDA ##0xFFFF
                PLB
                PLD
                SEC
                RTL

; Vector 10 ($00FF28): Write 1 byte in A to open SD output stream
CALYPSI_SD_WRITE_BYTE:
                PHD
                PHB
                SEP #0x30
                PHA
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                PLA
                JSL SD_PUTC_ENTRY
                REP #0x30
                AND ##0x00FF
                PLB
                PLD
                CLC
                RTL

; Vector 11 ($00FF2C): Close SD input stream
CALYPSI_SD_CLOSE_IN:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_CLOSE_IN_ENTRY
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL

; Vector 12 ($00FF30): Flush & close SD output stream
CALYPSI_SD_CLOSE_OUT:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_CLOSE_OUT_ENTRY
                BCS CSCO_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSCO_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 13 ($00FF34): Delete file named in Bank $1F NAME
CALYPSI_SD_UNLINK:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_UNLINK
                BCS CSUL_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSUL_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 14 ($00FF38): Rename file Bank $1F NAME -> SD_OUT_NAME
CALYPSI_SD_RENAME:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_RENAME
                BCS CSRN_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSRN_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 15 ($00FF3C): Query SD free cluster count -> A = free clusters
CALYPSI_SD_FREE:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_FREE
                BCS CSFR_ERR$
                REP #0x30
                PLB
                PLD
                CLC
                RTL
CSFR_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

                .section monitor_api_far, text

; Vector 16 ($00FFC4): Create directory at path staged in SD_CMD_BUF
CALYPSI_SD_MKDIR:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_MKDIR
                BCS CSMK_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSMK_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 17 ($00FFC8): Remove empty directory at path staged in SD_CMD_BUF
CALYPSI_SD_RMDIR:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_RMDIR
                BCS CSRM_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSRM_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 18 ($00FFCC): Change current working directory to path staged in SD_CMD_BUF
CALYPSI_SD_CHDIR:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_CHDIR
                BCS CSCD_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSCD_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 19 ($00FFD0): Get current working directory string into SD_CMD_BUF
CALYPSI_SD_GETCWD:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_GETCWD
                BCS CSGC_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSGC_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 20 ($00FFD4): Open directory path in SD_CMD_BUF for iteration
CALYPSI_SD_OPENDIR:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_OPENDIR
                BCS CSOD_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSOD_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

; Vector 21 ($00FFD8): Read next directory entry into SD_CMD_BUF[0..17]
CALYPSI_SD_READDIR:
                PHD
                PHB
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDA #0x00
                XBA
                LDA #0x00
                TCD
                JSL SD_API_READDIR
                BCS CSRD_ERR$
                REP #0x30
                PLB
                PLD
                LDA ##0x0000
                CLC
                RTL
CSRD_ERR$:      REP #0x30
                PLB
                PLD
                LDA ##0xFFFF
                SEC
                RTL

CALYPSI_SD_SEEK:
                JSL SD_API_SEEK
                REP #0x30
                BCS CSSK_ERR$
                LDA ##0x0000
                RTL
CSSK_ERR$:      LDA ##0xFFFF
                RTL

; ----------------------------------------------------------------------------
; CALYPSI_FLASH_BURN: SST39VF040 4 KB Sector Erase + Byte Program
; In:  Bank $1F SD_CMD_BUF[0..3]  = 24-bit src_addr (LE)
;      Bank $1F SD_CMD_BUF[4..7]  = 24-bit dst_addr (LE, $20:0000-$27:FFFF)
;      Bank $1F SD_CMD_BUF[8..11] = 24-bit length   (LE)
; Out: A = $0000 & C=0 on success, A = $FFFF & C=1 on error
; Runs from Bank $00 shadow RAM with IRQs masked (SEI) so Flash is never read
; for instructions during SDP erase/program cycles.
; ----------------------------------------------------------------------------
CALYPSI_FLASH_BURN:
                PHP
                SEI
                REP #0x30
                PHX
                PHY
                PHB

                ; Save 12 bytes of Direct Page ($D0..$DB) on stack
                LDX ##0
CFB_SAVE_DP$:   LDA dp:0xD0,X
                PHA
                INX
                INX
                CPX ##12
                BCC CFB_SAVE_DP$

                ; Load src ($D0..$D2), dst ($D3..$D5), len ($D6..$D8) from SD_CMD_BUF
                SEP #0x20
                LDA long:SD_CMD_BUF+0
                STA dp:0xD0
                LDA long:SD_CMD_BUF+1
                STA dp:0xD1
                LDA long:SD_CMD_BUF+2
                STA dp:0xD2

                LDA long:SD_CMD_BUF+4
                STA dp:0xD3
                LDA long:SD_CMD_BUF+5
                STA dp:0xD4
                LDA long:SD_CMD_BUF+6
                STA dp:0xD5

                LDA long:SD_CMD_BUF+8
                STA dp:0xD6
                LDA long:SD_CMD_BUF+9
                STA dp:0xD7
                LDA long:SD_CMD_BUF+10
                STA dp:0xD8

                ; Reject zero length
                LDA dp:0xD6
                ORA dp:0xD7
                ORA dp:0xD8
                BNE CFB_NONZERO$
                BRL CFB_DONE_OK$

CFB_NONZERO$:
                ; Compute last_byte = dst + len - 1 into $D9..$DB (sector aligned)
                REP #0x20
                CLC
                LDA dp:0xD3
                ADC dp:0xD6
                STA dp:0xD9
                SEP #0x20
                LDA dp:0xD5
                ADC dp:0xD8
                STA dp:0xDB

                REP #0x20
                LDA dp:0xD9
                BNE CFB_DEC_END$
                SEP #0x20
                DEC dp:0xDB
                REP #0x20
CFB_DEC_END$:   DEC dp:0xD9
                ; Align last_sector ($D9..$DB) and cur_sector ($D3..$D5) to 4 KB ($F000)
                LDA dp:0xD9
                AND ##0xF000
                STA dp:0xD9
                LDA dp:0xD3
                AND ##0xF000
                STA dp:0xD3

                ; Unlock CPLD Config Reg 2 ($00A040 bit 0 = flash_wr_en)
                SEP #0x20
                LDA #0x01
                STA long:0x00A040

                ; --- Phase 1: Erase each touched 4 KB sector (30H + DQ6 poll) ---
CFB_ERASE_LOOP$:
                SEP #0x20
                LDA #0xAA
                STA long:0x205555
                LDA #0x55
                STA long:0x202AAA
                LDA #0x80
                STA long:0x205555
                LDA #0xAA
                STA long:0x205555
                LDA #0x55
                STA long:0x202AAA
                LDA #0x30
                STA [dp:0xD3]

CFB_ERASE_POLL$:
                LDA [dp:0xD3]
                EOR [dp:0xD3]
                AND #0x40
                BNE CFB_ERASE_POLL$

                ; Stop if cur_sector == last_sector
                REP #0x20
                LDA dp:0xD3
                CMP dp:0xD9
                BNE CFB_NEXT_SEC$
                SEP #0x20
                LDA dp:0xD5
                CMP dp:0xDB
                BEQ CFB_PROG_INIT$
                REP #0x20

CFB_NEXT_SEC$:  CLC
                LDA dp:0xD3
                ADC ##0x1000
                STA dp:0xD3
                BCC CFB_ERASE_LOOP$
                SEP #0x20
                INC dp:0xD5
                BRA CFB_ERASE_LOOP$

                ; --- Phase 2: Byte Program (A0H + DQ6 poll) ---
CFB_PROG_INIT$:
                SEP #0x20
                LDA long:SD_CMD_BUF+4
                STA dp:0xD3
                LDA long:SD_CMD_BUF+5
                STA dp:0xD4
                LDA long:SD_CMD_BUF+6
                STA dp:0xD5

CFB_PROG_LOOP$:
                SEP #0x20
                LDA [dp:0xD0]
                CMP #0xFF               ; Skip erased $FF bytes
                BEQ CFB_PROG_NEXT$
                PHA
                LDA #0xAA
                STA long:0x205555
                LDA #0x55
                STA long:0x202AAA
                LDA #0xA0
                STA long:0x205555
                PLA
                STA [dp:0xD3]

CFB_PROG_POLL$:
                LDA [dp:0xD3]
                EOR [dp:0xD3]
                AND #0x40
                BNE CFB_PROG_POLL$

CFB_PROG_NEXT$:
                ; Increment 24-bit src ($D0..$D2)
                REP #0x20
                INC dp:0xD0
                BNE CFB_INC_DST$
                SEP #0x20
                INC dp:0xD2
                REP #0x20

CFB_INC_DST$:   ; Increment 24-bit dst ($D3..$D5)
                INC dp:0xD3
                BNE CFB_DEC_LEN$
                SEP #0x20
                INC dp:0xD5
                REP #0x20

CFB_DEC_LEN$:   ; Decrement 24-bit len ($D6..$D8)
                LDA dp:0xD6
                BNE CFB_DEC_LO$
                SEP #0x20
                DEC dp:0xD8
                REP #0x20
CFB_DEC_LO$:    DEC dp:0xD6

                LDA dp:0xD6
                BNE CFB_PROG_LOOP$
                SEP #0x20
                LDA dp:0xD8
                BNE CFB_PROG_LOOP$

CFB_DONE_OK$:   ; Relock CPLD Config Reg 2 ($00A040 bit 0 = 0)
                SEP #0x20
                LDA #0x00
                STA long:0x00A040

                ; Restore 12 bytes of Direct Page ($D0..$DB)
                REP #0x30
                LDX ##10
CFB_REST_DP$:   PLA
                STA dp:0xD0,X
                DEX
                DEX
                BPL CFB_REST_DP$

                PLB
                PLY
                PLX
                PLP
                REP #0x30
                LDA ##0x0000
                CLC
                RTL

;=============================================================================
; 24-BIT NATIVE USER IRQ DISPATCHER (Bank $20 monitor_api_far)
;=============================================================================
               .section monitor_api_far, text

RSET_INIT_IRQV4_FAR:
               LDA #.byte0 IRQV4_FAR_DEFAULT
               STA long:IRQV4_FAR
               LDA #.byte1 IRQV4_FAR_DEFAULT
               STA long:IRQV4_FAR+1
               LDA #.byte2 IRQV4_FAR_DEFAULT
               STA long:IRQV4_FAR+2
               LDA #0x00
               STA long:IRQV4_FAR+3
               RTL

IRQV4_FAR_DEFAULT:
               RTL             ; Default 24-bit User IRQ terminator

IRQV3_DISPATCH_FAR:
               ; Monitor Prologue: save full interrupted CPU state
               REP #0x38       ; E=0, M=0, X=0, D=0 (16-bit C, X, Y)
               PHA             ; Save 16-bit C
               PHX             ; Save 16-bit X
               PHY             ; Save 16-bit Y
               PHD             ; Save interrupted DPR (e.g. $1000 MathROM, $0200 C)
               PHB             ; Save interrupted DBR

               LDA ##0x0000
               TCD             ; D = $0000
               SEP #0x30       ; 8-bit A, X, Y for Bank $00 KBD capture
               PHA             ; Push $00
               PLB             ; DBR = $00
               JSL KBD_IRQ_CAPTURE_NAT ; Drain CH9350 RX ($00:A080) -> $00:A500 ring
               REP #0x30       ; Restore 16-bit A, X, Y (M=0, X=0) for IRQV4_FAR

               ; Synthesized JSL [IRQV4_FAR] (reads 24-bit pointer from Bank $00:$A4EA)
               PHK             ; Push return bank ($20)
               PER IRQV3_RET$-1
               JMP [IRQV4_FAR]

IRQV3_RET$:    ; Monitor Epilogue: restore full interrupted CPU state & RTI
               REP #0x30       ; Guarantee 16-bit pulls regardless of handler M/X
               PLB
               PLD
               PLY
               PLX
               PLA
               RTI
