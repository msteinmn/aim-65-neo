; User-space memory copy routines for 65C816 banked Fuzix (Calypsi ABI)
; Bank-aware: user addresses < $1000 target Bank 0 (hardware stack),
;             user addresses >= $1000 target udata.u_page (user bank).
; Uses hardware MVN via a 4-byte Bank 0 RAM trampoline for addresses >= $1000.
        .public _uget
        .public _ugetc
        .public _ugetw
        .public _uput
        .public _uputc
        .public _uputw
        .public _uzero

        .extern udata
        .extern _Dp

        .section zdata, bss
umem_mvn:
        .space  4                       ; MVN dst,src ; RTL

        .section compactcode, text

; _uget(const void *user, void *dst, usize_t count)
; A = user, _Dp = dst, _Dp+2 = count
_uget:
        phx
        phy
        phb
        tax                             ; X = user src ptr
        lda     dp:.tiny (_Dp+2)        ; A = count
        beq     _uget_done
        cpx     ##0x1000
        bcc     _uget_slow

        ; Fast MVN path: user bank -> Bank 0
        ldy     dp:.tiny _Dp            ; Y = kernel dst ptr
        php
        sei
        phb
        sep     #0x20
        lda     #0x54                   ; MVN opcode
        sta     abs:umem_mvn
        stz     abs:umem_mvn+1          ; dst bank = 0
        lda     udata+2
        sta     abs:umem_mvn+2          ; src bank = user bank
        lda     #0x6B                   ; RTL opcode
        sta     abs:umem_mvn+3
        rep     #0x20
        lda     dp:.tiny (_Dp+2)        ; A = count
        dec a                             ; A = count - 1
        jsl     umem_mvn
        plb
        plp
        bra     _uget_done

_uget_slow:
        tay                             ; Y = count
        lda     dp:.tiny _Dp
        sta     dp:.tiny (_Dp+4)        ; _Dp+4 = kernel dst ptr
_uget_loop:
        cpx     ##0x1000
        sep     #0x20
        lda     #0x00
        bcc     _uget_step_bank
        lda     udata+2
_uget_step_bank:
        pha
        plb                             ; DBR = target user bank
        lda     abs:0,x                 ; read byte from user
        pha
        lda     #0x00
        pha
        plb                             ; DBR = kernel bank 0
        pla
        phx
        ldx     dp:.tiny (_Dp+4)
        sta     abs:0,x                 ; write byte to kernel dst
        inx
        stx     dp:.tiny (_Dp+4)
        plx
        rep     #0x20
        inx
        dey
        bne     _uget_loop
_uget_done:
        lda     ##0x0000
        plb
        ply
        plx
        rts

; _ugetc(const void *user) -> A (zero-extended byte)
_ugetc:
        phx
        phb
        tax                             ; X = user ptr
        cpx     ##0x1000
        sep     #0x20
        lda     #0x00
        bcc     _ugetc_bank_ok
        lda     udata+2
_ugetc_bank_ok:
        pha
        plb                             ; DBR = target user bank
        lda     abs:0,x                 ; read byte
        plb                             ; restore DBR = 0 (preserves A)
        rep     #0x20
        and     ##0x00FF
        plx
        rts

; _ugetw(const void *user) -> A (16-bit word)
_ugetw:
        phx
        phb
        tax                             ; X = user ptr
        cpx     ##0x1000
        sep     #0x20
        lda     #0x00
        bcc     _ugetw_bank_ok
        lda     udata+2
_ugetw_bank_ok:
        pha
        plb                             ; DBR = target user bank
        rep     #0x20
        lda     abs:0,x                 ; read 16-bit word
        plb                             ; restore DBR = 0 (preserves A)
        plx
        rts

; _uput(const void *src, void *user, usize_t count)
; A = src, _Dp = user, _Dp+2 = count
_uput:
        phx
        phy
        phb
        tax                             ; X = kernel src ptr
        lda     dp:.tiny (_Dp+2)        ; A = count
        beq     _uput_done
        ldy     dp:.tiny _Dp            ; Y = user dst ptr
        cpy     ##0x1000
        bcc     _uput_slow

        ; Fast MVN path: Bank 0 -> user bank
        php
        sei
        phb
        sep     #0x20
        lda     #0x54                   ; MVN opcode
        sta     abs:umem_mvn
        lda     udata+2
        sta     abs:umem_mvn+1          ; dst bank = user bank
        stz     abs:umem_mvn+2          ; src bank = 0
        lda     #0x6B                   ; RTL opcode
        sta     abs:umem_mvn+3
        rep     #0x20
        lda     dp:.tiny (_Dp+2)        ; A = count
        dec a                             ; A = count - 1
        jsl     umem_mvn
        plb
        plp
        bra     _uput_done

