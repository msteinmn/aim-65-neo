;=============================================================================
; SECTION 1 - LANGUAGE ROM ENTRY POINTS
;=============================================================================
ASSEM_ENTRY     .equlab 0xD000      ; Assembler entry point
BASIEN_ENTRY    .equlab 0xB000      ; BASIC cold start entry
BASIRE_ENTRY    .equlab 0xB003      ; BASIC warm re-entry

;=============================================================================
; SECTION 2 - AIM-65 NEO HARDWARE CONSTANTS (BANK $00 ONLY: $00A000 - $00AFFF)
; NOTE: $A000-$AFFF is NOT mirrored into Banks $01-$27. Code running with
;       DBR != $00 (e.g., Bank $20 firmware or C code) MUST use 24-bit long
;       addressing (long:0x00Axxx) or set DBR = $00 before accessing I/O.
;=============================================================================
CONFIG_REG_1    .equlab 0xA000      ; CPLD Configuration Register 1 ($00A000)
CONFIG_REG_2    .equlab 0xA040      ; CPLD Configuration Register 2 ($00A040)

; Bit Masks for CONFIG_REG_1 ($00A000)
BIT_RAM_EN_E000 .equ 0b00000001     ; D[0]: 0 = Read $00E000-$00FFFF from Flash $20E000; 1 = SRAM
BIT_MON_WP      .equ 0b00000010     ; D[1]: 1 = Write-protect $00E000-$00FFFF SRAM
MON_CFG1_LOCKED .equ 0x03           ; RAM_EN_E000 | MON_WP

; Bit Masks for CONFIG_REG_2 ($00A040)
BIT_FLASH_EN    .equ 0b00000001     ; D[0]: Flash Write Enable
BIT_STEP_EN     .equ 0b00000010     ; D[1]: Single Step NMI Enable
BIT_BRK_EN      .equ 0b00000100     ; D[2]: Hardware BRK Trap Enable
BIT_SLOW_EN     .equ 0b00001000     ; D[3]: Slow Clock (1Hz) Enable

KBD_READ        .equlab 0xA080      ; Read returns scancode & clears IRQ ($00A080)
                                    ; 0xFF if empty

; ============================================================================
; CPLD SD CARD CONTROLLER DEFINITIONS ($00A0E0 - $00A0E3)
; ============================================================================
SD_DATA         .equlab 0xA0E0      ; R/W: Push/Pop Byte
SD_STAT_CTL     .equlab 0xA0E1      ; R: Status / W: Control
SD_CLK_DIV      .equlab 0xA0E2      ; R/W: Divider
SD_FIFO_CNT     .equlab 0xA0E3      ; R: Occupancy Counts
SD_STREAM       .equlab 0xA0E4      ; R: Pop RX & auto-push $FF; W: Push TX

; --- STATUS BITS (Read Only) ---
ST_IRQ          .equ 0b10000000     ; Bit 7: IRQ Pending
ST_TX_FULL      .equ 0b01000000     ; Bit 6: TX FIFO Full
ST_RX_EMPTY     .equ 0b00100000     ; Bit 5: RX FIFO Empty
ST_BUSY         .equ 0b00010000     ; Bit 4: SPI Engine Busy
ST_ERR          .equ 0b00001000     ; Bit 3: Error Flag
ST_CS_ON        .equ 0b00000100     ; Bit 2: CS Asserted
ST_EN_ON        .equ 0b00000010     ; Bit 1: Engine Enabled
ST_TX_EMPTY     .equ 0b00000001     ; Bit 0: TX FIFO Empty

; --- CONTROL BITS (Write Only) ---
CTL_ENABLE      .equ 0b00000001     ; Bit 0: Enable Engine
CTL_CS_ASSERT   .equ 0b00000010     ; Bit 1: Assert CS_N
CTL_CLR_ERR     .equ 0b00001000     ; Bit 3: Clear Error
CTL_FLUSH       .equ 0b00010000     ; Bit 4: Flush FIFOs/Reset
SD_FLUSH_EN     .equ 0b00010001     ; Bit 4 (Flush) | Bit 0 (Enable) = 0x11

; --- DEFAULT STATES ---
SD_IDLE_SEL     .equ 0x03           ; Engine On (Bit 0), CS Asserted (Bit 1)
SD_IDLE_DESEL   .equ CTL_ENABLE     ; Engine On, CS Low (Deselected)
SD_SAFE_INIT    .equ 9              ; ~200kHz @ 4MHz SysClk
SD_FAST_RUN     .equ 0              ; 2.0MHz @ 4MHz SysClk (SysClk / (2*(DIV+1)))

