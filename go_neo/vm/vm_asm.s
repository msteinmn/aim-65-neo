; =============================================================================
; Go VM 65C816 Assembly Fast Path (Calypsi as65816)
;   Native mode: m=0, x=0 (16-bit A, X, Y)
;   D   = Active frame base in Bank 0 ($2000-$9F00, 256-byte aligned)
;   Y   = Bytecode IP (offset in DBR)
;   DBR = Bytecode bank ($01)
; =============================================================================

#include "math_syms.inc"

              .public goz_asm_run

              .extern g_goz_code_base
              .extern g_goz_code_bank
              .extern g_goz_entry_ip
              .extern g_goz_func_offsets
              .extern g_goz_const_vals
              .extern g_calypsi_dp
              .extern g_calypsi_dbr
              .extern g_slow_op
              .extern g_slow_ra
              .extern g_slow_rb
              .extern g_slow_rc
              .extern g_slow_frame
              .extern g_ret_lo
              .extern g_ret_hi
              .extern goz_vm_slow_op
              .extern goz_vm_sched_op
              .extern g_sched_ip
              .extern g_sched_frame
              .extern g_sched_halt

              .section code

goz_asm_run:
              php
              rep     #0x30             ; 16-bit A, X, Y
              phd
              phb

              ; Save Calypsi C runtime D and DBR for C-call trampoline
              tdc
              sta     long:g_calypsi_dp
              sep     #0x20
              phb
              pla
              sta     long:g_calypsi_dbr

              ; Switch DBR to bytecode bank
              lda     long:g_goz_code_bank
              pha
              plb
              rep     #0x30

              ; Set D = $2000 (Frame 0 in Bank 0) and Y = entry IP
              lda     ##0x2000
              tcd
              lda     long:g_goz_entry_ip
              tay

; =============================================================================
; Main Dispatch Loop (~26 cycles)
; =============================================================================
dispatch:
              lda     0,y               ; A_lo = op, A_hi = Ra
              iny
              iny
              sta     0x0c              ; $0C = op, $0D = Ra
              and     ##0x00ff
              asl     a
              tax
              jmp     (.kbank optab,x)

; =============================================================================
; 0x00: HALT
; =============================================================================
op_halt:
              plb
              pld
              plp
              lda     ##0x0000
              rtl

; =============================================================================
; 0x01: LOAD_I16 Ra, imm16  [op][Ra][lo][hi]
; =============================================================================
op_load_i16:
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0,y
              iny
              iny
              sta     0,x
              lda     0,x
              bpl     load_i16_pos
              lda     ##0xffff
              sta     2,x
              jmp     .kbank dispatch
load_i16_pos:
              stz     2,x
              jmp     .kbank dispatch

; =============================================================================
; 0x02: LOAD_CONST Ra, cid16  [op][Ra][cid_lo][cid_hi]
; =============================================================================
op_load_const:
              lda     0,y
              iny
              iny
              asl     a
              asl     a                 ; cid * 4
              tax
              lda     long:g_goz_const_vals,x
              sta     0x0e
              lda     long:g_goz_const_vals+2,x
              pha
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     .kbank dispatch

; =============================================================================
; 0x03: MOV32 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_mov32:
              lda     0,y
              iny
              and     ##0x00ff
              tax
              lda     0,x
              sta     0x0e
              lda     2,x
              pha
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     .kbank dispatch

; =============================================================================
; 0x10: JMP target16  [op][t_lo][t_hi]
; =============================================================================
op_jmp:
              dey                       ; back up to t_lo (was in $0D)
              lda     0,y
              clc
              adc     long:g_goz_code_base
              tay
              lda     long:0x00B000     ; VIA Timer 1 safepoint preemption flag
              bne     op_sched_yield
              jmp     .kbank dispatch

op_sched_yield:
              lda     ##0x0000
              sta     long:0x00B000
              lda     ##0x0085          ; OP_YIELD
              sta     long:g_slow_op
              jmp     .kbank op_sched_call

; =============================================================================
; 0x11: JZ Ra, target16  [op][Ra][t_lo][t_hi]
; =============================================================================
op_jz:
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0,x
              ora     2,x
              beq     branch_taken
              iny
              iny
              jmp     .kbank dispatch

; =============================================================================
; 0x12: JNZ Ra, target16  [op][Ra][t_lo][t_hi]
; =============================================================================
op_jnz:
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0,x
              ora     2,x
              bne     branch_taken
              iny
              iny
              jmp     .kbank dispatch

