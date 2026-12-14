;=============================================================================
; AIM-65 SD-DOS, Rev A, November 2026
;=============================================================================

                     #include "AIM-65-Monitor-RevB-equates.h"
                     #include "SD-DOS-Variables.h"

                     .extern GETTTY_ENTRY, OUTALL_ENTRY
                     .extern OUTPUT_ENTRY, READ, LL_ENTRY, FROM_ENTRY
                     .extern ADDRS1_ENTRY, TO_ENTRY, READ_ENTRY

                     .public LOAD_ENTRY, DUMP_ENTRY
                     .public VIEW_DIR_ENTRY, INIT_DISK_ENTRY, SD_CMD_ENTRY, UART_XFER_ENTRY

                     .public SD_OPEN_OUT_ENTRY, SD_PUTC_ENTRY, SD_CLOSE_OUT_ENTRY
                     .public SD_OPEN_IN_ENTRY,  SD_GETC_ENTRY, SD_CLOSE_IN_ENTRY
                     .public SD_REOPEN_IN_ENTRY

                     .section sd_dos_rom, root

; Macros for entering and exiting Bank $1F for system variables
SYS_ENTER:      .macro
                PHP                     ; Stack: 1=caller P (saves caller M, X, I, D)
                SEP #0x30               ; Enforce deterministic 8-bit A, X, Y (M=1, X=1)
                PHB                     ; Stack: 1=caller DBR, 2=caller P
                PHA                     ; Stack: 1=A_lo, 2=caller DBR, 3=caller P
                LDA #.byte2 FAT_DIR_SEC_BUF     ; Bank $1F
                PHA                     ; Stack: 1=$1F, 2=A_lo, 3=caller DBR, 4=caller P
                PLB                     ; DBR = $1F; Stack: 1=A_lo, 2=caller DBR, 3=caller P
                PLA                     ; Restore caller A_lo; Stack: 1=caller DBR, 2=caller P
                .endm

SYS_EXIT:       .macro
                SEP #0x30               ; Ensure 8-bit A, X, Y so stack frame is deterministic
                PLB                     ; Restore caller's DBR; Stack: 1=caller P
                PHA                     ; Save return A_lo; Stack: 1=A_lo, 2=caller P
                LDA 2,S                 ; Load saved caller P
                AND #0xFE               ; Clear saved Carry bit
                BCC _se_cc$             ; Propagate current Carry into saved P
                ORA #0x01
_se_cc$:        STA 2,S                 ; Write updated P back to stack
                PLA                     ; Restore return A_lo; Stack: 1=caller P
                PLP                     ; Restore caller M/X/I/D + return Carry!
                RTL
                .endm


; ============================================================================
; FAT16 STREAM SECTOR I/O HELPERS (CS must be asserted by caller)
; ============================================================================

; Write 512 bytes from SD_OUT_BUF to (FAT_OUT_CUR_CLUS, FAT_OUT_SEC_IN_CLUS)
FAT_WRITE_OUT_CUR_SEC:
               REP #0x20
               LDA .word0 FAT_OUT_CUR_CLUS
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_CLUSTER_TO_LBA
               BCS FWOCS_ERR$

               REP #0x20
               LDA .word0 FAT_OUT_SEC_IN_CLUS
               AND ##0x00FF
               CLC
               ADC .word0 SD_LBA
               STA .word0 SD_LBA
               LDA .word0 (SD_LBA+2)
               ADC ##0
               STA .word0 (SD_LBA+2)
               SEP #0x20

               LDA .word0 SD_CUR_OUT_SLOT
               BNE FWOCS_BUF2$
               LDA #.byte0 SD_OUT_BUF
               STA dp:DST_PTR
               LDA #.byte1 SD_OUT_BUF
               STA dp:DST_PTR+1
               BRA FWOCS_WR$
FWOCS_BUF2$:   LDA #.byte0 SD_OUT2_BUF
               STA dp:DST_PTR
               LDA #.byte1 SD_OUT2_BUF
               STA dp:DST_PTR+1
FWOCS_WR$:
               JSR .kbank SD_WRITE_SECTOR_LBA
               RTS
FWOCS_ERR$:    SEC
               RTS

; Read 512 bytes into SD_IN_BUF from (FAT_IN_CUR_CLUS, FAT_IN_SEC_IN_CLUS)
FAT_READ_IN_CUR_SEC:
               REP #0x20
               LDA .word0 FAT_IN_CUR_CLUS
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_CLUSTER_TO_LBA
               BCS FRICS_ERR$

               REP #0x20
               LDA .word0 FAT_IN_SEC_IN_CLUS
               AND ##0x00FF
               CLC
               ADC .word0 SD_LBA
               STA .word0 SD_LBA
               LDA .word0 (SD_LBA+2)
               ADC ##0
               STA .word0 (SD_LBA+2)
               SEP #0x20

               LDA .word0 SD_CUR_IN_SLOT
               BNE FRICS_BUF2$
               LDA #.byte0 SD_IN_BUF
               STA dp:DST_PTR
               LDA #.byte1 SD_IN_BUF
               STA dp:DST_PTR+1
               BRA FRICS_RD$
FRICS_BUF2$:   LDA #.byte0 SD_IN2_BUF
               STA dp:DST_PTR
               LDA #.byte1 SD_IN2_BUF
               STA dp:DST_PTR+1
FRICS_RD$:
               JSR .kbank SD_READ_SECTOR_LBA
               RTS
FRICS_ERR$:    SEC
               RTS


; ============================================================================
; SD_OPEN_OUT_ENTRY - Open/create FAT16 output byte stream
; ============================================================================
SD_OPEN_OUT_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               PHX
               PHY
               JSR .kbank SD_SAVE_DP
               JSR .kbank CRLF
               LDY #M_SDFILE-M_SDFILE     ; " F="
               JSR .kbank KEP
               JSR .kbank GET_PATH        ; Reads path/filename into SD_CMD_BUF
               PHP
               JSR .kbank CRLF
               PLP
               BCC SOO_GP_OK$
               JMP .kbank SOO_ERR$
SOO_GP_OK$:

               JSR .kbank SD_ENSURE_MOUNTED
               BCC SOO_MNT_OK$
               JMP .kbank SOO_ERR$
SOO_MNT_OK$:
               JSR .kbank SD_RESOLVE_FILE_PATH
               BCC SOO_NORM_OK$
               JMP .kbank SOO_ERR$
SOO_NORM_OK$:

               ; Save target dir cluster & normalized 11-byte filename
               REP #0x20
               LDA .word0 SD_PATH_CLUS
               STA .word0 SD_OUT_DIR_CLUS
               SEP #0x20
               LDX #0
SOO_CPY$:      LDA .word0 FAT_NAME_BUF,X
               STA .word0 SD_OUT_NAME,X
               INX
               CPX #11
               BNE SOO_CPY$

SOO_CHECK_EX$: ; If file already exists in SD_OUT_DIR_CLUS, reclaim its cluster chain
               JSR .kbank FAT_FIND_IN_PATH
               BCS SOO_ALLOC$

               LDA .word0 FAT_ENT_ATTR
               AND #0x10
               BNE SOO_ERR$           ; Cannot overwrite a subdirectory

               REP #0x20
               LDA .word0 FAT_ENT_CLUS
               CMP ##2
               BCC SOO_ALLOC_16$
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_FREE_CHAIN
               BCS SOO_ERR$
               JSR .kbank FAT_FLUSH_WIN
               BCS SOO_ERR$
               BRA SOO_ALLOC$

SOO_ALLOC_16$: SEP #0x20
SOO_ALLOC$:    ; Allocate initial data cluster
               REP #0x20
               STZ .word0 FAT_PREV_CLUS
               SEP #0x20
               JSR .kbank FAT_ALLOC_CLUSTER
               BCS SOO_ERR$

               REP #0x20
               LDA .word0 FAT_CLUS_ARG
               STA .word0 FAT_OUT_START_CLUS
               STA .word0 FAT_OUT_CUR_CLUS
               STZ .word0 SD_OUT_LEN
               STZ .word0 (SD_OUT_LEN+2)
               STZ .word0 SD_CKSUM
               STZ .word0 SD_OUT_IDX
               SEP #0x20
               STZ .word0 FAT_OUT_SEC_IN_CLUS

               JSR .kbank SD_DESELECT
               JSR .kbank SD_RESTORE_DP
               PLY
               PLX
               CLC
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

SOO_ERR$:      JSR .kbank SD_DESELECT
               LDY #M_SDERR-M_SDFILE
               JSR .kbank KEP
               JSR .kbank CRLF
               JSR .kbank SD_RESTORE_DP
               PLY
               PLX
               SEC                    ; Carry Set signals Monitor to revert OUTFLG
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

; ============================================================================
; SD_PUTC_ENTRY - Buffer 1 byte in A into SD_OUT_BUF; flush at 512B
; ============================================================================
SD_PUTC_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               PHX
               PHY
               PHA                    ; Save byte to write
               JSR .kbank SD_SYNC_OUT_SLOT

               JSR .kbank SD_SAVE_DP

               ; Store byte at SD_OUT_BUF + SD_OUT_IDX using 16-bit index X
               REP #0x30              ; 16-bit A, X, Y
               LDX .word0 SD_OUT_IDX
               SEP #0x20              ; 8-bit A
               LDA .word0 SD_CUR_OUT_SLOT
               BNE SPU_WR2$
               LDA 1,S                ; Peek caller's byte (keep on stack for return)
               STA .word0 SD_OUT_BUF,X
               BRA SPU_WR_DN$
SPU_WR2$:      LDA 1,S
               STA .word0 SD_OUT2_BUF,X
SPU_WR_DN$:

               ; Update 16-bit additive checksum, total length, and buffer index
               REP #0x20              ; 16-bit A
               AND ##0x00FF
               CLC
               ADC .word0 SD_CKSUM
               STA .word0 SD_CKSUM
               INC .word0 SD_OUT_LEN
               BNE SPU_LEN_OK$
               INC .word0 (SD_OUT_LEN+2)
SPU_LEN_OK$:   INX
               STX .word0 SD_OUT_IDX
               CPX ##512
               BNE SPU_DONE_8$

               SEP #0x30              ; 8-bit A, X, Y for sector flush helper
               JSR .kbank SD_FLUSH_STR_SECTOR
               REP #0x20
               STZ .word0 SD_OUT_IDX

SPU_DONE_8$:   SEP #0x30              ; Restore 8-bit A, X, Y
               JSR .kbank SD_RESTORE_DP
               PLA                    ; Restore caller's character in A!
               PLY
               PLX
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

; ============================================================================
; SD_CLOSE_OUT_ENTRY - Zero-pad & flush final sector, write FAT16 dir entry
; ============================================================================
SD_CLOSE_OUT_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               PHX
               PHY
               JSR .kbank SD_SAVE_DP
               JSR .kbank SD_SYNC_OUT_SLOT

               JSR .kbank SD_SELECT
               BCC SCO_SEL_OK$
               JSR .kbank SD_RESTORE_DP
               PLY
               PLX
               SEC
               SYS_EXIT
SCO_SEL_OK$:   REP #0x30              ; 16-bit A, X, Y
               LDX .word0 SD_OUT_IDX
               BEQ SCO_DIR_16$
               SEP #0x20              ; 8-bit A for byte-granular STZ
               LDA .word0 SD_CUR_OUT_SLOT
               BNE SCO_PAD2$
SCO_PAD$:      STZ .word0 SD_OUT_BUF,X
               INX
               CPX ##512
               BNE SCO_PAD$
               BRA SCO_PAD_DN$
SCO_PAD2$:     STZ .word0 SD_OUT2_BUF,X
               INX
               CPX ##512
               BNE SCO_PAD2$
SCO_PAD_DN$:
               SEP #0x10              ; 8-bit X, Y
               JSR .kbank FAT_WRITE_OUT_CUR_SEC
               REP #0x20              ; 16-bit A for metadata copy below

SCO_DIR_16$:   ; Populate FAT16 directory entry metadata
               LDA .word0 FAT_OUT_START_CLUS
               STA .word0 FAT_ENT_CLUS
               LDA .word0 SD_OUT_LEN
               STA .word0 FAT_ENT_SIZE
               LDA .word0 (SD_OUT_LEN+2)
               STA .word0 (FAT_ENT_SIZE+2)
               SEP #0x30              ; Restore 8-bit A, X, Y

               LDA #0x20
               STA .word0 FAT_ENT_ATTR

               ; Restore 11-byte normalized filename into FAT_NAME_BUF
               LDX #0
SCO_CPY$:      LDA .word0 SD_OUT_NAME,X
               STA .word0 FAT_NAME_BUF,X
               INX
               CPX #11
               BNE SCO_CPY$

               REP #0x20
               LDA .word0 SD_OUT_DIR_CLUS
               JSR .kbank FAT_CREATE_IN_A
               PHP                    ; Preserve FAT_CREATE_IN_A Carry across cleanup
               JSR .kbank SD_DESELECT
               JSR .kbank SD_RESTORE_DP
               PLP                    ; Restore FAT_CREATE_IN_A Carry (0=OK, 1=err)
               PLY
               PLX
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

; Helper: Flush full 512-byte SD_OUT_BUF and advance FAT16 cluster chain
SD_FLUSH_STR_SECTOR:
               JSR .kbank SD_SELECT
               BCS SFSS_NOCARD$
               JSR .kbank FAT_WRITE_OUT_CUR_SEC
               BCS SFSS_DONE$

               INC .word0 FAT_OUT_SEC_IN_CLUS
               LDA .word0 FAT_OUT_SEC_IN_CLUS
               CMP .word0 FAT_SEC_PER_CLUS
               BNE SFSS_DONE$

               ; Cluster boundary reached -> allocate & link next cluster
               STZ .word0 FAT_OUT_SEC_IN_CLUS
               REP #0x20
               LDA .word0 FAT_OUT_CUR_CLUS
               STA .word0 FAT_PREV_CLUS
               SEP #0x20
               JSR .kbank FAT_ALLOC_CLUSTER
               BCS SFSS_DONE$
               REP #0x20
               LDA .word0 FAT_CLUS_ARG
               STA .word0 FAT_OUT_CUR_CLUS
               SEP #0x20

SFSS_DONE$:    JSR .kbank SD_DESELECT
SFSS_NOCARD$:  RTS

; ============================================================================
; SD_OPEN_IN_ENTRY / SD_REOPEN_IN_ENTRY - Open FAT16 input byte stream
; ============================================================================
SD_OPEN_IN_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               JSR .kbank SD_SAVE_DP
               JSR .kbank CRLF
               LDY #M_LOAD_PROMPT-M_SDFILE ; " LOAD FILE: "
               JSR .kbank KEP
               JSR .kbank GET_PATH
               PHP
               JSR .kbank CRLF
               PLP
               BCC SOI_GP_OK$
               JMP .kbank SOI_ERR
SOI_GP_OK$:
               JSR .kbank SD_ENSURE_MOUNTED
               BCC SOI_MNT_OK$
               JMP .kbank SOI_ERR
SOI_MNT_OK$:
               JSR .kbank SD_RESOLVE_FILE_PATH
               BCC SOI_SAVE_P$
               JMP .kbank SOI_ERR
SOI_SAVE_P$:
               ; Preserve target dir cluster & normalized 8.3 name for SD_REOPEN_IN_ENTRY
               REP #0x20
               LDA .word0 SD_PATH_CLUS
               STA .word0 SD_IN_DIR_CLUS
               SEP #0x20
               LDX #0
SOI_SAVE_N$:   LDA .word0 FAT_NAME_BUF,X
               STA .word0 SD_IN_NAME,X
               INX
               CPX #11
               BNE SOI_SAVE_N$
               BRA SOI_SEARCH

SD_REOPEN_IN_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               JSR .kbank SD_SAVE_DP
               JSR .kbank CRLF

               ; Restore normalized 8.3 name into FAT_NAME_BUF
               LDX #0
SOI_REST_N$:   LDA .word0 SD_IN_NAME,X
               STA .word0 FAT_NAME_BUF,X
               INX
               CPX #11
               BNE SOI_REST_N$

               JSR .kbank SD_ENSURE_MOUNTED
               BCC SOI_SEARCH
               JMP .kbank SOI_ERR

SOI_SEARCH:   REP #0x20
               LDA .word0 SD_IN_DIR_CLUS
               JSR .kbank FAT_FIND_IN_A
               BCS SOI_ERR

               ; Reject directory entries ($10)
               LDA .word0 FAT_ENT_ATTR
               AND #0x10
               BNE SOI_ERR

               REP #0x20
               LDA .word0 FAT_ENT_CLUS
               STA .word0 FAT_IN_START_CLUS
               STA .word0 FAT_IN_CUR_CLUS
               LDA .word0 FAT_ENT_SIZE
               STA .word0 FAT_IN_REM
               STA .word0 SD_IN_LEN
               LDA .word0 (FAT_ENT_SIZE+2)
               STA .word0 (FAT_IN_REM+2)
               SEP #0x20

               STZ .word0 FAT_IN_SEC_IN_CLUS
               LDA #0x00
               STA .word0 SD_IN_IDX
               LDA #0x02              ; Force sector load on first SD_GETC call
               STA .word0 (SD_IN_IDX+1)

               JSR .kbank SD_DESELECT
               JSR .kbank SD_RESTORE_DP
               CLC
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

SOI_ERR:      JSR .kbank SD_DESELECT
               LDY #M_NOTFOUND-M_SDFILE
               JSR .kbank KEP
               JSR .kbank CRLF
               JSR .kbank SD_RESTORE_DP
               SEC                    ; Carry Set signals Monitor to revert INFLG
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

; ============================================================================
; SD_GETC_ENTRY - Return next file byte in A, or $1A (EOF) when FAT_IN_REM == 0
; ============================================================================
SD_GETC_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               PHX
               PHY
               JSR .kbank SD_SAVE_DP

               REP #0x30              ; 16-bit A, X, Y
               LDA .word0 FAT_IN_REM
               ORA .word0 (FAT_IN_REM+2)
               BNE SGC_NOT_EOF$
               JMP .kbank SGC_EOF_8$
SGC_NOT_EOF$:

               LDX .word0 SD_IN_IDX
               CPX ##512
               BNE SGC_READ$

               ; Refill 512-byte sector buffer across FAT16 cluster chain
               SEP #0x30
               JSR .kbank SD_SELECT
               BCC SGC_SEL_OK$
               JMP .kbank SGC_EOF_8$
SGC_SEL_OK$:

               LDA .word0 FAT_IN_SEC_IN_CLUS
               CMP .word0 FAT_SEC_PER_CLUS
               BNE SGC_DO_RD$

               STZ .word0 FAT_IN_SEC_IN_CLUS
               REP #0x20
               LDA .word0 FAT_IN_CUR_CLUS
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_GET_ENTRY
               BCS SGC_IO_EOF$

               REP #0x20
               LDA .word0 FAT_CLUS_VAL
               CMP ##2
               BCC SGC_IO_EOF_16$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ SGC_SET_CL_16$
               BCS SGC_IO_EOF_16$
SGC_SET_CL_16$:STA .word0 FAT_IN_CUR_CLUS
               SEP #0x20

SGC_DO_RD$:    JSR .kbank FAT_READ_IN_CUR_SEC
               BCS SGC_IO_EOF$
               INC .word0 FAT_IN_SEC_IN_CLUS
               JSR .kbank SD_DESELECT

               REP #0x30              ; Back to 16-bit A, X, Y
               LDX ##0
               STX .word0 SD_IN_IDX

SGC_READ$:     SEP #0x20              ; 8-bit A to read buffered byte via DBR ($1F)
               LDA .word0 SD_CUR_IN_SLOT
               BNE SGC_RD2$
               LDA .word0 SD_IN_BUF,X
               BRA SGC_GOTB$
SGC_RD2$:      LDA .word0 SD_IN2_BUF,X
SGC_GOTB$:
               PHA
               REP #0x20              ; 16-bit A for index & 32-bit remaining-length update
               INX
               STX .word0 SD_IN_IDX
               LDA .word0 FAT_IN_REM
               BNE SGC_DEC_LO$
               DEC .word0 (FAT_IN_REM+2)
SGC_DEC_LO$:   DEC .word0 FAT_IN_REM
               LDA .word0 SD_IN_LEN
               BEQ SGC_NO_SLEN$
               DEC .word0 SD_IN_LEN
SGC_NO_SLEN$:  SEP #0x30              ; Restore 8-bit A, X, Y

               JSR .kbank SD_RESTORE_DP
               PLA
               PLY
               PLX
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

SGC_IO_EOF_16$:SEP #0x20
SGC_IO_EOF$:   JSR .kbank SD_DESELECT
SGC_EOF_8$:    SEP #0x30              ; Restore 8-bit A, X, Y
               JSR .kbank SD_RESTORE_DP
               PLY
               PLX
               LDA #0x1A              ; ASCII SUB / EOF -> triggers BASIC DU13
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

SD_CLOSE_IN_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               SYS_EXIT               ; Macro, Restore caller DBR, RTL


; ============================================================================
; SUBROUTINE: GET_PATH
; ============================================================================
; INPUT/OUTPUT: Reads up to 11-char filename into NAME; CLC=OK, SEC=ESC abort
; ----------------------------------------------------------------------------
; GET_PATH: Read up to 79-char path/filename into SD_CMD_BUF with BS/DEL & ESC
; OUTPUT: Carry Clear = NUL-terminated path in SD_CMD_BUF
;         Carry Set   = Aborted with ESC
; ----------------------------------------------------------------------------
GET_PATH:          LDX #0
GP_LOOP$:          JSL GETTTY_ENTRY
                   AND #0x7F
                   CMP #0x1B               ; ESC -> abort
                   BEQ GP_ESC$
                   CMP #CR                 ; End of path
                   BEQ GP_DONE$
                   CMP #0x0A               ; Ignore LF
                   BEQ GP_LOOP$
                   CMP #0x08               ; Backspace
                   BEQ GP_RUB$
                   CMP #0x7F               ; Delete
                   BEQ GP_RUB$
                   CMP #0x20               ; Ignore other control chars
                   BCC GP_LOOP$
                   CPX #79
                   BCS GP_LOOP$
                   STA .word0 SD_CMD_BUF,X
                   JSL OUTPUT_ENTRY
                   INX
                   BRA GP_LOOP$
GP_RUB$:           CPX #0
                   BEQ GP_LOOP$
                   DEX
                   LDA #0x08
                   JSL OUTPUT_ENTRY
                   LDA #' '
                   JSL OUTPUT_ENTRY
                   LDA #0x08
                   JSL OUTPUT_ENTRY
                   BRA GP_LOOP$
GP_DONE$:          STZ .word0 SD_CMD_BUF,X
                   CLC
                   RTS
GP_ESC$:           SEC
                   RTS

; ----------------------------------------------------------------------------
; SD_RESOLVE_FILE_PATH: Resolve NUL-terminated file path in SD_CMD_BUF
; OUTPUT: Carry Clear = SD_PATH_CLUS (parent dir), FAT_NAME_BUF (8.3 leaf)
;         Carry Set   = Invalid/missing path, root "/", trailing '/', or "."/".."
; ----------------------------------------------------------------------------
SD_RESOLVE_FILE_PATH:
                   LDX #0
                   JSR .kbank SDC_SKIP_WS
                   BEQ SRFP_ERR$
                   JSR .kbank SD_RESOLVE_PATH
                   BCS SRFP_ERR$
                   LDA .word0 SD_PATH_FLAGS
                   AND #0x0F
                   BNE SRFP_ERR$
                   CLC
                   RTS
SRFP_ERR$:         SEC
                   RTS

; ----------------------------------------------------------------------------
; FAT_FIND_IN_PATH: Run FAT_FIND_ENTRY in SD_PATH_CLUS, preserving FAT_CUR_DIR_CLUS & Carry
; ----------------------------------------------------------------------------
FAT_FIND_IN_PATH:  REP #0x20
                   LDA .word0 SD_PATH_CLUS
FAT_FIND_IN_A:     PHA
                   LDA .word0 FAT_CUR_DIR_CLUS
                   STA .word0 SD_PATH_SAV_C
                   PLA
                   STA .word0 FAT_CUR_DIR_CLUS
                   SEP #0x20
                   JSR .kbank FAT_FIND_ENTRY
                   BRA FAT_RESTORE_CWD

; ----------------------------------------------------------------------------
; FAT_CREATE_IN_PATH / FAT_CREATE_IN_A: Run FAT_CREATE_ENTRY in target cluster
; ----------------------------------------------------------------------------
FAT_CREATE_IN_PATH:
                   REP #0x20
                   LDA .word0 SD_PATH_CLUS
FAT_CREATE_IN_A:   PHA
                   LDA .word0 FAT_CUR_DIR_CLUS
                   STA .word0 SD_PATH_SAV_C
                   PLA
                   STA .word0 FAT_CUR_DIR_CLUS
                   SEP #0x20
                   JSR .kbank FAT_CREATE_ENTRY
FAT_RESTORE_CWD:  PHP
                   REP #0x20
                   LDA .word0 SD_PATH_SAV_C
                   STA .word0 FAT_CUR_DIR_CLUS
                   SEP #0x20
                   PLP
                   RTS

GET_NAME:          LDX #0
GN_LOOP$           JSL GETTTY_ENTRY
                   AND #0x7F               ; Strip high bit
                   CMP #0x1B               ; ESC -> abort filename prompt
                   BEQ GN_ESC$
                   CMP #CR                 ; End of filename?
                   BEQ GN_PAD$
                   CMP #0x0A               ; Ignore trailing LF after CR
                   BEQ GN_LOOP$
                   CMP #0x08               ; Backspace (BS)?
                   BEQ GN_RUB$
                   CMP #0x7F               ; Delete (DEL)?
                   BEQ GN_RUB$
                   CPX #11                 ; Already at max 11 characters?
                   BCS GN_LOOP$            ; Ignore extra chars until CR, ESC, or BS
                   STA .word0 NAME,X
                   JSL OUTPUT_ENTRY        ; Always echo to console UART (safe when OUTFLG='T')
                   INX
                   BRA GN_LOOP$

GN_RUB$:           CPX #0                  ; At start of filename?
                   BEQ GN_LOOP$            ; Yes -> nothing to erase
                   DEX                     ; Step back in NAME buffer
                   LDA #0x08               ; Move cursor left (BS)
                   JSL OUTPUT_ENTRY
                   LDA #' '                ; Overwrite erased character with space
                   JSL OUTPUT_ENTRY
                   LDA #0x08               ; Reposition cursor left (BS)
                   JSL OUTPUT_ENTRY
                   BRA GN_LOOP$

GN_PAD$            CPX #11                 ; Already 11 characters?
                   BCS GN_OK$
                   LDA #' '
GN_PAD2$           STA .word0 NAME,X
                   INX
                   CPX #11
                   BNE GN_PAD2$
GN_OK$             CLC
                   RTS
GN_ESC$            SEC
                   RTS


; ============================================================================
; COMMAND: I - INITIALIZE SD CARD FILESYSTEM
; ----------------------------------------------------------------------------
; DESCRIPTION: Wipes the directory index (sectors 0-2) to create a clean slate.
;              Does NOT delete actual file data in the data zone, but makes
;              those sectors invisible/reusable by marking them unallocated.
; WARNING:     DESTROYS ALL EXISTING FILES IN THE EMULATION ZONE.
; INPUT:       None
; OUTPUT:      Sectors 0-2 filled with $00.
; ============================================================================
INIT_DISK_ENTRY:
               SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
               JSR .kbank SD_SAVE_DP
               JSR .kbank CRLF
               LDY #M_ERASE_WARN-M_SDFILE
               JSR .kbank KEP

               ; Get Confirmation
               JSL READ_ENTRY
               PHA                     ; Preserve entered key
               JSL     OUTPUT_ENTRY    ; Echo character to terminal
               PLA
               CMP #'Y'
               BNE INIT_ABORT$

               ; --- Verify Card Presence & Format FAT16 Volume ---
               JSR .kbank SD_CHECK_MEDIA
               BCC INIT_HAS_CARD$
               LDY #M_NOCARD-M_SDFILE
               JSR .kbank KEP
               JSL LL_ENTRY
               JSR .kbank SD_RESTORE_DP
               SYS_EXIT
INIT_HAS_CARD$:
               JSR .kbank SD_INIT_CARD
               BCS INIT_ERR_IO_NOSEL$
               JSR .kbank SD_SELECT           ; Assert CS
               JSR .kbank FAT_FORMAT_VOLUME
               BCS INIT_ERR_IO$

               ; --- Done ---
               JSR .kbank SD_DESELECT
               LDY #M_INITIALIZED-M_SDFILE
               JSR .kbank KEP
               JSL LL_ENTRY
               JSR .kbank SD_RESTORE_DP
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

INIT_ABORT$    JSR .kbank CRLF
               JSL LL_ENTRY
               JSR .kbank SD_RESTORE_DP
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

INIT_ERR_IO$   JSR .kbank SD_DESELECT
INIT_ERR_IO_NOSEL$:
               LDY #M_SDERR-M_SDFILE
               JSR .kbank KEP
               JSL LL_ENTRY
               JSR .kbank SD_RESTORE_DP
               SYS_EXIT               ; Macro, Restore caller DBR, RTL

; ============================================================================
; COMMAND: 7 - VIEW SD CARD DIRECTORY
; ============================================================================
VD_DONE1        JMP .kbank VD_DONE
VIEW_DIR_ENTRY: SYS_ENTER              ; Macro, Save caller DBR, switch DBR -> $1F
                JSR .kbank SD_SAVE_DP
                JSR .kbank CRLF
                LDY #M_V_HEADER-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF

                STZ .word0 FILES_FOUND

                ; Ensure card present & mounted
                JSR .kbank SD_ENSURE_MOUNTED
                BCC VD_LIST$
                CMP #1
                BNE VD_ERR
                LDY #M_NOCARD-M_SDFILE
                JSR .kbank KEP
                BRA VD_EXIT

VD_LIST$:       JSR .kbank FAT_VIEW_DIR
                BCS VD_ERR

VD_DONE:        LDA .word0 FILES_FOUND
                BNE VD_SHOW_DONE
                LDY #M_V_NOFILES-M_SDFILE
                JSR .kbank KEP
                BRA VD_EXIT

VD_SHOW_DONE:   LDY #M_V_DONE-M_SDFILE
                JSR .kbank KEP

VD_EXIT:        JSR .kbank CRLF
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                SYS_EXIT               ; Macro, Restore caller DBR, RTL

VD_ERR:         LDY #M_SDERR-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                SYS_EXIT               ; Macro, Restore caller DBR, RTL

; ============================================================================
; SUBROUTINE: SD_WAIT_RX_DATA
; ----------------------------------------------------------------------------
; DESCRIPTION: Polls SD_STATUS until RX FIFO is NOT EMPTY (Bit 5 = 0).
; INPUT:       None
; OUTPUT:      None (Returns when data available)
; CLOBBERS:    A
; NOTE:        Essential for reliable reads.
; ============================================================================
SD_WAIT_RX_D:
               LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BEQ SD_WRD_OK$   ; If Bit 5 is 0, we have data
               JMP .kbank SD_WAIT_RX_D ; Else wait
SD_WRD_OK$     RTS

; ============================================================================
; SUBROUTINE: SD_SEND_BYTE
; ----------------------------------------------------------------------------
; DESCRIPTION: Sends one byte via SPI. Blocks if TX FIFO is full.
; INPUT:       A = Byte to send
; OUTPUT:      None
; CLOBBERS:    A, Flags
; NOTE:        Assumes Engine is Enabled and CS is Asserted.
; ============================================================================
SD_SEND_BYTE:
               PHA              ; Save data
                                ; Ensure room in FIFO
SD_WAIT_TX_SP$
               LDA long:SD_STAT_CTL
               AND #ST_TX_FULL
               BEQ SD_WTS_OK$     ; If Bit 6 is 0, we have space
               BRA SD_WAIT_TX_SP$ ; Else wait
SD_WTS_OK$
               PLA              ; Restore data
               STA long:SD_DATA      ; Push to TX FIFO
               RTS

; ============================================================================
; SUBROUTINE: SD_RECV_BYTE
; ----------------------------------------------------------------------------
; DESCRIPTION: Receives one byte. Generates clocks by sending $FF dummy.
; INPUT:       None
; OUTPUT:      A = Received Byte
; CLOBBERS:    A, Flags
; NOTE:        Must be called after SD_SEND_BYTE if you want simultaneous
;              send/receive. For pure read, this sends $FF and reads result.
; ============================================================================
SD_RECV_BYTE:
               ; Step 1: Push Dummy $FF to generate SCLK pulses
               LDA #0xFF
               JSR .kbank SD_SEND_BYTE

               ; Step 2: Wait for RX FIFO to fill with the shifted-in bit
               JSR .kbank SD_WAIT_RX_D

               ; Step 3: Pop the received byte
               LDA long:SD_DATA      ; Read RX FIFO
               RTS

; ============================================================================
; SUBROUTINE: SD_CHK_ERR - used by the Test Framework
; ----------------------------------------------------------------------------
; DESCRIPTION: Checks Error Flag. Clears it if set. Returns Carry Set if Err.
; INPUT:       None
; OUTPUT:      C Flag = 1 if Error Occurred, 0 if OK
; CLOBBERS:    A
; NOTE:        Preserves Enable/CS state when writing control reg.
; ============================================================================
SD_CHK_ERR:
               LDA long:SD_STAT_CTL
               AND #ST_ERR
               BEQ SD_CE_CLEAN$  ; No error

               ; Error found. Clear it.
               ; We must write back current Enable/CS state + CLR_ERR bit.
               ; Safe bet: Assume we want Engine ON and CS ASSERTED during err chk
               ; Better: Read status bits 2&1, mask them, OR with CTL_CLR_ERR.

               LDA long:SD_STAT_CTL
               AND #0b00000110   ; Keep Bit 2 (CS) and Bit 1 (EN)
               LSR A             ; Align Status[2:1] -> Control[1:0]
               ORA #CTL_CLR_ERR  ; Add Clear Error bit (Bit 3)
               STA long:SD_STAT_CTL   ; Write to Control Register

               SEC               ; Return Error
               RTS
SD_CE_CLEAN$   CLC               ; Return OK
               RTS

; ============================================================================
; SUBROUTINE: SD_INIT_CARD
; ----------------------------------------------------------------------------
; DESCRIPTION: Full SD/SDHC Card Initialization Sequence (SPI Mode).
;              1. Safe Slow Clock (~200kHz)
;              2. 80 dummy clock cycles with CS High (Power-on Reset)
;              3. CMD0 (Reset to SPI Idle) -> expects R1 = $01
;              4. CMD8 (Check Voltage/Pattern) -> expects echo $AA
;              5. Loop CMD55 + ACMD41 until R1 = $00 (Card Ready)
;              6. Switch to Fast Clock (~400kHz or higher)
; OUTPUT:      Carry Clear = Card Ready
;              Carry Set   = Initialization Failed
; ============================================================================
SD_INIT_CARD:
               ; --- 1. Set Safe Clock & Reset CPLD Controller ---
               LDA #SD_SAFE_INIT        ; Divider 9 (~200kHz @ 4MHz SysClk)
               STA long:SD_CLK_DIV

               LDA #SD_FLUSH_EN         ; Flush FIFOs & Enable SPI Engine
               STA long:SD_STAT_CTL

               JSR .kbank SD_DESELECT   ; CS HIGH for >=74 power-on clocks

               ; --- 2. Send 80 Dummy Clocks (10 bytes of $FF with CS high) ---
               LDX #10
SD_INIT_SYNC$  LDA #0xFF
               JSR .kbank SD_TRANSFER_BYTE
               DEX
               BNE SD_INIT_SYNC$

               ; --- 3. Issue CMD0 (GO_IDLE_STATE) with CS Asserted ---
               JSR .kbank SD_SELECT
               LDA #0x40
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0
               JSR .kbank SD_TRANSFER_BYTE    ; Arg 31..24
               LDA #0
               JSR .kbank SD_TRANSFER_BYTE    ; Arg 23..16
               LDA #0
               JSR .kbank SD_TRANSFER_BYTE    ; Arg 15..8
               LDA #0
               JSR .kbank SD_TRANSFER_BYTE    ; Arg 7..0
               LDA #0x95
               JSR .kbank SD_TRANSFER_BYTE

               ; Wait for R1 = $01 (In Idle State)
               LDX #0
SD_I_CMD0_WAIT$
               JSR .kbank SD_RECV_BYTE
               CMP #0x01
               BEQ SD_I_CMD8$           ; Success -> Proceed to CMD8
               DEX
               BNE SD_I_CMD0_WAIT$
               JMP .kbank SD_INIT_FAIL$         ; CMD0 timed out

               ; --- 4. Issue CMD8 (SEND_IF_COND) ---
               ; Checks 2.7-3.6V support and confirms SD v2.0+ (SDHC/SDXC)
SD_I_CMD8$     LDA #0x48                 ; CMD8 | $40
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE     ; Arg[31:24]
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE     ; Arg[23:16]
               LDA #0x01                 ; 2.7-3.6V accepted pattern
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0xAA                 ; Check pattern
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x87                 ; Valid CRC7 for CMD8 ($000001AA)
               JSR .kbank SD_TRANSFER_BYTE

               ; Wait for R1 response
               LDX #0
SD_I_CMD8_WAIT$
               JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SD_I_CMD8_R1$
               DEX
               BNE SD_I_CMD8_WAIT$
               BRA SD_INIT_FAIL$

SD_I_CMD8_R1$  CMP #0x01                 ; Must be Idle ($01)
               BNE SD_INIT_FAIL$

               ; Discard 3 bytes of return pattern (total 5-byte R7 frame)
               JSR .kbank SD_RECV_BYTE
               JSR .kbank SD_RECV_BYTE
               JSR .kbank SD_RECV_BYTE
               ; 4th byte is the echo pattern, must be $AA
               JSR .kbank SD_RECV_BYTE
               CMP #0xAA
               BNE SD_INIT_FAIL$

               ; --- 5. Poll ACMD41 (CMD55 + CMD41) Until Card Exits Idle ---
               ; Outer retry loop (approx 2000 iterations for physical flash wake-up)
               LDA #0x08
               STA dp:DST_PTR+1            ; High byte of retry counter (~2048 loops)
SD_ACMD_OUTER$
               LDX #0x00                 ; Low byte
SD_ACMD_LOOP$
               ; A. Send CMD55 (APP_CMD)
               LDA #0x77                 ; CMD55 | $40 (55 + 64 = 119 = $77)
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x65                 ; CRC for CMD55 ($00000000)
               JSR .kbank SD_TRANSFER_BYTE

               ; Discard idle padding & get CMD55 R1
               LDY #0
SD_I_C55_WAIT$ JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SD_I_C55_OK$
               DEY
               BNE SD_I_C55_WAIT$
               JMP .kbank SD_INIT_FAIL$
SD_I_C55_OK$:

               ; B. Send ACMD41 (SD_SEND_OP_COND with HCS bit set = $40000000)
               LDA #0x69                 ; ACMD41 | $40 (41 + 64 = 105 = $69)
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x40                 ; HCS bit 30 = 1 (Support SDHC/SDXC)
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x77                 ; CRC for ACMD41 ($40000000)
               JSR .kbank SD_TRANSFER_BYTE

               ; Wait for ACMD41 R1
               LDY #0
SD_I_A41_WAIT$ JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SD_I_A41_OK$
               DEY
               BNE SD_I_A41_WAIT$
               JMP .kbank SD_INIT_FAIL$
SD_I_A41_OK$:  CMP #0x00                 ; Is card ready (R1 == 0)?
               BEQ SD_I_CMD58$           ; Yes! Read OCR to verify CCS

               DEX
               BNE SD_ACMD_LOOP$
               DEC dp:DST_PTR+1
               BNE SD_ACMD_OUTER$

SD_INIT_FAIL$  JSR .kbank SD_DESELECT
               SEC                      ; Carry Set = Error
               RTS

               ; --- 5b. Issue CMD58 (READ_OCR) to verify CCS=1 (SDHC/SDXC) ---
SD_I_CMD58$    LDA #0x7A                 ; CMD58 | $40 (58 + 64 = 122 = $7A)
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0xFD                 ; Valid CRC7 for CMD58 ($00000000)
               JSR .kbank SD_TRANSFER_BYTE

               LDY #0
SD_I_C58_WAIT$ JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SD_I_C58_R1$
               DEY
               BNE SD_I_C58_WAIT$
               BRA SD_INIT_FAIL$

SD_I_C58_R1$   CMP #0x00
               BNE SD_INIT_FAIL$

               JSR .kbank SD_RECV_BYTE   ; OCR[31:24] (bit 6 = CCS)
               PHA
               JSR .kbank SD_RECV_BYTE   ; OCR[23:16]
               JSR .kbank SD_RECV_BYTE   ; OCR[15:8]
               JSR .kbank SD_RECV_BYTE   ; OCR[7:0]
               PLA
               AND #0x40                 ; Bit 6 of OCR[31:24] = CCS
               BEQ SD_I_SDSC$
               STZ .word0 SD_CCS_FLAG    ; $00 = SDHC/SDXC (block addressing)
               BRA SD_INIT_OK$           ; SDHC/SDXC fixed at 512-byte blocks
SD_I_SDSC$:    LDA #0x01
               STA .word0 SD_CCS_FLAG    ; $01 = SDSC (byte addressing)

               ; --- 5c. SDSC (CCS=0): Issue CMD16 (SET_BLOCKLEN = 512) ---
               LDA #0x50                 ; CMD16 | $40 (16 + 64 = 80 = $50)
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x02                 ; 512 = $00000200
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x15                 ; Valid CRC7 for CMD16 ($00000200)
               JSR .kbank SD_TRANSFER_BYTE

               LDY #0
SD_I_C16_WAIT$ JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SD_I_C16_R1$
               DEY
               BNE SD_I_C16_WAIT$
               JMP .kbank SD_INIT_FAIL$
SD_I_C16_R1$   CMP #0x00
               BEQ SD_INIT_OK$
               JMP .kbank SD_INIT_FAIL$

               ; --- 6. Initialization Success: Switch to Fast Clock ---
SD_INIT_OK$    LDA #SD_FAST_RUN         ; Switch to running divider (2.0MHz @ 4MHz SysClk)
               STA long:SD_CLK_DIV
               JSR .kbank SD_DESELECT
               CLC                      ; Carry Clear = Success
               RTS

; ============================================================================
; SUBROUTINE: SD_CHECK_MEDIA
; ----------------------------------------------------------------------------
; DESCRIPTION: Polls VIA Port A DRA ($A80F) Bit 6 (Schmitt-inverted CD).
;              PA6 = 1 -> Card Present; PA6 = 0 -> No Card.
;              On removal/absence: invalidates FAT_MOUNTED, FAT_FREE_VALID,
;              FAT_WIN_DIRTY, FAT_WIN_SEC, resets FAT_CUR_DIR_CLUS=0, and
;              sets SD_MEDIA_CHANGED=1.
;              On 0->1 insertion edge: runs short power-rail settling delay,
;              sets SD_CARD_PRESENT=1 and SD_MEDIA_CHANGED=1.
; OUTPUT:      Carry Clear = Card present, Carry Set = No card
; CLOBBERS:    A
; ============================================================================
SD_CHECK_MEDIA:
               ; Read IRQ-maintained SD_CARD_PRESENT flag (no VIA polling)
               LDA .word0 SD_CARD_PRESENT
               BEQ SDCM_ABSENT$
               CLC
               RTS
SDCM_ABSENT$:  SEC
               RTS

; ============================================================================
; SUBROUTINE: SD_ENSURE_MOUNTED
; ----------------------------------------------------------------------------
; DESCRIPTION: Checks PA6 card presence, auto-initializes & mounts on card
;              insertion/change, and leaves CS asserted on success.
; OUTPUT:      Carry Clear = Ready & Mounted (CS asserted)
;              Carry Set   = Failed (A = 1 if No Card, A = 0 if I/O/Mount error)
; ============================================================================
SD_ENSURE_MOUNTED:
               JSR .kbank SD_CHECK_MEDIA
               BCS SDEM_NOCARD$

               LDA .word0 SD_MEDIA_CHANGED
               BNE SDEM_REINIT$
               LDA .word0 FAT_MOUNTED
               BEQ SDEM_MOUNT_ONLY$

               ; Fast path: card already initialized & mounted
               JSR .kbank SD_SELECT
               BCS SDEM_NOCARD$
               CLC
               RTS

SDEM_REINIT$:  ; Card freshly inserted or swapped -> run SD_INIT_CARD + FAT_MOUNT
               JSR .kbank SD_INIT_CARD
               BCS SDEM_IOERR$
               JSR .kbank SD_SELECT
               BCS SDEM_NOCARD$
               JSR .kbank FAT_MOUNT
               BCS SDEM_IOERR$
               STZ .word0 SD_MEDIA_CHANGED
               CLC
               RTS

SDEM_MOUNT_ONLY$:
               ; Card was present but unmounted -> preserve FAT_CUR_DIR_CLUS across mount
               JSR .kbank SD_SELECT
               BCS SDEM_NOCARD$
               REP #0x20
               LDA .word0 FAT_CUR_DIR_CLUS
               PHA
               SEP #0x20
               JSR .kbank FAT_MOUNT
               REP #0x20
               PLA
               STA .word0 FAT_CUR_DIR_CLUS
               SEP #0x20
               BCS SDEM_IOERR$
               STZ .word0 SD_MEDIA_CHANGED
               CLC
               RTS

SDEM_NOCARD$:  LDA #1
               SEC
               RTS

SDEM_IOERR$:   LDA #0
               SEC
               RTS

; ============================================================================
; SUBROUTINE: SD_SELECT
; ----------------------------------------------------------------------------
; DESCRIPTION: Verifies PA6 card presence, then asserts Chip Select (CS_N Low).
; INPUT:       None
; OUTPUT:      Carry Clear = CS asserted, Carry Set = No card present
; CLOBBERS:    A
; ============================================================================
SD_SELECT:
               JSR .kbank SD_CHECK_MEDIA
               BCS SD_SEL_NOCARD$

               ; Wait for engine idle to avoid glitching CS mid-transfer
SD_SEL_WAIT$   LDA long:SD_STAT_CTL
               AND #ST_BUSY
               BNE SD_SEL_WAIT$

               ; Set Enable + CS Assert
               LDA #SD_IDLE_SEL
               STA long:SD_STAT_CTL
               CLC
SD_SEL_NOCARD$:
               RTS

; ============================================================================
; SUBROUTINE: SD_DESELECT
; ----------------------------------------------------------------------------
; DESCRIPTION: De-asserts Chip Select (CS_N High).
; INPUT:       None
; OUTPUT:      None
; CLOBBERS:    A
; ============================================================================
SD_DESELECT:
               ; Wait for engine idle
SD_DES_WAIT$   LDA long:SD_STAT_CTL
               AND #ST_BUSY
               BNE SD_DES_WAIT$

               ; Set Enable + CS Deselect
               LDA #SD_IDLE_DESEL
               STA long:SD_STAT_CTL
               ; Clock 8 trailing bits with CS high so card releases MISO
               LDA #0xFF
               JSR .kbank SD_TRANSFER_BYTE
               RTS

; ============================================================================
; SUBROUTINE: SD_WAIT_TOKEN - Wait for Data Start Token ($FE)
; ----------------------------------------------------------------------------
; OUTPUT: Carry Clear = token received, Carry Set = timeout/error
; CLOBBERS: A, X
; NOTE:   Reads bytes from RX FIFO until $FE appears or timeout.
;         Timeout after 256 attempts (~256 SPI byte times).
; ============================================================================
SD_WAIT_TOKEN:
                   LDX #0               ; 256 iterations
WT_LOOP$           JSR .kbank SD_RECV_BYTE     ; Clock out $FF, read MISO
                   CMP #0xFE            ; Start Token?
                   BEQ WT_OK$           ; Found!
                   DEX
                   BNE WT_LOOP$
                   SEC                  ; Timeout
                   RTS
WT_OK$             CLC
                   RTS

; ============================================================================
; SUBROUTINE: SD_WAIT_READY
; OUTPUT: Carry Clear = Ready ($FF), Carry Set = Timeout
; ============================================================================
SD_WAIT_READY:
               ; 16-bit loop: 128 * 256 = 32,768 iterations (~150ms at 4MHz)
               LDA #128
               STA .word0 SD_SAVY                 ; Outer counter
SD_WR_OUTER$   LDX #0                   ; Inner counter
SD_WR_LOOP$    JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BEQ SD_WR_OK$            ; Card released MISO -> programming done!
               DEX
               BNE SD_WR_LOOP$
               DEC .word0 SD_SAVY
               BNE SD_WR_OUTER$
               SEC                      ; Timeout error
               RTS

SD_WR_OK$      CLC
               RTS

; ============================================================================
; SUBROUTINE: SD_XFER_BLOCK - Used by te Test Framework
; ----------------------------------------------------------------------------
; DESCRIPTION: Exchanges a block of data. Sends from SRC, receives to DST.
; INPUT:       X = Length (Bytes)
;              ADDR = Source Pointer (Low), ADDR+1 = Dest Pointer (High)?
;                     Let's use standard ZP pointers for simplicity.
;              SRC_PTR (ZP) = Source Address
;              DST_PTR (ZP) = Dest Address
; OUTPUT:      None
; CLOBBERS:    A, X, Y, SRC_PTR, DST_PTR
; NOTE:        Assumes CS is already asserted.
; ============================================================================
SD_XFER_BLK:
               LDY #0                   ; Index (0..255)
SD_XF_LOOP$:
               ; 1. Load Byte from Source in active DBR
               LDA (dp:SRC_PTR),Y

               ; 2. Send it (Waits for TX space internally)
               JSR .kbank SD_SEND_BYTE

               ; 3. Wait for RX data (Generated by step 2)
               JSR .kbank SD_WAIT_RX_D

               ; 4. Pop RX Byte & Store to Destination in active DBR
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y

               INY
               DEX
               BNE SD_XF_LOOP$
               RTS

; ============================================================================
; SUBROUTINE: SD_CALC_CKSUM
; INPUT:  SRC_PTR ($D2/$D3) = Start Address
;         SD_LEN  ($A19C/$A19D) = Length in Bytes
; OUTPUT: SD_CKSUM 16-bit additive checksum
; CLOBBERS: A, Y
; ============================================================================
SD_CALC_CKSUM:
                   REP #0x30                  ; 16-bit A, X, Y
                   LDA dp:DST_PTR
                   PHA
                   LDA dp:ZP_ENT_PTR
                   PHA
                   LDA dp:SRC_PTR
                   PHA
                   LDA dp:SRC_PTR+1           ; Preserves SRC_PTR+1 and SRC_PTR+2
                   PHA

                   STZ .word0 SD_CKSUM        ; sum_lo = 0, sum_hi = 0
                   LDX ##0                    ; X = running carry counter (sum_hi)
                   LDA .word0 SD_LEN
                   BNE SC_BANK_L$
                   BRL SC_FINISH$

SC_BANK_L$:        ; chunk = min(SD_LEN, bytes_to_64KB_bank_end)
                   LDA .word0 SD_LEN
                   STA dp:DST_PTR             ; DST_PTR = chunk (1..65535)
                   LDA ##0x0000
                   SEC
                   SBC dp:SRC_PTR
                   BEQ SC_CHUNK_OK$           ; Offset $0000 -> full 64KB safe
                   CMP dp:DST_PTR
                   BCS SC_CHUNK_OK$
                   STA dp:DST_PTR

SC_CHUNK_OK$:      LDA dp:DST_PTR
                   AND ##0xFFF8
                   STA dp:ZP_ENT_PTR          ; ZP_ENT_PTR = unroll_end (multiple of 8)
                   LDY ##0

                   SEP #0x20                  ; 8-bit A, 16-bit X/Y
                   LDA .word0 SD_CKSUM        ; Reload running sum_lo into A
                   CPY dp:ZP_ENT_PTR          ; C=0 when Y < ZP_ENT_PTR
                   BEQ SC_TAIL_CHK$

SC_UNROLL8$:       ADC [dp:SRC_PTR],Y
                   BCC SC_U0$
                   INX
                   CLC
SC_U0$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U1$
                   INX
                   CLC
SC_U1$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U2$
                   INX
                   CLC
SC_U2$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U3$
                   INX
                   CLC
SC_U3$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U4$
                   INX
                   CLC
SC_U4$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U5$
                   INX
                   CLC
SC_U5$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U6$
                   INX
                   CLC
SC_U6$:            INY
                   ADC [dp:SRC_PTR],Y
                   BCC SC_U7$
                   INX
                   CLC
SC_U7$:            INY
                   CPY dp:ZP_ENT_PTR          ; Sets C=0 while Y < ZP_ENT_PTR
                   BNE SC_UNROLL8$

SC_TAIL_CHK$:      CPY dp:DST_PTR             ; Sets C=0 when Y < DST_PTR
                   BEQ SC_CHUNK_DONE$
SC_TAIL_L$:        ADC [dp:SRC_PTR],Y
                   BCC SC_T0$
                   INX
                   CLC
SC_T0$:            INY
                   CPY dp:DST_PTR             ; Sets C=0 while Y < DST_PTR
                   BNE SC_TAIL_L$

SC_CHUNK_DONE$:    STA .word0 SD_CKSUM        ; Save running sum_lo
                   REP #0x20                  ; 16-bit A, X still holds sum_hi

                   ; Advance 24-bit dp:SRC_PTR += chunk
                   LDA dp:SRC_PTR
                   CLC
                   ADC dp:DST_PTR
                   STA dp:SRC_PTR
                   BCC SC_SUB_LEN$
                   SEP #0x20
                   INC dp:SRC_PTR+2
                   REP #0x20

SC_SUB_LEN$:       LDA .word0 SD_LEN
                   SEC
                   SBC dp:DST_PTR
                   STA .word0 SD_LEN
                   BEQ SC_FINISH$
                   BRL SC_BANK_L$

SC_FINISH$:        SEP #0x20
                   TXA                        ; Low 8 bits of carry count -> sum_hi
                   STA .word0 (SD_CKSUM+1)
                   REP #0x20
                   STZ .word0 SD_LEN          ; Match post-condition SD_LEN == 0

                   PLA
                   STA dp:SRC_PTR+1
                   PLA
                   STA dp:SRC_PTR
                   PLA
                   STA dp:ZP_ENT_PTR
                   PLA
                   STA dp:DST_PTR

                   SEP #0x30                  ; Restore 8-bit A, X, Y
                   RTS
; ============================================================================
; SUBROUTINE: SD_TRANSFER_BYTE
; INPUT:  A = Byte to transmit
; OUTPUT: A = Byte received from MISO
; ============================================================================
SD_TRANSFER_BYTE:
               JSR .kbank SD_SEND_BYTE   ; Transmit byte in A
               JSR .kbank SD_WAIT_RX_D   ; Wait until MISO byte is shifted into FIFO
               LDA long:SD_DATA          ; Read received byte into A (drains RX FIFO!)
               RTS

; ============================================================================
; SUBROUTINE: CRLF - SEND CARRIAGE RETURN AND LINE FEED
; ----------------------------------------------------------------------------
; DESCRIPTION: Outputs a CR ($0D) followed by an LF ($0A) to the active
;              output device defined in OUTFLG.
; INPUT:       None
; OUTPUT:      Sends 2 characters via OUTALL
; CLOBBERS:    A
; ============================================================================
CRLF:          LDA #CR          ; Load Carriage Return ($0D)
               JSL OUTALL_ENTRY ; Send CR to active device
               LDA #LF          ; Load Line Feed ($0A)
               JSL OUTALL_ENTRY ; Send LF and return to caller (Tail Call)
               RTS

KEP:           PHX
               TYX                     ; Move Y offset into X (65C816 supports long,X)
KEP_L$:        LDA long:M_SDFILE,X     ; 24-bit read from Bank $20 ROM ($20:0C5F,X)
               PHA                     ; Save original byte (with MSB flag)
               AND #0x7F               ; Strip off MSB
               JSL OUTPUT_ENTRY        ; Send character to output device
               INX                     ; Advance to next character in table
               PLA                     ; Retrieve saved original byte
               BPL KEP_L$              ; Loop until MSB-set terminator found
               TXY                     ; Restore updated offset into Y
               PLX                     ; Restore caller's X
               RTS             ; Return when terminator found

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
               JSR .kbank NOUT  ; Convert High Nibble to ASCII and Output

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
LT10$          JSL OUTALL_ENTRY ; Send character to active output device
               RTS

;
BLANK:         LDA #' '
               JSL OUTPUT_ENTRY
               RTS

; ============================================================================
; COMMAND: > - SINGLE-COMMAND SD-DOS SHELL ENTRY POINT (LS, CD, MKDIR, RMDIR, RM)
; ----------------------------------------------------------------------------
; Prompts " SD> " via Monitor console, reads one command line, and executes:
;   LS / DIR        - List current directory (FAT_CUR_DIR_CLUS)
;   CD <dir>        - Change current directory (/, ., .., or subdirectory name)
;   MKDIR <dir>     - Create new FAT16 subdirectory with '.' and '..' entries
;   RMDIR <dir>     - Remove empty FAT16 subdirectory and free its cluster chain
;   RM / DEL <file> - Delete FAT16 regular file and free its cluster chain
; ============================================================================

; ----------------------------------------------------------------------------
; FAT_ZERO_DIR_BUF: Zero all 512 bytes of FAT_DIR_SEC_BUF
; ----------------------------------------------------------------------------
FAT_ZERO_DIR_BUF:
                REP #0x30
                LDX ##0
FZDB_L$:        STZ .word0 FAT_DIR_SEC_BUF,X
                INX
                INX
                CPX ##512
                BNE FZDB_L$
                SEP #0x30
                RTS

SD_CMD_ENTRY:   SYS_ENTER              ; Save caller DBR, switch DBR -> $1F
                JSR .kbank SD_SAVE_DP
SDC_LOOP$:      JSR .kbank CRLF
                LDY #M_SD_PROMPT-M_SDFILE
                JSR .kbank KEP

                ; Read command line (up to 79 chars) into SD_CMD_BUF with BS/DEL, TAB & ESC
                LDX #0
SDC_READ_L$:    JSL GETTTY_ENTRY
                AND #0x7F
                CMP #0x1B              ; ESC -> abort cleanly
                BNE SDC_CHK_CR$
                JMP .kbank SDC_CANCEL$
SDC_CHK_CR$:    CMP #CR
                BEQ SDC_LINE_DONE$
                CMP #0x0A              ; Ignore LF
                BEQ SDC_READ_L$
                CMP #0x08              ; Backspace
                BEQ SDC_RUB$
                CMP #0x7F              ; Delete
                BEQ SDC_RUB$
                CMP #0x09              ; TAB -> path-only completion (arguments only)
                BNE SDC_CHK_CTL$
                JSR .kbank SDC_TAB_COMPLETE
                BRA SDC_READ_L$
SDC_CHK_CTL$:   CMP #0x20              ; Ignore other control chars
                BCC SDC_READ_L$
                CPX #79
                BCS SDC_READ_L$
                STA .word0 SD_CMD_BUF,X
                JSL OUTPUT_ENTRY
                INX
                BRA SDC_READ_L$

SDC_RUB$:       CPX #0
                BEQ SDC_READ_L$
                DEX
                LDA #0x08
                JSL OUTPUT_ENTRY
                LDA #' '
                JSL OUTPUT_ENTRY
                LDA #0x08
                JSL OUTPUT_ENTRY
                BRA SDC_READ_L$

SDC_LINE_DONE$: STZ .word0 SD_CMD_BUF,X
                STX .word0 SD_CMD_LEN
                JSR .kbank CRLF

                ; Skip leading spaces or tabs
                LDX #0
                JSR .kbank SDC_SKIP_WS
                BEQ SDC_LOOP$          ; Blank line -> re-prompt until ESC
                BRA SDC_PARSE_VERB$

SDC_CANCEL$:    JSR .kbank CRLF
SDC_CANCEL_NOCR$:
                JSR .kbank SD_RESTORE_DP
                SYS_EXIT

SDC_PARSE_VERB$:
                ; Check PA6 card detect & auto-mount FAT16 BEFORE using TMP_X / SD_SAVX
                PHX
                JSR .kbank SD_ENSURE_MOUNTED
                PLX
                BCC SDC_PARSE_OK$
                CMP #1
                BNE SDC_MNT_IOERR$
                LDY #M_NOCARD-M_SDFILE
                JMP .kbank SDC_PRINT_ERR$
SDC_MNT_IOERR$: LDY #M_SDERR-M_SDFILE
                JMP .kbank SDC_PRINT_ERR$

SDC_PARSE_OK$:
                ; Uppercase verb characters in-place until whitespace (space/TAB) or NUL
                STX .word0 SD_SAVX     ; Save verb start offset
SDC_UP_L$:      LDA .word0 SD_CMD_BUF,X
                BEQ SDC_VERB_END$
                JSR .kbank SDC_IS_WS
                BCS SDC_VERB_END$
                CMP #'a'
                BCC SDC_UP_NEXT$
                CMP #'z'+1
                BCS SDC_UP_NEXT$
                SEC
                SBC #0x20
                STA .word0 SD_CMD_BUF,X
SDC_UP_NEXT$:   INX
                BRA SDC_UP_L$

SDC_VERB_END$:  ; Compute verb length = X - SD_SAVX, advance X past spaces/tabs to argument
                TXA
                SEC
                SBC .word0 SD_SAVX
                STA .word0 TMP_X       ; TMP_X = verb length

                JSR .kbank SDC_SKIP_WS
SDC_ARG_SET$:   STX .word0 SD_SAVY     ; SD_SAVY = offset of argument in SD_CMD_BUF

SDC_DISPATCH$:  LDX .word0 SD_SAVX
                LDA .word0 TMP_X       ; Verb length
                CMP #2
                BEQ SDC_LEN2$
                CMP #3
                BEQ SDC_LEN3$
                CMP #4
                BNE SDC_NOT_L4$
                JMP .kbank SDC_LEN4$
SDC_NOT_L4$:
                CMP #5
                BNE SDC_NOT_L5$
                JMP .kbank SDC_LEN5$
SDC_NOT_L5$:
                JMP .kbank SDC_BAD_CMD$

SDC_LEN2$:      ; Check "LS", "CD", "RM"
                LDA .word0 SD_CMD_BUF,X
                CMP #'L'
                BNE SDC_CHK_CD$
                LDA .word0 (SD_CMD_BUF+1),X
                CMP #'S'
                BEQ SDC_GO_LS$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_LS$:
                JSR .kbank FAT_CMD_LS
                JMP .kbank SDC_DONE$

SDC_CHK_CD$:    CMP #'C'
                BNE SDC_CHK_RM$
                LDA .word0 (SD_CMD_BUF+1),X
                CMP #'D'
                BEQ SDC_GO_CD$
                CMP #'P'
                BEQ SDC_GO_CP$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_CD$:     JSR .kbank FAT_CMD_CD
                JMP .kbank SDC_DONE$
SDC_GO_CP$:     JSR .kbank FAT_CMD_CP
                JMP .kbank SDC_DONE$

SDC_CHK_RM$:    CMP #'R'
                BEQ SDC_RM_2$
                CMP #'M'
                BEQ SDC_MV_2$
                JMP .kbank SDC_BAD_CMD$
SDC_RM_2$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'M'
                BEQ SDC_GO_RM$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_RM$:
                JSR .kbank FAT_CMD_RM
                JMP .kbank SDC_DONE$
SDC_MV_2$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'V'
                BEQ SDC_GO_MV$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_MV$:
                JSR .kbank FAT_CMD_MV
                JMP .kbank SDC_DONE$

SDC_LEN3$:      ; Check "DIR", "DEL", "CAT", "PWD", "HEX", "RUN"
                LDA .word0 SD_CMD_BUF,X
                CMP #'D'
                BEQ SDC_CHK_DEL$
                CMP #'C'
                BEQ SDC_L3_C$
                CMP #'P'
                BEQ SDC_L3_P$
                CMP #'H'
                BEQ SDC_L3_H$
                CMP #'R'
                BEQ SDC_L3_R$
                JMP .kbank SDC_BAD_CMD$

SDC_CHK_DEL$:   LDA .word0 (SD_CMD_BUF+1),X
                CMP #'E'
                BEQ SDC_DEL_2$
                JMP .kbank SDC_BAD_CMD$
SDC_DEL_2$:     LDA .word0 (SD_CMD_BUF+2),X
                CMP #'L'
                BEQ SDC_GO_DEL$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_DEL$:    JSR .kbank FAT_CMD_RM
                JMP .kbank SDC_DONE$

SDC_L3_C$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'A'
                BEQ SDC_CAT_2$
                CMP #'M'
                BEQ SDC_CMP_2$
                JMP .kbank SDC_BAD_CMD$
SDC_CAT_2$:     LDA .word0 (SD_CMD_BUF+2),X
                CMP #'T'
                BEQ SDC_GO_CAT$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_CAT$:    JSR .kbank FAT_CMD_CAT
                JMP .kbank SDC_DONE$
SDC_CMP_2$:     LDA .word0 (SD_CMD_BUF+2),X
                CMP #'P'
                BEQ SDC_GO_CMP$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_CMP$:    JSR .kbank FAT_CMD_CMP
                JMP .kbank SDC_DONE$

SDC_L3_P$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'W'
                BEQ SDC_PWD_2$
                JMP .kbank SDC_BAD_CMD$
SDC_PWD_2$:     LDA .word0 (SD_CMD_BUF+2),X
                CMP #'D'
                BEQ SDC_GO_PWD$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_PWD$:    JSR .kbank FAT_CMD_PWD
                JMP .kbank SDC_DONE$

SDC_L3_H$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'E'
                BEQ SDC_HEX_2$
                JMP .kbank SDC_BAD_CMD$
SDC_HEX_2$:     LDA .word0 (SD_CMD_BUF+2),X
                CMP #'X'
                BEQ SDC_GO_HEX$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_HEX$:    JSR .kbank FAT_CMD_HEX
                JMP .kbank SDC_DONE$

SDC_L3_R$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'U'
                BEQ SDC_RUN_2$
                JMP .kbank SDC_BAD_CMD$
SDC_RUN_2$:     LDA .word0 (SD_CMD_BUF+2),X
                CMP #'N'
                BEQ SDC_GO_RUN$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_RUN$:    JSR .kbank FAT_CMD_RUN
                JMP .kbank SDC_DONE$

SDC_LEN4$:      ; Check "HELP", "STAT"
                LDA .word0 SD_CMD_BUF,X
                CMP #'H'
                BNE SDC_CHK_STAT$
                LDA .word0 (SD_CMD_BUF+1),X
                CMP #'E'
                BEQ SDC_OK_4$
                JMP .kbank SDC_BAD_CMD$
SDC_OK_4$:
SDC_OK_4$:
                LDA .word0 (SD_CMD_BUF+2),X
                CMP #'L'
                BEQ SDC_OK_5$
                JMP .kbank SDC_BAD_CMD$
SDC_OK_5$:
SDC_OK_5$:
                LDA .word0 (SD_CMD_BUF+3),X
                CMP #'P'
                BEQ SDC_OK_6$
                JMP .kbank SDC_BAD_CMD$
SDC_OK_6$:
SDC_OK_6$:
                JSR .kbank FAT_CMD_HELP
                JMP .kbank SDC_DONE$

SDC_CHK_STAT$:  CMP #'S'
                BEQ SDC_OK_7$
                CMP #'F'
                BEQ SDC_L4_F$
                CMP #'I'
                BEQ SDC_L4_I$
                JMP .kbank SDC_BAD_CMD$
SDC_L4_I$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'N'
                BEQ SDC_INIT_2$
                JMP .kbank SDC_BAD_CMD$
SDC_INIT_2$:    LDA .word0 (SD_CMD_BUF+2),X
                CMP #'I'
                BEQ SDC_INIT_3$
                JMP .kbank SDC_BAD_CMD$
SDC_INIT_3$:    LDA .word0 (SD_CMD_BUF+3),X
                CMP #'T'
                BEQ SDC_GO_INIT$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_INIT$:   JSR .kbank FAT_CMD_INIT
                JMP .kbank SDC_DONE$
SDC_L4_F$:      LDA .word0 (SD_CMD_BUF+1),X
                CMP #'R'
                BEQ SDC_FREE_2$
                JMP .kbank SDC_BAD_CMD$
SDC_FREE_2$:    LDA .word0 (SD_CMD_BUF+2),X
                CMP #'E'
                BEQ SDC_FREE_3$
                JMP .kbank SDC_BAD_CMD$
SDC_FREE_3$:    LDA .word0 (SD_CMD_BUF+3),X
                CMP #'E'
                BEQ SDC_GO_FREE$
                JMP .kbank SDC_BAD_CMD$
SDC_GO_FREE$:   JSR .kbank FAT_CMD_FREE
                JMP .kbank SDC_DONE$
SDC_OK_7$:
SDC_OK_7$:
                LDA .word0 (SD_CMD_BUF+1),X
                CMP #'T'
                BEQ SDC_OK_8$
                JMP .kbank SDC_BAD_CMD$
SDC_OK_8$:
SDC_OK_8$:
                LDA .word0 (SD_CMD_BUF+2),X
                CMP #'A'
                BEQ SDC_OK_9$
                JMP .kbank SDC_BAD_CMD$
SDC_OK_9$:
SDC_OK_9$:
                LDA .word0 (SD_CMD_BUF+3),X
                CMP #'T'
                BEQ SDC_OK_10$
                JMP .kbank SDC_BAD_CMD$
SDC_OK_10$:
SDC_OK_10$:
                JSR .kbank FAT_CMD_STAT
                JMP .kbank SDC_DONE$

SDC_LEN5$:      ; Check "MKDIR", "RMDIR"
                LDA .word0 (SD_CMD_BUF+1),X
                CMP #'K'
                BNE SDC_CHK_RMDIR$
                LDA .word0 SD_CMD_BUF,X
                CMP #'M'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+2),X
                CMP #'D'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+3),X
                CMP #'I'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+4),X
                CMP #'R'
                BNE SDC_BAD_CMD$
                JSR .kbank FAT_CMD_MKDIR
                JMP .kbank SDC_DONE$

SDC_CHK_RMDIR$: CMP #'M'
                BNE SDC_CHK_FUZIX$
                LDA .word0 SD_CMD_BUF,X
                CMP #'R'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+2),X
                CMP #'D'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+3),X
                CMP #'I'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+4),X
                CMP #'R'
                BNE SDC_BAD_CMD$
                JSR .kbank FAT_CMD_RMDIR
                JMP .kbank SDC_DONE$

SDC_CHK_FUZIX$: CMP #'U'
                BNE SDC_BAD_CMD$
                LDA .word0 SD_CMD_BUF,X
                CMP #'F'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+2),X
                CMP #'Z'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+3),X
                CMP #'I'
                BNE SDC_BAD_CMD$
                LDA .word0 (SD_CMD_BUF+4),X
                CMP #'X'
                BNE SDC_BAD_CMD$
                JSR .kbank FAT_CMD_FUZIX
                JMP .kbank SDC_DONE$

SDC_BAD_CMD$:   LDA .word0 SD_SAVX
                STA .word0 SD_SAVY      ; Pass typed verb as argv[0] to RUN
                JSR .kbank FAT_CMD_RUN
                JMP .kbank SDC_DONE$

SDC_PRINT_ERR$: JSR .kbank KEP
                JSR .kbank CRLF

SDC_DONE$:      JSR .kbank SD_DESELECT
                JMP .kbank SDC_LOOP$

; ----------------------------------------------------------------------------
; SDC_IS_WS: Check if A is whitespace (' ' $20 or TAB $09)
; OUTPUT: Carry Set = whitespace, Carry Clear = not whitespace
; ----------------------------------------------------------------------------
SDC_IS_WS:      CMP #' '
                BEQ SIW_YES$
                CMP #0x09
                BEQ SIW_YES$
                CLC
                RTS
SIW_YES$:       SEC
                RTS

; ----------------------------------------------------------------------------
; SDC_SKIP_WS: Advance X past spaces (' ') or tabs ($09) in SD_CMD_BUF
; OUTPUT: X = index of next non-whitespace byte; A = SD_CMD_BUF,X (Z set if NUL)
; ----------------------------------------------------------------------------
SDC_SKIP_WS:    LDA .word0 SD_CMD_BUF,X
                BEQ SSW_DONE$
                JSR .kbank SDC_IS_WS
                BCC SSW_DONE$
                INX
                BRA SDC_SKIP_WS
SSW_DONE$:      LDA .word0 SD_CMD_BUF,X
                RTS

; ----------------------------------------------------------------------------
; SD_RESOLVE_PATH: Parse and walk a path token starting at SD_CMD_BUF,X
; INPUT:  X = start offset in SD_CMD_BUF
; OUTPUT: Carry Clear = Success:
;           SD_PATH_CLUS  = 16-bit parent directory cluster (0 = root)
;           FAT_NAME_BUF  = normalized 11-byte 8.3 leaf name (if not root-only)
;           SD_PATH_FLAGS = bit 0: root "/", bit 1: trailing '/', bit 2: "."/".."
;           SD_SAVY       = offset in SD_CMD_BUF immediately after path token
;         Carry Set   = Error (Y = message offset from M_SDFILE)
; ----------------------------------------------------------------------------
SD_RESOLVE_PATH:
                STZ .word0 SD_PATH_FLAGS
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_CLUS
                SEP #0x20

                LDA .word0 SD_CMD_BUF,X
                BEQ SRP_BAD$
                JSR .kbank SDC_IS_WS
                BCS SRP_BAD$

                ; Leading '/' or '\' -> start at root cluster 0
                LDA .word0 SD_CMD_BUF,X
                CMP #'/'
                BEQ SRP_LEAD_SL$
                CMP #0x5C
                BNE SRP_SEG_L$

SRP_LEAD_SL$:   REP #0x20
                STZ .word0 SD_PATH_CLUS
                SEP #0x20
SRP_SKP_LSL$:   INX
                LDA .word0 SD_CMD_BUF,X
                BEQ SRP_ROOT_ONLY$
                CMP #'/'
                BEQ SRP_SKP_LSL$
                CMP #0x5C
                BEQ SRP_SKP_LSL$
                JSR .kbank SDC_IS_WS
                BCS SRP_ROOT_ONLY$
                BRA SRP_SEG_L$

SRP_ROOT_ONLY$: STX .word0 SD_SAVY
                LDA #0x03               ; Bit 0 (root-only) | Bit 1 (trailing slash)
                STA .word0 SD_PATH_FLAGS
                CLC
                RTS

SRP_BAD$:       LDY #M_BADCMD-M_SDFILE
                SEC
                RTS

SRP_SEG_L$:     ; Copy next segment up to '/', '\', whitespace, or NUL into NAME[0..10]
                LDY #0
SRP_CPY_SEG$:   LDA .word0 SD_CMD_BUF,X
                BEQ SRP_SEG_END$
                JSR .kbank SDC_IS_WS
                BCS SRP_SEG_END$
                CMP #'/'
                BEQ SRP_SEG_END$
                CMP #0x5C
                BEQ SRP_SEG_END$
                CPY #12
                BCS SRP_SEG_OVF$
                STA .word0 NAME,Y
                INY
SRP_SEG_OVF$:   INX
                BRA SRP_CPY_SEG$

SRP_SEG_END$:   CPY #0
                BEQ SRP_BAD$
SRP_PAD_SEG$:   CPY #11
                BCS SRP_NORM_SEG$
                LDA #' '
                STA .word0 NAME,Y
                INY
                BRA SRP_PAD_SEG$

SRP_NORM_SEG$:  PHX
                JSR .kbank FAT_NORM_83
                PLX
                BCS SRP_BAD$

                ; Check if '/' or '\' follows this segment
                LDA .word0 SD_CMD_BUF,X
                CMP #'/'
                BEQ SRP_HAS_SL$
                CMP #0x5C
                BEQ SRP_HAS_SL$

                ; Final leaf segment (no trailing slash)
                STX .word0 SD_SAVY
                LDA .word0 FAT_NAME_BUF
                CMP #'.'
                BNE SRP_LEAF_OK$
                LDA #0x04               ; Bit 2 = "." or ".."
                STA .word0 SD_PATH_FLAGS
SRP_LEAF_OK$:   CLC
                RTS

SRP_HAS_SL$:    LDA .word0 SD_PATH_FLAGS
                AND #0x08
                BNE SRP_BAD$            ; Reject wildcards before '/'
                INX
                LDA .word0 SD_CMD_BUF,X
                BEQ SRP_TRAIL_LEAF$
                CMP #'/'
                BEQ SRP_HAS_SL$
                CMP #0x5C
                BEQ SRP_HAS_SL$
                JSR .kbank SDC_IS_WS
                BCS SRP_TRAIL_LEAF$

                ; Intermediate directory -> descend into FAT_NAME_BUF
                PHX
                JSR .kbank SRP_DESCEND
                PLX
                BCS SRP_ERR_RET$
                BRA SRP_SEG_L$

SRP_TRAIL_LEAF$:
                STX .word0 SD_SAVY
                LDA #0x02               ; Bit 1 = trailing slash
                STA .word0 SD_PATH_FLAGS
                LDA .word0 FAT_NAME_BUF
                CMP #'.'
                BNE SRP_TL_OK$
                LDA #0x06               ; Bit 1 | Bit 2
                STA .word0 SD_PATH_FLAGS
SRP_TL_OK$:     CLC
                RTS

SRP_ERR_RET$:   RTS

; Helper: Descend SD_PATH_CLUS into subdirectory named in FAT_NAME_BUF
; Preserves FAT_CUR_DIR_CLUS; Carry Clear = OK, Carry Set + Y = error msg
SRP_DESCEND:    LDA .word0 FAT_NAME_BUF
                CMP #'.'
                BNE SRP_DESC_LKP$
                LDA .word0 (FAT_NAME_BUF+1)
                CMP #' '
                BNE SRP_DESC_D2$
                CLC
                RTS
SRP_DESC_D2$:   REP #0x20
                LDA .word0 SD_PATH_CLUS
                SEP #0x20
                BNE SRP_DESC_LKP$
                CLC                     ; ".." at root stays at root
                RTS

SRP_DESC_LKP$:  JSR .kbank FAT_FIND_IN_PATH
                BCS SRP_DESC_NF$

                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ SRP_DESC_ND$

                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 SD_PATH_CLUS
                SEP #0x20
                CLC
                RTS

SRP_DESC_NF$:   LDY #M_NOTFOUND-M_SDFILE
                SEC
                RTS
SRP_DESC_ND$:   LDY #M_NOTDIR-M_SDFILE
                SEC
                RTS

; ----------------------------------------------------------------------------
; SDC_TAB_COMPLETE: Path-only TAB completion at SD> prompt (ignores verb)
; INPUT/OUTPUT: X = current buffer length in SD_CMD_BUF
; ----------------------------------------------------------------------------
SDC_TAB_COMPLETE:
                STX .word0 SD_CMD_LEN
                CPX #0
                BEQ STC_RET$

                ; Walk backward to find whitespace before current token
                TXY
STC_FIND_TOK$:  DEY
                LDA .word0 SD_CMD_BUF,Y
                JSR .kbank SDC_IS_WS
                BCS STC_FOUND_WS$
                CPY #0
                BNE STC_FIND_TOK$
                ; No whitespace yet -> user is typing the command verb -> ignore TAB
STC_RET$:       LDX .word0 SD_CMD_LEN
                RTS

STC_FOUND_WS$:  INY
                STY .word0 SD_TAB_TOK_OFF

                JSR .kbank SD_ENSURE_MOUNTED
                BCS STC_RET$

                ; Find last '/' or '\' in current token
                LDY .word0 SD_CMD_LEN
                STY .word0 SD_TAB_LEAF_OFF
STC_FIND_SL$:   CPY .word0 SD_TAB_TOK_OFF
                BEQ STC_NO_DIR$
                DEY
                LDA .word0 SD_CMD_BUF,Y
                CMP #'/'
                BEQ STC_HAS_DIR$
                CMP #0x5C
                BEQ STC_HAS_DIR$
                BRA STC_FIND_SL$

STC_NO_DIR$:    LDA .word0 SD_TAB_TOK_OFF
                STA .word0 SD_TAB_LEAF_OFF
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_CLUS
                SEP #0x20
                BRA STC_SCAN_DIR$

STC_HAS_DIR$:   INY
                STY .word0 SD_TAB_LEAF_OFF
                LDA .word0 SD_CMD_BUF,Y
                STA .word0 SD_TAB_SAV_CH
                LDA #0
                STA .word0 SD_CMD_BUF,Y
                LDX .word0 SD_TAB_TOK_OFF
                JSR .kbank SD_RESOLVE_PATH
                LDY .word0 SD_TAB_LEAF_OFF
                LDA .word0 SD_TAB_SAV_CH
                STA .word0 SD_CMD_BUF,Y
                BCS STC_RET$

                LDA .word0 SD_PATH_FLAGS
                AND #0x01
                BNE STC_SCAN_DIR$
                JSR .kbank SRP_DESCEND
                BCS STC_RET$

STC_SCAN_DIR$:  LDA .word0 SD_CMD_LEN
                SEC
                SBC .word0 SD_TAB_LEAF_OFF
                STA .word0 SD_TAB_PLEN

                STZ .word0 SD_TAB_CNT
                STZ .word0 SD_TAB_LCP

                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                JSR .kbank FAT_DIR_FIRST_SEC
                BCC STC_SEC_L$
                JMP .kbank STC_SCAN_DONE$

STC_SEC_L$:     REP #0x30
                LDX ##0
STC_ENT_L$:     STX .word0 FAT_DIR_OFF
                SEP #0x20
                LDA .word0 FAT_DIR_SEC_BUF,X
                BNE STC_NOT_EOD$
                JMP .kbank STC_EOD_16$
STC_NOT_EOD$:
                CMP #0xE5
                BEQ STC_NEXT_E$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x0F
                CMP #0x0F
                BEQ STC_NEXT_E$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x08
                BNE STC_NEXT_E$
                ; Skip "." and ".." unless user explicitly typed '.'
                LDA .word0 FAT_DIR_SEC_BUF,X
                CMP #'.'
                BNE STC_FMT_E$
                LDA .word0 SD_TAB_PLEN
                BEQ STC_NEXT_E$
                SEP #0x10
                LDY .word0 SD_TAB_LEAF_OFF
                LDA .word0 SD_CMD_BUF,Y
                REP #0x10
                CMP #'.'
                BNE STC_NEXT_E$

STC_FMT_E$:     JSR .kbank STC_FORMAT_CAND
                SEP #0x10
                JSR .kbank STC_MATCH_PREFIX
                BCC STC_NEXT_E8$

                INC .word0 SD_TAB_CNT
                LDA .word0 SD_TAB_CNT
                CMP #1
                BNE STC_UPD_LCP$

                LDY #0
STC_CPY_B$:     LDA .word0 SD_TAB_CAND,Y
                STA .word0 SD_TAB_BEST,Y
                BEQ STC_SET_LCP$
                INY
                BRA STC_CPY_B$
STC_SET_LCP$:   STY .word0 SD_TAB_LCP
                BRA STC_NEXT_E8$

STC_UPD_LCP$:   LDY #0
STC_LCP_L$:     CPY .word0 SD_TAB_LCP
                BEQ STC_NEXT_E8$
                LDA .word0 SD_TAB_BEST,Y
                CMP .word0 SD_TAB_CAND,Y
                BNE STC_TRUNC_LCP$
                INY
                BRA STC_LCP_L$
STC_TRUNC_LCP$: STY .word0 SD_TAB_LCP

STC_NEXT_E8$:   REP #0x10
STC_NEXT_E$:    REP #0x20
                LDA .word0 FAT_DIR_OFF
                CLC
                ADC ##32
                TAX
                CPX ##512
                BEQ STC_ENT_DN$
                JMP .kbank STC_ENT_L$
STC_ENT_DN$:    SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCS STC_SCAN_DONE$
                JMP .kbank STC_SEC_L$

STC_EOD_16$:    SEP #0x30
STC_SCAN_DONE$: REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                LDA .word0 SD_TAB_CNT
                BEQ STC_DONE_RET$

                LDA .word0 SD_TAB_LCP
                CMP .word0 SD_TAB_PLEN
                BCC STC_MAYBE_LIST$
                BEQ STC_MAYBE_LIST$

                LDY .word0 SD_TAB_PLEN
                LDX .word0 SD_CMD_LEN
STC_EXT_L$:     CPY .word0 SD_TAB_LCP
                BEQ STC_EXT_DONE$
                CPX #79
                BCS STC_EXT_DONE$
                LDA .word0 SD_TAB_BEST,Y
                STA .word0 SD_CMD_BUF,X
                JSL OUTPUT_ENTRY
                INX
                INY
                BRA STC_EXT_L$
STC_EXT_DONE$:  STX .word0 SD_CMD_LEN
                LDA .word0 SD_TAB_CNT
                CMP #1
                BNE STC_DONE_RET$
                LDY .word0 SD_TAB_LCP
                BEQ STC_DONE_RET$
                DEY
                LDA .word0 SD_TAB_BEST,Y
                CMP #'/'
                BEQ STC_DONE_RET$       ; Dir already ends with '/'
                LDX .word0 SD_CMD_LEN
                CPX #79
                BCS STC_DONE_RET$
                LDA #' '
                STA .word0 SD_CMD_BUF,X
                JSL OUTPUT_ENTRY
                INX
                STX .word0 SD_CMD_LEN
STC_DONE_RET$:  LDX .word0 SD_CMD_LEN
                RTS

STC_MAYBE_LIST$:
                LDA .word0 SD_TAB_CNT
                CMP #2
                BCC STC_DONE_RET$
                JSR .kbank STC_PRINT_MATCHES
                LDX .word0 SD_CMD_LEN
                RTS

; Format 8.3 entry at FAT_DIR_SEC_BUF+FAT_DIR_OFF into SD_TAB_CAND (8-bit A, 16-bit X/Y)
STC_FORMAT_CAND:
                LDX .word0 FAT_DIR_OFF
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                STA .word0 SD_TAB_ATTR
                LDY ##0
                STZ .word0 TMP_X
SFC_BASE_L$:    LDA .word0 FAT_DIR_SEC_BUF,X
                CMP #' '
                BEQ SFC_BASE_DN$
                STA .word0 SD_TAB_CAND,Y
                INY
                INX
                INC .word0 TMP_X
                LDA .word0 TMP_X
                CMP #8
                BNE SFC_BASE_L$
SFC_BASE_DN$:   LDX .word0 FAT_DIR_OFF
                LDA .word0 (FAT_DIR_SEC_BUF+8),X
                CMP #' '
                BEQ SFC_NO_EXT$
                LDA #'.'
                STA .word0 SD_TAB_CAND,Y
                INY
                STZ .word0 TMP_X
SFC_EXT_L$:     LDA .word0 (FAT_DIR_SEC_BUF+8),X
                CMP #' '
                BEQ SFC_NO_EXT$
                STA .word0 SD_TAB_CAND,Y
                INY
                INX
                INC .word0 TMP_X
                LDA .word0 TMP_X
                CMP #3
                BNE SFC_EXT_L$
SFC_NO_EXT$:    LDA .word0 SD_TAB_ATTR
                AND #0x10
                BEQ SFC_NUL$
                LDA #'/'
                STA .word0 SD_TAB_CAND,Y
                INY
SFC_NUL$:       LDA #0
                STA .word0 SD_TAB_CAND,Y
                RTS

; Compare typed prefix against SD_TAB_CAND (case-insensitive; 8-bit A/X/Y)
STC_MATCH_PREFIX:
                LDA .word0 SD_TAB_PLEN
                BEQ SMP_YES$
                LDX .word0 SD_TAB_LEAF_OFF
                LDY #0
SMP_LOOP$:      LDA .word0 SD_CMD_BUF,X
                CMP #'a'
                BCC SMP_CMP$
                CMP #'z'+1
                BCS SMP_CMP$
                SEC
                SBC #0x20
SMP_CMP$:       CMP .word0 SD_TAB_CAND,Y
                BNE SMP_NO$
                INX
                INY
                CPY .word0 SD_TAB_PLEN
                BNE SMP_LOOP$
SMP_YES$:       SEC
                RTS
SMP_NO$:        CLC
                RTS

; List all matching candidates on a new line, then redraw "SD> <buf>"
STC_PRINT_MATCHES:
                JSR .kbank CRLF
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                JSR .kbank FAT_DIR_FIRST_SEC
                BCS SPM_REDRAW$
SPM_SEC_L$:     REP #0x30
                LDX ##0
SPM_ENT_L$:     STX .word0 FAT_DIR_OFF
                SEP #0x20
                LDA .word0 FAT_DIR_SEC_BUF,X
                BEQ SPM_EOD_16$
                CMP #0xE5
                BEQ SPM_NEXT_E$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x0F
                CMP #0x0F
                BEQ SPM_NEXT_E$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x08
                BNE SPM_NEXT_E$
                LDA .word0 FAT_DIR_SEC_BUF,X
                CMP #'.'
                BNE SPM_FMT$
                LDA .word0 SD_TAB_PLEN
                BEQ SPM_NEXT_E$
                SEP #0x10
                LDY .word0 SD_TAB_LEAF_OFF
                LDA .word0 SD_CMD_BUF,Y
                REP #0x10
                CMP #'.'
                BNE SPM_NEXT_E$
SPM_FMT$:       JSR .kbank STC_FORMAT_CAND
                SEP #0x10
                JSR .kbank STC_MATCH_PREFIX
                BCC SPM_NEXT_E8$
                LDA #' '
                JSL OUTPUT_ENTRY
                LDA #' '
                JSL OUTPUT_ENTRY
                LDY #0
SPM_PRT_L$:     LDA .word0 SD_TAB_CAND,Y
                BEQ SPM_NEXT_E8$
                JSL OUTPUT_ENTRY
                INY
                BRA SPM_PRT_L$
SPM_NEXT_E8$:   REP #0x10
SPM_NEXT_E$:    REP #0x20
                LDA .word0 FAT_DIR_OFF
                CLC
                ADC ##32
                TAX
                CPX ##512
                BNE SPM_ENT_L$
                SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCC SPM_SEC_L$
                BRA SPM_REDRAW$

SPM_EOD_16$:    SEP #0x30
SPM_REDRAW$:    REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank CRLF
                LDY #M_SD_PROMPT-M_SDFILE
                JSR .kbank KEP
                LDX #0
SPM_BUF_L$:     CPX .word0 SD_CMD_LEN
                BEQ SPM_DONE$
                LDA .word0 SD_CMD_BUF,X
                JSL OUTPUT_ENTRY
                INX
                BRA SPM_BUF_L$
SPM_DONE$:      RTS

; ----------------------------------------------------------------------------
; SDC_CHK_NOT_DOT: Reject "." or ".." in FAT_NAME_BUF (Carry Set if dot entry)
; ----------------------------------------------------------------------------
SDC_CHK_NOT_DOT:
                LDA .word0 FAT_NAME_BUF
                CMP #'.'
                BEQ SCND_YES$
                CLC
                RTS
SCND_YES$:      SEC
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_LS: Print directory listing (current dir or optional [path])
; ----------------------------------------------------------------------------
FAT_CMD_LS:     REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C ; Save caller CWD
                SEP #0x20
                STZ .word0 SD_WILD_FILTER

                LDX .word0 SD_SAVY
                LDA .word0 SD_CMD_BUF,X
                BEQ FCLS_RUN$           ; No argument -> list CWD

                JSR .kbank SD_RESOLVE_PATH
                BCS FCLS_PATH_ERR$
                LDA .word0 SD_PATH_FLAGS
                AND #0x08
                BEQ FCLS_NOWILD$
                LDA #1
                STA .word0 SD_WILD_FILTER
                BRA FCLS_SET_DIR$       ; Wildcard leaf -> list SD_PATH_CLUS with filter
FCLS_NOWILD$:   LDA .word0 SD_PATH_FLAGS
                AND #0x01
                BNE FCLS_SET_DIR$       ; "/" -> SD_PATH_CLUS is already 0
                JSR .kbank SRP_DESCEND
                BCC FCLS_SET_DIR$
                CPY #M_NOTDIR-M_SDFILE
                BNE FCLS_PATH_ERR$
                LDA #1
                STA .word0 SD_WILD_FILTER
                BRA FCLS_SET_DIR$       ; Leaf is a file -> list matching entry

FCLS_SET_DIR$:  REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

FCLS_RUN$:      LDY #M_V_HEADER-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                STZ .word0 FILES_FOUND
                JSR .kbank FAT_VIEW_DIR
                PHP
                STZ .word0 SD_WILD_FILTER
                REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                PLP
                BCS FCLS_ERR$
                LDA .word0 FILES_FOUND
                BNE FCLS_HAS$
                LDY #M_V_NOFILES-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS
FCLS_HAS$:      LDY #M_V_DONE-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS
FCLS_ERR$:      LDY #M_SDERR-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS
FCLS_PATH_ERR$: REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_CD: Change current directory via multi-segment path
; ----------------------------------------------------------------------------
FAT_CMD_CD:     LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCS FCCD_MSG$
                LDA .word0 SD_PATH_FLAGS
                AND #0x08
                BEQ FCCD_NOWILD$
                LDY #M_BADCMD-M_SDFILE
                BRA FCCD_MSG$
FCCD_NOWILD$:   LDA .word0 SD_PATH_FLAGS
                AND #0x01
                BNE FCCD_APPLY$         ; "/" -> SD_PATH_CLUS = 0
                JSR .kbank SRP_DESCEND
                BCS FCCD_MSG$
FCCD_APPLY$:    REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                RTS
FCCD_MSG$:      JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_MKDIR: Create subdirectory at <path> with '.' and '..' entries
; ----------------------------------------------------------------------------
FAT_CMD_MKDIR:  LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCMD_P1$
                JMP .kbank FCMD_MSG$
FCMD_P1$:       LDA .word0 SD_PATH_FLAGS
                AND #0x0D               ; Reject "/", "."/"..", or wildcards
                BEQ FCMD_P2$
                JMP .kbank FCMD_BAD$
FCMD_P2$:       ; Temporarily switch CWD to parent directory SD_PATH_CLUS
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                PHA
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                ; Fail if entry already exists in target parent directory
                JSR .kbank FAT_FIND_ENTRY
                BCS FCMD_N3$
                REP #0x20
                PLA
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JMP .kbank FCMD_EXISTS$
FCMD_N3$:       ; Allocate 1 cluster for the new directory
                REP #0x20
                STZ .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCC FCMD_N4$
                JMP .kbank FCMD_DSKFULL$
FCMD_N4$:

                REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_SAV_CLUS
                SEP #0x20

                ; Zero all sectors of the new directory cluster on disk
                JSR .kbank FAT_ZERO_DIR_BUF
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCC FCMD_Z1$
                JMP .kbank FCMD_IOERR$
FCMD_Z1$:       LDA .word0 FAT_SEC_PER_CLUS
                STA .word0 TMP_X
FCMD_ZLOOP$:    LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCC FCMD_Z2$
                JMP .kbank FCMD_IOERR$
FCMD_Z2$:
                DEC .word0 TMP_X
                BEQ FCMD_DOTS$
                REP #0x20
                INC .word0 SD_LBA
                BNE FCMD_Z8$
                INC .word0 (SD_LBA+2)
FCMD_Z8$:       SEP #0x20
                BRA FCMD_ZLOOP$

FCMD_DOTS$:     ; Build '.' (offset 0) and '..' (offset 32) in sector 0 of new cluster
                JSR .kbank FAT_ZERO_DIR_BUF
                LDA #' '
                LDX #0
FCMD_SP_L$:     STA .word0 FAT_DIR_SEC_BUF,X
                STA .word0 (FAT_DIR_SEC_BUF+32),X
                INX
                CPX #11
                BNE FCMD_SP_L$

                LDA #'.'
                STA .word0 FAT_DIR_SEC_BUF
                STA .word0 (FAT_DIR_SEC_BUF+32)
                STA .word0 (FAT_DIR_SEC_BUF+33)

                LDA #0x10
                STA .word0 (FAT_DIR_SEC_BUF+11)
                STA .word0 (FAT_DIR_SEC_BUF+32+11)

                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 (FAT_DIR_SEC_BUF+26)
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 (FAT_DIR_SEC_BUF+32+26)
                SEP #0x20

                ; Write sector 0 of new directory cluster
                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCS FCMD_IOERR$
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS FCMD_IOERR$

                ; Create directory entry in current directory (FAT_CUR_DIR_CLUS)
                LDA #0x10
                STA .word0 FAT_ENT_ATTR
                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 FAT_ENT_CLUS
                STZ .word0 FAT_ENT_SIZE
                STZ .word0 (FAT_ENT_SIZE+2)
                SEP #0x20
                JSR .kbank FAT_CREATE_ENTRY
                BCS FCMD_DIRFULL$
                JSR .kbank FAT_FLUSH_WIN
                REP #0x20
                PLA
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                RTS

FCMD_DSKFULL$:  LDY #M_DSKFULL-M_SDFILE
                BRA FCMD_POP_MSG$
FCMD_DIRFULL$:  LDY #M_DIRFULL-M_SDFILE
                BRA FCMD_POP_MSG$
FCMD_IOERR$:    LDY #M_SDERR-M_SDFILE
FCMD_POP_MSG$:  REP #0x20
                PLA
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                BRA FCMD_MSG$
FCMD_BAD$:      LDY #M_BADCMD-M_SDFILE
                BRA FCMD_MSG$
FCMD_EXISTS$:   LDY #M_EXISTS-M_SDFILE
FCMD_MSG$:      JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_RMDIR: Remove an empty subdirectory at <path> and free its cluster chain
; ----------------------------------------------------------------------------
FAT_CMD_RMDIR:  LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCRD_P1$
                JMP .kbank FCRD_MSG$
FCRD_P1$:       LDA .word0 SD_PATH_FLAGS
                AND #0x0D               ; Reject "/", "."/"..", or wildcards
                BEQ FCRD_P2$
                JMP .kbank FCRD_BAD$
FCRD_P2$:       REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_SRC_CLUS  ; Save caller CWD
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank FAT_FIND_ENTRY
                BCC FCRD_N3$
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JMP .kbank FCRD_NOTFND$
FCRD_N3$:       LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE FCRD_N4$
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JMP .kbank FCRD_NOTDIR$
FCRD_N4$:

                ; Save parent directory state and target subdirectory cluster
                REP #0x20
                LDA .word0 FAT_DIR_LBA
                STA .word0 FAT_SAV_DIR_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (FAT_SAV_DIR_LBA+2)
                LDA .word0 FAT_DIR_OFF
                STA .word0 FAT_SAV_DIR_OFF
                LDA .word0 FAT_CUR_DIR_CLUS
                PHA
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_SAV_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                ; Verify target subdirectory contains no entries other than '.' and '..'
                JSR .kbank FAT_DIR_FIRST_SEC
                BCS FCRD_RESTORE_IO$

FCRD_CHK_SEC$:  REP #0x30
                LDX ##0
FCRD_CHK_ENT$:  SEP #0x20
                LDA .word0 FAT_DIR_SEC_BUF,X
                BEQ FCRD_EMPTY_16$
                CMP #0xE5
                BEQ FCRD_NEXT_E$
                CMP #'.'
                BNE FCRD_NOT_EMPTY_16$
                ; Allow "." ("." + space) or ".." (".." + space)
                LDA .word0 (FAT_DIR_SEC_BUF+1),X
                CMP #' '
                BEQ FCRD_NEXT_E$
                CMP #'.'
                BNE FCRD_NOT_EMPTY_16$
                LDA .word0 (FAT_DIR_SEC_BUF+2),X
                CMP #' '
                BNE FCRD_NOT_EMPTY_16$

FCRD_NEXT_E$:   REP #0x20
                TXA
                CLC
                ADC ##32
                TAX
                CPX ##512
                BNE FCRD_CHK_ENT$

                SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCC FCRD_CHK_SEC$
                CMP #0xFF
                BEQ FCRD_RESTORE_IO$
                BRA FCRD_EMPTY_OK$

FCRD_NOT_EMPTY_16$:
                SEP #0x30
                REP #0x20
                PLA
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                LDY #M_NOTEMPTY-M_SDFILE
                JMP .kbank FCRD_MSG$

FCRD_RESTORE_IO$:
                SEP #0x30
                REP #0x20
                PLA
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                LDY #M_SDERR-M_SDFILE
                BRA FCRD_MSG$

FCRD_EMPTY_16$: SEP #0x30
FCRD_EMPTY_OK$: ; Restore parent FAT_CUR_DIR_CLUS and mark parent slot deleted ($E5)
                REP #0x20
                PLA
                STA .word0 FAT_CUR_DIR_CLUS
                LDA .word0 FAT_SAV_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_SAV_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x20

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCS FCRD_IOERR$

                REP #0x30
                LDX .word0 FAT_SAV_DIR_OFF
                SEP #0x20
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
                SEP #0x30

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS FCRD_IOERR$

                ; Free subdirectory cluster chain and flush FAT mirrors
                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCS FCRD_IOERR$
                JSR .kbank FAT_FLUSH_WIN
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                RTS

FCRD_BAD$:      LDY #M_BADCMD-M_SDFILE
                BRA FCRD_MSG$
FCRD_NOTFND$:   LDY #M_NOTFOUND-M_SDFILE
                BRA FCRD_MSG$
FCRD_NOTDIR$:   LDY #M_NOTDIR-M_SDFILE
                BRA FCRD_MSG$
FCRD_IOERR$:    REP #0x20
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                LDY #M_SDERR-M_SDFILE
FCRD_MSG$:      JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_RM: Delete a regular file at <path> and free its clusters
; ----------------------------------------------------------------------------
FAT_CMD_RM:     LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCRM_RES_OK$
                JMP .kbank FCRM_MSG$
FCRM_RES_OK$:   LDA .word0 SD_PATH_FLAGS
                AND #0x07               ; Reject "/", trailing '/', or "."/".."
                BEQ FCRM_CHK_W$
                JMP .kbank FCRM_BAD$
FCRM_CHK_W$:    LDA .word0 SD_PATH_FLAGS
                AND #0x08
                BEQ FCRM_SINGLE$
                JMP .kbank FCRM_WILD$

FCRM_SINGLE$:   JSR .kbank FAT_FIND_IN_PATH
                BCS FCRM_NOTFND$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE FCRM_ISDIR$

                ; Mark directory slot deleted ($E5) and write directory sector back
                REP #0x30
                LDX .word0 FAT_DIR_OFF
                SEP #0x20
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
                LDA .word0 FAT_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x30

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS FCRM_IOERR$

                ; Free file cluster chain and flush FAT mirrors
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCS FCRM_IOERR$
                JSR .kbank FAT_FLUSH_WIN
                RTS

FCRM_BAD$:      LDY #M_BADCMD-M_SDFILE
                BRA FCRM_MSG$
FCRM_NOTFND$:   LDY #M_NOTFOUND-M_SDFILE
                BRA FCRM_MSG$
FCRM_ISDIR$:    LDY #M_ISDIR-M_SDFILE
                BRA FCRM_MSG$
FCRM_IOERR$:    LDY #M_SDERR-M_SDFILE
FCRM_MSG$:      JSR .kbank KEP
                JSR .kbank CRLF
                RTS

FCRM_WILD$:     STZ .word0 SD_WILD_CNT
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank FAT_DIR_FIRST_SEC
                BCC FCRW_SEC$
                JMP .kbank FCRW_IOERR$

FCRW_SEC$:      REP #0x30
                LDX ##0
FCRW_ENT$:      STX .word0 FAT_DIR_OFF
                SEP #0x20
                LDA .word0 FAT_DIR_SEC_BUF,X
                BNE FCRW_NOT_EOD$
                JMP .kbank FCRW_DONE_16$
FCRW_NOT_EOD$:  CMP #0xE5
                BEQ FCRW_NEXT$
                CMP #'.'
                BEQ FCRW_NEXT$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x0F
                CMP #0x0F
                BEQ FCRW_NEXT$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x18               ; Skip directories ($10) and volume labels ($08)
                BNE FCRW_NEXT$

                JSR .kbank FAT_MATCH_83
                BCS FCRW_NEXT$

                ; Match! Mark slot deleted ($E5), write sector, free cluster chain
                LDX .word0 FAT_DIR_OFF
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
                REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+26),X
                STA .word0 FAT_ENT_CLUS
                LDA .word0 FAT_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x30

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS FCRW_IOERR$

                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCS FCRW_IOERR$
                JSR .kbank FAT_FLUSH_WIN
                BCS FCRW_IOERR$
                INC .word0 SD_WILD_CNT
                REP #0x30

FCRW_NEXT$:     REP #0x20
                LDA .word0 FAT_DIR_OFF
                CLC
                ADC ##32
                TAX
                CPX ##512
                BNE FCRW_ENT$

                SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCS FCRW_SEC_END$
                BRL FCRW_SEC$
FCRW_SEC_END$:  CMP #0xFF
                BEQ FCRW_IOERR$
                BRA FCRW_DONE$

FCRW_DONE_16$:  SEP #0x30
FCRW_DONE$:     REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                LDA .word0 SD_WILD_CNT
                BNE FCRW_OK$
                JMP .kbank FCRM_NOTFND$
FCRW_OK$:       RTS

FCRW_IOERR$:    SEP #0x30
                REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                BRL FCRM_IOERR$


; ----------------------------------------------------------------------------
; FAT_CMD_MV: Rename or move <SRC_PATH> to <DST_PATH> (supports dir shorthand)
; ----------------------------------------------------------------------------
FAT_CMD_MV:     LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCMV_S1$
                JMP .kbank FCMV_MSG$
FCMV_S1$:       LDA .word0 SD_PATH_FLAGS
                AND #0x05               ; Reject "/" or "." / ".."
                BEQ FCMV_S2$
                JMP .kbank FCMV_BAD$
FCMV_S2$:       REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_SRC_CLUS
                SEP #0x20
                LDX #0
FCMV_SV_SRC$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_IN_NAME,X
                INX
                CPX #11
                BNE FCMV_SV_SRC$

                ; Advance past spaces/tabs to argument 2
                LDX .word0 SD_SAVY
                JSR .kbank SDC_SKIP_WS
                BNE FCMV_GOT_P2$
                JMP .kbank FCMV_BAD$
FCMV_GOT_P2$:   JSR .kbank SD_RESOLVE_PATH
                BCC FCMV_D1$
                JMP .kbank FCMV_MSG$
FCMV_D1$:       ; Check if DST is "/" or an existing directory -> move into it keeping SRC leaf name
                LDA .word0 SD_PATH_FLAGS
                AND #0x01
                BNE FCMV_DIR_SH$
                LDA .word0 SD_PATH_FLAGS
                AND #0x02
                BNE FCMV_DESC_D$
                ; Check if DST leaf exists as a directory
                JSR .kbank FAT_FIND_IN_PATH
                BCS FCMV_DST_NEW$       ; Not found -> new target filename
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE FCMV_DST_ISDIR$     ; Existing directory -> move inside it
                ; Check self-move (same dir + same 8.3 name) -> BADCMD (?)
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                CMP .word0 SD_PATH_CLUS
                SEP #0x20
                BNE FCMV_EX_JMP$
                LDX #0
FCMV_SM_L$:     LDA .word0 SD_IN_NAME,X
                CMP .word0 FAT_NAME_BUF,X
                BNE FCMV_EX_JMP$
                INX
                CPX #11
                BNE FCMV_SM_L$
                JMP .kbank FCMV_BAD$
FCMV_EX_JMP$:   JMP .kbank FCMV_EXISTS$ ; Existing regular file -> fail

FCMV_DESC_D$:   JSR .kbank SRP_DESCEND
                BCC FCMV_DIR_SH$
                JMP .kbank FCMV_MSG$
FCMV_DST_ISDIR$:
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 SD_PATH_CLUS
                SEP #0x20
FCMV_DIR_SH$:   ; Target is directory SD_PATH_CLUS, leaf name = SD_IN_NAME
                LDX #0
FCMV_CPY_SH$:   LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCMV_CPY_SH$
                BRA FCMV_CHK_D2$

FCMV_DST_NEW$:  LDA .word0 SD_PATH_FLAGS
                AND #0x04               ; Reject "." / ".." as new filename
                BEQ FCMV_CHK_D2$
                JMP .kbank FCMV_BAD$

FCMV_CHK_D2$:   REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_DST_CLUS
                SEP #0x20
                LDX #0
FCMV_SV_DST$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_OUT_NAME,X
                INX
                CPX #11
                BNE FCMV_SV_DST$

                ; Reject self-move (same parent cluster AND same 8.3 name)
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                CMP .word0 SD_DST_CLUS
                SEP #0x20
                BNE FCMV_CHK_DEX$
                LDX #0
FCMV_CHK_SAME$: LDA .word0 SD_IN_NAME,X
                CMP .word0 SD_OUT_NAME,X
                BNE FCMV_CHK_DEX$
                INX
                CPX #11
                BNE FCMV_CHK_SAME$
                JMP .kbank FCMV_BAD$

FCMV_CHK_DEX$:  ; Verify destination does not already exist in SD_DST_CLUS
                REP #0x20
                LDA .word0 SD_DST_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS FCMV_FIND_SRC$
                JMP .kbank FCMV_EXISTS$

FCMV_FIND_SRC$: ; Locate source entry in SD_SRC_CLUS
                LDX #0
FCMV_LD_SRC$:   LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCMV_LD_SRC$

                REP #0x20
                LDA .word0 SD_SRC_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCC FCMV_FND_SRC$
                JMP .kbank FCMV_NOTFND$

FCMV_FND_SRC$:  ; Same directory -> fast in-place 11-byte rename
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                CMP .word0 SD_DST_CLUS
                SEP #0x20
                BNE FCMV_XDIR$

                REP #0x30
                LDX .word0 FAT_DIR_OFF
                LDY ##0
                SEP #0x20
FCMV_CPY_N$:    LDA .word0 SD_OUT_NAME,Y
                STA .word0 FAT_DIR_SEC_BUF,X
                INX
                INY
                CPY ##11
                BNE FCMV_CPY_N$

                REP #0x20
                LDA .word0 FAT_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x30

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCC FCMV_REN_OK$
                JMP .kbank FCMV_IOERR$
FCMV_REN_OK$:   RTS

FCMV_XDIR$:     ; Cross-directory move: save source slot & metadata
                LDA .word0 FAT_ENT_ATTR
                STA .word0 SD_MV_ATTR
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 SD_MV_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 SD_MV_SIZE
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (SD_MV_SIZE+2)
                LDA .word0 FAT_DIR_LBA
                STA .word0 FAT_SAV_DIR_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (FAT_SAV_DIR_LBA+2)
                LDA .word0 FAT_DIR_OFF
                STA .word0 FAT_SAV_DIR_OFF
                SEP #0x20

                ; Create destination entry in SD_DST_CLUS
                LDX #0
FCMV_XD_N$:     LDA .word0 SD_OUT_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCMV_XD_N$

                LDA .word0 SD_MV_ATTR
                STA .word0 FAT_ENT_ATTR
                REP #0x20
                LDA .word0 SD_MV_CLUS
                STA .word0 FAT_ENT_CLUS
                LDA .word0 SD_MV_SIZE
                STA .word0 FAT_ENT_SIZE
                LDA .word0 (SD_MV_SIZE+2)
                STA .word0 (FAT_ENT_SIZE+2)
                LDA .word0 SD_DST_CLUS
                JSR .kbank FAT_CREATE_IN_A
                BCC FCMV_XD_DOT$
                JMP .kbank FCMV_IOERR$

FCMV_XD_DOT$:   ; If moved entry is a directory, update its ".." cluster -> SD_DST_CLUS
                LDA .word0 SD_MV_ATTR
                AND #0x10
                BEQ FCMV_XD_DEL$
                REP #0x20
                LDA .word0 SD_MV_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCS FCMV_IOERR$
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCS FCMV_IOERR$
                REP #0x20
                LDA .word0 SD_DST_CLUS
                STA .word0 (FAT_DIR_SEC_BUF+32+26)
                SEP #0x20
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS FCMV_IOERR$

FCMV_XD_DEL$:   ; Mark old source slot deleted ($E5)
                REP #0x20
                LDA .word0 FAT_SAV_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_SAV_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x20
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCS FCMV_IOERR$
                REP #0x30
                LDX .word0 FAT_SAV_DIR_OFF
                SEP #0x20
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
                SEP #0x30
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS FCMV_IOERR$
                RTS

FCMV_BAD$:      LDY #M_BADCMD-M_SDFILE
                BRA FCMV_MSG$
FCMV_NOTFND$:   LDY #M_NOTFOUND-M_SDFILE
                BRA FCMV_MSG$
FCMV_EXISTS$:   LDY #M_EXISTS-M_SDFILE
                BRA FCMV_MSG$
FCMV_IOERR$:    LDY #M_SDERR-M_SDFILE
FCMV_MSG$:      JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_CP: Copy file <SRC_PATH> <DST_PATH> (multi-cluster & dir-shorthand)
; ----------------------------------------------------------------------------
FAT_CMD_CP:     LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCCP_S1$
                JMP .kbank FCCP_MSG$
FCCP_S1$:       LDA .word0 SD_PATH_FLAGS
                AND #0x07               ; Reject "/", trailing '/', or "."/".."
                BEQ FCCP_S2$
                JMP .kbank FCCP_BAD$
FCCP_S2$:       REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_SRC_CLUS
                SEP #0x20
                LDX #0
FCCP_SV_SRC$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_IN_NAME,X
                INX
                CPX #11
                BNE FCCP_SV_SRC$

                LDX .word0 SD_SAVY
                JSR .kbank SDC_SKIP_WS
                BNE FCCP_GOT_P2$
                JMP .kbank FCCP_BAD$
FCCP_GOT_P2$:   JSR .kbank SD_RESOLVE_PATH
                BCC FCCP_D1$
                JMP .kbank FCCP_MSG$
FCCP_D1$:       LDA .word0 SD_PATH_FLAGS
                AND #0x01
                BNE FCCP_DIR_SH$
                LDA .word0 SD_PATH_FLAGS
                AND #0x02
                BNE FCCP_DESC_D$
                ; Check if DST exists as a directory -> copy inside it keeping SRC filename
                JSR .kbank FAT_FIND_IN_PATH
                BCS FCCP_DST_NEW$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCCP_DST_NEW$
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 SD_PATH_CLUS
                SEP #0x20
                BRA FCCP_DIR_SH$

FCCP_DESC_D$:   JSR .kbank SRP_DESCEND
                BCC FCCP_DIR_SH$
                JMP .kbank FCCP_MSG$
FCCP_DIR_SH$:   LDX #0
FCCP_CPY_SH$:   LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCCP_CPY_SH$
                BRA FCCP_SV_D$

FCCP_DST_NEW$:  LDA .word0 SD_PATH_FLAGS
                AND #0x04
                BEQ FCCP_SV_D$
                JMP .kbank FCCP_BAD$

FCCP_SV_D$:     REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_DST_CLUS
                SEP #0x20
                LDX #0
FCCP_SV_DST$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_OUT_NAME,X
                INX
                CPX #11
                BNE FCCP_SV_DST$

                ; Reject self-copy (same parent cluster AND same 8.3 name)
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                CMP .word0 SD_DST_CLUS
                SEP #0x20
                BNE FCCP_OPEN_SRC$
                LDX #0
FCCP_CHK_SAME$: LDA .word0 SD_IN_NAME,X
                CMP .word0 SD_OUT_NAME,X
                BNE FCCP_OPEN_SRC$
                INX
                CPX #11
                BNE FCCP_CHK_SAME$
                JMP .kbank FCCP_BAD$

FCCP_OPEN_SRC$: JSR .kbank SD_SELECT
                LDX #0
FCCP_LD_SRC$:   LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCCP_LD_SRC$

                REP #0x20
                LDA .word0 SD_SRC_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCC FCCP_SRC_FND$
                JMP .kbank FCCP_NOTFND_SEL$
FCCP_SRC_FND$:  LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCCP_SRC_REG$
                JMP .kbank FCCP_ISDIR_SEL$

FCCP_SRC_REG$:  REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_START_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 FAT_IN_REM
                STA .word0 SD_IN_LEN
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (FAT_IN_REM+2)
                PHA                             ; Preserve source size high word across dest lookup
                SEP #0x20

                LDX #0
FCCP_LD_DST$:   LDA .word0 SD_OUT_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCCP_LD_DST$

                REP #0x20
                LDA .word0 SD_DST_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS FCCP_ALLOC_1ST$

                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCCP_FREE_OLD$
                JMP .kbank FCCP_ISDIR_SEL$

FCCP_FREE_OLD$: REP #0x20
                LDA .word0 FAT_ENT_CLUS
                CMP ##2
                BCC FCCP_FREE_16$
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCS FCCP_IOERR_16$
                JSR .kbank FAT_FLUSH_WIN
                BCS FCCP_IOERR_16$
                BRA FCCP_ALLOC_1ST$
FCCP_FREE_16$:  SEP #0x20
                BRA FCCP_ALLOC_1ST$
FCCP_IOERR_16$: JMP .kbank FCCP_IOERR_SEL$

FCCP_ALLOC_1ST$:
                REP #0x20
                STZ .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCS FCCP_IOERR_16$

                REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_OUT_CUR_CLUS
                STZ .word0 SD_OUT_IDX
                SEP #0x20
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                STZ .word0 FAT_IN_SEC_IN_CLUS
                LDA #0x00
                STA .word0 SD_IN_IDX
                LDA #0x02
                STA .word0 (SD_IN_IDX+1)

FCCP_CPY_LOOP$: REP #0x20
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BNE FCCP_HAVE_BYTE$
                SEP #0x30
                JMP .kbank FCCP_FLUSH_TAIL$

FCCP_HAVE_BYTE$:
                REP #0x30
                LDX .word0 SD_IN_IDX
                CPX ##512
                BNE FCCP_RD_BUF$

                SEP #0x30
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BNE FCCP_RD_SEC$

                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCC FCCP_GET_OK$
                JMP .kbank FCCP_IOERR_SEL$
FCCP_GET_OK$:

                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##2
                BCC FCCP_IOERR_16$
                CMP .word0 FAT_MAX_CLUSTER
                BEQ FCCP_SET_INCL$
                BCS FCCP_IOERR_16$
FCCP_SET_INCL$: STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20

FCCP_RD_SEC$:   JSR .kbank FAT_READ_IN_CUR_SEC
                BCC FCCP_RD_SEC_OK$
                JMP .kbank FCCP_IOERR_SEL$
FCCP_RD_SEC_OK$:
                INC .word0 FAT_IN_SEC_IN_CLUS
                REP #0x30
                LDX ##0
                STX .word0 SD_IN_IDX

FCCP_RD_BUF$:   SEP #0x20
                LDA .word0 SD_IN_BUF,X
                PHA
                REP #0x30
                INX
                STX .word0 SD_IN_IDX
                LDY .word0 SD_OUT_IDX
                SEP #0x20
                PLA
                STA .word0 SD_OUT_BUF,Y

                REP #0x20
                INY
                STY .word0 SD_OUT_IDX
                LDA .word0 FAT_IN_REM
                BNE FCCP_DEC_REM$
                DEC .word0 (FAT_IN_REM+2)
FCCP_DEC_REM$:  DEC .word0 FAT_IN_REM
                CPY ##512
                BNE FCCP_NEXT_IT$

                STZ .word0 SD_OUT_IDX
                SEP #0x30
                JSR .kbank SD_FLUSH_STR_SECTOR
                BCC FCCP_FLUSH_OK$
                JMP .kbank FCCP_IOERR_SEL$
FCCP_FLUSH_OK$:
                JSR .kbank SD_SELECT
                JMP .kbank FCCP_CPY_LOOP$

FCCP_NEXT_IT$:  SEP #0x30
                JMP .kbank FCCP_CPY_LOOP$

FCCP_FLUSH_TAIL$:
                REP #0x30
                LDX .word0 SD_OUT_IDX
                BEQ FCCP_WRITE_DIR$
                SEP #0x20
FCCP_PAD_L$:    STZ .word0 SD_OUT_BUF,X
                INX
                CPX ##512
                BNE FCCP_PAD_L$
                SEP #0x30
                JSR .kbank FAT_WRITE_OUT_CUR_SEC
                BCS FCCP_IOERR_SEL$

FCCP_WRITE_DIR$:
                REP #0x20
                LDA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_ENT_CLUS
                LDA .word0 SD_IN_LEN
                STA .word0 FAT_ENT_SIZE
                PLA                             ; Restore source size high word (full 32-bit size)
                STA .word0 (FAT_ENT_SIZE+2)
                SEP #0x30
                LDA #0x20
                STA .word0 FAT_ENT_ATTR

                LDX #0
FCCP_LD_DIRN$:  LDA .word0 SD_OUT_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCCP_LD_DIRN$

                REP #0x20
                LDA .word0 SD_DST_CLUS
                JSR .kbank FAT_CREATE_IN_A
                BCS FCCP_IOERR_DIR$
                JSR .kbank SD_DESELECT
                RTS

FCCP_NOTFND_SEL$:
                JSR .kbank SD_DESELECT
                LDY #M_NOTFOUND-M_SDFILE
                BRA FCCP_MSG$
FCCP_ISDIR_SEL$:
                REP #0x20
                PLA
                SEP #0x20
                JSR .kbank SD_DESELECT
                LDY #M_ISDIR-M_SDFILE
                BRA FCCP_MSG$
FCCP_IOERR_SEL$:
                REP #0x20
                PLA
                SEP #0x20
FCCP_IOERR_DIR$:
                JSR .kbank SD_DESELECT
                LDY #M_SDERR-M_SDFILE
                BRA FCCP_MSG$
FCCP_BAD$:      LDY #M_BADCMD-M_SDFILE
FCCP_MSG$:      JSR .kbank KEP
                JSR .kbank CRLF
                RTS

SD_SAVE_DP:     PHA
                LDX #0
SDP_S$:         LDA dp:DST_PTR,X
                STA .word0 SD_DP_SAVE,X
                INX
                CPX #7
                BNE SDP_S$
                PLA
                RTS

SD_RESTORE_DP:  LDX #0
SDP_R$:         LDA .word0 SD_DP_SAVE,X
                STA dp:DST_PTR,X
                INX
                CPX #7
                BNE SDP_R$
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_PWD: Print current directory ("/" for root, "/XXXX" for subdir clus)
; ----------------------------------------------------------------------------
FAT_CMD_PWD:    SEP #0x30
                LDA .word0 FAT_CUR_DIR_CLUS
                ORA .word0 (FAT_CUR_DIR_CLUS+1)
                BNE FCPWD_WALK$
                LDA #'/'
                JSL OUTPUT_ENTRY
                JSR .kbank CRLF
                RTS

FCPWD_WALK$:    REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C ; Preserve caller CWD
                SEP #0x20

                LDX #79
                STZ .word0 SD_CMD_BUF,X ; Build path backwards in SD_CMD_BUF
                STX .word0 SD_SAVX      ; Write cursor (points to start of path)

FCPWD_UP$:      REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                BNE FCPWD_MORE$
                JMP .kbank FCPWD_PRINT$ ; Reached root
FCPWD_MORE$:    STA .word0 SD_SRC_CLUS  ; Child cluster to locate in parent
                SEP #0x20

                ; Read sector 0 of current dir -> entry 1 ("..") cluster at +58
                JSR .kbank FAT_DIR_FIRST_SEC
                BCC FCPWD_GOT0$
                JMP .kbank FCPWD_ERR$
FCPWD_GOT0$:    REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+58)
                STA .word0 FAT_CUR_DIR_CLUS ; Ascend to parent dir
                SEP #0x20

                ; Scan parent directory for entry whose start cluster == SD_SRC_CLUS
                JSR .kbank FAT_DIR_FIRST_SEC
                BCC FCPWD_SEC$
                JMP .kbank FCPWD_ERR$
FCPWD_SEC$:     REP #0x10
                LDX ##0
FCPWD_ENT$:     STX .word0 FAT_DIR_OFF
                LDA .word0 FAT_DIR_SEC_BUF,X
                BEQ FCPWD_NF16$
                CMP #0xE5
                BEQ FCPWD_NXT$
                CMP #'.'
                BEQ FCPWD_NXT$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x10
                BEQ FCPWD_NXT$
                REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+26),X
                CMP .word0 SD_SRC_CLUS
                SEP #0x20
                BEQ FCPWD_FOUND$
FCPWD_NXT$:     REP #0x20
                LDA .word0 FAT_DIR_OFF
                CLC
                ADC ##32
                TAX
                SEP #0x20
                CPX ##512
                BNE FCPWD_ENT$
                SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCC FCPWD_SEC$
                BRA FCPWD_ERR$

FCPWD_FOUND$:   JSR .kbank STC_FORMAT_CAND ; Formats dir name as "NAME/\0" in SD_TAB_CAND
                SEP #0x30
                ; Find length before trailing '/'
                LDY #0
FCPWD_LEN$:     LDA .word0 SD_TAB_CAND,Y
                BEQ FCPWD_CPY$
                CMP #'/'
                BEQ FCPWD_CPY$
                INY
                BRA FCPWD_LEN$
FCPWD_CPY$:     LDX .word0 SD_SAVX
FCPWD_CPY_L$:   CPY #0
                BEQ FCPWD_SL$
                DEY
                CPX #1
                BCC FCPWD_SL$
                DEX
                LDA .word0 SD_TAB_CAND,Y
                STA .word0 SD_CMD_BUF,X
                BRA FCPWD_CPY_L$
FCPWD_SL$:      CPX #0
                BEQ FCPWD_SAVX$
                DEX
                LDA #'/'
                STA .word0 SD_CMD_BUF,X
FCPWD_SAVX$:    STX .word0 SD_SAVX
                JMP .kbank FCPWD_UP$

FCPWD_NF16$:    SEP #0x30
FCPWD_ERR$:     SEP #0x30
                LDA #'/'
                JSL OUTPUT_ENTRY
                BRA FCPWD_EXIT$

FCPWD_PRINT$:   SEP #0x30
                LDX .word0 SD_SAVX
FCPWD_PR_L$:    LDA .word0 SD_CMD_BUF,X
                BEQ FCPWD_EXIT$
                JSL OUTPUT_ENTRY
                INX
                BRA FCPWD_PR_L$

FCPWD_EXIT$:    REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank SD_DESELECT
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_CAT: Print a regular file's contents to console (multi-cluster safe)
; ----------------------------------------------------------------------------
FAT_CMD_CAT:    LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCCAT_P1$
                JMP .kbank FCCAT_MSG$
FCCAT_P1$:      LDA .word0 SD_PATH_FLAGS
                AND #0x0F
                BNE FCCAT_BAD_JMP$
                JSR .kbank FAT_FIND_IN_PATH
                BCC FCCAT_FND$
                JMP .kbank FCCAT_NOTFND$
FCCAT_FND$:     LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCCAT_REG$
FCCAT_BAD_JMP$: JMP .kbank FCCAT_BAD$

FCCAT_REG$:     REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (FAT_IN_REM+2)
                SEP #0x20
                STZ .word0 FAT_IN_SEC_IN_CLUS

FCCAT_SEC_L$:   REP #0x20
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                SEP #0x20
                BEQ FCCAT_EOF$

                JSR .kbank FAT_READ_IN_CUR_SEC
                BCC FCCAT_RD_OK$
                JMP .kbank FCCAT_IOERR$
FCCAT_RD_OK$:   REP #0x30
                LDX ##0
FCCAT_BYT_L$:   LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BEQ FCCAT_EOF_16$
                SEP #0x20
                LDA .word0 SD_IN_BUF,X
                PHX
                SEP #0x10
                JSL OUTPUT_ENTRY
                REP #0x10
                PLX
                REP #0x20
                LDA .word0 FAT_IN_REM
                SEC
                SBC ##1
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_IN_REM+2)
                SBC ##0
                STA .word0 (FAT_IN_REM+2)
                INX
                CPX ##512
                BNE FCCAT_BYT_L$

                SEP #0x30
                INC .word0 FAT_IN_SEC_IN_CLUS
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BNE FCCAT_SEC_L$
                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCS FCCAT_IOERR$
                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##0xFFF8
                BCS FCCAT_EOF_16$
                STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20
                JMP .kbank FCCAT_SEC_L$

FCCAT_EOF_16$:  SEP #0x30
FCCAT_EOF$:     JSR .kbank CRLF
                RTS
FCCAT_BAD$:     LDY #M_BADCMD-M_SDFILE
                BRA FCCAT_MSG$
FCCAT_NOTFND$:  LDY #M_NOTFOUND-M_SDFILE
                BRA FCCAT_MSG$
FCCAT_IOERR$:   LDY #M_SDERR-M_SDFILE
FCCAT_MSG$:     JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_HEX: 16-byte-per-line hex dump of a regular file (multi-cluster safe)
; ----------------------------------------------------------------------------
FAT_CMD_HEX:    LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCHEX_P1$
                JMP .kbank FCHEX_MSG$
FCHEX_P1$:      LDA .word0 SD_PATH_FLAGS
                AND #0x0F
                BNE FCHEX_BAD_JMP$
                JSR .kbank FAT_FIND_IN_PATH
                BCC FCHEX_FND$
                JMP .kbank FCHEX_NOTFND$
FCHEX_FND$:     LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCHEX_REG$
FCHEX_BAD_JMP$: JMP .kbank FCHEX_BAD$

FCHEX_REG$:     REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (FAT_IN_REM+2)
                STZ .word0 SD_OUT_IDX           ; 16-bit byte offset counter
                SEP #0x20
                STZ .word0 FAT_IN_SEC_IN_CLUS

FCHEX_SEC_L$:   REP #0x20
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                SEP #0x20
                BNE FCHEX_HAS_REM$
                JMP .kbank FCHEX_EOF$
FCHEX_HAS_REM$:

                JSR .kbank FAT_READ_IN_CUR_SEC
                BCC FCHEX_RD_OK$
                JMP .kbank FCHEX_IOERR$
FCHEX_RD_OK$:   REP #0x30
                LDX ##0
FCHEX_BYT_L$:   LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BNE FCHEX_BYT_OK$
                JMP .kbank FCHEX_EOF_16$
FCHEX_BYT_OK$:
                SEP #0x20
                LDA .word0 SD_OUT_IDX
                AND #0x0F
                BNE FCHEX_NO_HDR$
                PHX
                SEP #0x10
                LDA .word0 (SD_OUT_IDX+1)
                JSR .kbank NUMA
                LDA .word0 SD_OUT_IDX
                JSR .kbank NUMA
                LDA #':'
                JSL OUTPUT_ENTRY
                LDA #' '
                JSL OUTPUT_ENTRY
                REP #0x10
                PLX
FCHEX_NO_HDR$:  LDA .word0 SD_IN_BUF,X
                PHX
                SEP #0x10
                PHA
                LDA .word0 SD_OUT_IDX
                AND #0x0F
                TAY
                PLA
                STA .word0 SD_OUT_BUF,Y         ; Stash byte for ASCII column
                JSR .kbank NUMA
                LDA #' '
                JSL OUTPUT_ENTRY
                REP #0x10
                PLX
                REP #0x20
                INC .word0 SD_OUT_IDX
                LDA .word0 FAT_IN_REM
                SEC
                SBC ##1
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_IN_REM+2)
                SBC ##0
                STA .word0 (FAT_IN_REM+2)
                SEP #0x20
                LDA .word0 SD_OUT_IDX
                AND #0x0F
                BNE FCHEX_NO_NL$
                PHX
                SEP #0x10
                LDA #16
                JSR .kbank FCHEX_PRT_ASC
                REP #0x10
                PLX
FCHEX_NO_NL$:   REP #0x20
                INX
                CPX ##512
                BEQ FCHEX_SEC_DN$
                JMP .kbank FCHEX_BYT_L$
FCHEX_SEC_DN$:

                SEP #0x30
                INC .word0 FAT_IN_SEC_IN_CLUS
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BEQ FCHEX_NXT_C$
                JMP .kbank FCHEX_SEC_L$
FCHEX_NXT_C$:
                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCS FCHEX_IOERR$
                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##0xFFF8
                BCS FCHEX_EOF_16$
                STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20
                JMP .kbank FCHEX_SEC_L$

FCHEX_EOF_16$:  SEP #0x30
FCHEX_EOF$:     LDA .word0 SD_OUT_IDX
                AND #0x0F
                BEQ FCHEX_DONE$
                PHA                             ; Save partial line count (1..15)
                EOR #0xFF
                SEC
                ADC #16                         ; A = 16 - count
                TAX
FCHEX_PAD$:     LDA #' '
                JSL OUTPUT_ENTRY
                LDA #' '
                JSL OUTPUT_ENTRY
                LDA #' '
                JSL OUTPUT_ENTRY
                DEX
                BNE FCHEX_PAD$
                PLA
                JSR .kbank FCHEX_PRT_ASC
FCHEX_DONE$:    RTS
FCHEX_BAD$:     LDY #M_BADCMD-M_SDFILE
                BRA FCHEX_MSG$
FCHEX_NOTFND$:  LDY #M_NOTFOUND-M_SDFILE
                BRA FCHEX_MSG$
FCHEX_IOERR$:   LDY #M_SDERR-M_SDFILE
FCHEX_MSG$:     JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; Helper: Print " |<ASCII>|" + CRLF for A bytes (1..16) in SD_OUT_BUF
FCHEX_PRT_ASC:  TAX
                LDA #' '
                JSL OUTPUT_ENTRY
                LDA #'|'
                JSL OUTPUT_ENTRY
                LDY #0
FCHEX_ASC_L$:   LDA .word0 SD_OUT_BUF,Y
                CMP #0x20
                BCC FCHEX_DOT$
                CMP #0x7F
                BCC FCHEX_OUT$
FCHEX_DOT$:     LDA #'.'
FCHEX_OUT$:     JSL OUTPUT_ENTRY
                INY
                DEX
                BNE FCHEX_ASC_L$
                LDA #'|'
                JSL OUTPUT_ENTRY
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_RUN: Load a Foenix/Calypsi .PGZ executable into 24-bit RAM and run
;              Supports 'Z' (24-bit addr/size) and 'z' (32-bit addr/size).
;              Auto-tries ".PGZ" extension if exact filename is not found and
;              no extension was explicitly specified.
; ----------------------------------------------------------------------------
FAT_CMD_RUN:    LDX .word0 SD_SAVY
                STX .word0 SD_RUN_ARGOFF        ; Save argv[0] offset before SD_RESOLVE_PATH
                JSR .kbank SD_RESOLVE_PATH
                BCC FCRUN_P1$
                JMP .kbank FCRUN_MSG$
FCRUN_P1$:      LDA .word0 SD_PATH_FLAGS
                AND #0x0F               ; Reject "/", trailing '/', "."/"..", or wildcards
                BEQ FCRUN_FIND$
                JMP .kbank FCRUN_BAD$

FCRUN_FIND$:    JSR .kbank FAT_FIND_IN_PATH
                BCS FCRUN_TRY_EXT$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10                       ; Skip directories; continue searching (.PGZ / /BIN)
                BNE FCRUN_TRY_EXT$
                JMP .kbank FCRUN_FND$
FCRUN_TRY_EXT$:

                ; If extension in FAT_NAME_BUF[8..10] is blank ("   "), retry with "PGZ"
                LDA .word0 (FAT_NAME_BUF+8)
                CMP #' '
                BNE FCRUN_TRY_BIN$
                LDA #'P'
                STA .word0 (FAT_NAME_BUF+8)
                LDA #'G'
                STA .word0 (FAT_NAME_BUF+9)
                LDA #'Z'
                STA .word0 (FAT_NAME_BUF+10)
                JSR .kbank FAT_FIND_IN_PATH
                BCS FCRUN_TRY_BIN$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10                       ; Skip directories; continue to /BIN fallback
                BNE FCRUN_TRY_BIN$
                JMP .kbank FCRUN_FND$

FCRUN_TRY_BIN$: ; /BIN fallback only for bare filenames (no '/' or '\' in argv[0])
                LDX .word0 SD_RUN_ARGOFF
FCRUN_CHK_SL$:  LDA .word0 SD_CMD_BUF,X
                BEQ FCRUN_DO_BIN$
                JSR .kbank SDC_IS_WS
                BCS FCRUN_DO_BIN$
                CMP #'/'
                BEQ FCRUN_NOTFND_J$
                CMP #0x5C
                BEQ FCRUN_NOTFND_J$
                INX
                BRA FCRUN_CHK_SL$

FCRUN_DO_BIN$:  ; Save FAT_NAME_BUF[0..10] on stack while looking up /BIN in root
                LDX #0
FCRUN_PUSH_N$:  LDA .word0 FAT_NAME_BUF,X
                PHA
                INX
                CPX #11
                BNE FCRUN_PUSH_N$

                ; Look up "BIN        " in root directory (cluster 0)
                REP #0x20
                STZ .word0 SD_PATH_CLUS
                SEP #0x20
                LDA #'B'
                STA .word0 FAT_NAME_BUF
                LDA #'I'
                STA .word0 (FAT_NAME_BUF+1)
                LDA #'N'
                STA .word0 (FAT_NAME_BUF+2)
                LDX #3
                LDA #' '
FCRUN_PAD_BIN$: STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCRUN_PAD_BIN$

                JSR .kbank FAT_FIND_IN_PATH
                LDA #0
                ROL A                           ; A = 1 if Carry Set (/BIN not found), 0 if found
                STA .word0 TMP_X

                ; Restore FAT_NAME_BUF[10..0] from stack
                LDX #10
FCRUN_POP_N$:   PLA
                STA .word0 FAT_NAME_BUF,X
                DEX
                BPL FCRUN_POP_N$

                LDA .word0 TMP_X
                BNE FCRUN_INS_OS_J$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10                       ; Must be a directory
                BEQ FCRUN_INS_OS_J$

                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 SD_PATH_CLUS
                SEP #0x20
                JSR .kbank FAT_FIND_IN_PATH
                BCS FCRUN_INS_OS_J$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10                       ; Skip directories in /BIN
                BEQ FCRUN_FND$
FCRUN_INS_OS_J$:JMP .kbank FCRUN_INS_OS$
FCRUN_NOTFND_J$:JMP .kbank FCRUN_NOTFND$

FCRUN_FND$:     ; Reject directories ($10)
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCRUN_CHK_SZ$
                JMP .kbank FCRUN_ISDIR$

FCRUN_CHK_SZ$:  ; Minimum valid PGZ is 7 bytes ('Z' + 3B addr + 3B zero len)
                REP #0x20
                LDA .word0 (FAT_ENT_SIZE+2)
                BNE FCRUN_OPEN_OK$
                LDA .word0 FAT_ENT_SIZE
                CMP ##7
                BCS FCRUN_OPEN_OK$
                SEP #0x20
                JMP .kbank FCRUN_BADPGZ$

FCRUN_OPEN_OK$: LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_START_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (FAT_IN_REM+2)
                LDA ##512               ; Force sector read on first PGZ_GET_BYTE
                STA .word0 SD_IN_IDX
                SEP #0x20
                STZ .word0 FAT_IN_SEC_IN_CLUS

                ; --- 1. Read & Verify PGZ Magic Byte ('Z' = $5A or 'z' = $7A) ---
                JSR .kbank PGZ_GET_BYTE
                BCS FCRUN_RD_ERR$
                CMP #'Z'
                BEQ FCRUN_MAGIC_OK$
                CMP #'z'
                BEQ FCRUN_MAGIC_OK$
                JMP .kbank FCRUN_BADPGZ$

FCRUN_RD_ERR$:  CMP #0xFF               ; $FF = SD I/O error, $00 = premature EOF
                BEQ FCRUN_IOERR_J$
                JMP .kbank FCRUN_BADPGZ$
FCRUN_IOERR_J$: JMP .kbank FCRUN_IOERR$

FCRUN_MAGIC_OK$:
                STA .word0 SD_PGZ_FMT

                ; --- 2. Read Segment Headers & Load Payload Chunks ---
FCRUN_SEG_LOOP$:
                ; Read 24-bit or 32-bit target address into SD_PGZ_ADDR[0..3]
                LDY #0
                JSR .kbank PGZ_READ_HDR_VAL
                BCS FCRUN_RD_ERR$

                ; Read 24-bit or 32-bit segment length into SD_PGZ_LEN[0..3]
                LDY #4
                JSR .kbank PGZ_READ_HDR_VAL
                BCS FCRUN_RD_ERR$

                ; Reject 32-bit addresses or lengths >= 16 MB (high byte != 0)
                LDA .word0 (SD_PGZ_ADDR+3)
                ORA .word0 (SD_PGZ_LEN+3)
                BEQ FCRUN_24B_OK$
                JMP .kbank FCRUN_PROT$
FCRUN_24B_OK$:

                ; Check if segment length == 0 -> terminating start-address record
                LDA .word0 SD_PGZ_LEN
                ORA .word0 (SD_PGZ_LEN+1)
                ORA .word0 (SD_PGZ_LEN+2)
                BNE FCRUN_HAS_LEN$
                BRL FCRUN_LAUNCH$
FCRUN_HAS_LEN$:

                ; --- 3. Memory Protection Check for [ADDR .. ADDR + LEN - 1] ---
                JSR .kbank PGZ_VALIDATE_RANGE
                BCC FCRUN_RANGE_OK$
                JMP .kbank FCRUN_PROT$
FCRUN_RANGE_OK$:

                ; Ensure Direct Page = $0000 so dp:SRC_PTR points to ZP $00F6..$00F7
                REP #0x20
                LDA ##0x0000
                TCD
                SEP #0x20

                ; --- 4. Bulk Sector-Slice MVN Copy Into SD_PGZ_ADDR[0..2] ---
FCRUN_CHUNK_L$: REP #0x30
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BNE FCRUN_CHK_BUF$
                SEP #0x30
                LDA #0x00               ; Premature EOF -> $00
                BRL FCRUN_RD_ERR$

FCRUN_CHK_BUF$: LDA .word0 SD_IN_IDX
                CMP ##512
                BCC FCRUN_CALC_SZ$
                SEP #0x30
                JSR .kbank PGZ_REFILL_SEC
                BCC FCRUN_REFILL_OK$
                BRL FCRUN_RD_ERR$
FCRUN_REFILL_OK$:
                REP #0x30

FCRUN_CALC_SZ$: ; chunk = 512 - SD_IN_IDX (1..512 bytes remaining in sector buffer)
                LDA ##512
                SEC
                SBC .word0 SD_IN_IDX
                STA dp:SRC_PTR

                ; Clamp chunk to FAT_IN_REM if high 16 bits == 0
                LDA .word0 (FAT_IN_REM+2)
                BNE FCRUN_CLAMP_LN$
                LDA .word0 FAT_IN_REM
                CMP dp:SRC_PTR
                BCS FCRUN_CLAMP_LN$
                STA dp:SRC_PTR

FCRUN_CLAMP_LN$:
                ; Clamp chunk to SD_PGZ_LEN if bank byte == 0
                LDA .word0 (SD_PGZ_LEN+2)
                AND ##0x00FF
                BNE FCRUN_CLAMP_BK$
                LDA .word0 SD_PGZ_LEN
                CMP dp:SRC_PTR
                BCS FCRUN_CLAMP_BK$
                STA dp:SRC_PTR

FCRUN_CLAMP_BK$:
                ; Clamp chunk at 64 KB destination bank boundary (0 - SD_PGZ_ADDR[0..1])
                LDA ##0x0000
                SEC
                SBC .word0 SD_PGZ_ADDR
                BEQ FCRUN_DO_MVN$       ; Offset $0000 has full 64 KB available
                CMP dp:SRC_PTR
                BCS FCRUN_DO_MVN$
                STA dp:SRC_PTR

FCRUN_DO_MVN$:  ; Mask IRQs while executing 16-bit MVN trampoline on stack
                PHP
                SEI

                ; Build 4-byte stack trampoline: MVN dst_bank, #$1F ($54 dst $1F) ; RTL ($6B)
                SEP #0x30
                LDA #0x6B               ; RTL
                PHA
                LDA #0x1F               ; Source bank = $1F (SD_IN_BUF)
                PHA
                LDA .word0 (SD_PGZ_ADDR+2) ; Destination bank
                PHA
                LDA #0x54               ; MVN opcode
                PHA

                REP #0x30
                TSC
                TAX                     ; X = trampoline_addr - 1 (in Bank $00)

                ; Push return frame for RTL (FCRUN_MVN_RET$ - 1 in PBR $20)
                SEP #0x20
                PHK
                REP #0x20
                PER FCRUN_MVN_RET$-1

                ; Push target trampoline frame ($00:X) and enter via RTL
                SEP #0x20
                LDA #0x00
                PHA
                REP #0x20
                TXA
                PHA

                ; Set MVN operands: A = chunk - 1, X = SD_IN_BUF + SD_IN_IDX, Y = dst_off
                LDA ##.word0 SD_IN_BUF
                CLC
                ADC .word0 SD_IN_IDX
                TAX
                LDY .word0 SD_PGZ_ADDR
                LDA dp:SRC_PTR
                DEC A
                RTL

FCRUN_MVN_RET$: SEP #0x20
                LDA #0x1F               ; Restore DBR = $1F (MVN set DBR = dst_bank)
                PHA
                PLB
                REP #0x30
                PLA                     ; Pop 4-byte stack trampoline
                PLA
                PLP                     ; Restore I flag and M=0, X=0

                ; Advance SD_IN_IDX += chunk
                LDA .word0 SD_IN_IDX
                CLC
                ADC dp:SRC_PTR
                STA .word0 SD_IN_IDX

                ; Advance 24-bit SD_PGZ_ADDR += chunk
                LDA .word0 SD_PGZ_ADDR
                CLC
                ADC dp:SRC_PTR
                STA .word0 SD_PGZ_ADDR
                BCC FCRUN_SUB_REM$
                SEP #0x20
                INC .word0 (SD_PGZ_ADDR+2)
                REP #0x20

FCRUN_SUB_REM$: ; Subtract chunk from 32-bit FAT_IN_REM
                LDA .word0 FAT_IN_REM
                SEC
                SBC dp:SRC_PTR
                STA .word0 FAT_IN_REM
                BCS FCRUN_SUB_LEN$
                DEC .word0 (FAT_IN_REM+2)

FCRUN_SUB_LEN$: ; Subtract chunk from 24-bit SD_PGZ_LEN
                LDA .word0 SD_PGZ_LEN
                SEC
                SBC dp:SRC_PTR
                STA .word0 SD_PGZ_LEN
                BCS FCRUN_CHK_MORE$
                SEP #0x20
                DEC .word0 (SD_PGZ_LEN+2)
                REP #0x20

FCRUN_CHK_MORE$:
                LDA .word0 (SD_PGZ_LEN+2)
                AND ##0x00FF
                ORA .word0 SD_PGZ_LEN
                SEP #0x30
                BEQ FCRUN_SEG_DONE$
                BRL FCRUN_CHUNK_L$
FCRUN_SEG_DONE$:
                BRL FCRUN_SEG_LOOP$

                ; --- 5. Validate Entry Address & Transfer Control ---
FCRUN_LAUNCH$:  ; Entry point in SD_PGZ_ADDR[0..2] must not be 0 or in Bank $1F
                LDA .word0 SD_PGZ_ADDR
                ORA .word0 (SD_PGZ_ADDR+1)
                ORA .word0 (SD_PGZ_ADDR+2)
                BNE FCRUN_ENT_NZ$
                JMP .kbank FCRUN_BADPGZ$
FCRUN_ENT_NZ$:  LDA .word0 (SD_PGZ_ADDR+2)
                CMP #0x1F
                BNE FCRUN_GO$
                JMP .kbank FCRUN_PROT$

FCRUN_GO$:      ; Shift command line from SD_CMD_BUF[SD_RUN_ARGOFF..] to SD_CMD_BUF[0..]
                ; so the launched PGZ receives "<prog> <args...>\0" at SD_CMD_BUF[0]
                LDX .word0 SD_RUN_ARGOFF
                LDY #0
FCRUN_CPY_ARG$: LDA .word0 SD_CMD_BUF,X
                STA .word0 SD_CMD_BUF,Y
                BEQ FCRUN_ARG_DN$
                INX
                INY
                CPY #79
                BCC FCRUN_CPY_ARG$
                LDA #0
                STA .word0 SD_CMD_BUF,Y
FCRUN_ARG_DN$:
                ; Release SD SPI bus and restore Monitor/BASIC ZP slots BEFORE launch
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP

                REP #0x30
                TSX
                STX .word0 SD_RUN_SP
                TDC
                STA .word0 SD_RUN_DP

                ; Push 24-bit JSL return frame (FCRUN_RET$ - 1), then push
                ; (SD_PGZ_ADDR - 1) and RTL to jump to 24-bit entry without ZP clobber
                SEP #0x20
                PHK                             ; Push SD-DOS Program Bank (PBR)
                REP #0x20
                PER FCRUN_RET$-1                ; Push 16-bit return PC - 1

                LDA .word0 SD_PGZ_ADDR
                DEC A
                TAX                             ; X = (entry_offset - 1) & $FFFF (RTL wraps 16-bit PC within PBR)
                SEP #0x20
                LDA .word0 (SD_PGZ_ADDR+2)      ; Target PBR (65816 RTL increments 16-bit PC without bank carry)
                PHA                             ; Push target PBR
                PHX                             ; Push target PC - 1 (16-bit X)
                RTL                             ; Enter 24-bit PGZ start address!

FCRUN_RET$:     ; --- 6. Clean Return From User Program ---
                CLC
                XCE                             ; Guarantee native mode (E=0)
                SEP #0x30                       ; 8-bit A, X, Y
                TAX                             ; Save 8-bit exit code from user program
                LDA #.byte2 FAT_DIR_SEC_BUF     ; Restore DBR = $1F
                PHA
                PLB
                STX .word0 SD_RUN_EXIT          ; Store exit code in Bank $1F
                REP #0x30
                LDA .word0 SD_RUN_DP            ; Restore SD-DOS Direct Page
                TCD
                LDX .word0 SD_RUN_SP            ; Restore SD-DOS Hardware Stack Pointer
                TXS
                SEP #0x30
                STZ .word0 SD_ACTIVE_FD         ; Restore primary slot 0 for SD-DOS shell
                JSR .kbank SD_SYNC_IN_SLOT
                JSR .kbank SD_SYNC_OUT_SLOT
                JSR .kbank SD_SAVE_DP           ; Re-capture ZP workspace for SD-DOS shell
                JSR .kbank SD_DESELECT          ; Ensure SD card CS is de-asserted
                LDA .word0 SD_RUN_EXIT
                BEQ FCRUN_OK_RET$
                LDY #M_EXIT-M_SDFILE
                JSR .kbank KEP
                LDA .word0 SD_RUN_EXIT
                JSR .kbank FCRUN_PRT_U8$
                JSR .kbank CRLF
FCRUN_OK_RET$:  RTS

; Print 8-bit unsigned A (0..255) in decimal without leading zeroes
FCRUN_PRT_U8$:  LDY #0                          ; Y = non-zero once a digit is printed
                LDX #0                          ; Hundreds
FPU8_100$:      CMP #100
                BCC FPU8_100_DN$
                SBC #100
                INX
                BRA FPU8_100$
FPU8_100_DN$:   PHA
                TXA
                BEQ FPU8_TENS$
                INY
                ORA #'0'
                JSL OUTPUT_ENTRY
FPU8_TENS$:     PLA
                LDX #0                          ; Tens
FPU8_10$:       CMP #10
                BCC FPU8_10_DN$
                SBC #10
                INX
                BRA FPU8_10$
FPU8_10_DN$:    PHA
                TXA
                BNE FPU8_TENS_P$
                CPY #0
                BEQ FPU8_ONES$
FPU8_TENS_P$:   ORA #'0'
                JSL OUTPUT_ENTRY
FPU8_ONES$:     PLA
                ORA #'0'
                JSL OUTPUT_ENTRY
                RTS

FCRUN_BAD$:     LDY #M_BADCMD-M_SDFILE
                BRA FCRUN_MSG$
FCRUN_NOTFND$:  LDY #M_NOTFOUND-M_SDFILE
                BRA FCRUN_MSG$
FCRUN_INS_OS$:  SEP #0x30
                PHX
                LDX #0
FCIOS_L$:       LDA long:M_INSERT_OS,X
                PHA
                AND #0x7F
                JSL OUTPUT_ENTRY
                INX
                PLA
                BPL FCIOS_L$
                PLX
                JSR .kbank CRLF
                RTS
FCRUN_ISDIR$:   LDY #M_ISDIR-M_SDFILE
                BRA FCRUN_MSG$
FCRUN_PROT$:    LDY #M_PROT_ERR-M_SDFILE
                BRA FCRUN_MSG$
FCRUN_BADPGZ$:  LDY #M_BADPGZ-M_SDFILE
                BRA FCRUN_MSG$
FCRUN_IOERR$:   LDY #M_SDERR-M_SDFILE
FCRUN_MSG$:     JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; PGZ_READ_HDR_VAL: Read 3 bytes ('Z') or 4 bytes ('z') into SD_PGZ_ADDR,Y
; INPUT:  Y = 0 (writes SD_PGZ_ADDR[0..3]) or Y = 4 (writes SD_PGZ_LEN[0..3])
; OUTPUT: Carry Clear = OK, Carry Set = EOF (A=0) or I/O Error (A=$FF)
; ----------------------------------------------------------------------------
PGZ_READ_HDR_VAL:
                LDA #0
                STA .word0 (SD_PGZ_ADDR+3),Y
                JSR .kbank PGZ_GET_BYTE
                BCS PRHV_ERR$
                STA .word0 SD_PGZ_ADDR,Y
                JSR .kbank PGZ_GET_BYTE
                BCS PRHV_ERR$
                STA .word0 (SD_PGZ_ADDR+1),Y
                JSR .kbank PGZ_GET_BYTE
                BCS PRHV_ERR$
                STA .word0 (SD_PGZ_ADDR+2),Y
                LDA .word0 SD_PGZ_FMT
                CMP #'z'
                BNE PRHV_OK$
                JSR .kbank PGZ_GET_BYTE
                BCS PRHV_ERR$
                STA .word0 (SD_PGZ_ADDR+3),Y
PRHV_OK$:       CLC
PRHV_ERR$:      RTS

; ----------------------------------------------------------------------------
; PGZ_VALIDATE_RANGE: Ensure [SD_PGZ_ADDR .. SD_PGZ_ADDR + SD_PGZ_LEN - 1]
;                     only touches legal user SRAM:
;                     - Bank $00: $00:0200 .. $00:9FFF (protects ZP/Stack & IO/ROM)
;                     - Banks $01 .. $1E: full 64 KB each ($01:0000 .. $1E:FFFF)
;                     - Rejects Banks >= $1F ($1F = SD-DOS BSS, $20+ = ROM/Flash)
; OUTPUT: Carry Clear = Safe, Carry Set = Protected memory violation
; ----------------------------------------------------------------------------
PGZ_VALIDATE_RANGE:
                LDA .word0 (SD_PGZ_ADDR+2)
                CMP #0x1F
                BCS PVR_FAIL$                   ; Reject start bank >= $1F
                BNE PVR_CALC_END$               ; Start bank $01..$1E -> start is OK

                ; Start is in Bank $00 -> require $0200 <= addr <= $9FFF
                LDA .word0 (SD_PGZ_ADDR+1)
                CMP #0x02
                BCC PVR_FAIL$                   ; Protect $00:0000-$00:01FF (ZP + Monitor/SD stack)
                CMP #0xA0
                BCS PVR_FAIL$                   ; Protect $00:A000-$00:FFFF (I/O + Monitor + ROM)

PVR_CALC_END$:  ; Compute inclusive 24-bit end = SD_PGZ_ADDR + SD_PGZ_LEN - 1
                REP #0x20
                LDA .word0 SD_PGZ_ADDR
                CLC
                ADC .word0 SD_PGZ_LEN
                STA .word0 TMP_MUL
                SEP #0x20
                LDA .word0 (SD_PGZ_ADDR+2)
                ADC .word0 (SD_PGZ_LEN+2)
                BCS PVR_FAIL$                   ; 24-bit overflow past $FFFFFF
                STA .word0 TMP_X

                REP #0x20
                LDA .word0 TMP_MUL
                BNE PVR_SUB1_LO$
                SEP #0x20
                DEC .word0 TMP_X
                REP #0x20
PVR_SUB1_LO$:   DEC .word0 TMP_MUL
                SEP #0x20

                ; Validate inclusive end bank <= $1E
                LDA .word0 TMP_X
                CMP #0x1F
                BCS PVR_FAIL$                   ; Spilled into Bank $1F (SD-DOS BSS) or higher

                ; If segment starts in Bank $00, it must NOT cross $00:A000
                LDA .word0 (SD_PGZ_ADDR+2)
                BNE PVR_OK$
                LDA .word0 TMP_X
                BNE PVR_FAIL$                   ; Started in Bank $00 and wrapped into Bank $01+
                LDA .word0 (TMP_MUL+1)
                CMP #0xA0
                BCS PVR_FAIL$                   ; Ended in $00:A000-$00:FFFF

PVR_OK$:        CLC
                RTS
PVR_FAIL$:      SEC
                RTS

; ----------------------------------------------------------------------------
; PGZ_GET_BYTE: Binary-safe buffered byte reader for FAT_CMD_RUN
;               Uses FAT_IN_REM (32-bit), FAT_IN_CUR_CLUS, SD_IN_BUF, SD_IN_IDX.
;               Preserves Y; assumes CS is asserted and DBR = $1F.
; OUTPUT: Carry Clear = A holds byte (8-bit)
;         Carry Set   = EOF (A = $00) or SD I/O error (A = $FF)
; ----------------------------------------------------------------------------
PGZ_GET_BYTE:   PHY
                REP #0x30
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BEQ PGB_EOF_16$

                LDX .word0 SD_IN_IDX
                CPX ##512
                BCC PGB_HAVE_BUF$

                SEP #0x30
                JSR .kbank PGZ_REFILL_SEC
                BCS PGB_IOERR_8$
                REP #0x30
                LDX ##0

PGB_HAVE_BUF$:  SEP #0x20
                LDA .word0 SD_IN_BUF,X
                PHA
                REP #0x20
                INX
                STX .word0 SD_IN_IDX
                LDA .word0 FAT_IN_REM
                BNE PGB_DEC_LO$
                DEC .word0 (FAT_IN_REM+2)
PGB_DEC_LO$:    DEC .word0 FAT_IN_REM
                SEP #0x30
                PLA
                PLY
                CLC
                RTS

PGB_EOF_16$:    SEP #0x30
                PLY
                LDA #0x00                       ; A = $00 -> premature/clean EOF
                SEC
                RTS

PGB_IOERR_16$:  SEP #0x30
PGB_IOERR_8$:   PLY
                LDA #0xFF                       ; A = $FF -> SD/FAT I/O error
                SEC
                RTS


; ----------------------------------------------------------------------------
; PGZ_REFILL_SEC: Advance cluster chain if needed and read next 512B sector
;                 into SD_IN_BUF, resetting SD_IN_IDX = 0. Assumes DBR = $1F.
; OUTPUT: Carry Clear on success; Carry Set with A = $FF on SD/FAT error
; ----------------------------------------------------------------------------
PGZ_REFILL_SEC: SEP #0x30
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BCC PGRS_READ$

                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCS PGRS_ERR8$

                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##2
                BCC PGRS_ERR16$
                CMP .word0 FAT_MAX_CLUSTER
                BEQ PGRS_SET$
                BCS PGRS_ERR16$
PGRS_SET$:      STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20

PGRS_READ$:     JSR .kbank FAT_READ_IN_CUR_SEC
                BCS PGRS_ERR8$
                INC .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                STZ .word0 SD_IN_IDX
                SEP #0x30
                CLC
                RTS

PGRS_ERR16$:    SEP #0x30
PGRS_ERR8$:     LDA #0xFF
                SEC
                RTS


; ----------------------------------------------------------------------------
; SD_COPY_TO_OUTBUF: IRQ-safe MVN copy of min(512, SD_LEN) bytes from 24-bit
;                    [dp:SRC_PTR] into Bank $1F SD_OUT_BUF, zero-padding the
;                    remainder of the 512B sector. Advances SRC_PTR and
;                    decrements SD_LEN. Assumes DBR = $1F, D = $0000.
; ----------------------------------------------------------------------------
SD_COPY_TO_OUTBUF: REP #0x30
                   LDA .word0 SD_LEN
                   CMP ##512
                   BCC SCTO_TOT_OK$
                   LDA ##512
SCTO_TOT_OK$:      PHA                        ; [S+3..4] = rem_sec (0..512)
                   LDA ##0
                   PHA                        ; [S+1..2] = buf_off (0..512)

SCTO_LOOP$:        PLY                        ; Y = old buf_off
                   PLA                        ; A = rem_sec
                   BEQ SCTO_PAD$
                   PHA                        ; preserve rem_sec on stack

                   ; chunk = min(rem_sec, bytes_to_64KB_boundary)
                   STA dp:DST_PTR
                   LDA ##0x0000
                   SEC
                   SBC dp:SRC_PTR
                   BEQ SCTO_DO_MVN$
                   CMP dp:DST_PTR
                   BCS SCTO_DO_MVN$
                   STA dp:DST_PTR

SCTO_DO_MVN$:      ; Save new_buf_off = old_buf_off + chunk on stack
                   TYA
                   CLC
                   ADC dp:DST_PTR
                   PHA

                   ; Y = SD_OUT_BUF + old_buf_off (preserved across trampoline build)
                   TYA
                   CLC
                   ADC ##.word0 SD_OUT_BUF
                   TAY

                   PHP
                   SEI

                   ; Stack trampoline: $54 (MVN), $1F (dst), src_bank, $6B (RTL)
                   SEP #0x20
                   LDA #0x6B
                   PHA
                   LDA dp:SRC_PTR+2
                   PHA
                   LDA #0x1F
                   PHA
                   LDA #0x54
                   PHA

                   REP #0x20
                   TSC
                   TAX

                   ; Return frame ($20 : SCTO_MVN_RET$-1)
                   SEP #0x20
                   PHK
                   REP #0x20
                   PER SCTO_MVN_RET$-1

                   ; Target frame ($00 : X)
                   SEP #0x20
                   LDA #0x00
                   PHA
                   REP #0x20
                   TXA
                   PHA

                   LDX dp:SRC_PTR
                   LDA dp:DST_PTR
                   DEC A
                   RTL

SCTO_MVN_RET$:     PLA                        ; Pop 4-byte trampoline (DBR is already $1F)
                   PLA
                   PLP

                   ; Advance 24-bit dp:SRC_PTR += chunk
                   LDA dp:SRC_PTR
                   CLC
                   ADC dp:DST_PTR
                   STA dp:SRC_PTR
                   BCC SCTO_SUB_LEN$
                   SEP #0x20
                   INC dp:SRC_PTR+2
                   REP #0x20

SCTO_SUB_LEN$:     LDA .word0 SD_LEN
                   SEC
                   SBC dp:DST_PTR
                   STA .word0 SD_LEN

                   ; Update rem_sec -= chunk
                   PLY                        ; Y = new_buf_off
                   PLA                        ; A = old_rem_sec
                   SEC
                   SBC dp:DST_PTR
                   BEQ SCTO_PAD$
                   PHA
                   PHY
                   BRL SCTO_LOOP$

SCTO_PAD$:         CPY ##512
                   BCS SCTO_DONE$
                   TYX
                   SEP #0x20
SCTO_PAD_L$:       STZ .word0 SD_OUT_BUF,X
                   INX
                   CPX ##512
                   BNE SCTO_PAD_L$
SCTO_DONE$:        SEP #0x30
                   CLC
                   RTS

; ----------------------------------------------------------------------------
; SD_COPY_FROM_INBUF: IRQ-safe MVN copy of min(512, SD_LEN) bytes from Bank
;                     $1F SD_IN_BUF into 24-bit [dp:SRC_PTR]. Advances SRC_PTR
;                     and decrements SD_LEN. Assumes DBR = $1F, D = $0000.
; ----------------------------------------------------------------------------
SD_COPY_FROM_INBUF:
                   REP #0x30
                   LDA .word0 SD_LEN
                   CMP ##512
                   BCC SCFI_TOT_OK$
                   LDA ##512
SCFI_TOT_OK$:      PHA                        ; [S+3..4] = rem_sec (0..512)
                   LDA ##0
                   PHA                        ; [S+1..2] = buf_off (0..512)

SCFI_LOOP$:        PLY                        ; Y = old buf_off
                   PLA                        ; A = rem_sec
                   BEQ SCFI_DONE$
                   PHA                        ; preserve rem_sec on stack

                   ; chunk = min(rem_sec, bytes_to_64KB_boundary)
                   STA dp:DST_PTR
                   LDA ##0x0000
                   SEC
                   SBC dp:SRC_PTR
                   BEQ SCFI_DO_MVN$
                   CMP dp:DST_PTR
                   BCS SCFI_DO_MVN$
                   STA dp:DST_PTR

SCFI_DO_MVN$:      ; Save new_buf_off = old_buf_off + chunk on stack
                   TYA
                   CLC
                   ADC dp:DST_PTR
                   PHA

                   PHP
                   SEI

                   ; Stack trampoline: $54 (MVN), dst_bank, $1F (src), $6B (RTL)
                   SEP #0x20
                   LDA #0x6B
                   PHA
                   LDA #0x1F
                   PHA
                   LDA dp:SRC_PTR+2
                   PHA
                   LDA #0x54
                   PHA

                   REP #0x20
                   TSC
                   TAX

                   ; Return frame ($20 : SCFI_MVN_RET$-1)
                   SEP #0x20
                   PHK
                   REP #0x20
                   PER SCFI_MVN_RET$-1

                   ; Target frame ($00 : X)
                   SEP #0x20
                   LDA #0x00
                   PHA
                   REP #0x20
                   TXA
                   PHA

                   ; X = SD_IN_BUF + old_buf_off (Y still holds old_buf_off), Y = dst_off
                   TYA
                   CLC
                   ADC ##.word0 SD_IN_BUF
                   TAX
                   LDY dp:SRC_PTR
                   LDA dp:DST_PTR
                   DEC A
                   RTL

SCFI_MVN_RET$:     SEP #0x20
                   LDA #0x1F                  ; Restore DBR = $1F (MVN set DBR = dst_bank)
                   PHA
                   PLB
                   REP #0x20
                   PLA                        ; Pop 4-byte trampoline
                   PLA
                   PLP

                   ; Advance 24-bit dp:SRC_PTR += chunk
                   LDA dp:SRC_PTR
                   CLC
                   ADC dp:DST_PTR
                   STA dp:SRC_PTR
                   BCC SCFI_SUB_LEN$
                   SEP #0x20
                   INC dp:SRC_PTR+2
                   REP #0x20

SCFI_SUB_LEN$:     LDA .word0 SD_LEN
                   SEC
                   SBC dp:DST_PTR
                   STA .word0 SD_LEN

                   ; Update rem_sec -= chunk
                   PLY                        ; Y = new_buf_off
                   PLA                        ; A = old_rem_sec
                   SEC
                   SBC dp:DST_PTR
                   BEQ SCFI_DONE$
                   PHA
                   PHY
                   BRL SCFI_LOOP$

SCFI_DONE$:        SEP #0x30
                   CLC
                   RTS

; ----------------------------------------------------------------------------
; FAT_CMD_FREE: Scan FAT1 and print "XXXX/YYYY" (free / total data clusters)
; ----------------------------------------------------------------------------
FAT_CMD_FREE:   REP #0x20
                STZ .word0 SD_OUT_IDX           ; Free cluster counter
                LDA ##2
                STA .word0 FAT_CLUS_ARG         ; Current cluster index (2..FAT_MAX_CLUSTER)
                LDA .word0 FAT_FAT1_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_FAT1_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x20

FCFR_SEC_L$:    REP #0x20
                LDA .word0 FAT_CLUS_ARG
                CMP .word0 FAT_MAX_CLUSTER
                BEQ FCFR_RD_SEC$
                BCC FCFR_RD_SEC$
                JMP .kbank FCFR_PRINT_16$
FCFR_RD_SEC$:   SEP #0x20
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCC FCFR_RD_OK$
                JMP .kbank FCFR_IOERR$

FCFR_RD_OK$:    ; Compute start byte offset X (4 for cluster 2, else 0) and end byte offset TMP_MUL (<= 512)
                REP #0x30
                LDY .word0 SD_OUT_IDX           ; Accumulate free clusters in Y
                LDA .word0 FAT_CLUS_ARG
                CMP ##2
                BNE FCFR_OFF0$
                LDX ##4
                LDA .word0 FAT_MAX_CLUSTER
                INC A                           ; Total slots in sector 0 including 0 & 1 = FAT_MAX_CLUSTER + 1
                CMP ##256
                BCC FCFR_PART0$
                LDA ##512
                STA .word0 TMP_MUL
                LDA .word0 FAT_CLUS_ARG
                CLC
                ADC ##254                       ; Next sector starts at cluster 256
                STA .word0 FAT_CLUS_ARG
                BRA FCFR_ENT_L$
FCFR_PART0$:    ASL A
                STA .word0 TMP_MUL
                LDA .word0 FAT_MAX_CLUSTER
                INC A
                STA .word0 FAT_CLUS_ARG
                BRA FCFR_ENT_L$

FCFR_OFF0$:     LDX ##0
                ; Remaining valid entries from FAT_CLUS_ARG..FAT_MAX_CLUSTER = FAT_MAX_CLUSTER - FAT_CLUS_ARG + 1
                LDA .word0 FAT_MAX_CLUSTER
                SEC
                SBC .word0 FAT_CLUS_ARG
                INC A
                CMP ##256
                BCC FCFR_PARTN$
                LDA ##512
                STA .word0 TMP_MUL
                LDA .word0 FAT_CLUS_ARG
                CLC
                ADC ##256
                STA .word0 FAT_CLUS_ARG
                BRA FCFR_ENT_L$
FCFR_PARTN$:    ASL A
                STA .word0 TMP_MUL
                LDA .word0 FAT_MAX_CLUSTER
                INC A
                STA .word0 FAT_CLUS_ARG

FCFR_ENT_L$:    LDA .word0 FAT_DIR_SEC_BUF,X
                BNE FCFR_NOT_FREE$
                INY
FCFR_NOT_FREE$: INX
                INX
                CPX .word0 TMP_MUL
                BNE FCFR_ENT_L$
                STY .word0 SD_OUT_IDX

                ; Advance SD_LBA to next FAT sector
                LDA .word0 SD_LBA
                CLC
                ADC ##1
                STA .word0 SD_LBA
                LDA .word0 (SD_LBA+2)
                ADC ##0
                STA .word0 (SD_LBA+2)
                SEP #0x30
                JMP .kbank FCFR_SEC_L$

FCFR_PRINT_16$: SEP #0x30
                LDY #M_SDFREE-M_SDFILE     ; " FREE: "
                JSR .kbank KEP
                SEP #0x30
                LDA .word0 SD_OUT_IDX
                LDX .word0 (SD_OUT_IDX+1)
                JSR .kbank PRINT_CLUS_KB
                LDA #'/'
                JSL OUTPUT_ENTRY
                REP #0x20
                LDA .word0 FAT_MAX_CLUSTER
                SEC
                SBC ##1                         ; Total data clusters = FAT_MAX_CLUSTER - 1
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                LDA .word0 FAT_CLUS_ARG
                LDX .word0 (FAT_CLUS_ARG+1)
                JSR .kbank PRINT_CLUS_KB
                LDY #M_CLUST-M_SDFILE      ; " KB"
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS

FCFR_IOERR$:    LDY #M_SDERR-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; PRINT_CLUS_KB: Convert 16-bit cluster count (X:A) to decimal KB and print
;                KB = (clusters * FAT_SEC_PER_CLUS) / 2
;                Pure binary 24-bit divmod-10 (no SED mode dependency)
; ----------------------------------------------------------------------------
PRINT_CLUS_KB:  SEP #0x30
                STA .word0 SD_LBA
                STX .word0 (SD_LBA+1)
                STZ .word0 (SD_LBA+2)
                ; Multiply 24-bit cluster count by FAT_SEC_PER_CLUS (power of 2)
                LDA .word0 FAT_SEC_PER_CLUS
PCKB_MUL$:      LSR A
                BEQ PCKB_DIV2$
                ASL .word0 SD_LBA
                ROL .word0 (SD_LBA+1)
                ROL .word0 (SD_LBA+2)
                BRA PCKB_MUL$
PCKB_DIV2$:     ; Divide sectors by 2 -> KB (512 bytes/sector)
                LSR .word0 (SD_LBA+2)
                ROR .word0 (SD_LBA+1)
                ROR .word0 SD_LBA
                ; Pure binary 24-bit divmod 10 -> store ASCII digits in FAT_NAME_BUF[0..7]
                LDY #0                          ; Y = digit count
PCKB_D10_LOOP$: LDA #0                          ; A = remainder (0..9)
                LDX #24                         ; 24 bits in SD_LBA+0..2
PCKB_BIT$:      ASL .word0 SD_LBA
                ROL .word0 (SD_LBA+1)
                ROL .word0 (SD_LBA+2)
                ROL A
                CMP #10
                BCC PCKB_NOSUB$
                SBC #10                         ; Carry is 1 here -> subtracts 10
                INC .word0 SD_LBA               ; Set quotient bit 0 = 1
PCKB_NOSUB$:    DEX
                BNE PCKB_BIT$
                ORA #'0'
                STA .word0 FAT_NAME_BUF,Y
                INY
                LDA .word0 SD_LBA
                ORA .word0 (SD_LBA+1)
                ORA .word0 (SD_LBA+2)
                BNE PCKB_D10_LOOP$
                ; Print buffered ASCII digits in reverse (MSB first)
PCKB_EMIT$:     DEY
                LDA .word0 FAT_NAME_BUF,Y
                JSL OUTPUT_ENTRY
                CPY #0
                BNE PCKB_EMIT$
                RTS


; ----------------------------------------------------------------------------
; FAT_CMD_CMP: Compare two regular files byte-for-byte (ASCII & binary safe)
;              Prints " OK" if identical, or " DIFF XXXX" at first mismatch
; ----------------------------------------------------------------------------
FAT_CMD_CMP:    LDX .word0 SD_SAVY
                JSR .kbank SD_RESOLVE_PATH
                BCC FCCMP_P1$
                JMP .kbank FCCMP_MSG$
FCCMP_P1$:      LDA .word0 SD_PATH_FLAGS
                AND #0x0F
                BNE FCCMP_BAD_JMP$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_SRC_CLUS
                SEP #0x20
                LDX #0
FCCMP_SV1$:     LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_IN_NAME,X
                INX
                CPX #11
                BNE FCCMP_SV1$

                LDX .word0 SD_SAVY
                JSR .kbank SDC_SKIP_WS
                BEQ FCCMP_BAD_JMP$
                JSR .kbank SD_RESOLVE_PATH
                BCC FCCMP_P2$
                JMP .kbank FCCMP_MSG$
FCCMP_P2$:      LDA .word0 SD_PATH_FLAGS
                AND #0x0F
                BNE FCCMP_BAD_JMP$

                ; Locate file 2 in SD_PATH_CLUS
                JSR .kbank FAT_FIND_IN_PATH
                BCC FCCMP_F2_OK$
                JMP .kbank FCCMP_NOTFND$
FCCMP_F2_OK$:   LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ FCCMP_F2_REG$
FCCMP_BAD_JMP$: JMP .kbank FCCMP_BAD$

FCCMP_F2_REG$:  REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_OUT_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 SD_OUT_NAME
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (SD_OUT_NAME+2)
                SEP #0x20
                STZ .word0 FAT_OUT_SEC_IN_CLUS

                ; Locate file 1 in SD_SRC_CLUS
                LDX #0
FCCMP_LD1$:     LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE FCCMP_LD1$

                REP #0x20
                LDA .word0 SD_SRC_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCC FCCMP_F1_OK$
                JMP .kbank FCCMP_NOTFND$
FCCMP_F1_OK$:   LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE FCCMP_BAD_JMP$

                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (FAT_IN_REM+2)
                STZ .word0 SD_OUT_IDX           ; 16-bit byte offset counter
                SEP #0x20
                STZ .word0 FAT_IN_SEC_IN_CLUS

FCCMP_SEC_L$:   REP #0x20
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BNE FCCMP_F1_HAS$
                LDA .word0 SD_OUT_NAME
                ORA .word0 (SD_OUT_NAME+2)
                SEP #0x20
                BNE FCCMP_DIFF_J$
                JMP .kbank FCCMP_OK$
FCCMP_DIFF_J$:  JMP .kbank FCCMP_DIFF$

FCCMP_F1_HAS$:  LDA .word0 SD_OUT_NAME
                ORA .word0 (SD_OUT_NAME+2)
                SEP #0x20
                BEQ FCCMP_DIFF_J$

                ; Read file 1 current sector into SD_IN_BUF
                JSR .kbank FAT_READ_IN_CUR_SEC
                BCC FCCMP_R1_OK$
                JMP .kbank FCCMP_IOERR$

                ; Read file 2 current sector into SD_OUT_BUF
FCCMP_R1_OK$:   REP #0x20
                LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCC FCCMP_LBA2_OK$
                JMP .kbank FCCMP_IOERR$
FCCMP_LBA2_OK$: REP #0x20
                LDA .word0 FAT_OUT_SEC_IN_CLUS
                AND ##0x00FF
                CLC
                ADC .word0 SD_LBA
                STA .word0 SD_LBA
                LDA .word0 (SD_LBA+2)
                ADC ##0
                STA .word0 (SD_LBA+2)
                SEP #0x20
                LDA #.byte0 SD_OUT_BUF
                STA dp:DST_PTR
                LDA #.byte1 SD_OUT_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCC FCCMP_R2_OK$
                JMP .kbank FCCMP_IOERR$

FCCMP_R2_OK$:   REP #0x30
                LDX ##0
FCCMP_BYT_L$:   LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BNE FCCMP_B1_HAS$
                LDA .word0 SD_OUT_NAME
                ORA .word0 (SD_OUT_NAME+2)
                BNE FCCMP_D16_J$
                JMP .kbank FCCMP_OK_16$
FCCMP_D16_J$:   JMP .kbank FCCMP_DIFF_16$

FCCMP_B1_HAS$:  LDA .word0 SD_OUT_NAME
                ORA .word0 (SD_OUT_NAME+2)
                BEQ FCCMP_D16_J$

                SEP #0x20
                LDA .word0 SD_IN_BUF,X
                CMP .word0 SD_OUT_BUF,X
                BEQ FCCMP_B_EQ$
                JMP .kbank FCCMP_DIFF_16$
FCCMP_B_EQ$:    REP #0x20
                INC .word0 SD_OUT_IDX
                LDA .word0 FAT_IN_REM
                SEC
                SBC ##1
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_IN_REM+2)
                SBC ##0
                STA .word0 (FAT_IN_REM+2)
                LDA .word0 SD_OUT_NAME
                SEC
                SBC ##1
                STA .word0 SD_OUT_NAME
                LDA .word0 (SD_OUT_NAME+2)
                SBC ##0
                STA .word0 (SD_OUT_NAME+2)
                INX
                CPX ##512
                BNE FCCMP_BYT_L$

                ; Advance file 1 sector/cluster if bytes remain
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                SEP #0x30
                BEQ FCCMP_ADV2$
                INC .word0 FAT_IN_SEC_IN_CLUS
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BNE FCCMP_ADV2$
                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCC FCCMP_G1_OK$
                JMP .kbank FCCMP_IOERR$
FCCMP_G1_OK$:   REP #0x20
                LDA .word0 FAT_CLUS_VAL
                STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20

                ; Advance file 2 sector/cluster if bytes remain
FCCMP_ADV2$:    REP #0x20
                LDA .word0 SD_OUT_NAME
                ORA .word0 (SD_OUT_NAME+2)
                SEP #0x20
                BEQ FCCMP_NXT_S$
                INC .word0 FAT_OUT_SEC_IN_CLUS
                LDA .word0 FAT_OUT_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BNE FCCMP_NXT_S$
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCC FCCMP_G2_OK$
                JMP .kbank FCCMP_IOERR$
FCCMP_G2_OK$:   REP #0x20
                LDA .word0 FAT_CLUS_VAL
                STA .word0 FAT_OUT_CUR_CLUS
                SEP #0x20

FCCMP_NXT_S$:   JMP .kbank FCCMP_SEC_L$

FCCMP_OK_16$:   SEP #0x30
FCCMP_OK$:      LDA #' '
                JSL OUTPUT_ENTRY
                LDA #'O'
                JSL OUTPUT_ENTRY
                LDA #'K'
                JSL OUTPUT_ENTRY
                JSR .kbank CRLF
                RTS

FCCMP_DIFF_16$: SEP #0x30
FCCMP_DIFF$:    LDA #' '
                JSL OUTPUT_ENTRY
                LDA #'D'
                JSL OUTPUT_ENTRY
                LDA #'I'
                JSL OUTPUT_ENTRY
                LDA #'F'
                JSL OUTPUT_ENTRY
                LDA #'F'
                JSL OUTPUT_ENTRY
                LDA #' '
                JSL OUTPUT_ENTRY
                LDA .word0 (SD_OUT_IDX+1)
                JSR .kbank NUMA
                LDA .word0 SD_OUT_IDX
                JSR .kbank NUMA
                JSR .kbank CRLF
                RTS

FCCMP_BAD$:     LDY #M_BADCMD-M_SDFILE
                BRA FCCMP_MSG$
FCCMP_NOTFND$:  LDY #M_NOTFOUND-M_SDFILE
                BRA FCCMP_MSG$
FCCMP_IOERR$:   LDY #M_SDERR-M_SDFILE
FCCMP_MSG$:     JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_INIT: Format SD card as FAT16 from SD> prompt (with ERASE ALL? prompt)
; ----------------------------------------------------------------------------
FAT_CMD_INIT:   JSR .kbank CRLF
                LDY #M_ERASE_WARN-M_SDFILE
                JSR .kbank KEP
                JSL READ_ENTRY
                PHA
                JSL OUTPUT_ENTRY
                PLA
                CMP #'Y'
                BNE FCI_ABORT$

                JSR .kbank SD_INIT_CARD
                BCS FCI_IOERR$
                JSR .kbank SD_SELECT
                JSR .kbank FAT_FORMAT_VOLUME
                BCS FCI_IOERR$

                LDY #M_INITIALIZED-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS

FCI_ABORT$:     JSR .kbank CRLF
                RTS

FCI_IOERR$:     LDY #M_SDERR-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS

FAT_CMD_HELP:
                SEP #0x30
                PHX
                LDX #0
FCHLP_L$:       LDA long:M_SDHELP,X
                PHA
                AND #0x7F
                JSL OUTPUT_ENTRY
                INX
                PLA
                BPL FCHLP_L$
                PLX
                JSR .kbank CRLF
                RTS

FAT_CMD_STAT:
                LDY #M_SDSTAT-M_SDFILE     ; " STAT: MNT="
                JSR .kbank KEP
                SEP #0x30
                LDA .word0 FAT_MOUNTED
                JSR .kbank NUMA
                LDY #M_ST_SPC-M_SDFILE     ; " SPC="
                JSR .kbank KEP
                SEP #0x30
                LDA .word0 FAT_SEC_PER_CLUS
                JSR .kbank NUMA
                LDY #M_ST_DIR-M_SDFILE     ; " DIR="
                JSR .kbank KEP
                SEP #0x30
                LDA .word0 (FAT_CUR_DIR_CLUS+1)
                JSR .kbank NUMA
                LDA .word0 FAT_CUR_DIR_CLUS
                JSR .kbank NUMA
                JSR .kbank CRLF
                RTS

M_SDFILE:       .ascii " F"
                .byte EQS                  ; " F="
M_SDERR:        .ascii " SD ER"
                .byte 0xD2                 ; " SD ERR" ('R' | 0x80)
M_EXISTS:       .ascii " EXIST"
                .byte 0xD3                 ; " EXISTS" ('S' | 0x80)
M_DIRFULL:      .ascii " DIR FUL"
                .byte 0xCC                 ; " DIR FULL" ('L' | 0x80)
M_DSKFULL:      .ascii " DISK FUL"
                .byte 0xCC                 ; " DISK FULL" ('L' | 0x80)
M_LOAD_PROMPT:  .ascii " LOAD FILE:"
                .byte 0xA0                 ; " LOAD FILE: " (' ' | 0x80)
M_NOTFOUND:     .ascii " NOT FOUN"
                .byte 0xC4                 ; " NOT FOUND" ('D' | 0x80)
M_PROT_ERR:     .ascii " PROT ER"
                .byte 0xD2                 ; " PROT ERR" ('R' | 0x80)
M_ERASE_WARN:   .ascii " ERASE ALL?"
                .byte 0xA0                 ; " ERASE ALL? " (' ' | 0x80)
M_INITIALIZED:  .ascii " READ"
                .byte 0xD9                 ; " READY" ('Y' | 0x80)
M_V_HEADER:     .ascii "FILENAME EXT     SIZE   SEC"
                .byte 0xD4                 ; "T" | 0x80
M_V_LINE:       .ascii "---------------------------"
                .byte 0xAD                 ; "-" | 0x80
M_V_NOFILES:    .ascii " NO FILES"
                .byte 0xA0
M_V_DONE:       .ascii " *"
                .byte 0xA0
M_DONE:         .ascii " DONE"
                .byte 0xA0                 ; " DONE " (' ' | 0x80)
M_SD_PROMPT:    .ascii " SD>"
                .byte 0xA0                 ; " SD> " (' ' | 0x80)
M_NOTDIR:       .ascii " NOT DI"
                .byte 0xD2                 ; " NOT DIR" ('R' | 0x80)
M_ISDIR:        .ascii " IS DI"
                .byte 0xD2                 ; " IS DIR" ('R' | 0x80)
M_NOTEMPTY:     .ascii " NOT EMPT"
                .byte 0xD9                 ; " NOT EMPTY" ('Y' | 0x80)
M_NOCARD:       .ascii " NO CAR"
                .byte 0xC4                 ; " NO CARD" ('D' | 0x80)
M_SDSTAT:       .ascii " STAT: MNT"
                .byte EQS                  ; " STAT: MNT="
M_ST_SPC:       .ascii " SPC"
                .byte EQS                  ; " SPC="
M_ST_DIR:       .ascii " DIR"
                .byte EQS                  ; " DIR="
M_SDFREE:       .ascii " FREE:"
                .byte 0xA0                 ; " FREE: "
M_CLUST:        .ascii " K"
                .byte 0xC2                 ; " KB" ('B' | 0x80)
M_BADCMD:       .ascii " "
                .byte 0xBF                 ; " ?" ('?' | 0x80)
M_BADPGZ:       .ascii " BAD PG"
                .byte 0xDA                 ; " BAD PGZ" ('Z' | 0x80)
M_EXIT:         .ascii " EXIT"
                .byte EQS                  ; " EXIT="
M_SDHELP:       .ascii " LS CD PWD MKDIR RMDIR RM DEL CP MV CMP CAT HEX GREP SED FIND CUT DIFF RUN FREE STAT INIT FUZIX HEL"
                .byte 0xD0                 ; "P" | 0x80
M_INSERT_OS:    .ascii " ?BAD CMD - INSERT OS SD CAR"
                .byte 0xC4                 ; "D" | 0x80

; ============================================================================
; FAT16 FILESYSTEM LAYER
; (32-bit LBA Sector I/O, MBR/BPB Volume Mount, Standard FAT16 Formatter)
; ============================================================================

; ----------------------------------------------------------------------------
; SD_READ_SECTOR_LBA: Read 512-byte sector at 32-bit SD_LBA into (DST_PTR)
; INPUT:  SD_LBA+0..3 = 32-bit little-endian sector LBA
;         dp:DST_PTR  = 16-bit buffer address in active DBR ($1F)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK, Carry Set = Error
; ----------------------------------------------------------------------------
; ----------------------------------------------------------------------------
; SD_SEND_LBA_ARGS: Send 4-byte address + dummy CRC for CMD17/CMD24
;   SD_CCS_FLAG != 0 (SDHC/SDXC): raw 32-bit LBA
;   SD_CCS_FLAG == 0 (SDSC):      LBA << 9 (byte offset = LBA * 512)
; ----------------------------------------------------------------------------
SD_SEND_LBA_ARGS:
               LDA .word0 SD_CCS_FLAG
               BNE SSLA_BYTE$
               LDA .word0 (SD_LBA+3)
               JSR .kbank SD_TRANSFER_BYTE
               LDA .word0 (SD_LBA+2)
               JSR .kbank SD_TRANSFER_BYTE
               LDA .word0 (SD_LBA+1)
               JSR .kbank SD_TRANSFER_BYTE
               LDA .word0 SD_LBA
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0xFF
               JMP .kbank SD_TRANSFER_BYTE
SSLA_BYTE$:    LDA .word0 (SD_LBA+1)
               ASL A
               LDA .word0 (SD_LBA+2)
               ROL A
               JSR .kbank SD_TRANSFER_BYTE
               LDA .word0 SD_LBA
               ASL A
               LDA .word0 (SD_LBA+1)
               ROL A
               JSR .kbank SD_TRANSFER_BYTE
               LDA .word0 SD_LBA
               ASL A
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0x00
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0xFF
               JMP .kbank SD_TRANSFER_BYTE

SD_READ_SECTOR_LBA:
               LDA #0x51                ; CMD17 | $40
               JSR .kbank SD_TRANSFER_BYTE
               JSR .kbank SD_SEND_LBA_ARGS

               LDX #0
SRSL_R1$:      JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SRSL_R1_CHK$
               DEX
               BNE SRSL_R1$
               SEC
               RTS

SRSL_R1_CHK$:  CMP #0x00
               BEQ SRSL_WT$
               BRL SRSL_ERR$
SRSL_WT$:      JSR .kbank SD_WAIT_TOKEN
               BCC SRSL_GO$
               BRL SRSL_ERR$
SRSL_GO$:

               REP #0x10                ; 16-bit X, Y (keep 8-bit A)
               ; Prime 8 dummy $FF bytes into 8-byte TX FIFO
               LDA #0xFF
               STA long:SD_DATA
               STA long:SD_DATA
               STA long:SD_DATA
               STA long:SD_DATA
               STA long:SD_DATA
               STA long:SD_DATA
               STA long:SD_DATA
               STA long:SD_DATA
               LDY ##0
SRSL_DATA$:
SRSL_RW0$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW0$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW1$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW1$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW2$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW2$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW3$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW3$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW4$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW4$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW5$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW5$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW6$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW6$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
SRSL_RW7$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_RW7$
               LDA long:SD_STREAM       ; Pop RX & auto-push next $FF
               STA (dp:DST_PTR),Y
               INY
               CPY ##504
               BEQ SRSL_DRAIN$
               BRL SRSL_DATA$
SRSL_DRAIN$:
               ; Drain final 8 bytes from SD_DATA (no extra $FF push)
SRSL_DR0$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR0$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR1$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR1$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR2$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR2$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR3$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR3$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR4$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR4$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR5$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR5$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR6$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR6$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
SRSL_DR7$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SRSL_DR7$
               LDA long:SD_DATA
               STA (dp:DST_PTR),Y
               INY
               SEP #0x10                ; Restore 8-bit X, Y

               ; Discard 2 CRC bytes
               JSR .kbank SD_RECV_BYTE
               JSR .kbank SD_RECV_BYTE
               CLC
               RTS

SRSL_ERR$:     SEC
               RTS

; ----------------------------------------------------------------------------
; SD_WRITE_SECTOR_LBA: Write 512 bytes from (DST_PTR) to 32-bit SD_LBA
; INPUT:  SD_LBA+0..3 = 32-bit little-endian sector LBA
;         dp:DST_PTR  = 16-bit buffer address in active DBR ($1F)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK, Carry Set = Error
; ----------------------------------------------------------------------------
SD_WRITE_SECTOR_LBA:
               LDA #0x58                ; CMD24 | $40
               JSR .kbank SD_TRANSFER_BYTE
               JSR .kbank SD_SEND_LBA_ARGS

               LDX #0
SWSL_R1$:      JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SWSL_R1_CHK$
               DEX
               BNE SWSL_R1$
               SEC
               RTS

SWSL_R1_CHK$:  CMP #0x00
               BEQ SWSL_GO$
               BRL SWSL_ERR$
SWSL_GO$:

               LDA #0xFE                ; Start Block Token
               JSR .kbank SD_TRANSFER_BYTE

               REP #0x10                ; 16-bit X, Y (keep 8-bit A)
               LDY ##0
SWSL_DATA$:    ; Burst-push 8 bytes into empty 8-byte TX FIFO
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               LDA (dp:DST_PTR),Y
               STA long:SD_DATA
               INY
               ; Drain 8 dummy RX bytes
SWSL_RW0$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW0$
               LDA long:SD_DATA
SWSL_RW1$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW1$
               LDA long:SD_DATA
SWSL_RW2$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW2$
               LDA long:SD_DATA
SWSL_RW3$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW3$
               LDA long:SD_DATA
SWSL_RW4$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW4$
               LDA long:SD_DATA
SWSL_RW5$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW5$
               LDA long:SD_DATA
SWSL_RW6$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW6$
               LDA long:SD_DATA
SWSL_RW7$:     LDA long:SD_STAT_CTL
               AND #ST_RX_EMPTY
               BNE SWSL_RW7$
               LDA long:SD_DATA
               CPY ##512
               BEQ SWSL_DONE$
               BRL SWSL_DATA$
SWSL_DONE$:
               SEP #0x10                ; Restore 8-bit X, Y

               ; 2 Dummy CRC bytes
               LDA #0xFF
               JSR .kbank SD_TRANSFER_BYTE
               LDA #0xFF
               JSR .kbank SD_TRANSFER_BYTE

               ; Check Data Response Token ($05)
               LDX #0
SWSL_RESP$:    JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SWSL_RESP_CHK$
               DEX
               BNE SWSL_RESP$
               SEC
               RTS

SWSL_RESP_CHK$:
               AND #0x1F
               CMP #0x05
               BNE SWSL_ERR$

               JSR .kbank SD_WAIT_READY
               RTS

SWSL_ERR$:     SEC
               RTS

; ----------------------------------------------------------------------------
; Helper: Zero-fill 512-byte FAT_DIR_SEC_BUF (256 16-bit words)
; ----------------------------------------------------------------------------
FAT_ZERO_FAT_DIR_SEC_BUF:
               REP #0x30
               LDX ##0
FZDB_L$:       STZ .word0 FAT_DIR_SEC_BUF,X
               INX
               INX
               CPX ##512
               BNE FZDB_L$
               SEP #0x30
               RTS

; ----------------------------------------------------------------------------
; FAT_MOUNT: Detect MBR or Superfloppy VBR, parse BPB, cache FAT16 geometry
; INPUT:  CS asserted via SD_SELECT
; OUTPUT: Carry Clear = Mounted (FAT_MOUNTED=1), Carry Set = Invalid/Unformatted
; ----------------------------------------------------------------------------
FAT_MOUNT:
               STZ .word0 FAT_MOUNTED
               STZ .word0 FAT_WIN_DIRTY
               REP #0x20
               STZ .word0 FAT_CUR_DIR_CLUS
               STZ .word0 FAT_PART_LBA
               STZ .word0 (FAT_PART_LBA+2)
               STZ .word0 SD_LBA
               STZ .word0 (SD_LBA+2)
               LDA ##0xFFFF
               STA .word0 FAT_WIN_SEC
               STA .word0 (FAT_WIN_SEC+2)
               SEP #0x20

               LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_READ_SECTOR_LBA
               BCC FM_SEC0_OK$
               JMP .kbank FM_FAIL$

FM_SEC0_OK$:   ; Verify 0x55AA boot signature
               LDA .word0 (FAT_DIR_SEC_BUF+510)
               CMP #0x55
               BEQ FM_SIG_AA$
               JMP .kbank FM_FAIL$
FM_SIG_AA$:    LDA .word0 (FAT_DIR_SEC_BUF+511)
               CMP #0xAA
               BEQ FM_CHK_VBR$
               JMP .kbank FM_FAIL$

FM_CHK_VBR$:   ; Check if LBA 0 is already a VBR/BPB (superfloppy)
               LDA .word0 FAT_DIR_SEC_BUF
               CMP #0xEB
               BEQ FM_CHK_BPB0$
               CMP #0xE9
               BNE FM_SCAN_MBR$
FM_CHK_BPB0$:  REP #0x20
               LDA .word0 (FAT_DIR_SEC_BUF+11) ; BytesPerSec
               CMP ##512
               SEP #0x20
               BNE FM_SCAN_MBR$
               LDA .word0 (FAT_DIR_SEC_BUF+16) ; NumFATs
               CMP #1
               BEQ FM_PARSE_BPB_J$
               CMP #2
               BEQ FM_PARSE_BPB_J$
               BRA FM_SCAN_MBR$
FM_PARSE_BPB_J$:
               JMP .kbank FM_PARSE_BPB$

FM_SCAN_MBR$:  ; Scan 4 MBR partition entries at offsets 446, 462, 478, 494
               LDX #0                   ; Entry index 0..3
               LDY #0                   ; Byte offset 0, 16, 32, 48
FM_MBR_LOOP$:  LDA .word0 (FAT_DIR_SEC_BUF+446+4),Y ; Partition type
               CMP #0x04                ; FAT16 <32MB
               BEQ FM_MBR_TYPE_OK$
               CMP #0x06                ; FAT16B >=32MB
               BEQ FM_MBR_TYPE_OK$
               CMP #0x0E                ; FAT16 LBA
               BEQ FM_MBR_TYPE_OK$
FM_MBR_NEXT$:  TYA
               CLC
               ADC #16
               TAY
               INX
               CPX #4
               BNE FM_MBR_LOOP$
               JMP .kbank FM_FAIL$

FM_MBR_TYPE_OK$:
               ; Check non-zero sector count (+12..+15)
               REP #0x20
               LDA .word0 (FAT_DIR_SEC_BUF+446+12),Y
               ORA .word0 (FAT_DIR_SEC_BUF+446+14),Y
               BEQ FM_MBR_NEXT_8$

               ; Copy 32-bit StartLBA (+8..+11) -> FAT_PART_LBA & SD_LBA
               LDA .word0 (FAT_DIR_SEC_BUF+446+8),Y
               STA .word0 FAT_PART_LBA
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_SEC_BUF+446+10),Y
               STA .word0 (FAT_PART_LBA+2)
               STA .word0 (SD_LBA+2)
               SEP #0x20

               ; Read VBR at FAT_PART_LBA
               LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_READ_SECTOR_LBA
               BCC FM_VBR_READ_OK$
               JMP .kbank FM_FAIL$
FM_VBR_READ_OK$:
               LDA .word0 (FAT_DIR_SEC_BUF+510)
               CMP #0x55
               BEQ FM_VBR_AA$
               JMP .kbank FM_FAIL$
FM_VBR_AA$:    LDA .word0 (FAT_DIR_SEC_BUF+511)
               CMP #0xAA
               BEQ FM_PARSE_BPB$
               JMP .kbank FM_FAIL$

FM_MBR_NEXT_8$:
               SEP #0x20
               BRA FM_MBR_NEXT$

FM_PARSE_BPB$:
               ; Validate BytesPerSec == 512
               REP #0x20
               LDA .word0 (FAT_DIR_SEC_BUF+11)
               CMP ##512
               SEP #0x20
               BEQ FM_BPS_OK$
               JMP .kbank FM_FAIL$

FM_BPS_OK$:    ; Validate SecPerClus != 0
               LDA .word0 (FAT_DIR_SEC_BUF+13)
               BNE FM_SPC_OK$
               JMP .kbank FM_FAIL$
FM_SPC_OK$:    STA .word0 FAT_SEC_PER_CLUS

               ; Validate NumFATs in {1, 2}
               LDA .word0 (FAT_DIR_SEC_BUF+16)
               CMP #1
               BEQ FM_NF_OK$
               CMP #2
               BEQ FM_NF_OK$
               JMP .kbank FM_FAIL$
FM_NF_OK$:     STA .word0 FAT_NUM_FATS

               ; Validate RsvdSecCnt != 0, RootEntCnt != 0, FATSz16 != 0
               REP #0x20
               LDA .word0 (FAT_DIR_SEC_BUF+14) ; RsvdSecCnt
               BNE FM_RSV_OK$
               JMP .kbank FM_FAIL_16$
FM_RSV_OK$:    ; FAT_FAT1_LBA = FAT_PART_LBA + RsvdSecCnt
               CLC
               ADC .word0 FAT_PART_LBA
               STA .word0 FAT_FAT1_LBA
               LDA .word0 (FAT_PART_LBA+2)
               ADC ##0
               STA .word0 (FAT_FAT1_LBA+2)

               LDA .word0 (FAT_DIR_SEC_BUF+17) ; RootEntCnt
               BNE FM_RE_OK$
               JMP .kbank FM_FAIL_16$
FM_RE_OK$:     STA .word0 FAT_ROOT_ENTS
               ; FAT_ROOT_SECTS = (RootEntCnt + 15) >> 4
               CLC
               ADC ##15
               LSR A
               LSR A
               LSR A
               LSR A
               STA .word0 FAT_ROOT_SECTS

               LDA .word0 (FAT_DIR_SEC_BUF+22) ; FATSz16
               BNE FM_FSZ_OK$
               JMP .kbank FM_FAIL_16$
FM_FSZ_OK$:    STA .word0 FAT_SECT_PER_FAT

               ; Compute FAT_FAT2_LBA and FAT_ROOT_LBA
               LDA .word0 FAT_FAT1_LBA
               CLC
               ADC .word0 FAT_SECT_PER_FAT
               STA .word0 FAT_FAT2_LBA
               LDA .word0 (FAT_FAT1_LBA+2)
               ADC ##0
               STA .word0 (FAT_FAT2_LBA+2)

               SEP #0x20
               LDA .word0 FAT_NUM_FATS
               CMP #2
               BEQ FM_TWO_FATS$
               REP #0x20
               ; 1 FAT: FAT2_LBA = FAT1_LBA, ROOT_LBA = FAT1_LBA + FATSz16
               LDA .word0 FAT_FAT1_LBA
               STA .word0 FAT_FAT2_LBA
               CLC
               ADC .word0 FAT_SECT_PER_FAT
               STA .word0 FAT_ROOT_LBA
               LDA .word0 (FAT_FAT1_LBA+2)
               STA .word0 (FAT_FAT2_LBA+2)
               ADC ##0
               STA .word0 (FAT_ROOT_LBA+2)
               BRA FM_CALC_DATA$

FM_TWO_FATS$:  REP #0x20
               ; 2 FATs: ROOT_LBA = FAT2_LBA + FATSz16
               LDA .word0 FAT_FAT2_LBA
               CLC
               ADC .word0 FAT_SECT_PER_FAT
               STA .word0 FAT_ROOT_LBA
               LDA .word0 (FAT_FAT2_LBA+2)
               ADC ##0
               STA .word0 (FAT_ROOT_LBA+2)

FM_CALC_DATA$: ; FAT_DATA_LBA = FAT_ROOT_LBA + FAT_ROOT_SECTS
               LDA .word0 FAT_ROOT_LBA
               CLC
               ADC .word0 FAT_ROOT_SECTS
               STA .word0 FAT_DATA_LBA
               LDA .word0 (FAT_ROOT_LBA+2)
               ADC ##0
               STA .word0 (FAT_DATA_LBA+2)

               ; TotalSectors (32-bit in TMP_MUL / SD_LBA scratch)
               LDA .word0 (FAT_DIR_SEC_BUF+19) ; TotSec16
               BEQ FM_USE_TS32$
               STA .word0 SD_LBA
               STZ .word0 (SD_LBA+2)
               BRA FM_DATA_SECS$
FM_USE_TS32$:  LDA .word0 (FAT_DIR_SEC_BUF+32) ; TotSec32 low
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_SEC_BUF+34) ; TotSec32 high
               STA .word0 (SD_LBA+2)

FM_DATA_SECS$: ; Reserved+FAT+Root sectors (32-bit) = FAT_DATA_LBA - FAT_PART_LBA
               LDA .word0 FAT_DATA_LBA
               SEC
               SBC .word0 FAT_PART_LBA
               STA .word0 TMP_MUL
               LDA .word0 (FAT_DATA_LBA+2)
               SBC .word0 (FAT_PART_LBA+2)
               STA .word0 (TMP_MUL+2)
               ; DataSectors (32-bit) = TotalSectors - Reserved+FAT+Root
               LDA .word0 SD_LBA
               SEC
               SBC .word0 TMP_MUL
               STA .word0 SD_LBA
               LDA .word0 (SD_LBA+2)
               SBC .word0 (TMP_MUL+2)
               STA .word0 (SD_LBA+2)

               ; Divide 32-bit DataSectors by FAT_SEC_PER_CLUS (power of 2)
               SEP #0x20
               LDA .word0 FAT_SEC_PER_CLUS
               STA .word0 TMP_X
FM_DIV_CLUS$:  LSR .word0 TMP_X
               BEQ FM_CLUS_DONE$
               REP #0x20
               LSR .word0 (SD_LBA+2)
               ROR .word0 SD_LBA
               SEP #0x20
               BRA FM_DIV_CLUS$

FM_CLUS_DONE$: REP #0x20
               ; High word of TotalClusters must be 0, and 4085 <= TotalClusters <= 65524
               LDA .word0 (SD_LBA+2)
               BNE FM_FAIL_16$
               LDA .word0 SD_LBA
               CMP ##4085
               BCC FM_FAIL_16$
               CMP ##65525
               BCS FM_FAIL_16$
               INC A                    ; FAT_MAX_CLUSTER = TotalClusters + 1
               STA .word0 FAT_MAX_CLUSTER
               LDA ##2
               STA .word0 FAT_NEXT_FREE
               SEP #0x20

               LDA #1
               STA .word0 FAT_MOUNTED
               CLC
               RTS

FM_FAIL_16$:   SEP #0x20
FM_FAIL$:      STZ .word0 FAT_MOUNTED
               SEC
               RTS

; ----------------------------------------------------------------------------
; SD_GET_CARD_SECTORS: Query SD card capacity via CMD9 (SEND_CSD)
; INPUT:  CS asserted via SD_SELECT
; OUTPUT: SD_LBA+0..3 = Total 512-byte sectors on card (defaults to 65,536 if unknown)
; ----------------------------------------------------------------------------
SD_GET_CARD_SECTORS:
               SEP #0x30
               ; Send CMD9 (SEND_CSD): $49, 0, 0, 0, 0, $AF
               LDA #0xFF
               JSR .kbank SD_SEND_BYTE
               LDA #0x49
               JSR .kbank SD_SEND_BYTE
               LDA #0x00
               JSR .kbank SD_SEND_BYTE
               JSR .kbank SD_SEND_BYTE
               JSR .kbank SD_SEND_BYTE
               JSR .kbank SD_SEND_BYTE
               LDA #0xAF
               JSR .kbank SD_SEND_BYTE
               ; Wait up to 16 bytes for R1 == 0
               LDX #16
SGCS_R1$:      JSR .kbank SD_RECV_BYTE
               CMP #0xFF
               BNE SGCS_GOT_R1$
               DEX
               BNE SGCS_R1$
               JMP .kbank SGCS_FALLBACK$
SGCS_GOT_R1$:  CMP #0x00
               BEQ SGCS_WAIT_FE$
               JMP .kbank SGCS_FALLBACK$
SGCS_WAIT_FE$: LDX #0
SGCS_FE_L$:    JSR .kbank SD_RECV_BYTE
               CMP #0xFE
               BEQ SGCS_READ_CSD$
               DEX
               BNE SGCS_FE_L$
               JMP .kbank SGCS_FALLBACK$
SGCS_READ_CSD$:
               LDX #0
SGCS_RD_L$:    JSR .kbank SD_RECV_BYTE
               STA .word0 FAT_DIR_SEC_BUF,X
               INX
               CPX #16
               BNE SGCS_RD_L$
               ; Consume 2 CRC bytes
               JSR .kbank SD_RECV_BYTE
               JSR .kbank SD_RECV_BYTE

               ; Check CSD_STRUCTURE in bits [7:6] of byte 0
               LDA .word0 FAT_DIR_SEC_BUF
               AND #0xC0
               CMP #0x40
               BEQ SGCS_CSD_V2$
               CMP #0x00
               BEQ SGCS_CSD_V1$
               JMP .kbank SGCS_FALLBACK$

SGCS_CSD_V2$:  ; CSD v2.0 (SDHC/SDXC): C_SIZE = ((CSD[7] & $3F) << 16) | (CSD[8] << 8) | CSD[9]
               ; TotalSectors = (C_SIZE + 1) * 1024
               LDA .word0 (FAT_DIR_SEC_BUF+9)
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_SEC_BUF+8)
               STA .word0 (SD_LBA+1)
               LDA .word0 (FAT_DIR_SEC_BUF+7)
               AND #0x3F
               STA .word0 (SD_LBA+2)
               STZ .word0 (SD_LBA+3)
               ; Add 1 -> C_SIZE + 1
               REP #0x20
               LDA .word0 SD_LBA
               CLC
               ADC ##1
               STA .word0 SD_LBA
               LDA .word0 (SD_LBA+2)
               ADC ##0
               STA .word0 (SD_LBA+2)
               SEP #0x20
               ; Multiply by 1024 (shift left 10 bits: 1 byte + 2 bits)
               LDA .word0 (SD_LBA+2)
               STA .word0 (SD_LBA+3)
               LDA .word0 (SD_LBA+1)
               STA .word0 (SD_LBA+2)
               LDA .word0 SD_LBA
               STA .word0 (SD_LBA+1)
               STZ .word0 SD_LBA
               ASL .word0 (SD_LBA+1)
               ROL .word0 (SD_LBA+2)
               ROL .word0 (SD_LBA+3)
               ASL .word0 (SD_LBA+1)
               ROL .word0 (SD_LBA+2)
               ROL .word0 (SD_LBA+3)
               BRA SGCS_CHECK_NZ$

SGCS_CSD_V1$:  ; CSD v1.0 (SDSC <= 2 GiB):
               ; READ_BL_LEN = CSD[5] & $0F (9=512, 10=1024, 11=2048)
               ; C_SIZE = ((CSD[6] & $03) << 10) | (CSD[7] << 2) | (CSD[8] >> 6)
               ; C_SIZE_MULT = ((CSD[9] & $03) << 1) | (CSD[10] >> 7)
               ; TotalSectors = (C_SIZE + 1) << (C_SIZE_MULT + READ_BL_LEN - 7)
               LDA .word0 (FAT_DIR_SEC_BUF+8)
               LSR A
               LSR A
               LSR A
               LSR A
               LSR A
               LSR A
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_SEC_BUF+7)
               ASL A
               ASL A
               ORA .word0 SD_LBA
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_SEC_BUF+7)
               LSR A
               LSR A
               LSR A
               LSR A
               LSR A
               LSR A
               STA .word0 (SD_LBA+1)
               LDA .word0 (FAT_DIR_SEC_BUF+6)
               AND #0x03
               ASL A
               ASL A
               ORA .word0 (SD_LBA+1)
               STA .word0 (SD_LBA+1)
               STZ .word0 (SD_LBA+2)
               STZ .word0 (SD_LBA+3)
               REP #0x20
               INC .word0 SD_LBA                ; C_SIZE + 1
               SEP #0x20
               ; Compute shift = C_SIZE_MULT + READ_BL_LEN - 7
               LDA .word0 (FAT_DIR_SEC_BUF+10)
               ASL A
               LDA .word0 (FAT_DIR_SEC_BUF+9)
               AND #0x03
               ROL A
               STA .word0 TMP_X                 ; C_SIZE_MULT (0..7)
               LDA .word0 (FAT_DIR_SEC_BUF+5)
               AND #0x0F                        ; READ_BL_LEN (9..11)
               CLC
               ADC .word0 TMP_X
               SEC
               SBC #7
               TAX
               BEQ SGCS_CHECK_NZ$
SGCS_V1_SHL$:  ASL .word0 SD_LBA
               ROL .word0 (SD_LBA+1)
               ROL .word0 (SD_LBA+2)
               ROL .word0 (SD_LBA+3)
               DEX
               BNE SGCS_V1_SHL$

SGCS_CHECK_NZ$:
               LDA .word0 SD_LBA
               ORA .word0 (SD_LBA+1)
               ORA .word0 (SD_LBA+2)
               ORA .word0 (SD_LBA+3)
               BNE SGCS_DONE$
SGCS_FALLBACK$:
               ; Default to 65,536 sectors (32 MiB = $00010000)
               REP #0x20
               STZ .word0 SD_LBA
               LDA ##0x0001
               STA .word0 (SD_LBA+2)
               SEP #0x20
SGCS_DONE$:    RTS

; ----------------------------------------------------------------------------
; FAT_FORMAT_VOLUME: Write Standard MBR (LBA 0) + FAT16 Volume (LBA 2048+)
; Geometry: Auto-sizes up to 4 GiB (8,388,608 sectors, 64 KiB clusters / SPC=128)
;           Partition 1 at LBA 2048, 2 FATs, 512 root entries (32 sectors)
; INPUT:  CS asserted via SD_SELECT
; OUTPUT: Carry Clear = Formatted & Mounted, Carry Set = I/O Error
; ----------------------------------------------------------------------------
FAT_FORMAT_VOLUME:
               ; --- 0. Read existing LBA 0 into SD_OUT_BUF to preserve Partitions 2-4 ---
               SEP #0x30
               STZ .word0 SD_LBA
               STZ .word0 (SD_LBA+1)
               STZ .word0 (SD_LBA+2)
               STZ .word0 (SD_LBA+3)
               LDA #.byte0 SD_OUT_BUF
               STA dp:DST_PTR
               LDA #.byte1 SD_OUT_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_READ_SECTOR_LBA
               BCS FFV_CLR_MBR$
               LDA .word0 (SD_OUT_BUF+510)
               CMP #0x55
               BNE FFV_CLR_MBR$
               LDA .word0 (SD_OUT_BUF+511)
               CMP #0xAA
               BNE FFV_CLR_MBR$
               LDA .word0 SD_OUT_BUF
               CMP #0xEB
               BEQ FFV_CHK_VBR0$
               CMP #0xE9
               BNE FFV_MBR_OK$
FFV_CHK_VBR0$: REP #0x20
               LDA .word0 (SD_OUT_BUF+11)
               CMP ##512
               SEP #0x20
               BNE FFV_MBR_OK$
FFV_CLR_MBR$:  LDX #0
FFV_CLR_L$:    STZ .word0 (SD_OUT_BUF+446),X
               INX
               CPX #64
               BNE FFV_CLR_L$
FFV_MBR_OK$:
               ; Query card sector count into SD_LBA+0..3
               JSR .kbank SD_GET_CARD_SECTORS

               ; Cap CardSectors at 4 GiB = 8,388,608 sectors ($00800000)
               REP #0x20
               LDA .word0 (SD_LBA+2)
               CMP ##0x0080
               BCC FFV_NOT_OVER$
               BNE FFV_CAP_4G$
               LDA .word0 SD_LBA
               BEQ FFV_NOT_OVER$
FFV_CAP_4G$:   STZ .word0 SD_LBA
               LDA ##0x0080
               STA .word0 (SD_LBA+2)
FFV_NOT_OVER$: ; Enforce minimum 8,192 sectors (4 MiB) so FAT16 cluster count >= 4085
               LDA .word0 (SD_LBA+2)
               BNE FFV_SIZE_OK$
               LDA .word0 SD_LBA
               CMP ##8192
               BCS FFV_SIZE_OK$
               LDA ##8192
               STA .word0 SD_LBA
FFV_SIZE_OK$:  ; Cap Partition 1 end LBA below any preserved Partition 2-4 start LBA
               SEP #0x30
               LDY #16
FFV_P24_LOOP$: LDA .word0 (SD_OUT_BUF+446+4),Y
               BEQ FFV_P24_NEXT$
               REP #0x20
               LDA .word0 (SD_OUT_BUF+446+10),Y
               BNE FFV_P24_CMP$
               LDA .word0 (SD_OUT_BUF+446+8),Y
               CMP ##2049
               BCC FFV_P24_N8$
FFV_P24_CMP$:  LDA .word0 (SD_OUT_BUF+446+10),Y
               CMP .word0 (SD_LBA+2)
               BCC FFV_P24_CAP$
               BNE FFV_P24_N8$
               LDA .word0 (SD_OUT_BUF+446+8),Y
               CMP .word0 SD_LBA
               BCS FFV_P24_N8$
FFV_P24_CAP$:  LDA .word0 (SD_OUT_BUF+446+8),Y
               STA .word0 SD_LBA
               LDA .word0 (SD_OUT_BUF+446+10),Y
               STA .word0 (SD_LBA+2)
FFV_P24_N8$:   SEP #0x20
FFV_P24_NEXT$: TYA
               CLC
               ADC #16
               TAY
               CPY #64
               BNE FFV_P24_LOOP$
               REP #0x20
               ; PartSectors (32-bit) = CardSectors - 2048 -> store in FAT_PART_LBA+0..3
               LDA .word0 SD_LBA
               SEC
               SBC ##2048
               STA .word0 FAT_PART_LBA
               LDA .word0 (SD_LBA+2)
               SBC ##0
               STA .word0 (FAT_PART_LBA+2)

               ; Choose SPC (8, 16, 32, 64, or 128) so (PartSectors / SPC) <= 65524
               SEP #0x20
               LDA #8
               STA .word0 FAT_SEC_PER_CLUS
FFV_SPC_LOOP$: REP #0x20
               LDA .word0 FAT_PART_LBA
               STA .word0 TMP_MUL
               LDA .word0 (FAT_PART_LBA+2)
               STA .word0 (TMP_MUL+2)
               SEP #0x20
               LDA .word0 FAT_SEC_PER_CLUS
               STA .word0 TMP_X
FFV_SPC_DIV$:  LSR .word0 TMP_X
               BEQ FFV_SPC_CHK$
               REP #0x20
               LSR .word0 (TMP_MUL+2)
               ROR .word0 TMP_MUL
               SEP #0x20
               BRA FFV_SPC_DIV$
FFV_SPC_CHK$:  REP #0x20
               LDA .word0 (TMP_MUL+2)
               BNE FFV_SPC_DBL$
               LDA .word0 TMP_MUL
               CMP ##65525
               BCC FFV_SPC_DONE$
FFV_SPC_DBL$:  SEP #0x20
               ASL .word0 FAT_SEC_PER_CLUS
               BRA FFV_SPC_LOOP$
FFV_SPC_DONE$: ; TMP_MUL = approx DataClusters (1..65524)
               ; Compute FATSz16 = ceil((TMP_MUL + 2) / 256), min 32
               LDA .word0 TMP_MUL
               CLC
               ADC ##257                        ; +2 reserved entries +255 round-up
               SEP #0x20
               XBA                              ; High byte = ceil((clusters + 2) / 256)
               CMP #32
               BCS FFV_FSZ_SAVE$
               LDA #32
FFV_FSZ_SAVE$: STA .word0 FAT_SECT_PER_FAT
               STZ .word0 (FAT_SECT_PER_FAT+1)
               LDA .word0 (FAT_PART_LBA+2)
               BNE FFV_FSZ_CAP$                 ; For >= 32 MiB (>= 65536 sectors), check carry
               BRA FFV_FSZ_OK$
FFV_FSZ_CAP$:  ; Note: if TMP_MUL + 257 overflowed 16 bits (clusters >= 65279), FATSz16 = 256
               REP #0x20
               LDA .word0 TMP_MUL
               CMP ##65279
               SEP #0x20
               BCC FFV_FSZ_OK$
               STZ .word0 FAT_SECT_PER_FAT
               LDA #1
               STA .word0 (FAT_SECT_PER_FAT+1)  ; FATSz16 = 256 sectors

FFV_FSZ_OK$:   ; --- 1. Build & Write MBR at LBA 0 ---
               JSR .kbank FAT_ZERO_FAT_DIR_SEC_BUF
               REP #0x20
               LDA ##0xFE90                     ; NOP; BRA -2
               STA .word0 FAT_DIR_SEC_BUF
               LDA ##0xAA55                     ; Little-endian $55, $AA at +510..+511
               STA .word0 (FAT_DIR_SEC_BUF+510)
               ; Partition 1 at offset 446 ($1BE): Type $06 (FAT16B), StartLBA=2048, Size=FAT_PART_LBA
               LDA ##0x2120                     ; Head 32, Sector 33
               STA .word0 (FAT_DIR_SEC_BUF+446+1)
               LDA ##0x0600                     ; Cyl 0, Type $06 (FAT16B)
               STA .word0 (FAT_DIR_SEC_BUF+446+3)
               LDA ##0xFFFE                     ; End Head 254, End Sector 63
               STA .word0 (FAT_DIR_SEC_BUF+446+5)
               LDA ##0x0800                     ; StartLBA = 2048 ($00000800)
               STA .word0 (FAT_DIR_SEC_BUF+446+8)
               STZ .word0 (FAT_DIR_SEC_BUF+446+10)
               LDA .word0 FAT_PART_LBA          ; NumSectors low
               STA .word0 (FAT_DIR_SEC_BUF+446+12)
               LDA .word0 (FAT_PART_LBA+2)      ; NumSectors high
               STA .word0 (FAT_DIR_SEC_BUF+446+14)
               STZ .word0 SD_LBA
               STZ .word0 (SD_LBA+2)
               SEP #0x30
               ; Restore Partition 1 boot flag ($00/$80) and Partitions 2-4 (48 bytes)
               LDA .word0 (SD_OUT_BUF+446)
               AND #0x80
               STA .word0 (FAT_DIR_SEC_BUF+446)
               LDX #0
FFV_RST_P24$:  LDA .word0 (SD_OUT_BUF+462),X
               STA .word0 (FAT_DIR_SEC_BUF+462),X
               INX
               CPX #48
               BNE FFV_RST_P24$

               LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FFV_VBR$
               JMP .kbank FFV_ERR$

FFV_VBR$:      ; --- 2. Build & Write FAT16 VBR / BPB at LBA 2048 ---
               JSR .kbank FAT_ZERO_FAT_DIR_SEC_BUF
               LDX #0
FFV_CPY_VBR$:  LDA long:FAT16_VBR_HDR,X
               STA .word0 FAT_DIR_SEC_BUF,X
               INX
               CPX #62
               BNE FFV_CPY_VBR$

               ; Patch dynamic SecPerClus, TotSec16/TotSec32, and FATSz16 into BPB
               LDA .word0 FAT_SEC_PER_CLUS
               STA .word0 (FAT_DIR_SEC_BUF+13)
               REP #0x20
               LDA .word0 FAT_SECT_PER_FAT
               STA .word0 (FAT_DIR_SEC_BUF+22)
               LDA .word0 (FAT_PART_LBA+2)
               BNE FFV_BPB_TS32$
               LDA .word0 FAT_PART_LBA
               STA .word0 (FAT_DIR_SEC_BUF+19)  ; TotSec16 = PartSectors (< 65536)
               STZ .word0 (FAT_DIR_SEC_BUF+32)
               STZ .word0 (FAT_DIR_SEC_BUF+34)
               BRA FFV_BPB_SIG$
FFV_BPB_TS32$: STZ .word0 (FAT_DIR_SEC_BUF+19)  ; TotSec16 = 0
               LDA .word0 FAT_PART_LBA
               STA .word0 (FAT_DIR_SEC_BUF+32)  ; TotSec32 low
               LDA .word0 (FAT_PART_LBA+2)
               STA .word0 (FAT_DIR_SEC_BUF+34)  ; TotSec32 high
FFV_BPB_SIG$:  LDA ##0xAA55
               STA .word0 (FAT_DIR_SEC_BUF+510)
               LDA ##2048
               STA .word0 SD_LBA
               STZ .word0 (SD_LBA+2)
               SEP #0x20

               LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FFV_FATS$
               JMP .kbank FFV_ERR$

FFV_FATS$:     ; --- 3. Initialize FAT #1 (2049) and FAT #2 (2049 + FATSz16) ---
               JSR .kbank FAT_ZERO_FAT_DIR_SEC_BUF
               REP #0x20
               LDA ##0xFFF8
               STA .word0 FAT_DIR_SEC_BUF
               LDA ##0xFFFF
               STA .word0 (FAT_DIR_SEC_BUF+2)
               LDA ##2049
               STA .word0 SD_LBA
               STZ .word0 (SD_LBA+2)
               SEP #0x20

               LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FFV_WOK1$
               JMP .kbank FFV_ERR$
FFV_WOK1$:

               REP #0x20
               LDA ##2049
               CLC
               ADC .word0 FAT_SECT_PER_FAT
               STA .word0 SD_LBA
               SEP #0x20
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FFV_WOK2$
               JMP .kbank FFV_ERR$
FFV_WOK2$:

               ; Zero-fill remaining FAT #1 sectors: 2050 .. (2049 + FATSz16 - 1)
               JSR .kbank FAT_ZERO_FAT_DIR_SEC_BUF
               REP #0x20
               LDA ##2049
               CLC
               ADC .word0 FAT_SECT_PER_FAT
               STA .word0 TMP_MUL               ; End LBA (exclusive) for FAT #1
               LDA ##2050
               STA .word0 SD_LBA
               SEP #0x20
FFV_Z_FAT1$:   LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FFV_WOK3$
               JMP .kbank FFV_ERR$
FFV_WOK3$:
               REP #0x20
               INC .word0 SD_LBA
               LDA .word0 SD_LBA
               CMP .word0 TMP_MUL
               SEP #0x20
               BNE FFV_Z_FAT1$

               ; Zero-fill FAT #2 tail + all 32 Root Dir sectors:
               ; Start = 2050 + FATSz16, End (exclusive) = 2049 + 2*FATSz16 + 32
               REP #0x20
               LDA .word0 TMP_MUL
               CLC
               ADC ##1
               STA .word0 SD_LBA                ; 2050 + FATSz16
               LDA .word0 TMP_MUL
               CLC
               ADC .word0 FAT_SECT_PER_FAT
               ADC ##32
               STA .word0 TMP_MUL               ; 2049 + 2*FATSz16 + 32
               SEP #0x20
FFV_Z_REST$:   LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FFV_WOK4$
               JMP .kbank FFV_ERR$
FFV_WOK4$:
               REP #0x20
               INC .word0 SD_LBA
               LDA .word0 SD_LBA
               CMP .word0 TMP_MUL
               SEP #0x20
               BNE FFV_Z_REST$

               ; --- 4. Mount newly formatted FAT16 volume ---
               JSR .kbank FAT_MOUNT
               RTS

FFV_ERR$:      SEC
               RTS

; Standard 62-byte FAT16 VBR/BPB Header Template (for LBA 2048)
FAT16_VBR_HDR:
               .byte 0xEB, 0x3C, 0x90           ; 0x00: JMP +3C; NOP
               .ascii "AIM65NEO"                ; 0x03: OEM Name (8 bytes)
               .byte 0x00, 0x02                 ; 0x0B: BytesPerSec = 512
               .byte 0x08                       ; 0x0D: SecPerClus = 8 (4 KiB clusters)
               .byte 0x01, 0x00                 ; 0x0E: RsvdSecCnt = 1
               .byte 0x02                       ; 0x10: NumFATs = 2
               .byte 0x00, 0x02                 ; 0x11: RootEntCnt = 512 (32 sectors)
               .byte 0x00, 0xF8                 ; 0x13: TotSec16 = 63488 (65536 - 2048)
               .byte 0xF8                       ; 0x15: Media = 0xF8 (Fixed disk)
               .byte 0x20, 0x00                 ; 0x16: FATSz16 = 32 sectors
               .byte 0x3F, 0x00                 ; 0x18: SecPerTrk = 63
               .byte 0xFF, 0x00                 ; 0x1A: NumHeads = 255
               .byte 0x00, 0x08, 0x00, 0x00     ; 0x1C: HiddSec = 2048
               .byte 0x00, 0x00, 0x00, 0x00     ; 0x20: TotSec32 = 0
               .byte 0x80                       ; 0x24: DrvNum = 0x80
               .byte 0x00                       ; 0x25: Reserved1 = 0
               .byte 0x29                       ; 0x26: BootSig = 0x29
               .byte 0x25, 0x11, 0x26, 0x20     ; 0x27: VolID = 0x20261125
               .ascii "AIM-65 NEO "             ; 0x2B: VolLab (11 bytes)
               .ascii "FAT16   "                ; 0x36: FilSysType (8 bytes)

; ============================================================================
; FAT16 FILESYSTEM LAYER - PHASE 3 (CLUSTER CHAIN ENGINE)
; (FAT_FLUSH_WIN, FAT_GET_ENTRY, FAT_SET_ENTRY, FAT_CLUSTER_TO_LBA,
;  FAT_ALLOC_CLUSTER, FAT_FREE_CHAIN)
; ============================================================================

; ----------------------------------------------------------------------------
; FAT_FLUSH_WIN: Write dirty FAT_WIN_BUF back to FAT #1 and FAT #2
; INPUT:  CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK, Carry Set = I/O Error
; ----------------------------------------------------------------------------
FAT_FLUSH_WIN:
               LDA .word0 FAT_WIN_DIRTY
               BNE FFW_DIRTY$
               CLC
               RTS

FFW_DIRTY$:    ; Check FAT_WIN_SEC high word == 0 (valid cached sector)
               REP #0x20
               LDA .word0 (FAT_WIN_SEC+2)
               BNE FFW_CLEAN_16$
               ; Compute SD_LBA = FAT_FAT1_LBA + FAT_WIN_SEC
               LDA .word0 FAT_FAT1_LBA
               CLC
               ADC .word0 FAT_WIN_SEC
               STA .word0 SD_LBA
               LDA .word0 (FAT_FAT1_LBA+2)
               ADC ##0
               STA .word0 (SD_LBA+2)
               SEP #0x20

               LDA #.byte0 FAT_WIN_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_WIN_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCS FFW_ERR$

               ; Mirror to FAT #2 if FAT_NUM_FATS == 2
               LDA .word0 FAT_NUM_FATS
               CMP #2
               BNE FFW_DONE$

               REP #0x20
               LDA .word0 FAT_FAT2_LBA
               CLC
               ADC .word0 FAT_WIN_SEC
               STA .word0 SD_LBA
               LDA .word0 (FAT_FAT2_LBA+2)
               ADC ##0
               STA .word0 (SD_LBA+2)
               SEP #0x20

               LDA #.byte0 FAT_WIN_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_WIN_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCS FFW_ERR$

FFW_DONE$:     STZ .word0 FAT_WIN_DIRTY
               CLC
               RTS

FFW_CLEAN_16$: SEP #0x20
               STZ .word0 FAT_WIN_DIRTY
               CLC
               RTS

FFW_ERR$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_LOAD_WIN: Validate FAT_CLUS_ARG (2..FAT_MAX_CLUSTER), ensure its FAT
;               sector is loaded in FAT_WIN_BUF, and return byte offset in X.
; INPUT:  FAT_CLUS_ARG = 16-bit cluster number
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK, 16-bit X = byte offset (0..510) in FAT_WIN_BUF
;         Carry Set   = Invalid cluster or I/O error (X restored to 8-bit)
; ----------------------------------------------------------------------------
FAT_LOAD_WIN:
               LDA .word0 FAT_MOUNTED
               BEQ FLW_ERR$

               REP #0x30                ; 16-bit A, X, Y
               LDA .word0 FAT_CLUS_ARG
               CMP ##2
               BCC FLW_ERR_16$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FLW_RANGE_OK$
               BCS FLW_ERR_16$

FLW_RANGE_OK$: ; Target FAT sector offset = FAT_CLUS_ARG >> 8
               XBA
               AND ##0x00FF
               STA .word0 TMP_MUL       ; TMP_MUL = target FAT sector offset

               ; Check if FAT_WIN_SEC already holds TMP_MUL
               LDA .word0 (FAT_WIN_SEC+2)
               BNE FLW_MISS$
               LDA .word0 FAT_WIN_SEC
               CMP .word0 TMP_MUL
               BEQ FLW_HIT$

FLW_MISS$:     SEP #0x30                ; 8-bit mode for FAT_FLUSH_WIN / SD_READ_SECTOR_LBA
               JSR .kbank FAT_FLUSH_WIN
               BCS FLW_ERR$

               REP #0x20
               LDA .word0 TMP_MUL
               STA .word0 FAT_WIN_SEC
               STZ .word0 (FAT_WIN_SEC+2)
               CLC
               ADC .word0 FAT_FAT1_LBA
               STA .word0 SD_LBA
               LDA .word0 (FAT_FAT1_LBA+2)
               ADC ##0
               STA .word0 (SD_LBA+2)
               SEP #0x20

               LDA #.byte0 FAT_WIN_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_WIN_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_READ_SECTOR_LBA
               BCS FLW_INVAL$

               REP #0x30                ; 16-bit A, X, Y

FLW_HIT$:      ; X = (FAT_CLUS_ARG & 0x00FF) << 1
               LDA .word0 FAT_CLUS_ARG
               AND ##0x00FF
               ASL A
               TAX
               CLC
               RTS

FLW_INVAL$:    REP #0x20
               LDA ##0xFFFF
               STA .word0 FAT_WIN_SEC
               STA .word0 (FAT_WIN_SEC+2)
               SEP #0x20
               SEC
               RTS

FLW_ERR_16$:   SEP #0x30
FLW_ERR$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_GET_ENTRY: Read 16-bit FAT entry for FAT_CLUS_ARG into FAT_CLUS_VAL
; INPUT:  FAT_CLUS_ARG = cluster number (2..FAT_MAX_CLUSTER)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK (FAT_CLUS_VAL = 16-bit entry)
;         Carry Set   = Error
; ----------------------------------------------------------------------------
FAT_GET_ENTRY:
               JSR .kbank FAT_LOAD_WIN
               BCS FGE_ERR$
               ; 16-bit A, X, Y active on Carry Clear from FAT_LOAD_WIN
               LDA .word0 FAT_WIN_BUF,X
               STA .word0 FAT_CLUS_VAL
               SEP #0x30
               CLC
               RTS
FGE_ERR$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_SET_ENTRY: Write 16-bit FAT_CLUS_VAL into FAT entry for FAT_CLUS_ARG
; INPUT:  FAT_CLUS_ARG = cluster number (2..FAT_MAX_CLUSTER)
;         FAT_CLUS_VAL = 16-bit value to store
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK (FAT_WIN_DIRTY = 1), Carry Set = Error
; ----------------------------------------------------------------------------
FAT_SET_ENTRY:
               JSR .kbank FAT_LOAD_WIN
               BCS FSE_ERR$
               ; 16-bit A, X, Y active on Carry Clear from FAT_LOAD_WIN
               LDA .word0 FAT_CLUS_VAL
               STA .word0 FAT_WIN_BUF,X
               SEP #0x30
               LDA #1
               STA .word0 FAT_WIN_DIRTY
               CLC
               RTS
FSE_ERR$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_CLUSTER_TO_LBA: Convert 16-bit FAT_CLUS_ARG (2..FAT_MAX_CLUSTER) -> SD_LBA
; Formula: SD_LBA = FAT_DATA_LBA + ((FAT_CLUS_ARG - 2) * FAT_SEC_PER_CLUS)
; OUTPUT: Carry Clear = OK (SD_LBA+0..3 populated), Carry Set = Invalid cluster
; ----------------------------------------------------------------------------
FAT_CLUSTER_TO_LBA:
               REP #0x20
               LDA .word0 FAT_CLUS_ARG
               CMP ##2
               BCC FCTL_ERR_16$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FCTL_OK$
               BCS FCTL_ERR_16$

FCTL_OK$:      SEC
               SBC ##2
               STA .word0 SD_LBA
               STZ .word0 (SD_LBA+2)
               SEP #0x20

               LDA .word0 FAT_SEC_PER_CLUS
               STA .word0 TMP_X
FCTL_MUL$:     LSR .word0 TMP_X
               BEQ FCTL_ADD$
               REP #0x20
               ASL .word0 SD_LBA
               ROL .word0 (SD_LBA+2)
               SEP #0x20
               BRA FCTL_MUL$

FCTL_ADD$:     REP #0x20
               LDA .word0 SD_LBA
               CLC
               ADC .word0 FAT_DATA_LBA
               STA .word0 SD_LBA
               LDA .word0 (SD_LBA+2)
               ADC .word0 (FAT_DATA_LBA+2)
               STA .word0 (SD_LBA+2)
               SEP #0x20
               CLC
               RTS

FCTL_ERR_16$:  SEP #0x20
               SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_ALLOC_CLUSTER: Allocate a free cluster, mark EOC ($FFFF), optionally link
;                    from FAT_PREV_CLUS, and flush FAT window to FAT1 & FAT2.
; INPUT:  FAT_PREV_CLUS = 0 (new chain head) or previous cluster (2..FAT_MAX_CLUSTER)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK (FAT_CLUS_ARG = FAT_CLUS_VAL = allocated cluster)
;         Carry Set   = Disk full or I/O error
; ----------------------------------------------------------------------------
FAT_ALLOC_CLUSTER:
               LDA .word0 FAT_MOUNTED
               BNE FAC_MNT_OK$
               BRL FAC_ERR$

FAC_MNT_OK$:   REP #0x20
               LDA .word0 FAT_NEXT_FREE
               CMP ##2
               BCC FAC_RST_HINT$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FAC_HINT_OK$
               BCC FAC_HINT_OK$
FAC_RST_HINT$: LDA ##2
FAC_HINT_OK$:  STA .word0 FAT_CLUS_ARG
               STA .word0 FAT_ALLOC_START
               SEP #0x20

FAC_SCAN$:     JSR .kbank FAT_GET_ENTRY
               BCS FAC_ERR$

               REP #0x20
               LDA .word0 FAT_CLUS_VAL
               BEQ FAC_FOUND$

               LDA .word0 FAT_CLUS_ARG
               INC A
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FAC_WRAP_OK$
               BCC FAC_WRAP_OK$
               LDA ##2                  ; Wrap around from FAT_MAX_CLUSTER -> cluster 2
FAC_WRAP_OK$:  STA .word0 FAT_CLUS_ARG
               CMP .word0 FAT_ALLOC_START
               BNE FAC_NEXT_8$
               SEP #0x20
               SEC                      ; Wrapped full circle -> Disk full
               RTS

FAC_NEXT_8$:   SEP #0x20
               BRA FAC_SCAN$

FAC_FOUND$:    ; Advance FAT_NEXT_FREE = allocated + 1 (wrapped)
               LDA .word0 FAT_CLUS_ARG
               INC A
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FAC_SV_HINT$
               BCC FAC_SV_HINT$
               LDA ##2
FAC_SV_HINT$:  STA .word0 FAT_NEXT_FREE

               ; Mark allocated cluster as EOC ($FFFF)
               LDA ##0xFFFF
               STA .word0 FAT_CLUS_VAL
               SEP #0x20
               JSR .kbank FAT_SET_ENTRY
               BCS FAC_ERR$

               ; Save newly allocated cluster on stack (FAT_LOAD_WIN clobbers TMP_MUL)
               REP #0x20
               LDA .word0 FAT_CLUS_ARG
               PHA

               ; If FAT_PREV_CLUS != 0, link FAT[FAT_PREV_CLUS] = allocated cluster
               LDA .word0 FAT_PREV_CLUS
               BEQ FAC_DONE_16$
               STA .word0 FAT_CLUS_ARG
               LDA 1,S
               STA .word0 FAT_CLUS_VAL
               SEP #0x20
               JSR .kbank FAT_SET_ENTRY
               BCS FAC_ERR_POP$
               REP #0x20

FAC_DONE_16$:  ; Defer FAT_FLUSH_WIN until FAT window eviction (FLW_MISS$) or commit
               PLA
               STA .word0 FAT_CLUS_ARG
               STA .word0 FAT_CLUS_VAL
               SEP #0x20
               CLC
               RTS

FAC_ERR_POP$:  REP #0x20
               PLA
               SEP #0x20
FAC_ERR$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_FREE_CHAIN: Free an entire cluster chain starting at FAT_CLUS_ARG
; INPUT:  FAT_CLUS_ARG = starting cluster (0 = no-op, 2..FAT_MAX_CLUSTER = head)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK, Carry Set = I/O Error
; ----------------------------------------------------------------------------
FAT_FREE_CHAIN:
               LDA .word0 FAT_MOUNTED
               BEQ FFC_ERR$

               REP #0x20
               LDA .word0 FAT_CLUS_ARG
               BEQ FFC_DONE_16$
               CMP ##2
               BCC FFC_DONE_16$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FFC_LOOP_16$
               BCS FFC_DONE_16$

FFC_LOOP_16$:  SEP #0x20
               JSR .kbank FAT_GET_ENTRY
               BCS FFC_ERR$

               ; Save next cluster on stack (FAT_LOAD_WIN clobbers TMP_MUL), clear current entry
               REP #0x20
               LDA .word0 FAT_CLUS_VAL
               PHA
               LDA .word0 FAT_NEXT_FREE
               CMP ##2
               BCC FFC_UPD_HINT$
               LDA .word0 FAT_CLUS_ARG
               CMP .word0 FAT_NEXT_FREE
               BCS FFC_KEEP_HINT$
FFC_UPD_HINT$: LDA .word0 FAT_CLUS_ARG
               STA .word0 FAT_NEXT_FREE
FFC_KEEP_HINT$:STZ .word0 FAT_CLUS_VAL
               SEP #0x20
               JSR .kbank FAT_SET_ENTRY
               BCS FFC_ERR_POP$

               ; Check if next cluster is in valid range 2..FAT_MAX_CLUSTER
               REP #0x20
               PLA
               CMP ##2
               BCC FFC_FLUSH_16$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FFC_ADV$
               BCS FFC_FLUSH_16$
FFC_ADV$:      STA .word0 FAT_CLUS_ARG
               BRA FFC_LOOP_16$

FFC_FLUSH_16$: SEP #0x20
               JSR .kbank FAT_FLUSH_WIN
               RTS

FFC_DONE_16$:  SEP #0x20
               CLC
               RTS

FFC_ERR_POP$:  REP #0x20
               PLA
               SEP #0x20
FFC_ERR$:      SEC
               RTS

; ============================================================================
; FAT16 FILESYSTEM LAYER - PHASE 4
; (8.3 Filename Normalization, Directory Search & Creation, FAT_VIEW_DIR)
; ============================================================================

; ----------------------------------------------------------------------------
; FAT_NORM_83: Normalize 11-byte raw NAME buffer into uppercase space-padded
;              11-byte FAT 8.3 format in FAT_NAME_BUF.
; INPUT:  NAME (11 bytes, e.g. "bank2.bin  ", "hello      ", ".", "..")
; OUTPUT: Carry Clear = Valid 8.3 name in FAT_NAME_BUF[0..10]
;         Carry Set   = Empty/invalid filename
; ----------------------------------------------------------------------------
FAT_NORM_83:
               ; Pre-fill FAT_NAME_BUF[0..10] with spaces ($20)
               LDA #' '
               LDX #0
FN83_FILL$:    STA .word0 FAT_NAME_BUF,X
               INX
               CPX #11
               BNE FN83_FILL$

               ; Check special "." and ".." directory names
               LDA .word0 NAME
               CMP #'.'
               BNE FN83_PARSE$
               LDA .word0 (NAME+1)
               BEQ FN83_DOT1$
               CMP #' '
               BEQ FN83_DOT1$
               CMP #'.'
               BEQ FN83_CHK_D2$
               BRL FN83_ERR$
FN83_CHK_D2$:  LDA .word0 (NAME+2)
               BEQ FN83_DOT2$
               CMP #' '
               BEQ FN83_DOT2$
               BRL FN83_ERR$

FN83_DOT1$:    LDA #'.'
               STA .word0 FAT_NAME_BUF
               CLC
               RTS

FN83_DOT2$:    LDA #'.'
               STA .word0 FAT_NAME_BUF
               STA .word0 (FAT_NAME_BUF+1)
               CLC
               RTS

FN83_PARSE$:   LDX #0                   ; Source index into NAME (0..10)
               LDY #0                   ; Destination index into FAT_NAME_BUF (0..7 base, 8..10 ext)

FN83_LOOP$:    CPX #12
               BNE FN83_L1$
               BRL FN83_CHECK$
FN83_L1$:      LDA .word0 NAME,X
               BNE FN83_L2$             ; NUL terminator
               BRL FN83_CHECK$
FN83_L2$:      CMP #' '
               BNE FN83_L3$             ; Trailing space padding
               BRL FN83_CHECK$
FN83_L3$:
               CMP #'.'
               BEQ FN83_DOT_SEP$
               CMP #'*'
               BEQ FN83_STAR$
               CMP #'?'
               BNE FN83_CASE$
               LDA .word0 SD_PATH_FLAGS
               ORA #0x08
               STA .word0 SD_PATH_FLAGS
               LDA #'?'
               BRA FN83_STORE$

FN83_STAR$:    LDA .word0 SD_PATH_FLAGS
               ORA #0x08
               STA .word0 SD_PATH_FLAGS
               TYA
               CMP #8
               BCC FN83_ST_BASE$
               CMP #11
               BCS FN83_NEXT$
               ; Fill remaining extension [Y..10] with '?'
FN83_ST_EXT$:  LDA #'?'
               STA .word0 FAT_NAME_BUF,Y
               INY
               CPY #11
               BNE FN83_ST_EXT$
               BRA FN83_NEXT$
FN83_ST_BASE$: ; Fill remaining base [Y..7] and default ext [8..10] with '?'
               LDA #'?'
               STA .word0 FAT_NAME_BUF,Y
               INY
               CPY #11
               BNE FN83_ST_BASE$
               LDY #0x80
               BRA FN83_NEXT$

FN83_CASE$:    ; Uppercase 'a'..'z' ($61..$7A)
               CMP #'a'
               BCC FN83_STORE$
               CMP #'z'+1
               BCS FN83_STORE$
               SEC
               SBC #0x20

FN83_STORE$:   PHA
               TYA
               CMP #8
               BCC FN83_BASE$
               CMP #11
               BCC FN83_EXT$
               PLA                      ; Overflow past 3-char ext -> ignore
               INX
               BRA FN83_LOOP$

FN83_BASE$:    PLA
               STA .word0 FAT_NAME_BUF,Y
               INY
               CPY #8
               BNE FN83_NEXT$
               ; Saturate base cursor at $80 so extra pre-dot chars don't spill into ext
               LDY #0x80
               BRA FN83_NEXT$

FN83_EXT$:     PLA
               STA .word0 FAT_NAME_BUF,Y
               INY
               BRA FN83_NEXT$

FN83_DOT_SEP$: ; Switch destination cursor to extension offset 8 (only on first dot)
               TYA
               CMP #8
               BCC FN83_SET_EXT$
               CMP #0x80
               BEQ FN83_SET_EXT$
               LDY #11                  ; Already in extension -> stop adding extension chars
               BRA FN83_NEXT$
FN83_SET_EXT$: ; Reset ext [8..10] to spaces in case base had '*'
               LDA #' '
               STA .word0 (FAT_NAME_BUF+8)
               STA .word0 (FAT_NAME_BUF+9)
               STA .word0 (FAT_NAME_BUF+10)
               LDY #8

FN83_NEXT$:    INX
               BRL FN83_LOOP$

FN83_CHECK$:   LDA .word0 FAT_NAME_BUF
               CMP #' '
               BEQ FN83_ERR$
               CLC
               RTS

FN83_ERR$:     SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_DIR_FIRST_SEC: Load first sector of FAT_CUR_DIR_CLUS into FAT_DIR_SEC_BUF
; INPUT:  FAT_CUR_DIR_CLUS (0 = root directory, >=2 = subdirectory cluster)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = Sector loaded into FAT_DIR_SEC_BUF (FAT_DIR_LBA set)
;         Carry Set   = Unmounted or I/O error
; ----------------------------------------------------------------------------
FAT_DIR_FIRST_SEC:
               LDA .word0 FAT_MOUNTED
               BEQ FDFS_ERR$

               STZ .word0 FAT_DIR_SEC_IDX
               REP #0x20
               LDA .word0 FAT_CUR_DIR_CLUS
               STA .word0 FAT_DIR_CLUS
               BNE FDFS_SUBDIR_16$

               ; Root directory: FAT_DIR_LBA = FAT_ROOT_LBA
               LDA .word0 FAT_ROOT_LBA
               STA .word0 FAT_DIR_LBA
               STA .word0 SD_LBA
               LDA .word0 (FAT_ROOT_LBA+2)
               STA .word0 (FAT_DIR_LBA+2)
               STA .word0 (SD_LBA+2)
               SEP #0x20
               BRA FDFS_READ$

FDFS_SUBDIR_16$:
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_CLUSTER_TO_LBA
               BCS FDFS_ERR$
               REP #0x20
               LDA .word0 SD_LBA
               STA .word0 FAT_DIR_LBA
               LDA .word0 (SD_LBA+2)
               STA .word0 (FAT_DIR_LBA+2)
               SEP #0x20

FDFS_READ$:    LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_READ_SECTOR_LBA
               RTS

FDFS_ERR$:     SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_DIR_NEXT_SEC: Advance directory iterator to next sector in FAT_CUR_DIR_CLUS
; INPUT:  FAT_DIR_CLUS, FAT_DIR_SEC_IDX, FAT_DIR_LBA populated by FAT_DIR_FIRST_SEC
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = Next sector loaded into FAT_DIR_SEC_BUF
;         Carry Set   = End of directory (A=0) or I/O error (A=$FF)
; ----------------------------------------------------------------------------
FAT_DIR_NEXT_SEC:
               INC .word0 FAT_DIR_SEC_IDX
               REP #0x20
               LDA .word0 FAT_DIR_CLUS
               BNE FDNS_SUBDIR_16$

               ; Root directory: check FAT_DIR_SEC_IDX < FAT_ROOT_SECTS
               LDA .word0 FAT_DIR_SEC_IDX
               AND ##0x00FF
               CMP .word0 FAT_ROOT_SECTS
               BCS FDNS_END_16$
               BRA FDNS_INC_LBA_16$

FDNS_SUBDIR_16$:
               SEP #0x20
               LDA .word0 FAT_DIR_SEC_IDX
               CMP .word0 FAT_SEC_PER_CLUS
               BCC FDNS_INC_LBA_8$

               ; Crossed cluster boundary -> follow FAT chain from FAT_DIR_CLUS
               STZ .word0 FAT_DIR_SEC_IDX
               REP #0x20
               LDA .word0 FAT_DIR_CLUS
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_GET_ENTRY
               BCS FDNS_IOERR$

               REP #0x20
               LDA .word0 FAT_CLUS_VAL
               CMP ##2
               BCC FDNS_END_16$
               CMP .word0 FAT_MAX_CLUSTER
               BEQ FDNS_NEXT_CLUS_16$
               BCS FDNS_END_16$

FDNS_NEXT_CLUS_16$:
               STA .word0 FAT_DIR_CLUS
               STA .word0 FAT_CLUS_ARG
               SEP #0x20
               JSR .kbank FAT_CLUSTER_TO_LBA
               BCS FDNS_IOERR$
               REP #0x20
               LDA .word0 SD_LBA
               STA .word0 FAT_DIR_LBA
               LDA .word0 (SD_LBA+2)
               STA .word0 (FAT_DIR_LBA+2)
               SEP #0x20
               BRA FDNS_READ$

FDNS_INC_LBA_8$:
               REP #0x20
FDNS_INC_LBA_16$:
               LDA .word0 FAT_DIR_LBA
               CLC
               ADC ##1
               STA .word0 FAT_DIR_LBA
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_LBA+2)
               ADC ##0
               STA .word0 (FAT_DIR_LBA+2)
               STA .word0 (SD_LBA+2)
               SEP #0x20

FDNS_READ$:    LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_READ_SECTOR_LBA
               BCS FDNS_IOERR$
               CLC
               RTS

FDNS_END_16$:  SEP #0x20
               LDA #0
               SEC
               RTS

FDNS_IOERR$:   LDA #0xFF
               SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_FIND_ENTRY: Search FAT_CUR_DIR_CLUS for normalized 11-byte FAT_NAME_BUF
; INPUT:  FAT_NAME_BUF (11-byte uppercase 8.3 name)
;         FAT_CUR_DIR_CLUS (0 = root, >=2 = subdirectory cluster)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = Found:
;           FAT_DIR_SEC_BUF holds containing sector
;           FAT_DIR_LBA  = 32-bit LBA of directory sector
;           FAT_DIR_OFF  = 16-bit byte offset (0..480) in FAT_DIR_SEC_BUF
;           FAT_ENT_ATTR = attribute byte (+11)
;           FAT_ENT_CLUS = 16-bit starting cluster (+26..+27)
;           FAT_ENT_SIZE = 32-bit file size (+28..+31)
;         Carry Set   = Not found or I/O error
; ----------------------------------------------------------------------------
FAT_FIND_ENTRY:
               JSR .kbank FAT_DIR_FIRST_SEC
               BCS FFE_NOT_FOUND$

FFE_SEC_LOOP$: REP #0x30                ; 16-bit A, X, Y
               LDX ##0                  ; Byte offset 0..480 in FAT_DIR_SEC_BUF

FFE_ENT_LOOP$: STX .word0 FAT_DIR_OFF
               SEP #0x20                ; 8-bit A, 16-bit X, Y
               LDA .word0 FAT_DIR_SEC_BUF,X
               BEQ FFE_EOD_16$          ; $00 = end of directory
               CMP #0xE5
               BEQ FFE_NEXT_ENT$        ; $E5 = deleted entry

               ; Skip VFAT LFN ($0F) and Volume Label ($08)
               LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x0F
               CMP #0x0F
               BEQ FFE_NEXT_ENT$
               LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x08
               BNE FFE_NEXT_ENT$

               ; Compare 11 bytes of filename
               LDY ##0
FFE_CMP_L$:    LDA .word0 FAT_DIR_SEC_BUF,X
               CMP .word0 FAT_NAME_BUF,Y
               BNE FFE_NEXT_ENT$
               INX
               INY
               CPY ##11
               BNE FFE_CMP_L$

               ; Match! Extract metadata from entry at FAT_DIR_OFF
               LDX .word0 FAT_DIR_OFF
               LDA .word0 (FAT_DIR_SEC_BUF+11),X
               STA .word0 FAT_ENT_ATTR
               REP #0x20
               LDA .word0 (FAT_DIR_SEC_BUF+26),X
               STA .word0 FAT_ENT_CLUS
               LDA .word0 (FAT_DIR_SEC_BUF+28),X
               STA .word0 FAT_ENT_SIZE
               LDA .word0 (FAT_DIR_SEC_BUF+30),X
               STA .word0 (FAT_ENT_SIZE+2)
               SEP #0x30
               CLC
               RTS

FFE_NEXT_ENT$: REP #0x20
               LDA .word0 FAT_DIR_OFF
               CLC
               ADC ##32
               TAX
               CPX ##512
               BNE FFE_ENT_LOOP$

               SEP #0x30
               JSR .kbank FAT_DIR_NEXT_SEC
               BCC FFE_SEC_LOOP$
               RTS

FFE_EOD_16$:   SEP #0x30
FFE_NOT_FOUND$:SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_CREATE_ENTRY: Create or overwrite a 32-byte FAT16 directory entry in
;                   FAT_CUR_DIR_CLUS.
; INPUT:  FAT_NAME_BUF (11-byte normalized 8.3 name)
;         FAT_ENT_ATTR (attribute byte: $20 = file, $10 = directory)
;         FAT_ENT_CLUS (16-bit start cluster)
;         FAT_ENT_SIZE (32-bit byte size)
;         FAT_CUR_DIR_CLUS (0 = root, >=2 = subdirectory cluster)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = Written to SD (FAT_DIR_LBA / FAT_DIR_OFF set)
;         Carry Set   = Directory full or I/O error
; ----------------------------------------------------------------------------
FAT_CREATE_ENTRY:
               ; Preserve caller's desired ATTR, CLUS, SIZE (FAT_FIND_ENTRY overwrites them on hit)
               LDA .word0 FAT_ENT_ATTR
               PHA
               REP #0x20
               LDA .word0 FAT_ENT_CLUS
               PHA
               LDA .word0 FAT_ENT_SIZE
               PHA
               LDA .word0 (FAT_ENT_SIZE+2)
               PHA
               SEP #0x20

               JSR .kbank FAT_FIND_ENTRY
               BCS FCE_NEW_SLOT$

               ; Existing entry found at FAT_DIR_LBA / FAT_DIR_OFF -> restore fields & overwrite
               REP #0x20
               PLA
               STA .word0 (FAT_ENT_SIZE+2)
               PLA
               STA .word0 FAT_ENT_SIZE
               PLA
               STA .word0 FAT_ENT_CLUS
               SEP #0x20
               PLA
               STA .word0 FAT_ENT_ATTR
               JMP .kbank FCE_WRITE_SLOT$

FCE_NEW_SLOT$: ; Restore caller's desired ATTR, CLUS, SIZE
               REP #0x20
               PLA
               STA .word0 (FAT_ENT_SIZE+2)
               PLA
               STA .word0 FAT_ENT_SIZE
               PLA
               STA .word0 FAT_ENT_CLUS
               SEP #0x20
               PLA
               STA .word0 FAT_ENT_ATTR

               ; Scan FAT_CUR_DIR_CLUS for first free ($00 or $E5) slot
               JSR .kbank FAT_DIR_FIRST_SEC
               BCC FCE_SEC_LOOP$
               JMP .kbank FCE_ERR$

FCE_SEC_LOOP$: REP #0x30
               LDX ##0
FCE_ENT_LOOP$: SEP #0x20
               LDA .word0 FAT_DIR_SEC_BUF,X
               BEQ FCE_TO_SLOT$
               CMP #0xE5
               BNE FCE_STEP_ENT$
FCE_TO_SLOT$:  JMP .kbank FCE_SLOT_OK_16$
FCE_STEP_ENT$:

               REP #0x20
               TXA
               CLC
               ADC ##32
               TAX
               CPX ##512
               BNE FCE_ENT_LOOP$

               SEP #0x30
               JSR .kbank FAT_DIR_NEXT_SEC
               BCC FCE_SEC_LOOP$
               CMP #0xFF
               BNE FCE_CHK_EXT$
               JMP .kbank FCE_ERR$      ; I/O error

FCE_CHK_EXT$:  ; Directory full: if root (FAT_CUR_DIR_CLUS == 0), fail; if subdir, extend chain
               REP #0x20
               LDA .word0 FAT_CUR_DIR_CLUS
               BNE FCE_EXT_SUB$
               JMP .kbank FCE_ERR_16$

FCE_EXT_SUB$:  ; FAT_DIR_CLUS holds the tail cluster of the subdirectory
               LDA .word0 FAT_DIR_CLUS
               STA .word0 FAT_PREV_CLUS
               SEP #0x20
               JSR .kbank FAT_ALLOC_CLUSTER
               BCC FCE_ZSTART$
               JMP .kbank FCE_ERR$

FCE_ZSTART$:   ; Zero all FAT_SEC_PER_CLUS sectors of newly allocated directory cluster
               JSR .kbank FAT_ZERO_FAT_DIR_SEC_BUF
               JSR .kbank FAT_CLUSTER_TO_LBA
               BCC FCE_ZSET$
               JMP .kbank FCE_ERR$

FCE_ZSET$:     REP #0x20
               LDA .word0 SD_LBA
               STA .word0 FAT_DIR_LBA
               LDA .word0 (SD_LBA+2)
               STA .word0 (FAT_DIR_LBA+2)
               SEP #0x20

               LDA .word0 FAT_SEC_PER_CLUS
               STA .word0 TMP_X
FCE_ZCLUS_L$:  LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               BCC FCE_ZNEXT$
               JMP .kbank FCE_ERR$
FCE_ZNEXT$:    DEC .word0 TMP_X
               BEQ FCE_ZCLUS_DONE$
               REP #0x20
               INC .word0 SD_LBA
               BNE FCE_ZL_8$
               INC .word0 (SD_LBA+2)
FCE_ZL_8$:     SEP #0x20
               BRA FCE_ZCLUS_L$

FCE_ZCLUS_DONE$:
               REP #0x20
               STZ .word0 FAT_DIR_OFF
               SEP #0x20
               BRA FCE_WRITE_SLOT$

FCE_SLOT_OK_16$:
               STX .word0 FAT_DIR_OFF
               SEP #0x30

FCE_WRITE_SLOT$:
               ; Zero 32-byte entry at FAT_DIR_SEC_BUF + FAT_DIR_OFF, then populate fields
               REP #0x30
               LDX .word0 FAT_DIR_OFF
               LDY ##0
FCE_ZERO_E$:   STZ .word0 FAT_DIR_SEC_BUF,X
               INX
               INX
               INY
               INY
               CPY ##32
               BNE FCE_ZERO_E$

               ; Copy 11-byte filename
               LDX .word0 FAT_DIR_OFF
               LDY ##0
               SEP #0x20
FCE_CPY_N$:    LDA .word0 FAT_NAME_BUF,Y
               STA .word0 FAT_DIR_SEC_BUF,X
               INX
               INY
               CPY ##11
               BNE FCE_CPY_N$

               ; Store attribute (+11), start cluster (+26..+27), file size (+28..+31)
               LDX .word0 FAT_DIR_OFF
               LDA .word0 FAT_ENT_ATTR
               STA .word0 (FAT_DIR_SEC_BUF+11),X

               REP #0x20
               LDA .word0 FAT_ENT_CLUS
               STA .word0 (FAT_DIR_SEC_BUF+26),X
               LDA .word0 FAT_ENT_SIZE
               STA .word0 (FAT_DIR_SEC_BUF+28),X
               LDA .word0 (FAT_ENT_SIZE+2)
               STA .word0 (FAT_DIR_SEC_BUF+30),X

               ; Flush any deferred dirty FAT sector before committing directory entry
               SEP #0x30
               JSR .kbank FAT_FLUSH_WIN
               BCS FCE_ERR$

               ; Write FAT_DIR_LBA back to SD
               REP #0x20
               LDA .word0 FAT_DIR_LBA
               STA .word0 SD_LBA
               LDA .word0 (FAT_DIR_LBA+2)
               STA .word0 (SD_LBA+2)
               SEP #0x20

               LDA #.byte0 FAT_DIR_SEC_BUF
               STA dp:DST_PTR
               LDA #.byte1 FAT_DIR_SEC_BUF
               STA dp:DST_PTR+1
               JSR .kbank SD_WRITE_SECTOR_LBA
               RTS

FCE_ERR_16$:   SEP #0x20
FCE_ERR$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_MATCH_83: Match 11-byte entry at FAT_DIR_SEC_BUF+FAT_DIR_OFF against
;               FAT_NAME_BUF[0..10] where '?' matches any character.
; INPUT:  8-bit A, 16-bit X/Y; FAT_DIR_OFF = entry offset in FAT_DIR_SEC_BUF
; OUTPUT: Carry Clear = Match, Carry Set = No match (preserves M/X width)
; ----------------------------------------------------------------------------
FAT_MATCH_83:  LDX .word0 FAT_DIR_OFF
               LDY ##0
FM83_LOOP$:    LDA .word0 FAT_NAME_BUF,Y
               CMP #'?'
               BEQ FM83_NEXT$
               CMP .word0 FAT_DIR_SEC_BUF,X
               BNE FM83_NO$
FM83_NEXT$:    INX
               INY
               CPY ##11
               BNE FM83_LOOP$
               CLC
               RTS
FM83_NO$:      SEC
               RTS

; ----------------------------------------------------------------------------
; FAT_VIEW_DIR: Print formatted listing of FAT_CUR_DIR_CLUS via Monitor console
; INPUT:  FAT_MOUNTED = 1, FAT_CUR_DIR_CLUS = target directory cluster (0=root)
;         CS asserted via SD_SELECT
; OUTPUT: Carry Clear = OK (FILES_FOUND updated), Carry Set = I/O Error
; ----------------------------------------------------------------------------
FAT_VIEW_DIR:
               ; Print divider line under headline
               LDY #M_V_LINE-M_SDFILE
               JSR .kbank KEP
               JSR .kbank CRLF

               STZ .word0 FVD_PASS      ; Pass 0 = directories, Pass 1 = files

FVD_PASS_L$:   JSR .kbank FAT_DIR_FIRST_SEC
               BCC FVD_SEC_LOOP$
               JMP .kbank FVD_ERR$

FVD_SEC_LOOP$: REP #0x30
               LDX ##0

FVD_ENT_LOOP$: STX .word0 FAT_DIR_OFF
               SEP #0x20
               LDA .word0 FAT_DIR_SEC_BUF,X
               BNE FVD_NOT_EOD$
               JMP .kbank FVD_PASS_DN$  ; $00 = end of directory
FVD_NOT_EOD$:  CMP #0xE5
               BNE FVD_CHK_ATTR$
               JMP .kbank FVD_NEXT_ENT$ ; $E5 = deleted

FVD_CHK_ATTR$: ; Skip VFAT LFN ($0F) and Volume Label ($08)
               LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x0F
               CMP #0x0F
               BNE FVD_CHK_VOL$
               JMP .kbank FVD_NEXT_ENT$
FVD_CHK_VOL$:  LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x08
               BEQ FVD_CHK_PASS$
               JMP .kbank FVD_NEXT_ENT$

FVD_CHK_PASS$: ; Pass 0: directories only ($10 set); Pass 1: files only ($10 clear)
               LDA .word0 FVD_PASS
               BNE FVD_WANT_FILE$
               LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x10
               BNE FVD_PRINT_OK$
               JMP .kbank FVD_NEXT_ENT$
FVD_WANT_FILE$:LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x10
               BEQ FVD_PRINT_OK$
               JMP .kbank FVD_NEXT_ENT$

FVD_PRINT_OK$: LDA .word0 SD_WILD_FILTER
               BEQ FVD_DO_PRT$
               JSR .kbank FAT_MATCH_83
               BCC FVD_DO_PRT$
               JMP .kbank FVD_NEXT_ENT$
FVD_DO_PRT$:   LDX .word0 FAT_DIR_OFF
               INC .word0 FILES_FOUND

               ; Print 8-char base name (cols 0..7)
               LDY ##0
FVD_NAME_L$:   LDA .word0 FAT_DIR_SEC_BUF,X
               PHX
               PHY
               JSL OUTPUT_ENTRY
               PLY
               PLX
               INX
               INY
               CPY ##8
               BNE FVD_NAME_L$

               ; 1 space separator (col 8)
               LDA #' '
               PHX
               JSL OUTPUT_ENTRY
               PLX

               ; Print 3-char extension (cols 9..11)
               LDY ##0
FVD_EXT_L$:    LDA .word0 FAT_DIR_SEC_BUF,X
               PHX
               PHY
               JSL OUTPUT_ENTRY
               PLY
               PLX
               INX
               INY
               CPY ##3
               BNE FVD_EXT_L$

               ; 2 spaces before 7-char SIZE column (cols 12..13)
               LDA #' '
               JSL OUTPUT_ENTRY
               JSL OUTPUT_ENTRY

               ; Check Directory attribute ($10)
               LDX .word0 FAT_DIR_OFF
               LDA .word0 (FAT_DIR_SEC_BUF+11),X
               AND #0x10
               BEQ FVD_FILE_SZ$

               ; Print "  <DIR>" (7 chars, cols 14..20)
               LDA #' '
               JSL OUTPUT_ENTRY
               JSL OUTPUT_ENTRY
               LDA #'<'
               JSL OUTPUT_ENTRY
               LDA #'D'
               JSL OUTPUT_ENTRY
               LDA #'I'
               JSL OUTPUT_ENTRY
               LDA #'R'
               JSL OUTPUT_ENTRY
               LDA #'>'
               JSL OUTPUT_ENTRY
               JMP .kbank FVD_PRT_CLUS$

FVD_FILE_SZ$:  ; 32-bit file size at +28..+31: < 1024 -> Bytes (" B"), >= 1024 -> KB (" K")
               REP #0x30
               LDX .word0 FAT_DIR_OFF
               LDA .word0 (FAT_DIR_SEC_BUF+30),X
               BNE FVD_SZ_KB$
               LDA .word0 (FAT_DIR_SEC_BUF+28),X
               CMP ##1024
               BCS FVD_SZ_KB$

               ; Size < 1024 bytes: print 5-char decimal + " B"
               JSR .kbank FVD_PRT_DEC5
               SEP #0x20
               LDA #' '
               JSL OUTPUT_ENTRY
               LDA #'B'
               JSL OUTPUT_ENTRY
               JMP .kbank FVD_PRT_CLUS$

FVD_SZ_KB$:    ; Size >= 1024 bytes:
               ;   kb  = (size >> 10)  [16-bit, up to 65535 KB]
               ;   rem = (size & 1023) [0..1023]
               LDA .word0 (FAT_DIR_SEC_BUF+28),X
               AND ##0x03FF
               STA .word0 TMP_MUL       ; TMP_MUL = rem (0..1023)

               ; Compute 16-bit KB = (word[+29] >> 2) | ((byte[+31] & 3) << 14)
               LDA .word0 (FAT_DIR_SEC_BUF+30),X
               AND ##0x0300             ; bits 0..1 of byte[+31] in bits 8..9
               ASL A
               ASL A
               ASL A
               ASL A
               ASL A
               ASL A                    ; now in bits 14..15
               PHA
               LDA .word0 (FAT_DIR_SEC_BUF+29),X
               LSR A
               LSR A
               ORA 1,S
               PLX                      ; discard temp (keep A = kb)

               CMP ##100
               BCS FVD_KB_INT$
               CMP ##10
               BCS FVD_KB_10$

               ; --- 1..9 KB: print " x.xx K" ---
               PHA                      ; save kb (1..9)
               SEP #0x20
               LDA #' '
               JSL OUTPUT_ENTRY
               REP #0x20
               PLA                      ; A = kb (1..9)
               ORA ##'0'
               SEP #0x20
               JSL OUTPUT_ENTRY
               LDA #'.'
               JSL OUTPUT_ENTRY
               REP #0x20
               ; frac = (rem * 25) >> 8  [0..99], where rem*25 = rem*16 + rem*8 + rem
               LDA .word0 TMP_MUL
               ASL A
               ASL A
               ASL A                    ; rem * 8
               CLC
               ADC .word0 TMP_MUL       ; rem * 9
               PHA
               LDA .word0 TMP_MUL
               ASL A
               ASL A
               ASL A
               ASL A                    ; rem * 16
               CLC
               ADC 1,S                  ; rem * 25
               PLX                      ; discard temp
               XBA
               AND ##0x00FF             ; >> 8 => 0..99
               JSR .kbank FVD_PRT_2D
               BRA FVD_KB_UNIT$

FVD_KB_10$:    ; --- 10..99 KB: print " xx.x K" ---
               PHA                      ; save kb (10..99)
               SEP #0x20
               LDA #' '
               JSL OUTPUT_ENTRY
               REP #0x20
               PLA                      ; A = kb (10..99)
               JSR .kbank FVD_PRT_2D
               SEP #0x20
               LDA #'.'
               JSL OUTPUT_ENTRY
               REP #0x20
               ; tenths = (rem * 5) >> 9  [0..9]
               LDA .word0 TMP_MUL
               ASL A
               ASL A                    ; rem * 4
               CLC
               ADC .word0 TMP_MUL       ; rem * 5
               XBA
               AND ##0x00FF             ; >> 8
               LSR A                    ; >> 9 => 0..9
               ORA ##'0'
               SEP #0x20
               JSL OUTPUT_ENTRY
               BRA FVD_KB_UNIT$

FVD_KB_INT$:   ; --- >= 100 KB: print "  NNN K" .. "65535 K" ---
               JSR .kbank FVD_PRT_DEC5

FVD_KB_UNIT$:  SEP #0x20
               LDA #' '
               JSL OUTPUT_ENTRY
               LDA #'K'
               JSL OUTPUT_ENTRY

FVD_PRT_CLUS$: ; 2 spaces (cols 21..22) + 5-char decimal start cluster (cols 23..27)
               SEP #0x20
               LDA #' '
               JSL OUTPUT_ENTRY
               JSL OUTPUT_ENTRY
               REP #0x30
               LDX .word0 FAT_DIR_OFF
               LDA .word0 (FAT_DIR_SEC_BUF+26),X
               JSR .kbank FVD_PRT_DEC5
               SEP #0x30
               JSR .kbank CRLF
               REP #0x30

FVD_NEXT_ENT$: LDX .word0 FAT_DIR_OFF
               REP #0x20
               TXA
               CLC
               ADC ##32
               TAX
               CPX ##512
               BEQ FVD_NEXT_SEC$
               JMP .kbank FVD_ENT_LOOP$

FVD_NEXT_SEC$: SEP #0x30
               JSR .kbank FAT_DIR_NEXT_SEC
               BCS FVD_SEC_END$
               JMP .kbank FVD_SEC_LOOP$
FVD_SEC_END$:  CMP #0xFF
               BEQ FVD_ERR$

FVD_PASS_DN$:  SEP #0x30
               LDA .word0 FVD_PASS
               BNE FVD_DONE$
               INC .word0 FVD_PASS
               JMP .kbank FVD_PASS_L$

FVD_DONE$:     CLC
               RTS

FVD_ERR$:      SEP #0x30
               SEC
               RTS

; ----------------------------------------------------------------------------
; FVD_PRT_DEC5: Print 16-bit unsigned integer in A as 5 right-aligned decimal
;               chars (space-padded, no leading zeroes except "    0").
; INPUT:  REP #0x30 (16-bit A, X, Y), A = value (0..65535)
; ----------------------------------------------------------------------------

; ----------------------------------------------------------------------------
; FVD_PRT_2D: Print 16-bit unsigned integer in A (0..99) as 2 decimal digits.
; INPUT:  REP #0x30 (16-bit A, X, Y), A = 0..99
; ----------------------------------------------------------------------------
FVD_PRT_2D:    LDY ##0
FP2D_SUB$:     CMP ##10
               BCC FP2D_OUT$
               SBC ##10
               INY
               BRA FP2D_SUB$
FP2D_OUT$:     PHA                      ; save ones digit
               TYA
               ORA ##'0'
               SEP #0x20
               JSL OUTPUT_ENTRY
               REP #0x20
               PLA
               ORA ##'0'
               SEP #0x20
               JSL OUTPUT_ENTRY
               REP #0x20
               RTS

FVD_POW10:     .word 10000, 1000, 100, 10

FVD_PRT_DEC5:  LDX ##0                  ; Table index (0, 2, 4, 6)
               LDY ##0                  ; Y = 0 while suppressing leading zeroes
FPD_LOOP$:     STZ .word0 TMP_MUL       ; Digit counter = 0
FPD_SUB$:      CMP long:FVD_POW10,X
               BCC FPD_EMIT$
               SBC long:FVD_POW10,X
               INC .word0 TMP_MUL
               BRA FPD_SUB$
FPD_EMIT$:     PHA                      ; Save remainder
               LDA .word0 TMP_MUL
               BNE FPD_NZ$
               CPY ##0
               BNE FPD_NZ$
               LDA ##' '
               BRA FPD_OUT$
FPD_NZ$:       LDY ##1
               ORA ##'0'
FPD_OUT$:      PHX
               PHY
               SEP #0x20
               JSL OUTPUT_ENTRY
               REP #0x20
               PLY
               PLX
               PLA                      ; Restore remainder
               INX
               INX
               CPX ##8
               BNE FPD_LOOP$
               ; Final ones digit (always printed)
               ORA ##'0'
               SEP #0x20
               JSL OUTPUT_ENTRY
               REP #0x20
               RTS


; ============================================================================
; NON-INTERACTIVE SD-DOS API ENTRY POINTS FOR CALYPSI C RUNTIME
; All entries use SYS_ENTER / SYS_EXIT (caller DBR preserved, DBR=$1F inside).
; ============================================================================
                .public SD_API_OPEN_IN, SD_API_OPEN_OUT, SD_API_APPEND_OUT
                .public SD_API_UNLINK, SD_API_RENAME, SD_API_FREE
                .public SD_API_MKDIR, SD_API_RMDIR, SD_API_CHDIR, SD_API_GETCWD
                .public SD_API_OPENDIR, SD_API_READDIR, SD_API_SEEK

; SD_API_OPEN_IN: Opens file named in Bank $1F NAME (11 bytes, space-padded)
; Out: C=0 OK (FAT_ENT_SIZE in 32-bit size), C=1 error
SD_API_OPEN_IN:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_SYNC_IN_SLOT
                JSR .kbank SD_ENSURE_MOUNTED
                BCS SAPI_OI_ERR$
                LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCS SAPI_OI_ERR$
                LDA .word0 SD_PATH_FLAGS
                BNE SAPI_OI_ERR$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_IN_DIR_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS SAPI_OI_ERR$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE SAPI_OI_ERR$
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_START_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                LDA .word0 FAT_ENT_SIZE
                STA .word0 FAT_IN_REM
                STA .word0 SD_IN_LEN
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (FAT_IN_REM+2)
                SEP #0x20
                STZ .word0 FAT_IN_SEC_IN_CLUS
                LDA #0x00
                STA .word0 SD_IN_IDX
                LDA #0x02
                STA .word0 (SD_IN_IDX+1)
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT
SAPI_OI_ERR$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_OPEN_OUT: Creates/truncates file named by NUL-terminated path in SD_CMD_BUF
; Out: C=0 OK, C=1 error
SD_API_OPEN_OUT:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_SYNC_OUT_SLOT
                JSR .kbank SD_ENSURE_MOUNTED
                BCS SAPI_OO_ET$
                LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCS SAPI_OO_ET$
                LDA .word0 SD_PATH_FLAGS
                BEQ SAPI_OO_OK$
SAPI_OO_ET$:    JMP .kbank SAPI_OO_ERR$
SAPI_OO_OK$:
                LDX #0
SAPI_OO_CPY$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_OUT_NAME,X
                INX
                CPX #11
                BNE SAPI_OO_CPY$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_OUT_DIR_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS SAPI_OO_ALC$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE SAPI_OO_ERR$
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                CMP ##2
                BCC SAPI_OO_A16$
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCS SAPI_OO_ERR$
                JSR .kbank FAT_FLUSH_WIN
                BCS SAPI_OO_ERR$
                BRA SAPI_OO_ALC$
SAPI_OO_A16$:   SEP #0x20
SAPI_OO_ALC$:   REP #0x20
                STZ .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCS SAPI_OO_ERR$
                REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_OUT_CUR_CLUS
                STZ .word0 SD_OUT_LEN
                STZ .word0 (SD_OUT_LEN+2)
                STZ .word0 SD_CKSUM
                STZ .word0 SD_OUT_IDX
                SEP #0x20
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT
SAPI_OO_ERR$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_UNLINK: Delete file named by NUL-terminated path in SD_CMD_BUF
; Out: C=0 OK, C=1 error
SD_API_UNLINK:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCS SAPI_RM_ERR$
                LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCS SAPI_RM_ERR$
                LDA .word0 SD_PATH_FLAGS
                BNE SAPI_RM_ERR$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS SAPI_RM_ERR$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE SAPI_RM_ERR$
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                CMP ##2
                BCC SAPI_RM_ZAP16$
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCS SAPI_RM_ERR$
                BRA SAPI_RM_ZAP$
SAPI_RM_ZAP16$: REP #0x30
                BRA SAPI_RM_ZAPW$
SAPI_RM_ZAP$:   REP #0x30
SAPI_RM_ZAPW$:  LDX .word0 FAT_DIR_OFF
                SEP #0x20
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
                REP #0x20
                LDA .word0 FAT_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x30
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS SAPI_RM_ERR$
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT
SAPI_RM_ERR$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_RENAME: Rename/move oldpath (SD_CMD_BUF[0..NUL]) -> newpath (immediately after NUL)
; Out: C=0 OK, C=1 error
SD_API_RENAME:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCS SAPI_MV_ERR_TR$
                ; 1. Resolve source path at offset 0
                LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCS SAPI_MV_ERR_TR$
                STX .word0 SD_SAVX          ; X points at NUL after oldpath
                LDA .word0 SD_PATH_FLAGS
                BNE SAPI_MV_ERR_TR$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_SRC_CLUS
                SEP #0x20
                LDX #0
SAPI_MV_SAV$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_IN_NAME,X
                INX
                CPX #11
                BNE SAPI_MV_SAV$
                ; 2. Resolve destination path right after oldpath NUL
                LDX .word0 SD_SAVX
                INX
                JSR .kbank SD_RESOLVE_PATH
                BCS SAPI_MV_ERR_TR$
                LDA .word0 SD_PATH_FLAGS
                BNE SAPI_MV_ERR_TR$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_OUT_DIR_CLUS
                SEP #0x20
                LDX #0
SAPI_MV_NRM$:   LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_OUT_NAME,X
                INX
                CPX #11
                BNE SAPI_MV_NRM$
                ; 3. Fail if destination already exists
                REP #0x20
                LDA .word0 SD_OUT_DIR_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCC SAPI_MV_ERR_TR$
                ; 4. Locate source entry in SD_SRC_CLUS and verify it is a regular file
                LDX #0
SAPI_MV_RST$:   LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE SAPI_MV_RST$
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS SAPI_MV_ERR_TR$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ SAPI_MV_CHKDIR$
SAPI_MV_ERR_TR$: JMP .kbank SAPI_MV_ERR$
SAPI_MV_CHKDIR$:
                ; 5. Same directory -> in-place rename; different dir -> create + unlink old
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                CMP .word0 SD_OUT_DIR_CLUS
                SEP #0x20
                BNE SAPI_MV_XDIR$
                REP #0x30
                LDX .word0 FAT_DIR_OFF
                LDY ##0
                SEP #0x20
SAPI_MV_CPY$:   LDA .word0 SD_OUT_NAME,Y
                STA .word0 FAT_DIR_SEC_BUF,X
                INX
                INY
                CPY ##11
                BNE SAPI_MV_CPY$
                BRA SAPI_MV_WRSEC$
SAPI_MV_XDIR$:  LDX #0
SAPI_MV_DC$:    LDA .word0 SD_OUT_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE SAPI_MV_DC$
                REP #0x20
                LDA .word0 SD_OUT_DIR_CLUS
                JSR .kbank FAT_CREATE_IN_A
                BCS SAPI_MV_ERR$
                LDX #0
SAPI_MV_SC$:    LDA .word0 SD_IN_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE SAPI_MV_SC$
                REP #0x20
                LDA .word0 SD_SRC_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCS SAPI_MV_ERR$
                REP #0x30
                LDX .word0 FAT_DIR_OFF
                SEP #0x20
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
SAPI_MV_WRSEC$: REP #0x20
                LDA .word0 FAT_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x30
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCS SAPI_MV_ERR$
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT
SAPI_MV_ERR$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_READ_BYTE: Binary-safe 1-byte read using FAT_IN_REM (preserves 0x1A data!)
; Out: C=0 + A=byte (0..255), or C=1 on EOF
                .public SD_API_READ_BYTE
SD_API_READ_BYTE:
                SYS_ENTER
                JSR .kbank SD_SYNC_IN_SLOT
                REP #0x30
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BEQ SARB_EOF$
                ; Fast path: fetch directly from active 512-byte sector buffer
                LDA .word0 SD_IN_IDX
                CMP ##512
                BCS SARB_SLOW$
                PHX
                TAX
                INC A
                STA .word0 SD_IN_IDX
                LDA .word0 FAT_IN_REM
                BNE SARB_DEC_LO$
                DEC .word0 (FAT_IN_REM+2)
SARB_DEC_LO$:   DEC .word0 FAT_IN_REM
                LDA .word0 SD_IN_LEN
                BEQ SARB_FETCH$
                DEC .word0 SD_IN_LEN
SARB_FETCH$:    SEP #0x20
                LDA .word0 SD_CUR_IN_SLOT
                BNE SARB_BUF2$
                LDA .word0 SD_IN_BUF,X
                BRA SARB_FAST_OK$
SARB_BUF2$:     LDA .word0 SD_IN2_BUF,X
SARB_FAST_OK$:  REP #0x30
                PLX
                AND ##0x00FF
                CLC
                SYS_EXIT
SARB_SLOW$:     SEP #0x30
                JSL SD_GETC_ENTRY
                REP #0x30
                AND ##0x00FF
                CLC
                SYS_EXIT
SARB_EOF$:      LDA ##0xFFFF
                SEC
                SYS_EXIT

; SD_API_FREE: Return total data clusters (FAT_MAX_CLUSTER - 1) in A
; Out: C=0 OK (A = total clusters 16-bit), C=1 error
SD_API_FREE:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCS SAPI_FR_ERR$
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                REP #0x20
                LDA .word0 FAT_MAX_CLUSTER
                DEC A
                CLC
                SYS_EXIT
SAPI_FR_ERR$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_MKDIR: Create directory at NUL-terminated path in SD_CMD_BUF (no console print)
SD_API_MKDIR:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCC SAMK_MNT_OK$
                JMP .kbank SAMK_ERR$
SAMK_MNT_OK$:   LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCC SAMK_RES_OK$
                JMP .kbank SAMK_ERR$
SAMK_RES_OK$:   LDA .word0 SD_PATH_FLAGS
                AND #0x05
                BEQ SAMK_FLG_OK$
                JMP .kbank SAMK_ERR$

SAMK_FLG_OK$:   REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                PHA
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                JSR .kbank FAT_FIND_ENTRY
                BCC SAMK_DUP_ERR$
                BRA SAMK_NOTFND$
SAMK_DUP_ERR$:
                JMP .kbank SAMK_POP_ERR$
SAMK_NOTFND$:

                REP #0x20
                STZ .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCC SAMK_ALC_OK$
                JMP .kbank SAMK_POP_ERR$

SAMK_ALC_OK$:   REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_SAV_CLUS
                SEP #0x20

                JSR .kbank FAT_ZERO_DIR_BUF
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCC SAMK_LBA_OK$
                JMP .kbank SAMK_POP_ERR$
SAMK_LBA_OK$:   LDA .word0 FAT_SEC_PER_CLUS
                STA .word0 TMP_X
SAMK_ZLOOP$:    LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCC SAMK_ZWR_OK$
                JMP .kbank SAMK_POP_ERR$
SAMK_ZWR_OK$:   DEC .word0 TMP_X
                BEQ SAMK_DOTS$
                REP #0x20
                INC .word0 SD_LBA
                BNE SAMK_Z8$
                INC .word0 (SD_LBA+2)
SAMK_Z8$:       SEP #0x20
                BRA SAMK_ZLOOP$

SAMK_DOTS$:     JSR .kbank FAT_ZERO_DIR_BUF
                LDA #' '
                LDX #0
SAMK_SP_L$:     STA .word0 FAT_DIR_SEC_BUF,X
                STA .word0 (FAT_DIR_SEC_BUF+32),X
                INX
                CPX #11
                BNE SAMK_SP_L$

                LDA #'.'
                STA .word0 FAT_DIR_SEC_BUF
                STA .word0 (FAT_DIR_SEC_BUF+32)
                STA .word0 (FAT_DIR_SEC_BUF+33)

                LDA #0x10
                STA .word0 (FAT_DIR_SEC_BUF+11)
                STA .word0 (FAT_DIR_SEC_BUF+32+11)

                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 (FAT_DIR_SEC_BUF+26)
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 (FAT_DIR_SEC_BUF+32+26)
                SEP #0x20

                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCC SAMK_DLBA_OK$
                JMP .kbank SAMK_POP_ERR$
SAMK_DLBA_OK$:  LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCC SAMK_DWR_OK$
                JMP .kbank SAMK_POP_ERR$

SAMK_DWR_OK$:   LDA #0x10
                STA .word0 FAT_ENT_ATTR
                REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 FAT_ENT_CLUS
                STZ .word0 FAT_ENT_SIZE
                STZ .word0 (FAT_ENT_SIZE+2)
                SEP #0x20
                JSR .kbank FAT_CREATE_ENTRY
                BCC SAMK_CRT_OK$
                JMP .kbank SAMK_POP_ERR$
SAMK_CRT_OK$:   JSR .kbank FAT_FLUSH_WIN
                BCC SAMK_FLS_OK$
                JMP .kbank SAMK_POP_ERR$

SAMK_FLS_OK$:   REP #0x20
                PLA
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

SAMK_POP_ERR$:  REP #0x20
                PLA
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
SAMK_ERR$:      JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_RMDIR: Remove empty directory at NUL-terminated path in SD_CMD_BUF (no console print)
SD_API_RMDIR:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCC SARM_MNT_OK$
                JMP .kbank SARM_ERR$
SARM_MNT_OK$:   LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCC SARM_RES_OK$
                JMP .kbank SARM_ERR$
SARM_RES_OK$:   LDA .word0 SD_PATH_FLAGS
                AND #0x05
                BEQ SARM_FLG_OK$
                JMP .kbank SARM_ERR$

SARM_FLG_OK$:   REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_SRC_CLUS
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                JSR .kbank FAT_FIND_ENTRY
                BCC SARM_FND_OK$
                JMP .kbank SARM_REST_ERR$
SARM_FND_OK$:   LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE SARM_DIR_OK$
                JMP .kbank SARM_REST_ERR$

SARM_DIR_OK$:   REP #0x20
                LDA .word0 FAT_DIR_LBA
                STA .word0 FAT_SAV_DIR_LBA
                LDA .word0 (FAT_DIR_LBA+2)
                STA .word0 (FAT_SAV_DIR_LBA+2)
                LDA .word0 FAT_DIR_OFF
                STA .word0 FAT_SAV_DIR_OFF
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_SAV_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                JSR .kbank FAT_DIR_FIRST_SEC
                BCC SARM_CHK_SEC$
                JMP .kbank SARM_REST_ERR$

SARM_CHK_SEC$:  REP #0x30
                LDX ##0
SARM_CHK_ENT$:  SEP #0x20
                LDA .word0 FAT_DIR_SEC_BUF,X
                BEQ SARM_EMPTY_16$
                CMP #0xE5
                BEQ SARM_NEXT_E$
                CMP #'.'
                BNE SARM_NOT_EMPTY$
                LDA .word0 (FAT_DIR_SEC_BUF+1),X
                CMP #' '
                BEQ SARM_NEXT_E$
                CMP #'.'
                BNE SARM_NOT_EMPTY$
                LDA .word0 (FAT_DIR_SEC_BUF+2),X
                CMP #' '
                BNE SARM_NOT_EMPTY$

SARM_NEXT_E$:   REP #0x20
                TXA
                CLC
                ADC ##32
                TAX
                CPX ##512
                BNE SARM_CHK_ENT$

                SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCC SARM_CHK_SEC$
                CMP #0xFF
                BNE SARM_CMP_CLUS$
                JMP .kbank SARM_REST_ERR$
SARM_CMP_CLUS$:
                BRA SARM_EMPTY_OK$

SARM_NOT_EMPTY$:
                SEP #0x30
                JMP .kbank SARM_REST_ERR$

SARM_EMPTY_16$: SEP #0x30
SARM_EMPTY_OK$: REP #0x20
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                LDA .word0 FAT_SAV_DIR_LBA
                STA .word0 SD_LBA
                LDA .word0 (FAT_SAV_DIR_LBA+2)
                STA .word0 (SD_LBA+2)
                SEP #0x20

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCC SARM_RLBA_OK$
                JMP .kbank SARM_REST_ERR$
SARM_RLBA_OK$:  REP #0x30
                LDX .word0 FAT_SAV_DIR_OFF
                SEP #0x20
                LDA #0xE5
                STA .word0 FAT_DIR_SEC_BUF,X
                SEP #0x30

                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_WRITE_SECTOR_LBA
                BCC SARM_WLBA_OK$
                JMP .kbank SARM_REST_ERR$
SARM_WLBA_OK$:  REP #0x20
                LDA .word0 FAT_SAV_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCC SARM_FREE_OK$
                JMP .kbank SARM_REST_ERR$
SARM_FREE_OK$:  JSR .kbank FAT_FLUSH_WIN
                BCC SARM_FLS_OK$
                JMP .kbank SARM_REST_ERR$

SARM_FLS_OK$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

SARM_REST_ERR$: REP #0x20
                LDA .word0 SD_SRC_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x30
SARM_ERR$:      JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_CHDIR: Set FAT_CUR_DIR_CLUS to resolved directory in SD_CMD_BUF (no console print)
SD_API_CHDIR:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCC SACD_MNT_OK$
                JMP .kbank SACD_ERR$
SACD_MNT_OK$:   LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCC SACD_RES_OK$
                JMP .kbank SACD_ERR$
SACD_RES_OK$:   LDA .word0 SD_PATH_FLAGS
                AND #0x01
                BNE SACD_APPLY$
                JSR .kbank SRP_DESCEND
                BCC SACD_APPLY$
                JMP .kbank SACD_ERR$
SACD_APPLY$:    REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT
SACD_ERR$:      JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; SD_API_GETCWD: Write current working directory path into SD_CMD_BUF ("/" if root)
SD_API_GETCWD:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCC SAGC_MNT_OK$
                JMP .kbank SAGC_ERR$
SAGC_MNT_OK$:   REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                BNE SAGC_WALK$
                LDA #'/'
                STA .word0 SD_CMD_BUF
                LDA #0
                STA .word0 (SD_CMD_BUF+1)
                JMP .kbank SAGC_OK$

SAGC_WALK$:     REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C
                SEP #0x20

                LDX #79
                STZ .word0 SD_CMD_BUF,X
                STX .word0 SD_SAVX

SAGC_UP$:       REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                BNE SAGC_MORE$
                JMP .kbank SAGC_FINISH$
SAGC_MORE$:     STA .word0 SD_SRC_CLUS
                SEP #0x20

                JSR .kbank FAT_DIR_FIRST_SEC
                BCC SAGC_GOT0$
                JMP .kbank SAGC_REST_ERR$
SAGC_GOT0$:     REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+58)
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20

                JSR .kbank FAT_DIR_FIRST_SEC
                BCC SAGC_SEC$
                JMP .kbank SAGC_REST_ERR$
SAGC_SEC$:      REP #0x10
                LDX ##0
SAGC_ENT$:      STX .word0 FAT_DIR_OFF
                LDA .word0 FAT_DIR_SEC_BUF,X
                BNE SAGC_CMP_CLUS$
                JMP .kbank SAGC_REST_ERR$
SAGC_CMP_CLUS$:
                CMP #0xE5
                BEQ SAGC_NXT$
                CMP #'.'
                BEQ SAGC_NXT$
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x10
                BEQ SAGC_NXT$
                REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+26),X
                CMP .word0 SD_SRC_CLUS
                SEP #0x20
                BEQ SAGC_FOUND$
SAGC_NXT$:      REP #0x20
                LDA .word0 FAT_DIR_OFF
                CLC
                ADC ##32
                TAX
                SEP #0x20
                CPX ##512
                BNE SAGC_ENT$
                SEP #0x30
                JSR .kbank FAT_DIR_NEXT_SEC
                BCC SAGC_SEC$
                JMP .kbank SAGC_REST_ERR$

SAGC_FOUND$:    JSR .kbank STC_FORMAT_CAND
                SEP #0x30
                LDY #0
SAGC_LEN$:      LDA .word0 SD_TAB_CAND,Y
                BEQ SAGC_CPY$
                CMP #'/'
                BEQ SAGC_CPY$
                INY
                BRA SAGC_LEN$
SAGC_CPY$:      LDX .word0 SD_SAVX
SAGC_CPY_L$:    CPY #0
                BEQ SAGC_SL$
                DEY
                CPX #1
                BCC SAGC_SL$
                DEX
                LDA .word0 SD_TAB_CAND,Y
                STA .word0 SD_CMD_BUF,X
                BRA SAGC_CPY_L$
SAGC_SL$:       CPX #0
                BEQ SAGC_SAVX$
                DEX
                LDA #'/'
                STA .word0 SD_CMD_BUF,X
SAGC_SAVX$:     STX .word0 SD_SAVX
                JMP .kbank SAGC_UP$

SAGC_FINISH$:   SEP #0x30
                LDX .word0 SD_SAVX
                LDY #0
SAGC_SHIFT$:    LDA .word0 SD_CMD_BUF,X
                STA .word0 SD_CMD_BUF,Y
                BEQ SAGC_SH_DONE$
                INX
                INY
                CPY #79
                BCC SAGC_SHIFT$
                LDA #0
                STA .word0 SD_CMD_BUF,Y
SAGC_SH_DONE$:  REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
                BRA SAGC_OK$

SAGC_REST_ERR$: SEP #0x30
                REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
SAGC_ERR$:      JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

SAGC_OK$:       JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

; ----------------------------------------------------------------------------
; SD_API_OPENDIR: Open directory specified by NUL-terminated path in SD_CMD_BUF
;   Empty path "" or "." opens FAT_CUR_DIR_CLUS; "/" opens root (cluster 0).
; Out: C=0 OK, C=1 error
; ----------------------------------------------------------------------------
SD_API_OPENDIR:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_ENSURE_MOUNTED
                BCC SAOD_MNT_OK$
                JMP .kbank SAOD_ERR$
SAOD_MNT_OK$:   STZ .word0 SD_DIR_OPEN
                LDA .word0 SD_CMD_BUF
                BNE SAOD_RESOLVE$
                ; Empty path -> current working directory
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_DIR_CLUS
                SEP #0x20
                BRA SAOD_INIT$

SAOD_RESOLVE$:  LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCC SAOD_RES_OK$
                JMP .kbank SAOD_ERR$
SAOD_RES_OK$:   LDA .word0 SD_PATH_FLAGS
                AND #0x03                       ; Root "/" or trailing "/"
                BEQ SAOD_CHK_DOT$
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_DIR_CLUS
                SEP #0x20
                BRA SAOD_INIT$

SAOD_CHK_DOT$:  JSR .kbank FAT_FIND_IN_PATH
                BCS SAOD_ERR$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10                       ; Must be a directory
                BEQ SAOD_ERR$
                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 SD_DIR_CLUS
                SEP #0x20

SAOD_INIT$:     STZ .word0 SD_DIR_SEC
                REP #0x20
                LDA ##512                       ; Force sector load on first READDIR
                STA .word0 SD_DIR_ENT
                SEP #0x20
                LDA #1
                STA .word0 SD_DIR_OPEN
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

SAOD_ERR$:      STZ .word0 SD_DIR_OPEN
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; ----------------------------------------------------------------------------
; SD_API_READDIR: Read next valid directory entry into SD_CMD_BUF[0..17]:
;   [0..10]  = 11-byte FAT 8.3 name
;   [11]     = attribute byte
;   [12..13] = 16-bit start cluster (LE)
;   [14..17] = 32-bit file size (LE)
; Out: C=0 entry staged in SD_CMD_BUF, C=1 end of directory or error
; ----------------------------------------------------------------------------
SD_API_READDIR:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                LDA .word0 SD_DIR_OPEN
                BNE SARD_OPEN$
                JMP .kbank SARD_EOF$
SARD_OPEN$:     JSR .kbank SD_ENSURE_MOUNTED
                BCC SARD_MNT$
                JMP .kbank SARD_EOF$

SARD_MNT$:      ; Save FAT_CUR_DIR_CLUS, temporarily point it at SD_DIR_CLUS
                REP #0x20
                LDA .word0 FAT_CUR_DIR_CLUS
                STA .word0 SD_PATH_SAV_C
                LDA .word0 SD_DIR_CLUS
                STA .word0 FAT_CUR_DIR_CLUS
                LDA .word0 SD_DIR_ENT
                CMP ##512
                SEP #0x20
                BCS SARD_CHK_512$
                JMP .kbank SARD_RELOAD$

SARD_CHK_512$:  ; SD_DIR_ENT == 512 -> load first sector; == 513 -> advance to next sector
                REP #0x20
                LDA .word0 SD_DIR_ENT
                CMP ##512
                SEP #0x20
                BEQ SARD_DO_FIRST$
                JMP .kbank SARD_NEXT_S$
SARD_DO_FIRST$:
                JSR .kbank FAT_DIR_FIRST_SEC
                BCC SARD_FIRST_OK$
                JMP .kbank SARD_EOF_R$
SARD_FIRST_OK$: STZ .word0 SD_DIR_SEC
                REP #0x20
                STZ .word0 SD_DIR_ENT
                SEP #0x20
                JMP .kbank SARD_SCAN$

; Helper: compute SD_LBA & FAT_DIR_LBA for (SD_DIR_CLUS, SD_DIR_SEC)
SARD_CALC_LBA$: LDA .word0 SD_DIR_SEC
                STA .word0 FAT_DIR_SEC_IDX
                REP #0x20
                LDA .word0 SD_DIR_CLUS
                STA .word0 FAT_DIR_CLUS
                BNE SARD_CL_SUB$
                ; Root directory sector = FAT_ROOT_LBA + SD_DIR_SEC
                SEP #0x20
                LDA .word0 SD_DIR_SEC
                CLC
                ADC .word0 FAT_ROOT_LBA
                STA .word0 SD_LBA
                STA .word0 FAT_DIR_LBA
                LDA .word0 (FAT_ROOT_LBA+1)
                ADC #0
                STA .word0 (SD_LBA+1)
                STA .word0 (FAT_DIR_LBA+1)
                LDA .word0 (FAT_ROOT_LBA+2)
                ADC #0
                STA .word0 (SD_LBA+2)
                STA .word0 (FAT_DIR_LBA+2)
                LDA .word0 (FAT_ROOT_LBA+3)
                ADC #0
                STA .word0 (SD_LBA+3)
                STA .word0 (FAT_DIR_LBA+3)
                CLC
                RTS
SARD_CL_SUB$:   STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCC SARD_CL_ADD$
                RTS
SARD_CL_ADD$:   LDA .word0 SD_LBA
                CLC
                ADC .word0 SD_DIR_SEC
                STA .word0 SD_LBA
                STA .word0 FAT_DIR_LBA
                LDA .word0 (SD_LBA+1)
                ADC #0
                STA .word0 (SD_LBA+1)
                STA .word0 (FAT_DIR_LBA+1)
                LDA .word0 (SD_LBA+2)
                ADC #0
                STA .word0 (SD_LBA+2)
                STA .word0 (FAT_DIR_LBA+2)
                LDA .word0 (SD_LBA+3)
                ADC #0
                STA .word0 (SD_LBA+3)
                STA .word0 (FAT_DIR_LBA+3)
                CLC
                RTS

SARD_RELOAD$:   JSR .kbank SARD_CALC_LBA$
                BCC SARD_REL_RD$
                JMP .kbank SARD_EOF_R$
SARD_REL_RD$:   LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                BCC SARD_SCAN$
                JMP .kbank SARD_EOF_R$

SARD_NEXT_S$:   JSR .kbank SARD_CALC_LBA$
                BCC SARD_NS_GO$
                JMP .kbank SARD_EOF_R$
SARD_NS_GO$:    JSR .kbank FAT_DIR_NEXT_SEC
                BCC SARD_NS_OK$
                JMP .kbank SARD_EOF_R$
SARD_NS_OK$:    LDA .word0 FAT_DIR_SEC_IDX
                STA .word0 SD_DIR_SEC
                REP #0x20
                LDA .word0 FAT_DIR_CLUS
                STA .word0 SD_DIR_CLUS
                STZ .word0 SD_DIR_ENT
                SEP #0x20

SARD_SCAN$:     REP #0x30
                LDX .word0 SD_DIR_ENT
SARD_LOOP$:     SEP #0x20
                LDA .word0 FAT_DIR_SEC_BUF,X
                BNE SARD_NOT_END$
                JMP .kbank SARD_EOF_R16$        ; $00 = end of directory
SARD_NOT_END$:  CMP #0xE5
                BEQ SARD_SKIP$                  ; $E5 = deleted
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x0F
                CMP #0x0F
                BEQ SARD_SKIP$                  ; $0F = VFAT LFN
                LDA .word0 (FAT_DIR_SEC_BUF+11),X
                AND #0x08
                BNE SARD_SKIP$                  ; $08 = volume label

                ; Valid entry found at offset X: copy 18 bytes to SD_CMD_BUF[0..17]
                LDY ##0
SARD_CPY_N$:    LDA .word0 FAT_DIR_SEC_BUF,X
                STA .word0 SD_CMD_BUF,Y
                INX
                INY
                CPY ##12                        ; 11-byte name + 1-byte attr
                BNE SARD_CPY_N$

                LDX .word0 SD_DIR_ENT
                LDA .word0 (FAT_DIR_SEC_BUF+26),X
                STA .word0 (SD_CMD_BUF+12)
                LDA .word0 (FAT_DIR_SEC_BUF+27),X
                STA .word0 (SD_CMD_BUF+13)
                LDA .word0 (FAT_DIR_SEC_BUF+28),X
                STA .word0 (SD_CMD_BUF+14)
                LDA .word0 (FAT_DIR_SEC_BUF+29),X
                STA .word0 (SD_CMD_BUF+15)
                LDA .word0 (FAT_DIR_SEC_BUF+30),X
                STA .word0 (SD_CMD_BUF+16)
                LDA .word0 (FAT_DIR_SEC_BUF+31),X
                STA .word0 (SD_CMD_BUF+17)

                ; Advance SD_DIR_ENT by 32 (if 512, store 513 sentinel for next-sector)
                REP #0x20
                LDA .word0 SD_DIR_ENT
                CLC
                ADC ##32
                CMP ##512
                BNE SARD_ST_ENT$
                LDA ##513
SARD_ST_ENT$:   STA .word0 SD_DIR_ENT
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x30
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

SARD_SKIP$:     REP #0x20
                TXA
                CLC
                ADC ##32
                STA .word0 SD_DIR_ENT
                TAX
                CPX ##512
                BEQ SARD_SKIP_NS$
                JMP .kbank SARD_LOOP$
SARD_SKIP_NS$:  SEP #0x30
                JMP .kbank SARD_NEXT_S$

SARD_EOF_R16$:  SEP #0x30
SARD_EOF_R$:    REP #0x20
                LDA .word0 SD_PATH_SAV_C
                STA .word0 FAT_CUR_DIR_CLUS
                SEP #0x20
SARD_EOF$:      STZ .word0 SD_DIR_OPEN
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

; ----------------------------------------------------------------------------
; SD_API_SEEK: Seek current open input file (SD_IN)
; In:  SD_CMD_BUF[0..3] = 32-bit signed offset (little-endian)
;      SD_CMD_BUF[4]    = whence (0=SEEK_SET, 1=SEEK_CUR, 2=SEEK_END)
; Out: C=0 OK, SD_CMD_BUF[0..3] = new 32-bit position
;      C=1 error
; ----------------------------------------------------------------------------
SD_API_SEEK:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_SYNC_IN_SLOT
                JSR .kbank SD_ENSURE_MOUNTED
                BCC SAPI_SK_MNT$
                BRL SAPI_SK_ERR$

SAPI_SK_MNT$:   ; Determine base position according to whence
                LDA .word0 (SD_CMD_BUF+4)
                BEQ SAPI_SK_SET$
                CMP #1
                BEQ SAPI_SK_CUR$
                CMP #2
                BEQ SAPI_SK_END$
                BRL SAPI_SK_ERR$

SAPI_SK_SET$:   REP #0x20
                LDA .word0 SD_CMD_BUF
                STA .word0 (SD_CMD_BUF+8)
                LDA .word0 (SD_CMD_BUF+2)
                STA .word0 (SD_CMD_BUF+10)
                BRA SAPI_SK_CLAMP$

SAPI_SK_CUR$:   REP #0x20
                ; cur = FAT_ENT_SIZE - FAT_IN_REM
                SEC
                LDA .word0 FAT_ENT_SIZE
                SBC .word0 FAT_IN_REM
                STA .word0 (SD_CMD_BUF+8)
                LDA .word0 (FAT_ENT_SIZE+2)
                SBC .word0 (FAT_IN_REM+2)
                STA .word0 (SD_CMD_BUF+10)
                ; target = cur + offset
                CLC
                LDA .word0 (SD_CMD_BUF+8)
                ADC .word0 SD_CMD_BUF
                STA .word0 (SD_CMD_BUF+8)
                LDA .word0 (SD_CMD_BUF+10)
                ADC .word0 (SD_CMD_BUF+2)
                STA .word0 (SD_CMD_BUF+10)
                BRA SAPI_SK_CLAMP$

SAPI_SK_END$:   REP #0x20
                ; target = FAT_ENT_SIZE + offset
                CLC
                LDA .word0 FAT_ENT_SIZE
                ADC .word0 SD_CMD_BUF
                STA .word0 (SD_CMD_BUF+8)
                LDA .word0 (FAT_ENT_SIZE+2)
                ADC .word0 (SD_CMD_BUF+2)
                STA .word0 (SD_CMD_BUF+10)

SAPI_SK_CLAMP$: ; If negative (bit 31 set), clamp to 0
                LDA .word0 (SD_CMD_BUF+10)
                BPL SAPI_SK_CHKMAX$
                STZ .word0 (SD_CMD_BUF+8)
                STZ .word0 (SD_CMD_BUF+10)
                BRA SAPI_SK_REM$

SAPI_SK_CHKMAX$:; If target > FAT_ENT_SIZE, clamp to FAT_ENT_SIZE
                SEC
                LDA .word0 (SD_CMD_BUF+8)
                SBC .word0 FAT_ENT_SIZE
                LDA .word0 (SD_CMD_BUF+10)
                SBC .word0 (FAT_ENT_SIZE+2)
                BCC SAPI_SK_REM$
                LDA .word0 FAT_ENT_SIZE
                STA .word0 (SD_CMD_BUF+8)
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (SD_CMD_BUF+10)

SAPI_SK_REM$:   ; FAT_IN_REM = FAT_ENT_SIZE - target
                SEC
                LDA .word0 FAT_ENT_SIZE
                SBC .word0 (SD_CMD_BUF+8)
                STA .word0 FAT_IN_REM
                LDA .word0 (FAT_ENT_SIZE+2)
                SBC .word0 (SD_CMD_BUF+10)
                STA .word0 (FAT_IN_REM+2)

                ; If at exact EOF (FAT_IN_REM == 0), skip cluster walk
                LDA .word0 FAT_IN_REM
                ORA .word0 (FAT_IN_REM+2)
                BNE SAPI_SK_WALK$
                LDA ##512
                STA .word0 SD_IN_IDX
                BRL SAPI_SK_OK$

SAPI_SK_WALK$:  ; byte_in_sec = target & 511 -> SD_CMD_BUF+14
                LDA .word0 (SD_CMD_BUF+8)
                AND ##0x01FF
                STA .word0 (SD_CMD_BUF+14)

                ; sector_offset = target >> 9 -> SD_CMD_BUF+12 (handles up to 32 MB)
                SEP #0x20
                LDA .word0 (SD_CMD_BUF+11)
                LSR A
                REP #0x20
                LDA .word0 (SD_CMD_BUF+9)
                ROR A
                STA .word0 (SD_CMD_BUF+12)

                ; Start at FAT_IN_START_CLUS and advance clusters
                LDA .word0 FAT_IN_START_CLUS
                STA .word0 FAT_IN_CUR_CLUS

                ; Zero-extend FAT_SEC_PER_CLUS into SD_CMD_BUF+16
                LDA .word0 FAT_SEC_PER_CLUS
                AND ##0x00FF
                STA .word0 (SD_CMD_BUF+16)

SAPI_SK_CLOOP$: SEC
                LDA .word0 (SD_CMD_BUF+12)
                SBC .word0 (SD_CMD_BUF+16)
                BCC SAPI_SK_SEC$
                STA .word0 (SD_CMD_BUF+12)

                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCC SAPI_SK_CLOOP_FGET_OK$
                BRL SAPI_SK_ERR$
SAPI_SK_CLOOP_FGET_OK$:
                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##0xFFF8
                BCC SAPI_SK_NOT_EOC$
                BRL SAPI_SK_ERR16$
SAPI_SK_NOT_EOC$:
                CMP ##2
                BCS SAPI_SK_CLUS_OK$
                BRL SAPI_SK_ERR16$
SAPI_SK_CLUS_OK$:
                STA .word0 FAT_IN_CUR_CLUS
                BRA SAPI_SK_CLOOP$

SAPI_SK_SEC$:   SEP #0x20
                LDA .word0 (SD_CMD_BUF+12)
                STA .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 (SD_CMD_BUF+14)
                BEQ SAPI_SK_LAZY$

                ; Mid-sector offset: preload current sector into SD_IN_BUF
                SEP #0x20
                JSR .kbank FAT_READ_IN_CUR_SEC
                BCC SAPI_SK_RD_OK$
                BRL SAPI_SK_ERR$
SAPI_SK_RD_OK$:
                INC .word0 FAT_IN_SEC_IN_CLUS
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BCC SAPI_SK_SEC_IDX$
                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCC SAPI_SK_FGET_OK$
                BRL SAPI_SK_ERR$
SAPI_SK_FGET_OK$:
                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##0xFFF8
                BCC SAPI_SK_SEC_EOC_OK$
                BRL SAPI_SK_ERR16$
SAPI_SK_SEC_EOC_OK$:
                CMP ##2
                BCS SAPI_SK_SEC_CLUS_OK$
                BRL SAPI_SK_ERR16$
SAPI_SK_SEC_CLUS_OK$:
                STA .word0 FAT_IN_CUR_CLUS
SAPI_SK_SEC_IDX$:REP #0x20
                LDA .word0 (SD_CMD_BUF+14)
                STA .word0 SD_IN_IDX
                BRL SAPI_SK_OK$

SAPI_SK_LAZY$:  LDA ##512
                STA .word0 SD_IN_IDX

SAPI_SK_OK$:    ; Return clamped 32-bit position in SD_CMD_BUF[0..3]
                LDA .word0 (SD_CMD_BUF+8)
                STA .word0 SD_CMD_BUF
                LDA .word0 (SD_CMD_BUF+10)
                STA .word0 (SD_CMD_BUF+2)
                SEP #0x20
                JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                REP #0x20
                LDA ##0x0000
                CLC
                SYS_EXIT

SAPI_SK_ERR16$: SEP #0x20
SAPI_SK_ERR$:   JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                REP #0x20
                LDA ##0xFFFF
                SEC
                SYS_EXIT

; ----------------------------------------------------------------------------
; SD_SYNC_IN_SLOT / SD_SYNC_OUT_SLOT:
; Lazy slot switcher: if SD_ACTIVE_FD == SD_CUR_*_SLOT, returns in 3 instructions.
; Otherwise performs an unrolled 16-bit register swap (no ZP, no indirects).
; Preserves A, X, Y, and processor flags.
; ----------------------------------------------------------------------------
SD_SYNC_IN_SLOT:
                PHP
                SEP #0x20
                PHA
                LDA .word0 SD_ACTIVE_FD
                CMP .word0 SD_CUR_IN_SLOT
                BNE SSIS_SWAP$
                PLA
                PLP
                RTS
SSIS_SWAP$:
                STA .word0 SD_CUR_IN_SLOT
                REP #0x30
                PHX
                LDA .word0 FAT_IN_START_CLUS
                LDX .word0 (SD_IN2_META+0)
                STX .word0 FAT_IN_START_CLUS
                STA .word0 (SD_IN2_META+0)
                LDA .word0 FAT_IN_CUR_CLUS
                LDX .word0 (SD_IN2_META+2)
                STX .word0 FAT_IN_CUR_CLUS
                STA .word0 (SD_IN2_META+2)
                LDA .word0 FAT_IN_REM
                LDX .word0 (SD_IN2_META+4)
                STX .word0 FAT_IN_REM
                STA .word0 (SD_IN2_META+4)
                LDA .word0 (FAT_IN_REM+2)
                LDX .word0 (SD_IN2_META+6)
                STX .word0 (FAT_IN_REM+2)
                STA .word0 (SD_IN2_META+6)
                LDA .word0 SD_IN_IDX
                LDX .word0 (SD_IN2_META+8)
                STX .word0 SD_IN_IDX
                STA .word0 (SD_IN2_META+8)
                LDA .word0 SD_IN_LEN
                LDX .word0 (SD_IN2_META+10)
                STX .word0 SD_IN_LEN
                STA .word0 (SD_IN2_META+10)
                LDA .word0 FAT_ENT_SIZE
                LDX .word0 (SD_IN2_META+12)
                STX .word0 FAT_ENT_SIZE
                STA .word0 (SD_IN2_META+12)
                LDA .word0 (FAT_ENT_SIZE+2)
                LDX .word0 (SD_IN2_META+14)
                STX .word0 (FAT_ENT_SIZE+2)
                STA .word0 (SD_IN2_META+14)
                LDA .word0 SD_IN_DIR_CLUS
                LDX .word0 (SD_IN2_META+16)
                STX .word0 SD_IN_DIR_CLUS
                STA .word0 (SD_IN2_META+16)
                SEP #0x20
                LDA .word0 FAT_IN_SEC_IN_CLUS
                XBA
                LDA .word0 (SD_IN2_META+18)
                STA .word0 FAT_IN_SEC_IN_CLUS
                XBA
                STA .word0 (SD_IN2_META+18)
                REP #0x10
                PLX
                SEP #0x20
SSIS_DONE$:     PLA
                PLP
                RTS

SD_SYNC_OUT_SLOT:
                PHP
                SEP #0x20
                PHA
                LDA .word0 SD_ACTIVE_FD
                CMP .word0 SD_CUR_OUT_SLOT
                BNE SSOS_SWAP$
                PLA
                PLP
                RTS
SSOS_SWAP$:
                STA .word0 SD_CUR_OUT_SLOT
                REP #0x30
                PHX
                LDA .word0 FAT_OUT_START_CLUS
                LDX .word0 (SD_OUT2_META+0)
                STX .word0 FAT_OUT_START_CLUS
                STA .word0 (SD_OUT2_META+0)
                LDA .word0 FAT_OUT_CUR_CLUS
                LDX .word0 (SD_OUT2_META+2)
                STX .word0 FAT_OUT_CUR_CLUS
                STA .word0 (SD_OUT2_META+2)
                LDA .word0 SD_OUT_LEN
                LDX .word0 (SD_OUT2_META+4)
                STX .word0 SD_OUT_LEN
                STA .word0 (SD_OUT2_META+4)
                LDA .word0 SD_OUT_IDX
                LDX .word0 (SD_OUT2_META+6)
                STX .word0 SD_OUT_IDX
                STA .word0 (SD_OUT2_META+6)
                LDA .word0 SD_OUT_DIR_CLUS
                LDX .word0 (SD_OUT2_META+8)
                STX .word0 SD_OUT_DIR_CLUS
                STA .word0 (SD_OUT2_META+8)
                LDA .word0 (SD_OUT_NAME+0)
                LDX .word0 (SD_OUT2_META+10)
                STX .word0 (SD_OUT_NAME+0)
                STA .word0 (SD_OUT2_META+10)
                LDA .word0 (SD_OUT_NAME+2)
                LDX .word0 (SD_OUT2_META+12)
                STX .word0 (SD_OUT_NAME+2)
                STA .word0 (SD_OUT2_META+12)
                LDA .word0 (SD_OUT_NAME+4)
                LDX .word0 (SD_OUT2_META+14)
                STX .word0 (SD_OUT_NAME+4)
                STA .word0 (SD_OUT2_META+14)
                LDA .word0 (SD_OUT_NAME+6)
                LDX .word0 (SD_OUT2_META+16)
                STX .word0 (SD_OUT_NAME+6)
                STA .word0 (SD_OUT2_META+16)
                LDA .word0 (SD_OUT_NAME+8)
                LDX .word0 (SD_OUT2_META+18)
                STX .word0 (SD_OUT_NAME+8)
                STA .word0 (SD_OUT2_META+18)
                LDA .word0 (SD_OUT_LEN+2)
                LDX .word0 (SD_OUT2_META+22)
                STX .word0 (SD_OUT_LEN+2)
                STA .word0 (SD_OUT2_META+22)
                SEP #0x20
                LDA .word0 (SD_OUT_NAME+10)
                XBA
                LDA .word0 (SD_OUT2_META+20)
                STA .word0 (SD_OUT_NAME+10)
                XBA
                STA .word0 (SD_OUT2_META+20)
                LDA .word0 FAT_OUT_SEC_IN_CLUS
                XBA
                LDA .word0 (SD_OUT2_META+21)
                STA .word0 FAT_OUT_SEC_IN_CLUS
                XBA
                STA .word0 (SD_OUT2_META+21)
                REP #0x10
                PLX
                SEP #0x20
SSOS_DONE$:     PLA
                PLP
                RTS

; ============================================================================
; BI-DIRECTIONAL UART FILE TRANSFER (PUT / GET) — BANK $21 SD-DOS
; Triggered by Monitor STA1 hook on 0x10 0x02 (DLE STX).
; Buffers reside in Bank $1F (sd_dos_bss); DBR = $1F via SYS_ENTER/SYS_EXIT.
; ============================================================================
UX_ACK          .equ 0x06
UX_NAK          .equ 0x15
UX_CAN          .equ 0x18

UART_XFER_ENTRY:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                STZ .word0 SD_ACTIVE_FD
                JSR .kbank SD_SYNC_IN_SLOT
                JSR .kbank SD_SYNC_OUT_SLOT

                ; Verify second magic byte is STX ($02); if not, return C=1 with byte in A
                JSR .kbank UX_GET_BYTE
                BCC UX_CHK_STX$
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC                     ; Timeout after stray DLE -> return to START
                SYS_EXIT
UX_CHK_STX$:    CMP #0x02
                BEQ UX_STX_OK$
                PHA
                JSR .kbank SD_RESTORE_DP
                PLA
                PLY
                PLX
                SEC                     ; Not STX -> let Monitor process byte in A
                SYS_EXIT
UX_STX_OK$:
                ; Read command byte: 'P' (PUT) or 'G' (GET)
                JSR .kbank UX_GET_BYTE
                BCC UX_CMD_OK$
                JMP .kbank UX_FAIL_EXIT$
UX_CMD_OK$:     CMP #'P'
                BEQ UX_DO_PUT$
                CMP #'G'
                BEQ UX_GO_GET$
                JMP .kbank UX_FAIL_EXIT$
UX_GO_GET$:     JMP .kbank UX_DO_GET$

; ----------------------------------------------------------------------------
; PUT: Host -> NEO SD Card
; Wire: [path_len][path][file_size_u32_le] -> RECEIVING\r\n + ACK
;       Loop: [chunk_len_u16_le][payload][crc16_u16_le] -> ACK / NAK
;       End:  DONE\r\n
; ----------------------------------------------------------------------------
UX_DO_PUT$:
                JSR .kbank UX_READ_PATH
                BCC UXP_PATH_OK$
                JMP .kbank UX_PUT_FAIL$
UXP_PATH_OK$:
                ; Read 32-bit file_size (LE) into UART_FILE_SIZE & UART_REM
                LDX #0
UXP_SZ_L$:      JSR .kbank UX_GET_BYTE
                BCC UXP_SZ_OK$
                JMP .kbank UX_PUT_FAIL$
UXP_SZ_OK$:     STA .word0 UART_FILE_SIZE,X
                STA .word0 UART_REM,X
                INX
                CPX #4
                BNE UXP_SZ_L$

                ; Announce RECEIVING\r\n on console
                JSR .kbank CRLF
                LDY #M_UX_RECV-M_UX_BASE
                JSR .kbank UX_PRINT
                JSR .kbank CRLF

                ; Mount FAT16 & resolve target file path
                JSR .kbank SD_ENSURE_MOUNTED
                BCC UXP_MNT_OK$
                JMP .kbank UX_PUT_CAN$
UXP_MNT_OK$:    JSR .kbank SD_RESOLVE_FILE_PATH
                BCC UXP_RES_OK$
                JMP .kbank UX_PUT_CAN$
UXP_RES_OK$:
                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_OUT_DIR_CLUS
                SEP #0x20
                LDX #0
UXP_CPY_N$:     LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_OUT_NAME,X
                INX
                CPX #11
                BNE UXP_CPY_N$

                ; Overwrite existing regular file (reclaim its cluster chain)
                JSR .kbank FAT_FIND_IN_PATH
                BCS UXP_ALLOC$
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ UXP_NOT_DIR$
                JMP .kbank UX_PUT_CAN$      ; Refuse to overwrite directory
UXP_NOT_DIR$:   REP #0x20
                LDA .word0 FAT_ENT_CLUS
                CMP ##2
                BCC UXP_ALC16$
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_FREE_CHAIN
                BCC UXP_FREE_OK$
                JMP .kbank UX_PUT_CAN$
UXP_FREE_OK$:   JSR .kbank FAT_FLUSH_WIN
                BCC UXP_ALLOC$
                JMP .kbank UX_PUT_CAN$
UXP_ALC16$:     SEP #0x20

UXP_ALLOC$:     REP #0x20
                STZ .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCC UXP_ALC_OK$
                JMP .kbank UX_PUT_CAN$
UXP_ALC_OK$:    REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_OUT_CUR_CLUS
                SEP #0x20
                STZ .word0 FAT_OUT_SEC_IN_CLUS

                ; Signal host: header accepted, ready for blocks
                LDA #UX_ACK
                JSR .kbank UX_PUT_BYTE

UXP_BLK_LOOP$:  REP #0x20
                LDA .word0 UART_REM
                ORA .word0 (UART_REM+2)
                SEP #0x20
                BNE UXP_HAS_REM$
                JMP .kbank UXP_FINISH$
UXP_HAS_REM$:
                ; Read chunk_len (u16 LE)
                JSR .kbank UX_GET_BYTE
                BCC UXP_CL0_OK$
                JMP .kbank UX_PUT_CAN$
UXP_CL0_OK$:    STA .word0 UART_CHUNK_LEN
                JSR .kbank UX_GET_BYTE
                BCC UXP_CL1_OK$
                JMP .kbank UX_PUT_CAN$
UXP_CL1_OK$:    STA .word0 (UART_CHUNK_LEN+1)

                ; Validate 1 <= chunk_len <= 512
                REP #0x20
                LDA .word0 UART_CHUNK_LEN
                BNE UXP_CL_NZ$
                JMP .kbank UXP_BAD_BLK16$
UXP_CL_NZ$:     CMP ##513
                BCC UXP_CL_OK16$
                JMP .kbank UXP_BAD_BLK16$
UXP_CL_OK16$:   SEP #0x20

                ; Receive chunk_len bytes into UART_XFER_BUF
                REP #0x10
                LDX ##0
UXP_RX_L$:      JSR .kbank UX_GET_BYTE
                BCC UXP_RX_OK$
                JMP .kbank UXP_RX_ERR16$
UXP_RX_OK$:     STA .word0 UART_XFER_BUF,X
                INX
                CPX .word0 UART_CHUNK_LEN
                BNE UXP_RX_L$
                SEP #0x10

                ; Read wire CRC-16 (u16 LE)
                JSR .kbank UX_GET_BYTE
                BCC UXP_CR0_OK$
                JMP .kbank UX_PUT_CAN$
UXP_CR0_OK$:    STA .word0 UART_WIRE_CRC
                JSR .kbank UX_GET_BYTE
                BCC UXP_CR1_OK$
                JMP .kbank UX_PUT_CAN$
UXP_CR1_OK$:    STA .word0 (UART_WIRE_CRC+1)

                ; Compute CRC-16/CCITT-FALSE over UART_XFER_BUF[0..chunk_len-1]
                JSR .kbank UX_CRC16_XFERBUF
                REP #0x20
                LDA .word0 UART_CALC_CRC
                CMP .word0 UART_WIRE_CRC
                SEP #0x20
                BNE UXP_SEND_NAK$

                ; Copy UART_XFER_BUF -> SD_OUT_BUF (zero-pad to 512) & write sector
                REP #0x30
                LDX ##0
                SEP #0x20
UXP_CPY_B$:     LDA .word0 UART_XFER_BUF,X
                STA .word0 SD_OUT_BUF,X
                INX
                CPX .word0 UART_CHUNK_LEN
                BNE UXP_CPY_B$
UXP_PAD_B$:     CPX ##512
                BEQ UXP_WR_SEC$
                STZ .word0 SD_OUT_BUF,X
                INX
                BRA UXP_PAD_B$

UXP_WR_SEC$:    SEP #0x30
                JSR .kbank FAT_WRITE_OUT_CUR_SEC
                BCS UX_PUT_CAN$

                ; Subtract chunk_len from 32-bit UART_REM
                REP #0x20
                LDA .word0 UART_REM
                SEC
                SBC .word0 UART_CHUNK_LEN
                STA .word0 UART_REM
                LDA .word0 (UART_REM+2)
                SBC ##0
                STA .word0 (UART_REM+2)
                ORA .word0 UART_REM
                SEP #0x20
                BEQ UXP_BLK_ACK$

                ; Advance sector/cluster for next block
                INC .word0 FAT_OUT_SEC_IN_CLUS
                LDA .word0 FAT_OUT_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BNE UXP_BLK_ACK$
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCS UX_PUT_CAN$
                REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_OUT_CUR_CLUS
                SEP #0x20

UXP_BLK_ACK$:   LDA #UX_ACK
                JSR .kbank UX_PUT_BYTE
                JMP .kbank UXP_BLK_LOOP$

UXP_BAD_BLK16$: SEP #0x20
UXP_SEND_NAK$:  LDA #UX_NAK
                JSR .kbank UX_PUT_BYTE
                JMP .kbank UXP_BLK_LOOP$

UXP_RX_ERR16$:  SEP #0x10
UX_PUT_CAN$:    LDA #UX_CAN
                JSR .kbank UX_PUT_BYTE
UX_PUT_FAIL$:   JMP .kbank UX_FAIL_EXIT$

UXP_FINISH$:    ; Create/update FAT16 directory entry with full 32-bit size
                LDA #0x20
                STA .word0 FAT_ENT_ATTR
                REP #0x20
                LDA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_ENT_CLUS
                LDA .word0 UART_FILE_SIZE
                STA .word0 FAT_ENT_SIZE
                LDA .word0 (UART_FILE_SIZE+2)
                STA .word0 (FAT_ENT_SIZE+2)
                SEP #0x20
                LDX #0
UXP_REST_N$:    LDA .word0 SD_OUT_NAME,X
                STA .word0 FAT_NAME_BUF,X
                INX
                CPX #11
                BNE UXP_REST_N$
                REP #0x20
                LDA .word0 SD_OUT_DIR_CLUS
                JSR .kbank FAT_CREATE_IN_A
                BCS UX_PUT_FAIL$
                JMP .kbank UX_OK_EXIT$

; ----------------------------------------------------------------------------
; GET: NEO SD Card -> Host
; Wire: [path_len][path] -> SENDING\r\n + [0x00][file_size_u32_le] (or [0xFF])
;       Loop: [chunk_len_u16_le][payload][crc16_u16_le] <- ACK / NAK / CAN
;       End:  DONE\r\n
; ----------------------------------------------------------------------------
UX_DO_GET$:
                JSR .kbank UX_READ_PATH
                BCC UXG_PATH_OK$
                JMP .kbank UX_GET_ERR$
UXG_PATH_OK$:
                JSR .kbank CRLF
                LDY #M_UX_SEND-M_UX_BASE
                JSR .kbank UX_PRINT
                JSR .kbank CRLF

                JSR .kbank SD_ENSURE_MOUNTED
                BCC UXG_MNT_OK$
                JMP .kbank UX_GET_ERR$
UXG_MNT_OK$:    JSR .kbank SD_RESOLVE_FILE_PATH
                BCC UXG_RES_OK$
                JMP .kbank UX_GET_ERR$
UXG_RES_OK$:    JSR .kbank FAT_FIND_IN_PATH
                BCC UXG_FND_OK$
                JMP .kbank UX_GET_ERR$
UXG_FND_OK$:    LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BEQ UXG_NOT_DIR$
                JMP .kbank UX_GET_ERR$      ; Reject directories
UXG_NOT_DIR$:
                ; Send status 0x00 (OK) + 4-byte file size (LE)
                LDA #0x00
                JSR .kbank UX_PUT_BYTE
                LDX #0
UXG_SZ_L$:      LDA .word0 FAT_ENT_SIZE,X
                STA .word0 UART_REM,X
                JSR .kbank UX_PUT_BYTE
                INX
                CPX #4
                BNE UXG_SZ_L$

                REP #0x20
                LDA .word0 FAT_ENT_CLUS
                STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20
                STZ .word0 FAT_IN_SEC_IN_CLUS

UXG_BLK_LOOP$:  REP #0x20
                LDA .word0 UART_REM
                ORA .word0 (UART_REM+2)
                SEP #0x20
                BNE UXG_HAS_REM$
                JMP .kbank UX_OK_EXIT$
UXG_HAS_REM$:
                ; chunk_len = min(512, UART_REM)
                REP #0x20
                LDA .word0 (UART_REM+2)
                BNE UXG_FULL512$
                LDA .word0 UART_REM
                CMP ##512
                BCC UXG_SET_LEN$
UXG_FULL512$:   LDA ##512
UXG_SET_LEN$:   STA .word0 UART_CHUNK_LEN
                SEP #0x20

                ; Read current sector into SD_IN_BUF & copy to UART_XFER_BUF
                JSR .kbank FAT_READ_IN_CUR_SEC
                BCC UXG_RD_OK$
                JMP .kbank UX_FAIL_EXIT$
UXG_RD_OK$:     REP #0x10
                LDX ##0
UXG_CPY_L$:     LDA .word0 SD_IN_BUF,X
                STA .word0 UART_XFER_BUF,X
                INX
                CPX .word0 UART_CHUNK_LEN
                BNE UXG_CPY_L$
                SEP #0x10

                JSR .kbank UX_CRC16_XFERBUF

UXG_TX_RETRY$:  ; Transmit [chunk_len_u16_le][payload][crc16_u16_le]
                LDA .word0 UART_CHUNK_LEN
                JSR .kbank UX_PUT_BYTE
                LDA .word0 (UART_CHUNK_LEN+1)
                JSR .kbank UX_PUT_BYTE

                REP #0x10
                LDX ##0
UXG_TX_L$:      LDA .word0 UART_XFER_BUF,X
                PHX
                SEP #0x10
                JSR .kbank UX_PUT_BYTE
                REP #0x10
                PLX
                INX
                CPX .word0 UART_CHUNK_LEN
                BNE UXG_TX_L$
                SEP #0x10

                LDA .word0 UART_CALC_CRC
                JSR .kbank UX_PUT_BYTE
                LDA .word0 (UART_CALC_CRC+1)
                JSR .kbank UX_PUT_BYTE

                ; Wait for host ACK / NAK / CAN
                JSR .kbank UX_GET_BYTE
                BCS UX_FAIL_EXIT$
                CMP #UX_ACK
                BEQ UXG_ADVANCE$
                CMP #UX_NAK
                BEQ UXG_TX_RETRY$
                BRA UX_FAIL_EXIT$

UXG_ADVANCE$:   REP #0x20
                LDA .word0 UART_REM
                SEC
                SBC .word0 UART_CHUNK_LEN
                STA .word0 UART_REM
                LDA .word0 (UART_REM+2)
                SBC ##0
                STA .word0 (UART_REM+2)
                ORA .word0 UART_REM
                SEP #0x20
                BEQ UX_OK_EXIT$

                INC .word0 FAT_IN_SEC_IN_CLUS
                LDA .word0 FAT_IN_SEC_IN_CLUS
                CMP .word0 FAT_SEC_PER_CLUS
                BNE UXG_NEXT_J$
                STZ .word0 FAT_IN_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_IN_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCS UX_FAIL_EXIT$
                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                STA .word0 FAT_IN_CUR_CLUS
                SEP #0x20
UXG_NEXT_J$:    JMP .kbank UXG_BLK_LOOP$

UX_GET_ERR$:    LDA #0xFF
                JSR .kbank UX_PUT_BYTE

UX_FAIL_EXIT$:  JSR .kbank SD_DESELECT
                LDY #M_UX_ERR-M_UX_BASE
                JSR .kbank UX_PRINT
                JSR .kbank CRLF
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

UX_OK_EXIT$:    JSR .kbank SD_DESELECT
                LDY #M_DONE-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

; ----------------------------------------------------------------------------
; UX_PRINT: Print MSB-terminated string at M_UX_BASE + Y
; ----------------------------------------------------------------------------
UX_PRINT:       PHX
                TYX
UXP_PR_L$:      LDA long:M_UX_BASE,X
                PHA
                AND #0x7F
                JSL OUTPUT_ENTRY
                INX
                PLA
                BPL UXP_PR_L$
                PLX
                RTS

M_UX_BASE:
M_UX_RECV:      .ascii "RECEIVIN"
                .byte 0xC7                  ; "RECEIVING" ('G' | 0x80)
M_UX_SEND:      .ascii "SENDIN"
                .byte 0xC7                  ; "SENDING" ('G' | 0x80)
M_UX_ERR:       .ascii "ER"
                .byte 0xD2                  ; "ERR" ('R' | 0x80)

; ----------------------------------------------------------------------------
; UX_READ_PATH: Read [path_len (1..79)][path_bytes] into SD_CMD_BUF (NUL-term)
; ----------------------------------------------------------------------------
UX_READ_PATH:   JSR .kbank UX_GET_BYTE
                BCS UXRP_ERR$
                BEQ UXRP_ERR$
                CMP #80
                BCS UXRP_ERR$
                STA .word0 UART_PATH_LEN
                LDX #0
UXRP_L$:        JSR .kbank UX_GET_BYTE
                BCS UXRP_ERR$
                STA .word0 SD_CMD_BUF,X
                INX
                CPX .word0 UART_PATH_LEN
                BNE UXRP_L$
                STZ .word0 SD_CMD_BUF,X
                CLC
                RTS
UXRP_ERR$:      SEC
                RTS

; ----------------------------------------------------------------------------
; UX_GET_BYTE: Poll UART_A (Bank $00 long addressing) with timeout
; OUTPUT: Carry Clear + A = raw 8-bit byte; Carry Set = timeout
; PRESERVES: X, Y (works in 8-bit or 16-bit X/Y)
; ----------------------------------------------------------------------------
UX_GET_BYTE:    PHP
                SEP #0x20
                LDA #0x10                   ; ~1M poll loops (~2s @ 4MHz)
                STA .word0 UART_TO_HI
                STZ .word0 UART_TO_LO
                STZ .word0 (UART_TO_LO+1)
UXGB_POLL$:     LDA long:UART_A+REG_LSR
                AND #0x01
                BNE UXGB_RD$
                DEC .word0 UART_TO_LO
                BNE UXGB_POLL$
                DEC .word0 (UART_TO_LO+1)
                BNE UXGB_POLL$
                DEC .word0 UART_TO_HI
                BNE UXGB_POLL$
                PLP
                SEC
                RTS
UXGB_RD$:       LDA long:UART_A+REG_THR_RHR
                PLP
                CMP #0                      ; Set Z/N from received byte
                CLC
                RTS

; ----------------------------------------------------------------------------
; UX_PUT_BYTE: Transmit raw 8-bit byte in A directly to UART_A (no bit-7 strip)
; PRESERVES: X, Y
; ----------------------------------------------------------------------------
UX_PUT_BYTE:    PHP
                SEP #0x20
                PHA
UXPB_WAIT$:     LDA long:UART_A+REG_LSR
                AND #0x20                   ; Bit 5 = THRE (TX holding reg empty)
                BEQ UXPB_WAIT$
                PLA
                STA long:UART_A+REG_THR_RHR
                PLP
                RTS

; ----------------------------------------------------------------------------
; UX_CRC16_XFERBUF: Compute CRC-16/CCITT-FALSE (poly $1021, init $FFFF)
;                   over UART_XFER_BUF[0 .. UART_CHUNK_LEN - 1]
; OUTPUT: UART_CALC_CRC (16-bit LE)
; ----------------------------------------------------------------------------
UX_CRC16_XFERBUF:
                PHP
                REP #0x30
                LDA ##0xFFFF
                STA .word0 UART_CALC_CRC
                LDX ##0
UXC_BYTE_L$:    CPX .word0 UART_CHUNK_LEN
                BEQ UXC_DONE$
                SEP #0x20
                LDA .word0 UART_XFER_BUF,X
                EOR .word0 (UART_CALC_CRC+1)
                STA .word0 (UART_CALC_CRC+1)
                REP #0x20
                LDA .word0 UART_CALC_CRC
                LDY ##8
UXC_BIT_L$:     ASL A
                BCC UXC_NOXOR$
                EOR ##0x1021
UXC_NOXOR$:     DEY
                BNE UXC_BIT_L$
                STA .word0 UART_CALC_CRC
                INX
                BRA UXC_BYTE_L$
UXC_DONE$:      PLP
                RTS
; ============================================================================
; BANK $20 EXTENDED SD-DOS ROUTINES (Placed in Bank20_MonitorAPI, same PBR=$20)
;   - 24-bit DUMP_ENTRY / LOAD_ENTRY (>64 KB, PGZ_VALIDATE_RANGE protection)
;   - FAT_READ_OUT_CUR_SEC & SD_API_APPEND_OUT (FAT16 append stream open)
; ============================================================================
                .section monitor_api_far, text

; ============================================================================
; COMMAND: D - DUMP 24-BIT MEMORY RANGE TO SD CARD (>64 KB CAPABLE)
;   Valid SRAM ranges (enforced via PGZ_VALIDATE_RANGE):
;     - Bank $00: $00:0200 .. $00:9FFF
;     - Banks $01 .. $1E: $01:0000 .. $1E:FFFF (up to 1,920 KB contiguous)
; ============================================================================
DUMP_RTS2:         SYS_EXIT

DUMP_ENTRY:        SYS_ENTER
                   STZ .word0 SD_ACTIVE_FD
                   JSR .kbank SD_SYNC_OUT_SLOT
                   JSR .kbank CRLF
                   JSL FROM_ENTRY             ; 24-bit FROM= into ADDR_BANK:ADDR
                   BCS DUMP_RTS2
                   JSR .kbank BLANK
                   JSL ADDRS1_ENTRY
                   ; Save 24-bit start address in SD_PGZ_ADDR[0..2]
                   LDA long:ADDR
                   STA .word0 SD_PGZ_ADDR
                   LDA long:ADDR+1
                   STA .word0 (SD_PGZ_ADDR+1)
                   LDA long:ADDR_BANK
                   STA .word0 (SD_PGZ_ADDR+2)
                   STZ .word0 (SD_PGZ_ADDR+3)

                   JSL TO_ENTRY               ; 24-bit inclusive TO= into ADDR_BANK:ADDR
                   BCS DUMP_RTS2
                   JSR .kbank CRLF

                   ; Prompt and parse path/filename into SD_CMD_BUF
                   LDY #M_SDFILE-M_SDFILE
                   JSR .kbank KEP
                   JSR .kbank GET_PATH
                   BCC DUMP_GN_OK$
                   JSR .kbank CRLF
                   JMP .kbank DUMP_RTS2
DUMP_GN_OK$:

                   ; --- 1. Calculate 24-bit Inclusive Length = (TO - FROM) + 1 ---
                   REP #0x20
                   SEC
                   LDA long:ADDR
                   SBC .word0 SD_PGZ_ADDR
                   STA .word0 SD_PGZ_LEN
                   SEP #0x20
                   LDA long:ADDR_BANK
                   SBC .word0 (SD_PGZ_ADDR+2)
                   BCS DUMP_LEN_SUB_OK$
                   JMP .kbank DUMP_WR_ERR$    ; Reject if TO < FROM
DUMP_LEN_SUB_OK$:
                   STA .word0 (SD_PGZ_LEN+2)
                   STZ .word0 (SD_PGZ_LEN+3)

                   ; +1 for inclusive range [FROM..TO]
                   REP #0x20
                   INC .word0 SD_PGZ_LEN
                   BNE DUMP_LEN_OK$
                   SEP #0x20
                   INC .word0 (SD_PGZ_LEN+2)
                   BNE DUMP_LEN_OK8$
                   JMP .kbank DUMP_WR_ERR$    ; Reject 16 MB wrap
DUMP_LEN_OK$:      SEP #0x20
DUMP_LEN_OK8$:

                   ; --- 2. Enforce SRAM Range Protection ($00:0200-$00:9FFF, $01-$1E) ---
                   JSR .kbank PGZ_VALIDATE_RANGE
                   BCC DUMP_RANGE_OK$
                   JMP .kbank DUMP_PROT_ERR$
DUMP_RANGE_OK$:
                   ; Save full 32-bit total size in SD_MV_SIZE for final directory entry
                   REP #0x20
                   LDA .word0 SD_PGZ_LEN
                   STA .word0 SD_MV_SIZE
                   STA .word0 SD_FILE_LEN
                   LDA .word0 (SD_PGZ_LEN+2)
                   STA .word0 (SD_MV_SIZE+2)
                   SEP #0x20

                   ; --- 3. Mount FAT16 & Resolve Target Path ---
                   JSR .kbank SD_ENSURE_MOUNTED
                   BCC DUMP_MNT_OK$
                   JMP .kbank DUMP_WR_ERR$
DUMP_MNT_OK$:
                   JSR .kbank SD_RESOLVE_FILE_PATH
                   BCC DUMP_PATH_OK$
                   JMP .kbank DUMP_WR_ERR$
DUMP_PATH_OK$:
                   REP #0x20
                   LDA .word0 SD_PATH_CLUS
                   STA .word0 SD_OUT_DIR_CLUS

DUMP_CHK_DUP$:     ; --- 4. Reject Duplicate Entry in Target Directory ---
                   JSR .kbank FAT_FIND_IN_A
                   BCS DUMP_NO_DUP$
                   JMP .kbank DUMP_EXISTS$
DUMP_NO_DUP$:

                   ; --- 5. Allocate Initial FAT16 Cluster ---
                   REP #0x20
                   STZ .word0 FAT_PREV_CLUS
                   SEP #0x20
                   JSR .kbank FAT_ALLOC_CLUSTER
                   BCC DUMP_INIT_CLUS_OK$
                   JMP .kbank DUMP_DISK_FULL$
DUMP_INIT_CLUS_OK$:

                   REP #0x20
                   LDA .word0 FAT_CLUS_ARG
                   STA .word0 FAT_OUT_START_CLUS
                   STA .word0 FAT_OUT_CUR_CLUS
                   SEP #0x20
                   STZ .word0 FAT_OUT_SEC_IN_CLUS

                   ; --- 6. Stream 24-bit Source Memory Across Cluster Chain ---
                   LDA .word0 SD_PGZ_ADDR
                   STA dp:SRC_PTR
                   LDA .word0 (SD_PGZ_ADDR+1)
                   STA dp:SRC_PTR+1
                   LDA .word0 (SD_PGZ_ADDR+2)
                   STA dp:SRC_PTR+2

DUMP_SEC_LOOP$:    ; chunk = min(512, 24-bit SD_PGZ_LEN) -> SD_LEN, subtract from SD_PGZ_LEN
                   REP #0x20
                   LDA .word0 (SD_PGZ_LEN+2)
                   AND ##0x00FF
                   BNE DUMP_FULL512$
                   LDA .word0 SD_PGZ_LEN
                   CMP ##512
                   BCC DUMP_SET_CHUNK$
DUMP_FULL512$:     LDA ##512
DUMP_SET_CHUNK$:   STA .word0 SD_LEN
                   STA .word0 TMP_MUL
                   LDA .word0 SD_PGZ_LEN
                   SEC
                   SBC .word0 TMP_MUL
                   STA .word0 SD_PGZ_LEN
                   BCS DUMP_SUB_OK$
                   SEP #0x20
                   DEC .word0 (SD_PGZ_LEN+2)
                   REP #0x20
DUMP_SUB_OK$:      SEP #0x20

                   ; Bulk MVN copy SD_LEN (1..512) bytes from [SRC_PTR] into SD_OUT_BUF (zero-padded)
                   JSR .kbank SD_COPY_TO_OUTBUF

                   ; Write SD_OUT_BUF to (FAT_OUT_CUR_CLUS, FAT_OUT_SEC_IN_CLUS)
                   JSR .kbank FAT_WRITE_OUT_CUR_SEC
                   BCS DUMP_WR_ERR$

                   ; Check if 24-bit SD_PGZ_LEN == 0
                   REP #0x20
                   LDA .word0 (SD_PGZ_LEN+2)
                   AND ##0x00FF
                   ORA .word0 SD_PGZ_LEN
                   SEP #0x20
                   BEQ DUMP_WRITE_DIR$

                   ; Advance sector within cluster; allocate/link new cluster on boundary
                   INC .word0 FAT_OUT_SEC_IN_CLUS
                   LDA .word0 FAT_OUT_SEC_IN_CLUS
                   CMP .word0 FAT_SEC_PER_CLUS
                   BNE DUMP_SEC_LOOP$

                   STZ .word0 FAT_OUT_SEC_IN_CLUS
                   REP #0x20
                   LDA .word0 FAT_OUT_CUR_CLUS
                   STA .word0 FAT_PREV_CLUS
                   SEP #0x20
                   JSR .kbank FAT_ALLOC_CLUSTER
                   BCS DUMP_DISK_FULL$
                   REP #0x20
                   LDA .word0 FAT_CLUS_ARG
                   STA .word0 FAT_OUT_CUR_CLUS
                   SEP #0x20
                   BRA DUMP_SEC_LOOP$

DUMP_WRITE_DIR$:   ; --- 7. Create FAT16 Directory Entry (full 32-bit size) ---
                   LDA #0x20
                   STA .word0 FAT_ENT_ATTR
                   REP #0x20
                   LDA .word0 FAT_OUT_START_CLUS
                   STA .word0 FAT_ENT_CLUS
                   LDA .word0 SD_MV_SIZE
                   STA .word0 FAT_ENT_SIZE
                   LDA .word0 (SD_MV_SIZE+2)
                   STA .word0 (FAT_ENT_SIZE+2)
                   LDA .word0 SD_OUT_DIR_CLUS
                   JSR .kbank FAT_CREATE_IN_A
                   BCS DUMP_DIR_FULL$

                   JSR .kbank SD_DESELECT
                   LDY #M_DONE-M_SDFILE
                   JSR .kbank KEP
                   BRA DUMP_EXIT$

DUMP_PROT_ERR$:    LDY #M_PROT_ERR-M_SDFILE
                   JSR .kbank KEP
                   BRA DUMP_EXIT$

DUMP_WR_ERR$:      JSR .kbank SD_DESELECT
                   LDY #M_SDERR-M_SDFILE
                   JSR .kbank KEP
                   BRA DUMP_EXIT$

DUMP_EXISTS$:      JSR .kbank SD_DESELECT
                   LDY #M_EXISTS-M_SDFILE
                   JSR .kbank KEP
                   BRA DUMP_EXIT$

DUMP_DIR_FULL$:    JSR .kbank SD_DESELECT
                   LDY #M_DIRFULL-M_SDFILE
                   JSR .kbank KEP
                   BRA DUMP_EXIT$

DUMP_DISK_FULL$:   JSR .kbank SD_DESELECT
                   LDY #M_DSKFULL-M_SDFILE
                   JSR .kbank KEP
                   BRA DUMP_EXIT$

DUMP_EXIT$:        JSR .kbank SD_DESELECT
                   JSR .kbank CRLF
                   JSL LL_ENTRY
                   SYS_EXIT

; ============================================================================
; COMMAND: L - LOAD FILE FROM SD CARD INTO 24-BIT SRAM (>64 KB CAPABLE)
;   Valid SRAM targets (enforced via PGZ_VALIDATE_RANGE):
;     - Bank $00: $00:0200 .. $00:9FFF
;     - Banks $01 .. $1E: $01:0000 .. $1E:FFFF (up to 1,920 KB contiguous)
; ============================================================================
LOAD_ENTRY:        SYS_ENTER
                   STZ .word0 SD_ACTIVE_FD
                   JSR .kbank SD_SYNC_IN_SLOT
                   JSR .kbank CRLF
                   LDY #M_LOAD_PROMPT-M_SDFILE
                   JSR .kbank KEP
                   JSR .kbank GET_PATH
                   BCC LOAD_GN_OK$
                   JSR .kbank CRLF
                   JMP .kbank LOAD_ABORT
LOAD_GN_OK$:

                   ; --- 1. Mount FAT16, Resolve Path & Locate Entry ---
                   JSR .kbank SD_ENSURE_MOUNTED
                   BCC LOAD_MNT_OK$
                   JMP .kbank LOAD_IO_ERR
LOAD_MNT_OK$:
                   JSR .kbank SD_RESOLVE_FILE_PATH
                   BCC LOAD_SEARCH$
                   JMP .kbank LOAD_NOT_FOUND

LOAD_SEARCH$:      JSR .kbank FAT_FIND_IN_PATH
                   BCC LOAD_CHK_DIR$
                   JMP .kbank LOAD_NOT_FOUND

LOAD_CHK_DIR$:     ; Reject subdirectory entries ($10)
                   LDA .word0 FAT_ENT_ATTR
                   AND #0x10
                   BEQ LOAD_NOT_DIR$
                   JMP .kbank LOAD_NOT_FOUND
LOAD_NOT_DIR$:

                   ; Reject files >= 16 MB (FAT_ENT_SIZE+3 != 0)
                   LDA .word0 (FAT_ENT_SIZE+3)
                   BEQ LOAD_SZ_OK$
                   JSR .kbank SD_DESELECT
                   JMP .kbank LOAD_PROT_ERR
LOAD_SZ_OK$:
                   REP #0x20
                   LDA .word0 FAT_ENT_SIZE
                   STA .word0 SD_PGZ_LEN
                   STA .word0 SD_FILE_LEN
                   LDA .word0 (FAT_ENT_SIZE+2)
                   STA .word0 (SD_PGZ_LEN+2)
                   LDA .word0 FAT_ENT_CLUS
                   STA .word0 FAT_IN_CUR_CLUS
                   SEP #0x20
                   STZ .word0 FAT_IN_SEC_IN_CLUS
                   JSR .kbank SD_DESELECT

                   ; --- 2. Prompt for 24-bit Destination Address ---
                   JSR .kbank BLANK
                   JSL FROM_ENTRY
                   BCC LOAD_GOT_ADDR$
                   JMP .kbank LOAD_ABORT

                   ; --- 3. Enforce SRAM Protection via PGZ_VALIDATE_RANGE ---
LOAD_GOT_ADDR$:    LDA long:ADDR
                   STA .word0 SD_PGZ_ADDR
                   LDA long:ADDR+1
                   STA .word0 (SD_PGZ_ADDR+1)
                   LDA long:ADDR_BANK
                   STA .word0 (SD_PGZ_ADDR+2)
                   STZ .word0 (SD_PGZ_ADDR+3)

                   ; 0-byte file: validate target bank/offset only, then succeed
                   LDA .word0 SD_PGZ_LEN
                   ORA .word0 (SD_PGZ_LEN+1)
                   ORA .word0 (SD_PGZ_LEN+2)
                   BNE LOAD_VAL_RANGE$
                   LDA .word0 (SD_PGZ_ADDR+2)
                   CMP #0x1F
                   BCC LOAD_Z_CHK0$
                   JMP .kbank LOAD_PROT_ERR
LOAD_Z_CHK0$:      BNE LOAD_Z_OK$
                   LDA .word0 (SD_PGZ_ADDR+1)
                   CMP #0x02
                   BCC LOAD_Z_PROT$
                   CMP #0xA0
                   BCC LOAD_Z_OK$
LOAD_Z_PROT$:      JMP .kbank LOAD_PROT_ERR
LOAD_Z_OK$:        JMP .kbank LOAD_SUCCESS$

LOAD_VAL_RANGE$:   JSR .kbank PGZ_VALIDATE_RANGE
                   BCC LOAD_ADDR_OK$
                   JMP .kbank LOAD_PROT_ERR
LOAD_ADDR_OK$:

                   ; --- 4. Setup 24-bit Destination Pointer ---
                   LDA .word0 SD_PGZ_ADDR
                   STA dp:SRC_PTR
                   LDA .word0 (SD_PGZ_ADDR+1)
                   STA dp:SRC_PTR+1
                   LDA .word0 (SD_PGZ_ADDR+2)
                   STA dp:SRC_PTR+2

                   ; --- 5. Stream Cluster Chain Into 24-bit SRAM ---
                   JSR .kbank SD_SELECT
                   BCC LOAD_SEC_LOOP$
                   JMP .kbank LOAD_IO_ERR

LOAD_SEC_LOOP$:    LDA .word0 FAT_IN_SEC_IN_CLUS
                   CMP .word0 FAT_SEC_PER_CLUS
                   BNE LOAD_READ_SEC$

                   STZ .word0 FAT_IN_SEC_IN_CLUS
                   REP #0x20
                   LDA .word0 FAT_IN_CUR_CLUS
                   STA .word0 FAT_CLUS_ARG
                   SEP #0x20
                   JSR .kbank FAT_GET_ENTRY
                   BCS LOAD_IO_ERR

                   REP #0x20
                   LDA .word0 FAT_CLUS_VAL
                   CMP ##2
                   BCC LOAD_IO_ERR_16$
                   CMP .word0 FAT_MAX_CLUSTER
                   BEQ LOAD_SET_CLUS_16$
                   BCS LOAD_IO_ERR_16$
LOAD_SET_CLUS_16$: STA .word0 FAT_IN_CUR_CLUS
                   SEP #0x20

LOAD_READ_SEC$:    JSR .kbank FAT_READ_IN_CUR_SEC
                   BCS LOAD_IO_ERR
                   INC .word0 FAT_IN_SEC_IN_CLUS

                   ; chunk = min(512, 24-bit SD_PGZ_LEN) -> SD_LEN, subtract from SD_PGZ_LEN
                   REP #0x20
                   LDA .word0 (SD_PGZ_LEN+2)
                   AND ##0x00FF
                   BNE LOAD_FULL512$
                   LDA .word0 SD_PGZ_LEN
                   CMP ##512
                   BCC LOAD_SET_CHUNK$
LOAD_FULL512$:     LDA ##512
LOAD_SET_CHUNK$:   STA .word0 SD_LEN
                   STA .word0 TMP_MUL
                   LDA .word0 SD_PGZ_LEN
                   SEC
                   SBC .word0 TMP_MUL
                   STA .word0 SD_PGZ_LEN
                   BCS LOAD_SUB_OK$
                   SEP #0x20
                   DEC .word0 (SD_PGZ_LEN+2)
                   REP #0x20
LOAD_SUB_OK$:      SEP #0x20

                   ; Bulk MVN copy SD_LEN bytes from SD_IN_BUF to [SRC_PTR]
                   JSR .kbank SD_COPY_FROM_INBUF

                   REP #0x20
                   LDA .word0 (SD_PGZ_LEN+2)
                   AND ##0x00FF
                   ORA .word0 SD_PGZ_LEN
                   SEP #0x20
                   BNE LOAD_SEC_LOOP$

                   JSR .kbank SD_DESELECT
                   CLC

LOAD_SUCCESS$:     LDY #M_DONE-M_SDFILE
                   JSR .kbank KEP
                   BRA LOAD_EXIT

LOAD_IO_ERR_16$:   SEP #0x20
LOAD_IO_ERR:       JSR .kbank SD_DESELECT
                   LDY #M_SDERR-M_SDFILE
                   JSR .kbank KEP
                   BRA LOAD_EXIT

LOAD_NOT_FOUND:    JSR .kbank SD_DESELECT
                   LDY #M_NOTFOUND-M_SDFILE
                   JSR .kbank KEP
                   BRA LOAD_EXIT

LOAD_PROT_ERR:     LDY #M_PROT_ERR-M_SDFILE
                   JSR .kbank KEP
                   BRA LOAD_EXIT

LOAD_ABORT:        JSR .kbank SD_DESELECT

LOAD_EXIT:         JSR .kbank CRLF
                   JSL LL_ENTRY
                   SYS_EXIT

; ----------------------------------------------------------------------------
; FAT_READ_OUT_CUR_SEC: Read 512 bytes from (FAT_OUT_CUR_CLUS, FAT_OUT_SEC_IN_CLUS)
;                       into active output buffer (SD_OUT_BUF or SD_OUT2_BUF).
; ----------------------------------------------------------------------------
FAT_READ_OUT_CUR_SEC:
                REP #0x20
                LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_CLUSTER_TO_LBA
                BCS FROCS_ERR$

                REP #0x20
                LDA .word0 FAT_OUT_SEC_IN_CLUS
                AND ##0x00FF
                CLC
                ADC .word0 SD_LBA
                STA .word0 SD_LBA
                LDA .word0 (SD_LBA+2)
                ADC ##0
                STA .word0 (SD_LBA+2)
                SEP #0x20

                LDA .word0 SD_CUR_OUT_SLOT
                BNE FROCS_BUF2$
                LDA #.byte0 SD_OUT_BUF
                STA dp:DST_PTR
                LDA #.byte1 SD_OUT_BUF
                STA dp:DST_PTR+1
                BRA FROCS_RD$
FROCS_BUF2$:    LDA #.byte0 SD_OUT2_BUF
                STA dp:DST_PTR
                LDA #.byte1 SD_OUT2_BUF
                STA dp:DST_PTR+1
FROCS_RD$:      JSR .kbank SD_READ_SECTOR_LBA
                RTS
FROCS_ERR$:     SEC
                RTS

; ----------------------------------------------------------------------------
; SD_API_APPEND_OUT: Open existing file for append, or create if missing.
; In:  SD_ACTIVE_FD = slot (0 or 1), SD_CMD_BUF = NUL-terminated path
; Out: C=0 OK (SD_OUT_LEN holds initial 32-bit size), C=1 error
; ----------------------------------------------------------------------------
SD_API_APPEND_OUT:
                SYS_ENTER
                PHX
                PHY
                JSR .kbank SD_SAVE_DP
                JSR .kbank SD_SYNC_OUT_SLOT
                JSR .kbank SD_ENSURE_MOUNTED
                BCS SAAO_ERR_TR$
                LDX #0
                JSR .kbank SD_RESOLVE_PATH
                BCS SAAO_ERR_TR$
                LDA .word0 SD_PATH_FLAGS
                BEQ SAAO_PATH_OK$
SAAO_ERR_TR$:   JMP .kbank SAAO_ERR$

SAAO_PATH_OK$:  LDX #0
SAAO_CPY_N$:    LDA .word0 FAT_NAME_BUF,X
                STA .word0 SD_OUT_NAME,X
                INX
                CPX #11
                BNE SAAO_CPY_N$

                REP #0x20
                LDA .word0 SD_PATH_CLUS
                STA .word0 SD_OUT_DIR_CLUS
                JSR .kbank FAT_FIND_IN_A
                BCC SAAO_EXISTS$

                ; File does not exist -> create new empty output stream
SAAO_NEW_FILE$: REP #0x20
                STZ .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCS SAAO_ERR_TR$
                REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_OUT_CUR_CLUS
                STZ .word0 SD_OUT_LEN
                STZ .word0 (SD_OUT_LEN+2)
                STZ .word0 SD_CKSUM
                STZ .word0 SD_OUT_IDX
                SEP #0x20
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                JMP .kbank SAAO_OK$

SAAO_EXISTS$:   ; Reject subdirectories ($10)
                LDA .word0 FAT_ENT_ATTR
                AND #0x10
                BNE SAAO_ERR_TR$

                ; Check for existing 0-byte file
                REP #0x20
                LDA .word0 FAT_ENT_SIZE
                ORA .word0 (FAT_ENT_SIZE+2)
                BNE SAAO_NONZERO$

                ; 0-byte file: reuse existing cluster if valid (>=2), else allocate one
                LDA .word0 FAT_ENT_CLUS
                CMP ##2
                BCC SAAO_NEW_FILE$
                CMP .word0 FAT_MAX_CLUSTER
                BEQ SAAO_Z_REUSE$
                BCS SAAO_NEW_FILE$
SAAO_Z_REUSE$:  STA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_OUT_CUR_CLUS
                STZ .word0 SD_OUT_LEN
                STZ .word0 (SD_OUT_LEN+2)
                STZ .word0 SD_CKSUM
                STZ .word0 SD_OUT_IDX
                SEP #0x20
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                JMP .kbank SAAO_OK$

SAAO_NONZERO$:  ; Validate starting cluster (2..FAT_MAX_CLUSTER)
                LDA .word0 FAT_ENT_CLUS
                CMP ##2
                BCS SAAO_C_MIN_OK$
                JMP .kbank SAAO_ERR16$
SAAO_C_MIN_OK$: CMP .word0 FAT_MAX_CLUSTER
                BEQ SAAO_START_OK$
                BCC SAAO_START_OK$
                JMP .kbank SAAO_ERR16$
SAAO_START_OK$: STA .word0 FAT_OUT_START_CLUS
                STA .word0 FAT_OUT_CUR_CLUS

                ; Preserve 32-bit existing size in SD_OUT_LEN[0..3]
                LDA .word0 FAT_ENT_SIZE
                STA .word0 SD_OUT_LEN
                LDA .word0 (FAT_ENT_SIZE+2)
                STA .word0 (SD_OUT_LEN+2)
                STZ .word0 SD_CKSUM

                ; tail_off = FAT_ENT_SIZE & 511 -> SD_CMD_BUF+14
                LDA .word0 FAT_ENT_SIZE
                AND ##0x01FF
                STA .word0 (SD_CMD_BUF+14)

                ; last_byte = FAT_ENT_SIZE - 1 -> SD_CMD_BUF+8..11
                SEC
                LDA .word0 FAT_ENT_SIZE
                SBC ##1
                STA .word0 (SD_CMD_BUF+8)
                LDA .word0 (FAT_ENT_SIZE+2)
                SBC ##0
                STA .word0 (SD_CMD_BUF+10)

                ; sec_rem = last_byte >> 9 -> SD_CMD_BUF+12 (16-bit, up to 32 MiB)
                SEP #0x20
                LDA .word0 (SD_CMD_BUF+11)
                LSR A
                REP #0x20
                LDA .word0 (SD_CMD_BUF+9)
                ROR A
                STA .word0 (SD_CMD_BUF+12)

                ; Zero-extend FAT_SEC_PER_CLUS into SD_CMD_BUF+16
                LDA .word0 FAT_SEC_PER_CLUS
                AND ##0x00FF
                STA .word0 (SD_CMD_BUF+16)

                ; Walk cluster chain while sec_rem >= FAT_SEC_PER_CLUS
SAAO_CLOOP$:    SEC
                LDA .word0 (SD_CMD_BUF+12)
                SBC .word0 (SD_CMD_BUF+16)
                BCC SAAO_AT_LAST$
                STA .word0 (SD_CMD_BUF+12)

                LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCC SAAO_FGET_OK$
                JMP .kbank SAAO_ERR$
SAAO_FGET_OK$:  REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##2
                BCS SAAO_C2_OK$
                JMP .kbank SAAO_ERR16$
SAAO_C2_OK$:    CMP .word0 FAT_MAX_CLUSTER
                BEQ SAAO_NEXT_C$
                BCC SAAO_NEXT_C$
                JMP .kbank SAAO_ERR16$
SAAO_NEXT_C$:   STA .word0 FAT_OUT_CUR_CLUS
                BRA SAAO_CLOOP$

SAAO_AT_LAST$:  ; SD_CMD_BUF+12 (lo) = sector index of last byte (0..SPC-1)
                LDA .word0 (SD_CMD_BUF+14)
                BEQ SAAO_ALIGNED$

                ; Partial last sector: preload into active output buffer & set SD_OUT_IDX
                STA .word0 SD_OUT_IDX
                SEP #0x20
                LDA .word0 (SD_CMD_BUF+12)
                STA .word0 FAT_OUT_SEC_IN_CLUS
                JSR .kbank FAT_READ_OUT_CUR_SEC
                BCS SAAO_ERR$
                BRA SAAO_OK$

SAAO_ALIGNED$:  ; Exact 512-byte boundary: start new bytes at next sector offset 0
                STZ .word0 SD_OUT_IDX
                SEP #0x20
                LDA .word0 (SD_CMD_BUF+12)
                INC A
                CMP .word0 FAT_SEC_PER_CLUS
                BCC SAAO_SAME_CL$

                ; Exact cluster boundary: reuse pre-allocated next cluster if present, else alloc
                STZ .word0 FAT_OUT_SEC_IN_CLUS
                REP #0x20
                LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_CLUS_ARG
                SEP #0x20
                JSR .kbank FAT_GET_ENTRY
                BCS SAAO_ERR$
                REP #0x20
                LDA .word0 FAT_CLUS_VAL
                CMP ##2
                BCC SAAO_ALLOC_N$
                CMP .word0 FAT_MAX_CLUSTER
                BEQ SAAO_REUSE_N$
                BCS SAAO_ALLOC_N$
SAAO_REUSE_N$:  STA .word0 FAT_OUT_CUR_CLUS
                SEP #0x20
                BRA SAAO_OK$

SAAO_ALLOC_N$:  LDA .word0 FAT_OUT_CUR_CLUS
                STA .word0 FAT_PREV_CLUS
                SEP #0x20
                JSR .kbank FAT_ALLOC_CLUSTER
                BCS SAAO_ERR$
                JSR .kbank FAT_FLUSH_WIN
                BCS SAAO_ERR$
                REP #0x20
                LDA .word0 FAT_CLUS_ARG
                STA .word0 FAT_OUT_CUR_CLUS
                SEP #0x20
                BRA SAAO_OK$

SAAO_SAME_CL$:  STA .word0 FAT_OUT_SEC_IN_CLUS

SAAO_OK$:       JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                CLC
                SYS_EXIT

SAAO_ERR16$:    SEP #0x20
SAAO_ERR$:      JSR .kbank SD_DESELECT
                JSR .kbank SD_RESTORE_DP
                PLY
                PLX
                SEC
                SYS_EXIT

                .section sd_dos_rom, text

; ============================================================================
; FUZIX_AUTO_BOOT_ENTRY (Bank $20)
; ----------------------------------------------------------------------------
; Checks Flash Bank $27 ($27:0000 = "FZ81"), SD card presence, DUART A escape
; key, and LBA 0 MBR for a FUZIX partition (type $7F/$7E). If selected, writes
; "FZBT" + "hdaN\0" to $00:04F0, clears MON_WP (CONFIG_REG_1 = $01), unpacks
; all Bank $27 segments into Bank 0 SRAM via MVN, and boots FUZIX.
; Otherwise returns cleanly via RTL to Monitor / SD-DOS.
; ============================================================================
                .public FUZIX_AUTO_BOOT_ENTRY
FUZIX_AUTO_BOOT_ENTRY:
                PHB
                PHP
                SEP #0x30

                ; 1. Verify Flash Bank $27 header magic "FZ81"
                JSR .kbank FAB_CHK_FZ81
                BCS FAB_RET_EARLY$

                ; 2. Require SD card present (seeded in RSET)
                LDA long:SD_CARD_PRESENT
                BEQ FAB_RET_EARLY$

                ; 3. Escape hatch: if a key is waiting in DUART A RX FIFO, stay in Monitor
                LDA long:0x00A905       ; DUART Channel A LSR
                AND #0x01
                BEQ FAB_INIT_SD$
FAB_RET_EARLY$: PLP
                PLB
                RTL
FAB_INIT_SD$:

                ; 4. Switch DBR -> $1F for SD-DOS driver variables and read LBA 0 MBR
                LDA #0x1F
                PHA
                PLB
                JSR .kbank FAB_READ_MBR
                BCS FAB_RET_MON$

                ; 5. Skip if LBA 0 is a FAT VBR/BPB superfloppy
                LDA .word0 FAT_DIR_SEC_BUF
                CMP #0xEB
                BEQ FAB_CHK_BPB$
                CMP #0xE9
                BNE FAB_SCAN_MBR$
FAB_CHK_BPB$:   REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+11)
                CMP ##512
                SEP #0x20
                BEQ FAB_RET_MON$

                ; 6. Scan 4 MBR entries: $04FA=has_fat, $04FB=fz_any, $04FC=fz_act
FAB_SCAN_MBR$:  JSR .kbank FAB_SCAN_PART_TBL
                LDA long:0x0004FC       ; Active ($80) FUZIX partition?
                CMP #0xFF
                BNE FAB_DO_BOOT$
                LDA long:0x0004FA       ; Dual-partition card with FAT active -> Monitor
                BNE FAB_RET_MON$
                LDA long:0x0004FB       ; FUZIX-only card -> boot first FUZIX partition
                CMP #0xFF
                BEQ FAB_RET_MON$
FAB_DO_BOOT$:   TAX
                JSR .kbank FUZIX_BOOT_PART

FAB_RET_MON$:   PLP
                PLB
                RTL

; ----------------------------------------------------------------------------
; FAB_CHK_FZ81: Verify "FZ81" magic at $27:0000 (returns C=0 OK, C=1 bad)
; ----------------------------------------------------------------------------
FAB_CHK_FZ81:   REP #0x20
                LDA long:0x270000
                CMP ##0x5A46            ; "FZ"
                BNE FCFZ_BAD$
                LDA long:0x270002
                CMP ##0x3138            ; "81"
                BNE FCFZ_BAD$
                SEP #0x20
                CLC
                RTS
FCFZ_BAD$:      SEP #0x20
                SEC
                RTS

; ----------------------------------------------------------------------------
; FAB_READ_MBR: Init SD, read LBA 0 into FAT_DIR_SEC_BUF, check $AA55 (DBR=$1F)
; ----------------------------------------------------------------------------
FAB_READ_MBR:   JSR .kbank SD_INIT_CARD
                BCS FRM_FAIL$
                JSR .kbank SD_SELECT
                BCS FRM_FAIL$
                REP #0x20
                STZ .word0 SD_LBA
                STZ .word0 (SD_LBA+2)
                SEP #0x20
                LDA #.byte0 FAT_DIR_SEC_BUF
                STA dp:DST_PTR
                LDA #.byte1 FAT_DIR_SEC_BUF
                STA dp:DST_PTR+1
                JSR .kbank SD_READ_SECTOR_LBA
                PHP
                JSR .kbank SD_DESELECT
                PLP
                BCS FRM_FAIL$
                REP #0x20
                LDA .word0 (FAT_DIR_SEC_BUF+510)
                CMP ##0xAA55
                BNE FRM_FAIL16$
                SEP #0x20
                CLC
                RTS
FRM_FAIL16$:    SEP #0x20
FRM_FAIL$:      SEC
                RTS

; ----------------------------------------------------------------------------
; FAB_SCAN_PART_TBL: Classify MBR entries in FAT_DIR_SEC_BUF (DBR=$1F, SEP #$30)
; OUTPUT: $00:04FA = has_fat (0/1), $00:04FB = first FUZIX (0..3/$FF),
;         $00:04FC = active $80 FUZIX (0..3/$FF)
; ----------------------------------------------------------------------------
FAB_SCAN_PART_TBL:
                LDA #0x00
                STA long:0x0004FA
                LDA #0xFF
                STA long:0x0004FB
                STA long:0x0004FC
                LDX #0
                LDY #0
FSPT_LOOP$:     LDA .word0 (FAT_DIR_SEC_BUF+446+4),Y
                CMP #0x7F
                BEQ FSPT_FZ$
                CMP #0x7E
                BEQ FSPT_FZ$
                CMP #0x01
                BEQ FSPT_FAT$
                CMP #0x04
                BEQ FSPT_FAT$
                CMP #0x06
                BEQ FSPT_FAT$
                CMP #0x0B
                BEQ FSPT_FAT$
                CMP #0x0C
                BEQ FSPT_FAT$
                CMP #0x0E
                BNE FSPT_NEXT$
FSPT_FAT$:      LDA #0x01
                STA long:0x0004FA
                BRA FSPT_NEXT$
FSPT_FZ$:       LDA long:0x0004FB
                CMP #0xFF
                BNE FSPT_CHK_ACT$
                TXA
                STA long:0x0004FB
FSPT_CHK_ACT$:  LDA .word0 (FAT_DIR_SEC_BUF+446),Y
                CMP #0x80
                BNE FSPT_NEXT$
                TXA
                STA long:0x0004FC
FSPT_NEXT$:     TYA
                CLC
                ADC #16
                TAY
                INX
                CPX #4
                BNE FSPT_LOOP$
                RTS

; ----------------------------------------------------------------------------
; FAT_CMD_FUZIX: SD> FUZIX [1-4] - Boot Flash Bank $27 FUZIX kernel on demand
; ----------------------------------------------------------------------------
FAT_CMD_FUZIX:  SEP #0x30
                LDX .word0 SD_SAVY
                LDA .word0 SD_CMD_BUF,X
                BEQ FCF_SCAN$
                SEC
                SBC #0x31               ; '1'..'4' -> 0..3
                CMP #4
                BCS FCF_ERR$
                TAX
                BRA FCF_BOOT$
FCF_SCAN$:      JSR .kbank FAB_READ_MBR
                BCS FCF_ERR$
                JSR .kbank FAB_SCAN_PART_TBL
                LDA long:0x0004FC
                CMP #0xFF
                BNE FCF_GOT_P$
                LDA long:0x0004FB
                CMP #0xFF
                BEQ FCF_ERR$
FCF_GOT_P$:     TAX
FCF_BOOT$:      JSR .kbank FUZIX_BOOT_PART
FCF_ERR$:       LDY #M_SDERR-M_SDFILE
                JSR .kbank KEP
                JSR .kbank CRLF
                RTS

; ----------------------------------------------------------------------------
; FUZIX_BOOT_PART: Verify Bank $27 "FZ81" + CRC16-CCITT, unpack via MVN, boot
; INPUT: X = partition index 0..3 (hda1..hda4), SEP #$30
; OUTPUT: Does not return on success; Carry Set + RTS on invalid/corrupt ROM
; ----------------------------------------------------------------------------
FUZIX_BOOT_PART:
                PHP
                SEI
                CLD
                TXA
                STA long:0x0004F9       ; save partition index 0..3
                JSR .kbank FAB_CHK_FZ81
                BCS FBP_FAIL$
                LDA long:0x270005       ; seg_count
                BEQ FBP_FAIL$

                ; Verify CRC16-CCITT (poly $1021, init $FFFF) over Bank $27 payload
                REP #0x30
                LDA long:0x27000C       ; total_bytes
                BEQ FBP_FAIL16$
                TAY
                LDA long:0x270010       ; first segment flash_off
                TAX
                LDA ##0xFFFF
FBP_CRC_BYTE$:  STA long:0x0004FA       ; $04FA=lo, $04FB=hi
                SEP #0x20
                LDA long:0x270000,X
                EOR long:0x0004FB
                STA long:0x0004FB
                REP #0x20
                LDA long:0x0004FA
                PHX
                LDX ##8
FBP_CRC_BIT$:   ASL A
                BCC FBP_CRC_NX$
                EOR ##0x1021
FBP_CRC_NX$:    DEX
                BNE FBP_CRC_BIT$
                PLX
                INX
                DEY
                BNE FBP_CRC_BYTE$
                CMP long:0x270008       ; header crc16
                BEQ FBP_CRC_OK$
FBP_FAIL16$:    SEP #0x30
FBP_FAIL$:      PLP
                SEC
                RTS

FBP_CRC_OK$:    ; Write boot mailbox at $00:04F0: "FZBT" + "hda<1..4>\0"
                LDA ##0x5A46            ; "FZ"
                STA long:0x0004F0
                LDA ##0x5442            ; "BT"
                STA long:0x0004F2
                LDA ##0x6468            ; "hd"
                STA long:0x0004F4
                SEP #0x30
                LDA #0x61               ; 'a'
                STA long:0x0004F6
                LDA long:0x0004F9
                CLC
                ADC #0x31               ; '1' + partition index
                STA long:0x0004F7
                LDA #0x00
                STA long:0x0004F8

                ; Disable VIA interrupts and unlock Bank 0 $E000-$FFFF SRAM (RAM_EN=1, MON_WP=0)
                LDA #0x7F
                STA long:0x00A80E       ; VIA IER
                STA long:0x00A80D       ; VIA IFR
                LDA #0x01
                STA long:0x00A000       ; CONFIG_REG_1 = RAM_EN_E000

                ; Unpack all segments from Flash Bank $27 -> Bank 0 SRAM
                LDA long:0x270005       ; seg_count
                STA long:0x0004FA       ; remaining segments
                REP #0x30
                LDA ##0x0010
                STA long:0x0004FC       ; current table offset in Bank $27

FAB_SEG_LOOP$:  LDA long:0x0004FC
                TAX                     ; X = table offset in Bank $27
                LDA long:0x270006,X     ; A = mvn_count (length - 1)
                PHA
                LDA long:0x270002,X     ; ram_dst
                TAY
                LDA long:0x270000,X     ; flash_off
                TAX
                PLA                     ; A = mvn_count
                .byte 0x54, 0x00, 0x27  ; MVN dst=$00, src=$27 (clobbers DBR -> $00)

                LDA long:0x0004FC
                CLC
                ADC ##0x0008
                STA long:0x0004FC
                SEP #0x20
                LDA long:0x0004FA
                DEC A
                STA long:0x0004FA
                REP #0x20
                BNE FAB_SEG_LOOP$

                ; Jump to FUZIX entry_addr ($27:0006) in Bank $00 via RTL
                SEP #0x20
                LDA #0x00
                PHA                     ; PBR = $00
                REP #0x20
                LDA long:0x270006       ; entry_addr
                DEC A
                PHA                     ; PC - 1
                SEP #0x30
                LDA #0x00
                PHA
                PLB                     ; DBR = $00
                RTL
