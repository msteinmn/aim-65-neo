;=============================================================================
; AIM-65 UART, Rev A, November 2026
;=============================================================================

                     #include "AIM-65-Monitor-RevB-equates.h"

                     .extern PHXY, PLXY

                     .public INIT_UART, OUTTTY_B, GETTTY_B, I2C_WRITE_BYTE

                     .section monitor_code, root

; ============================================================================
; SUBROUTINE: INIT_UART
; Description: Full initialization of XR16M752 Channels A and B.
; Input: None
; Output: None
; Clobbers: A, X, Y
; ============================================================================

; ---------------------------------------------------------
; STEP 1: INITIALIZE CHANNEL A (USB BRIDGE)
; ---------------------------------------------------------

INIT_UART:
               ; 1. Set LCR to Normal Mode (Clear DLAB) to ensure clean state
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_A,Y

               ; 2. Enable FIFOs and Reset them
               LDY #REG_FCR_ISR_EFR
               LDA #FCR_FIFO_EN_RST
               STA UART_A,Y

               ; 3. Unlock Enhanced Features to configure Auto RTS/CTS
               ; Write $BF to LCR to allow writing to EFR (Offset 2)
               LDY #REG_LCR
               LDA #LCR_UNLOCK_EFR
               STA UART_A,Y

               ; Write EFR: Enable Enhanced Block + Auto RTS + Auto CTS
               LDY #REG_FCR_ISR_EFR
               LDA #EFR_PORT_A_CFG
               STA UART_A,Y   ; Offset 2 acts as EFR when LCR=$BF

               ; Restore LCR to Normal Operation (8-N-1)
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_A,Y

               ; 4. Configure MCR: Assert RTS# (Bit 1 = 1)
               ; Auto RTS requires the pin to be initially asserted low by software
               ; before the hardware takes over management based on FIFO levels.
               LDY #REG_MCR
               LDA #MCR_RTSA_ASSERT
               STA UART_A,Y

               ; 5. Set Baud Rate Divisors
               ; Set DLAB bit (Bit 7 of LCR) to access DLL/DLM
               LDY #REG_LCR
               LDA #0x83                ; $80 (DLAB) | $03 (8N1)
               STA UART_A,Y

               LDY #REG_THR_RHR
               LDA #BAUD_DLL_VAL       ; Low Byte of Divisor (4)
               STA UART_A,Y            ; Offset 0 is DLL when DLAB=1

               LDY #REG_IER_DLM
               LDA #BAUD_DLM_VAL       ; High Byte of Divisor (0)
               STA UART_A,Y            ; Offset 1 is DLM when DLAB=1

               ; Clear DLAB bit to return to normal data operation
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_A,Y

               ; 6. Disable Interrupts (Polling mode assumed for simplicity)
               LDY #REG_IER_DLM
               LDA #0x00
               STA UART_A,Y         ; Offset 1 is IER when DLAB=0


; ---------------------------------------------------------
; STEP 2: INITIALIZE CHANNEL B (I2C MASTER)
; ---------------------------------------------------------

               ; 1. Set LCR to Normal Mode (Clear DLAB)
               LDY #REG_LCR
               LDA #LCR_8N1
               STA UART_B,Y

               ; 2. Enable FIFOs and Reset them
               LDY #REG_FCR_ISR_EFR
               LDA #FCR_FIFO_EN_RST
               STA UART_B,Y

               ; 3. Unlock Enhanced Features (Optional for basic mode,
               ;    but good practice if EFR was previously touched)
               LDY #REG_LCR
               LDA #LCR_UNLOCK_EFR
               STA UART_B,Y

               LDY #REG_FCR_ISR_EFR
               LDA #EFR_PORT_B_CFG  ; Enable Enhanced Block Only
               STA UART_B,Y

               LDY #REG_LCR
               LDA #LCR_8N1         ; Restore Normal LCR
               STA UART_B,Y

               ; 4. Configure MCR: No Flow Control
               LDY #REG_MCR
               LDA #MCR_DEFAULT
               STA UART_B,Y

               ; 5. Set Baud Rate Divisors for 9600 Baud
               ; Formula: Clock/(16*Baud) = 7372800/153600 = 48 ($30)
               LDY #REG_LCR
               LDA #LCR_DIV_8N1     ; Set DLAB=1
               STA UART_B,Y

               LDY #REG_THR_RHR
               LDA #0x30             ; Low Byte Divisor (48)
               STA UART_B,Y    ; DLL Register

               LDY #REG_IER_DLM
               LDA #0x00             ; High Byte Divisor
               STA UART_B,Y    ; DLM Register

               LDY #REG_LCR
               LDA #LCR_8N1         ; Clear DLAB, return to Data Mode
               STA UART_B,Y

               ; 6. Disable Interrupts (Polling Mode)
               LDY #REG_IER_DLM
               LDA #0x00
               STA UART_B,Y

               ; 7. FLUSH STARTUP BYTES ("OK")
               ; The SC18IM704 sends 0x4F ('O') and 0x4B ('K') on boot.
               ; We must discard them before using the bus.
               JSR FLUSH_B_RX

               RTS

