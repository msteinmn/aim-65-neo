; Weak stdio vfprintf/_vfnprintf redirectors for libc.a (overridden by libm.a)
        .rtmodel version,"1"
        .rtmodel codeModel,"large"
        .rtmodel dataModel,"large"
        .rtmodel core,"65816"

        .extern __vfprintf_int
        .extern __vfnprintf_int

        .section code
        .pubweak vfprintf
vfprintf:
        jmp     long:__vfprintf_int

        .pubweak _vfnprintf
_vfnprintf:
        jmp     long:__vfnprintf_int
