; Weak stdio vfscanf redirector for libc.a (overridden by libm.a)
        .rtmodel version,"1"
        .rtmodel codeModel,"large"
        .rtmodel dataModel,"large"
        .rtmodel core,"65816"

        .extern __vfscanf_int

        .section code
        .pubweak vfscanf
vfscanf:
        jmp     long:__vfscanf_int
