; =============================================================================
; Go VM 65C816 Assembly Fast Path for FUZIX 0.5 (Calypsi as65816, MB81-safe)
;   Native mode: m=0, x=0 (16-bit A, X, Y)
;   D   = Calypsi user Direct Page ($0600 in Bank 0 — NEVER altered!)
;         Saves D+$00..D+$1F to g_calypsi_dp_save on entry and restores before
;         any C trampoline call or exit.
;   DBR = Physical frame bank (ram_extra[1]), frames at $1000..$8FFF
;         (0x1000 base guarantees 16-bit abs,X addressing in DBR)
;   Y   = 0-based bytecode IP (fetched via [0x00],Y indirect-long to ram_extra[0])
;
; DP scratch layout (D + $00 .. D + $1F):
;   $00..$02 : 24-bit bytecode base ptr (g_goz_code_base, g_goz_code_bank)
;   $04..$05 : dp_foff (active frame offset: $0000, $0100, ..., $7F00)
;   $06..$07 : $06 = op, $07 = Ra
;   $08..$09 : $08 = Rb / scratch0, $09 = Rc
;   $0A..$0B : scratch1 (argc / high word / temp)
;   $0C..$0E : 24-bit indirect-long heap ptr ([0x0c])
;   $10..$17 : 4 words = physical heap bank IDs (ram_extra[2..5])
;   $18..$19 : dp_preempt countdown (0 = disabled, >0 = active multi-goroutine)
;   $1A..$1B : scratch2 (op_call caller dst)
;   $1C..$1D : scratch3 (op_call arg dst offset)
;   $1E..$1F : scratch4 (op_call fid*2)
; =============================================================================

#include "math_syms.inc"

              .public goz_asm_run

              .extern g_goz_code_base
              .extern g_goz_code_bank_w
              .extern g_goz_frame_bank_w
              .extern g_goz_heap_banks
              .extern g_goz_entry_ip
              .extern g_goz_func_offsets
              .extern g_goz_const_vals
              .extern g_calypsi_dbr
              .extern g_calypsi_dp_save
              .extern g_preempt_reload
              .extern g_slow_op
              .extern g_slow_ra
              .extern g_slow_rb
              .extern g_slow_rc
              .extern g_slow_frame
              .extern goz_vm_slow_op
              .extern goz_vm_sched_op
              .extern g_sched_ip
              .extern g_sched_frame
              .extern g_sched_halt
              .extern g_sched_rc

              .section farcode

; --- Helper: load VM DP constants (code ptr, 4 heap banks) ---
; Assumes m=0, x=0 (16-bit A/X/Y). Clobbers A, X.
load_vm_dp:
              lda     long:g_goz_code_base
              sta     0x00
              lda     long:g_goz_code_bank_w
              sta     0x02
              lda     long:g_goz_heap_banks
              sta     0x10
              lda     long:g_goz_heap_banks+2
              sta     0x12
              lda     long:g_goz_heap_banks+4
              sta     0x14
              lda     long:g_goz_heap_banks+6
              sta     0x16
              rtl

; --- Helper: save D+$00..D+$1F -> g_calypsi_dp_save ---
save_c_dp:
              ldx     ##0x0000
save_c_dp_lp:
              lda     0x00,x
              sta     long:g_calypsi_dp_save,x
              inx
              inx
              cpx     ##0x0020
              bne     save_c_dp_lp
              rtl

; --- Helper: restore g_calypsi_dp_save -> D+$00..D+$1F ---
restore_c_dp:
              ldx     ##0x0000
rest_c_dp_lp:
              lda     long:g_calypsi_dp_save,x
              sta     0x00,x
              inx
              inx
              cpx     ##0x0020
              bne     rest_c_dp_lp
              rtl