; --- SD-Card Directory Constants ---
ENTRY_SIZE      .equ 22             ; Number of Dir Bytes / file entry
DIR_SECTORS     .equ 3              ; Sectors reserved for Dir (3*512 Bytes)
DATA_START      .equ 3              ; Sector # Data start
MAX_ENTRIES     .equ 64             ; Max number of files (22*64) <= 3*512)
DATA_SECT_MAX   .equ 65530          ; 0xFFFA (~32MB using 512-byte sectors)
;=============================================================================

VIA             .equlab 0xA800      ; VIA 65C22 ($00A800)
TEENSY          .equlab 0xA840      ; Teensy 4.1 ($00A840)
UART_A          .equlab 0xA900      ; Channel A: 0x00A900 - 0x00A907
UART_B          .equlab 0xA908      ; Channel B: 0x00A908 - 0x00A90F

;=============================================================================
; SECTION 3 - CHARACTER CONSTANTS
;=============================================================================

CR              .equ 0x0D           ; Carriage return
LF              .equ 0x0A           ; Line feed
ESCAPE          .equ 0x1B           ; ESC key / escape character
RUB             .equ 0x08           ; Backspace / rubout
EQS             .equ 0xBD           ; '=' with MSB set, used as message terminator
SPACE           .equ 0x20           ; Space character
SLASH           .equ 0x2F           ; '/' path separator

; =============================================================================
; SECTION 4 - PAGE ZERO VARIABLES (Defined in zpage_shared.s, Bank $00)
; =============================================================================
                 .extern DST_PTR, SRC_PTR, ZP_ENT_PTR, MON_PTR
                 .extern NOWLN, BOTLN, TEXT, END, SAVE, OLDLEN, LENGTH, STRING

;=============================================================================
; SECTION 5 - ORIGINAL AIM-65 PAGE ONE VARIABLES, MOVED TO $00A880
;=============================================================================

AIM_P1_VAR      .equlab 0xA880      ; Relocation area (former 0x0100), 128 Bytes

BKS             .equlab AIM_P1_VAR          ; Soft breakpoint address table
S2              .equlab AIM_P1_VAR+0x06     ; Vertical count, used only on dump
UIN             .equlab AIM_P1_VAR+0x08     ; User input handler vector
UOUT            .equlab AIM_P1_VAR+0x0A     ; User output handler vector

KEYF3           .equlab AIM_P1_VAR+0x12     ; User function key 3 entry
KEYF3RTS        .equlab AIM_P1_VAR+0x14     ; Safe dummy RTS for un-programmed KEYF3

; Disassembler workspace
FORMA           .equlab AIM_P1_VAR+0x16     ; Disassembler format byte
LMNEM           .equlab AIM_P1_VAR+0x17     ; Left mnemonic byte
RMNEM           .equlab AIM_P1_VAR+0x18     ; Right mnemonic byte

; Assembler mnemonic-entry workspace
MOVAD           .equlab AIM_P1_VAR+0x26     ; Assembler addressing-mode workspace
TMASK1          .equlab MOVAD               ; Addressing mode mask 1
TMASK2          .equlab AIM_P1_VAR+0x27     ; Addressing mode mask 2, MOVAD+1

TYPE            .equlab AIM_P1_VAR+0x2E     ; Instruction/addressing type
CH              .equlab AIM_P1_VAR+0x30     ; Current character for mnemonic parsing
ADFLD           .equlab AIM_P1_VAR+0x33     ; Address field input buffer

;=============================================================================
; SECTION 6 - OLD 6532 RIOT INTERNAL RAM VARIABLES ($00A400 - $00A4FF)
; AIM-65 Language ROMs use absolute addresses for these in Bank $00.
;=============================================================================

MONRAM          .equlab 0xA400      ; AIM-65 6532 system RAM 0x00A400 - 0x00A47F

; Monitor interrupt vectors
IRQV4           .equlab 0xA400              ; Reserved (legacy 16-bit User IRQ vector; retired in native mode)
NMIV2           .equlab 0xA402              ; NMI vector (before it enters monitor)
IRQV2           .equlab 0xA404              ; IRQ vector (before it enters monitor)

