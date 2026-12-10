; ============================================================================
; PRIVATE SYSTEM SRAM VARIABLES ($1F:0000 - $1F:FFFF)
; ============================================================================
                .section sd_dos_bss, bss
                .public SD_OUT_NAME, SD_IN_NAME, SD_CMD_BUF

; --- Active SD-DOS Workspace ---
NAME            .space 11                   ; 11 bytes (Raw input filename buffer)
SD_LEN          .space 2                    ; 2 bytes (Transfer byte count)
SD_CKSUM        .space 2                    ; 2 bytes (16-bit additive checksum)
SD_FILE_LEN     .space 2                    ; 2 bytes (File length)

; --- SD-DOS Temporaries (Bank $1F BSS) ---
SD_SAVX:        .space 1                    ; Saved X temporary
SD_SAVY:        .space 1                    ; Saved Y temporary
TMP_X:          .space 1                    ; Shared 1-byte temp
TMP_MUL:        .space 2                    ; 2-byte multiply workspace
FILES_FOUND:    .space 1                    ; 1-byte counter used by VIEW_DIR
FVD_PASS:       .space 1                    ; 0=dirs pass, 1=files pass in FAT_VIEW_DIR
SD_DP_SAVE:     .space 7                    ; Saves DST_PTR (2), SRC_PTR (3), ZP_ENT_PTR (2)

; --- Dedicated Output Stream State (SD_OPEN_OUT / SD_PUTC / SD_CLOSE_OUT) ---
SD_OUT_NAME:    .space 11                   ; 11-byte normalized 8.3 output filename
SD_OUT_LEN:     .space 4                    ; 4-byte (32-bit) total bytes written
SD_OUT_BUF:     .space 512                  ; 512-byte write sector buffer
SD_OUT_IDX:     .space 2                    ; 2-byte write offset (0..512)

; --- Dedicated Input Stream State (SD_OPEN_IN / SD_REOPEN_IN / SD_GETC) ---
SD_IN_NAME:     .space 11                   ; 11-byte input filename (preserved across Pass 1/2)
SD_IN_LEN:      .space 2                    ; 2-byte remaining bytes (16-bit compatibility mirror)
SD_IN_BUF:      .space 512                  ; 512-byte read sector buffer
SD_IN_IDX:      .space 2                    ; 2-byte read offset (0..512)

; --- Legacy Raw-Directory Workspace (Retained for low-level unit tests) ---
SD_DATA_SECT    .space 2                    ; 2 bytes
SD_ENT_IDX      .space 1                    ; 1 byte
SD_MOD_SECT     .space 1                    ; 1 byte
DIR_BUF         .space 1536                 ; 3-sector raw directory cache
SD_FILE_SECT    .space 2                    ; 2 bytes
SD_FILE_CKSUM   .space 2                    ; 2 bytes
SD_SAVE_PTR     .space 2                    ; 2 bytes
SD_SAVE_LEN     .space 2                    ; 2 bytes

; --- FAT16 Filesystem Geometry & Cache State (Bank $1F BSS) ---
SD_LBA:         .space 4                    ; 4-byte 32-bit LBA for CMD17/CMD24
SD_CCS_FLAG:    .space 1                    ; $40=SDHC/SDXC (block), $00=SDSC (byte)
SD_CD_MASK      .equ 0x40                   ; VIA DRA ($A80F) Bit 6 = Schmitt-inverted SD Card Detect (1=present, 0=absent)
        .public SD_CARD_PRESENT, SD_MEDIA_CHANGED, FAT_MOUNTED
        .public FAT_FREE_VALID, FAT_WIN_DIRTY, FAT_CUR_DIR_CLUS, FAT_WIN_SEC
