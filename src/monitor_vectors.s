; =============================================================================
; monitor_vectors.s - AIM-65 NEO Bank 0 Trampoline & Vector Bridge
; =============================================================================
; Memory Region: Bank 0 ($00E000 - $00FFFF), Stored in Flash ($20E000)
; =============================================================================

                #include "AIM-65-Monitor-RevB-equates.h"

                ; --- External Symbols in Monitor ---
                .extern RSET, NMIV1, IRQV1, IRQV3, IRQV3_EMU, IRQ_BRK
                .extern COMIN
                .extern CALYPSI_WARM_START, CALYPSI_SYS_INFO
                .extern CALYPSI_UART_PUTC, CALYPSI_UART_GETC, CALYPSI_UART_POLL
                .extern CALYPSI_RTC_GET, CALYPSI_RTC_SET
                .extern CALYPSI_SD_OPEN_IN, CALYPSI_SD_OPEN_OUT, CALYPSI_SD_OPEN_APPEND
                .extern CALYPSI_SD_READ_BYTE, CALYPSI_SD_WRITE_BYTE
                .extern CALYPSI_SD_CLOSE_IN, CALYPSI_SD_CLOSE_OUT
                .extern CALYPSI_SD_UNLINK, CALYPSI_SD_RENAME, CALYPSI_SD_FREE
                .extern CALYPSI_SD_MKDIR, CALYPSI_SD_RMDIR, CALYPSI_SD_CHDIR, CALYPSI_SD_GETCWD
                .extern CALYPSI_SD_OPENDIR, CALYPSI_SD_READDIR, CALYPSI_SD_SEEK, CALYPSI_FLASH_BURN


                ; --- Public Trampoline Entry Labels ---
                .public TOGTA1_STUB, TOGTA2_STUB, TTYTST_STUB, ROONEK_STUB
                .public RTI_RESTORE_MODE
                .public MON_FAR_OUTPUT, MON_FAR_GETTTY, MON_FAR_GETKY
                .public MON_FAR_RTC_READ, MON_FAR_RTC_WRITE
                .extern OUTPUT, GETTTY, GETKY, RTC_READ_REG, RTC_WRITE_REG
                .public MON_FAR_CRLF, MON_FAR_BLANK, MON_FAR_BLANK2, MON_FAR_WRITAZ, MON_FAR_READ_RUB
                .public MON_FAR_HEX, MON_FAR_PACK, MON_FAR_SADDR, MON_FAR_CLR, MON_FAR_LDAY
                .public MON_FAR_ADDIN, MON_FAR_CGPC1, MON_FAR_NUMA, MON_FAR_NXTADD, MON_FAR_OUTALL
                .public MON_FAR_WRAX, MON_FAR_FROM, MON_FAR_TO, MON_FAR_PROMPT, MON_FAR_WHEREO
                .public MON_FAR_WHEREI, MON_FAR_RCHTTY, MON_FAR_DU11, MON_FAR_DU13, MON_FAR_LL
                .public MON_FAR_READ, MON_FAR_QM, MON_FAR_EQUAL, MON_FAR_PSL, MON_FAR_DONE
                .public MON_FAR_GCNT, MON_FAR_ED_GETC, MON_FAR_BSNEW_BASIC, MON_FAR_TOPNO
                .extern CRLF, BLANK, BLANK2, WRITAZ, READ_RUB, HEX
                .extern PACK, SADDR, CLR, LDAY, ADDIN, CGPC1
                .extern NUMA, NXTADD, OUTALL, WRAX, FROM, TO
                .extern PROMPT, WHEREO, WHEREI, RCHTTY, DU11, DU13
                .extern LL, READ, QM, EQUAL, PSL, DONE
                .extern GCNT, ED_GETC, BSNEW_BASIC, TOPNO

                ; =============================================================
                ; SECTION: monitor_bridge ($00E000 - $00FF7F)
                ; =============================================================
                .section monitor_bridge, text

