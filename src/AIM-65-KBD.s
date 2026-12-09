;=============================================================================
; AIM-65 NEO Standalone USB Keyboard Driver (CH9350L @ $00:A080 / IRQ4B)
;=============================================================================
; Mode-agnostic 65C816 far entry points (safe for both E=0 Native and E=1
; Emulation callers; preserves 16-bit C (B:A), X, Y, DBR, P, and E).
;=============================================================================
                #include "AIM-65-Monitor-RevB-equates.h"

                .public KBD_INIT_STATE, KBD_IRQ_CAPTURE_FAR, GETKY_FAR, GETTTY_FAR

                .section sd_dos_bss, bss
KBD_RAW_HEAD:   .space 1
KBD_RAW_TAIL:   .space 1
KBD_RAW_BUF:    .space 256
KBD_REPORT_BUF: .space 8

                .section monitor_api_far, text

KBD_INIT_STATE:
                PHP
                PHB
                REP #0x30
                PHA
                PHX
                SEP #0x30
                LDA #0x00
                PHA
                PLB
                STA long:KBD_RAW_HEAD
                STA long:KBD_RAW_TAIL
                STZ KBD_MODS
                STZ KBD_FLAGS
                STZ KBD_PKT_LEN
                STZ KBD_PKT_IDX
                STZ KBD_DEV_KIND
                STZ KBD_Q_LEN
                LDX #5
KIS_CLR$:       STZ KBD_PREV_KEYS,X
                DEX
                BPL KIS_CLR$
                REP #0x30
                PLX
                PLA
                PLB
                PLP
                RTL

; Internal helper (M=1, X=1, DBR=$00, caller holds I=1): push A into 256-byte ring
KBD_PUSH_RAW:
                PHX
                PHA                     ; 1,S = byte to push
                LDA long:KBD_RAW_HEAD
                INC A                   ; 8-bit wrap 0..255
                CMP long:KBD_RAW_TAIL
                BEQ KPR_FULL$
                PHA                     ; 1,S = next_head, 2,S = byte
                LDA long:KBD_RAW_HEAD
                TAX
                PLA
                STA long:KBD_RAW_HEAD
                PLA
                STA long:KBD_RAW_BUF,X
                PLX
                RTL
KPR_FULL$:      PLA
                PLX
                RTL

; Internal helper (M=1, X=1, DBR=$00): Carry=0 + A=byte, or Carry=1 empty
KBD_POP_RAW:
                PHX
                LDA long:KBD_RAW_TAIL
                CMP long:KBD_RAW_HEAD
                BEQ KPOP_EMPTY$
                TAX
                LDA long:KBD_RAW_BUF,X
                PHA
                TXA
                INC A                   ; 8-bit wrap 0..255
                STA long:KBD_RAW_TAIL
                PLA
                PLX
                CLC
                RTL
KPOP_EMPTY$:    PLX
                SEC
                RTL

; Internal helper (M=1, X=1, DBR=$00): enqueue A into KBD_ASCII_Q[0..3]
KBD_ENQUEUE_OUT:
                PHX
                PHA
                LDX KBD_Q_LEN
                CPX #4
                BCS KEO_FULL$
                PLA
                STA KBD_ASCII_Q,X
                INX
                STX KBD_Q_LEN
                PLX
                RTL
KEO_FULL$:      PLA
                PLX
                RTL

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
                RTL
KDO_EMPTY$:     PLX
                SEC
                RTL

; Far ISR capture entry point: drains $00:A080 into Bank $1F 256-byte ring buffer.
; Saves full 16-bit C (B:A), X (XH:XL), Y (YH:YL), DBR, and P before SEP #0x30,
; so both Native (E=0) and Emulation (E=1) interrupt paths are 100% preserved.
KBD_IRQ_CAPTURE_FAR:
                PHP
                PHB
                REP #0x30
                PHA
                PHX
                PHY
                SEP #0x30
                LDA #0x00
                PHA
                PLB
KIRC_LOOP$:     LDA long:KBD_READ
                CMP #0xFF
                BEQ KIRC_DONE$
                JSL KBD_PUSH_RAW
                BRA KIRC_LOOP$
KIRC_DONE$:     REP #0x30
                PLY
                PLX
                PLA
                PLB
                PLP
                RTL