SD_CARD_PRESENT:.space 1                    ; 1-byte debounced card state (0 = absent, 1 = present)
SD_MEDIA_CHANGED:.space 1                   ; 1-byte sticky media-change flag (1 = re-init/mount required)
FAT_MOUNTED:    .space 1                    ; 1-byte flag (0 = unmounted, 1 = mounted)
FAT_PART_LBA:   .space 4                    ; 4-byte LBA of FAT16 VBR/BPB (0 or 2048)
FAT_FAT1_LBA:   .space 4                    ; 4-byte LBA of FAT #1
FAT_FAT2_LBA:   .space 4                    ; 4-byte LBA of FAT #2
FAT_ROOT_LBA:   .space 4                    ; 4-byte LBA of Root Directory
FAT_DATA_LBA:   .space 4                    ; 4-byte LBA of Data Region (Cluster 2)
FAT_SEC_PER_CLUS:.space 1                   ; 1-byte sectors per cluster (e.g. 8)
FAT_NUM_FATS:   .space 1                    ; 1-byte number of FAT copies (2)
FAT_ROOT_ENTS:  .space 2                    ; 2-byte root directory entry count (512)
FAT_ROOT_SECTS: .space 2                    ; 2-byte root directory sector count (32)
FAT_SECT_PER_FAT:.space 2                   ; 2-byte sectors per FAT (32)
FAT_MAX_CLUSTER:.space 2                    ; 2-byte max valid cluster number (TotalClusters + 1)
FAT_FREE_CLUS_CNT:.space 2                  ; 2-byte cached free data cluster count
FAT_NEXT_FREE:  .space 2                    ; 2-byte next-free cluster search hint (2..FAT_MAX_CLUSTER)
FAT_ALLOC_START:.space 2                    ; 2-byte wrap-around stop marker for FAT_ALLOC_CLUSTER
FAT_FREE_VALID: .space 1                    ; 1-byte cache valid flag (0=scan needed, 1=valid)
FAT_CUR_DIR_CLUS:.space 2                   ; 2-byte current directory start cluster (0 = root)
FAT_WIN_SEC:    .space 4                    ; 4-byte cached FAT sector LBA ($FFFFFFFF = invalid)
FAT_WIN_DIRTY:  .space 1                    ; 1-byte dirty flag for FAT_WIN_BUF
FAT_WIN_BUF:    .space 512                  ; 512-byte single-sector FAT cache window
FAT_DIR_SEC_BUF:.space 512                  ; 512-byte single-sector directory buffer
FAT_CLUS_ARG:   .space 2                    ; 2-byte cluster argument (2..FAT_MAX_CLUSTER)
FAT_CLUS_VAL:   .space 2                    ; 2-byte FAT entry value (next cluster / EOC)
FAT_PREV_CLUS:  .space 2                    ; 2-byte previous tail cluster for chain linking (0 = none)
FAT_DIR_LBA:    .space 4                    ; 4-byte LBA of active directory sector
FAT_DIR_OFF:    .space 2                    ; 2-byte byte offset (0..480) within FAT_DIR_SEC_BUF
FAT_DIR_CLUS:   .space 2                    ; 2-byte cluster of active directory sector (0 = root)
FAT_DIR_SEC_IDX:.space 1                    ; 1-byte sector index in root or current dir cluster
FAT_ENT_ATTR:   .space 1                    ; 1-byte FAT16 directory entry attribute ($10=dir, $20=file)
FAT_ENT_CLUS:   .space 2                    ; 2-byte FAT16 entry starting cluster (DIR_FstClusLO)
FAT_ENT_SIZE:   .space 4                    ; 4-byte FAT16 entry file size (DIR_FileSize)
FAT_NAME_BUF:   .space 11                   ; 11-byte uppercase space-padded FAT 8.3 filename
FAT_OUT_START_CLUS: .space 2                ; 2-byte first cluster of open output file
FAT_OUT_CUR_CLUS:   .space 2                ; 2-byte active cluster of open output file
FAT_OUT_SEC_IN_CLUS:.space 1                ; 1-byte sector offset (0..SPC-1) in output cluster
FAT_IN_START_CLUS:  .space 2                ; 2-byte first cluster of open input file
FAT_IN_CUR_CLUS:    .space 2                ; 2-byte active cluster of open input file
FAT_IN_SEC_IN_CLUS: .space 1                ; 1-byte sector offset (0..SPC-1) in input cluster
FAT_IN_REM:         .space 4                ; 4-byte remaining unread bytes in open input file

; --- SD-DOS Command Shell Workspace (Bank $1F BSS) ---
SD_CMD_BUF:     .space 80                   ; 80-byte command line input buffer
SD_CMD_LEN:     .space 1                    ; 1-byte command line length
FAT_SAV_DIR_LBA:.space 4                    ; 4-byte saved parent directory sector LBA
FAT_SAV_DIR_OFF:.space 2                    ; 2-byte saved parent directory entry offset
FAT_SAV_CLUS:   .space 2                    ; 2-byte saved cluster temporary

