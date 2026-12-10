#include "macros.h"

VEC_SD_OPEN_IN:    .equlab 0x00FFA0
VEC_SD_OPEN_OUT:   .equlab 0x00FFA4
VEC_SD_READ_BYTE:  .equlab 0x00FFA8
VEC_SD_WRITE_BYTE: .equlab 0x00FFAC
VEC_SD_CLOSE_IN:   .equlab 0x00FFB0
VEC_SD_CLOSE_OUT:  .equlab 0x00FFB4
VEC_SD_UNLINK:     .equlab 0x00FFB8
VEC_SD_RENAME:     .equlab 0x00FFBC
VEC_SD_FREE:       .equlab 0x00FFC0
VEC_SD_MKDIR:      .equlab 0x00FFC4
VEC_SD_RMDIR:      .equlab 0x00FFC8
VEC_SD_CHDIR:      .equlab 0x00FFCC
VEC_SD_GETCWD:     .equlab 0x00FFD0
VEC_SD_OPENDIR:    .equlab 0x00FFD4
VEC_SD_READDIR:    .equlab 0x00FFD8
VEC_SD_SEEK:       .equlab 0x00FFDC
VEC_FLASH_BURN:    .equlab 0x00FFE0
VEC_SD_OPEN_APPEND:.equlab 0x00FF7C

#include "rom_syms.inc"

              .section libcode
              .extern _Dp
              .public sd_open_in, sd_open_out, sd_open_append, _sd_get_out_pos_raw, sd_set_active_fd
              .public sd_read_byte, sd_write_byte, sd_read_block, sd_write_block
              .public sd_close_in, sd_close_out
              .public sd_unlink, sd_rename, sd_total_clusters
              .public sd_mkdir, sd_rmdir, sd_chdir, sd_getcwd
              .public sd_copy_cmdline
              .public sd_opendir, _sd_readdir_raw, sd_closedir, _sd_seek_raw, _flash_burn_raw

; Helper: copy NUL-terminated path from 24-bit pointer in _Dp[0..3] to SD_CMD_BUF[0..79]
; Returns X = offset of NUL terminator in SD_CMD_BUF
stage_path_primary:
              ldy     ##0
10$:          lda     [dp:.tiny(_Dp+0)],y
              and     ##0x00ff
              tyx
              sep     #0x20
              sta     long:SD_CMD_BUF,x
              rep     #0x20
              cmp     ##0
              beq     20$
              iny
              cpy     ##79
              bcc     10$
              tyx
              sep     #0x20
              lda     #0
              sta     long:SD_CMD_BUF,x
              rep     #0x20
20$:          return

; Helper: copy NUL-terminated path from 24-bit pointer in _Dp[4..7] to SD_CMD_BUF[X+1..79]
stage_path_secondary:
              inx
              ldy     ##0
10$:          cpx     ##79
              bcs     20$
              lda     [dp:.tiny(_Dp+4)],y
              and     ##0x00ff
              sep     #0x20
              sta     long:SD_CMD_BUF,x
              rep     #0x20
              cmp     ##0
              beq     30$
              inx
              iny
              bra     10$
20$:          sep     #0x20
              lda     #0
              sta     long:SD_CMD_BUF,x
              rep     #0x20
30$:          return

; int sd_open_in(const char *path)
sd_open_in:
              call    stage_path_primary
              jsl     long:VEC_SD_OPEN_IN
              return

; int sd_open_out(const char *path)
sd_open_out:
              call    stage_path_primary
              jsl     long:VEC_SD_OPEN_OUT
              return

; int sd_open_append(const char *path)
sd_open_append:
              call    stage_path_primary
              jsl     long:VEC_SD_OPEN_APPEND
              return

; void _sd_get_out_pos_raw(unsigned char *buf4) -> copies 32-bit SD_OUT_LEN
_sd_get_out_pos_raw:
              ldy     ##0
10$:          tyx
              sep     #0x20
              lda     long:SD_OUT_LEN,x
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
              iny
              cpy     ##4
              bcc     10$
              return

; int sd_read_byte(void) -> returns 0..255 on byte, or -1 on EOF/error
sd_read_byte:
              jsl     long:VEC_SD_READ_BYTE
              return

; int sd_write_byte(uint8_t byte) -> first 8/16-bit integer arg passed in A
sd_write_byte:
              and     ##0x00ff
              jsl     long:VEC_SD_WRITE_BYTE
              return

; int sd_close_in(void)
sd_close_in:
              jsl     long:VEC_SD_CLOSE_IN
              return

; int sd_close_out(void)
sd_close_out:
              jsl     long:VEC_SD_CLOSE_OUT
              return

