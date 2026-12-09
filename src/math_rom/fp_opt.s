; =============================================================================
; AIM-65 NEO Shared Math ROM — Hand-Tuned 65C816 FP Primitives ($25:1000-$1FFF)
;
; ABI Contract (Entry & Exit):
;   Mode : Native 65C816 (E=0, M=0, X=0, D=0), PBR=$25, DPR=$1000
;   Args : A32 = DP+$20/$22 ($00:1020..$00:1023)
;          B32 = DP+$24/$26 ($00:1024..$00:1027)
;   Ret  : A32 = DP+$20/$22
;   Must Preserve: DP_C32 ($2C/$2E), DP_D32 ($30/$32), DP_NEG ($0A), DBR, Stack
;   Exit : RTS (16-bit intra-bank return inside Bank $25)
; =============================================================================

; Direct Page scratch offsets ($00:1000 + off) matching src/cmd/fort/cg_num32.h
DP_T0:        .equlab 0x00
DP_T1:        .equlab 0x02
DP_T2:        .equlab 0x04
DP_T3:        .equlab 0x06
DP_NEG:       .equlab 0x0A   ; PRESERVED

DP_A32_LO:    .equlab 0x20
DP_A32_LO_HI: .equlab 0x21
DP_A32_HI:    .equlab 0x22
DP_B32_LO:    .equlab 0x24
DP_B32_LO_HI: .equlab 0x25
DP_B32_HI:    .equlab 0x26
DP_R32_LO:    .equlab 0x28
DP_R32_HI:    .equlab 0x2A
DP_C32_LO:    .equlab 0x2C   ; PRESERVED
DP_C32_HI:    .equlab 0x2E   ; PRESERVED
DP_D32_LO:    .equlab 0x30   ; PRESERVED
DP_D32_HI:    .equlab 0x32   ; PRESERVED

DP_FSGN:      .equlab 0x34
DP_FSGN_A:    .equlab 0x36
DP_FSGN_B:    .equlab 0x38
DP_FEXP_A:    .equlab 0x3A
DP_FEXP_B:    .equlab 0x3C
DP_FMAN_AL:   .equlab 0x3E
DP_FMAN_AH:   .equlab 0x40
DP_FMAN_BL:   .equlab 0x42
DP_FMAN_BH:   .equlab 0x44

; 6-byte product accumulator (bytes 1..5 of 48-bit product + guard byte 0)
PROD0:        .equlab 0x46   ; bytes 1..2 (weight 2^8)
PROD1:        .equlab 0x47   ; bytes 2..3 (weight 2^16)
PROD2:        .equlab 0x48   ; bytes 3..4 (weight 2^24)
PROD3:        .equlab 0x49   ; bytes 4..5 (weight 2^32)
PROD4:        .equlab 0x4A   ; byte 5 + guard byte (weight 2^40)

; Aliases for opt_fmul scratch (all inside allowed scratch DP slots)
M_A0:         .equlab 0x00   ; 2 * a0 (0..510 even)
M_A1:         .equlab 0x02   ; 2 * a1 (0..510 even)
M_A2:         .equlab 0x04   ; 2 * a2 (256..510 even)
M_V:          .equlab 0x06   ; 2 * b_i (0..510 even)
M_VINV:       .equlab 0x36   ; 510 - 2 * b_i (0..510 even)

; Clean 9-instruction exact 8x8 multiply: A = u * v (A already holds 2*u)
QMUL          .macro  u_dp
              clc
              adc     dp:M_V            ; A = 2*(u + v) <= 1020 (Carry = 0!)
              tax
              lda     dp:\u_dp
              adc     dp:M_VINV         ; A = 2*(u - v + 255) in 0..1020
              tay
              lda     abs:.word0 QSQR_SUM,x
              sec
              sbc     abs:.word0 QSQR_DIFF,y
              .endm

; -----------------------------------------------------------------------------
; $25:1000 — 16-byte Dispatch Header (0x0000 = fallback to cg_num32.c)
; -----------------------------------------------------------------------------
              .extern opt_fsqrt, opt_fsin, opt_fcos, opt_ftan, opt_fexp, opt_flog, opt_fatan

                            .extern teensy_unary_op, teensy_binary_op, teensy_divmod_op, teensy_cmp_op
              .section math_opt_hdr
              .public math_opt_header
