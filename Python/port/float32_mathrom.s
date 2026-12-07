; Calypsi _Float32Add/Sub/Mul/Div shims -> AIM-65 NEO Math_ROM.raw (Bank $25)
; ABI: LHS in A (lo) / X (hi), RHS in dp:.tiny _Dp (lo) / _Dp+2 (hi)
; Return: A (lo) / X (hi)

              .rtmodel codeModel,"large"
              .rtmodel dataModel,"large"
              .rtmodel core,"65816"

              .extern _Dp

MATH_REG_A_LO .equ 0x001020
MATH_REG_A_HI .equ 0x001022
MATH_REG_B_LO .equ 0x001024
MATH_REG_B_HI .equ 0x001026

MATH_F32_ADD  .equ 0x25001C
MATH_F32_SUB  .equ 0x250020
MATH_F32_MUL  .equ 0x250024
MATH_F32_DIV  .equ 0x250028

              .section farcode

              .public _Float32Add
_Float32Add:
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny _Dp
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny (_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:MATH_F32_ADD
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              rtl

              .public _Float32Sub
_Float32Sub:
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny _Dp
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny (_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:MATH_F32_SUB
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              rtl

              .public _Float32Mul
_Float32Mul:
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny _Dp
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny (_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:MATH_F32_MUL
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              rtl

              .public _Float32Div
_Float32Div:
              sta     long:MATH_REG_A_LO
              txa
              sta     long:MATH_REG_A_HI
              lda     dp:.tiny _Dp
              sta     long:MATH_REG_B_LO
              lda     dp:.tiny (_Dp+2)
              sta     long:MATH_REG_B_HI
              jsl     long:MATH_F32_DIV
              lda     long:MATH_REG_A_HI
              tax
              lda     long:MATH_REG_A_LO
              rtl

              .public neo_disable_irq
neo_disable_irq:
              php
              sei
              sep     #0x20
              pla
              rep     #0x20
              and     ##0x00FF
              rtl

              .public neo_enable_irq
neo_enable_irq:
              sep     #0x20
              pha
              plp
              rep     #0x20
              rtl