branch_taken:
              lda     0,y
              clc
              adc     long:g_goz_code_base
              tay
              jmp     .kbank dispatch

; =============================================================================
; 0x20: ADD_I32 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_add_i32:
              lda     0,y
              iny
              iny
              sta     0x0e              ; $0E = Rb, $0F = Rc
              and     ##0x00ff
              tax
              lda     2,x               ; Rb_hi
              pha
              lda     0,x               ; Rb_lo
              pha
              lda     0x0f
              and     ##0x00ff
              tax
              clc
              pla                       ; Rb_lo
              adc     0,x               ; + Rc_lo
              sta     0x0e
              pla                       ; Rb_hi
              adc     2,x               ; + Rc_hi
              pha
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     .kbank dispatch

; =============================================================================
; 0x21: SUB_I32 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_sub_i32:
              lda     0,y
              iny
              iny
              sta     0x0e              ; $0E = Rb, $0F = Rc
              and     ##0x00ff
              tax
              lda     2,x               ; Rb_hi
              pha
              lda     0,x               ; Rb_lo
              pha
              lda     0x0f
              and     ##0x00ff
              tax
              sec
              pla                       ; Rb_lo
              sbc     0,x               ; - Rc_lo
              sta     0x0e
              pla                       ; Rb_hi
              sbc     2,x               ; - Rc_hi
              pha
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     .kbank dispatch

; =============================================================================
; Shared Helpers for Math_ROM.raw Direct JSL (D, DBR, P preserved; Y saved)
; =============================================================================
load_ab_math:
              lda     0,y               ; A_lo = Rb, A_hi = Rc
              iny
              iny
              sta     0x0e
              and     ##0x00ff
              tax
              lda     0,x
              sta     long:MATH_REG_A_LO
              lda     2,x
              sta     long:MATH_REG_A_HI
              lda     0x0f
              and     ##0x00ff
              tax
              lda     0,x
              sta     long:MATH_REG_B_LO
              lda     2,x
              sta     long:MATH_REG_B_HI
              rtl

load_a_math:
              lda     0,y               ; A_lo = Rb
              iny
              and     ##0x00ff
              tax
              lda     0,x
              sta     long:MATH_REG_A_LO
              lda     2,x
              sta     long:MATH_REG_A_HI
              rtl

store_math_a:
              lda     0x0d
              and     ##0x00ff
              tax
              lda     long:MATH_REG_A_LO
              sta     0,x
              lda     long:MATH_REG_A_HI
              sta     2,x
              jmp     .kbank dispatch

store_bool_true:
              lda     0x0d
              and     ##0x00ff
              tax
              lda     ##0x0001
              sta     0,x
              stz     2,x
              jmp     .kbank dispatch

store_bool_false:
              lda     0x0d
              and     ##0x00ff
              tax
              stz     0,x
              stz     2,x
              jmp     .kbank dispatch

; --- 0x22..0x25: Integer Math via Math_ROM ---
op_mul_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_MUL
              ply
              jmp     .kbank store_math_a

op_div_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_DIVMOD
              ply
              jmp     .kbank store_math_a

op_mod_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_DIVMOD
              ply
              lda     0x0d
              and     ##0x00ff
              tax
              lda     long:MATH_REG_R_LO
              sta     0,x
              lda     long:MATH_REG_R_HI
              sta     2,x
              jmp     .kbank dispatch

op_neg_i32:
              jsl     long:load_a_math
              phy
              jsl     long:MATH_I32_NEG
              ply
              jmp     .kbank store_math_a

; --- 0x26..0x2B: Integer Compares via Math_ROM (A = -1, 0, +1) ---
op_cmp_lt_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_CMP
              ply
              tax
              bpl     cmp_lt_i32_f
              jmp     .kbank store_bool_true
cmp_lt_i32_f: jmp     .kbank store_bool_false

op_cmp_le_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_CMP
              ply
              tax
              bmi     cmp_le_i32_t
              beq     cmp_le_i32_t
              jmp     .kbank store_bool_false
cmp_le_i32_t: jmp     .kbank store_bool_true

op_cmp_eq_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_CMP
              ply
              tax
              bne     cmp_eq_i32_f
              jmp     .kbank store_bool_true
cmp_eq_i32_f: jmp     .kbank store_bool_false