math_opt_header:
              .word   .word0 opt_fadd   ; +$00: opt_fadd  (Phase 4C)
              .word   .word0 opt_fsub   ; +$02: opt_fsub  (Phase 4C)
              .word   .word0 opt_fmul   ; +$04: opt_fmul  (Phase 4B)
              .word   .word0 opt_fdiv   ; +$06: opt_fdiv  (Phase 4D)
              .word   .word0 opt_fsqrt  ; +$08: opt_fsqrt (Phase 5B)
              .word   .word0 opt_fsin   ; +$0A: opt_fsin  (Phase 5C)
              .word   .word0 opt_fcos   ; +$0C: opt_fcos  (Phase 5C)
              .word   .word0 opt_ftan   ; +$0E: opt_ftan  (Phase 5C)
              .word   .word0 opt_fexp   ; +$10: opt_fexp  (Phase 5D)
              .word   .word0 opt_flog   ; +$12: opt_flog  (Phase 5E)
              .word   .word0 opt_fatan  ; +$14: opt_fatan (Phase 5F)
              .word   .word0 teensy_unary_op  ; +$14: teensy_unary_op (Phase 5F)
              .word   .word0 teensy_binary_op  ; +$14: teensy_binary_op (Phase 5F)
              .word   .word0 teensy_divmod_op  ; +$14: teensy_divmod_op (Phase 5F)
              .word   .word0 teensy_cmp_op  ; +$14: teensy_cmp_op (Phase 5F)
              .word   0

              .section math_opt_code
              .public opt_fmul, opt_fadd, opt_fsub, opt_fdiv

; =============================================================================
; opt_fmul: IEEE-754 Single-Precision Multiply (A32 * B32 -> A32)
; =============================================================================
opt_fmul:
              ; Result sign bit ($0000 or $8000)
              lda     dp:DP_A32_HI
              eor     dp:DP_B32_HI
              and     ##0x8000
              sta     dp:DP_FSGN

              ; Extract expA (bits 30..23); flush zero/subnormal to signed zero (FTZ)
              lda     dp:DP_A32_HI
              asl     a
              xba
              and     ##0x00FF
              beq     fmul_chk_a_zero
              cmp     ##255
              beq     fmul_a_special
              sta     dp:DP_FEXP_A

              ; Extract expB (bits 30..23); flush zero/subnormal to signed zero (FTZ)
              lda     dp:DP_B32_HI
              asl     a
              xba
              and     ##0x00FF
              beq     fmul_ret_zero
              cmp     ##255
              beq     fmul_b_special

              ; Unbiased combined exponent: exp = expA + expB - 127
              clc
              adc     dp:DP_FEXP_A
              sec
              sbc     ##127
              bmi     fmul_ret_zero     ; exp < 0 => even exp+1 <= 0 (underflow)
              sta     dp:DP_FEXP_A

              ; Power-of-two fast path: if B mantissa == 0 (e.g. 0.5, 1.0, 2.0)
              lda     dp:DP_B32_LO
              bne     fmul_general
              lda     dp:DP_B32_HI
              and     ##0x007F
              bne     fmul_general
              lda     dp:DP_FEXP_A
              beq     fmul_ret_zero
              cmp     ##255
              bcs     fmul_ret_inf
              xba
              lsr     a
              ora     dp:DP_FSGN
              sta     dp:DP_T0
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              rts

fmul_ret_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              sta     dp:DP_A32_HI
              rts

fmul_ret_inf:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              ora     ##0x7F80
              sta     dp:DP_A32_HI
              rts

fmul_ret_nan:
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

fmul_chk_a_zero:
              ; A is 0: if B is Inf/NaN -> qNaN, else signed zero
              lda     dp:DP_B32_HI
              and     ##0x7F80
              cmp     ##0x7F80
              beq     fmul_ret_nan
              bra     fmul_ret_zero

fmul_a_special:
              ; A is Inf/NaN: NaN -> qNaN; Inf * 0 -> qNaN; Inf * NaN -> qNaN; else +/-Inf
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_A32_LO
              bne     fmul_ret_nan
              lda     dp:DP_B32_HI
              and     ##0x7F80
              beq     fmul_ret_nan
              cmp     ##0x7F80
              bne     fmul_ret_inf
fmul_b_special:
              lda     dp:DP_B32_HI
              and     ##0x007F
              ora     dp:DP_B32_LO
              bne     fmul_ret_nan
              bra     fmul_ret_inf

