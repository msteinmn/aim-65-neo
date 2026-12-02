;=============================================================================
; AIM-65 RTC, Rev B, November 2026
;=============================================================================

                     #include "AIM-65-Monitor-RevB-equates.h"

                     .extern PHXY, PLXY, CRLF, NUMA
                     .extern OUTPUT, INALL, OUTTTY_B, GETTTY_B

                     .public CMD_T, CMD_C
                     .public RTC_READ_REG, RTC_WRITE_REG

                     .section monitor_code, root


; ============================================================================
; COMMAND: T - SET REAL TIME CLOCK (DS3231M)
; ----------------------------------------------------------------------------
; Interactive prompts with Backspace/Delete editing and Enter confirmation:
;   TIME (HHMMSS)=19:15:00
;   DATE (DDMMYY)=24.11.26
;   DAY (01-07)=02
;   SETTING... DONE
; ============================================================================

CMD_T:         JSR CRLF
               LDY #M_TIME_PROMPT-M_TIME_PROMPT
               JSR KEP          ; Prints " TIME (HHMMSS)="

               ; 1. Read Hours, Minutes, Seconds (HH:MM:SS)
               LDA #':'
               JSR GET_6BCD     ; Returns A=HH, X=MM, Y=SS
               STA RTC_BUF+2    ; Hour
               STX RTC_BUF+1    ; Min
               STY RTC_BUF+0    ; Sec

               JSR CRLF
               LDY #M_DATE_PROMPT-M_TIME_PROMPT
               JSR KEP          ; Prints " DATE (DDMMYY)="

               ; 2. Read Date, Month, Year (DD.MM.YY)
               LDA #'.'
               JSR GET_6BCD     ; Returns A=DD, X=MM, Y=YY
               STA RTC_BUF+4    ; Date
               STX RTC_BUF+5    ; Month
               STY RTC_BUF+6    ; Year

               JSR CRLF
               LDY #M_DAY_PROMPT-M_TIME_PROMPT
               JSR KEP          ; Prints " DAY (01-07)="

               ; 3. Read Day of Week (01-07)
               JSR GET_1DAY     ; Returns A = 1..7
               STA RTC_BUF+3    ; Day of Week

               JSR CRLF
               LDY #M_SETTING-M_TIME_PROMPT
               JSR KEP          ; Prints " SETTING... "

               ; --- Write Registers $00..$06 to DS3231M ---
               LDA RTC_BUF+0    ; Sec
               LDX #DS3231_ADDR_W
               LDY #RTC_SEC
               JSR RTC_WRITE_REG

               LDA RTC_BUF+1    ; Min
               LDX #DS3231_ADDR_W
               LDY #RTC_MIN
               JSR RTC_WRITE_REG

               LDA RTC_BUF+2    ; Hour
               LDX #DS3231_ADDR_W
               LDY #RTC_HOUR
               JSR RTC_WRITE_REG

               LDA RTC_BUF+3    ; Day of Week
               LDX #DS3231_ADDR_W
               LDY #RTC_DAY
               JSR RTC_WRITE_REG

               LDA RTC_BUF+4    ; Date
               LDX #DS3231_ADDR_W
               LDY #RTC_DATE
               JSR RTC_WRITE_REG

               LDA RTC_BUF+5    ; Month
               LDX #DS3231_ADDR_W
               LDY #RTC_MONTH
               JSR RTC_WRITE_REG

               LDA RTC_BUF+6    ; Year
               LDX #DS3231_ADDR_W
               LDY #RTC_YEAR
               JSR RTC_WRITE_REG

               LDY #M_DONE-M_TIME_PROMPT
               JSR KEP          ; Prints "DONE"
               JMP CRLF

; ============================================================================
; HELPER: GET_1DAY - Read single digit '1'-'7' with BS/DEL editing & CR confirm
; ----------------------------------------------------------------------------
; OUTPUT: A = Day of week ($01..$07)
; ============================================================================
GET_1DAY:      LDX #0

G1_LOOP$:      JSR INALL        ; Reads key and already echoes it
               AND #0x7F
               CMP #0x0D        ; Carriage Return (Enter)?
               BEQ G1_CR$
               CMP #0x08        ; Backspace (BS)?
               BEQ G1_BS$
               CMP #0x7F        ; Delete (DEL)?
               BEQ G1_BS$

               CMP #'1'
               BCC G1_LOOP$     ; Reject < '1'
               CMP #'7'+1
               BCS G1_LOOP$     ; Reject > '7'

               CPX #1           ; Already have 1 digit?
               BCS G1_LOOP$

               SEC
               SBC #'0'
               STA INBUF+0
               INX
               BRA G1_LOOP$

G1_BS$:        CPX #0
               BEQ G1_LOOP$
               DEX
               JSR ERASE_ONE
               BRA G1_LOOP$

G1_CR$:        CPX #1           ; Require 1 valid digit before accepting Enter
               BNE G1_LOOP$
               LDA INBUF+0
               RTS