; --- Reset Boot Stub: Power-on or hardware reset arrives here via $FFFC ---
; Option A: While CONFIG_REG_1 bit 0 (RAM_EN_E000) = 0, reads to $00E000-$00FFFF
; fetch from Flash ($20E000-$20FFFF) and writes go through to Bank 0 SRAM.
RESET_BOOT:
                sei
                cld
                clc
                xce                     ; Switch to 65C816 Native Mode (E=0)
                rep #0x30               ; 16-bit A, X, Y (M=0, X=0)
                lda ##0x1FFF            ; Byte count - 1 = 8192 - 1 ($2000 bytes: $E000-$FFFF)
                ldx ##0xE000            ; Source: $00:E000 (reads Flash while RAM_EN_E000=0)
                ldy ##0xE000            ; Dest:   $00:E000 (writes through to Bank 0 SRAM)
                mvn #0x00, #0x00        ; Copy Monitor + Vectors into Bank 0 Shadow SRAM
                sep #0x30               ; 8-bit A, X, Y (M=1, X=1)
                lda #0x03               ; Bit 0 = 1 (RAM_EN_E000), Bit 1 = 1 (MON_WP write-protect)
                sta CONFIG_REG_1        ; Switch $00E000-$00FFFF reads to SRAM & lock write-protect
                jmp RSET                ; Enter Native Monitor RSET in Bank 0 SRAM

; --- Native Mode (E=0) Interrupt Entry Stubs (4-byte stack frame) ---
; Stack on entry: [1,s]=P, [2,s]=PCL, [3,s]=PCH, [4,s]=PBR
NAT_NMI_BOOT:
                cld
                rep #0x30               ; 16-bit C, X, Y so full 16-bit X & Y can be saved
                sta long:SAVA           ; Save full 16-bit C (SAVA=A, SAVAH=B)
                xba
                sta long:SAVAH
                txa                     ; A = 16-bit X (B=XH, A=XL)
                xba
                sta long:SAVXH          ; Save XH before SEP #0x30 clears it
                tya                     ; A = 16-bit Y (B=YH, A=YL)
                xba
                sta long:SAVYH          ; Save YH before SEP #0x30 clears it
                sep #0x30               ; Enforce 8-bit A, X, Y
                phb
                pla
                sta long:SAVDBR         ; Save user Data Bank Register (DBR)
                lda #0x00
                sta long:SAVE_EMU       ; Record E=0 (Native Mode)
                pha
                plb                     ; Set DBR = $00 for Monitor RAM ($A4xx)
                lda long:SAVAH          ; Restore B:A so NMIV3's 16-bit capture sees intact C
                xba
                lda long:SAVA
                jmp NMIV1               ; Stack = [P, PCL, PCH, PBR]

NAT_IRQ_BOOT:
                cld
                jmp IRQV1               ; Preserve M/X/XH/YH/DBR; IRQV3/IRQV4 use PHP/SEP #$20/long:

NAT_BRK_BOOT:
                cld
                rep #0x30               ; 16-bit C, X, Y so full 16-bit X & Y can be saved
                sta long:SAVA           ; Save full 16-bit C (SAVA=A, SAVAH=B)
                xba
                sta long:SAVAH
                txa                     ; A = 16-bit X (B=XH, A=XL)
                xba
                sta long:SAVXH          ; Save XH before SEP #0x30 clears it
                tya                     ; A = 16-bit Y (B=YH, A=YL)
                xba
                sta long:SAVYH          ; Save YH before SEP #0x30 clears it
                sep #0x30               ; Enforce 8-bit A, X, Y
                phb
                pla
                sta long:SAVDBR         ; Save user Data Bank Register (DBR)
                lda #0x00
                sta long:SAVE_EMU       ; Record E=0 (Native Mode)
                pha
                plb                     ; Set DBR = $00 for Monitor RAM ($A4xx)
                lda long:SAVAH          ; Restore B:A so IRQ_BRK's 16-bit capture sees intact C
                xba
                lda long:SAVA
                jmp IRQ_BRK             ; Stack = [P, PCL, PCH, PBR]

