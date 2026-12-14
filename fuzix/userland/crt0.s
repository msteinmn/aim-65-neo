        .rtmodel cstartup,"fuzix_user"
        .rtmodel version,"1"

        .extern main
        .extern _exit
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
        lda     abs:0,x                 ; A = argc (DBR:X in user bank)
        pha
        lda     abs:2,x                 ; argv (DBR:X+2 in user bank)
        sta     dp:.tiny _Dp            ; 2nd C arg = argv
        pla                             ; 1st C arg = argc
        jsr     main
        jsr     _exit
_halt:
        wai
        bra     _halt