; ============================================================================
; COMMAND: C - SHOW CURRENT TIME & DATE FROM RTC
; ----------------------------------------------------------------------------
; OUTPUT: " TIME: 19:15:03  24.11.26"
; ============================================================================
CMD_C:         JSR CRLF
               LDY #M_SHOW_HDR-M_TIME_PROMPT
               JSR KEP          ; Prints " TIME: "

               ; --- Read Hours:Minutes:Seconds ---
               LDX #DS3231_ADDR_R
               LDY #RTC_HOUR
               JSR RTC_READ_REG
               JSR NUMA         ; Print HH
               LDA #':'
               JSR OUTPUT

               LDX #DS3231_ADDR_R
               LDY #RTC_MIN
               JSR RTC_READ_REG
               JSR NUMA         ; Print MM
               LDA #':'
               JSR OUTPUT

               LDX #DS3231_ADDR_R
               LDY #RTC_SEC
               JSR RTC_READ_REG
               JSR NUMA         ; Print SS

               LDA #' '
               JSR OUTPUT
               LDA #' '
               JSR OUTPUT

               ; --- Read Date.Month.Year ---
               LDX #DS3231_ADDR_R
               LDY #RTC_DATE
               JSR RTC_READ_REG
               JSR NUMA         ; Print DD
               LDA #'.'
               JSR OUTPUT

               LDX #DS3231_ADDR_R
               LDY #RTC_MONTH
               JSR RTC_READ_REG
               JSR NUMA         ; Print MM
               LDA #'.'
               JSR OUTPUT

               LDX #DS3231_ADDR_R
               LDY #RTC_YEAR
               JSR RTC_READ_REG
               JSR NUMA         ; Print YY

               JMP CRLF


; ============================================================================
; HELPER: GET_6BCD - Read 6 decimal digits with BS/DEL editing & auto-separator
; ----------------------------------------------------------------------------
; INPUT:  A = Separator character to display after 2nd and 4th digits (':' or '.')
; OUTPUT: A = Packed BCD byte 0 (digits 0,1)
;         X = Packed BCD byte 1 (digits 2,3)
;         Y = Packed BCD byte 2 (digits 4,5)
; USES:   INBUF+0..INBUF+5 as temporary digit storage
; ============================================================================
GET_6BCD:      STA SAVX         ; Save separator char (':' or '.')
               LDX #0           ; Digit index (0..5)

G6_LOOP$:      JSR INALL        ; Read 1 key from active input device
               AND #0x7F
               CMP #0x0D        ; Carriage Return (Enter)?
               BEQ G6_CR$
               CMP #0x08        ; Backspace (BS)?
               BEQ G6_BS$
               CMP #0x7F        ; Delete (DEL)?
               BEQ G6_BS$

               CMP #'0'
               BCC G6_LOOP$     ; Ignore non-digits (including typed ':' or '.')
               CMP #'9'+1
               BCS G6_LOOP$

               CPX #6           ; Ignore extra digits past 6 until CR or BS
               BCS G6_LOOP$

               SEC
               SBC #'0'
               STA INBUF,X      ; Store raw digit (0..9)
               INX

               CPX #2           ; Auto-print separator after 2nd digit
               BEQ G6_SEP$
               CPX #4           ; Auto-print separator after 4th digit
               BEQ G6_SEP$
               BRA G6_LOOP$

G6_SEP$:       LDA SAVX
               JSR OUTPUT
               BRA G6_LOOP$

G6_BS$:        CPX #0           ; Nothing to erase?
               BEQ G6_LOOP$
               CPX #2           ; Cursor is right after 1st separator
               BEQ G6_BS_SEP$
               CPX #4           ; Cursor is right after 2nd separator
               BEQ G6_BS_SEP$
               BRA G6_BS_DIG$

G6_BS_SEP$:    JSR ERASE_ONE    ; Erase ':' or '.' on terminal
G6_BS_DIG$:    DEX
               JSR ERASE_ONE    ; Erase digit on terminal
               BRA G6_LOOP$

G6_CR$:        CPX #6           ; Require all 6 digits before accepting Enter
               BNE G6_LOOP$

               ; Pack 6 raw digits in INBUF+0..5 into 3 BCD bytes (A, X, Y)
               LDA INBUF+0
               ASL A
               ASL A
               ASL A
               ASL A
               ORA INBUF+1
               PHA              ; Save Byte 0 (HH or DD)

               LDA INBUF+2
               ASL A
               ASL A
               ASL A
               ASL A
               ORA INBUF+3
               TAX              ; X = Byte 1 (MM)

               LDA INBUF+4
               ASL A
               ASL A
               ASL A
               ASL A
               ORA INBUF+5
               TAY              ; Y = Byte 2 (SS or YY)

               PLA              ; A = Byte 0 (HH or DD)
               RTS