fmul_general:
              ; Switch DBR -> $25 (PBR) for fast 16-bit absolute table reads
              phb
              phk
              plb

              ; Clear 6-byte product accumulator (PROD0..PROD5)
              stz     dp:PROD0
              stz     dp:PROD2
              stz     dp:PROD4

              ; Pre-extract A mantissa limbs doubled for word table indexing
              lda     dp:DP_A32_LO
              and     ##0x00FF
              asl     a
              sta     dp:M_A0

              lda     dp:DP_A32_LO_HI
              and     ##0x00FF
              asl     a
              sta     dp:M_A1

              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     ##0x0080
              asl     a
              sta     dp:M_A2

              ; ---- Block B0 (skip entirely if b0 == 0) ----
              lda     dp:DP_B32_LO
              and     ##0x00FF
              beq     fmul_b0_done
              asl     a
              sta     dp:M_V
              eor     ##0xFFFF
              sec
              adc     ##510
              sta     dp:M_VINV

              ; a1 * b0 -> PROD0 (weight 2^8; PROD0 was 0)
              lda     dp:M_A1
              beq     fmul_b0_a2
              QMUL    M_A1
              sta     dp:PROD0

fmul_b0_a2:
              ; a2 * b0 -> PROD1 (weight 2^16; max 0xFE01 + 0x00FE = 0xFEFF, no carry)
              lda     dp:M_A2
              QMUL    M_A2
              clc
              adc     dp:PROD1
              sta     dp:PROD1

fmul_b0_done:
              ; ---- Block B1 (skip entirely if b1 == 0) ----
              lda     dp:DP_B32_LO_HI
              and     ##0x00FF
              beq     fmul_b1_done
              asl     a
              sta     dp:M_V
              eor     ##0xFFFF
              sec
              adc     ##510
              sta     dp:M_VINV

              ; a0 * b1 -> PROD0 (weight 2^8; carry propagates via 16-bit inc PROD2)
              lda     dp:M_A0
              beq     fmul_b1_a1
              QMUL    M_A0
              clc
              adc     dp:PROD0
              sta     dp:PROD0
              bcc     fmul_b1_a1
              inc     dp:PROD2

fmul_b1_a1:
              ; a1 * b1 -> PROD1 (weight 2^16)
              lda     dp:M_A1
              beq     fmul_b1_a2
              QMUL    M_A1
              clc
              adc     dp:PROD1
              sta     dp:PROD1
              bcc     fmul_b1_a2
              inc     dp:PROD3

fmul_b1_a2:
              ; a2 * b1 -> PROD2 (weight 2^24)
              lda     dp:M_A2
              QMUL    M_A2
              clc
              adc     dp:PROD2
              sta     dp:PROD2
              bcc     fmul_b1_done
              inc     dp:PROD4

fmul_b1_done:
              ; ---- Block B2 (b2 >= $80, always runs) ----
              lda     dp:DP_B32_HI
              and     ##0x007F
              ora     ##0x0080
              asl     a
              sta     dp:M_V
              eor     ##0xFFFF
              sec
              adc     ##510
              sta     dp:M_VINV

              ; a0 * b2 -> PROD1 (weight 2^16)
              lda     dp:M_A0
              beq     fmul_b2_a1
              QMUL    M_A0
              clc
              adc     dp:PROD1
              sta     dp:PROD1
              bcc     fmul_b2_a1
              inc     dp:PROD3

fmul_b2_a1:
              ; a1 * b2 -> PROD2 (weight 2^24)
              lda     dp:M_A1
              beq     fmul_b2_a2
              QMUL    M_A1
              clc
              adc     dp:PROD2
              sta     dp:PROD2
              bcc     fmul_b2_a2
              inc     dp:PROD4

fmul_b2_a2:
              ; a2 * b2 -> PROD3 (weight 2^32; max sum <= 0xFFFF, no carry)
              lda     dp:M_A2
              QMUL    M_A2
              clc
              adc     dp:PROD3
              sta     dp:PROD3

              ; Restore caller DBR before normalization/pack exits
              plb

              ; ---- Normalize 48-bit product ----
              ; Bit 15 of PROD3 is bit 47 of product (product >= 2.0)
              lda     dp:PROD3
              bmi     fmul_ge2
              ; Bit 46 == 1: shift bytes 1..5 left 1 bit -> mantissa in PROD2..4, round in PROD0.15
              asl     dp:PROD0
              rol     dp:PROD2
              rol     dp:PROD4
              bra     fmul_round

fmul_ge2:
              inc     dp:DP_FEXP_A

fmul_round:
              ; Round-to-nearest using round bit at bit 15 of PROD0
              lda     dp:PROD0
              bpl     fmul_pack
              inc     dp:PROD2
              bne     fmul_pack
              inc     dp:PROD4
              lda     dp:PROD4
              and     ##0x0100
              beq     fmul_pack
              ; Mantissa overflowed 0xFFFFFF -> 0x1000000: set 0x800000 & exp++
              lda     ##0x0080
              sta     dp:PROD4
              inc     dp:DP_FEXP_A

