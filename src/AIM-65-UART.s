;=============================================================================
; AIM-65 UART, Rev B, December 2026
;=============================================================================

                     #include "AIM-65-Monitor-RevB-equates.h"

                     .extern PHXY, PLXY, KBD_INIT_STATE

                     .public INIT_UART, OUTTTY_B, GETTTY_B, I2C_WRITE_BYTE

                     .section monitor_code, root

; ============================================================================
; SUBROUTINE: INIT_UART (5-byte Bank 0 trampoline -> Bank $20 monitor_api_far)
; ============================================================================
INIT_UART:     JSL INIT_UART_FAR
               RTS

; ============================================================================
; SUBROUTINE: I2C_WRITE_BYTE - Send 1 Byte to I2C Device via SC18IM704
; ----------------------------------------------------------------------------
; INPUT:  A = Data Byte
;         X = 7-bit I2C Target Address (e.g., $42 for RP2040)
; OUTPUT: None (Preserves A, X, Y and SAVX)
; ============================================================================
I2C_WRITE_BYTE: PHA             ; Save Data (stack-only; preserves A, X, Y & SAVX)
               PHX
               PHY

               LDA #'S'         ; Start Command
               JSR OUTTTY_B

               TXA              ; 7-bit I2C address -> 8-bit Write Address
               ASL A
               AND #0xFE
               JSR OUTTTY_B

               LDA #0x01        ; Byte Count = 1
               JSR OUTTTY_B

               LDA 3,S          ; Peek saved Data byte on stack (1=Y, 2=X, 3=A)
               JSR OUTTTY_B

               LDA #'P'         ; Stop Command
               JSR OUTTTY_B

               PLY
               PLX
               PLA
               RTS

; ============================================================================
; HELPER: OUTTTY_B - Transmit Byte to UART Channel B
; ----------------------------------------------------------------------------
; Polls THR Empty (Bit 5). Preserves A, X, Y via RAM-based PHXY/PLXY.
; ============================================================================
OUTTTY_B:      PHA              ; Save Data
               JSR PHXY         ; Save Context

               LDY #REG_LSR     ; Point to Channel B ($A908)
WAIT_TX_B$:    LDA UART_B,Y
               AND #0x20        ; Check Bit 5 (THR Empty)
               BEQ WAIT_TX_B$

               PLA              ; Get Data
               LDY #REG_THR_RHR
               STA UART_B,Y     ; Write to TX Register

               JMP PLXY         ; Restore Context and Return

; ============================================================================
; HELPER: GETTTY_B - Receive Byte from UART Channel B
; ----------------------------------------------------------------------------
; Polls Data Ready (Bit 0). Returns Byte in A.
; ============================================================================
GETTTY_B:      JSR PHXY         ; Save Context

               LDY #REG_LSR     ; Point to Channel B ($A908)
WAIT_RX_B$:    LDA UART_B,Y
               AND #0x01        ; Check Bit 0 (Data Ready)
               BEQ WAIT_RX_B$

               LDY #REG_THR_RHR
               LDA UART_B,Y     ; Read RX Register

               JMP PLXY         ; Restore Context


; ============================================================================
; BANK $20 FAR INITIALIZATION (monitor_api_far, called from RSET with DBR=$00)
; ============================================================================
                     .section monitor_api_far, text

