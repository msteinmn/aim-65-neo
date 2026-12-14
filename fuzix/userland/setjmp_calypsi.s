; Calypsi 65816 setjmp / longjmp for FUZIX userland (--code-model=large --data-model=large)
; setjmp(jmp_buf env):       env (32-bit far ptr) in _Dp+0..3
; longjmp(jmp_buf env, rv):  env (32-bit far ptr) in _Dp+0..3, rv in A
; jmp_buf layout (12 x 16-bit words):
;   +0:  caller return PC-1 (16-bit)
;   +2:  caller return PBR (low byte)
;   +4:  caller SP (after RTL)
;   +6..+20: callee-saved DP registers _Dp+8 .. _Dp+22

        .extern _Dp
        .section code, text

        .public _setjmp
        .public setjmp
_setjmp:
setjmp:
        ldy     ##0
        lda     1,s                     ; return PC-1
        sta     [dp:.tiny _Dp],y
        ldy     ##2
        lda     3,s                     ; return PBR in low byte
        and     ##0x00FF
        sta     [dp:.tiny _Dp],y
        ldy     ##4
        tsc
        clc
        adc     ##3                     ; caller SP (after RTL)
        sta     [dp:.tiny _Dp],y
        ldy     ##6
        lda     dp:.tiny (_Dp+8)
        sta     [dp:.tiny _Dp],y
        ldy     ##8
        lda     dp:.tiny (_Dp+10)
        sta     [dp:.tiny _Dp],y
        ldy     ##10
        lda     dp:.tiny (_Dp+12)
        sta     [dp:.tiny _Dp],y
        ldy     ##12
        lda     dp:.tiny (_Dp+14)
        sta     [dp:.tiny _Dp],y
        ldy     ##14
        lda     dp:.tiny (_Dp+16)
        sta     [dp:.tiny _Dp],y
        ldy     ##16
        lda     dp:.tiny (_Dp+18)
        sta     [dp:.tiny _Dp],y
        ldy     ##18
        lda     dp:.tiny (_Dp+20)
        sta     [dp:.tiny _Dp],y
        ldy     ##20
        lda     dp:.tiny (_Dp+22)
        sta     [dp:.tiny _Dp],y
        lda     ##0
        rtl

        .public longjmp
longjmp:
        tax                             ; X = rv (from A)
        cpx     ##0
        bne     _lj_nonzero
        ldx     ##1
_lj_nonzero:
        ldy     ##6
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+8)
        ldy     ##8
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+10)
        ldy     ##10
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+12)
        ldy     ##12
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+14)
        ldy     ##14
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+16)
        ldy     ##16
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+18)
        ldy     ##18
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+20)
        ldy     ##20
        lda     [dp:.tiny _Dp],y
        sta     dp:.tiny (_Dp+22)
        ldy     ##4
        lda     [dp:.tiny _Dp],y        ; restore caller SP
        tcs
        ldy     ##2
        lda     [dp:.tiny _Dp],y        ; saved PBR
        sep     #0x20
        pha
        rep     #0x20
        ldy     ##0
        lda     [dp:.tiny _Dp],y        ; saved PC-1
        pha
        txa                             ; return rv in A
        rtl