fmul_pack:
              lda     dp:DP_FEXP_A
              beq     fmul_pack_zero
              cmp     ##255
              bcs     fmul_pack_inf
              xba
              lsr     a
              ora     dp:DP_FSGN
              sta     dp:DP_T0
              lda     dp:PROD2
              sta     dp:DP_A32_LO
              lda     dp:PROD4
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              rts

fmul_pack_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              sta     dp:DP_A32_HI
              rts

fmul_pack_inf:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              ora     ##0x7F80
              sta     dp:DP_A32_HI
              rts


; =============================================================================
; opt_fsub / opt_fadd: IEEE-754 Single-Precision Sub & Add (A32 +/- B32 -> A32)
; Contiguous 48-bit scratch buffers inside allowed DP scratch ($34..$4C):
;   A_RND ($3C/$3D) : A_ML ($3E/$3F) : A_MH ($40/$41)
;   B_RND ($42/$43) : B_ML ($44/$45) : B_MH ($46/$47)
; Preserves: DP_NEG ($0A), DP_C32 ($2C/$2E), DP_D32 ($30/$32), DBR, Stack
; =============================================================================
FA_EXP_A:     .equlab 0x36
FA_EXP_B:     .equlab 0x38
A_RND:        .equlab 0x3C
A_RND_HI:     .equlab 0x3D
A_ML:         .equlab 0x3E
A_ML_HI:      .equlab 0x3F
A_MH:         .equlab 0x40
B_RND:        .equlab 0x42
B_RND_HI:     .equlab 0x43
B_ML:         .equlab 0x44
B_ML_HI:      .equlab 0x45
B_MH:         .equlab 0x46

opt_fsub:
              lda     dp:DP_B32_HI
              eor     ##0x8000
              sta     dp:DP_B32_HI
              ; fall through into opt_fadd

opt_fadd:
              ; Extract expA (bits 30..23)
              lda     dp:DP_A32_HI
              asl     a
              xba
              and     ##0x00FF
              beq     fadd_a_zero
              cmp     ##255
              beq     fadd_a_special
              sta     dp:FA_EXP_A

              ; Extract expB (bits 30..23)
              lda     dp:DP_B32_HI
              asl     a
              xba
              and     ##0x00FF
              beq     fadd_ret_a        ; B == 0 -> return A unchanged
              cmp     ##255
              beq     fadd_ret_b        ; finite + Inf/NaN -> B
              sta     dp:FA_EXP_B

              ; Compute diff = expA - expB; ensure A has dominant exponent
              sec
              lda     dp:FA_EXP_A
              sbc     dp:FA_EXP_B
              bcs     fadd_no_swap

              ; expA < expB: diff = expB - expA
              eor     ##0xFFFF
              inc     a
              cmp     ##25
              bcs     fadd_ret_b        ; A negligible -> return B
              tay                       ; Y = diff (1..24)

              ; Swap A32 <-> B32 and adopt expB as dominant exponent
              lda     dp:FA_EXP_B
              sta     dp:FA_EXP_A
              lda     dp:DP_A32_LO
              ldx     dp:DP_B32_LO
              stx     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              ldx     dp:DP_B32_HI
              stx     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              bra     fadd_unpack

fadd_a_zero:
              ; A is zero: if B is also zero, -0.0 + -0.0 = -0.0 else +0.0
              lda     dp:DP_B32_HI
              and     ##0x7F80
              bne     fadd_ret_b
              stz     dp:DP_A32_LO
              lda     dp:DP_A32_HI
              and     dp:DP_B32_HI
              and     ##0x8000
              sta     dp:DP_A32_HI
              rts

fadd_a_special:
              ; A is Inf/NaN: NaN -> A; Inf + finite -> A; Inf + NaN -> B; Inf - Inf -> qNaN
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_A32_LO
              bne     fadd_ret_a
              lda     dp:DP_B32_HI
              and     ##0x7F80
              cmp     ##0x7F80
              bne     fadd_ret_a
              lda     dp:DP_B32_HI
              and     ##0x007F
              ora     dp:DP_B32_LO
              bne     fadd_ret_b
              lda     dp:DP_A32_HI
              eor     dp:DP_B32_HI
              bpl     fadd_ret_a
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

fadd_ret_b:
              lda     dp:DP_B32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_B32_HI
              sta     dp:DP_A32_HI
fadd_ret_a:
              rts

fadd_no_swap:
              cmp     ##25
              bcs     fadd_ret_a        ; B negligible -> return A
              tay                       ; Y = diff (0..24)