op_cmp_ne_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_CMP
              ply
              tax
              beq     cmp_ne_i32_f
              jmp     .kbank store_bool_true
cmp_ne_i32_f: jmp     .kbank store_bool_false

op_cmp_gt_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_CMP
              ply
              tax
              bmi     cmp_gt_i32_f
              beq     cmp_gt_i32_f
              jmp     .kbank store_bool_true
cmp_gt_i32_f: jmp     .kbank store_bool_false

op_cmp_ge_i32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_I32_CMP
              ply
              tax
              bmi     cmp_ge_i32_f
              jmp     .kbank store_bool_true
cmp_ge_i32_f: jmp     .kbank store_bool_false

; --- 0x30..0x3C: Float32 Math & Compares via Math_ROM ---
op_add_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_ADD
              ply
              jmp     .kbank store_math_a

op_sub_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_SUB
              ply
              jmp     .kbank store_math_a

op_mul_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_MUL
              ply
              jmp     .kbank store_math_a

op_div_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_DIV
              ply
              jmp     .kbank store_math_a

op_neg_f32:
              lda     0,y
              iny
              and     ##0x00ff
              tax
              lda     0,x
              sta     0x0e
              lda     2,x
              eor     ##0x8000           ; flip IEEE-754 sign bit
              pha
              lda     0x0d
              and     ##0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     .kbank dispatch

op_cmp_lt_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_CMP
              ply
              tax
              bpl     cmp_lt_f32_f
              jmp     .kbank store_bool_true
cmp_lt_f32_f: jmp     .kbank store_bool_false

op_cmp_le_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_CMP
              ply
              tax
              bmi     cmp_le_f32_t
              beq     cmp_le_f32_t
              jmp     .kbank store_bool_false
cmp_le_f32_t: jmp     .kbank store_bool_true

op_cmp_eq_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_CMP
              ply
              tax
              bne     cmp_eq_f32_f
              jmp     .kbank store_bool_true
cmp_eq_f32_f: jmp     .kbank store_bool_false

op_cmp_ne_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_CMP
              ply
              tax
              beq     cmp_ne_f32_f
              jmp     .kbank store_bool_true
cmp_ne_f32_f: jmp     .kbank store_bool_false

op_cmp_gt_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_CMP
              ply
              tax
              bmi     cmp_gt_f32_f
              beq     cmp_gt_f32_f
              jmp     .kbank store_bool_true
cmp_gt_f32_f: jmp     .kbank store_bool_false

op_cmp_ge_f32:
              jsl     long:load_ab_math
              phy
              jsl     long:MATH_F32_CMP
              ply
              tax
              bmi     cmp_ge_f32_f
              jmp     .kbank store_bool_true
cmp_ge_f32_f: jmp     .kbank store_bool_false

op_i32_to_f32:
              jsl     long:load_a_math
              phy
              jsl     long:MATH_I32_TO_F32
              ply
              jmp     .kbank store_math_a

op_f32_to_i32:
              jsl     long:load_a_math
              phy
              jsl     long:MATH_F32_TO_I32
              ply
              jmp     .kbank store_math_a

; =============================================================================
; 0x40: CALL dst, fid16, argc, arg0...
; =============================================================================
op_call:
              lda     0x0d
              and     ##0x00ff
              sta     0x08              ; $08 = caller dst slot
              lda     0,y               ; fid
              iny
              iny
              asl     a
              sta     0x0a              ; $0A = fid * 2
              lda     0,y               ; argc
              iny
              and     ##0x00ff
              sta     0x0c              ; $0C = argc counter

              tdc
              clc
              adc     ##0x0100
              sta     0x04              ; $04 = new_D (callee frame in Bank 0)
              clc
              adc     ##0x0010
              sta     0x0e              ; $0E = Bank 0 dst ptr for arg0

              lda     0x0c
              beq     call_no_args

call_arg_loop:
              lda     0,y               ; arg_slot in caller frame
              iny
              and     ##0x00ff
              tax
              lda     0,x               ; arg_lo
              pha
              lda     2,x               ; arg_hi
              ldx     0x0e
              sta     long:0x000002,x
              pla
              sta     long:0x000000,x
              txa
              clc
              adc     ##0x0004
              sta     0x0e
              dec     0x0c
              bne     call_arg_loop