; =============================================================================
; Entry: int goz_asm_run(void)
; =============================================================================
goz_asm_run:
              php
              rep     #0x30             ; 16-bit A, X, Y
              phd
              phb

              ; Save Calypsi C runtime DBR and DP+$00..$1F (D stays untouched!)
              sep     #0x20
              phb
              pla
              sta     long:g_calypsi_dbr
              rep     #0x30
              jsl     long:save_c_dp

              ; Initialize VM DP constants & frame 0
              jsl     long:load_vm_dp
              stz     0x04              ; dp_foff = $0000 (Frame 0)
              lda     long:g_preempt_reload
              sta     0x18              ; dp_preempt

              ; Switch DBR to frame bank (ram_extra[1])
              sep     #0x20
              lda     long:g_goz_frame_bank_w
              pha
              plb
              rep     #0x30

              ; Load entry IP (0-based offset)
              lda     long:g_goz_entry_ip
              tay

; =============================================================================
; Main Dispatch Loop
; =============================================================================
dispatch:
              lda     [0x00],y          ; A_lo = op, A_hi = Ra
              iny
              iny
              sta     0x06              ; $06 = op, $07 = Ra
              and     ##0x00ff
              asl     a
              tax
              jmp     (.kbank optab,x)

; =============================================================================
; 0x00: HALT
; =============================================================================
op_halt:
              jsl     long:restore_c_dp
              plb
              pld
              plp
              lda     ##0x0000
              rtl

; =============================================================================
; 0x01: LOAD_I16 Ra, imm16  [op][Ra][lo][hi]
; =============================================================================
op_load_i16:
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     [0x00],y
              iny
              iny
              sta     0x1000,x
              lda     0x1000,x
              bpl     load_i16_pos
              lda     ##0xffff
              sta     0x1002,x
              jmp     .kbank dispatch
load_i16_pos:
              stz     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; 0x02: LOAD_CONST Ra, cid16  [op][Ra][cid_lo][cid_hi]
; =============================================================================
op_load_const:
              lda     [0x00],y
              iny
              iny
              asl     a
              asl     a                 ; cid * 4
              tax
              lda     long:g_goz_const_vals,x
              sta     0x08
              lda     long:g_goz_const_vals+2,x
              sta     0x0a
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x08
              sta     0x1000,x
              lda     0x0a
              sta     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; 0x03: MOV32 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_mov32:
              lda     [0x00],y
              iny
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              sta     0x08
              lda     0x1002,x
              sta     0x0a
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x08
              sta     0x1000,x
              lda     0x0a
              sta     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; 0x10: JMP target16  [op][t_lo][t_hi]
; =============================================================================
op_jmp:
              dey                       ; back up to t_lo
              lda     [0x00],y
              tay
              lda     0x18              ; dp_preempt (0 = single goroutine)
              beq     jmp_done
              dec     a
              sta     0x18
              beq     op_sched_yield
jmp_done:
              jmp     .kbank dispatch

op_sched_yield:
              lda     ##0x0085          ; OP_YIELD
              sta     long:g_slow_op
              jmp     .kbank op_sched_call

; =============================================================================
; 0x11: JZ Ra, target16  [op][Ra][t_lo][t_hi]
; =============================================================================
op_jz:
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              ora     0x1002,x
              beq     branch_taken
              iny
              iny
              jmp     .kbank dispatch

; =============================================================================
; 0x12: JNZ Ra, target16  [op][Ra][t_lo][t_hi]
; =============================================================================
op_jnz:
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              ora     0x1002,x
              bne     branch_taken
              iny
              iny
              jmp     .kbank dispatch

branch_taken:
              lda     [0x00],y
              tay
              lda     0x18
              beq     branch_done
              dec     a
              sta     0x18
              beq     op_sched_yield
branch_done:
              jmp     .kbank dispatch

; =============================================================================
; 0x20: ADD_I32 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_add_i32:
              lda     [0x00],y
              iny
              iny
              sta     0x08              ; $08 = Rb, $09 = Rc
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1002,x          ; Rb_hi
              pha
              lda     0x1000,x          ; Rb_lo
              pha
              lda     0x09
              and     ##0x00ff
              ora     0x04
              tax
              clc
              pla
              adc     0x1000,x
              sta     0x08
              pla
              adc     0x1002,x
              pha
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x08
              sta     0x1000,x
              pla
              sta     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; 0x21: SUB_I32 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_sub_i32:
              lda     [0x00],y
              iny
              iny
              sta     0x08              ; $08 = Rb, $09 = Rc
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1002,x          ; Rb_hi
              pha
              lda     0x1000,x          ; Rb_lo
              pha
              lda     0x09
              and     ##0x00ff
              ora     0x04
              tax
              sec
              pla
              sbc     0x1000,x
              sta     0x08
              pla
              sbc     0x1002,x
              pha
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x08
              sta     0x1000,x
              pla
              sta     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; Shared Helpers for Bank $25 Math_ROM.raw Direct JSL
