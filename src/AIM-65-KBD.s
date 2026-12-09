;=============================================================================
; AIM-65 NEO Standalone USB Keyboard Driver (CH9350L @ $00:A080 / IRQ4B)
;=============================================================================
; Resident in Bank $00 MonitorROM with 256-byte ring buffer and state in
; Bank $00 SRAM ($00:A500-$00:A61B).
;
; - Zero XCE mode switching in IRQV3_EMU, GETKY, and GETTTY.
; - Transparent across E=1 (6502 Emulation), E=0 M=1/X=1, E=0 M=0/X=0 (16-bit),
;   D=1 (Decimal Mode), and arbitrary caller DBR/DPR.
;=============================================================================
                #include "AIM-65-Monitor-RevB-equates.h"

                .public KBD_INIT_STATE
                .public KBD_IRQ_CAPTURE_EMU, KBD_IRQ_CAPTURE_NAT
                .public GETKY, GETTTY

                .section monitor_code, text

; Far-callable from Bank $20 INIT_UART_FAR (JSL KBD_INIT_STATE)
KBD_INIT_STATE:
                PHP
                CLD
                PHB
                REP #0x10
                PHX
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                LDX #0x1B
KIS_CLR$:       STZ KBD_RAW_HEAD,X
                DEX
                BPL KIS_CLR$
                REP #0x10
                PLX
                PLB
                PLP
                RTL

; Fast Bank $00 ISR capture for Emulation Mode (E=1) & Native helper.
; Preconditions: M=1, X=1, interrupts masked (I=1). Uses long addressing so
; caller DBR is completely irrelevant. Zero XCE, max 5 bytes stack depth.
KBD_IRQ_CAPTURE_EMU:
                LDA long:KBD_READ
                CMP #0xFF
                BEQ KICE_DONE$
                PHX
KICE_PUSH$:     PHA                     ; 1,S = captured byte
                LDA long:KBD_RAW_HEAD
                INC A                   ; 8-bit wrap 0..255
                CMP long:KBD_RAW_TAIL
                BEQ KICE_FULL$
                TAX                     ; X = next_head
                LDA long:KBD_RAW_HEAD
                PHA                     ; 1,S = old_head, 2,S = byte
                TXA
                STA long:KBD_RAW_HEAD
                PLX                     ; X = old_head
                PLA                     ; A = byte
                STA long:KBD_RAW_BUF,X  ; Store into $00:A500 + X
                BRA KICE_NEXT$
KICE_FULL$:     PLA                     ; Ring full -> drop byte
KICE_NEXT$:     LDA long:KBD_READ
                CMP #0xFF
                BNE KICE_PUSH$
                PLX
KICE_DONE$:     RTS

; Far wrapper called from Bank $20 IRQV3_DISPATCH_FAR (M=1, X=1, DBR=$00)
KBD_IRQ_CAPTURE_NAT:
                JSR KBD_IRQ_CAPTURE_EMU
                RTL

; Internal helper (M=1, X=1, DBR=$00, I=1): push A into $00:A500 ring
KBD_PUSH_RAW:
                PHX
                PHA
                LDA KBD_RAW_HEAD
                INC A
                CMP KBD_RAW_TAIL
                BEQ KPR_FULL$
                LDX KBD_RAW_HEAD
                STA KBD_RAW_HEAD
                PLA
                STA KBD_RAW_BUF,X
                PLX
                RTS
KPR_FULL$:      PLA
                PLX
                RTS

; Internal helper (M=1, X=1, DBR=$00): Carry=0 + A=byte, or Carry=1 empty
KBD_POP_RAW:
                PHX
                LDX KBD_RAW_TAIL
                CPX KBD_RAW_HEAD
                BEQ KPOP_EMPTY$
                LDA KBD_RAW_BUF,X
                INC KBD_RAW_TAIL
                PLX
                CLC
                RTS
KPOP_EMPTY$:    PLX
                SEC
                RTS

