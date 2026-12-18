; Process context switch and fork support for AIM-65 NEO (65C816, Calypsi)
;
; Verified struct offsets (Calypsi small data model, 16-bit pointers):
;   p_tab:  p_status=+0, p_pid=+3, p_page=+15
;   u_data: u_ptab=+0, u_page=+2, u_sp=+14, u_ininterrupt=+16
;
; Per-process kernel state saved at top of each user bank (above PROGTOP $F000):
;   bank:$F000..$F05E ( 95 B) = saved Math Direct Page ($00:1000..$105E; excl. global $105F)
;   bank:$F100..$F1FF (256 B) = saved Kernel Direct Page ($00:0000..$00FF)
;   bank:$F200..$FBFF (2560B) = saved User DP ($0600) + User Stack ($0700..$0FFF)
;   bank:$FC00..$FDFF (512 B) = saved udata ($00:D000)
;   bank:$FE00..$FFFF (512 B) = saved KernelStack ($00:0200)

        .public plt_switchout
        .public switchin
        .public dofork
        .public neo_mvn_xfer
        .public neo_fpeek
        .public neo_fpeekw
        .public neo_fpoke
        .public neo_fpokew

        .extern udata
        .extern getproc
        .extern neo_makeproc
        .extern neo_fork_reloc
        .extern runticks
        .extern plt_monitor
        .extern _Dp
        .extern neo_kbd_poll_fast
        .extern neo_kbd_present
        .extern __hard_di
        .extern __hard_ei

        .section compactcode, text

; Helper: copy_bank(A = count-1, X = src, Y = dst, mvn_dst/mvn_src preloaded)
; Uses RAM trampoline in zdata so KernelLow can live in ROM.
do_mvn:
        phb
        sep     #0x20
        pha
        lda     #0x54                   ; MVN opcode
        sta     mvn_tramp
        lda     #0x6B                   ; RTL opcode (returns to Bank $27 XIP)
        sta     mvn_tramp+3
        lda     long:neo_kbd_present
        bne     _mvn_chunked_setup
        pla
        rep     #0x20
        jsl     long:mvn_tramp          ; unchunked MVN when no CH9350 present
        plb                             ; restore DBR = 0
        rts
_mvn_chunked_setup:
        pla
        rep     #0x20
_mvn_loop:
        pha                             ; save remaining-1 (16-bit)
        cmp     ##0x0018                ; <= 24 bytes remaining?
        bcc     _mvn_final
        lda     ##0x0017                ; 24 bytes (168 cyc < 347 cyc CH9350 byte)
        jsl     long:mvn_tramp          ; advances X/Y, clobbers A=$FFFF & DBR
        jsr     .kbank neo_kbd_poll_fast
        pla
        sec
        sbc     ##0x0018
        bra     _mvn_loop
_mvn_final:
        jsl     long:mvn_tramp
        jsr     .kbank neo_kbd_poll_fast
        pla
        plb                             ; restore DBR = 0
        rts

; Save live udata ($00:D000) + KernelStack ($00:0200) into bank in A (low byte)
save_kcontext:
        sep     #0x20
        sta     mvn_tramp+1             ; dst bank = user bank
        lda     #0x00
        sta     mvn_tramp+2             ; src bank = kernel bank 0
        rep     #0x20
        ldx     ##0x1000                ; Shared Math Direct Page ($1000..$105E)
        ldy     ##0xF000
        lda     ##0x005E                ; 95 bytes (excl. global $105F mode)
        jsr     .kbank do_mvn
        ldx     ##0x0000                ; Kernel Direct Page ($0000..$00FF)
        ldy     ##0xF100
        lda     ##0x00FF                ; 256 bytes
        jsr     .kbank do_mvn
        ldx     ##0x0600                ; User DP ($0600) + User Stack ($0700..$0FFF)
        ldy     ##0xF200
        lda     ##0x09FF                ; 2560 bytes
        jsr     .kbank do_mvn
        ldx     ##udata
        ldy     ##0xFC00
        lda     ##0x01FF                ; 512 bytes
        jsr     .kbank do_mvn
        ldx     ##0x0200
        ldy     ##0xFE00
        lda     ##0x01FF                ; 512 bytes
        jsr     .kbank do_mvn
        rts

; Restore udata + KernelStack from bank in A (low byte)
restore_kcontext:
        sep     #0x20
        sta     mvn_tramp+2             ; src bank = user bank
        lda     #0x00
        sta     mvn_tramp+1             ; dst bank = kernel bank 0
        rep     #0x20
        ldx     ##0xF000
        ldy     ##0x1000                ; Shared Math Direct Page ($1000..$105E)
        lda     ##0x005E                ; 95 bytes (excl. global $105F mode)
        jsr     .kbank do_mvn
        ldx     ##0xF100
        ldy     ##0x0000                ; Kernel Direct Page ($0000..$00FF)
        lda     ##0x00FF                ; 256 bytes
        jsr     .kbank do_mvn
        ldx     ##0xF200
        ldy     ##0x0600                ; User DP + User Stack ($0600..$0FFF)
        lda     ##0x09FF                ; 2560 bytes
        jsr     .kbank do_mvn
        ldx     ##0xFC00
        ldy     ##udata
        lda     ##0x01FF                ; 512 bytes
        jsr     .kbank do_mvn
        ldx     ##0xFE00
        ldy     ##0x0200
        lda     ##0x01FF                ; 512 bytes
        jsr     .kbank do_mvn
        rts