; --- Emulation Mode (E=1) NMI Bridge (3-byte -> 4-byte Native frame) ---
; Stack on entry: [1,s]=P, [2,s]=PCL, [3,s]=PCH
EMU_NMI_BOOT:
                cld
                clc
                xce                     ; Enter Native Mode (E=0), M=1, X=1
                sep #0x30
                sta long:SAVA           ; Save user A first
                phb
                pla
                sta long:SAVDBR         ; Save user Data Bank Register (DBR)
                lda #0x01
                sta long:SAVE_EMU       ; Record E=1 (Emulation Mode)
                lda #0x00
                sta long:SAVAH
                sta long:SAVXH
                sta long:SAVYH
                pha                     ; Allocate 1 extra byte on stack
                lda 2,s                 ; Shift P down
                sta 1,s
                lda 3,s                 ; Shift PCL down
                sta 2,s
                lda 4,s                 ; Shift PCH down
                sta 3,s
                lda #0x00               ; Insert PBR = $00
                sta 4,s
                pha
                plb                     ; Set DBR = $00
                lda long:SAVA           ; Restore user A so NMIV3's STA SAVA is valid
                jmp NMIV1               ; Stack = [P, PCL, PCH, PBR=$00]

; --- Emulation Mode (E=1) IRQ / BRK Bridge ---
; Stack on entry: [1,s]=P, [2,s]=PCL, [3,s]=PCH
EMU_IRQ_BOOT:
                pha                     ; Save user A temporarily ([1,s]=A, [2,s]=P)
                lda 2,s                 ; Inspect pushed P
                and #0x10               ; Check B flag (Bit 4)
                bne EMU_IS_BRK$
                pla                     ; Hardware IRQ in E=1: service VIA CA1 only, else safe RTI
                jmp IRQV3_EMU

EMU_IS_BRK$:
                lda long:IRQV2+1        ; Check high byte of IRQV2 ($A405): <$E0 means hooked by RAM or Language ROM!
                cmp #0xE0
                bcs EMU_MON_BRK$        ; >=$E0 (Monitor IRQV3 or legacy $E154) -> enter NEO Monitor <B>BRK
                pla                     ; Restore user A in Emulation Mode (E=1)
                jmp (IRQV2)             ; Dispatch to 6502 BRK handler (e.g. PL/65 $B6E1)

EMU_MON_BRK$:
                pla                     ; Restore user A
                cld
                clc
                xce                     ; Enter Native Mode (E=0), M=1, X=1
                sep #0x30
                sta long:SAVA           ; Save user A first
                phb
                pla
                sta long:SAVDBR         ; Save user Data Bank Register (DBR)
                lda #0x01
                sta long:SAVE_EMU       ; Record E=1 (Emulation Mode)
                lda #0x00
                sta long:SAVAH
                sta long:SAVXH
                sta long:SAVYH
                pha                     ; Allocate 1 extra byte on stack
                lda 2,s                 ; Shift P down
                sta 1,s
                lda 3,s                 ; Shift PCL down
                sta 2,s
                lda 4,s                 ; Shift PCH down
                sta 3,s
                lda #0x00               ; Insert PBR = $00
                sta 4,s
                pha
                plb                     ; Set DBR = $00
                lda long:SAVA           ; Restore user A so IRQ_BRK's STA SAVA is valid
                jmp IRQ_BRK             ; Stack = [P, PCL, PCH, PBR=$00]

; --- Helper for GOBK / REENTR: RTI in Native (E=0) or Emulation (E=1) Mode ---
; Stack on entry holds Native 4-byte frame: [1,s]=P, [2,s]=PCL, [3,s]=PCH, [4,s]=PBR
; Note: DBR already holds user's SAVDBR, so use long: addressing for Bank $00 Monitor RAM!
RTI_RESTORE_MODE:
                sta long:TEMPA          ; Preserve restored user A in Bank $00 Monitor RAM
                lda long:SAVE_EMU
                bne RTI_TO_EMU$
                lda long:TEMPA          ; Restore user A
                rti                     ; Native Mode RTI (pulls P, PCL, PCH, PBR)