; Internal helper (M=1, X=1, DBR=$00): enqueue A into KBD_ASCII_Q[0..3]
KBD_ENQUEUE_OUT:
                PHX
                LDX KBD_Q_LEN
                CPX #4
                BCS KEO_FULL$
                STA KBD_ASCII_Q,X
                INX
                STX KBD_Q_LEN
KEO_FULL$:      PLX
                RTS

; Internal helper (M=1, X=1, DBR=$00): dequeue A from KBD_ASCII_Q
KBD_DEQUEUE_OUT:
                PHX
                LDA KBD_Q_LEN
                BEQ KDO_EMPTY$
                LDA KBD_ASCII_Q
                PHA
                LDX #0
KDO_SHIFT$:     INX
                CPX KBD_Q_LEN
                BCS KDO_DONE$
                LDA KBD_ASCII_Q,X
                STA KBD_ASCII_Q-1,X
                BRA KDO_SHIFT$
KDO_DONE$:      DEC KBD_Q_LEN
                PLA
                PLX
                CLC
                RTS
KDO_EMPTY$:     PLX
                SEC
                RTS

; Internal helper (M=1, X=1, DBR=$00): set frame state bits [3:1] from A
KBD_SET_STATE:
                PHA
                LDA KBD_FLAGS
                AND #0xF1
                ORA 1,S
                STA KBD_FLAGS
                PLA
                RTS