; plt_switchout(void) -> returns 0 when this process is later switched back in
plt_switchout:
        jsr     .kbank __hard_di
        lda     ##0x0000                ; return value for when we resume
        pha
        tsc
        sta     udata+14                ; udata.u_sp
        lda     udata+2                 ; current u_page
        jsr     .kbank save_kcontext
        jsr     .kbank getproc          ; returns next ptptr in A
        jsr     .kbank switchin
        jmp     .kbank plt_monitor      ; unreachable

; switchin(ptptr p) -> A = p
switchin:
        sta     switch_proc_ptr
        jsr     .kbank __hard_di
        lda     ##sw_stack+63
        tcs                             ; use scratch stack while overwriting KernelStack
        ldx     switch_proc_ptr
        lda     15,x                    ; p->p_page
        jsr     .kbank restore_kcontext
        ldx     switch_proc_ptr
        sep     #0x20
        lda     #0x01                   ; P_RUNNING
        sta     0,x                     ; p->p_status = P_RUNNING
        rep     #0x20
        stz     runticks
        lda     udata+14                ; udata.u_sp
        tcs
        sep     #0x20
        lda     udata+16                ; udata.u_ininterrupt
        rep     #0x20
        bne     _sw_no_ei
        jsr     .kbank __hard_ei
_sw_no_ei:
        pla                             ; pop saved return value (0 or child pid)
        rts

; dofork(ptptr child) -> A = child
; Parent is saved with child->p_pid on its stack; child continues immediately and returns 0.
dofork:
        sta     fork_proc_ptr
        jsr     .kbank __hard_di
        ldx     fork_proc_ptr
        lda     3,x                     ; child->p_pid
        pha                             ; parent will pop this in switchin
        tsc
        sta     udata+14                ; save parent u_sp

        ; Save parent kernel context into parent bank
        lda     udata+2                 ; parent u_page
        jsr     .kbank save_kcontext

        ; Keep VIA T1 masked (neo_kern_masked=1, CPU I=0) across 64 KiB copy +
        ; neo_fork_reloc so ssig() cannot flip P_READY parent back to P_RUNNING.
        ; Copy parent user bank (0x0000..0xFBFF) -> child user bank
        ldx     fork_proc_ptr
        sep     #0x20
        lda     15,x                    ; child->p_page
        sta     mvn_tramp+1             ; dst bank = child
        lda     udata+2                 ; parent u_page
        sta     mvn_tramp+2             ; src bank = parent
        rep     #0x20
        ldx     ##0x0000
        ldy     ##0x0000
        lda     ##0xFBFF                ; 0xFC00 bytes (PROGTOP)
        jsr     .kbank do_mvn

        ; Relocate 24-bit pointers in child bank & Bank 0 stack/DP
        ldx     fork_proc_ptr
        sep     #0x20
        lda     15,x                    ; child->p_page (high byte)
        xba
        lda     udata+2                 ; parent u_page (low byte)
        rep     #0x20
        jsr     .kbank neo_fork_reloc

        ; Now in child context (still under __hard_di): discard parent pid
        pla
        lda     fork_proc_ptr
        jsr     .kbank neo_makeproc
        stz     runticks
        jsr     .kbank __hard_ei
        lda     ##0x0000                ; fork() returns 0 in child
        rts

; void neo_mvn_xfer(uint16_t banks, uint16_t src, uint16_t dst, uint16_t cnt_m1)
; Small-model Calypsi ABI: A = banks, _Dp+0 = src, _Dp+2 = dst, 3,s = cnt_m1
neo_mvn_xfer:
        sep     #0x20
        sta     mvn_tramp+2             ; src bank (low byte)
        xba
        sta     mvn_tramp+1             ; dst bank (high byte)
        rep     #0x20
        ldx     dp:.tiny _Dp            ; src
        ldy     dp:.tiny (_Dp+2)        ; dst
        lda     3,s                     ; count - 1 (pushed above 2-byte JSR ret)
        jmp     .kbank do_mvn

; uint8_t neo_fpeek(uint16_t off, uint16_t bank) -> A
neo_fpeek:
        tax
        phb
        sep     #0x20
        lda     dp:.tiny _Dp
        pha
        plb
        lda     abs:0,x
        plb
        rep     #0x20
        and     ##0x00FF
        rts

; uint16_t neo_fpeekw(uint16_t off, uint16_t bank) -> A
neo_fpeekw:
        tax
        phb
        sep     #0x20
        lda     dp:.tiny _Dp
        pha
        plb
        rep     #0x20
        lda     abs:0,x
        plb
        rts

; void neo_fpoke(uint16_t off, uint16_t bank, uint16_t val)
neo_fpoke:
        tax
        phb
        sep     #0x20
        lda     dp:.tiny _Dp
        pha
        plb
        lda     dp:.tiny (_Dp+2)
        sta     abs:0,x
        plb
        rep     #0x20
        rts

; void neo_fpokew(uint16_t off, uint16_t bank, uint16_t val)
neo_fpokew:
        tax
        phb
        sep     #0x20
        lda     dp:.tiny _Dp
        pha
        plb
        rep     #0x20
        lda     dp:.tiny (_Dp+2)
        sta     abs:0,x
        plb
        rts

        .section zdata, bss
mvn_tramp:
        .space  4
switch_proc_ptr:
        .space  2
fork_proc_ptr:
        .space  2
sw_stack:
        .space  64