RTI_TO_EMU$:
                lda 3,s                 ; Shift PCH up over PBR (discard PBR)
                sta 4,s
                lda 2,s                 ; Shift PCL up
                sta 3,s
                lda 1,s                 ; Shift P up
                ora #0x30               ; Ensure M=1, X=1 bits in Emulation P
                sta 2,s
                lda long:TEMPA          ; Restore user A
                plp                     ; Dummy-pop 1 byte -> 3-byte frame [P, PCL, PCH]
                sec
                xce                     ; Switch to 6502 Emulation Mode (E=1)
                rti                     ; Emulation Mode RTI (pulls P, PCL, PCH)

; --- Command Loop Return ---
BR_COMIN:
                clc
                xce                     ; Switch back to Native Mode (E=0)
                sep #0x30
                jmp COMIN               ; Jump to monitor command loop

MON_FAR_OUTPUT:    jsr OUTPUT
                   rtl
MON_FAR_GETTTY:    jsr GETTTY
                   rtl
MON_FAR_GETKY:     jsr GETKY
                   rtl
MON_FAR_RTC_READ:  jsr RTC_READ_REG
                   rtl
MON_FAR_RTC_WRITE: jsr RTC_WRITE_REG
                   rtl
MON_FAR_CRLF:        jsr CRLF
                   rtl
MON_FAR_BLANK:       jsr BLANK
                   rtl
MON_FAR_BLANK2:      jsr BLANK2
                   rtl
MON_FAR_WRITAZ:      jsr WRITAZ
                   rtl
MON_FAR_READ_RUB:    jsr READ_RUB
                   rtl
MON_FAR_HEX:         jsr HEX
                   rtl
MON_FAR_PACK:        jsr PACK
                   rtl
MON_FAR_SADDR:       jsr SADDR
                   rtl
MON_FAR_CLR:         jsr CLR
                   rtl
MON_FAR_LDAY:        jsr LDAY
                   rtl
MON_FAR_ADDIN:       jsr ADDIN
                   rtl
MON_FAR_CGPC1:       jsr CGPC1
                   rtl
MON_FAR_NUMA:        jsr NUMA
                   rtl
MON_FAR_NXTADD:      jsr NXTADD
                   rtl
MON_FAR_OUTALL:      jsr OUTALL
                   rtl
MON_FAR_WRAX:        jsr WRAX
                   rtl
MON_FAR_FROM:        jsr FROM
                   rtl
MON_FAR_TO:          jsr TO
                   rtl
MON_FAR_PROMPT:      jsr PROMPT
                   rtl
MON_FAR_WHEREO:      jsr WHEREO
                   rtl
MON_FAR_WHEREI:      jsr WHEREI
                   rtl
MON_FAR_RCHTTY:      jsr RCHTTY
                   rtl
MON_FAR_DU11:        jsr DU11
                   rtl
MON_FAR_DU13:        jsr DU13
                   rtl
MON_FAR_LL:          jsr LL
                   rtl
MON_FAR_READ:        jsr READ
                   rtl
MON_FAR_QM:          jsr QM
                   rtl
MON_FAR_EQUAL:       jsr EQUAL
                   rtl
MON_FAR_PSL:         jsr PSL
                   rtl
MON_FAR_DONE:        jsr DONE
                   rtl
MON_FAR_GCNT:        jsr GCNT
                   rtl
MON_FAR_ED_GETC:     jsr ED_GETC
                   rtl
MON_FAR_BSNEW_BASIC: jsr BSNEW_BASIC
                   rtl