; Internal helper (M=1, X=1, DBR=$00): atomically drain $00:A080 under SEI
KBD_POLL_HW_TO_RING:
                PHP
                SEI
KPH_LOOP$:      LDA long:KBD_READ
                CMP #0xFF
                BEQ KPH_DONE$
                JSL KBD_PUSH_RAW
                BRA KPH_LOOP$
KPH_DONE$:      PLP
                RTL

; Internal helper (M=1, X=1, DBR=$00): set frame state bits [3:1] from A
KBD_SET_STATE:
                PHA
                LDA KBD_FLAGS
                AND #0xF1
                ORA 1,S
                STA KBD_FLAGS
                PLA
                RTL

; Internal helper (M=1, X=1, DBR=$00): translate HID usage in A and enqueue
; directly into KBD_ASCII_Q (preserves exact multi-byte ESC [ A/B/C/D order).
KBD_HID_TO_CHAR:
                PHX
                PHY
                PHA                     ; 1,S = HID usage code

                CMP #0x52               ; Up Arrow -> ESC [ A
                BNE KHC_CHK_DN$
                LDA #0x1B
                JSL KBD_ENQUEUE_OUT
                LDA #'['
                JSL KBD_ENQUEUE_OUT
                LDA #'A'
                JSL KBD_ENQUEUE_OUT
                BRL KHC_DONE

KHC_CHK_DN$:    CMP #0x51               ; Down Arrow -> ESC [ B
                BNE KHC_CHK_RT$
                LDA #0x1B
                JSL KBD_ENQUEUE_OUT
                LDA #'['
                JSL KBD_ENQUEUE_OUT
                LDA #'B'
                JSL KBD_ENQUEUE_OUT
                BRL KHC_DONE

KHC_CHK_RT$:    CMP #0x4F               ; Right Arrow -> ESC [ C
                BNE KHC_CHK_LT$
                LDA #0x1B
                JSL KBD_ENQUEUE_OUT
                LDA #'['
                JSL KBD_ENQUEUE_OUT
                LDA #'C'
                JSL KBD_ENQUEUE_OUT
                BRL KHC_DONE

KHC_CHK_LT$:    CMP #0x50               ; Left Arrow -> ESC [ D
                BNE KHC_CHK_ALPHA$
                LDA #0x1B
                JSL KBD_ENQUEUE_OUT
                LDA #'['
                JSL KBD_ENQUEUE_OUT
                LDA #'D'
                JSL KBD_ENQUEUE_OUT
                BRL KHC_DONE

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
                BRL KHC_CHAR_OK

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
                BRL KHC_CHAR_OK
KHC_LOWER$:     LDA 1,S
                BRL KHC_CHAR_OK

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
KHC_SYM_LOOP$:  LDA long:KBD_SYM_HID,X
                BEQ KHC_DONE
                CMP 1,S
                BEQ KHC_SYM_FOUND$
                INX
                BRA KHC_SYM_LOOP$

KHC_SYM_FOUND$: LDA KBD_MODS
                AND #0x22
                BEQ KHC_SYM_UNSHIFT$
                LDA long:KBD_SYM_SH,X
                BRA KHC_CHAR_OK
KHC_SYM_UNSHIFT$:
                LDA long:KBD_SYM_UN,X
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

KHC_CHAR_OK:    JSL KBD_ENQUEUE_OUT

KHC_DONE:       PLA
                PLY
                PLX
                RTL

; Process 8-byte HID report in Bank $1F KBD_REPORT_BUF[0..7]
KBD_PROCESS_REPORT:
                PHX
                PHY
                LDA KBD_PKT_IDX
                PHA                     ; Preserve caller KBD_PKT_IDX

                LDA long:KBD_REPORT_BUF+0
                STA KBD_MODS

                LDX #2
KPR_CAP_CHK$:   LDA long:KBD_REPORT_BUF,X
                CMP #0x39
                BNE KPR_CAP_NXT$
                LDY #5
                LDA #0x00
                STA KBD_PKT_IDX
KPR_WAS_CAP$:   LDA KBD_PREV_KEYS,Y
                CMP #0x39
                BNE KPR_WAS_NXT$
                LDA #0x01
                STA KBD_PKT_IDX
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
KPR_KEY_LOOP$:  LDA long:KBD_REPORT_BUF,X
                BEQ KPR_KEY_NEXT$
                CMP #0x01
                BEQ KPR_KEY_NEXT$
                CMP #0x39
                BEQ KPR_KEY_NEXT$

                LDY #5
                LDA #0x00
                STA KBD_PKT_IDX
KPR_HELD_CHK$:  LDA KBD_PREV_KEYS,Y
                CMP long:KBD_REPORT_BUF,X
                BNE KPR_HELD_NXT$
                LDA #0x01
                STA KBD_PKT_IDX
KPR_HELD_NXT$:   DEY
                BPL KPR_HELD_CHK$

                LDA KBD_PKT_IDX
                BNE KPR_KEY_NEXT$

                LDA long:KBD_REPORT_BUF,X
                JSL KBD_HID_TO_CHAR

KPR_KEY_NEXT$:  INX
                CPX #8
                BCC KPR_KEY_LOOP$

                LDX #0
KPR_SAVE_PREV$: LDA long:KBD_REPORT_BUF+2,X
                STA KBD_PREV_KEYS,X
                INX
                CPX #6
                BCC KPR_SAVE_PREV$

                PLA
                STA KBD_PKT_IDX         ; Restore caller KBD_PKT_IDX
                PLY
                PLX
                RTL

; Advance CH9350 frame parser by 1 byte in A (M=1, X=1, DBR=$00)
KBD_STEP_PARSER:
                PHX
                PHA
                LDA KBD_FLAGS
                AND #0x0E
                TAX
                PLA
                CPX #0x00
                BNE KSP_N0$
                BRL KSP_S0
KSP_N0$:        CPX #0x02
                BNE KSP_N1$
                BRL KSP_S1
KSP_N1$:        CPX #0x04
                BNE KSP_N2$
                BRL KSP_S2
KSP_N2$:        CPX #0x06
                BNE KSP_N3$
                BRL KSP_S3
KSP_N3$:        CPX #0x08
                BNE KSP_N4$
                BRL KSP_S4
KSP_N4$:        CPX #0x0A
                BNE KSP_N5$
                BRL KSP_S5
KSP_N5$:        CPX #0x0C
                BNE KSP_N6$
                BRL KSP_S6
KSP_N6$:        BRL KSP_S7

KSP_S0:         CMP #0x57
                BNE KSP_S0_RET$
                LDA #0x02
                JSL KBD_SET_STATE
KSP_S0_RET$:    BRL KSP_RET

KSP_S1:         CMP #0xAB
                BEQ KSP_S1_OK$
                LDA #0x00
                JSL KBD_SET_STATE
                BRL KSP_RET
KSP_S1_OK$:     LDA #0x04
                JSL KBD_SET_STATE
                BRL KSP_RET

KSP_S2:         CMP #0x01               ; State 2/3/4 fixed 8-byte boot report
                BEQ KSP_S2_FIX$
                CMP #0x82               ; State 0/1 4-byte heartbeat (1 status byte follows)
                BEQ KSP_S2_HB$
                CMP #0x88               ; State 0/1 variable HID report
                BEQ KSP_S2_VAR$
                CMP #0x83               ; State 0/1 paired HID report
                BEQ KSP_S2_VAR$
                LDA #0x00
                JSL KBD_SET_STATE
                BRL KSP_RET

KSP_S2_FIX$:    STZ KBD_PKT_IDX
                LDA #8
                STA KBD_PKT_LEN
                LDA #0x06
                JSL KBD_SET_STATE
                BRL KSP_RET

KSP_S2_HB$:     LDA #0x0E               ; State 7: discard 1 status byte -> S0
                JSL KBD_SET_STATE
                BRL KSP_RET

KSP_S2_VAR$:    LDA #0x08
                JSL KBD_SET_STATE
                BRL KSP_RET

KSP_S3:         LDX KBD_PKT_IDX
                STA long:KBD_REPORT_BUF,X
                INX
                STX KBD_PKT_IDX
                CPX #8
                BCC KSP_S3_RET$
                JSL KBD_PROCESS_REPORT
                LDA #0x00
                JSL KBD_SET_STATE
KSP_S3_RET$:    BRL KSP_RET

KSP_S4:         STA KBD_PKT_LEN
                STZ KBD_PKT_IDX
                STZ KBD_DEV_KIND
                LDA #0x0A
                JSL KBD_SET_STATE
                BRL KSP_RET

KSP_S5:         LDX KBD_PKT_IDX
                CPX #0
                BNE KSP_S5_BODY$
                STA KBD_DEV_KIND
                BRA KSP_S5_INC$
KSP_S5_BODY$:   CPX #9
                BCS KSP_S5_INC$
                DEX                     ; Store bytes 1..8 into KBD_REPORT_BUF[0..7]
                STA long:KBD_REPORT_BUF,X
                INX
KSP_S5_INC$:    INX
                STX KBD_PKT_IDX
                CPX #9
                BNE KSP_S5_CHK_END$
                LDA KBD_DEV_KIND
                AND #0x30
                CMP #0x10
                BNE KSP_S5_CHK_END$
                JSL KBD_PROCESS_REPORT
KSP_S5_CHK_END$:
                LDX KBD_PKT_IDX
                CPX KBD_PKT_LEN
                BCC KSP_RET
                LDA #2                  ; Consume Seq + Checksum (2 bytes)
                STA KBD_PKT_LEN
                STZ KBD_PKT_IDX
                LDA #0x0C
                JSL KBD_SET_STATE
                BRA KSP_RET

KSP_S6:         INC KBD_PKT_IDX
                LDA KBD_PKT_IDX
                CMP #2
                BCC KSP_RET
                LDA #0x00
                JSL KBD_SET_STATE
                BRA KSP_RET

KSP_S7:         ; Discard 1 trailing status byte of 4-byte 57 AB 82 [Status] heartbeat
                LDA #0x00
                JSL KBD_SET_STATE

KSP_RET:        PLX
                RTL

KBD_SYM_HID:    .byte 0x1E, 0x1F, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27
                .byte 0x2D, 0x2E, 0x2F, 0x30, 0x31, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x00

; 21 bytes matching KBD_SYM_HID unshifted: 1234567890-=[]\;'`,./
KBD_SYM_UN:     .byte 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x30
                .byte 0x2D, 0x3D, 0x5B, 0x5D, 0x5C, 0x3B, 0x27, 0x60, 0x2C, 0x2E, 0x2F

; 21 bytes matching KBD_SYM_HID shifted: !@#$%^&*()_+{}|:"~<>?
KBD_SYM_SH:     .byte 0x21, 0x40, 0x23, 0x24, 0x25, 0x5E, 0x26, 0x2A, 0x28, 0x29
                .byte 0x5F, 0x2B, 0x7B, 0x7D, 0x7C, 0x3A, 0x22, 0x7E, 0x3C, 0x3E, 0x3F

; Non-blocking dual-input poll (UART_A + CH9350).
; Preserves full 16-bit X, Y, DBR, P, and E; returns A = char (Z=0) or 0 (Z=1).
GETKY_FAR:
                PHP
                PHB
                REP #0x30
                PHX
                PHY
                SEP #0x30
                LDA #0x00
                PHA
                PLB

                JSL KBD_DEQUEUE_OUT
                BCC GKF_GOT_CHAR$

                LDY #REG_LSR
                LDA UART_A,Y
                AND #0x01
                BEQ GKF_POLL_KBD$
                LDY #REG_THR_RHR
                LDA UART_A,Y
                BRA GKF_GOT_CHAR$

GKF_POLL_KBD$:  JSL KBD_POLL_HW_TO_RING

GKF_PARSE_LOOP$:
                JSL KBD_DEQUEUE_OUT
                BCC GKF_GOT_CHAR$
                JSL KBD_POP_RAW
                BCS GKF_NONE$
                JSL KBD_STEP_PARSER
                BRA GKF_PARSE_LOOP$

GKF_GOT_CHAR$:  STA long:TEMPA
                REP #0x30
                PLY
                PLX
                PLB
                PLP
                LDA long:TEMPA
                RTL

GKF_NONE$:      REP #0x30
                PLY
                PLX
                PLB
                PLP
                LDA #0x00
                RTL

; Blocking dual-input read (UART_A or CH9350).
; Preserves full 16-bit X, Y, DBR, P, and E; returns byte in A.
GETTTY_FAR:
                PHP
                PHB
                REP #0x30
                PHX
                PHY
                SEP #0x30
                LDA #0x00
                PHA
                PLB
GTF_LOOP$:      JSL GETKY_FAR
                CMP #0x00
                BEQ GTF_LOOP$
                STA long:TEMPA
                REP #0x30
                PLY
                PLX
                PLB
                PLP
                LDA long:TEMPA
                RTL