fadd_unpack:
              ; Unpack 24-bit mantissas with implicit leading 1
              lda     dp:DP_A32_LO
              sta     dp:A_ML
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     ##0x0080
              sta     dp:A_MH

              lda     dp:DP_B32_LO
              sta     dp:B_ML
              lda     dp:DP_B32_HI
              and     ##0x007F
              ora     ##0x0080
              sta     dp:B_MH
              stz     dp:B_RND

              ; ---- Byte-granular right alignment of B_MH:B_ML:B_RND by Y (0..24) ----
              tya
              beq     fadd_align_done
              cmp     ##16
              bcc     fadd_chk8
              sec
              sbc     ##16
              tax
              lda     dp:B_ML
              sta     dp:B_RND
              lda     dp:B_MH
              sta     dp:B_ML
              stz     dp:B_MH
              txa
              beq     fadd_align_done

fadd_chk8:
              cmp     ##8
              bcc     fadd_rem_bits
              sec
              sbc     ##8
              tax
              lda     dp:B_RND_HI       ; ($43,$44) -> ($42,$43)
              sta     dp:B_RND
              lda     dp:B_ML_HI        ; ($45,$46) -> ($44,$45)
              sta     dp:B_ML
              stz     dp:B_MH           ; ($46,$47) = 0
              txa
              beq     fadd_align_done

fadd_rem_bits:
              ; Remaining 1..7 right shifts via PBR jump table (DBR untouched)
              asl     a
              tax
              jmp     (abs:.word0 fadd_rshift_tbl,x)

fadd_rshift_7:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND
fadd_rshift_6:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND
fadd_rshift_5:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND
fadd_rshift_4:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND
fadd_rshift_3:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND
fadd_rshift_2:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND
fadd_rshift_1:
              lsr     dp:B_MH
              ror     dp:B_ML
              ror     dp:B_RND

fadd_align_done:
              ; Result sign = sign(A); branch to sub if sign(A) != sign(B)
              lda     dp:DP_A32_HI
              and     ##0x8000
              sta     dp:DP_FSGN
              eor     dp:DP_B32_HI
              bmi     fadd_do_sub

              ; ---- Same-sign addition: A_MH:A_ML += B_MH:B_ML ----
              clc
              lda     dp:A_ML
              adc     dp:B_ML
              sta     dp:A_ML
              lda     dp:A_MH
              adc     dp:B_MH
              sta     dp:A_MH
              cmp     ##0x0100
              bcc     fadd_add_round
              ; 24-bit carry-out: shift right 1 into B_RND and increment exponent
              lsr     dp:A_MH
              ror     dp:A_ML
              ror     dp:B_RND
              inc     dp:FA_EXP_A

fadd_add_round:
              lda     dp:B_RND

fadd_round_check:
              ; Shared round-to-nearest (A holds B_RND for add or A_RND for sub)
              bpl     fadd_pack
              inc     dp:A_ML
              bne     fadd_pack
              inc     dp:A_MH
              lda     dp:A_MH
              cmp     ##0x0100
              bcc     fadd_pack
              lda     ##0x0080
              sta     dp:A_MH
              inc     dp:FA_EXP_A

fadd_pack:
              lda     dp:FA_EXP_A
              beq     fadd_pack_zero
              bmi     fadd_pack_zero
              cmp     ##255
              bcs     fadd_pack_inf
              xba
              lsr     a
              ora     dp:DP_FSGN
              sta     dp:DP_T0
              lda     dp:A_ML
              sta     dp:DP_A32_LO
              lda     dp:A_MH
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              rts

fadd_pack_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              sta     dp:DP_A32_HI
              rts

fadd_pack_inf:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              ora     ##0x7F80
              sta     dp:DP_A32_HI
              rts

              ; ---- Opposite-sign subtraction: (A_MH:A_ML:0) - (B_MH:B_ML:B_RND) ----
fadd_do_sub:
              sec
              lda     ##0
              sbc     dp:B_RND
              sta     dp:A_RND
              lda     dp:A_ML
              sbc     dp:B_ML
              sta     dp:A_ML
              lda     dp:A_MH
              sbc     dp:B_MH
              sta     dp:A_MH
              bcs     fsub_norm

              ; Borrow (A < B): only happens when diff == 0 (so A_RND == 0)
              lda     dp:DP_FSGN
              eor     ##0x8000
              sta     dp:DP_FSGN
              sec
              lda     ##0
              sbc     dp:A_ML
              sta     dp:A_ML
              lda     ##0
              sbc     dp:A_MH
              sta     dp:A_MH

fsub_norm:
              ; Fast check: already normalized?
              lda     dp:A_MH
              bit     ##0x0080
              bne     fsub_to_round
              cmp     ##0
              bne     fsub_norm_bits

              ; A_MH == 0: check exact zero
              lda     dp:A_ML
              bne     fsub_chk16
              lda     dp:A_RND
              beq     fsub_ret_zero