; int sd_unlink(const char *path)
sd_unlink:
              call    stage_path_primary
              jsl     long:VEC_SD_UNLINK
              return

; int sd_rename(const char *oldpath, const char *newpath)
sd_rename:
              call    stage_path_primary
              call    stage_path_secondary
              jsl     long:VEC_SD_RENAME
              return

; int sd_total_clusters(void)
sd_total_clusters:
              jsl     long:VEC_SD_FREE
              return

; int sd_mkdir(const char *path)
sd_mkdir:
              call    stage_path_primary
              jsl     long:VEC_SD_MKDIR
              return

; int sd_rmdir(const char *path)
sd_rmdir:
              call    stage_path_primary
              jsl     long:VEC_SD_RMDIR
              return

; int sd_chdir(const char *path)
sd_chdir:
              call    stage_path_primary
              jsl     long:VEC_SD_CHDIR
              return

; int sd_getcwd(char *buf, unsigned int size)
; buf pointer is in _Dp[0..3], max size in _Dp[4..5]
sd_getcwd:
              cmp     ##0
              beq     90$
              pha
              lda     dp:.tiny(_Dp+2)
              pha
              lda     dp:.tiny(_Dp+0)
              pha
              jsl     long:VEC_SD_GETCWD
              pla
              sta     dp:.tiny(_Dp+0)
              pla
              sta     dp:.tiny(_Dp+2)
              pla
              sta     dp:.tiny(_Dp+4)
              bcs     90$
              ldx     ##0
              ldy     ##0
10$:          cpy     dp:.tiny(_Dp+4)
              bcs     70$
              sep     #0x20
              lda     long:SD_CMD_BUF,x
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
              and     ##0x00ff
              beq     80$
              inx
              iny
              bra     10$
70$:          dey
              sep     #0x20
              lda     #0
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
              bra     90$
80$:          lda     ##0
              clc
              return
90$:          lda     ##-1
              return

; void sd_copy_cmdline(char *buf, unsigned int size)
; buf pointer is in _Dp[0..3], max size in A
sd_copy_cmdline:
              cmp     ##0
              beq     90$
              sta     dp:.tiny(_Dp+4)
              ldx     ##0
              ldy     ##0
10$:          cpy     dp:.tiny(_Dp+4)
              bcs     70$
              sep     #0x20
              lda     long:SD_CMD_BUF,x
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
              and     ##0x00ff
              beq     90$
              inx
              iny
              bra     10$
70$:          dey
              sep     #0x20
              lda     #0
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
90$:          return

; int sd_opendir(const char *path)
sd_opendir:
              call    stage_path_primary
              jsl     long:VEC_SD_OPENDIR
              return

; int _sd_readdir_raw(uint8_t *buf18) -> returns 0 if entry copied, -1 on EOF
_sd_readdir_raw:
              lda     dp:.tiny(_Dp+2)
              pha
              lda     dp:.tiny(_Dp+0)
              pha
              jsl     long:VEC_SD_READDIR
              pla
              sta     dp:.tiny(_Dp+0)
              pla
              sta     dp:.tiny(_Dp+2)
              bcs     20$
              ldy     ##0
10$:          tyx
              sep     #0x20
              lda     long:SD_CMD_BUF,x
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
              iny
              cpy     ##18
              bcc     10$
              lda     ##0
              clc
              return
20$:          lda     ##-1
              return

; int sd_closedir(void)
sd_closedir:
              lda     ##0
              return

; int _sd_seek_raw(unsigned char *buf5)
; In:  buf5[0..3] = 32-bit offset, buf5[4] = whence (0/1/2)
; Out: returns 0 on success (buf5[0..3] = new pos), -1 on error
_sd_seek_raw:
              ldy     ##0
10$:          lda     [dp:.tiny(_Dp+0)],y
              and     ##0x00ff
              tyx
              sep     #0x20
              sta     long:SD_CMD_BUF,x
              rep     #0x20
              iny
              cpy     ##5
              bcc     10$
              lda     dp:.tiny(_Dp+2)
              pha
              lda     dp:.tiny(_Dp+0)
              pha
              jsl     long:VEC_SD_SEEK
              tax
              pla
              sta     dp:.tiny(_Dp+0)
              pla
              sta     dp:.tiny(_Dp+2)
              txa
              cmp     ##0
              bne     30$
              ldy     ##0
20$:          tyx
              sep     #0x20
              lda     long:SD_CMD_BUF,x
              sta     [dp:.tiny(_Dp+0)],y
              rep     #0x20
              iny
              cpy     ##4
              bcc     20$
              lda     ##0