; Monitor mode flags
REGF            .equlab 0xA40E              ; Register display flag for single-step mode
DISFLG          .equlab 0xA40F              ; Disassembly flag for single-step mode
BKFLG           .equlab 0xA410              ; Enable/disable soft breakpoints
PRIFLG          .equlab 0xA411              ; Enable/disable printer
INFLG           .equlab 0xA412              ; Input device flag
OUTFLG          .equlab 0xA413              ; Output device flag

; Cursor, history, baud rate, count, and address variables
HISTP           .equlab 0xA414              ; History pointer for single-step
CURPOS          .equlab 0xA415              ; Display pointer
COUNT           .equlab 0xA419              ; Line/record/count value
S1              .equlab 0xA41A              ; Start address / temporary address
ADDR            .equlab 0xA41C              ; General address pointer / end address
CKSUM           .equlab 0xA41E              ; Checksum workspace, two bytes

; Saved CPU register image during interrupt (NMI, IRQ)
SAVPS           .equlab 0xA420              ; Saved processor status
SAVA            .equlab 0xA421              ; Saved accumulator
SAVX            .equlab 0xA422              ; Saved X register
SAVY            .equlab 0xA423              ; Saved Y register
SAVS            .equlab 0xA424              ; Saved stack pointer
SAVPC           .equlab 0xA425              ; Saved program counter, low/high

; Saved CPU register image during monitor subroutines
SAVX_M          .equlab 0xA40A              ; Saved X register
SAVY_M          .equlab 0xA40B              ; Saved Y register

; Page-zero simulation workspace
STIY            .equlab 0xA427              ; STA absolute,Y helper / operand area
CPIY            .equlab 0xA42A              ; CMP/LDA absolute,Y helper / operand area
LDIY            .equlab CPIY                ; Alias used by load-indirect helper
RTSBLK          .equlab 0xA42D              ; RAM byte normally initialized to RTS opcode

; History, assembler and disassembler area
; HIST moved to dedicated MONRAM+0xD9..0xE2 (avoids OPCODE $A434 clobber during Z=ON)
HISTM           .equlab 0xA42E              ; Assembler mnemonic history, shares NAME/HIST
BYTESM          .equlab 0xA42F              ; Number of bytes in assembled instruction
TEMPX           .equlab 0xA431              ; Temporary X storage for assembler
TEMPA           .equlab 0xA433              ; Temporary A storage for assembler
OPCODE          .equlab 0xA434              ; Assembled opcode bytes, three-byte workspace
CODFLG          .equlab 0xA437              ; Code display flag / assembler option flag

; Display buffer
DIBUFF          .equlab 0xA438              ; Display buffer / scratch display text buffer (80 chars)

; Single-step variables
JUMP            .equlab 0xA47D              ; Indirect jump/table pointer for current row

; Shadow Copy in Monitor RAM
CPLD_SHADOW     .equlab MONRAM+0x82         ; Local copy of CONFIG_REG_2 state
CFG1_SHADOW     .equlab MONRAM+0x83         ; Local copy of CONFIG_REG_1 state

; RTC Time Variables
RTC_SEC_RAM     .equlab MONRAM+0x84
RTC_MIN_RAM     .equlab MONRAM+0x85
RTC_HOUR_RAM    .equlab MONRAM+0x86
RTC_DAY_RAM     .equlab MONRAM+0x87
RTC_DATE_RAM    .equlab MONRAM+0x88
RTC_MON_RAM     .equlab MONRAM+0x89
RTC_YR_RAM      .equlab MONRAM+0x8A
RTC_BUF         .equlab MONRAM+0x8B         ; 7 bytes contiguous
RTC_BUF_LEN     .equ 7

; Character input buffer with rubout
INBUF           .equlab MONRAM+0xB2         ; Input buffer, 16 Bytes

; TEMP
MASK_TMP:       .equlab MONRAM+0xC2         ; temporary

; Temporary storage to preserve Zero Page DST_PTR across LDAY / SADDR
DST_PTR_SAV     .equlab MONRAM+0xC3         ; 2 bytes (Low/High)