call_no_args:
              ldx     0x04              ; X = new_D
              tya                       ; Y = ret_ip
              sta     long:0x000000,x   ; new_D[$00..$01] = ret_ip
              lda     0x08              ; dst slot in low byte
              xba                       ; move dst to high byte ($03)
              sta     long:0x000002,x   ; new_D[$02]=0, new_D[$03]=dst
              lda     0x0a              ; fid * 2
              lsr     a                 ; fid
              sta     long:0x000006,x   ; new_D[$06..$07] = fid (for GC)

              ldx     0x0a              ; fid * 2
              lda     long:g_goz_func_offsets,x
              tay                       ; Y = callee entry IP

              lda     0x04
              tcd                       ; Switch D to callee frame!
              jmp     .kbank dispatch

; =============================================================================
; 0x41: RET ret_slot  [op][ret_slot]
; =============================================================================
op_ret:
              tdc
              and     ##0x0fff
              beq     ret_top_frame

              lda     0x0d
              and     ##0x00ff
              beq     ret_no_val
              tax
              lda     0,x
              sta     long:g_ret_lo
              lda     2,x
              sta     long:g_ret_hi
ret_no_val:
              ldy     0x00              ; restore caller IP
              lda     0x03
              and     ##0x00ff
              pha                       ; save caller dst slot
              tdc
              sec
              sbc     ##0x0100
              tcd                       ; restore caller D
              pla
              beq     ret_done
              tax
              lda     long:g_ret_lo
              sta     0,x
              lda     long:g_ret_hi
              sta     2,x
ret_done:
              jmp     .kbank dispatch

ret_top_frame:
              tdc
              cmp     ##0x2000
              bne     ret_go_exit
              jmp     .kbank op_halt
ret_go_exit:
              lda     ##0x007f          ; OP_GO_EXIT
              sta     long:g_slow_op
              jmp     .kbank op_sched_call

; =============================================================================
; 0x50..0x54: Slow-Path C-Call Trampoline (PRINT_*)
; =============================================================================
op_slow_4b:
              lda     0,y
              iny
              iny
              sta     0x0e
              and     ##0x00ff
              sta     long:g_slow_rb
              lda     0x0f
              and     ##0x00ff
              sta     long:g_slow_rc
              jmp     .kbank op_slow_2b

op_slow_3b:
              lda     0,y
              iny
              and     ##0x00ff
              sta     long:g_slow_rb
              jmp     .kbank op_slow_2b

op_slow_1b:
              dey                       ; 1-byte op: undo extra INY
op_slow_2b:
              lda     0x0c
              and     ##0x00ff
              sta     long:g_slow_op
              lda     0x0d
              and     ##0x00ff
              sta     long:g_slow_ra
              tdc
              sta     long:g_slow_frame

              phy
              phd
              phb

              lda     long:g_calypsi_dp
              tcd
              sep     #0x20
              lda     long:g_calypsi_dbr
              pha
              plb
              rep     #0x30

              jsl     long:goz_vm_slow_op

              rep     #0x30
              plb
              pld
              ply
              jmp     .kbank dispatch

; =============================================================================
; 256-Byte Aligned-Friendly Dispatch Table (96 entries: $00..$5F)
; =============================================================================

; =============================================================================
; 0x70..0x73: Scheduler / Channel C-Call Trampoline (may switch D and Y)
; =============================================================================
op_sched_4b:
              lda     0,y
              iny
              iny
              sta     0x0e
              and     ##0x00ff
              sta     long:g_slow_rb
              lda     0x0f
              and     ##0x00ff
              sta     long:g_slow_rc
              jmp     .kbank op_sched_common

op_sched_3b:
              lda     0,y
              iny
              and     ##0x00ff
              sta     long:g_slow_rb

op_sched_common:
              lda     0x0c
              and     ##0x00ff
              sta     long:g_slow_op
              lda     0x0d
              and     ##0x00ff
              sta     long:g_slow_ra

op_sched_call:
              tya
              sta     long:g_sched_ip
              tdc
              sta     long:g_sched_frame

              lda     long:g_calypsi_dp
              tcd
              sep     #0x20
              lda     long:g_calypsi_dbr
              pha
              plb
              rep     #0x30

              jsl     long:goz_vm_sched_op

              rep     #0x30
              lda     long:g_sched_halt
              bne     sched_do_halt

              sep     #0x20
              lda     long:g_goz_code_bank
              pha
              plb
              rep     #0x30

              lda     long:g_sched_frame
              tcd
              lda     long:g_sched_ip
              tay
              jmp     .kbank dispatch

