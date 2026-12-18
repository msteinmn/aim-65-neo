; Low-level 65C816 CPU helpers, udata block, and interrupt stubs (Calypsi ABI)
        .public __hard_di
        .public __hard_ei
        .public __hard_irqrestore
        .public __cpu_di
        .public __cpu_irqrestore
        .public brk_limit
        .public doexec
        .public set_cpu_type
        .public sys_cpu
        .public sys_cpu_feat
        .public sys_stubs
        .public program_vectors
        .public plt_monitor
        .public need_resched
        .public plt_interrupt_all
        .public interrupt_handler
        .public neo_kbd_poll_fast
        .public nmi_handler
        .public unix_syscall_handler
        .public ub
        .public udata

        .extern ramtop
        .extern plt_interrupt
        .extern _DirectPageStart
        .extern _Dp
        .extern _Vfp
        .extern neo_syscall_dispatch
        .extern neo_reloc_user
        .extern neo_irq_dispatch
        .extern neo_kbd_rx_buf
        .extern neo_kbd_rx_head
        .extern neo_kbd_rx_tail
        .extern neo_kbd_present

        .section compactcode, text

; Hard CPU IRQ mask (real SEI) for CPLD shared sd_irq and atomic ring reset.
__cpu_di:
        sep     #0x20
        lda     #0x00
        xba
        php
        pla
        rep     #0x20
        sei
        rts

__cpu_irqrestore:
        and     ##0x0004
        bne     _cpu_irq_keep_off
        cli
        rts
_cpu_irq_keep_off:
        sei
        rts

; 2-level logical kernel di(): masks VIA T1 ($40 -> $A80E) + neo_kern_masked=1
; while preserving CPU I flag so 31-cycle CH9350 fast-path preempts when I=0.
; Returns bit 2 = saved CPU I flag, bit 0 = saved neo_kern_masked.
__hard_di:
        php
        sei
        sep     #0x20
        lda     1,s                     ; saved P (bit 2 = I)
        and     #0x04
        ora     long:neo_kern_masked
        pha
        lda     #0x01
        sta     long:neo_kern_masked
        lda     #0x40
        sta     long:0x00A80E           ; VIA IER: disable T1 IRQ
        pla                             ; A_lo = saved flags
        xba
        lda     #0x00
        xba                             ; 16-bit A = 0x00xx
        rep     #0x20
        plp                             ; restores original CPU I flag
        rts

__hard_ei:
        sei
        sep     #0x20
        lda     #0x00
        sta     long:neo_kern_masked
        lda     #0xC0
        sta     long:0x00A80E           ; VIA IER: enable T1 IRQ
        rep     #0x20
        cli
        rts

__hard_irqrestore:
        sei
        sep     #0x20
        bit     #0x04                   ; was CPU I=1 on entry?
        bne     _irq_restore_cpu_di
        bit     #0x01                   ; was neo_kern_masked already 1?
        bne     _irq_restore_keep_masked
        lda     #0x00
        sta     long:neo_kern_masked
        lda     #0xC0
        sta     long:0x00A80E           ; VIA IER: re-enable T1 IRQ
        rep     #0x20
        cli
        rts
_irq_restore_keep_masked:
        lda     #0x01
        sta     long:neo_kern_masked
        lda     #0x40
        sta     long:0x00A80E           ; keep VIA T1 masked
        rep     #0x20
        cli                             ; keep CPU I=0 for CH9350 fast-path
        rts
_irq_restore_cpu_di:
        and     #0x01
        sta     long:neo_kern_masked
        bne     _irq_restore_cpu_di_off
        lda     #0xC0
        sta     long:0x00A80E
        rep     #0x20
        rts                             ; CPU I stays 1
_irq_restore_cpu_di_off:
        lda     #0x40
        sta     long:0x00A80E
        rep     #0x20
        rts                             ; CPU I stays 1

brk_limit:
        lda     ramtop
        sec
        sbc     ##0x0200
        rts