30$:          return

; int _flash_burn_raw(const unsigned char *buf12)
; In:  buf12[0..3]=src, buf12[4..7]=dst, buf12[8..11]=len
; Out: 0 on success, -1 on error
_flash_burn_raw:
              ldy     ##0
10$:          lda     [dp:.tiny(_Dp+0)],y
              and     ##0x00ff
              tyx
              sep     #0x20
              sta     long:SD_CMD_BUF,x
              rep     #0x20
              iny
              cpy     ##12
              bcc     10$
              jsl     long:VEC_FLASH_BURN
              return

; void sd_set_active_fd(uint8_t slot) -> slot passed in A (0 or 1)
sd_set_active_fd:
              sep     #0x20
              sta     long:SD_ACTIVE_FD
              rep     #0x20
              return

; size_t sd_read_block(void *dst, size_t count)
; dst = 24-bit pointer in _Dp[0..3], count = 16-bit in A
; Returns bytes read in A (16-bit)
sd_read_block:
              cmp     ##0
              bne     srb_start$
              return
srb_start$:   sta     dp:.tiny(_Dp+4)         ; remaining = count
              stz     dp:.tiny(_Dp+6)         ; total_read = 0

srb_loop$:    lda     dp:.tiny(_Dp+4)
              bne     srb_have_rem$
              brl     srb_done$

srb_have_rem$:
              ; If slot needs sync or sector buffer is exhausted, use ROM 1-byte refill
              sep     #0x20
              lda     long:SD_ACTIVE_FD
              cmp     long:SD_CUR_IN_SLOT
              rep     #0x20
              beq     srb_slot_ok$
              brl     srb_slow$

srb_slot_ok$: lda     long:SD_IN_IDX
              cmp     ##512
              bcc     srb_idx_ok$
              brl     srb_slow$

srb_idx_ok$:  ; Check 32-bit EOF (FAT_IN_REM == 0)
              lda     long:FAT_IN_REM
              ora     long:FAT_IN_REM+2
              bne     srb_not_eof$
              brl     srb_done$

srb_not_eof$: ; chunk = min(512 - SD_IN_IDX, remaining, FAT_IN_REM, bank_rem)
              sec
              lda     ##512
              sbc     long:SD_IN_IDX
              cmp     dp:.tiny(_Dp+4)
              bcc     srb_c1$
              lda     dp:.tiny(_Dp+4)
srb_c1$:      sta     dp:.tiny(_Dp+8)         ; tentative chunk
              lda     long:FAT_IN_REM+2
              bne     srb_c2$                 ; >= 64KB remaining -> no need to clamp
              lda     long:FAT_IN_REM
              cmp     dp:.tiny(_Dp+8)
              bcs     srb_c2$
              sta     dp:.tiny(_Dp+8)
srb_c2$:      lda     dp:.tiny(_Dp+8)
              bne     srb_clamp_bk$
              brl     srb_done$

srb_clamp_bk$:
              ; Clamp chunk at 64 KB destination bank boundary (0 - _Dp[0..1])
              lda     ##0
              sec
              sbc     dp:.tiny(_Dp+0)
              beq     srb_do_mvn$
              cmp     dp:.tiny(_Dp+8)
              bcs     srb_do_mvn$
              sta     dp:.tiny(_Dp+8)

srb_do_mvn$:  ; IRQ-safe MVN from Bank $1F (SD_IN_BUF / SD_IN2_BUF) to _Dp[0..2]
              php
              sei
              phb

              ; Stack trampoline: $54 (MVN), dst_bank, $1F (src_bank), $6B (RTL)
              sep     #0x20
              lda     #0x6B
              pha
              lda     #0x1F
              pha
              lda     dp:.tiny(_Dp+2)
              pha
              lda     #0x54
              pha

              rep     #0x20
              tsc
              tax                             ; X = trampoline_addr - 1 (Bank $00)

              ; Return frame for trampoline RTL (current PBR : srb_mvn_ret$ - 1)
              sep     #0x20
              phk
              rep     #0x20
              per     srb_mvn_ret$-1

              ; Target frame ($00:X) to enter trampoline via RTL
              sep     #0x20
              lda     #0x00
              pha
              rep     #0x20
              txa
              pha

              ; MVN operands: X = SD_IN_BUF[+512] + SD_IN_IDX, Y = dst_off, A = chunk - 1
              sep     #0x20
              lda     long:SD_CUR_IN_SLOT
              rep     #0x20
              and     ##0x00FF
              bne     srb_buf2$
              lda     ##.word0 SD_IN_BUF
              bra     srb_src_off$