fsub_chk16:
              ; If high byte of A_ML == 0, shift left 16 bits in one step
              lda     dp:A_ML
              bit     ##0xFF00
              bne     fsub_shl8
              sta     dp:A_MH
              lda     dp:A_RND
              sta     dp:A_ML
              stz     dp:A_RND
              lda     dp:FA_EXP_A
              sec
              sbc     ##16
              sta     dp:FA_EXP_A
              lda     dp:A_MH
              bne     fsub_chk_bit23

fsub_shl8:
              ; Shift A_MH:A_ML:A_RND left by 8 bits (A_MH was 0)
              lda     dp:A_ML_HI        ; ($3F,$40) -> ($40,$41)
              sta     dp:A_MH
              lda     dp:A_RND_HI       ; ($3D,$3E) -> ($3E,$3F)
              sta     dp:A_ML
              lda     dp:A_RND          ; ($3C,$3D) -> (0, r0)
              xba
              and     ##0xFF00
              sta     dp:A_RND
              lda     dp:FA_EXP_A
              sec
              sbc     ##8
              sta     dp:FA_EXP_A
              lda     dp:A_MH

fsub_chk_bit23:
              bit     ##0x0080
              bne     fsub_to_round

fsub_norm_bits:
              ; 1..7 bit left normalization (A holds A_MH in 1..127)
              ldx     dp:FA_EXP_A
fsub_bit_loop:
              asl     dp:A_RND
              rol     dp:A_ML
              rol     a
              dex
              bit     ##0x0080
              beq     fsub_bit_loop
              sta     dp:A_MH
              stx     dp:FA_EXP_A

fsub_to_round:
              lda     dp:A_RND
              jmp     abs:.word0 fadd_round_check

fsub_ret_zero:
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              rts

fadd_rshift_tbl:
              .word   .word0 fadd_align_done
              .word   .word0 fadd_rshift_1
              .word   .word0 fadd_rshift_2
              .word   .word0 fadd_rshift_3
              .word   .word0 fadd_rshift_4
              .word   .word0 fadd_rshift_5
              .word   .word0 fadd_rshift_6
              .word   .word0 fadd_rshift_7


; =============================================================================
; opt_fdiv: IEEE-754 Single-Precision Divide (A32 / B32 -> A32)
; Scratch DP aliases inside allowed region ($34..$4C):
;   DP_FSGN ($34), FD_EXP ($36), FD_CNT ($38), FD_RLO ($3A),
;   FD_BLO  ($3C), FD_BHI ($3E), FD_QLO ($40), FD_QHI ($42)
; Preserves: DP_NEG ($0A), DP_C32 ($2C/$2E), DP_D32 ($30/$32), DBR, Stack
; =============================================================================
FD_EXP:       .equlab 0x36
FD_CNT:       .equlab 0x38
FD_RLO:       .equlab 0x3A
FD_BLO:       .equlab 0x3C
FD_BHI:       .equlab 0x3E
FD_QLO:       .equlab 0x40
FD_QHI:       .equlab 0x42

; 5..6 instr/bit restoring step for 8-bit divisor mantissa (FD_BLO == 0)
; Entry/Exit: A = Rem_HI
FDIV_FAST_BIT .macro  q_dp, id
              asl     dp:FD_RLO
              rol     a
              cmp     dp:FD_BHI
              bcc     fdf_\id
              sbc     dp:FD_BHI
fdf_\id:
              rol     dp:\q_dp
              .endm

; 5..12 instr/bit restoring step for general 24-bit divisor (FD_BLO != 0)
; Entry/Exit: A = Rem_HI
FDIV_GEN_BIT  .macro  q_dp, id
              asl     dp:FD_RLO
              rol     a
              cmp     dp:FD_BHI
              bcc     fdg_b0_\id
              bne     fdg_sub_\id
              ldx     dp:FD_RLO
              cpx     dp:FD_BLO
              bcc     fdg_b0_\id
fdg_sub_\id:
              tay
              lda     dp:FD_RLO
              sbc     dp:FD_BLO
              sta     dp:FD_RLO
              tya
              sbc     dp:FD_BHI
fdg_b0_\id:
              rol     dp:\q_dp
              .endm

opt_fdiv:
              ; Result sign bit ($0000 or $8000)
              lda     dp:DP_A32_HI
              eor     dp:DP_B32_HI
              and     ##0x8000
              sta     dp:DP_FSGN

              ; Extract expA; dividend == 0 -> chk B; expA == 255 -> Inf/NaN
              lda     dp:DP_A32_HI
              asl     a
              xba
              and     ##0x00FF
              bne     fdiv_a_nz
              jmp     abs:.word0 fdiv_a_zero