doexec:
        pha                             ; save user entry PC
        jsr     .kbank __hard_di        ; mask VIA T1, keep CPU I=0 for CH9350
        jsr     .kbank neo_reloc_user
        ply                             ; Y = user entry PC
        lda     udata+26                ; udata.u_isp -> X ([argc, argv, envp...])
        tax
        sei                             ; brief ~35 cyc atomic switch to user context
        lda     ##0x0FFF                ; Isolated user hardware stack ($0700..$0FFF)
        tcs
        lda     ##0x0600                ; Isolated user Direct Page ($0600..$06FF)
        tcd
        sep     #0x20
        lda     #0x00
        sta     long:neo_kern_masked
        lda     #0xC0
        sta     long:0x00A80E           ; re-enable VIA T1 before RTI to user
        lda     udata+2                 ; user bank (u_page)
        pha                             ; PBR for RTI
        pha
        plb                             ; DBR = user bank
        rep     #0x20
        phy                             ; PC for RTI
        sep     #0x20
        lda     #0x00                   ; P: 16-bit A/X/Y, IRQ enabled
        pha
        rep     #0x20
        rti

set_cpu_type:
        rts

program_vectors:
        rts

plt_interrupt_all:
        rts

; Fast single-byte CH9350 capture into $00:A500 ring (DBR-independent, atomic).
; Preserves A, X, Y, P; safe from both I=0 and I=1 contexts and any DBR.
neo_kbd_poll_fast:
        php
        sei
        rep     #0x30
        cld
        pha
        phx
        phy
        sep     #0x20
        lda     long:neo_kbd_present
        beq     _kpf_done
        rep     #0x20
        lda     long:neo_kbd_rx_head    ; 16-bit head (0..1023)
        tax                             ; X = old head
        inc     a
        and     ##0x03FF
        cmp     long:neo_kbd_rx_tail    ; ring full?
        beq     _kpf_ring_full          ; leave latch unread, mask P.I on stack
        tay                             ; Y = next head
        sep     #0x20                   ; 8-bit A, 16-bit X/Y
        lda     long:0x00A080
        cmp     #0xFF
        beq     _kpf_done
        sta     long:neo_kbd_rx_buf,x   ; neo_kbd_rx_buf[old_head] = byte
        rep     #0x20
        tya
        sta     long:neo_kbd_rx_head    ; head = next
        bra     _kpf_done
_kpf_ring_full:
        sep     #0x20
        lda     7,s                     ; stacked P from php (8-bit M)
        ora     #0x04                   ; set I=1 until caller drains ring
        sta     7,s
_kpf_done:
        rep     #0x30
        ply
        plx
        pla
        plp
        rts

interrupt_handler:
        rep     #0x30
        cld
        pha
        phx
        phy
        ; Fast-path CH9350 capture (~31 cycles to read $00:A080, ~105 total).
        ; Preempts kernel di() and plt_interrupt() safely (touches only A/X/Y
        ; and Bank 0 capture ring via long addressing).
        sep     #0x20
        lda     long:neo_kbd_present
        beq     _irq_no_kbd
        rep     #0x20
        lda     long:neo_kbd_rx_head    ; 16-bit head (0..1023)
        tax                             ; X = old head
        inc     a
        and     ##0x03FF
        cmp     long:neo_kbd_rx_tail    ; ring full?
        beq     _irq_ring_full          ; leave latch unread so parser drains first
        tay                             ; Y = next head
        sep     #0x20                   ; 8-bit A, 16-bit X/Y
        lda     long:0x00A080
        cmp     #0xFF
        beq     _irq_no_kbd
        sta     long:neo_kbd_rx_buf,x   ; neo_kbd_rx_buf[old_head] = byte
        rep     #0x20
        tya
        sta     long:neo_kbd_rx_head    ; head = next
        sep     #0x20