; 24-bit Addressing Extensions
SAVPBR          .equlab MONRAM+0xC5         ; Saved Program Bank Register (24-bit PC)
ADDR_BANK       .equlab MONRAM+0xC6         ; 24-bit Address Bank byte for ADDR
DEFAULT_BANK    .equlab MONRAM+0xC7         ; Default bank for 16-bit address entry (normally 0)
; Saved 65C816 User Context (initialized on RSET, captured on NMI/BRK, restored on G)
SAVE_EMU        .equlab MONRAM+0xC8         ; 1 byte: Saved E-Flag (0x01=Emulation E=1, 0x00=Native E=0)
SAVDBR          .equlab MONRAM+0xC9         ; 1 byte: Saved Data Bank Register (DB)
SAVSH           .equlab MONRAM+0xCA         ; 1 byte: Saved Stack Pointer High (SH; $01 when E=1)
SAVDPR          .equlab MONRAM+0xCB         ; 2 bytes: Saved Direct Page Register (DPR Low/High)
BKS_BANK        .equlab MONRAM+0xCD         ; 4 bytes: Bank bytes for 4 soft breakpoints (0-3)
HIST_BANK       .equlab MONRAM+0xD1         ; 5 bytes: Bank bytes for 5 trace history slots (0-4)
SAVAH           .equlab MONRAM+0xD6         ; 1 byte: Saved Accumulator High Byte (B)
SAVXH           .equlab MONRAM+0xD7         ; 1 byte: Saved X Register High Byte (XH)
SAVYH           .equlab MONRAM+0xD8         ; 1 byte: Saved Y Register High Byte (YH) (+0xD9 written as 16-bit high byte)
HIST            .equlab MONRAM+0xE0         ; 10 bytes (0xE0..0xE9): Single-step trace PC history (5 x 2B)
IRQV4_FAR       .equlab MONRAM+0xEA         ; 3 bytes (0xEA..0xEC) + pad (0xED): 24-bit Native User IRQ vector
DISP_EN         .equlab MONRAM+0xEE         ; 1 byte: 1=RP2040 I2C display active, 0=absent

; ============================================================================
; CH9350L USB KEYBOARD DRIVER BUFFER & STATE (Bank $00 SRAM: $00A500-$00A61B)
; Page-aligned 256-byte ring buffer + state, accessible in both E=0 and E=1
; modes with zero bank switching.
; ============================================================================
KBD_RAW_BUF     .equlab 0xA500              ; 256 bytes ($A500..$A5FF): raw CH9350 RX ring
KBD_RAW_HEAD    .equlab 0xA600              ; 1 byte: ring write index (ISR / SEI drain)
KBD_RAW_TAIL    .equlab 0xA601              ; 1 byte: ring read index (parser)
KBD_MODS        .equlab 0xA602              ; 1 byte: active HID modifier mask
KBD_FLAGS       .equlab 0xA603              ; 1 byte: bit0=CapsLock, bits3..1=frame state
KBD_PKT_LEN     .equlab 0xA604              ; 1 byte: expected payload length
KBD_PKT_IDX     .equlab 0xA605              ; 1 byte: current index in frame
KBD_DEV_KIND    .equlab 0xA606              ; 1 byte: State 0/1 device kind byte
KBD_Q_LEN       .equlab 0xA607              ; 1 byte: queued output ASCII/VT100 bytes (0..4)
KBD_PREV_KEYS   .equlab 0xA608              ; 6 bytes ($A608..$A60D): previous HID key slots
KBD_ASCII_Q     .equlab 0xA60E              ; 4 bytes ($A60E..$A611): pending multi-byte sequence
KBD_REPORT_BUF  .equlab 0xA612              ; 8 bytes ($A612..$A619): active 8-byte HID report
KBD_TEMP        .equlab 0xA61A              ; 1 byte: private return-byte scratch
KBD_P_TMP       .equlab 0xA61B              ; 1 byte: private saved-P merge scratch

;=============================================================================
; SECTION 7 - 6522 VIA REGISTERS ($00A800 - $00A80F)
;=============================================================================
DRB             .equlab 0xA800      ; VIA Port B data register
DRAH            .equlab 0xA801      ; VIA Port A data register, handshake version
DDRB            .equlab 0xA802      ; VIA Port B data direction register
DDRA            .equlab 0xA803      ; VIA Port A data direction register

T1L             .equlab 0xA804      ; Timer 1 counter low byte
T1CH            .equlab 0xA805      ; Timer 1 counter high byte
T1LL            .equlab 0xA806      ; Timer 1 latch low byte
T1LH            .equlab 0xA807      ; Timer 1 latch high byte

