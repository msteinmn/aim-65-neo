; Low-level 65C816 CPU helpers, udata block, and interrupt stubs (Calypsi ABI)
        .public __hard_di
        .public __hard_ei
        .public __hard_irqrestore
        .public brk_limit
        .public doexec
        .public set_cpu_type
        .public sys_cpu
        .public sys_cpu_feat
        .public sys_stubs
        .public program_vectors
        .public plt_monitor
        .public plt_reboot
        .public need_resched
        .public plt_interrupt_all
        .public interrupt_handler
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

        .section code, text

__hard_di:
        sep     #0x20
        lda     #0x00
        xba
        php
        pla
        rep     #0x20
        sei
        rts

__hard_ei:
        cli
        rts

__hard_irqrestore:
        and     ##0x0004
        bne     _irq_keep_off
        cli
        rts
_irq_keep_off:
        sei
        rts

brk_limit:
        lda     ramtop
        sec
        sbc     ##0x0200
        rts

doexec:
        sei
        pha                             ; save user entry PC
        jsr     neo_reloc_user
        ply                             ; Y = user entry PC
        lda     udata+26                ; udata.u_isp -> X ([argc, argv, envp...])
        tax
        lda     ##0x0FFF                ; Isolated user hardware stack ($0700..$0FFF)
        tcs
        lda     ##0x0600                ; Isolated user Direct Page ($0600..$06FF)
        tcd
        sep     #0x20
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

interrupt_handler:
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
        cmp     ##0x0400                ; Already on KernelStack ($0200..$03FF)?
        bcc     _irq_on_kstack
        tax                             ; X = saved user S
        lda     ##0x03FF                ; Switch to KernelStack
        tcs
        phx                             ; Save user S on KernelStack
        jsr     neo_irq_dispatch
        pla                             ; Restore user S
        tcs
        bra     _irq_done
_irq_on_kstack:
        ldx     ##30
_irq_save_dp:
        lda     _Dp,x
        pha
        dex
        dex
        bpl     _irq_save_dp
        lda     _Vfp
        pha
        jsr     neo_irq_dispatch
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
_irq_done:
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
        jsr     neo_syscall_dispatch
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
plt_reboot:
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
sys_stubs:
        .space  16