; --- Path Resolver & Tab-Completion State (Bank $1F BSS) ---
SD_PATH_CLUS:   .space 2                    ; Resolved parent directory cluster (0 = root)
SD_PATH_SAV_C:  .space 2                    ; Saved FAT_CUR_DIR_CLUS during path/cmd ops
SD_PATH_FLAGS:  .space 1                    ; Bit 0=root "/", Bit 1=trailing '/', Bit 2="."/"..", Bit 3=wildcard
SD_SRC_CLUS:    .space 2                    ; Saved source parent cluster for CP/MV/CMP
SD_DST_CLUS:    .space 2                    ; Saved destination parent cluster for CP/MV/CMP
SD_MV_ATTR:     .space 1                    ; Saved source attr for cross-dir MV
SD_MV_CLUS:     .space 2                    ; Saved source start cluster for cross-dir MV
SD_MV_SIZE:     .space 4                    ; Saved source file size for cross-dir MV
SD_TAB_TOK_OFF: .space 1                    ; Start index of current argument token
SD_TAB_LEAF_OFF:.space 1                    ; Start index of leaf prefix after last '/'
SD_TAB_PLEN:    .space 1                    ; Typed leaf prefix length
SD_TAB_CNT:     .space 1                    ; Number of matching directory entries
SD_TAB_LCP:     .space 1                    ; Longest common prefix length across matches
SD_TAB_ATTR:    .space 1                    ; Attribute of matched entry ($10 = dir)
SD_TAB_SAV_CH:  .space 1                    ; Saved char during temporary NUL termination
SD_TAB_CAND:    .space 13                   ; Formatted candidate ("NAME.EXT\0" or "DIR/\0")
SD_TAB_BEST:    .space 13                   ; Best / longest-common-prefix candidate
SD_OUT_DIR_CLUS:.space 2                    ; Target parent dir cluster for DUMP / SD_OPEN_OUT
SD_IN_DIR_CLUS: .space 2                    ; Target parent dir cluster for SD_OPEN_IN / REOPEN

; --- PGZ Executable Loader (RUN Command) State (Bank $1F BSS) ---
SD_PGZ_FMT:     .space 1                    ; 'Z' ($5A = 24-bit) or 'z' ($7A = 32-bit)
SD_PGZ_ADDR:    .space 4                    ; Segment / entry 32-bit little-endian address
SD_PGZ_LEN:     .space 4                    ; Segment 32-bit little-endian byte length
SD_RUN_SP:      .space 2                    ; Saved SD-DOS hardware SP before JSL to PGZ
SD_RUN_DP:      .space 2                    ; Saved SD-DOS Direct Page before JSL to PGZ
SD_RUN_ARGOFF:  .space 1                    ; Start offset of argv[0] in SD_CMD_BUF
SD_RUN_EXIT:    .space 1                    ; 8-bit exit code returned by PGZ in A
SD_DIR_OPEN:    .space 1                    ; 1=SD_API_OPENDIR active, 0=closed
SD_DIR_CLUS:    .space 2                    ; Active cluster for SD_API_READDIR
SD_DIR_SEC:     .space 1                    ; Active sector index for SD_API_READDIR
SD_DIR_ENT:     .space 2                    ; Active byte offset (0..512) in FAT_DIR_SEC_BUF
SD_WILD_FILTER: .space 1                    ; 1=filter FAT_VIEW_DIR entries with FAT_MATCH_83
SD_WILD_CNT:    .space 1                    ; Matched file count for wildcard RM

; --- Dual-Handle C Runtime Slot 1 State (Bank $1F BSS) ---
                .public SD_ACTIVE_FD
SD_ACTIVE_FD:   .space 1                    ; Requested slot (0 = primary, 1 = secondary)
SD_CUR_IN_SLOT: .space 1                    ; Currently loaded input slot (0 or 1)
SD_CUR_OUT_SLOT:.space 1                    ; Currently loaded output slot (0 or 1)
SD_IN2_BUF:     .space 512                  ; 512-byte read sector buffer for input slot 1
SD_IN2_META:    .space 20                   ; 19-byte saved state for input slot 1
SD_OUT2_BUF:    .space 512                  ; 512-byte write sector buffer for output slot 1
SD_OUT2_META:   .space 24                   ; 24-byte saved state for output slot 1

; --- Bi-Directional UART File Transfer State (Bank $1F BSS) ---
UART_XFER_BUF:  .space 512                  ; 512-byte payload staging buffer
UART_FILE_SIZE: .space 4                    ; 32-bit total file size (LE)
UART_REM:       .space 4                    ; 32-bit remaining byte count
UART_CHUNK_LEN: .space 2                    ; 16-bit current block length (1..512)
UART_WIRE_CRC:  .space 2                    ; 16-bit CRC-16 received from wire
UART_CALC_CRC:  .space 2                    ; 16-bit computed CRC-16/CCITT-FALSE
UART_PATH_LEN:  .space 1                    ; 1-byte incoming path length (1..79)
UART_TO_LO:     .space 2                    ; 16-bit inner timeout counter
UART_TO_HI:     .space 1                    ; 8-bit outer timeout counter