MON_FAR_TOPNO:       jsr TOPNO
                   rtl

                ; =============================================================
                ; SECTION: calypsi_api_table ($00FF00 - $00FF7F)
                ; Fixed 4-byte JMP long vectors for Calypsi C Runtime Library
                ; =============================================================
                ; =============================================================
                ; SECTION: calypsi_api_ext ($00FF7C - $00FF7F)
                ; Extension vector slot below monitor_trampolines ($00FF80)
                ; =============================================================
                .section calypsi_api_ext, root

                jmp long:CALYPSI_SD_OPEN_APPEND ; $00FF7C (24)

                .section calypsi_api_table, root

                jmp long:CALYPSI_WARM_START    ; $00FF00 (0)
                jmp long:CALYPSI_SYS_INFO      ; $00FF04 (1)
                jmp long:CALYPSI_UART_PUTC     ; $00FF08 (2)
                jmp long:CALYPSI_UART_GETC     ; $00FF0C (3)
                jmp long:CALYPSI_UART_POLL     ; $00FF10 (4)
                jmp long:CALYPSI_RTC_GET       ; $00FF14 (5)
                jmp long:CALYPSI_RTC_SET       ; $00FF18 (6)
                jmp long:CALYPSI_SD_OPEN_IN    ; $00FF1C (7)
                jmp long:CALYPSI_SD_OPEN_OUT   ; $00FF20 (8)
                jmp long:CALYPSI_SD_READ_BYTE  ; $00FF24 (9)
                jmp long:CALYPSI_SD_WRITE_BYTE ; $00FF28 (10)
                jmp long:CALYPSI_SD_CLOSE_IN   ; $00FF2C (11)
                jmp long:CALYPSI_SD_CLOSE_OUT  ; $00FF30 (12)
                jmp long:CALYPSI_SD_UNLINK     ; $00FF34 (13)
                jmp long:CALYPSI_SD_RENAME     ; $00FF38 (14)
                jmp long:CALYPSI_SD_FREE       ; $00FF3C (15)
                jmp long:CALYPSI_SD_MKDIR      ; $00FF40 (16)
                jmp long:CALYPSI_SD_RMDIR      ; $00FF44 (17)
                jmp long:CALYPSI_SD_CHDIR      ; $00FF48 (18)
                jmp long:CALYPSI_SD_GETCWD     ; $00FF4C (19)
                jmp long:CALYPSI_SD_OPENDIR    ; $00FFD4 (20)
                jmp long:CALYPSI_SD_READDIR    ; $00FFD8 (21)
                jmp long:CALYPSI_SD_SEEK       ; $00FFDC (22)
                jmp long:CALYPSI_FLASH_BURN    ; $00FFE0 (23)

                ; =============================================================
                ; SECTION: monitor_trampolines ($00FF80 - $00FFE2)
                ; =============================================================
                .section monitor_trampolines, root

TTYTST_STUB:    lda #0                  ; $FFA1 (Orig $E842) Hardwired to TTY
ROONEK_STUB:                            ; $FFD7 (Orig $ECEF)
TOGTA1_STUB:                            ; $FF8F (Orig $E6BD)
TOGTA2_STUB:    rts                     ; $FF92 (Orig $E6CB)


                ; =============================================================
                ; SECTION: monitor_native_vectors ($00FFE4 - $00FFEF)
                ; Hardware 65C816 Native Mode (E=0) Interrupt Vectors
                ; =============================================================
                .section monitor_native_vectors, root

                .word .word0 NAT_BRK_BOOT ; $FFE4 - Native COP
                .word .word0 NAT_BRK_BOOT ; $FFE6 - Native BRK
                .word .word0 NAT_BRK_BOOT ; $FFE8 - Native ABORT
                .word .word0 NAT_NMI_BOOT ; $FFEA - Native NMI
                .word 0x0000              ; $FFEC - Reserved
                .word .word0 NAT_IRQ_BOOT ; $FFEE - Native IRQ

                ; =============================================================
                ; SECTION: monitor_vectors ($00FFFA - $00FFFF)
                ; Hardware 6502/65C816 Emulation Mode Interrupt Vectors
                ; =============================================================
                .section monitor_vectors, root

                .word .word0 EMU_NMI_BOOT ; $FFFA - Emulation NMI Vector
                .word .word0 RESET_BOOT   ; $FFFC - RESET Vector
                .word .word0 EMU_IRQ_BOOT ; $FFFE - Emulation IRQ/BRK Vector
