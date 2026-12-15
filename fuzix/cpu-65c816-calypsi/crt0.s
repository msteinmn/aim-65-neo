; Startup entry and hardware vectors for AIM-65 NEO Fuzix kernel (Calypsi 65C816)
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

        .section code, root, noreorder
        .public __program_root_section
        .public __program_start
        .public _start
        .pubweak __data_initialization_needed

__program_root_section:
__program_start:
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
        jsr     __initialize_sections

        sep     #0x20
        lda     #0x01
        sta     cpld_cfg1_shadow
        rep     #0x20
        jsr     fuzix_main
_halt:
        sei
        wai
        bra     _halt

        .public neo_hard_reset
neo_hard_reset:
        sei
        cld
        sep     #0x30
        lda     #0x7F
        sta     0xA80E                  ; Disable all VIA IRQs
        lda     #0x00
        sta     0xA000                  ; Re-enable Flash overlay at $E000-$FFFF
        sec
        xce                             ; 6502 emulation mode for Monitor reset
        jmp     (0xFFFC)

        .section native_vectors, root
        .word   plt_monitor             ; $FFE4 COP
        .word   unix_syscall_handler    ; $FFE6 BRK
        .word   plt_monitor             ; $FFE8 ABORT
        .word   nmi_handler             ; $FFEA NMI
        .word   0x0000                  ; $FFEC unused
        .word   interrupt_handler       ; $FFEE IRQ

        .section emu_vectors, root
        .word   0x0000                  ; $FFF0 unused
        .word   0x0000                  ; $FFF2 unused
        .word   plt_monitor             ; $FFF4 COP
        .word   0x0000                  ; $FFF6 unused
        .word   plt_monitor             ; $FFF8 ABORT
        .word   nmi_handler             ; $FFFA NMI
        .word   _start                  ; $FFFC RESET
        .word   interrupt_handler       ; $FFFE IRQ/BRK

        .section zdata, bss
        .public cpld_cfg1_shadow
cpld_cfg1_shadow:
        .space  1