fdiv_a_nz:
              cmp     ##255
              bne     fdiv_a_fin
              jmp     abs:.word0 fdiv_a_special
fdiv_a_fin:
              clc
              adc     ##127
              sta     dp:DP_T0          ; DP_T0 = expA + 127

              ; Extract expB; divisor == 0 -> signed infinity; expB == 255 -> Inf/NaN
              lda     dp:DP_B32_HI
              asl     a
              xba
              and     ##0x00FF
              beq     fdiv_ret_inf
              cmp     ##255
              bne     fdiv_b_fin
              jmp     abs:.word0 fdiv_b_special
fdiv_b_fin:
              sta     dp:FD_EXP

              ; Signed exponent: exp = (expA + 127) - expB
              sec
              lda     dp:DP_T0
              sbc     dp:FD_EXP
              bmi     fdiv_ret_zero     ; exp < 0 => guaranteed underflow
              sta     dp:FD_EXP

              ; Power-of-two divisor fast path: B_LO == 0 and (B_HI & $007F) == 0
              lda     dp:DP_B32_LO
              sta     dp:FD_BLO
              bne     fdiv_setup_mant
              lda     dp:DP_B32_HI
              and     ##0x007F
              bne     fdiv_setup_mant

              lda     dp:FD_EXP
              beq     fdiv_ret_zero
              cmp     ##255
              bcs     fdiv_ret_inf
              xba
              lsr     a
              ora     dp:DP_FSGN
              sta     dp:DP_T0
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              rts

fdiv_ret_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              sta     dp:DP_A32_HI
              rts

fdiv_ret_inf:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              ora     ##0x7F80
              sta     dp:DP_A32_HI
              rts

fdiv_setup_mant:
              ; Unpack 24-bit mantissas: B = FD_BHI:FD_BLO, A = A_reg:FD_RLO
              lda     dp:DP_B32_HI
              and     ##0x007F
              ora     ##0x0080
              sta     dp:FD_BHI

              lda     dp:DP_A32_LO
              sta     dp:FD_RLO
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     ##0x0080

              ; Pre-normalize so Rem >= B (guarantees quotient bit 23 == 1)
              cmp     dp:FD_BHI
              bcc     fdiv_shift_a
              bne     fdiv_first_sub
              ldx     dp:FD_RLO
              cpx     dp:FD_BLO
              bcs     fdiv_first_sub

fdiv_shift_a:
              asl     dp:FD_RLO
              rol     a
              dec     dp:FD_EXP
              bmi     fdiv_ret_zero

fdiv_first_sub:
              ; Known bit 23 = 1: subtract B once and seed FD_QHI = 1
              tay
              lda     dp:FD_RLO
              sec
              sbc     dp:FD_BLO
              sta     dp:FD_RLO
              tya
              sbc     dp:FD_BHI         ; A = Rem_HI (0..$00FF)

              ldx     ##1
              stx     dp:FD_QHI

              ; Dispatch: fast 8-bit divisor loop if FD_BLO == 0, else general 24-bit
              ldx     dp:FD_BLO
              beq     fdiv_fast_start
              jmp     abs:.word0 fdiv_gen_start

fdiv_fast_start:

; ---- Fast Path: 8-bit divisor mantissa (FD_BLO == 0) ----
              FDIV_FAST_BIT FD_QHI, h0
              FDIV_FAST_BIT FD_QHI, h1
              FDIV_FAST_BIT FD_QHI, h2
              FDIV_FAST_BIT FD_QHI, h3
              FDIV_FAST_BIT FD_QHI, h4
              FDIV_FAST_BIT FD_QHI, h5
              FDIV_FAST_BIT FD_QHI, h6

              ; Early exit if exact quotient fits in top 8 bits
              cmp     ##0
              bne     fdiv_fast_qlo
              ldx     dp:FD_RLO
              bne     fdiv_fast_qlo
              jmp     abs:.word0 fdiv_exact_qhi

fdiv_fast_qlo:
              ldx     ##2
              stx     dp:FD_CNT
fdiv_fast_qlo_loop:
              FDIV_FAST_BIT FD_QLO, l0
              FDIV_FAST_BIT FD_QLO, l1
              FDIV_FAST_BIT FD_QLO, l2
              FDIV_FAST_BIT FD_QLO, l3
              FDIV_FAST_BIT FD_QLO, l4
              FDIV_FAST_BIT FD_QLO, l5
              FDIV_FAST_BIT FD_QLO, l6
              FDIV_FAST_BIT FD_QLO, l7
              dec     dp:FD_CNT
              bne     fdiv_fast_qlo_loop

              ; Round bit (no subtraction needed)
              asl     dp:FD_RLO
              rol     a
              cmp     dp:FD_BHI
              bcs     fdiv_fast_to_round
              jmp     abs:.word0 fdiv_pack