; ============================================================================
; HELPER: FLUSH_B_RX - Discard all pending bytes in UART B Receive Buffer
; ----------------------------------------------------------------------------
; DESCRIPTION: Reads and discards bytes from UART B until the Data Ready
;              flag (LSR Bit 0) is clear. Essential after SC18IM704 power-up.
; INPUT:       None
; OUTPUT:      RX Buffer Empty
; CLOBBERS:    A, Y
; ============================================================================
FLUSH_B_RX:    LDY #REG_LSR
FLUSH_LOOP$    LDA UART_B,Y         ; Read Line Status Register
               AND #0x01             ; Check Bit 0 (Data Ready)
               BEQ FLUSH_DONE$
               LDY #REG_THR_RHR     ; If 0, buffer empty, exit loop
               LDA UART_B,Y         ; Read and discard byte
               BRA FLUSH_LOOP$      ; Check again
FLUSH_DONE$    RTS

; ============================================================================
; SUBROUTINE: I2C_WRITE_BYTE - Send 1 Byte to I2C Device via SC18IM704
; ----------------------------------------------------------------------------
; INPUT:  A = Data Byte
;         X = I2C Target Address (Pre-shifted, e.g., $06 for RP2040)
; OUTPUT: None
; CLOBBERS: A, X, Y
; NOTE:   Sends 'S' (Addr) (1) (Data) 'P'. Blocking poll.
; ============================================================================
I2C_WRITE_BYTE: PHA             ; Save Data
               STX SAVX         ; Save Target Addr

               LDA #'S'         ; Start Command
               JSR OUTTTY_B

               LDY SAVX
               TYA
               ASL A            ; Ensure LSB is 0 (Write Mode)
               AND #0xFE
               JSR OUTTTY_B     ; Send Target Address

               LDA #0x01        ; Byte Count = 1
               JSR OUTTTY_B

               PLA              ; Retrieve Data
               JSR OUTTTY_B     ; Send Data

               LDA #'P'         ; Stop Command
               JMP OUTTTY_B     ; Send Stop & Return

; ============================================================================
; HELPER: OUTTTY_B - Transmit Byte to UART Channel B
; ----------------------------------------------------------------------------
; Polls THR Empty (Bit 5). Preserves A,X,Y via stack/RAM
; ============================================================================
OUTTTY_B:      PHA              ; Save Data
               JSR PHXY         ; Save Context (Using your new RAM-based PHXY)

               LDY #REG_LSR     ; Point to Channel B ($A908)
WAIT_TX_B$     LDA UART_B,Y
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
GETTTY_B:      JSR PHXY          ; Save Context

               LDY #REG_LSR      ; Point to Channel B ($A908)
WAIT_RX_B$     LDA UART_B,Y
               AND #0x01         ; Check Bit 0 (Data Ready)
               BEQ WAIT_RX_B$

               LDY #REG_THR_RHR
               LDA UART_B,Y      ; Read RX Register

               JMP PLXY          ; Restore Context