srb_buf2$:    lda     ##.word0 SD_IN2_BUF
srb_src_off$: clc
              adc     long:SD_IN_IDX
              tax
              ldy     dp:.tiny(_Dp+0)
              lda     dp:.tiny(_Dp+8)
              dec     a
              rtl

srb_mvn_ret$: pla                             ; Pop 4-byte stack trampoline
              pla
              plb                             ; Restore caller DBR
              plp                             ; Restore I flag (M=0, X=0)

              ; Advance SD_IN_IDX, 24-bit dst _Dp[0..2], total_read, remaining, FAT_IN_REM, SD_IN_LEN
              clc
              lda     long:SD_IN_IDX
              adc     dp:.tiny(_Dp+8)
              sta     long:SD_IN_IDX

              clc
              lda     dp:.tiny(_Dp+0)
              adc     dp:.tiny(_Dp+8)
              sta     dp:.tiny(_Dp+0)
              bcc     srb_dst_nb$
              sep     #0x20
              inc     dp:.tiny(_Dp+2)
              rep     #0x20

srb_dst_nb$:  clc
              lda     dp:.tiny(_Dp+6)
              adc     dp:.tiny(_Dp+8)
              sta     dp:.tiny(_Dp+6)

              sec
              lda     dp:.tiny(_Dp+4)
              sbc     dp:.tiny(_Dp+8)
              sta     dp:.tiny(_Dp+4)

              sec
              lda     long:FAT_IN_REM
              sbc     dp:.tiny(_Dp+8)
              sta     long:FAT_IN_REM
              lda     long:FAT_IN_REM+2
              sbc     ##0
              sta     long:FAT_IN_REM+2

              sec
              lda     long:SD_IN_LEN
              sbc     dp:.tiny(_Dp+8)
              bcs     srb_slen_ok$
              lda     ##0
srb_slen_ok$: sta     long:SD_IN_LEN
              brl     srb_loop$

srb_slow$:    ; Refill sector / sync slot via ROM VEC_SD_READ_BYTE (1 byte)
              lda     dp:.tiny(_Dp+6)
              pha
              lda     dp:.tiny(_Dp+4)
              pha
              lda     dp:.tiny(_Dp+2)
              pha
              lda     dp:.tiny(_Dp+0)
              pha
              jsl     long:VEC_SD_READ_BYTE
              tax
              pla
              sta     dp:.tiny(_Dp+0)
              pla
              sta     dp:.tiny(_Dp+2)
              pla
              sta     dp:.tiny(_Dp+4)
              pla
              sta     dp:.tiny(_Dp+6)
              cpx     ##0xFFFF
              bne     srb_got_b$
              brl     srb_done$
srb_got_b$:   txa
              sep     #0x20
              sta     [dp:.tiny(_Dp+0)]
              rep     #0x20
              inc     dp:.tiny(_Dp+0)
              bne     srb_slow_nb$
              sep     #0x20
              inc     dp:.tiny(_Dp+2)
              rep     #0x20
srb_slow_nb$: inc     dp:.tiny(_Dp+6)
              dec     dp:.tiny(_Dp+4)
              brl     srb_loop$

srb_done$:    lda     dp:.tiny(_Dp+6)
              return

; size_t sd_write_block(const void *src, size_t count)
; src = 24-bit pointer in _Dp[0..3], count = 16-bit in A
; Returns bytes written in A (16-bit)
sd_write_block:
              cmp     ##0
              bne     swb_start$
              return
swb_start$:   sta     dp:.tiny(_Dp+4)         ; remaining = count
              stz     dp:.tiny(_Dp+6)         ; total_written = 0

swb_loop$:    lda     dp:.tiny(_Dp+4)
              bne     swb_have_rem$
              brl     swb_done$

swb_have_rem$:
              ; If slot needs sync or at 512th byte boundary, use ROM VEC_SD_WRITE_BYTE
              sep     #0x20
              lda     long:SD_ACTIVE_FD
              cmp     long:SD_CUR_OUT_SLOT
              rep     #0x20
              beq     swb_slot_ok$
              brl     swb_slow$

swb_slot_ok$: lda     long:SD_OUT_IDX
              cmp     ##511
              bcc     swb_idx_ok$
              brl     swb_slow$

swb_idx_ok$:  ; chunk = min(511 - SD_OUT_IDX, remaining, bank_rem) so flush stays on ROM slow path
              sec
              lda     ##511
              sbc     long:SD_OUT_IDX
              cmp     dp:.tiny(_Dp+4)
              bcc     swb_c1$
              lda     dp:.tiny(_Dp+4)