; ============================================================================
; HELPER: GET_2BCD - Read 2 decimal digits with BS/DEL editing, confirm with CR
; ----------------------------------------------------------------------------
; OUTPUT: A = Packed BCD byte
; USES:   INBUF+0..INBUF+1 as temporary digit storage
; ============================================================================
GET_2BCD:      LDX #0

G2_LOOP$:      JSR INALL
               AND #0x7F
               CMP #0x0D        ; Carriage Return (Enter)?
               BEQ G2_CR$
               CMP #0x08        ; Backspace (BS)?
               BEQ G2_BS$
               CMP #0x7F        ; Delete (DEL)?
               BEQ G2_BS$

               CMP #'0'
               BCC G2_LOOP$
               CMP #'9'+1
               BCS G2_LOOP$

               CPX #2
               BCS G2_LOOP$

               JSR OUTPUT
               SEC
               SBC #'0'
               STA INBUF,X
               INX
               BRA G2_LOOP$

G2_BS$:        CPX #0
               BEQ G2_LOOP$
               DEX
               JSR ERASE_ONE
               BRA G2_LOOP$

G2_CR$:        CPX #2
               BNE G2_LOOP$
               LDA INBUF+0
               ASL A
               ASL A
               ASL A
               ASL A
               ORA INBUF+1
               RTS


; ============================================================================
; HELPER: ERASE_ONE - Erase 1 character on terminal (BS, Space, BS)
; ============================================================================
ERASE_ONE:     LDA #0x08
               JSR OUTPUT
               LDA #' '
               JSR OUTPUT
               LDA #0x08
               JMP OUTPUT


; ============================================================================
; HELPER: RTC_READ_REG - Read One Byte from Specific RTC Register
; ============================================================================
RTC_READ_REG:  STY SAVY         ; Save Reg Addr

               ; --- Step 1: Set Pointer (Write Mode) ---
               LDA #'S'
               JSR OUTTTY_B

               LDA #DS3231_ADDR_W ; $D0
               JSR OUTTTY_B

               LDA #0x01         ; Count = 1
               JSR OUTTTY_B

               LDY SAVY
               TYA              ; Move Reg Addr to A
               JSR OUTTTY_B     ; Send Reg Addr

               LDA #'P'
               JSR OUTTTY_B     ; Stop

               ; --- Step 2: Read Data (Read Mode) ---
               LDA #'S'
               JSR OUTTTY_B

               LDA #DS3231_ADDR_R ; $D1
               JSR OUTTTY_B

               LDA #0x01         ; Count = 1
               JSR OUTTTY_B

               LDA #'P'
               JSR OUTTTY_B     ; Stop triggers read

               JMP GETTTY_B     ; Wait for and return data byte


; ============================================================================
; HELPER: RTC_WRITE_REG - Write One Byte to Specific RTC Register
; ============================================================================
RTC_WRITE_REG:
               PHA              ; Save Data
               STX SAVX         ; Save Slave Addr
               STY SAVY         ; Save Reg Addr

               ; Send Start Command 'S'
               LDA #'S'
               JSR OUTTTY_B

               ; Send Slave Address (Write Mode)
               LDY SAVX
               TYA
               AND #0xFE        ; Ensure LSB is 0 (Write)
               JSR OUTTTY_B

               ; Send Byte Count = 2 (Register Address + Data)
               LDA #0x02
               JSR OUTTTY_B

               ; Send Register Address
               LDY SAVY
               TYA
               JSR OUTTTY_B

               ; Send Data
               PLA
               JSR OUTTTY_B

               ; Send Stop Command 'P'
               LDA #'P'
               JMP OUTTTY_B     ; Return to Caller


; ============================================================================
; HELPER: KEP - Print High-Bit-Terminated String Relative to M_TIME_PROMPT
; ============================================================================
KEP:           LDA M_TIME_PROMPT,Y
               PHA             ; Save original byte (with MSB flag)
               AND #0x7F       ; Strip off MSB (data mask)
               JSR OUTPUT      ; Send character to output device
               INY             ; Advance to next character in table
               PLA             ; Retrieve saved original byte
               BPL KEP         ; If MSB was 0, continue loop; else return
               RTS             ; Return when terminator found


; ============================================================================
; MESSAGES (Y offset from M_TIME_PROMPT; last character has Bit 7 set)
; ============================================================================
M_TIME_PROMPT:  .ascii " TIME (HHMMSS)"
                .byte '=' | 0x80
M_DATE_PROMPT:  .ascii " DATE (DDMMYY)"
                .byte '=' | 0x80
M_DAY_PROMPT:   .ascii " DAY (1-7)"
                .byte '=' | 0x80
M_SETTING:      .ascii " SETTING..."
                .byte ' ' | 0x80
M_DONE:         .ascii "DON"
                .byte 'E' | 0x80
M_SHOW_HDR:     .ascii " TIME:"
                .byte ' ' | 0x80