fdiv_fast_to_round:
              jmp     abs:.word0 fdiv_round_up

; ---- General Path: 24-bit divisor mantissa (FD_BLO != 0) ----
fdiv_gen_start:
              FDIV_GEN_BIT FD_QHI, h0
              FDIV_GEN_BIT FD_QHI, h1
              FDIV_GEN_BIT FD_QHI, h2
              FDIV_GEN_BIT FD_QHI, h3
              FDIV_GEN_BIT FD_QHI, h4
              FDIV_GEN_BIT FD_QHI, h5
              FDIV_GEN_BIT FD_QHI, h6

              ; Early exit if exact quotient fits in top 8 bits
              cmp     ##0
              bne     fdiv_gen_qlo
              ldx     dp:FD_RLO
              bne     fdiv_gen_qlo
              jmp     abs:.word0 fdiv_exact_qhi

fdiv_gen_qlo:
              ldx     ##2
              stx     dp:FD_CNT
fdiv_gen_qlo_loop:
              FDIV_GEN_BIT FD_QLO, l0
              FDIV_GEN_BIT FD_QLO, l1
              FDIV_GEN_BIT FD_QLO, l2
              FDIV_GEN_BIT FD_QLO, l3
              FDIV_GEN_BIT FD_QLO, l4
              FDIV_GEN_BIT FD_QLO, l5
              FDIV_GEN_BIT FD_QLO, l6
              FDIV_GEN_BIT FD_QLO, l7
              dec     dp:FD_CNT
              beq     fdiv_gen_round
              jmp     abs:.word0 fdiv_gen_qlo_loop

fdiv_gen_round:
              ; Round bit: C=1 iff 2*Rem >= B (no subtraction needed)
              asl     dp:FD_RLO
              rol     a
              cmp     dp:FD_BHI
              bcc     fdiv_pack
              bne     fdiv_round_up
              ldx     dp:FD_RLO
              cpx     dp:FD_BLO
              bcc     fdiv_pack

fdiv_round_up:
              inc     dp:FD_QLO
              bne     fdiv_pack
              inc     dp:FD_QHI
              lda     dp:FD_QHI
              cmp     ##0x0100
              bcc     fdiv_pack
              lda     ##0x0080
              sta     dp:FD_QHI
              inc     dp:FD_EXP
              bra     fdiv_pack

fdiv_exact_qhi:
              stz     dp:FD_QLO

fdiv_pack:
              lda     dp:FD_EXP
              beq     fdiv_pack_zero
              bmi     fdiv_pack_zero
              cmp     ##255
              bcs     fdiv_pack_inf
              xba
              lsr     a
              ora     dp:DP_FSGN
              sta     dp:DP_T0
              lda     dp:FD_QLO
              sta     dp:DP_A32_LO
              lda     dp:FD_QHI
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              rts

fdiv_pack_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              sta     dp:DP_A32_HI
              rts

fdiv_pack_inf:
              stz     dp:DP_A32_LO
              lda     dp:DP_FSGN
              ora     ##0x7F80
              sta     dp:DP_A32_HI
              rts

              .section math_trans_code
fdiv_ret_nan:
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

fdiv_a_zero:
              ; 0 / 0 or 0 / NaN -> qNaN; 0 / finite or 0 / Inf -> signed zero
              lda     dp:DP_B32_HI
              and     ##0x7F80
              beq     fdiv_ret_nan
              cmp     ##0x7F80
              bne     fdiv_to_zero
fdiv_b_special:
              lda     dp:DP_B32_HI
              and     ##0x007F
              ora     dp:DP_B32_LO
              bne     fdiv_ret_nan
fdiv_to_zero:
              jmp     abs:.word0 fdiv_ret_zero

fdiv_a_special:
              ; NaN / x -> qNaN; Inf / Inf or Inf / NaN -> qNaN; Inf / finite_or_0 -> +/-Inf
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_A32_LO
              bne     fdiv_ret_nan
              lda     dp:DP_B32_HI
              and     ##0x7F80
              cmp     ##0x7F80
              beq     fdiv_ret_nan
              jmp     abs:.word0 fdiv_ret_inf

; -----------------------------------------------------------------------------
; $25:1800 — Quarter-Square Lookup Tables (2,046 bytes)
; -----------------------------------------------------------------------------
              .section math_opt_tbl
              .public QSQR_SUM, QSQR_DIFF
#include "qsqr_tbl.inc"
