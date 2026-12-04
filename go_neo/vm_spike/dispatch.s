; =============================================================================
; Phase 0 65C816 VM Dispatch Spike (Calypsi as65816 syntax)
;   Native mode: m=0, x=0 (16-bit A, X, Y)
;   D   = Active frame base in Bank 0 ($2000-$9F00, 256-byte aligned)
;   Y   = Bytecode IP (offset in DBR)
;   DBR = Bytecode bank ($01)
; =============================================================================

              .public vm_spike_run

              .section code
vm_spike_run:
              php
              rep     #0x30             ; 16-bit A, X, Y
              phd
              phb

              lda     #0x2000           ; Active frame base in Bank 0
              tcd
              ldy     #fib30_bc

dispatch:
              lda     0,y               ; 5  A_lo = op, A_hi = Ra
              iny                       ; 2
              iny                       ; 2
              sta     0x0c              ; 4  $0C = op, $0D = Ra
              and     #0x00ff           ; 3
              asl     a                 ; 2
              tax                       ; 2
              jmp     (optab,x)         ; 6

; --- 0x01: LOAD_I16 Ra, imm16 (4 bytes: [01][Ra][lo][hi]) ---
op_load_i16:
              lda     0x0d
              and     #0x00ff
              tax
              lda     0,y
              iny
              iny
              sta     0,x
              stz     2,x
              jmp     dispatch

; --- 0x02: MOV32 Ra, Rb (3 bytes: [02][Ra][Rb]) ---
op_mov32:
              lda     0,y
              iny
              and     #0x00ff
              tax
              lda     0,x
              sta     0x0e
              lda     2,x
              pha
              lda     0x0d
              and     #0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     dispatch

; --- 0x11: JMP target16 (3 bytes: [11][lo][hi]) ---
op_jmp:
              dey
              lda     0,y
              tay
              jmp     dispatch

; --- 0x20: ADD3_I32 Ra, Rb, Rc (4 bytes: [20][Ra][Rb][Rc]) ---
op_add3_i32:
              lda     0,y
              iny
              iny
              sta     0x0e
              and     #0x00ff
              tax
              lda     2,x
              pha
              lda     0,x
              pha
              lda     0x0f
              and     #0x00ff
              tax
              clc
              pla
              adc     0,x
              sta     0x0e
              pla
              adc     2,x
              pha
              lda     0x0d
              and     #0x00ff
              tax
              lda     0x0e
              sta     0,x
              pla
              sta     2,x
              jmp     dispatch

; --- 0x21: ADD2_I32 Ra, Rb (3 bytes: [21][Ra][Rb]) ---
op_add2_i32:
              lda     0,y
              iny
              and     #0x00ff
              tax
              lda     0,x
              sta     0x0e
              lda     2,x
              pha
              lda     0x0d
              and     #0x00ff
              tax
              clc
              lda     0,x
              adc     0x0e
              sta     0,x
              pla
              adc     2,x
              sta     2,x
              jmp     dispatch

; --- 0x00: HALT ---
op_halt:
              plb
              pld
              plp
              rtl

optab:
              .word   op_halt           ; 0x00
              .word   op_load_i16       ; 0x01
              .word   op_mov32          ; 0x02

fib30_bc:
              .byte   0x01, 0x10, 0x1e, 0x00    ; LOAD_I16 $10, 30
              .byte   0x01, 0x14, 0x00, 0x00    ; LOAD_I16 $14, 0
              .byte   0x01, 0x18, 0x01, 0x00    ; LOAD_I16 $18, 1
              .byte   0x01, 0x1c, 0x00, 0x00    ; LOAD_I16 $1C, 0
              .byte   0x01, 0x24, 0x01, 0x00    ; LOAD_I16 $24, 1
              .byte   0x00                      ; HALT