sched_do_halt:
              jmp     .kbank op_halt


; =============================================================================
; 0x61: LOAD32 Ra, Rb  [op][Ra][Rb]  (Ra = *(u32*)(heap + Rb - 0x1000))
; =============================================================================
op_load32:
              lda     0,y
              iny
              and     ##0x00ff
              tax                       ; X = Rb
              lda     0x0d
              and     ##0x00ff
              pha                       ; save Ra on stack
              sec
              lda     0,x
              sbc     ##0x1000
              sta     0x0c
              lda     2,x
              sbc     ##0x0000
              clc
              adc     ##0x0008
              sta     0x0e              ; [$0C..$0E] = 24-bit heap addr
              plx                       ; X = Ra
              lda     [0x0c]
              sta     0,x
              phy
              ldy     ##0x0002
              lda     [0x0c],y
              sta     2,x
              ply
              jmp     .kbank dispatch

; =============================================================================
; 0x62: STORE32 Ra, Rb  [op][Ra][Rb]  (*(u32*)(heap + Ra - 0x1000) = Rb)
; =============================================================================
op_store32:
              lda     0,y
              iny
              and     ##0x00ff
              pha                       ; save Rb on stack
              lda     0x0d
              and     ##0x00ff
              tax                       ; X = Ra (handle)
              sec
              lda     0,x
              sbc     ##0x1000
              sta     0x0c
              lda     2,x
              sbc     ##0x0000
              clc
              adc     ##0x0008
              sta     0x0e              ; [$0C..$0E] = 24-bit heap addr
              plx                       ; X = Rb (value)
              lda     0,x
              sta     [0x0c]
              phy
              ldy     ##0x0002
              lda     2,x
              sta     [0x0c],y
              ply
              jmp     .kbank dispatch

; =============================================================================
; 0x63: LOAD8 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_load8:
              lda     0,y
              iny
              and     ##0x00ff
              tax
              lda     0x0d
              and     ##0x00ff
              pha
              sec
              lda     0,x
              sbc     ##0x1000
              sta     0x0c
              lda     2,x
              sbc     ##0x0000
              clc
              adc     ##0x0008
              sta     0x0e
              plx
              lda     [0x0c]
              and     ##0x00ff
              sta     0,x
              stz     2,x
              jmp     .kbank dispatch

; =============================================================================
; 0x64: STORE8 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_store8:
              lda     0,y
              iny
              and     ##0x00ff
              pha
              lda     0x0d
              and     ##0x00ff
              tax
              sec
              lda     0,x
              sbc     ##0x1000
              sta     0x0c
              lda     2,x
              sbc     ##0x0000
              clc
              adc     ##0x0008
              sta     0x0e
              plx
              sep     #0x20
              lda     0,x
              sta     [0x0c]
              rep     #0x20
              jmp     .kbank dispatch

; =============================================================================
; 0x65: FIELD_ADDR Ra, Rb, imm8  [op][Ra][Rb][imm8]
; =============================================================================
op_field_addr:
              lda     0,y
              iny
              iny
              sta     0x0e              ; $0E = Rb, $0F = imm8
              and     ##0x00ff
              tax                       ; X = Rb
              lda     0x0f
              and     ##0x00ff
              clc
              adc     0,x
              pha                       ; lo
              lda     2,x
              adc     ##0x0000
              pha                       ; hi
              lda     0x0d
              and     ##0x00ff
              tax
              pla
              sta     2,x
              pla
              sta     0,x
              jmp     .kbank dispatch

; =============================================================================
; 0x66: INDEX_ADDR1 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_index_addr1:
              lda     0,y
              iny
              iny
              sta     0x0e              ; $0E = Rb, $0F = Rc
              and     ##0x00ff
              tax
              lda     0,x
              pha                       ; Rb.lo
              lda     2,x
              pha                       ; Rb.hi
              lda     0x0f
              and     ##0x00ff
              tax                       ; X = Rc
              pla
              sta     0x0e              ; $0E = Rb.hi
              pla                       ; A = Rb.lo
              clc
              adc     0,x
              pha                       ; res.lo
              lda     0x0e
              adc     2,x
              pha                       ; res.hi
              lda     0x0d
              and     ##0x00ff
              tax
              pla
              sta     2,x
              pla
              sta     0,x
              jmp     .kbank dispatch