; =============================================================================
load_ab_math:
              lda     [0x00],y          ; A_lo = Rb, A_hi = Rc
              iny
              iny
              sta     0x08
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              sta     long:MATH_REG_A_LO
              lda     0x1002,x
              sta     long:MATH_REG_A_HI
              lda     0x09
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              sta     long:MATH_REG_B_LO
              lda     0x1002,x
              sta     long:MATH_REG_B_HI
              rtl

load_a_math:
              lda     [0x00],y          ; A_lo = Rb
              iny
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              sta     long:MATH_REG_A_LO
              lda     0x1002,x
              sta     long:MATH_REG_A_HI
              rtl

store_math_a:
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     long:MATH_REG_A_LO
              sta     0x1000,x
              lda     long:MATH_REG_A_HI
              sta     0x1002,x
              jmp     .kbank dispatch

store_bool_true:
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     ##0x0001
              sta     0x1000,x
              stz     0x1002,x
              jmp     .kbank dispatch

store_bool_false:
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              stz     0x1000,x
              stz     0x1002,x
              jmp     .kbank dispatch

; --- 0x22..0x25: Integer Math via Bank $25 Math_ROM ---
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
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     long:MATH_REG_R_LO
              sta     0x1000,x
              lda     long:MATH_REG_R_HI
              sta     0x1002,x
              jmp     .kbank dispatch

op_neg_i32:
              jsl     long:load_a_math
              phy
              jsl     long:MATH_I32_NEG
              ply
              jmp     .kbank store_math_a

; --- 0x26..0x2B: Integer Compares via Bank $25 Math_ROM (A = -1, 0, +1) ---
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

; --- 0x30..0x3C: Float32 Math & Compares via Bank $25 Math_ROM ---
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
              lda     [0x00],y
              iny
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              sta     0x08
              lda     0x1002,x
              eor     ##0x8000          ; flip IEEE-754 sign bit
              sta     0x0a
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x08
              sta     0x1000,x
              lda     0x0a
              sta     0x1002,x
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
              lda     0x07
              and     ##0x00ff
              sta     0x1a              ; $1A = caller dst slot
              lda     [0x00],y          ; fid
              iny
              iny
              asl     a
              sta     0x1e              ; $1E = fid * 2
              lda     [0x00],y          ; argc
              iny
              and     ##0x00ff
              sta     0x0a              ; $0A = argc counter

              lda     0x04              ; dp_foff
              clc
              adc     ##0x0100
              sta     0x08              ; $08 = new_foff
              clc
              adc     ##0x0010
              sta     0x1c              ; $1C = arg0 dst offset in bank_frames

              lda     0x0a
              beq     call_no_args

call_arg_loop:
              lda     [0x00],y          ; arg_slot in caller frame
              iny
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x          ; arg_lo
              pha
              lda     0x1002,x          ; arg_hi
              ldx     0x1c
              sta     0x1002,x
              pla
              sta     0x1000,x
              txa
              clc
              adc     ##0x0004
              sta     0x1c
              dec     0x0a
              bne     call_arg_loop

call_no_args:
              ldx     0x08              ; X = new_foff
              tya                       ; Y = ret_ip (0-based)
              sta     0x1000,x          ; new_frame[$00..$01] = ret_ip
              lda     0x1a              ; dst slot in low byte
              xba                       ; move dst to high byte ($03)
              sta     0x1002,x          ; new_frame[$02]=0, new_frame[$03]=dst
              lda     0x1e              ; fid * 2
              lsr     a                 ; fid
              sta     0x1006,x          ; new_frame[$06..$07] = fid (for GC)

              lda     0x08
              sta     0x04              ; switch dp_foff to callee frame

              ldx     0x1e              ; fid * 2
              lda     long:g_goz_func_offsets,x
              tay                       ; Y = callee entry IP (0-based)

              lda     0x18              ; preemption check on recursive loops
              beq     call_done
              dec     a
              sta     0x18
              bne     call_done
              jmp     .kbank op_sched_yield
