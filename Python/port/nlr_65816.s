        .extern _Dp
        .extern nlr_push_tail

        .section farcode,text

        .public nlr_push
nlr_push:
        ; _Dp+0..3 holds 32-bit far pointer `nlr_buf_t *nlr`
        ; Save callee-saved _Dp+8..15 into nlr->regs (offsets 8..15)
        ldy     ##8
        lda     dp:.tiny (_Dp+8)
        sta     [.tiny _Dp],y
        ldy     ##10
        lda     dp:.tiny (_Dp+10)
        sta     [.tiny _Dp],y
        ldy     ##12
        lda     dp:.tiny (_Dp+12)
        sta     [.tiny _Dp],y
        ldy     ##14
        lda     dp:.tiny (_Dp+14)
        sta     [.tiny _Dp],y

        ; Save hardware SP (points right below 3-byte JSL return address)
        tsc
        ldy     ##16
        sta     [.tiny _Dp],y

        ; Save 3-byte JSL return address (1,s..3,s) and DBR
        lda     1,s
        ldy     ##18
        sta     [.tiny _Dp],y
        sep     #32
        lda     3,s
        ldy     ##20
        sta     [.tiny _Dp],y
        phb
        pla
        ldy     ##21
        sta     [.tiny _Dp],y
        rep     #32

        ; Tail-call nlr_push_tail(nlr) — returns 0 in A and RTLs to caller
        jmp     long:nlr_push_tail

        .public nlr_jump_65816
nlr_jump_65816:
        ; _Dp+0..3 holds 32-bit far pointer `nlr_buf_t *top`
        ; Restore hardware SP
        ldy     ##16
        lda     [.tiny _Dp],y
        tcs

        ; Restore 3-byte JSL return address onto stack (1,s..3,s) and DBR
        ldy     ##18
        lda     [.tiny _Dp],y
        sta     1,s
        sep     #32
        ldy     ##20
        lda     [.tiny _Dp],y
        sta     3,s
        ldy     ##21
        lda     [.tiny _Dp],y
        pha
        plb
        rep     #32

        ; Restore callee-saved _Dp+8..15
        ldy     ##8
        lda     [.tiny _Dp],y
        sta     dp:.tiny (_Dp+8)
        ldy     ##10
        lda     [.tiny _Dp],y
        sta     dp:.tiny (_Dp+10)
        ldy     ##12
        lda     [.tiny _Dp],y
        sta     dp:.tiny (_Dp+12)
        ldy     ##14
        lda     [.tiny _Dp],y
        sta     dp:.tiny (_Dp+14)

        ; Return 1 from nlr_push()
        lda     ##1
        rtl