; =============================================================================
; 0x67: INDEX_ADDR4 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_index_addr4:
              lda     0,y
              iny
              iny
              sta     0x0e              ; $0E = Rb, $0F = Rc
              lda     0x0d
              and     ##0x00ff
              pha                       ; save Ra before clobbering $0C/$0D
              lda     0x0f
              and     ##0x00ff
              tax                       ; X = Rc
              lda     2,x
              sta     0x0c              ; $0C = Rc.hi
              lda     0,x               ; A = Rc.lo
              asl     a
              rol     0x0c
              asl     a
              rol     0x0c              ; A = (Rc*4).lo, $0C = (Rc*4).hi
              pha
              lda     0x0e
              and     ##0x00ff
              tax                       ; X = Rb
              pla
              clc
              adc     0,x
              sta     0x0e              ; $0E = res.lo
              lda     0x0c
              adc     2,x
              sta     0x0c              ; $0C = res.hi
              plx                       ; X = Ra
              lda     0x0e
              sta     0,x
              lda     0x0c
              sta     2,x
              jmp     .kbank dispatch

optab:
              .word   .word0 op_halt ; 0x00
              .word   .word0 op_load_i16 ; 0x01
              .word   .word0 op_load_const ; 0x02
              .word   .word0 op_mov32 ; 0x03
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x04..0x07
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x08..0x0B
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x0C..0x0F

              .word   .word0 op_jmp ; 0x10
              .word   .word0 op_jz ; 0x11
              .word   .word0 op_jnz ; 0x12
              .word   .word0 op_halt ; 0x13
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x14..0x17
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x18..0x1B
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x1C..0x1F

              .word   .word0 op_add_i32 ; 0x20
              .word   .word0 op_sub_i32 ; 0x21
              .word   .word0 op_mul_i32 ; 0x22
              .word   .word0 op_div_i32 ; 0x23
              .word   .word0 op_mod_i32 ; 0x24
              .word   .word0 op_neg_i32 ; 0x25
              .word   .word0 op_cmp_lt_i32 ; 0x26
              .word   .word0 op_cmp_le_i32 ; 0x27
              .word   .word0 op_cmp_eq_i32 ; 0x28
              .word   .word0 op_cmp_ne_i32 ; 0x29
              .word   .word0 op_cmp_gt_i32 ; 0x2A
              .word   .word0 op_cmp_ge_i32 ; 0x2B
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x2C..0x2F

              .word   .word0 op_add_f32 ; 0x30
              .word   .word0 op_sub_f32 ; 0x31
              .word   .word0 op_mul_f32 ; 0x32
              .word   .word0 op_div_f32 ; 0x33
              .word   .word0 op_neg_f32 ; 0x34
              .word   .word0 op_cmp_lt_f32 ; 0x35
              .word   .word0 op_cmp_le_f32 ; 0x36
              .word   .word0 op_cmp_eq_f32 ; 0x37
              .word   .word0 op_cmp_ne_f32 ; 0x38
              .word   .word0 op_cmp_gt_f32 ; 0x39
              .word   .word0 op_cmp_ge_f32 ; 0x3A
              .word   .word0 op_i32_to_f32 ; 0x3B
              .word   .word0 op_f32_to_i32 ; 0x3C
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x3D..0x3F

              .word   .word0 op_call ; 0x40
              .word   .word0 op_ret ; 0x41
              .word   .word0 op_halt, .word0 op_halt ; 0x42..0x43
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x44..0x47
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x48..0x4B
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x4C..0x4F

              .word   .word0 op_slow_2b ; 0x50 OP_PRINT_I32
              .word   .word0 op_slow_2b ; 0x51 OP_PRINT_F32
              .word   .word0 op_slow_2b ; 0x52 OP_PRINT_BOOL
              .word   .word0 op_slow_1b ; 0x53 OP_PRINT_SPACE
              .word   .word0 op_slow_1b ; 0x54 OP_PRINT_NL
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x55..0x57
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x58..0x5B
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x5C..0x5F

              .word   .word0 op_slow_4b ; 0x60 OP_ALLOC
              .word   .word0 op_load32 ; 0x61 OP_LOAD32
              .word   .word0 op_store32 ; 0x62 OP_STORE32
              .word   .word0 op_load8 ; 0x63 OP_LOAD8
              .word   .word0 op_store8 ; 0x64 OP_STORE8
              .word   .word0 op_field_addr ; 0x65 OP_FIELD_ADDR
              .word   .word0 op_index_addr1 ; 0x66 OP_INDEX_ADDR1
              .word   .word0 op_index_addr4 ; 0x67 OP_INDEX_ADDR4
              .word   .word0 op_slow_4b ; 0x68 OP_SLICE_FROM_ARR
              .word   .word0 op_slow_3b ; 0x69 OP_LEN
              .word   .word0 op_slow_4b ; 0x6A OP_LOAD_STR
              .word   .word0 op_slow_3b ; 0x6B OP_STR_TO_BYTES
              .word   .word0 op_slow_3b ; 0x6C OP_BYTES_TO_STR
              .word   .word0 op_slow_2b ; 0x6D OP_PRINT_STR
              .word   .word0 op_halt, .word0 op_halt ; 0x6E..0x6F

              .word   .word0 op_sched_3b ; 0x70 OP_MAKE_CHAN
              .word   .word0 op_sched_4b ; 0x71 OP_GO
              .word   .word0 op_sched_3b ; 0x72 OP_CHAN_SEND
              .word   .word0 op_sched_3b ; 0x73 OP_CHAN_RECV
              .word   .word0 op_slow_3b  ; 0x74 OP_MAKE_MAP
              .word   .word0 op_slow_4b  ; 0x75 OP_MAP_SET
              .word   .word0 op_slow_4b  ; 0x76 OP_MAP_GET
              .word   .word0 op_slow_4b  ; 0x77 OP_MAP_GET_OK
              .word   .word0 op_slow_3b  ; 0x78 OP_MAP_DELETE
              .word   .word0 op_sched_4b ; 0x79 OP_MAKE_CLOSURE
              .word   .word0 op_sched_4b ; 0x7A OP_CALL_CLOSURE
              .word   .word0 op_sched_4b ; 0x7B OP_MAKE_IFACE
              .word   .word0 op_sched_4b ; 0x7C OP_CALL_IFACE
              .word   .word0 op_sched_4b ; 0x7D OP_TYPE_ASSERT
              .word   .word0 op_sched_4b ; 0x7E OP_TYPE_ASSERT_OK
              .word   .word0 op_halt     ; 0x7F OP_GO_EXIT

              .word   .word0 op_sched_4b ; 0x80 OP_DEFER
              .word   .word0 op_sched_3b ; 0x81 OP_RUN_DEFERS
              .word   .word0 op_sched_3b ; 0x82 OP_PANIC
              .word   .word0 op_sched_3b ; 0x83 OP_RECOVER
              .word   .word0 op_sched_3b ; 0x84 OP_UNWIND
              .word   .word0 op_halt     ; 0x85 OP_YIELD
              .word   .word0 op_slow_4b  ; 0x86 OP_MAKE_SLICE
              .word   .word0 op_slow_4b  ; 0x87 OP_SUBSLICE
              .word   .word0 op_slow_4b  ; 0x88 OP_SUBSLICE_LO
              .word   .word0 op_slow_2b  ; 0x89 OP_LOAD_EOF
              .word   .word0 op_halt, .word0 op_halt ; 0x8A..0x8B
              .word   .word0 op_halt, .word0 op_halt, .word0 op_halt, .word0 op_halt ; 0x8C..0x8F

              .word   .word0 op_slow_4b  ; 0x90 OP_OS_READ_FILE
              .word   .word0 op_slow_4b  ; 0x91 OP_OS_WRITE_FILE
              .word   .word0 op_slow_4b  ; 0x92 OP_OS_OPEN_FILE
              .word   .word0 op_slow_4b  ; 0x93 OP_OS_FILE_READ
              .word   .word0 op_slow_4b  ; 0x94 OP_OS_FILE_WRITE
              .word   .word0 op_slow_4b  ; 0x95 OP_OS_FILE_CLOSE
              .word   .word0 op_slow_4b  ; 0x96 OP_OS_REMOVE
              .word   .word0 op_slow_4b  ; 0x97 OP_OS_RENAME
              .word   .word0 op_slow_4b  ; 0x98 OP_OS_MKDIR
              .word   .word0 op_slow_4b  ; 0x99 OP_OS_CHDIR
              .word   .word0 op_slow_2b  ; 0x9A OP_OS_GETWD