swb_c1$:      sta     dp:.tiny(_Dp+8)

              ; Clamp chunk at 64 KB source bank boundary (0 - _Dp[0..1])
              lda     ##0
              sec
              sbc     dp:.tiny(_Dp+0)
              beq     swb_do_mvn$
              cmp     dp:.tiny(_Dp+8)
              bcs     swb_do_mvn$
              sta     dp:.tiny(_Dp+8)

swb_do_mvn$:  ; IRQ-safe MVN from _Dp[0..2] to Bank $1F (SD_OUT_BUF / SD_OUT2_BUF)
              php
              sei
              phb

              ; Stack trampoline: $54 (MVN), $1F (dst_bank), src_bank, $6B (RTL)
              sep     #0x20
              lda     #0x6B
              pha
              lda     dp:.tiny(_Dp+2)
              pha
              lda     #0x1F
              pha
              lda     #0x54
              pha

              rep     #0x20
              tsc
              tax                             ; X = trampoline_addr - 1 (Bank $00)

              ; Return frame for trampoline RTL (current PBR : swb_mvn_ret$ - 1)
              sep     #0x20
              phk
              rep     #0x20
              per     swb_mvn_ret$-1

              ; Target frame ($00:X) to enter trampoline via RTL
              sep     #0x20
              lda     #0x00
              pha
              rep     #0x20
              txa
              pha

              ; MVN operands: X = src_off, Y = SD_OUT_BUF[+512] + SD_OUT_IDX, A = chunk - 1
              sep     #0x20
              lda     long:SD_CUR_OUT_SLOT
              rep     #0x20
              and     ##0x00FF
              bne     swb_buf2$
              lda     ##.word0 SD_OUT_BUF
              bra     swb_dst_off$
swb_buf2$:    lda     ##.word0 SD_OUT2_BUF
swb_dst_off$: clc
              adc     long:SD_OUT_IDX
              tay
              ldx     dp:.tiny(_Dp+0)
              lda     dp:.tiny(_Dp+8)
              dec     a
              rtl

swb_mvn_ret$: pla                             ; Pop 4-byte stack trampoline
              pla
              plb                             ; Restore caller DBR
              plp                             ; Restore I flag (M=0, X=0)

              ; Update SD_OUT_IDX, SD_OUT_LEN, 24-bit src _Dp[0..2], total_written, remaining
              clc
              lda     long:SD_OUT_IDX
              adc     dp:.tiny(_Dp+8)
              sta     long:SD_OUT_IDX

              clc
              lda     long:SD_OUT_LEN
              adc     dp:.tiny(_Dp+8)
              sta     long:SD_OUT_LEN
              bcc     swb_len_ok$
              lda     long:SD_OUT_LEN+2
              inc     a
              sta     long:SD_OUT_LEN+2
swb_len_ok$:

              clc
              lda     dp:.tiny(_Dp+0)
              adc     dp:.tiny(_Dp+8)
              sta     dp:.tiny(_Dp+0)
              bcc     swb_src_nb$
              sep     #0x20
              inc     dp:.tiny(_Dp+2)
              rep     #0x20

swb_src_nb$:  clc
              lda     dp:.tiny(_Dp+6)
              adc     dp:.tiny(_Dp+8)
              sta     dp:.tiny(_Dp+6)

              sec
              lda     dp:.tiny(_Dp+4)
              sbc     dp:.tiny(_Dp+8)
              sta     dp:.tiny(_Dp+4)
              brl     swb_loop$

swb_slow$:    ; Sync slot or flush 512th byte via ROM VEC_SD_WRITE_BYTE
              lda     [dp:.tiny(_Dp+0)]
              and     ##0x00FF
              tax
              lda     dp:.tiny(_Dp+6)
              pha
              lda     dp:.tiny(_Dp+4)
              pha
              lda     dp:.tiny(_Dp+2)
              pha
              lda     dp:.tiny(_Dp+0)
              pha
              txa
              jsl     long:VEC_SD_WRITE_BYTE
              pla
              sta     dp:.tiny(_Dp+0)
              pla
              sta     dp:.tiny(_Dp+2)
              pla
              sta     dp:.tiny(_Dp+4)
              pla
              sta     dp:.tiny(_Dp+6)
              inc     dp:.tiny(_Dp+0)
              bne     swb_slow_nb$
              sep     #0x20
              inc     dp:.tiny(_Dp+2)
              rep     #0x20
swb_slow_nb$: inc     dp:.tiny(_Dp+6)
              dec     dp:.tiny(_Dp+4)
              brl     swb_loop$

swb_done$:    lda     dp:.tiny(_Dp+6)
              return