T2L             .equlab 0xA808      ; Timer 2 counter low byte / latch
T2H             .equlab 0xA809      ; Timer 2 counter high byte

SR              .equlab 0xA80A      ; Shift register
ACR             .equlab 0xA80B      ; Auxiliary control register
PCR             .equlab 0xA80C      ; Peripheral control register
IFR             .equlab 0xA80D      ; Interrupt flag register
IER             .equlab 0xA80E      ; Interrupt enable register
DRA             .equlab 0xA80F      ; VIA Port A data register, no handshake

; ===========================================================================
; SECTION 9 — Initialize XR16M752 DUART in Motorola Mode
; ===========================================================================
REG_THR_RHR     .equ 0x00           ; Transmit Holding / Receive Holding / DLL
REG_IER_DLM     .equ 0x01           ; Interrupt Enable / Divisor MSB
REG_FCR_ISR_EFR .equ 0x02           ; FIFO Ctrl (Wr) / Int Status (Rd) / Enh Feature (Rd/Wr if LCR=0xBF)
REG_LCR         .equ 0x03           ; Line Control
REG_MCR         .equ 0x04           ; Modem Control
REG_LSR         .equ 0x05           ; Line Status
REG_MSR_TCR     .equ 0x06           ; Modem Status (Rd) / Tx Ctrl (Wr if MCR[6]=1)
REG_SPR_TLR     .equ 0x07           ; Scratchpad (Rd/Wr) / Trigger Level (Wr if MCR[6]=1)

; --- LCR Values ---
LCR_8N1         .equ 0b00000011     ; 8 Data Bits, No Parity, 1 Stop Bit
LCR_DIV_EN      .equ 0b10000000     ; Bit 7: Access Divisor Latches
LCR_UNLOCK_EFR  .equ 0b10111111     ; Value 0xBF: Required to access Enhanced Feature Register (EFR)
LCR_DIV_8N1     .equ 0x83           ; Pre-calculated: LCR_DIV_EN | LCR_8N1 (0x80 | 0x03)

; --- MCR Values ---
MCR_RTSA_ASSERT .equ 0b00000010     ; Bit 1: Assert RTS# (Low Active) -> "Ready to Receive"
MCR_DEFAULT     .equ 0b00000000     ; All outputs inactive/high-Z default

; --- FCR Values ---
FCR_FIFO_EN_RST .equ 0b00000111     ; Bit 0: Enable FIFOs, Bit 1: Reset Rx, Bit 2: Reset Tx

; --- EFR Values (Enhanced Feature Register) ---
EFR_ENH_ENABLE  .equ 0x10           ; Bit 4
EFR_AUTO_RTS    .equ 0x40           ; Bit 6
EFR_AUTO_CTS    .equ 0x80           ; Bit 7
EFR_PORT_A_CFG  .equ 0xD0           ; 0x10 | 0x40 | 0x80 = 0xD0
EFR_PORT_B_CFG  .equ 0x10           ; Just Enable

; --- Baud Rate Calculation ---
BAUD_DLL_VAL    .equ 0x04
BAUD_DLM_VAL    .equ 0x00

; ============================================================================
; SECTION 10 — CONSTANTS FOR SC18IM704 (UART) & DS3231M (RTC)
; ============================================================================
RP2040_ADDR_7B  .equ 0x42           ; RP2040 I2C Slave 7-bit address
RP2040_ADDR_W   .equ 0x84           ; Write Address (0x42 << 1)
RP2040_ADDR_R   .equ 0x85           ; Read Address  ((0x42 << 1) | 1)

; SC18IM704 Internal Registers & Status
SC18_REG_BRG0   .equ 0x00
SC18_REG_BRG1   .equ 0x01
SC18_REG_I2CCLKL .equ 0x07
SC18_REG_I2CCLKH .equ 0x08
SC18_REG_I2CSTAT .equ 0x0A
SC18_STAT_OK    .equ 0xF0
DS3231_ADDR_W   .equ 0xD0           ; RTC Slave Address 0x68 -> Write 0xD0
DS3231_ADDR_R   .equ 0xD1           ; Read 0xD1

; DS3231M Registers
RTC_SEC         .equ 0x00
RTC_MIN         .equ 0x01
RTC_HOUR        .equ 0x02
RTC_DAY         .equ 0x03
RTC_DATE        .equ 0x04
RTC_MONTH       .equ 0x05
RTC_YEAR        .equ 0x06
