; Startup entry, Bank 0 vector/reset trampolines, and Bank $27 XIP startup (Calypsi 65C816)
        .rtmodel cstartup,"neo_fuzix"
        .rtmodel version,"1"

        .section stack
        .section data_init_table

        .extern _DirectPageStart
        .extern _Dp, _Vfp
        .extern __initialize_sections
        .extern fuzix_main
        .extern interrupt_handler
        .extern nmi_handler
        .extern unix_syscall_handler
        .extern plt_monitor

; Bank 0 trampolines: 65C816 hardware vectors force PBR=$00, so each vector
; jumps via 24-bit JML into Bank $27 XIP without disturbing registers or stack.
        .section bank0_tramp, root, noreorder
        .public __program_root_section
        .public __program_start
        .public _b0_reset
__program_root_section:
__program_start:
_b0_reset:
        jmp     long:_start
_b0_irq:
        jmp     long:interrupt_handler
_b0_syscall:
        jmp     long:unix_syscall_handler
_b0_nmi:
        jmp     long:nmi_handler
_b0_monitor:
        jmp     long:plt_monitor
_b0_hard_reset:
        sei
        cld
        sep     #0x30
        lda     #0x00
        pha
        plb                             ; Ensure DBR=$00 before MMIO writes
        lda     #0x7F
        sta     0xA80E                  ; Disable all VIA IRQs
        sta     0xA80D                  ; Clear all pending VIA IFR flags
        ldx     #0x00                   ; Bounded drain (<=256 reads) of CH9350 IRQ4B
_b0_kbd_drain:
        lda     0xA080
        cmp     #0xFF
        beq     _b0_kbd_done
        dex
        bne     _b0_kbd_drain
_b0_kbd_done:
        lda     #0x00
        sta     0xA000                  ; Re-enable Flash overlay at $E000-$FFFF
        sec
        xce                             ; 6502 emulation mode for Monitor reset
        jmp     (0xFFFC)

        .section compactcode, text
        .public _start
        .pubweak __data_initialization_needed

_start:
        sei
        cld
        clc
        xce
        rep     #0x38

        lda     ##(.sectionEnd stack - 1)
        tcs
        lda     ##_DirectPageStart
        tcd
        stz     dp:.tiny _Vfp

        sep     #0x20
        lda     #0x00
        pha
        plb
        lda     #0x01
        sta     0xA000                  ; Disable Flash above $E000 (enable Bank 0 RAM)
        rep     #0x20

__data_initialization_needed:
        lda     ##.word2 (.sectionEnd data_init_table)
        sta     dp:.tiny (_Dp+6)
        lda     ##.word0 (.sectionEnd data_init_table)
        sta     dp:.tiny (_Dp+4)
        lda     ##.word2 (.sectionStart data_init_table)
        sta     dp:.tiny (_Dp+2)
        lda     ##.word0 (.sectionStart data_init_table)
        sta     dp:.tiny (_Dp+0)
        jsr     .kbank __initialize_sections

        sep     #0x20
        lda     #0x01
        sta     cpld_cfg1_shadow
        rep     #0x20
        jsr     .kbank fuzix_main
_halt:
        sei
        wai
        bra     _halt

        .public neo_hard_reset
neo_hard_reset:
        jmp     long:_b0_hard_reset

        .section native_vectors, root
        .word   _b0_monitor             ; $FFE4 COP
        .word   _b0_syscall             ; $FFE6 BRK
        .word   _b0_monitor             ; $FFE8 ABORT
        .word   _b0_nmi                 ; $FFEA NMI
        .word   0x0000                  ; $FFEC unused
        .word   _b0_irq                 ; $FFEE IRQ

        .section emu_vectors, root
        .word   0x0000                  ; $FFF0 unused
        .word   0x0000                  ; $FFF2 unused
        .word   _b0_monitor             ; $FFF4 COP
        .word   0x0000                  ; $FFF6 unused
        .word   _b0_monitor             ; $FFF8 ABORT
        .word   _b0_nmi                 ; $FFFA NMI
        .word   _b0_reset               ; $FFFC RESET
        .word   _b0_irq                 ; $FFFE IRQ/BRK

        .section zdata, bss
        .public cpld_cfg1_shadow
cpld_cfg1_shadow:
        .space  1