; Internal helper (M=1, X=1, DBR=$00, D=0): translate HID usage in A and
; enqueue directly into KBD_ASCII_Q (preserves ESC [ A/B/C/D order).
KBD_HID_TO_CHAR:
                PHX
                PHY
                PHA                     ; 1,S = HID usage code

                CMP #0x52               ; Up Arrow -> ESC [ A
                BNE KHC_CHK_DN$
                LDA #0x1B
                JSR KBD_ENQUEUE_OUT
                LDA #'['
                JSR KBD_ENQUEUE_OUT
                LDA #'A'
                JSR KBD_ENQUEUE_OUT
                JMP KHC_DONE

KHC_CHK_DN$:    CMP #0x51               ; Down Arrow -> ESC [ B
                BNE KHC_CHK_RT$
                LDA #0x1B
                JSR KBD_ENQUEUE_OUT
                LDA #'['
                JSR KBD_ENQUEUE_OUT
                LDA #'B'
                JSR KBD_ENQUEUE_OUT
                JMP KHC_DONE

KHC_CHK_RT$:    CMP #0x4F               ; Right Arrow -> ESC [ C
                BNE KHC_CHK_LT$
                LDA #0x1B
                JSR KBD_ENQUEUE_OUT
                LDA #'['
                JSR KBD_ENQUEUE_OUT
                LDA #'C'
                JSR KBD_ENQUEUE_OUT
                JMP KHC_DONE

KHC_CHK_LT$:    CMP #0x50               ; Left Arrow -> ESC [ D
                BNE KHC_CHK_ALPHA$
                LDA #0x1B
                JSR KBD_ENQUEUE_OUT
                LDA #'['
                JSR KBD_ENQUEUE_OUT
                LDA #'D'
                JSR KBD_ENQUEUE_OUT
                JMP KHC_DONE

KHC_CHK_ALPHA$: CMP #0x04               ; 'a'..'z' (0x04..0x1D)
                BCC KHC_CHK_CTRL_MISC
                CMP #0x1E
                BCS KHC_CHK_CTRL_MISC
                SEC
                SBC #0x04
                CLC
                ADC #'a'
                STA 1,S                 ; Save lowercase 'a'..'z' at 1,S

                LDA KBD_MODS
                AND #0x11               ; Ctrl active?
                BEQ KHC_NOT_CTRL$
                LDA 1,S
                AND #0x1F               ; Ctrl-A..Z -> $01..$1A
                JMP KHC_CHAR_OK

KHC_NOT_CTRL$:  LDX #0
                LDA KBD_MODS
                AND #0x22               ; Shift active?
                BEQ KHC_CHK_CAPS$
                INX
KHC_CHK_CAPS$:  STX KBD_PKT_IDX
                LDA KBD_FLAGS
                AND #0x01               ; CapsLock active?
                EOR KBD_PKT_IDX         ; Shift XOR CapsLock
                BEQ KHC_LOWER$
                LDA 1,S
                EOR #0x20               ; Lowercase -> Uppercase
                JMP KHC_CHAR_OK
KHC_LOWER$:     LDA 1,S
                JMP KHC_CHAR_OK

KHC_CHK_CTRL_MISC:
                CMP #0x28               ; Enter -> CR
                BEQ KHC_CR$
                CMP #0x58               ; Keypad Enter -> CR
                BEQ KHC_CR$
                CMP #0x29               ; ESC
                BEQ KHC_ESC$
                CMP #0x2A               ; Backspace -> BS ($08)
                BEQ KHC_BS$
                CMP #0x2B               ; TAB ($09)
                BEQ KHC_TAB$
                CMP #0x2C               ; Space ($20)
                BEQ KHC_SPC$
                CMP #0x4C               ; Delete ($7F)
                BEQ KHC_DEL$

                LDX #0
KHC_SYM_LOOP$:  LDA KBD_SYM_HID,X
                BEQ KHC_DONE
                CMP 1,S
                BEQ KHC_SYM_FOUND$
                INX
                BRA KHC_SYM_LOOP$

KHC_SYM_FOUND$: LDA KBD_MODS
                AND #0x22
                BEQ KHC_SYM_UNSHIFT$
                LDA KBD_SYM_SH,X
                BRA KHC_CHAR_OK
KHC_SYM_UNSHIFT$:
                LDA KBD_SYM_UN,X
                BRA KHC_CHAR_OK

KHC_CR$:        LDA #0x0D
                BRA KHC_CHAR_OK
KHC_ESC$:       LDA #0x1B
                BRA KHC_CHAR_OK
KHC_BS$:        LDA #0x08
                BRA KHC_CHAR_OK
KHC_TAB$:       LDA #0x09
                BRA KHC_CHAR_OK
KHC_SPC$:       LDA #0x20
                BRA KHC_CHAR_OK
KHC_DEL$:       LDA #0x7F

KHC_CHAR_OK:    JSR KBD_ENQUEUE_OUT

KHC_DONE:       PLA
                PLY
                PLX
                RTS

; Process 8-byte HID report in Bank $00 KBD_REPORT_BUF[0..7]
KBD_PROCESS_REPORT:
                PHX
                PHY
                LDA KBD_PKT_IDX
                PHA                     ; Preserve caller KBD_PKT_IDX

                LDA KBD_REPORT_BUF+0
                STA KBD_MODS

                LDX #2
KPR_CAP_CHK$:   LDA KBD_REPORT_BUF,X
                CMP #0x39
                BNE KPR_CAP_NXT$
                LDY #5
                STZ KBD_PKT_IDX
KPR_WAS_CAP$:   LDA KBD_PREV_KEYS,Y
                CMP #0x39
                BNE KPR_WAS_NXT$
                INC KBD_PKT_IDX
KPR_WAS_NXT$:   DEY
                BPL KPR_WAS_CAP$
                LDA KBD_PKT_IDX
                BNE KPR_CAP_NXT$
                LDA KBD_FLAGS
                EOR #0x01
                STA KBD_FLAGS
KPR_CAP_NXT$:   INX
                CPX #8
                BCC KPR_CAP_CHK$

                STZ KBD_Q_LEN

                LDX #2
KPR_KEY_LOOP$:  LDA KBD_REPORT_BUF,X
                BEQ KPR_KEY_NEXT$
                CMP #0x01
                BEQ KPR_KEY_NEXT$
                CMP #0x39
                BEQ KPR_KEY_NEXT$

                LDY #5
                STZ KBD_PKT_IDX
KPR_HELD_CHK$:  LDA KBD_PREV_KEYS,Y
                CMP KBD_REPORT_BUF,X
                BNE KPR_HELD_NXT$
                INC KBD_PKT_IDX
KPR_HELD_NXT$:  DEY
                BPL KPR_HELD_CHK$

                LDA KBD_PKT_IDX
                BNE KPR_KEY_NEXT$

                LDA KBD_REPORT_BUF,X
                JSR KBD_HID_TO_CHAR

KPR_KEY_NEXT$:  INX
                CPX #8
                BCC KPR_KEY_LOOP$

                LDX #0
KPR_SAVE_PREV$: LDA KBD_REPORT_BUF+2,X
                STA KBD_PREV_KEYS,X
                INX
                CPX #6
                BCC KPR_SAVE_PREV$

                PLA
                STA KBD_PKT_IDX
                PLY
                PLX
                RTS

; Advance CH9350 frame parser by 1 byte in A (M=1, X=1, DBR=$00)
KBD_STEP_PARSER:
                PHX
                PHA
                LDA KBD_FLAGS
                AND #0x0E
                TAX
                PLA
                JMP (KSP_JTBL,X)

KSP_JTBL:       .word KSP_S0, KSP_S1, KSP_S2, KSP_S3
                .word KSP_S4, KSP_S5, KSP_S6, KSP_S7

KSP_S0:         CMP #0x57
                BNE KSP_S0_RET$
                LDA #0x02
                JSR KBD_SET_STATE
KSP_S0_RET$:    JMP KSP_RET

KSP_S1:         CMP #0xAB
                BEQ KSP_S1_OK$
                LDA #0x00
                JSR KBD_SET_STATE
                JMP KSP_RET
KSP_S1_OK$:     LDA #0x04
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S2:         CMP #0x01               ; State 2/3/4 fixed 8-byte boot report
                BEQ KSP_S2_FIX$
                CMP #0x82               ; State 0/1 4-byte heartbeat (1 status byte follows)
                BEQ KSP_S2_HB$
                CMP #0x88               ; State 0/1 variable HID report
                BEQ KSP_S2_VAR$
                CMP #0x83               ; State 0/1 paired HID report
                BEQ KSP_S2_VAR$
                LDA #0x00
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S2_FIX$:    STZ KBD_PKT_IDX
                LDA #8
                STA KBD_PKT_LEN
                LDA #0x06
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S2_HB$:     LDA #0x0E               ; State 7: discard 1 status byte -> S0
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S2_VAR$:    LDA #0x08
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S3:         LDX KBD_PKT_IDX
                STA KBD_REPORT_BUF,X
                INX
                STX KBD_PKT_IDX
                CPX #8
                BCC KSP_RET
                JSR KBD_PROCESS_REPORT
                LDA #0x00
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S4:         STA KBD_PKT_LEN
                STZ KBD_PKT_IDX
                STZ KBD_DEV_KIND
                LDA #0x0A
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S5:         LDX KBD_PKT_IDX
                CPX #0
                BNE KSP_S5_BODY$
                STA KBD_DEV_KIND
                BRA KSP_S5_INC$
KSP_S5_BODY$:   CPX #9
                BCS KSP_S5_INC$
                DEX
                STA KBD_REPORT_BUF,X
                INX
KSP_S5_INC$:    INX
                STX KBD_PKT_IDX
                CPX #9
                BNE KSP_S5_CHK_END$
                LDA KBD_DEV_KIND
                AND #0x30
                CMP #0x10
                BNE KSP_S5_CHK_END$
                JSR KBD_PROCESS_REPORT
KSP_S5_CHK_END$:
                LDX KBD_PKT_IDX
                CPX KBD_PKT_LEN
                BCC KSP_RET
                LDA #2                  ; Consume Seq + Checksum (2 bytes)
                STA KBD_PKT_LEN
                STZ KBD_PKT_IDX
                LDA #0x0C
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S6:         INC KBD_PKT_IDX
                LDA KBD_PKT_IDX
                CMP #2
                BCC KSP_RET
                LDA #0x00
                JSR KBD_SET_STATE
                JMP KSP_RET

KSP_S7:         LDA #0x00               ; Discard 1 trailing status byte -> S0
                JSR KBD_SET_STATE

KSP_RET:        PLX
                RTS

KBD_SYM_HID:    .byte 0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27
                .byte 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x00

; 21 bytes matching KBD_SYM_HID unshifted: 1234567890-=[]\;'`,./
KBD_SYM_UN:     .byte 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x30
                .byte 0x2D, 0x3D, 0x5B, 0x5D, 0x5C, 0x3B, 0x27, 0x60, 0x2C, 0x2E, 0x2F

; 21 bytes matching KBD_SYM_HID shifted: !@#$%^&*()_+{}|:"~<>?
KBD_SYM_SH:     .byte 0x21, 0x40, 0x23, 0x24, 0x25, 0x5E, 0x26, 0x2A, 0x28, 0x29
                .byte 0x5F, 0x2B, 0x7B, 0x7D, 0x7C, 0x3A, 0x22, 0x7E, 0x3C, 0x3E, 0x3F

; ============================================================================
; GETKY - NON-BLOCKING DUAL-SOURCE POLL (UART_A + CH9350, Bank $00)
; ----------------------------------------------------------------------------
; Returns: A = ASCII char (Z=0) or 0x00 (Z=1).
; Preserves: X, Y (16-bit in E=0, 8-bit in E=1), B (high byte of C), DBR,
;            E, M, X, D, I, V, C. Zero XCE, zero Bank $20 calls.
; ============================================================================
GETKY:          PHP
                CLD
                PHB
                REP #0x10               ; 16-bit X/Y if E=0 (no-op if E=1)
                PHX
                PHY
                SEP #0x30               ; 8-bit A, X, Y (preserves B in E=0)
                LDA #0x00
                PHA
                PLB                     ; DBR = $00

                ; 1. Fast check: already-decoded multi-byte sequence (e.g. ESC [ A)
                LDA KBD_Q_LEN
                BEQ GK_CHK_UART$
                JSR KBD_DEQUEUE_OUT
                BRA GK_RETURN$

                ; 2. Fast check: UART_A RHR ready
GK_CHK_UART$:   LDY #REG_LSR
                LDA UART_A,Y
                AND #0x01
                BEQ GK_POLL_KBD$
                LDY #REG_THR_RHR
                LDA UART_A,Y
                BRA GK_RETURN$

                ; 3. Atomically drain any unread CH9350 hardware bytes into $A500 ring
GK_POLL_KBD$:   PHP
                SEI
GK_DRAIN$:      LDA KBD_READ
                CMP #0xFF
                BEQ GK_DRAIN_DONE$
                JSR KBD_PUSH_RAW
                BRA GK_DRAIN$
GK_DRAIN_DONE$: PLP

                ; 4. Advance parser until an output char is produced or ring empties
GK_PARSE_LOOP$: LDA KBD_Q_LEN
                BEQ GK_POP_NEXT$
                JSR KBD_DEQUEUE_OUT
                BRA GK_RETURN$
GK_POP_NEXT$:   JSR KBD_POP_RAW
                BCS GK_NONE$
                JSR KBD_STEP_PARSER
                BRA GK_PARSE_LOOP$

GK_NONE$:       LDA #0x00

                ; Restore X, Y, DBR, caller M/X/D/I/V/C with N/Z updated from A
GK_RETURN$:     STA long:KBD_TEMP
                REP #0x10
                PLY
                PLX
                PLB
                PLA                     ; Caller P
                AND #0x7D               ; Clear N (bit 7) and Z (bit 1)
                STA long:KBD_P_TMP
                LDA long:KBD_TEMP       ; Compute N and Z from return byte (M=1 still active!)
                PHP
                PLA
                AND #0x82               ; Keep only N and Z
                ORA long:KBD_P_TMP      ; Merge with caller M, X, D, I, V, C
                PHA
                LDA long:KBD_TEMP       ; Reload 8-bit return value (B untouched!)
                PLP                     ; Restore caller M/X/D/I/V/C + new N/Z
                RTS

; ============================================================================
; GETTTY - BLOCKING DUAL-SOURCE READ (UART_A or CH9350, Bank $00)
; ----------------------------------------------------------------------------
; Waits until UART_A or CH9350 produces a non-zero byte; returns byte in A.
; Preserves full X, Y, B, DBR, E, M, X, D, I, V, C.
; ============================================================================
GETTTY:         JSR GETKY
                BEQ GETTTY
                RTS