call_done:
              jmp     .kbank dispatch

; =============================================================================
; 0x41: RET ret_slot  [op][ret_slot]
; =============================================================================
op_ret:
              lda     0x04              ; dp_foff
              and     ##0x0fff
              beq     ret_top_frame

              lda     0x07
              and     ##0x00ff
              beq     ret_no_val
              ora     0x04
              tax
              lda     0x1000,x
              sta     0x08              ; ret_lo
              lda     0x1002,x
              sta     0x0a              ; ret_hi
ret_no_val:
              ldx     0x04
              ldy     0x1000,x          ; restore caller IP
              lda     0x1002,x
              xba
              and     ##0x00ff
              pha                       ; save caller dst slot
              lda     0x04
              sec
              sbc     ##0x0100
              sta     0x04              ; restore caller dp_foff
              pla
              beq     ret_done
              ora     0x04
              tax
              lda     0x08
              sta     0x1000,x
              lda     0x0a
              sta     0x1002,x
ret_done:
              jmp     .kbank dispatch

ret_top_frame:
              lda     0x04
              bne     ret_go_exit
              jmp     .kbank op_halt
ret_go_exit:
              lda     ##0x007f          ; OP_GO_EXIT
              sta     long:g_slow_op
              jmp     .kbank op_sched_call

; =============================================================================
; Slow-Path C-Call Trampoline (PRINT_*, ALLOC, SLICE, STR, MAP, OS_*)
; =============================================================================
op_slow_4b:
              lda     [0x00],y
              iny
              iny
              sta     0x08
              and     ##0x00ff
              sta     long:g_slow_rb
              lda     0x09
              and     ##0x00ff
              sta     long:g_slow_rc
              jmp     .kbank op_slow_2b

op_slow_3b:
              lda     [0x00],y
              iny
              and     ##0x00ff
              sta     long:g_slow_rb
              jmp     .kbank op_slow_2b

op_slow_1b:
              dey
op_slow_2b:
              lda     0x06
              and     ##0x00ff
              sta     long:g_slow_op
              lda     0x07
              and     ##0x00ff
              sta     long:g_slow_ra
              lda     0x04
              sta     long:g_slow_frame

              phy
              lda     0x04
              pha
              lda     0x18
              pha

              ; Restore Calypsi DP & DBR before calling C
              jsl     long:restore_c_dp
              sep     #0x20
              lda     long:g_calypsi_dbr
              pha
              plb
              rep     #0x30

              jsl     long:goz_vm_slow_op

              rep     #0x30
              jsl     long:save_c_dp
              jsl     long:load_vm_dp

              pla
              sta     0x18              ; restore dp_preempt
              pla
              sta     0x04              ; restore dp_foff
              ply                       ; restore Y

              sep     #0x20
              lda     long:g_goz_frame_bank_w
              pha
              plb
              rep     #0x30
              jmp     .kbank dispatch

; =============================================================================
; Scheduler / Channel / Closure / Interface / Defer / Panic Trampoline
; =============================================================================
op_sched_4b:
              lda     [0x00],y
              iny
              iny
              sta     0x08
              and     ##0x00ff
              sta     long:g_slow_rb
              lda     0x09
              and     ##0x00ff
              sta     long:g_slow_rc
              jmp     .kbank op_sched_common

op_sched_3b:
              lda     [0x00],y
              iny
              and     ##0x00ff
              sta     long:g_slow_rb
              jmp     .kbank op_sched_common

op_sched_1b:
              dey
op_sched_common:
              lda     0x06
              and     ##0x00ff
              sta     long:g_slow_op
              lda     0x07
              and     ##0x00ff
              sta     long:g_slow_ra

