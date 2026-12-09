#include "macros.h"
#include "math_syms.inc"

              .section libcode
              .extern _Dp

              .public neo_i32_neg, neo_i32_mul, neo_i32_div, neo_i32_mod
              .public neo_i32_pow, neo_i32_cmp
              .public neo_i32_to_f32, neo_f32_to_i32
              .public neo_faddf, neo_fsubf, neo_fmulf, neo_fdivf, neo_fcmpf
              .public neo_sqrtf, neo_fpowif
              .public neo_sinf, neo_cosf, neo_tanf
              .public neo_expf, neo_logf, neo_log10f
              .public neo_atanf, neo_atan2f
              .public neo_fpu_available, neo_fpu_set_mode, neo_fpu_get_mode

; Helper macros matching Calypsi 65816 large-model 32-bit ABI:
;   arg1 -> A (lo), X (hi)
;   arg2 -> dp:.tiny(_Dp+0) (lo), dp:.tiny(_Dp+2) (hi)
;   ret32 -> A (lo), X (hi)
;   ret16 -> A

M32_UNARY     .macro  vec
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              jsl     long:\vec
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              return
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
              return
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
              return
              .endm

; --- 32-bit signed integer routines ---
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
              return

neo_i32_pow:
              M32_BINARY MATH_I32_POW

neo_i32_cmp:
              M32_CMP MATH_I32_CMP

; --- IEEE-754 conversions & core arithmetic ---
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

; --- Roots, powers & transcendentals ---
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

neo_fpu_available:
              lda     long:0x00A84E
              and     ##0x00ff
              cmp     ##0x0054
              beq     _neo_fpu_yes
              lda     ##0x0000
              return
_neo_fpu_yes: lda     ##0x0001
              return

neo_fpu_set_mode:
              jsl     long:MATH_FPU_SET_MODE
              return

neo_fpu_get_mode:
              jsl     long:MATH_FPU_GET_MODE
              return
