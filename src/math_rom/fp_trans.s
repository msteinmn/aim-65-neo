; =============================================================================
; AIM-65 NEO Shared Math ROM — Phase 5 Table-Driven Transcendentals ($25:2000)
;
; ABI Contract (Entry & Exit):
;   Mode : Native 65C816 (E=0, M=0, X=0, D=0), PBR=$25, DPR=$1000
;   Args : A32 = DP+$20/$22 ($00:1020..$00:1023)
;   Ret  : A32 = DP+$20/$22
;   Must Preserve: DBR, Hardware Stack (net-zero)
;   Internal primitives (opt_fadd/fsub/fmul/fdiv) preserve DP_NEG, DP_C32, DP_D32
;   Exit : RTS (16-bit intra-bank return inside Bank $25)
; =============================================================================

              .extern opt_fadd, opt_fsub, opt_fmul, opt_fdiv
              .extern QSQR_SUM, QSQR_DIFF

; Direct Page layout ($00:1000 + off) matching src/cmd/fort/cg_num32.h
DP_T0:        .equlab 0x00
DP_T1:        .equlab 0x02
DP_T2:        .equlab 0x04
DP_T3:        .equlab 0x06
DP_NEG:       .equlab 0x0A
DP_A32_LO:    .equlab 0x20
DP_A32_HI:    .equlab 0x22
DP_B32_LO:    .equlab 0x24
DP_B32_HI:    .equlab 0x26
DP_R32_LO:    .equlab 0x28
DP_R32_HI:    .equlab 0x2A
DP_C32_LO:    .equlab 0x2C
DP_C32_HI:    .equlab 0x2E
DP_D32_LO:    .equlab 0x30
DP_D32_HI:    .equlab 0x32

; Local scratch aliases for opt_fsqrt
SQ_G15:       .equlab 0x00
SQ_EXPHI:     .equlab 0x02
SQ_DY2:       .equlab 0x04

; -----------------------------------------------------------------------------
; $25:2000 — Phase 5 Transcendental Code
; -----------------------------------------------------------------------------
              .section math_trans_code
              .public opt_fsqrt, opt_fsin, opt_fcos, opt_ftan, opt_fexp, opt_flog, opt_fatan

; =============================================================================
; opt_fsqrt: IEEE-754 Single-Precision Square Root (SQRT(A32) -> A32)
;   - ±0.0 -> ±0.0 (FTZ); x < 0 or NaN -> qNaN ($7FC00000); +Inf -> +Inf
;   - 258-word Q0.15 table + 8x8 QSQR linear interpolation -> ~15.5-bit seed y0
;   - Single Newton-Raphson step: y1 = 0.5 * (y0 + x / y0) -> <= 1 ULP
; =============================================================================
fsqrt_ret_zero:
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              rts

fsqrt_ret_inf:
              stz     dp:DP_A32_LO
              lda     ##0x7F80
              sta     dp:DP_A32_HI
              rts

fsqrt_ret_nan:
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

fsqrt_ret_nzero:
              stz     dp:DP_A32_LO
              lda     ##0x8000
              sta     dp:DP_A32_HI
              rts

opt_fsqrt:
              ; Negative: -0.0 -> -0.0; x < 0 or -NaN -> qNaN
              lda     dp:DP_A32_HI
              bpl     fsqrt_nonneg
              and     ##0x7F80
              beq     fsqrt_ret_nzero
              bra     fsqrt_ret_nan

fsqrt_nonneg:
              ; Extract exp_x (bits 30..23); zero/subnormal -> +0.0
              asl     a
              xba
              and     ##0x00FF
              beq     fsqrt_ret_zero
              cmp     ##255
              bne     fsqrt_normal
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_A32_LO
              bne     fsqrt_ret_nan
              bra     fsqrt_ret_inf

fsqrt_normal:

              ; Packed result exponent: exp_res = (exp_x + 127) >> 1 in bits 14..7
              clc
              adc     ##127
              lsr     a
              xba
              lsr     a
              sta     dp:SQ_EXPHI

              ; Word index into SQRT_SEED_TBL:
              ;   even exp_x (bit 7 of A32_HI == 0) -> X = 2 * (A32_HI & $7F)
              ;   odd  exp_x (bit 7 of A32_HI == 1) -> X = 2 * (A32_HI & $FF) + 2
              lda     dp:DP_A32_HI
              and     ##0x00FF
              asl     a
              bit     ##0x0100
              beq     fsqrt_idx_ok
              inc     a
              inc     a
fsqrt_idx_ok:
              tax

              ; Switch DBR -> $25 for fast 16-bit table & QSQR access
              phb
              phk
              plb

              lda     abs:.word0 SQRT_SEED_TBL,x
              sta     dp:SQ_G15

              ; Skip interpolation if frac8 (m[15:8]) == 0
              lda     dp:DP_A32_LO
              and     ##0xFF00
              beq     fsqrt_no_interp

              ; SQ_DY2 = 2 * (y_{i+1} - y_i) in 180..362
              inx
              inx
              lda     abs:.word0 SQRT_SEED_TBL,x
              sec
              sbc     dp:SQ_G15
              asl     a
              sta     dp:SQ_DY2

              ; Exact 8x8 -> 16-bit multiply: dy * frac8 via QSQR tables
              lda     dp:DP_A32_LO
              xba
              and     ##0x00FF
              asl     a                 ; A = 2 * frac8 (0..510)
              tay
              clc
              adc     dp:SQ_DY2         ; X = 2 * (dy + frac8)
              tax
              tya
              eor     ##0xFFFF
              sec
              adc     ##510             ; A = 510 - 2 * frac8
              clc
              adc     dp:SQ_DY2         ; Y = 2 * (dy - frac8 + 255)
              tay
              lda     abs:.word0 QSQR_SUM,x
              sec
              sbc     abs:.word0 QSQR_DIFF,y
              sta     dp:DP_T3          ; DP_T3 = dy * frac8

              ; Restore caller DBR
              plb

              ; Assemble 23-bit mantissa: y_mant = (SQ_G15 << 8) + (dy * frac8)
              lda     dp:SQ_G15
              xba
              and     ##0xFF00
              clc
              adc     dp:DP_T3
              sta     dp:DP_B32_LO
              sta     dp:DP_C32_LO

              ; Carry preserved across LDA/XBA/AND
              lda     dp:SQ_G15
              xba
              and     ##0x00FF
              adc     ##0
              ora     dp:SQ_EXPHI
              sta     dp:DP_B32_HI
              sta     dp:DP_C32_HI
              bra     fsqrt_newton

fsqrt_no_interp:
              plb
              lda     dp:SQ_G15
              xba
              tay
              and     ##0xFF00
              sta     dp:DP_B32_LO
              sta     dp:DP_C32_LO
              tya
              and     ##0x00FF
              ora     dp:SQ_EXPHI
              sta     dp:DP_B32_HI
              sta     dp:DP_C32_HI

fsqrt_newton:
              ; DP_A32 = x, DP_B32 = DP_C32 = y0
              ; Step 1: A32 = x / y0 (opt_fdiv preserves DP_C32)
              jsr     abs:.word0 opt_fdiv

              ; Step 2: A32 = (x / y0) + y0
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              ; Step 3: A32 *= 0.5 (decrement exponent by 1; safe since exp >= 65)
              lda     dp:DP_A32_HI
              sec
              sbc     ##0x0080
              sta     dp:DP_A32_HI
              rts