_irq_after_kbd:
        lda     long:neo_kern_masked    ; inside kernel di() or neo_irq_dispatch?
        bne     _irq_fast_rti
        lda     long:0x00A80D           ; VIA IFR bit 7 set?
        bmi     _irq_full_body
        rep     #0x20
        lda     long:neo_kbd_rx_head
        sec
        sbc     long:neo_kbd_rx_tail
        and     ##0x03FF
        cmp     ##768                   ; >= 768 bytes queued (burst drain)?
        sep     #0x20
        bcs     _irq_full_body
_irq_fast_rti:
        rep     #0x30
        ply
        plx
        pla
        rti
_irq_ring_full:
        sep     #0x20
        lda     7,s                     ; hardware-pushed P on stack (8-bit M)
        ora     #0x04                   ; hold off IRQ re-entry until ring drains
        sta     7,s
        bra     _irq_fast_rti
_irq_no_kbd:
        lda     long:neo_kern_masked
        beq     _irq_full_body
        lda     #0x40
        sta     long:0x00A80E           ; ensure VIA T1 stays masked
        bra     _irq_fast_rti
_irq_full_body:
        ; Mask VIA T1 & set neo_kern_masked=1, then CLI immediately so
        ; _irq_save_dp / _irq_restore_dp never exceed the 347-cycle latch window.
        lda     #0x01
        sta     long:neo_kern_masked
        lda     #0x40
        sta     long:0x00A80E           ; VIA IER: disable T1 IRQ
        rep     #0x30
        phb
        phd
        sep     #0x20
        lda     #0x00
        pha
        plb
        rep     #0x20
        lda     ##_DirectPageStart
        tcd
        tsc
        cmp     ##0x0400                ; Already on KernelStack ($0200..$03FF)?
        bcc     _irq_on_kstack
        tax                             ; X = saved user S
        lda     ##0x03FF                ; Switch to KernelStack
        tcs
        phx                             ; Save user S on KernelStack
        cli
        jsr     .kbank neo_irq_dispatch
        sei
        pla                             ; Restore user S
        tcs
        bra     _irq_done
_irq_on_kstack:
        cli
        ldx     ##30
_irq_save_dp:
        lda     _Dp,x
        pha
        dex
        dex
        bpl     _irq_save_dp
        lda     _Vfp
        pha
        jsr     .kbank neo_irq_dispatch
        pla
        sta     _Vfp
        ldx     ##0
_irq_restore_dp:
        pla
        sta     _Dp,x
        inx
        inx
        cpx     ##32
        bcc     _irq_restore_dp
        sei
_irq_done:
        sep     #0x20
        lda     #0x00
        sta     long:neo_kern_masked
        lda     #0xC0
        sta     long:0x00A80E           ; Re-enable VIA T1 while CPU I=1
        rep     #0x20
        pld
        plb
        ply
        plx
        pla
        rti

unix_syscall_handler:
        rep     #0x30
        pha
        phx
        phy
        phb
        phd
        sep     #0x20
        lda     #0x00
        pha
        plb
        rep     #0x20
        lda     ##_DirectPageStart
        tcd
        tsc
        tax                             ; X = saved user S
        inc     a                       ; A = pointer to saved frame in Bank 0 user stack
        tay                             ; Y = frame ptr
        lda     ##0x03FF                ; Switch to KernelStack
        tcs
        phx                             ; Save user S on KernelStack (preserved across fork/switch)
        tya                             ; A = frame ptr
        jsr     .kbank neo_syscall_dispatch
        sei                             ; Re-enable VIA T1 atomically before RTI
        sep     #0x20
        lda     #0x00
        sta     long:neo_kern_masked
        lda     #0xC0
        sta     long:0x00A80E
        rep     #0x20
        pla                             ; Restore user S
        tcs
        pld
        plb
        ply
        plx
        pla
        rti

nmi_handler:
plt_monitor:
_legacy_plt_reboot:
        sei
        wai
        bra     plt_monitor

        .section cdata, rodata
sys_cpu:
        .byte   3                       ; 65C816
sys_cpu_feat:
        .byte   0x83                    ; 16-bit native features

        .section zdata, bss
ub:
udata:
        .space  512
need_resched:
        .space  1
neo_kern_masked:
        .space  1
sys_stubs:
        .space  16