op_sched_call:
              tya
              sta     long:g_sched_ip
              lda     0x04
              sta     long:g_sched_frame

              jsl     long:restore_c_dp
              sep     #0x20
              lda     long:g_calypsi_dbr
              pha
              plb
              rep     #0x30

              jsl     long:goz_vm_sched_op

              rep     #0x30
              lda     long:g_sched_halt
              bne     sched_do_halt

              jsl     long:save_c_dp
              jsl     long:load_vm_dp

              lda     long:g_sched_frame
              sta     0x04
              lda     long:g_preempt_reload
              sta     0x18

              sep     #0x20
              lda     long:g_goz_frame_bank_w
              pha
              plb
              rep     #0x30

              lda     long:g_sched_ip
              tay
              jmp     .kbank dispatch

sched_do_halt:
              ; Calypsi DP & DBR are already active here
              plb
              pld
              plp
              lda     long:g_sched_rc
              rtl

; =============================================================================
; Non-Contiguous 4-Bank Heap Address Helper (X = frame slot with handle)
; Computes [$0C..$0E] = (dp_hbank[(off >> 16) & 3] << 16) | (off & 0xFFFF)
; =============================================================================
resolve_heap_x:
              sec
              lda     0x1000,x
              sbc     ##0x1000
              sta     0x0c              ; off_lo16
              lda     0x1002,x
              sbc     ##0x0000
              and     ##0x0003
              asl     a
              tax
              lda     0x10,x            ; dp_hbank[idx] from Bank 0 DP!
              sta     0x0e              ; bank byte at $0E (high byte 0 at $0F)
              rtl

; =============================================================================
; 0x61: LOAD32 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_load32:
              lda     [0x00],y
              iny
              and     ##0x00ff
              ora     0x04
              tax                       ; X = foff | Rb
              jsl     long:resolve_heap_x
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax                       ; X = foff | Ra
              lda     [0x0c]
              sta     0x1000,x
              phy
              ldy     ##0x0002
              lda     [0x0c],y
              sta     0x1002,x
              ply
              jmp     .kbank dispatch

; =============================================================================
; 0x62: STORE32 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_store32:
              lda     [0x00],y
              iny
              and     ##0x00ff
              ora     0x04
              pha                       ; save foff | Rb
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax                       ; X = foff | Ra (handle)
              jsl     long:resolve_heap_x
              plx                       ; X = foff | Rb (value)
              lda     0x1000,x
              sta     [0x0c]
              phy
              ldy     ##0x0002
              lda     0x1002,x
              sta     [0x0c],y
              ply
              jmp     .kbank dispatch

; =============================================================================
; 0x63: LOAD8 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_load8:
              lda     [0x00],y
              iny
              and     ##0x00ff
              ora     0x04
              tax
              jsl     long:resolve_heap_x
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              lda     [0x0c]
              and     ##0x00ff
              sta     0x1000,x
              stz     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; 0x64: STORE8 Ra, Rb  [op][Ra][Rb]
; =============================================================================
op_store8:
              lda     [0x00],y
              iny
              and     ##0x00ff
              ora     0x04
              pha                       ; save foff | Rb
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              jsl     long:resolve_heap_x
              plx                       ; X = foff | Rb
              sep     #0x20
              lda     0x1000,x
              sta     [0x0c]
              rep     #0x20
              jmp     .kbank dispatch

; =============================================================================
; 0x65: FIELD_ADDR Ra, Rb, imm8  [op][Ra][Rb][imm8]
; =============================================================================
op_field_addr:
              lda     [0x00],y
              iny
              iny
              sta     0x08              ; $08 = Rb, $09 = imm8
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x09
              and     ##0x00ff
              clc
              adc     0x1000,x
              pha                       ; lo
              lda     0x1002,x
              adc     ##0x0000
              pha                       ; hi
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              pla
              sta     0x1002,x
              pla
              sta     0x1000,x
              jmp     .kbank dispatch

; =============================================================================
; 0x66: INDEX_ADDR1 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_index_addr1:
              lda     [0x00],y
              iny
              iny
              sta     0x08              ; $08 = Rb, $09 = Rc
              and     ##0x00ff
              ora     0x04
              tax
              lda     0x1000,x
              pha                       ; Rb.lo
              lda     0x1002,x
              pha                       ; Rb.hi
              lda     0x09
              and     ##0x00ff
              ora     0x04
              tax
              pla
              sta     0x0a              ; Rb.hi
              pla                       ; Rb.lo
              clc
              adc     0x1000,x
              pha                       ; res.lo
              lda     0x0a
              adc     0x1002,x
              pha                       ; res.hi
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax
              pla
              sta     0x1002,x
              pla
              sta     0x1000,x
              jmp     .kbank dispatch