INIT_UART_FAR:
               ; --- STEP 1: INITIALIZE CHANNEL A (USB BRIDGE, 115,200 BPS) ---
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_A,Y

               LDY #REG_FCR_ISR_EFR
               LDA #FCR_FIFO_EN_RST
               STA UART_A,Y

               LDY #REG_LCR
               LDA #LCR_UNLOCK_EFR
               STA UART_A,Y

               LDY #REG_FCR_ISR_EFR
               LDA #EFR_PORT_A_CFG
               STA UART_A,Y

               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_A,Y

               LDY #REG_MCR
               LDA #MCR_RTSA_ASSERT
               STA UART_A,Y

               LDY #REG_LCR
               LDA #LCR_DIV_8N1
               STA UART_A,Y

               LDY #REG_THR_RHR
               LDA #BAUD_DLL_VAL
               STA UART_A,Y

               LDY #REG_IER_DLM
               LDA #BAUD_DLM_VAL
               STA UART_A,Y

               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_A,Y

               LDY #REG_IER_DLM
               LDA #0x00
               STA UART_A,Y

               ; --- STEP 2: INITIALIZE CHANNEL B (SC18IM704 AT 9600 BOOT BAUD) ---
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_B,Y

               LDY #REG_FCR_ISR_EFR
               LDA #FCR_FIFO_EN_RST
               STA UART_B,Y

               LDY #REG_LCR
               LDA #LCR_UNLOCK_EFR
               STA UART_B,Y

               LDY #REG_FCR_ISR_EFR
               LDA #EFR_PORT_B_CFG
               STA UART_B,Y

               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_B,Y

               LDY #REG_MCR
               LDA #MCR_DEFAULT
               STA UART_B,Y

               LDY #REG_LCR
               LDA #LCR_DIV_8N1
               STA UART_B,Y

               LDY #REG_THR_RHR
               LDA #0x30             ; 9600 baud (7.3728 MHz / (16 * 48))
               STA UART_B,Y

               LDY #REG_IER_DLM
               LDA #0x00
               STA UART_B,Y

               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_B,Y

               LDY #REG_IER_DLM
               LDA #0x00
               STA UART_B,Y

               ; Flush SC18IM704 startup "OK" bytes
               JSL FLUSH_B_FAR

               ; --- STEP 3: UPGRADE SC18IM704 TO 388 kHz I2C & 115,200 BPS ---
               ; I2CCLKL=$0A, I2CCLKH=$09 -> 7.3728 MHz / 19 = 388 kHz (<= 400 kHz)
               ; BRG0=$30, BRG1=$00 -> (7372800 / 115200) - 16 = 48 ($0030)
               LDA #'W'
               JSL TX_B_FAR
               LDA #SC18_REG_I2CCLKL
               JSL TX_B_FAR
               LDA #0x0A
               JSL TX_B_FAR
               LDA #SC18_REG_I2CCLKH
               JSL TX_B_FAR
               LDA #0x09
               JSL TX_B_FAR
               LDA #SC18_REG_BRG0
               JSL TX_B_FAR
               LDA #0x30
               JSL TX_B_FAR
               LDA #SC18_REG_BRG1
               JSL TX_B_FAR
               LDA #0x00
               JSL TX_B_FAR
               LDA #'P'
               JSL TX_B_FAR

               ; Wait for UART_B shift register empty (LSR Bit 6 = TEMT)
               LDY #REG_LSR
WAIT_TEMT_B$:  LDA UART_B,Y
               AND #0x40
               BEQ WAIT_TEMT_B$

               ; Switch XR68M752 Channel B to 115,200 bps (DLL=4, DLM=0)
               LDY #REG_LCR
               LDA #LCR_DIV_8N1
               STA UART_B,Y
               LDY #REG_THR_RHR
               LDA #BAUD_DLL_VAL
               STA UART_B,Y
               LDY #REG_IER_DLM
               LDA #BAUD_DLM_VAL
               STA UART_B,Y
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_B,Y

               ; --- STEP 4: PROBE RP2040 SPI DISPLAY AT 0x42 -> DISP_EN ---
               STZ DISP_EN
               JSL FLUSH_B_FAR
               LDA #'S'
               JSL TX_B_FAR
               LDA #RP2040_ADDR_W
               JSL TX_B_FAR
               LDA #0x01
               JSL TX_B_FAR
               LDA #0x0C             ; Form Feed (clear screen)
               JSL TX_B_FAR
               LDA #'P'
               JSL TX_B_FAR

               LDA #'R'
               JSL TX_B_FAR
               LDA #SC18_REG_I2CSTAT
               JSL TX_B_FAR
               LDA #'P'
               JSL TX_B_FAR
               JSL RX_B_FAR
               CMP #SC18_STAT_OK
               BNE INIT_UART_DONE$
               LDA #0x01
               STA DISP_EN
               JSL KBD_INIT_STATE
INIT_UART_DONE$:
               RTL

FLUSH_B_FAR:
FBF_LOOP$:     LDY #REG_LSR
               LDA UART_B,Y
               AND #0x01
               BEQ FBF_DONE$
               LDY #REG_THR_RHR
               LDA UART_B,Y
               BRA FBF_LOOP$
FBF_DONE$:     RTL

TX_B_FAR:      PHA
               LDY #REG_LSR
TBF_WAIT$:     LDA UART_B,Y
               AND #0x20
               BEQ TBF_WAIT$
               PLA
               LDY #REG_THR_RHR
               STA UART_B,Y
               RTL

RX_B_FAR:      LDY #REG_LSR
RBF_WAIT$:     LDA UART_B,Y
               AND #0x01
               BEQ RBF_WAIT$
               LDY #REG_THR_RHR
               LDA UART_B,Y
               RTL
