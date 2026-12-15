; FUZIX 0.5 userland C runtime startup for Calypsi 65C816 (--code-model=large --data-model=large)
        .rtmodel cstartup,"fuzix_libc"
        .rtmodel version,"1"

        .extern main
        .extern __stdio_init_vars
        .extern exit
        .extern _Dp

        .section entry, root, noreorder
        .public __program_root_section
        .public __program_start
        .public _start
        .pubweak __data_initialization_needed

__program_root_section:
__program_start:
_start:
__data_initialization_needed:
        ; On entry: DBR = PBR = user bank, X = u_isp ([argc, argv16, envp16...])
        lda     abs:0,x                 ; argc
        sta     dp:.tiny (_Dp+8)        ; save argc
        lda     abs:2,x                 ; argv16 (16-bit ptr in DBR)
        sta     dp:.tiny (_Dp+10)       ; save argv16
        txa
        clc
        adc     ##4                     ; X+4 = envp16 (16-bit ptr in DBR)
        sta     dp:.tiny (_Dp+12)       ; save envp16

        phb
        sep     #0x20
        pla
        rep     #0x20
        and     ##0x00FF
        sta     dp:.tiny (_Dp+14)       ; save user bank (16-bit)

        ; Widen argv16 -> __far_argv (up to 63 entries + NULL)
        ldy     dp:.tiny (_Dp+10)       ; Y = src argv16
        ldx     ##0                     ; X = byte offset into __far_argv
_widen_argv:
        cpx     ##252
        bcs     _widen_argv_end
        lda     abs:0,y
        beq     _widen_argv_end
        sta     long:__far_argv,x
        lda     dp:.tiny (_Dp+14)
        sta     long:__far_argv+2,x
        iny
        iny
        inx
        inx
        inx
        inx
        bra     _widen_argv
_widen_argv_end:
        lda     ##0
        sta     long:__far_argv,x
        sta     long:__far_argv+2,x

        ; Widen envp16 -> __far_envp (up to 63 entries + NULL)
        ldy     dp:.tiny (_Dp+12)       ; Y = src envp16
        ldx     ##0                     ; X = byte offset into __far_envp
_widen_envp:
        cpx     ##252
        bcs     _widen_envp_end
        lda     abs:0,y
        beq     _widen_envp_end
        sta     long:__far_envp,x
        lda     dp:.tiny (_Dp+14)
        sta     long:__far_envp+2,x
        iny
        iny
        inx
        inx
        inx
        inx
        bra     _widen_envp
_widen_envp_end:
        lda     ##0
        sta     long:__far_envp,x
        sta     long:__far_envp+2,x

        ; environ = (char **)__far_envp (32-bit far ptr)
        lda     ##.word0(__far_envp)
        sta     long:environ
        lda     dp:.tiny (_Dp+14)
        sta     long:environ+2

        jsl     __stdio_init_vars

        ; main(argc in A, argv in _Dp+0..3)
        lda     ##.word0(__far_argv)
        sta     dp:.tiny _Dp
        lda     dp:.tiny (_Dp+14)
        sta     dp:.tiny (_Dp+2)
        lda     dp:.tiny (_Dp+8)
        jsl     main
        jsl     exit                    ; flushes stdio and calls _exit
_halt:
        wai
        bra     _halt


        .section zdata, bss
        .public environ
environ:
        .space  4
__far_argv:
        .space  256
__far_envp:
        .space  256
