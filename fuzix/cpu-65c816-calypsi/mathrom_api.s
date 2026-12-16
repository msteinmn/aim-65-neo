; AIM-65 NEO Shared Math ROM (Bank $25) bindings for FUZIX Calypsi large-model C
; ABI (Calypsi 65816 --code-model=large --data-model=large):
;   arg1 (32-bit) -> A (lo), X (hi)
;   arg2 (32-bit) -> dp:.tiny(_Dp+0) (lo), dp:.tiny(_Dp+2) (hi)
;   ret  (32-bit) -> A (lo), X (hi)
;   ret  (16-bit) -> A
;
; Preemption-safe under FUZIX: $00:1000-$00:105E is saved/restored per process
; by tricks.s, and Teensy HW FPU trampolines run atomically under SEI/PLP.

              .rtmodel version,"1"
              .rtmodel codeModel,"large"
              .rtmodel dataModel,"large"
              .rtmodel core,"65816"

              .extern _Dp

; System Math Register Block ($00:1020-$00:105F)
MATH_REG_A_LO .equ 0x001020
MATH_REG_A_HI .equ 0x001022
MATH_REG_B_LO .equ 0x001024
MATH_REG_B_HI .equ 0x001026
MATH_REG_R_LO .equ 0x001028
MATH_REG_R_HI .equ 0x00102A
MATH_FPU_MODE .equ 0x00105F

; Bank $25 Shared Math ROM permanent JSL jump table
MATH_I32_NEG      .equ 0x250000
MATH_I32_MUL      .equ 0x250004
MATH_I32_DIVMOD   .equ 0x250008
MATH_I32_POW      .equ 0x25000C
MATH_I32_CMP      .equ 0x250010
MATH_I32_TO_F32   .equ 0x250014
MATH_F32_TO_I32   .equ 0x250018
MATH_F32_ADD      .equ 0x25001C
MATH_F32_SUB      .equ 0x250020
MATH_F32_MUL      .equ 0x250024
MATH_F32_DIV      .equ 0x250028
MATH_F32_CMP      .equ 0x25002C
MATH_F32_SQRT     .equ 0x250030
MATH_F32_POW_I    .equ 0x250034
MATH_F32_SIN      .equ 0x250038
MATH_F32_COS      .equ 0x25003C
MATH_F32_TAN      .equ 0x250040
MATH_F32_EXP      .equ 0x250044
MATH_F32_LOG      .equ 0x250048
MATH_F32_LOG10    .equ 0x25004C
MATH_F32_ATAN     .equ 0x250050
MATH_F32_ATAN2    .equ 0x250054
MATH_FPU_SET_MODE .equ 0x250058
MATH_FPU_GET_MODE .equ 0x25005C

              .section farcode

              .public neo_i32_neg, neo_i32_mul, neo_i32_div, neo_i32_mod
              .public neo_i32_pow, neo_i32_cmp
              .public neo_i32_to_f32, neo_f32_to_i32
              .public neo_faddf, neo_fsubf, neo_fmulf, neo_fdivf, neo_fcmpf
              .public neo_sqrtf, neo_fpowif
              .public neo_sinf, neo_cosf, neo_tanf
              .public neo_expf, neo_logf, neo_log10f
              .public neo_atanf, neo_atan2f
              .public neo_math_rom_available
              .public neo_fpu_available, neo_fpu_set_mode, neo_fpu_get_mode

M32_UNARY     .macro  vec
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              jsl     long:\vec
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              rtl
              .endm

M32_BINARY    .macro  vec
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny(_Dp+0)
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny(_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:\vec
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              rtl
              .endm

M32_CMP       .macro  vec
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny(_Dp+0)
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny(_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:\vec
              rtl
              .endm

neo_i32_neg:
              M32_UNARY MATH_I32_NEG

neo_i32_mul:
              M32_BINARY MATH_I32_MUL

neo_i32_div:
              M32_BINARY MATH_I32_DIVMOD

neo_i32_mod:
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny(_Dp+0)
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny(_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:MATH_I32_DIVMOD
              lda     long:MATH_REG_R_HI
              tax
              lda     long:MATH_REG_R_LO
              rtl

neo_i32_pow:
              M32_BINARY MATH_I32_POW

neo_i32_cmp:
              M32_CMP MATH_I32_CMP

neo_i32_to_f32:
              M32_UNARY MATH_I32_TO_F32

neo_f32_to_i32:
              M32_UNARY MATH_F32_TO_I32

neo_faddf:
              M32_BINARY MATH_F32_ADD

neo_fsubf:
              M32_BINARY MATH_F32_SUB

neo_fmulf:
              M32_BINARY MATH_F32_MUL

neo_fdivf:
              M32_BINARY MATH_F32_DIV

neo_fcmpf:
              M32_CMP MATH_F32_CMP

neo_sqrtf:
              M32_UNARY MATH_F32_SQRT

neo_fpowif:
              M32_BINARY MATH_F32_POW_I

neo_sinf:
              M32_UNARY MATH_F32_SIN

neo_cosf:
              M32_UNARY MATH_F32_COS

neo_tanf:
              M32_UNARY MATH_F32_TAN

neo_expf:
              M32_UNARY MATH_F32_EXP

neo_logf:
              M32_UNARY MATH_F32_LOG

neo_log10f:
              M32_UNARY MATH_F32_LOG10

neo_atanf:
              M32_UNARY MATH_F32_ATAN

neo_atan2f:
              M32_BINARY MATH_F32_ATAN2

; Return 1 if Bank $25 jump table has JMP ($4C) at slot 0 and slot 22, else 0
neo_math_rom_available:
              lda     long:0x250000
              and     ##0x00FF
              cmp     ##0x004C
              bne     _nmr_no
              lda     long:0x250058
              and     ##0x00FF
              cmp     ##0x004C
              bne     _nmr_no
              lda     ##0x0001
              rtl
_nmr_no:      lda     ##0x0000
              rtl

; Return 1 if Teensy 4.1 NE FPU signature ($00:A84E == 'T') is present, else 0
neo_fpu_available:
              lda     long:0x00A84E
              and     ##0x00FF
              cmp     ##0x0054
              beq     _nfpu_yes
              lda     ##0x0000
              rtl
_nfpu_yes:    lda     ##0x0001
              rtl

neo_fpu_set_mode:
              tay
              lda     long:0x250058
              and     ##0x00FF
              cmp     ##0x004C
              bne     _nfpu_sw_zero
              tya
              and     ##0x00FF
              jsl     long:MATH_FPU_SET_MODE
              and     ##0x00FF
              rtl

neo_fpu_get_mode:
              lda     long:0x25005C
              and     ##0x00FF
              cmp     ##0x004C
              bne     _nfpu_sw_zero
              jsl     long:MATH_FPU_GET_MODE
              and     ##0x00FF
              rtl

_nfpu_sw_zero:
              lda     ##0x0000
              rtl