; =============================================================================
; 0x67: INDEX_ADDR4 Ra, Rb, Rc  [op][Ra][Rb][Rc]
; =============================================================================
op_index_addr4:
              lda     [0x00],y
              iny
              iny
              sta     0x08              ; $08 = Rb, $09 = Rc
              lda     0x09
              and     ##0x00ff
              ora     0x04
              tax                       ; X = foff | Rc
              lda     0x1002,x
              sta     0x0a              ; $0A = Rc.hi
              lda     0x1000,x          ; A = Rc.lo
              asl     a
              rol     0x0a
              asl     a
              rol     0x0a              ; A = (Rc*4).lo, $0A = (Rc*4).hi
              pha
              lda     0x08
              and     ##0x00ff
              ora     0x04
              tax                       ; X = foff | Rb
              pla
              clc
              adc     0x1000,x
              sta     0x08              ; res.lo
              lda     0x0a
              adc     0x1002,x
              sta     0x0a              ; res.hi
              lda     0x07
              and     ##0x00ff
              ora     0x04
              tax                       ; X = foff | Ra
              lda     0x08
              sta     0x1000,x
              lda     0x0a
              sta     0x1002,x
              jmp     .kbank dispatch

; =============================================================================
; Dispatch Table (155 entries: 0x00..0x9A)
; =============================================================================
optab:
              .word   .word0 op_halt ; 0x00
              .word   .word0 op_load_i16 ; 0x01
              .word   .word0 op_load_const ; 0x02
              .word   .word0 op_mov32 ; 0x03
              .word   .word0 op_halt ; 0x04
              .word   .word0 op_halt ; 0x05
              .word   .word0 op_halt ; 0x06
              .word   .word0 op_halt ; 0x07
              .word   .word0 op_halt ; 0x08
              .word   .word0 op_halt ; 0x09
              .word   .word0 op_halt ; 0x0A
              .word   .word0 op_halt ; 0x0B
              .word   .word0 op_halt ; 0x0C
              .word   .word0 op_halt ; 0x0D
              .word   .word0 op_halt ; 0x0E
              .word   .word0 op_halt ; 0x0F
              .word   .word0 op_jmp ; 0x10
              .word   .word0 op_jz ; 0x11
              .word   .word0 op_jnz ; 0x12
              .word   .word0 op_halt ; 0x13
              .word   .word0 op_halt ; 0x14
              .word   .word0 op_halt ; 0x15
              .word   .word0 op_halt ; 0x16
              .word   .word0 op_halt ; 0x17
              .word   .word0 op_halt ; 0x18
              .word   .word0 op_halt ; 0x19
              .word   .word0 op_halt ; 0x1A
              .word   .word0 op_halt ; 0x1B
              .word   .word0 op_halt ; 0x1C
              .word   .word0 op_halt ; 0x1D
              .word   .word0 op_halt ; 0x1E
              .word   .word0 op_halt ; 0x1F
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
              .word   .word0 op_halt ; 0x2C
              .word   .word0 op_halt ; 0x2D
              .word   .word0 op_halt ; 0x2E
              .word   .word0 op_halt ; 0x2F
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
              .word   .word0 op_halt ; 0x3D
              .word   .word0 op_halt ; 0x3E
              .word   .word0 op_halt ; 0x3F
              .word   .word0 op_call ; 0x40
              .word   .word0 op_ret ; 0x41
              .word   .word0 op_halt ; 0x42
              .word   .word0 op_halt ; 0x43
              .word   .word0 op_halt ; 0x44
              .word   .word0 op_halt ; 0x45
              .word   .word0 op_halt ; 0x46
              .word   .word0 op_halt ; 0x47
              .word   .word0 op_halt ; 0x48
              .word   .word0 op_halt ; 0x49
              .word   .word0 op_halt ; 0x4A
              .word   .word0 op_halt ; 0x4B
              .word   .word0 op_halt ; 0x4C
              .word   .word0 op_halt ; 0x4D
              .word   .word0 op_halt ; 0x4E
              .word   .word0 op_halt ; 0x4F
              .word   .word0 op_slow_2b ; 0x50
              .word   .word0 op_slow_2b ; 0x51
              .word   .word0 op_slow_2b ; 0x52
              .word   .word0 op_slow_1b ; 0x53
              .word   .word0 op_slow_1b ; 0x54
              .word   .word0 op_halt ; 0x55
              .word   .word0 op_halt ; 0x56
              .word   .word0 op_halt ; 0x57
              .word   .word0 op_halt ; 0x58
              .word   .word0 op_halt ; 0x59
              .word   .word0 op_halt ; 0x5A
              .word   .word0 op_halt ; 0x5B
              .word   .word0 op_halt ; 0x5C
              .word   .word0 op_halt ; 0x5D
              .word   .word0 op_halt ; 0x5E
              .word   .word0 op_halt ; 0x5F
              .word   .word0 op_slow_4b ; 0x60
              .word   .word0 op_load32 ; 0x61
              .word   .word0 op_store32 ; 0x62
              .word   .word0 op_load8 ; 0x63
              .word   .word0 op_store8 ; 0x64
              .word   .word0 op_field_addr ; 0x65
              .word   .word0 op_index_addr1 ; 0x66
              .word   .word0 op_index_addr4 ; 0x67
              .word   .word0 op_slow_4b ; 0x68
              .word   .word0 op_slow_3b ; 0x69
              .word   .word0 op_slow_4b ; 0x6A
              .word   .word0 op_slow_3b ; 0x6B
              .word   .word0 op_slow_3b ; 0x6C
              .word   .word0 op_slow_2b ; 0x6D
              .word   .word0 op_halt ; 0x6E
              .word   .word0 op_halt ; 0x6F
              .word   .word0 op_sched_3b ; 0x70
              .word   .word0 op_sched_4b ; 0x71
              .word   .word0 op_sched_3b ; 0x72
              .word   .word0 op_sched_3b ; 0x73
              .word   .word0 op_slow_3b ; 0x74
              .word   .word0 op_slow_4b ; 0x75
              .word   .word0 op_slow_4b ; 0x76
              .word   .word0 op_slow_4b ; 0x77
              .word   .word0 op_slow_3b ; 0x78
              .word   .word0 op_sched_4b ; 0x79
              .word   .word0 op_sched_4b ; 0x7A
              .word   .word0 op_sched_4b ; 0x7B
              .word   .word0 op_sched_4b ; 0x7C
              .word   .word0 op_sched_4b ; 0x7D
              .word   .word0 op_sched_4b ; 0x7E
              .word   .word0 op_sched_1b ; 0x7F
              .word   .word0 op_sched_4b ; 0x80
              .word   .word0 op_sched_3b ; 0x81
              .word   .word0 op_sched_3b ; 0x82
              .word   .word0 op_sched_3b ; 0x83
              .word   .word0 op_sched_3b ; 0x84
              .word   .word0 op_sched_1b ; 0x85
              .word   .word0 op_slow_4b ; 0x86
              .word   .word0 op_slow_4b ; 0x87
              .word   .word0 op_slow_4b ; 0x88
              .word   .word0 op_slow_2b ; 0x89
              .word   .word0 op_halt ; 0x8A
              .word   .word0 op_halt ; 0x8B
              .word   .word0 op_halt ; 0x8C
              .word   .word0 op_halt ; 0x8D
              .word   .word0 op_halt ; 0x8E
              .word   .word0 op_halt ; 0x8F
              .word   .word0 op_slow_4b ; 0x90
              .word   .word0 op_slow_4b ; 0x91
              .word   .word0 op_slow_4b ; 0x92
              .word   .word0 op_slow_4b ; 0x93
              .word   .word0 op_slow_4b ; 0x94
              .word   .word0 op_slow_4b ; 0x95
              .word   .word0 op_slow_4b ; 0x96
              .word   .word0 op_slow_4b ; 0x97
              .word   .word0 op_slow_4b ; 0x98
              .word   .word0 op_slow_4b ; 0x99
              .word   .word0 op_slow_2b ; 0x9A