; =============================================================================
; opt_fsin / opt_fcos / opt_ftan: Table-Driven Single-Precision Trig
;
; Algorithm:
;   - |x| >= 256.0 : Cody-Waite mod 2*pi reduction into [0, 2*pi)
;   - |x| < 0.0625 : instant identity (< 2^-12) or 2-term small-angle poly
;   - 0.0625 <= |x| < 256.0:
;       1. 24x32 fixed-point multiply M_x * (4/pi * 2^31 = 0xA2F9836E) via QSQR
;       2. Shift -> 16-bit grid index K (quadrant q = (K>>8)&3, j = K&255)
;          and signed 2's-complement fraction f in [-0.5, +0.5)
;       3. delta = f * (pi/512); fetch S = SIN_QUAD_TBL[j], C = SIN_QUAD_TBL[256-j]
;       4. fsin/fcos: unified Horner S' + delta' * (C' - 0.5 * delta' * S')
;          ftan     : quadratic-canceling (S + delta*C) / (C - delta*S)
;
; Scratch DP aliases (valid while inside Step 1-2 before any opt_f* call):
;   TR_A0=$00, TR_A1=$02, TR_A2=$04, TR_V=$06, TR_VINV=$36
;   TR_EXP=$38, TR_FSGN=$3A, TR_K=$3C
;   TR_P0=$46, TR_P1=$47, TR_P2=$48, TR_P3=$49, TR_P4=$4A, TR_P5=$4B
; Preserved across opt_fadd/fsub/fmul/fdiv:
;   DP_NEG ($0A), DP_R32 ($28/$2A), DP_C32 ($2C/$2E), DP_D32 ($30/$32)
; =============================================================================
TR_A0:        .equlab 0x00
TR_A1:        .equlab 0x02
TR_A2:        .equlab 0x04
TR_V:         .equlab 0x06
TR_VINV:      .equlab 0x36
TR_EXP:       .equlab 0x38
TR_FSGN:      .equlab 0x3A
TR_K:         .equlab 0x3C
TR_P0:        .equlab 0x46
TR_P1:        .equlab 0x47
TR_P2:        .equlab 0x48
TR_P3:        .equlab 0x49
TR_P4:        .equlab 0x4A
TR_P5:        .equlab 0x4B

; 8x8 -> 16-bit QSQR multiply with constant operand in TR_V / TR_VINV (DBR=$25)
TQMUL         .macro  u_dp
              clc
              adc     dp:TR_V
              tax
              lda     dp:\u_dp
              adc     dp:TR_VINV
              tay
              lda     abs:.word0 QSQR_SUM,x
              sec
              sbc     abs:.word0 QSQR_DIFF,y
              .endm

opt_fsin:
              ldx     ##0
              bra     ftrig_entry
opt_fcos:
              ldx     ##1
              bra     ftrig_entry
opt_ftan:
              ldx     ##2

ftrig_entry:
              phx                       ; stack: [1,S]=mode
              cpx     ##1
              beq     ftrig_cos_sign
              lda     dp:DP_A32_HI
              and     ##0x8000
              bra     ftrig_save_sign
ftrig_cos_sign:
              lda     ##0
ftrig_save_sign:
              pha                       ; stack: [1,S]=sign, [3,S]=mode
              lda     dp:DP_A32_HI
              and     ##0x7FFF
              sta     dp:DP_A32_HI

              ; Large-argument check: |x| >= 256.0 ($4380)
              cmp     ##0x4380
              bcc     ftrig_check_small
              jmp     abs:.word0 ftrig_large

ftrig_check_small:
              ; Small-argument check: |x| < 0.0625 ($3D80)
              lda     dp:DP_A32_HI
              cmp     ##0x3D80
              bcs     ftrig_table_path
              jmp     abs:.word0 ftrig_small

ftrig_table_path:
              ; Extract exp_x (123..134) -> shift count s = exp_x - 118 (5..16)
              asl     a
              xba
              and     ##0x00FF
              sec
              sbc     ##118
              sta     dp:TR_EXP

              ; Pre-extract doubled mantissa limbs of |x|
              lda     dp:DP_A32_LO
              and     ##0x00FF
              asl     a
              sta     dp:TR_A0

              lda     dp:DP_A32_LO+1
              and     ##0x00FF
              asl     a
              sta     dp:TR_A1

              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     ##0x0080
              asl     a
              sta     dp:TR_A2

              ; Switch DBR -> $25 for fast 16-bit QSQR reads
              phb
              phk
              plb

              ; Clear 6-byte accumulator (bytes 1..6 = TR_P0..TR_P5)
              stz     dp:TR_P0
              stz     dp:TR_P2
              stz     dp:TR_P4

              ; ---- 24x32 multiply: M_x * 0xA2F9836E (4/pi * 2^31) ----
              ; Weight 2^16 -> TR_P1 ($47/$48): a2*0x6E + a1*0x83 + a0*0xF9
              lda     ##0x00DC          ; 2 * 0x6E
              sta     dp:TR_V
              lda     ##0x0122          ; 510 - 2*0x6E
              sta     dp:TR_VINV
              lda     dp:TR_A2
              TQMUL   TR_A2
              sta     dp:TR_P1

              lda     ##0x0106          ; 2 * 0x83
              sta     dp:TR_V
              lda     ##0x00F8          ; 510 - 2*0x83
              sta     dp:TR_VINV
              lda     dp:TR_A1
              beq     ft_skip_a1c1
              TQMUL   TR_A1
              clc
              adc     dp:TR_P1
              sta     dp:TR_P1
              bcc     ft_skip_a1c1
              inc     dp:TR_P3
ft_skip_a1c1:
              ; Weight 2^24 -> TR_P2 ($48/$49): a2*0x83
              lda     dp:TR_A2
              TQMUL   TR_A2
              clc
              adc     dp:TR_P2
              sta     dp:TR_P2
              bcc     ft_c2_blk
              inc     dp:TR_P4

ft_c2_blk:
              ; c2 = 0xF9: a0*c2 -> TR_P1, a1*c2 -> TR_P2, a2*c2 -> TR_P3
              lda     ##0x01F2          ; 2 * 0xF9
              sta     dp:TR_V
              lda     ##0x000C          ; 510 - 2*0xF9
              sta     dp:TR_VINV
              lda     dp:TR_A0
              beq     ft_skip_a0c2
              TQMUL   TR_A0
              clc
              adc     dp:TR_P1
              sta     dp:TR_P1
              bcc     ft_skip_a0c2
              inc     dp:TR_P3
ft_skip_a0c2:
              lda     dp:TR_A1
              beq     ft_skip_a1c2
              TQMUL   TR_A1
              clc
              adc     dp:TR_P2
              sta     dp:TR_P2
              bcc     ft_skip_a1c2
              inc     dp:TR_P4
ft_skip_a1c2:
              lda     dp:TR_A2
              TQMUL   TR_A2
              clc
              adc     dp:TR_P3
              sta     dp:TR_P3
              bcc     ft_c3_blk
              inc     dp:TR_P5

ft_c3_blk:
              ; c3 = 0xA2: a0*c3 -> TR_P2, a1*c3 -> TR_P3, a2*c3 -> TR_P4
              lda     ##0x0144          ; 2 * 0xA2
              sta     dp:TR_V
              lda     ##0x00BA          ; 510 - 2*0xA2
              sta     dp:TR_VINV
              lda     dp:TR_A0
              beq     ft_skip_a0c3
              TQMUL   TR_A0
              clc
              adc     dp:TR_P2
              sta     dp:TR_P2
              bcc     ft_skip_a0c3
              inc     dp:TR_P4
ft_skip_a0c3:
              lda     dp:TR_A1
              beq     ft_skip_a1c3
              TQMUL   TR_A1
              clc
              adc     dp:TR_P3
              sta     dp:TR_P3
              bcc     ft_skip_a1c3
              inc     dp:TR_P5
ft_skip_a1c3:
              lda     dp:TR_A2
              TQMUL   TR_A2
              clc
              adc     dp:TR_P4
              sta     dp:TR_P4

              ; Restore caller DBR
              plb

              ; ---- Shift TR_K : TR_P4 : TR_P2 : TR_P0 left by s (5..16) ----
              lda     dp:TR_EXP
              cmp     ##16
              bne     ft_chk_shl8
              lda     dp:TR_P4
              sta     dp:TR_K
              lda     dp:TR_P2
              sta     dp:TR_P4
              lda     dp:TR_P0
              sta     dp:TR_P2
              stz     dp:TR_P0
              bra     ft_shl_done

ft_chk_shl8:
              cmp     ##8
              bcc     ft_shl_small
              sec
              sbc     ##8
              tax                       ; X = remaining 0..7 shifts
              lda     dp:TR_P4
              xba
              and     ##0x00FF
              sta     dp:TR_K
              lda     dp:TR_P3
              sta     dp:TR_P4
              lda     dp:TR_P1
              sta     dp:TR_P2
              lda     dp:TR_P0
              xba
              and     ##0xFF00
              sta     dp:TR_P0
              txa
              beq     ft_shl_done
              bra     ft_shl_loop

ft_shl_small:
              tax
              stz     dp:TR_K

ft_shl_loop:
              asl     dp:TR_P0
              rol     dp:TR_P2
              rol     dp:TR_P4
              rol     dp:TR_K
              dex
              bne     ft_shl_loop

ft_shl_done:
              ; Round K to nearest integer & extract |f| + sign in TR_FSGN
              stz     dp:TR_FSGN
              lda     dp:TR_P4
              bpl     ft_f_ready
              inc     dp:TR_K
              lda     ##0x8000
              sta     dp:TR_FSGN
              sec
              lda     ##0
              sbc     dp:TR_P2
              sta     dp:TR_P2
              lda     ##0
              sbc     dp:TR_P4
              sta     dp:TR_P4

ft_f_ready:
              ; Save K in DP_NEG (preserved across opt_fmul)
              lda     dp:TR_K
              sta     dp:DP_NEG

              ; Convert unsigned |f| * 2^32 (TR_P4:TR_P2) -> IEEE-754 float32 in DP_A32
              lda     dp:TR_P4
              ora     dp:TR_P2
              bne     ft_f_nonzero
              stz     dp:DP_C32_LO
              stz     dp:DP_C32_HI
              bra     ft_fetch_tbl

ft_f_nonzero:
              ldx     ##126
              lda     dp:TR_P4
              bne     ft_f_chk8
              lda     dp:TR_P2
              sta     dp:TR_P4
              stz     dp:TR_P2
              ldx     ##110

ft_f_chk8:
              lda     dp:TR_P4
              bit     ##0xFF00
              bne     ft_f_norm
              lda     dp:TR_P3
              sta     dp:TR_P4
              lda     dp:TR_P2
              xba
              and     ##0xFF00
              sta     dp:TR_P2
              txa
              sec
              sbc     ##8
              tax

ft_f_norm:
              lda     dp:TR_P4
              bmi     ft_f_pack
ft_f_norm_loop:
              dex
              asl     dp:TR_P2
              rol     a
              bpl     ft_f_norm_loop
              sta     dp:TR_P4

ft_f_pack:
              ; Bit 15 of TR_P4 == 1; pack exp=X, mant_hi=(TR_P4>>8)&$7F, mant_lo=TR_P3
              txa
              xba
              lsr     a
              sta     dp:DP_T0
              lda     dp:TR_P4
              xba
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              lda     dp:TR_P3
              sta     dp:DP_A32_LO

              ; Round-to-nearest from bit 7 of TR_P2
              lda     dp:TR_P2
              bit     ##0x0080
              beq     ft_f_sign
              inc     dp:DP_A32_LO
              bne     ft_f_sign
              inc     dp:DP_A32_HI

ft_f_sign:
              lda     dp:DP_A32_HI
              ora     dp:TR_FSGN
              sta     dp:DP_A32_HI

              ; delta = f * (pi / 512) -> store in DP_C32
              lda     ##C_PI512_LO
              sta     dp:DP_B32_LO
              lda     ##C_PI512_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI

ft_fetch_tbl:
              ; Fetch S = SIN_QUAD_TBL[j] -> DP_D32, C = SIN_QUAD_TBL[256 - j] -> DP_R32
              phb
              phk
              plb
              lda     dp:DP_NEG
              and     ##0x00FF
              asl     a
              asl     a
              tax
              lda     abs:.word0 SIN_QUAD_TBL,x
              sta     dp:DP_D32_LO
              inx
              inx
              lda     abs:.word0 SIN_QUAD_TBL,x
              sta     dp:DP_D32_HI

              lda     dp:DP_NEG
              and     ##0x00FF
              eor     ##0xFFFF
              sec
              adc     ##256
              asl     a
              asl     a
              tax
              lda     abs:.word0 SIN_QUAD_TBL,x
              sta     dp:DP_R32_LO
              inx
              inx
              lda     abs:.word0 SIN_QUAD_TBL,x
              sta     dp:DP_R32_HI
              plb

              ; Extract quadrant q = (K >> 8) & 3 in Y; pop sign -> DP_T0, mode -> A
              lda     dp:DP_NEG
              xba
              and     ##0x0003
              tay
              pla                       ; sign ($0000 or $8000)
              sta     dp:DP_T0
              pla                       ; mode (0=sin, 1=cos, 2=tan)
              cmp     ##2
              bne     ft_sin_cos
              jmp     abs:.word0 ft_tan_eval

ft_sin_cos:
              ; For fcos (mode==1): q = (q + 1) & 3
              cmp     ##1
              bne     ft_q_ready
              iny
              tya
              and     ##0x0003
              tay

ft_q_ready:
              ; Final sign ^= $8000 if q & 2
              tya
              bit     ##0x0002
              beq     ft_sign_set
              lda     dp:DP_T0
              eor     ##0x8000
              sta     dp:DP_T0
ft_sign_set:
              lda     dp:DP_T0
              sta     dp:DP_NEG

              ; If q & 1 (odd quadrant): swap S (DP_D32) <-> C (DP_R32) and negate delta (DP_C32)
              tya
              bit     ##0x0001
              beq     ft_horner
              lda     dp:DP_D32_LO
              ldx     dp:DP_R32_LO
              stx     dp:DP_D32_LO
              sta     dp:DP_R32_LO
              lda     dp:DP_D32_HI
              ldx     dp:DP_R32_HI
              stx     dp:DP_D32_HI
              sta     dp:DP_R32_HI
              lda     dp:DP_C32_HI
              and     ##0x7F80
              beq     ft_horner
              lda     dp:DP_C32_HI
              eor     ##0x8000
              sta     dp:DP_C32_HI

ft_horner:
              ; Unified Horner: S' + delta' * (C' - 0.5 * delta' * S')
              lda     dp:DP_C32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_A32_HI
              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              ; Multiply by 0.5 via exponent decrement (flush if exp <= 1)
              lda     dp:DP_A32_HI
              and     ##0x7F80
              cmp     ##0x0100
              bcs     ft_half_ok
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              bra     ft_sub_c
ft_half_ok:
              lda     dp:DP_A32_HI
              sec
              sbc     ##0x0080
              sta     dp:DP_A32_HI

ft_sub_c:
              ; A = C' - (0.5 * delta' * S')
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              lda     dp:DP_R32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_R32_HI
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fsub

              ; A = delta' * (C' - 0.5 * delta' * S')
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              ; A = S' + delta' * (C' - 0.5 * delta' * S')
              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

ft_apply_sign:
              ; XOR final sign (DP_NEG & $8000) into non-zero result
              lda     dp:DP_A32_HI
              and     ##0x7F80
              beq     ft_ret_zero
              lda     dp:DP_NEG
              and     ##0x8000
              eor     dp:DP_A32_HI
              sta     dp:DP_A32_HI
              rts
ft_ret_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_NEG
              and     ##0x8000
              sta     dp:DP_A32_HI
              rts

; ---- ftan evaluation: (S + delta*C) / (C - delta*S) ----
ft_tan_eval:
              ; DP_NEG = final_sign | (q & 1); odd quadrant flips sign and inverts ratio
              tya
              and     ##0x0001
              beq     ft_tan_even
              lda     dp:DP_T0
              eor     ##0x8000
              ora     ##0x0001
              bra     ft_tan_save_flg
ft_tan_even:
              lda     dp:DP_T0
ft_tan_save_flg:
              sta     dp:DP_NEG

              ; num = S + delta * C -> push on stack
              lda     dp:DP_C32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_A32_HI
              lda     dp:DP_R32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_R32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd
              lda     dp:DP_A32_HI
              pha
              lda     dp:DP_A32_LO
              pha

              ; den = C - delta * S -> in A32
              lda     dp:DP_C32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_A32_HI
              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              lda     dp:DP_R32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_R32_HI
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fsub

              ; Even quadrant: num / den; Odd quadrant: den / num
              lda     dp:DP_NEG
              bit     ##0x0001
              bne     ft_tan_odd_div
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              pla
              sta     dp:DP_A32_LO
              pla
              sta     dp:DP_A32_HI
              bra     ft_tan_do_div
ft_tan_odd_div:
              pla
              sta     dp:DP_B32_LO
              pla
              sta     dp:DP_B32_HI
ft_tan_do_div:
              jsr     abs:.word0 opt_fdiv
              jmp     abs:.word0 ft_apply_sign

; ---- Small-argument path: |x| < 0.0625 ($3D80) ----
ftrig_small:
              pla                       ; sign
              sta     dp:DP_NEG
              pla                       ; mode (0=sin, 1=cos, 2=tan)
              tay

              ; Ultra-small guard: |x| < 2^-12 ($3980) -> sin(x)=x, cos(x)=1, tan(x)=x
              lda     dp:DP_A32_HI
              cmp     ##0x3980
              bcs     ft_sm_poly
              cpy     ##1
              beq     ft_sm_ret_one
              jmp     abs:.word0 ft_apply_sign
ft_sm_ret_one:
              stz     dp:DP_A32_LO
              lda     ##0x3F80
              sta     dp:DP_A32_HI
              rts

ft_sm_poly:
              ; Save r in DP_D32, mode in DP_NEG low bits; compute u = r^2 in DP_C32
              tya
              ora     dp:DP_NEG
              sta     dp:DP_NEG
              lda     dp:DP_A32_LO
              sta     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI

              lda     dp:DP_NEG
              and     ##0x0003
              beq     ft_sm_sin
              cmp     ##1
              beq     ft_sm_cos

              ; tan(r) = r * (1 + u * (1/3 + (2/15)*u))
              lda     ##C_TAN_C5_LO
              sta     dp:DP_B32_LO
              lda     ##C_TAN_C5_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     ##C_TAN_C3_LO
              sta     dp:DP_B32_LO
              lda     ##C_TAN_C3_HI
              sta     dp:DP_B32_HI
              bra     ft_sm_finish_odd

ft_sm_sin:
              ; sin(r) = r * (1 + u * (-1/6 + (1/120)*u))
              lda     ##C_SIN_C5_LO
              sta     dp:DP_B32_LO
              lda     ##C_SIN_C5_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     ##C_SIN_C3_LO
              sta     dp:DP_B32_LO
              lda     ##C_SIN_C3_HI
              sta     dp:DP_B32_HI

ft_sm_finish_odd:
              jsr     abs:.word0 opt_fadd
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd
              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              jmp     abs:.word0 ft_apply_sign

ft_sm_cos:
              ; cos(r) = 1 + u * (-1/2 + (1/24)*u)
              lda     ##C_COS_C4_LO
              sta     dp:DP_B32_LO
              lda     ##C_COS_C4_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     ##C_COS_C2_LO
              sta     dp:DP_B32_LO
              lda     ##C_COS_C2_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd
              rts

; ---- Large-argument reduction: |x| >= 256.0 ($4380) ----
; Stack on entry: [1,S]=sign, [3,S]=mode
ftrig_large:
              ; If |x| >= 2^23 ($4B00): Inf/NaN -> qNaN; else 1.0 (cos) / 0.0 (sin/tan)
              cmp     ##0x4B00
              bcc     ft_lg_reduce
              cmp     ##0x7F80
              bcc     ft_lg_finite
              pla                       ; drop sign
              pla                       ; drop mode
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts
ft_lg_finite:
              pla                       ; drop sign
              pla                       ; mode
              cmp     ##1
              beq     ft_lg_ret_one
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              rts
ft_lg_ret_one:
              stz     dp:DP_A32_LO
              lda     ##0x3F80
              sta     dp:DP_A32_HI
              rts

ft_lg_reduce:
              ; Push |x| on stack; compute qf = float(trunc(|x| / (2*pi)))
              lda     dp:DP_A32_HI
              pha
              lda     dp:DP_A32_LO
              pha
              lda     ##C_INV2PI_LO
              sta     dp:DP_B32_LO
              lda     ##C_INV2PI_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              jsl     long:0x250018     ; MATH_F2I -> trunc int32
              jsl     long:0x250014     ; MATH_I2F -> float32 qf
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI

              ; Cody-Waite: |x| = (|x| - qf * TWOPI_HI) - qf * TWOPI_LO
              lda     ##C_TWOPI_HI_LO
              sta     dp:DP_B32_LO
              lda     ##C_TWOPI_HI_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              pla
              sta     dp:DP_A32_LO
              pla
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fsub
              lda     dp:DP_A32_LO
              sta     dp:DP_D32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_D32_HI

              lda     dp:DP_C32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_A32_HI
              lda     ##C_TWOPI_LO_LO
              sta     dp:DP_B32_LO
              lda     ##C_TWOPI_LO_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              lda     dp:DP_D32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fsub

              ; If slightly negative due to rounding, add 2*pi
              lda     dp:DP_A32_HI
              bpl     ft_lg_done
              lda     ##C_TWOPI_LO
              sta     dp:DP_B32_LO
              lda     ##C_TWOPI_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd
ft_lg_done:
              jmp     abs:.word0 ftrig_check_small


; =============================================================================
; opt_fexp: Table-Driven IEEE-754 Single-Precision Exponential (EXP(A32) -> A32)
;
; Algorithm:
;   - x <= -88.0 ($C2B0)   -> +0.0 (underflow)
;   - x >= +89.0 ($42B2)   -> +Inf ($7F800000); NaN -> qNaN ($7FC00000)
;   - |x| < 2^-24 ($3380)  -> +1.0
;   - |x| < 2^-7  ($3C00)  -> 1 + x * (1 + 0.5*x)
;   - 2^-7 <= |x| < 89.0:
;       1. 24x32 fixed-point multiply M_x * (1/ln2 * 2^31 = 0xB8AA3B2A) via QSQR
;       2. Shift by s = exp_x - 119 (1..14) -> signed k = round(x * 64/ln2),
;          fractional residual f in [-0.5, +0.5]
;       3. Split k = 64*N + j (j = k & 63, N = k >>_arith 6)
;       4. Evaluate EXP2_FRAC_TBL[j] * (1 + f * (C_EXP_C1 + C_EXP_C2 * f))
;          and scale biased exponent by +N (FTZ <=0 -> +0.0, >=255 -> +Inf)
; =============================================================================

fexp_ret_zero:
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              rts

fexp_ret_one:
              stz     dp:DP_A32_LO
              lda     ##0x3F80
              sta     dp:DP_A32_HI
              rts

fexp_ret_max:
              stz     dp:DP_A32_LO
              lda     ##0x7F80
              sta     dp:DP_A32_HI
              rts

fexp_ret_nan:
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

opt_fexp:
              lda     dp:DP_A32_HI
              tay                       ; Y = original A32_HI (preserves sign)
              and     ##0x8000
              pha                       ; stack: [1,S] = x_sign ($0000 or $8000)

              tya
              and     ##0x7FFF          ; A = |x|_HI
              cmp     ##0x3C00          ; |x| < 2^-7 (0.0078125)?
              bcs     fexp_chk_range
              jmp     abs:.word0 fexp_small

fexp_chk_range:
              ; Check NaN (exp == 255 and mantissa != 0)
              cmp     ##0x7F80
              bcc     fexp_not_nan
              bne     fexp_is_nan
              lda     dp:DP_A32_LO
              bne     fexp_is_nan
              bra     fexp_not_nan
fexp_is_nan:
              pla
              bra     fexp_ret_nan
fexp_not_nan:
              ; Check overflow (x >= +89.0 -> $42B2) / underflow (x <= -88.0 -> $42B0)
              tya
              bmi     fexp_chk_neg
              cmp     ##0x42B2
              bcc     fexp_table_path
              pla
              bra     fexp_ret_max

fexp_chk_neg:
              and     ##0x7FFF
              cmp     ##0x42B0
              bcc     fexp_table_path
              pla
              bra     fexp_ret_zero

fexp_table_path:
              ; A = |x|_HI (exp_x in 120..133); shift count s = exp_x - 119 (1..14)
              asl     a
              xba
              and     ##0x00FF
              sec
              sbc     ##119
              sta     dp:TR_EXP

              ; Pre-extract doubled mantissa limbs of |x|
              lda     dp:DP_A32_LO
              and     ##0x00FF
              asl     a
              sta     dp:TR_A0

              lda     dp:DP_A32_LO+1
              and     ##0x00FF
              asl     a
              sta     dp:TR_A1

              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     ##0x0080
              asl     a
              sta     dp:TR_A2

              ; Switch DBR -> $25 for fast 16-bit QSQR reads
              phb
              phk
              plb

              ; Clear 6-byte accumulator (bytes 1..6 = TR_P0..TR_P5)
              stz     dp:TR_P0
              stz     dp:TR_P2
              stz     dp:TR_P4

              ; ---- 24x32 multiply: M_x * 0xB8AA3B29 ((1/ln2) * 2^31) ----
              ; c0 = 0x29: a2*c0 -> TR_P1
              lda     ##0x0052          ; 2 * 0x29
              sta     dp:TR_V
              lda     ##0x01AC          ; 510 - 2*0x29
              sta     dp:TR_VINV
              lda     dp:TR_A2
              TQMUL   TR_A2
              sta     dp:TR_P1

              ; c1 = 0x3B: a1*c1 -> TR_P1, a2*c1 -> TR_P2
              lda     ##0x0076          ; 2 * 0x3B
              sta     dp:TR_V
              lda     ##0x0188          ; 510 - 2*0x3B
              sta     dp:TR_VINV
              lda     dp:TR_A1
              beq     fe_skip_a1c1
              TQMUL   TR_A1
              clc
              adc     dp:TR_P1
              sta     dp:TR_P1
              bcc     fe_skip_a1c1
              inc     dp:TR_P3
fe_skip_a1c1:
              lda     dp:TR_A2
              TQMUL   TR_A2
              clc
              adc     dp:TR_P2
              sta     dp:TR_P2
              bcc     fe_c2_blk
              inc     dp:TR_P4

fe_c2_blk:
              ; c2 = 0xAA: a0*c2 -> TR_P1, a1*c2 -> TR_P2, a2*c2 -> TR_P3
              lda     ##0x0154          ; 2 * 0xAA
              sta     dp:TR_V
              lda     ##0x00AA          ; 510 - 2*0xAA
              sta     dp:TR_VINV
              lda     dp:TR_A0
              beq     fe_skip_a0c2
              TQMUL   TR_A0
              clc
              adc     dp:TR_P1
              sta     dp:TR_P1
              bcc     fe_skip_a0c2
              inc     dp:TR_P3
fe_skip_a0c2:
              lda     dp:TR_A1
              beq     fe_skip_a1c2
              TQMUL   TR_A1
              clc
              adc     dp:TR_P2
              sta     dp:TR_P2
              bcc     fe_skip_a1c2
              inc     dp:TR_P4
fe_skip_a1c2:
              lda     dp:TR_A2
              TQMUL   TR_A2
              clc
              adc     dp:TR_P3
              sta     dp:TR_P3
              bcc     fe_c3_blk
              inc     dp:TR_P5

fe_c3_blk:
              ; c3 = 0xB8: a0*c3 -> TR_P2, a1*c3 -> TR_P3, a2*c3 -> TR_P4
              lda     ##0x0170          ; 2 * 0xB8
              sta     dp:TR_V
              lda     ##0x008E          ; 510 - 2*0xB8
              sta     dp:TR_VINV
              lda     dp:TR_A0
              beq     fe_skip_a0c3
              TQMUL   TR_A0
              clc
              adc     dp:TR_P2
              sta     dp:TR_P2
              bcc     fe_skip_a0c3
              inc     dp:TR_P4
fe_skip_a0c3:
              lda     dp:TR_A1
              beq     fe_skip_a1c3
              TQMUL   TR_A1
              clc
              adc     dp:TR_P3
              sta     dp:TR_P3
              bcc     fe_skip_a1c3
              inc     dp:TR_P5
fe_skip_a1c3:
              lda     dp:TR_A2
              TQMUL   TR_A2
              clc
              adc     dp:TR_P4
              sta     dp:TR_P4

              ; Restore caller DBR
              plb

              ; ---- Shift TR_K : TR_P4 : TR_P2 : TR_P0 left by s (1..14) ----
              lda     dp:TR_EXP
              cmp     ##8
              bcc     fe_shl_small
              sec
              sbc     ##8
              tax                       ; X = remaining 0..6 shifts
              lda     dp:TR_P4
              xba
              and     ##0x00FF
              sta     dp:TR_K
              lda     dp:TR_P3
              sta     dp:TR_P4
              lda     dp:TR_P1
              sta     dp:TR_P2
              lda     dp:TR_P0
              xba
              and     ##0xFF00
              sta     dp:TR_P0
              txa
              beq     fe_shl_done
              bra     fe_shl_loop

fe_shl_small:
              tax
              stz     dp:TR_K

fe_shl_loop:
              asl     dp:TR_P0
              rol     dp:TR_P2
              rol     dp:TR_P4
              rol     dp:TR_K
              dex
              bne     fe_shl_loop

fe_shl_done:
              ; Round K to nearest integer & extract |f| + sign in TR_FSGN
              stz     dp:TR_FSGN
              lda     dp:TR_P4
              bpl     fe_apply_xsign
              inc     dp:TR_K
              lda     ##0x8000
              sta     dp:TR_FSGN
              sec
              lda     ##0
              sbc     dp:TR_P2
              sta     dp:TR_P2
              lda     ##0
              sbc     dp:TR_P4
              sta     dp:TR_P4

fe_apply_xsign:
              ; Pop x_sign; if x < 0, negate K and flip f sign
              pla
              beq     fe_k_ready
              sec
              lda     ##0
              sbc     dp:TR_K
              sta     dp:TR_K
              lda     dp:TR_FSGN
              eor     ##0x8000
              sta     dp:TR_FSGN

fe_k_ready:
              ; Save signed k in DP_NEG (preserved across opt_fadd/opt_fmul)
              lda     dp:TR_K
              sta     dp:DP_NEG

              ; Convert unsigned |f| * 2^32 (TR_P4:TR_P2) -> float32 in DP_A32
              lda     dp:TR_P4
              ora     dp:TR_P2
              bne     fe_f_nonzero
              jmp     abs:.word0 fe_f_zero

fe_f_nonzero:
              ldx     ##126
              lda     dp:TR_P4
              bne     fe_f_chk8
              lda     dp:TR_P2
              sta     dp:TR_P4
              stz     dp:TR_P2
              ldx     ##110

fe_f_chk8:
              lda     dp:TR_P4
              bit     ##0xFF00
              bne     fe_f_norm
              lda     dp:TR_P3
              sta     dp:TR_P4
              lda     dp:TR_P2
              xba
              and     ##0xFF00
              sta     dp:TR_P2
              txa
              sec
              sbc     ##8
              tax

fe_f_norm:
              lda     dp:TR_P4
              bmi     fe_f_pack
fe_f_norm_loop:
              dex
              asl     dp:TR_P2
              rol     a
              bpl     fe_f_norm_loop
              sta     dp:TR_P4

fe_f_pack:
              txa
              xba
              lsr     a
              sta     dp:DP_T0
              lda     dp:TR_P4
              xba
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              lda     dp:TR_P3
              sta     dp:DP_A32_LO

              lda     dp:TR_P2
              bit     ##0x0080
              beq     fe_f_sign
              inc     dp:DP_A32_LO
              bne     fe_f_sign
              inc     dp:DP_A32_HI

fe_f_sign:
              lda     dp:DP_A32_HI
              ora     dp:TR_FSGN
              sta     dp:DP_A32_HI
              sta     dp:DP_C32_HI      ; save f in DP_C32
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO

              ; Evaluate 1 + f * (C_EXP_C1 + C_EXP_C2 * f)
              ; C_EXP_C2 has 8-bit sparse mantissa -> fast opt_fmul path
              lda     ##C_EXP_C2_LO
              sta     dp:DP_B32_LO
              lda     ##C_EXP_C2_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              lda     ##C_EXP_C1_LO
              sta     dp:DP_B32_LO
              lda     ##C_EXP_C1_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              ; Multiply by EXP2_FRAC_TBL[j] where j = k & 63 (skip if j == 0)
              lda     dp:DP_NEG
              and     ##0x003F
              beq     fe_scale_exp
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 EXP2_FRAC_TBL,x
              sta     dp:DP_B32_LO
              inx
              inx
              lda     abs:.word0 EXP2_FRAC_TBL,x
              sta     dp:DP_B32_HI
              plb
              jsr     abs:.word0 opt_fmul
              bra     fe_scale_exp

fe_f_zero:
              ; Exact grid point: A32 = EXP2_FRAC_TBL[k & 63]
              lda     dp:DP_NEG
              and     ##0x003F
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 EXP2_FRAC_TBL,x
              sta     dp:DP_A32_LO
              inx
              inx
              lda     abs:.word0 EXP2_FRAC_TBL,x
              sta     dp:DP_A32_HI
              plb

fe_scale_exp:
              ; N = signed(k) >> 6 (exact for k in -16384..+16383)
              lda     dp:DP_NEG
              tay
              asl     a
              asl     a
              xba
              and     ##0x00FF
              cpy     ##0
              bpl     fe_n_ready
              ora     ##0xFF00
fe_n_ready:
              sta     dp:DP_T0          ; DP_T0 = signed N (-88..+128)

              ; exp_final = exp_m + N
              lda     dp:DP_A32_HI
              asl     a
              xba
              and     ##0x00FF
              clc
              adc     dp:DP_T0
              bmi     fe_underflow
              beq     fe_underflow
              cmp     ##255
              bcs     fe_overflow

              ; Pack exp_final into A32_HI (result is always positive)
              xba
              lsr     a
              sta     dp:DP_T0
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_T0
              sta     dp:DP_A32_HI
              rts

fe_underflow:
              jmp     abs:.word0 fexp_ret_zero
fe_overflow:
              jmp     abs:.word0 fexp_ret_max

; ---- Small-argument path: |x| < 2^-7 (0.0078125) ----
fexp_small:
              pla                       ; drop x_sign (DP_A32 still holds signed x)
              lda     dp:DP_A32_HI
              and     ##0x7FFF
              cmp     ##0x3380          ; |x| < 2^-24 -> 1.0
              bcc     fe_sm_one

              ; Save signed x in DP_C32; B32 = 0.5 * x (exp_x >= 103 so decrement is safe)
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI
              sec
              sbc     ##0x0080
              sta     dp:DP_B32_HI

              ; A32 = 1.0 + 0.5 * x
              stz     dp:DP_A32_LO
              lda     ##0x3F80
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fadd

              ; A32 = x * (1.0 + 0.5 * x)
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              ; A32 = 1.0 + x * (1.0 + 0.5 * x)
              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI
              jmp     abs:.word0 opt_fadd

fe_sm_one:
              jmp     abs:.word0 fexp_ret_one


; =============================================================================
; opt_flog: Table-Driven IEEE-754 Single-Precision Natural Log (LOG(A32) -> A32)
;
; Algorithm:
;   - ±0.0 -> -Inf ($FF800000); x < 0 or NaN -> qNaN ($7FC00000); +Inf -> +Inf
;   - Unpack E = exp_x - 127, i = m[22:16] (0..127)
;   - If i >= 64: m' = m/2 in [0.75, 1.0), E' = E + 1
;     Else      : m' = m   in [1.0,  1.5), E' = E
;   - r = m' * LOG_RCP_TBL[i] - 1.0  (skip multiply for i==0 or i==127)
;   - ln(1+r) = r - 0.5*r^2 (general), or r + r^2*(-0.5 + (1/3)*r) near 1.0
;   - ln(x)   = (ln(1+r) + LOG_VAL_TBL[i]) + E' * ln(2)
;
; Preserved DP slots across opt_fmul/opt_fadd/opt_fsub:
;   DP_NEG    ($0A)    = signed E' (-126..+128)
;   DP_R32_LO ($28)    = index i (0..127)
;   DP_R32_HI ($2A)    = sign mask for E' ($0000 or $8000)
;   DP_C32    ($2C/$2E)= r (then partial sum during E'*ln(2))
;   DP_D32    ($30/$32)= r^2 (cubic path)
; =============================================================================

flog_ret_zero:
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              rts

flog_ret_inf:
              stz     dp:DP_A32_LO
              lda     ##0x7F80
              sta     dp:DP_A32_HI
              rts

flog_ret_ninf:
              stz     dp:DP_A32_LO
              lda     ##0xFF80
              sta     dp:DP_A32_HI
              rts

flog_ret_nan:
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

opt_flog:
              ; Negative: -0.0 -> -Inf; x < 0 or -NaN -> qNaN
              lda     dp:DP_A32_HI
              bpl     flog_nonneg
              and     ##0x7F80
              beq     flog_ret_ninf
              bra     flog_ret_nan

flog_nonneg:
              ; Extract exp_x; +0.0/subnormal -> -Inf, +Inf -> +Inf, NaN -> qNaN
              asl     a
              xba
              and     ##0x00FF
              beq     flog_ret_ninf
              cmp     ##255
              bne     flog_normal
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     dp:DP_A32_LO
              bne     flog_ret_nan
              bra     flog_ret_inf

flog_normal:

              ; Signed exponent E = exp_x - 127 in DP_NEG
              sec
              sbc     ##127
              sta     dp:DP_NEG

              ; Extract table index i = A32_HI & $007F (0..127) -> DP_R32_LO
              lda     dp:DP_A32_HI
              and     ##0x007F
              sta     dp:DP_R32_LO

              ; Map m -> m' in [0.75, 1.5) and construct exact 8-bit center c_i in B32
              ; Bit 8 ($0100) in DP_R32_LO flags exact c = 1.0 (skip rcp mul & val add)
              cmp     ##64
              bcc     fl_low_half
              inc     dp:DP_NEG
              ora     ##0x3F00          ; exp = 126 -> m' in [0.75, 1.0)
              sta     dp:DP_A32_HI
              cmp     ##0x3F7F          ; i == 127? -> exact c = 1.0
              beq     fl_c_one
              sta     dp:DP_B32_HI
              lda     ##0x8000
              sta     dp:DP_B32_LO
              bra     fl_sub_c

fl_low_half:
              ora     ##0x3F80          ; exp = 127 -> m' in [1.0, 1.5)
              sta     dp:DP_A32_HI
              cmp     ##0x3F80          ; i == 0?
              bne     fl_low_mid
              lda     dp:DP_A32_LO
              bpl     fl_c_one          ; [1.0, 1+1/256) -> exact c = 1.0
              lda     ##0x3F80          ; [1+1/256, 1+1/128) -> c_0 = 1 + 3/512
              sta     dp:DP_B32_HI
              lda     ##0xC000
              sta     dp:DP_B32_LO
              bra     fl_sub_c

fl_low_mid:
              sta     dp:DP_B32_HI
              lda     ##0x8000
              sta     dp:DP_B32_LO
              bra     fl_sub_c

fl_c_one:
              lda     dp:DP_R32_LO
              ora     ##0x0100          ; mark exact c = 1.0
              sta     dp:DP_R32_LO
              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI

fl_sub_c:
              ; d = m' - c_i (exact by Sterbenz's Lemma — zero rounding error)
              jsr     abs:.word0 opt_fsub

              ; If d == 0.0, skip multiply and polynomial completely
              lda     dp:DP_A32_HI
              and     ##0x7F80
              bne     fl_chk_rcp
              jmp     abs:.word0 fl_r_zero

fl_chk_rcp:
              ; If exact c = 1.0, r = d directly; else r = d * LOG_RCP_TBL[i]
              lda     dp:DP_R32_LO
              bit     ##0x0100
              bne     fl_eval_poly
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 LOG_RCP_TBL,x
              sta     dp:DP_B32_LO
              inx
              inx
              lda     abs:.word0 LOG_RCP_TBL,x
              sta     dp:DP_B32_HI
              plb
              jsr     abs:.word0 opt_fmul

fl_eval_poly:
              ; Save r in DP_C32; compute r^2 = r * r in A32
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              ; Near-1.0 check: E' == 0 and (i < 24 or i >= 104) -> cubic
              lda     dp:DP_NEG
              bne     fl_quad
              lda     dp:DP_R32_LO
              and     ##0x00FF
              cmp     ##24
              bcc     fl_cubic
              cmp     ##104
              bcs     fl_cubic

fl_quad:
              ; General path: ln(1+r) = r - 0.5 * r^2
              lda     dp:DP_A32_HI
              and     ##0x7F80
              cmp     ##0x0100
              bcs     fl_half_r2_ok
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI
              bra     fl_add_r
fl_half_r2_ok:
              lda     dp:DP_A32_HI
              sec
              sbc     ##0x0080          ; * 0.5
              eor     ##0x8000          ; negate -> -0.5 * r^2
              sta     dp:DP_A32_HI
              bra     fl_add_r

fl_cubic:
              ; Near-1.0 path: ln(1+r) = r + r^2 * (-0.5 + (1/3) * r)
              lda     dp:DP_A32_LO
              sta     dp:DP_D32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_D32_HI

              lda     dp:DP_C32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_A32_HI
              lda     ##C_THIRD_LO
              sta     dp:DP_B32_LO
              lda     ##C_THIRD_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              stz     dp:DP_B32_LO
              lda     ##0xBF00          ; -0.5
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

fl_add_r:
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              ; Add LOG_VAL_TBL[i] (skip if exact c = 1.0 flag bit 8 is set)
              lda     dp:DP_R32_LO
              bit     ##0x0100
              bne     fl_add_eln2
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 LOG_VAL_TBL,x
              sta     dp:DP_B32_LO
              inx
              inx
              lda     abs:.word0 LOG_VAL_TBL,x
              sta     dp:DP_B32_HI
              plb
              jsr     abs:.word0 opt_fadd
              bra     fl_add_eln2

fl_r_zero:
              ; d == 0.0: A32 = LOG_VAL_TBL[i] (0.0 if exact c = 1.0 flag bit 8 is set)
              lda     dp:DP_R32_LO
              bit     ##0x0100
              bne     fl_zero_val
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 LOG_VAL_TBL,x
              sta     dp:DP_A32_LO
              inx
              inx
              lda     abs:.word0 LOG_VAL_TBL,x
              sta     dp:DP_A32_HI
              plb
              bra     fl_add_eln2
fl_zero_val:
              stz     dp:DP_A32_LO
              stz     dp:DP_A32_HI

fl_add_eln2:
              ; If E' == 0, done!
              lda     dp:DP_NEG
              beq     fl_done

              ; Extract sign and |E'| (1..128)
              bpl     fl_e_pos
              eor     ##0xFFFF
              inc     a
              ldy     ##0x8000
              bra     fl_e_abs_ok
fl_e_pos:
              ldy     ##0x0000
fl_e_abs_ok:
              sty     dp:DP_R32_HI      ; sign bit for E' * ln(2)

              ; Fast path: |E'| == 1 -> add +/- C_LN2 directly (zero opt_fmul!)
              cmp     ##1
              bne     fl_e_general
              lda     ##C_LN2_LO
              sta     dp:DP_B32_LO
              lda     ##C_LN2_HI
              ora     dp:DP_R32_HI
              sta     dp:DP_B32_HI
              jmp     abs:.word0 opt_fadd

fl_e_general:
              ; Convert |E'| (2..128) -> sparse 8-bit float32 in DP_B32 (LO == 0x0000)
              ldx     ##134             ; 127 + 7
fl_e_norm:
              bit     ##0x0080
              bne     fl_e_pack
              asl     a
              dex
              bra     fl_e_norm
fl_e_pack:
              and     ##0x007F
              sta     dp:DP_T0
              txa
              xba
              lsr     a
              ora     dp:DP_T0
              ora     dp:DP_R32_HI
              sta     dp:DP_B32_HI
              stz     dp:DP_B32_LO

              ; Save partial sum in DP_C32; compute A32 = ln(2) * float(E')
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI
              lda     ##C_LN2_LO
              sta     dp:DP_A32_LO
              lda     ##C_LN2_HI
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fmul

              ; Final sum: E'*ln(2) + (LOG_VAL_TBL[i] + ln(1+r))
              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jmp     abs:.word0 opt_fadd

fl_done:
              rts


; =============================================================================
; opt_fatan: Table-Driven IEEE-754 Single-Precision Arctangent (ATAN(A32) -> A32)
;
; Algorithm:
;   - ±0.0 -> ±0.0 (FTZ); NaN -> qNaN ($7FC00000); strip sign into DP_NEG bit 15
;   - |x| >= 2^25 ($4C00) : return copysign(pi/2, x)
;   - |x| >  1.0          : set DP_NEG bit 0 (recip), y = 1.0 / |x|
;   - y < 2^-12 ($3980)   : atan(y) = y (skip polynomial)
;   - y < 0.0625 ($3D80)  : atan(y) = y * (1 + y^2 * (-1/3 + (1/5) * y^2))
;   - 0.0625 <= y <= 1.0  :
;       k = round(256 * y) in 16..256; x_k = k / 256 (exact 8-bit sparse float)
;       u = (y - x_k) / (1.0 + y * x_k)  (|u| <= 1/512)
;       atan(y) = ATAN_BP_TBL[k - 16] + u
;   - If recip: result = pi/2 - result; restore sign
;
; Preserved DP slots across opt_fmul/opt_fadd/opt_fsub/opt_fdiv:
;   DP_NEG    ($0A)    = bit 15: input sign, bit 0: recip (|x| > 1.0)
;   DP_R32_LO ($28)    = k - 16 (0..240)
;   DP_C32    ($2C/$2E)= y (or d = y - x_k / y^2 on small-angle path)
;   DP_D32    ($30/$32)= x_k (or y on small-angle path)
; =============================================================================

fatan_ret_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_NEG
              and     ##0x8000
              sta     dp:DP_A32_HI
              rts

fatan_ret_nan:
              stz     dp:DP_A32_LO
              lda     ##0x7FC0
              sta     dp:DP_A32_HI
              rts

opt_fatan:
              ; Save input sign in DP_NEG; strip sign -> y = |x|
              lda     dp:DP_A32_HI
              and     ##0x8000
              sta     dp:DP_NEG
              lda     dp:DP_A32_HI
              and     ##0x7FFF
              sta     dp:DP_A32_HI

              ; Zero / subnormal -> signed zero
              bit     ##0x7F80
              beq     fatan_ret_zero

              ; Huge |x| >= 2^25 ($4C00): NaN -> qNaN, else copysign(pi/2, x)
              cmp     ##0x4C00
              bcc     fa_chk_gt1
              cmp     ##0x7F80
              bcc     fa_ret_pi2
              bne     fatan_ret_nan
              lda     dp:DP_A32_LO
              bne     fatan_ret_nan
fa_ret_pi2:
              lda     ##C_PI2_LO
              sta     dp:DP_A32_LO
              lda     ##C_PI2_HI
              ora     dp:DP_NEG
              sta     dp:DP_A32_HI
              rts

fa_chk_gt1:
              ; Check if y > 1.0 ($3F80:0000)
              cmp     ##0x3F80
              bcc     fa_in_unit
              bne     fa_do_recip
              lda     dp:DP_A32_LO
              beq     fa_in_unit        ; y == 1.0 exactly

fa_do_recip:
              ; Set recip flag (bit 0) and compute y = 1.0 / y
              lda     dp:DP_NEG
              ora     ##0x0001
              sta     dp:DP_NEG
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              stz     dp:DP_A32_LO
              lda     ##0x3F80
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fdiv

fa_in_unit:
              ; Now 0 < y <= 1.0; check small-angle guard y < 0.0625 ($3D80)
              lda     dp:DP_A32_HI
              cmp     ##0x3D80
              bcs     fa_table_path
              jmp     abs:.word0 fa_small

fa_table_path:
              ; Compute k = round(256 * y) in 16..256
              cmp     ##0x3F80
              bne     fa_compute_k
              lda     ##256
              bra     fa_k_ready

fa_compute_k:
              ; X = 126 - exp_y (0..3)
              asl     a
              xba
              and     ##0x00FF
              eor     ##0xFFFF
              sec
              adc     ##126
              tax

              ; val16 = ((A32_HI & $007F | $0080) << 8) | (A32_LO >> 8)
              lda     dp:DP_A32_LO
              xba
              and     ##0x00FF
              sta     dp:DP_T0
              lda     dp:DP_A32_HI
              and     ##0x007F
              ora     ##0x0080
              xba
              ora     dp:DP_T0
              cpx     ##0
              beq     fa_k_round
fa_k_shr:
              lsr     a
              dex
              bne     fa_k_shr
fa_k_round:
              clc
              adc     ##0x0080
              bcc     fa_k_no_carry
              lda     ##256
              bra     fa_k_ready
fa_k_no_carry:
              xba
              and     ##0x00FF

fa_k_ready:
              ; Save table index (k - 16) in DP_R32_LO
              tay                       ; Y = k (16..256)
              sec
              sbc     ##16
              sta     dp:DP_R32_LO

              ; Construct exact 8-bit sparse float x_k = k / 256 in DP_B32 & DP_D32
              stz     dp:DP_B32_LO
              stz     dp:DP_D32_LO
              cpy     ##256
              bne     fa_xk_lt1
              lda     ##0x3F80
              bra     fa_xk_store

fa_xk_lt1:
              tya
              ldx     ##126
fa_xk_norm:
              bit     ##0x0080
              bne     fa_xk_pack
              asl     a
              dex
              bra     fa_xk_norm
fa_xk_pack:
              and     ##0x007F
              sta     dp:DP_T0
              txa
              xba
              lsr     a
              ora     dp:DP_T0

fa_xk_store:
              sta     dp:DP_B32_HI
              sta     dp:DP_D32_HI

              ; Save y in DP_C32; compute d = y - x_k (exact by Sterbenz's Lemma)
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI
              jsr     abs:.word0 opt_fsub

              ; If d == 0.0 (exact grid point), skip multiply & division
              lda     dp:DP_A32_HI
              and     ##0x7F80
              beq     fa_exact_grid

              ; Swap A32 (d) <-> DP_C32 (y) so A32 = y and DP_C32 = d
              lda     dp:DP_A32_LO
              ldx     dp:DP_C32_LO
              stx     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              ldx     dp:DP_C32_HI
              stx     dp:DP_A32_HI
              sta     dp:DP_C32_HI

              ; A32 = y * x_k (x_k has LO == 0 -> fastest sparse opt_fmul path)
              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              ; A32 = 1.0 + y * x_k
              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              ; A32 = u = d / (1.0 + y * x_k)
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              lda     dp:DP_C32_LO
              sta     dp:DP_A32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fdiv

              ; A32 = ATAN_BP_TBL[k - 16] + u
              lda     dp:DP_R32_LO
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 ATAN_BP_TBL,x
              sta     dp:DP_B32_LO
              inx
              inx
              lda     abs:.word0 ATAN_BP_TBL,x
              sta     dp:DP_B32_HI
              plb
              jsr     abs:.word0 opt_fadd
              bra     fa_finish

fa_exact_grid:
              lda     dp:DP_R32_LO
              asl     a
              asl     a
              tax
              phb
              phk
              plb
              lda     abs:.word0 ATAN_BP_TBL,x
              sta     dp:DP_A32_LO
              inx
              inx
              lda     abs:.word0 ATAN_BP_TBL,x
              sta     dp:DP_A32_HI
              plb

fa_finish:
              ; If recip flag (bit 0) set: A32 = pi/2 - A32
              lda     dp:DP_NEG
              bit     ##0x0001
              beq     fa_apply_sign
              lda     dp:DP_A32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_B32_HI
              lda     ##C_PI2_LO
              sta     dp:DP_A32_LO
              lda     ##C_PI2_HI
              sta     dp:DP_A32_HI
              jsr     abs:.word0 opt_fsub

fa_apply_sign:
              lda     dp:DP_A32_HI
              and     ##0x7F80
              beq     fa_done_zero
              lda     dp:DP_NEG
              and     ##0x8000
              ora     dp:DP_A32_HI
              sta     dp:DP_A32_HI
              rts
fa_done_zero:
              stz     dp:DP_A32_LO
              lda     dp:DP_NEG
              and     ##0x8000
              sta     dp:DP_A32_HI
              rts

; ---- Small-angle path: y < 0.0625 ($3D80) ----
fa_small:
              ; Ultra-small guard: y < 2^-12 ($3980) -> atan(y) = y
              cmp     ##0x3980
              bcc     fa_finish

              ; Save y in DP_D32; compute u = y^2 in DP_C32
              lda     dp:DP_A32_LO
              sta     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              lda     dp:DP_A32_LO
              sta     dp:DP_C32_LO
              lda     dp:DP_A32_HI
              sta     dp:DP_C32_HI

              ; atan(y) = y * (1 + u * (-1/3 + (1/5) * u))
              lda     ##C_ATAN_C5_LO
              sta     dp:DP_B32_LO
              lda     ##C_ATAN_C5_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              lda     ##C_ATAN_C3_LO
              sta     dp:DP_B32_LO
              lda     ##C_ATAN_C3_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              lda     dp:DP_C32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_C32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul

              stz     dp:DP_B32_LO
              lda     ##0x3F80
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fadd

              lda     dp:DP_D32_LO
              sta     dp:DP_B32_LO
              lda     dp:DP_D32_HI
              sta     dp:DP_B32_HI
              jsr     abs:.word0 opt_fmul
              jmp     abs:.word0 fa_finish

; -----------------------------------------------------------------------------
; $25:3000 — Phase 5 Transcendental Lookup Tables (generated by gen_trans_tables.py)
; -----------------------------------------------------------------------------
              .section math_trans_tbl
              .public math_trans_tbl_base
math_trans_tbl_base:
#include "trans_tbl.inc"