_uput_slow:
        tay                             ; Y = count
        lda     dp:.tiny _Dp
        sta     dp:.tiny (_Dp+4)        ; _Dp+4 = user dst ptr
_uput_loop:
        sep     #0x20
        lda     abs:0,x                 ; read byte from kernel src (DBR=0)
        phx                             ; save kernel src ptr (2 bytes)
        pha                             ; save data byte (1 byte)
        ldx     dp:.tiny (_Dp+4)
        cpx     ##0x1000
        lda     #0x00
        bcc     _uput_step_bank
        lda     udata+2                 ; DBR is still 0 here
_uput_step_bank:
        pha
        plb                             ; DBR = target user bank
        pla                             ; restore data byte (1 byte)
        sta     abs:0,x                 ; write byte to user dst
        inx
        stx     dp:.tiny (_Dp+4)
        plx
        lda     #0x00
        pha
        plb                             ; DBR = kernel bank 0
        rep     #0x20
        inx
        dey
        bne     _uput_loop
_uput_done:
        lda     ##0x0000
        plb
        ply
        plx
        rts

; _uputc(uint16_t val, void *user)
; A = val, _Dp = user
_uputc:
        phx
        phb
        ldx     dp:.tiny _Dp            ; X = user ptr
        cpx     ##0x1000
        sep     #0x20
        pha                             ; save low byte of val
        lda     #0x00
        bcc     _uputc_bank_ok
        lda     udata+2
_uputc_bank_ok:
        pha
        plb                             ; DBR = target user bank
        pla
        sta     abs:0,x                 ; write byte to user
        plb                             ; restore DBR = 0
        rep     #0x20
        lda     ##0x0000
        plx
        rts

; _uputw(uint16_t val, void *user)
; A = val, _Dp = user
_uputw:
        phx
        phy
        phb
        tay                             ; Y = 16-bit val
        ldx     dp:.tiny _Dp            ; X = user ptr
        cpx     ##0x1000
        sep     #0x20
        lda     #0x00
        bcc     _uputw_bank_ok
        lda     udata+2
_uputw_bank_ok:
        pha
        plb                             ; DBR = target user bank
        rep     #0x20
        tya
        sta     abs:0,x                 ; write 16-bit word to user
        plb                             ; restore DBR = 0
        lda     ##0x0000
        ply
        plx
        rts

; _uzero(void *user, usize_t count)
; A = user, _Dp = count
_uzero:
        phx
        phy
        phb
        tax                             ; X = user ptr
        lda     dp:.tiny _Dp            ; A = count
        beq     _uzero_done
        cpx     ##0x1000
        bcc     _uzero_slow

        ; Fast overlapping MVN zero-fill in user bank
        php
        sei
        phb
        sep     #0x20
        lda     udata+2
        sta     abs:umem_mvn+1          ; dst bank = user bank
        sta     abs:umem_mvn+2          ; src bank = user bank
        pha
        plb                             ; DBR = user bank
        stz     abs:0,x                 ; zero first byte
        lda     #0x00
        pha
        plb                             ; DBR = 0
        rep     #0x20
        lda     dp:.tiny _Dp            ; A = count
        cmp     ##0x0001
        beq     _uzero_mvn_done
        dec a
        dec a                             ; A = count - 2
        txy
        iny                             ; Y = user + 1 (dst), X = user (src)
        sep     #0x20
        lda     #0x54                   ; MVN opcode
        sta     abs:umem_mvn
        lda     #0x6B                   ; RTL opcode
        sta     abs:umem_mvn+3
        rep     #0x20
        jsl     umem_mvn
_uzero_mvn_done:
        plb
        plp
        bra     _uzero_done

_uzero_slow:
        tay                             ; Y = count
        sep     #0x20
        lda     #0x00
        pha
        plb                             ; DBR = Bank 0
_uzero_loop:
        sta     abs:0,x
        inx
        dey
        bne     _uzero_loop
        rep     #0x20
_uzero_done:
        lda     ##0x0000
        plb
        ply
        plx
        rts
