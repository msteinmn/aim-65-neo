; =============================================================================
; AIM-65 NEO Teensy 4.1 NE Math Co-Processor MMIO Helpers ($00:A840-$00:A87F)
; Linked into math_opt.raw (math_trans_code) and dispatched from Bank $25
; trampolines whenever MATH_FPU_MODE ($00:105F) != 0.
;
; Entry contract (from Bank $25 trampoline):
;   - Native Mode (E=0), 16-bit A/X/Y (M=0, X=0), binary mode (D=0)
;   - DPR = $1000 (MATH_REG_A=$20, B=$24, R=$28)
;   - A (low byte) = FPU_CMD opcode (0..21)
; =============================================================================

              .section math_trans_code

              .public teensy_unary_op, teensy_binary_op
              .public teensy_divmod_op, teensy_cmp_op

FPU_A_LO:     .equlab 0x00A840
FPU_A_HI:     .equlab 0x00A842
FPU_B_LO:     .equlab 0x00A844
FPU_B_HI:     .equlab 0x00A846
FPU_R_LO:     .equlab 0x00A848
FPU_R_HI:     .equlab 0x00A84A
FPU_CMD:      .equlab 0x00A84C
FPU_STAT:     .equlab 0x00A84D

teensy_binary_op:
              tax
              lda     dp:0x24
              sta     long:FPU_B_LO
              lda     dp:0x26
              sta     long:FPU_B_HI
              txa
              ; fall through to teensy_unary_op

teensy_unary_op:
              tax
              lda     dp:0x20
              sta     long:FPU_A_LO
              lda     dp:0x22
              sta     long:FPU_A_HI
              txa
              sep     #0x20
              sta     long:FPU_CMD
_tfpu_wait:
              lda     long:FPU_STAT
              bmi     _tfpu_wait
              rep     #0x20
              lda     long:FPU_A_LO
              sta     dp:0x20
              lda     long:FPU_A_HI
              sta     dp:0x22
              rts

teensy_divmod_op:
              jsr     .word0 teensy_binary_op
              lda     long:FPU_R_LO
              sta     dp:0x28
              lda     long:FPU_R_HI
              sta     dp:0x2A
              rts

teensy_cmp_op:
              jsr     .word0 teensy_binary_op
              lda     long:FPU_R_LO
              rts
