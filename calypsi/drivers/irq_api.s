#include "macros.h"

              .extern _Dp
              .extern _NearBaseAddress

IRQV4_FAR:    .equlab 0x00A4EA
ISR_DP_BASE:  .equlab 0x1100

; ============================================================================
; Far RAM state & JML trampolines (no self-modifying code in farcode)
; ============================================================================
              .section zfar, bss
_neo_irq_installed:
              .space  1
_neo_irq_saved_vec:
              .space  3

; 4-byte JML slot used by `jsl _neo_c_irq_call_slot` to invoke the C handler
_neo_c_irq_call_slot:
              .space  4

; 4-byte JML slot used to tail-chain to the previous IRQV4_FAR vector
_neo_c_irq_chain_slot:
              .space  4

; ============================================================================
; Native 65C816 IRQV4_FAR Trampoline
;   Monitor IRQV3 saves/restores C, X, Y, DPR, DBR and executes RTI.
;   We switch D=$1100 (dedicated ISR DirectPage) and DBR=$01 (NearRAM) so
;   C code in `handler()` cannot corrupt main-thread _Dp ($0200) or MathROM ($1000).
; ============================================================================
              .section farcode, text
_neo_c_irq_trampoline:
              rep     #0x38
              lda     ##ISR_DP_BASE
              tcd
              sep     #0x20
              lda     #.byte2 _NearBaseAddress
              pha
              plb
              rep     #0x20
              jsl     long:_neo_c_irq_call_slot
              jmp     long:_neo_c_irq_chain_slot

; ============================================================================
; void neo_irq_install(neo_irq_handler_t handler)
;   Calypsi large-model 32-bit far pointer arg in _Dp+0..2 (lo, hi, bank)
; ============================================================================
              .public neo_irq_install
neo_irq_install:
              php
              sei
              sep     #0x20

              ; Calypsi large-model far-pointer arg in _Dp+0..2 (lo, hi, bank)
              lda     #0x5C
              sta     long:_neo_c_irq_call_slot+0
              lda     dp:.tiny(_Dp+0)
              sta     long:_neo_c_irq_call_slot+1
              lda     dp:.tiny(_Dp+1)
              sta     long:_neo_c_irq_call_slot+2
              lda     dp:.tiny(_Dp+2)
              sta     long:_neo_c_irq_call_slot+3

              ; Already installed? Done (just replaced C handler)
              lda     long:_neo_irq_installed
              bne     inst_done$

              ; Save current 3-byte IRQV4_FAR vector into saved_vec & chain_slot
              lda     #0x5C
              sta     long:_neo_c_irq_chain_slot+0
              lda     long:IRQV4_FAR+0
              sta     long:_neo_irq_saved_vec+0
              sta     long:_neo_c_irq_chain_slot+1
              lda     long:IRQV4_FAR+1
              sta     long:_neo_irq_saved_vec+1
              sta     long:_neo_c_irq_chain_slot+2
              lda     long:IRQV4_FAR+2
              sta     long:_neo_irq_saved_vec+2
              sta     long:_neo_c_irq_chain_slot+3

              ; Point IRQV4_FAR to _neo_c_irq_trampoline
              lda     #.byte0 _neo_c_irq_trampoline
              sta     long:IRQV4_FAR+0
              lda     #.byte1 _neo_c_irq_trampoline
              sta     long:IRQV4_FAR+1
              lda     #.byte2 _neo_c_irq_trampoline
              sta     long:IRQV4_FAR+2

              lda     #1
              sta     long:_neo_irq_installed
inst_done$:
              plp
              rtl

; ============================================================================
; void neo_irq_uninstall(void)
; ============================================================================
              .public neo_irq_uninstall
neo_irq_uninstall:
              php
              sei
              sep     #0x20
              lda     long:_neo_irq_installed
              beq     uninst_done$

              lda     long:_neo_irq_saved_vec+0
              sta     long:IRQV4_FAR+0
              lda     long:_neo_irq_saved_vec+1
              sta     long:IRQV4_FAR+1
              lda     long:_neo_irq_saved_vec+2
              sta     long:IRQV4_FAR+2

              lda     #0
              sta     long:_neo_irq_installed
uninst_done$:
              plp
              rtl

; ============================================================================
; uint8_t neo_irq_disable(void)
; ============================================================================
              .public neo_irq_disable
neo_irq_disable:
              php
              sei
              sep     #0x20
              pla
              rep     #0x20
              and     #0x00FF
              rtl

; ============================================================================
; void neo_irq_restore(uint8_t saved_p)  (arg in A)
; ============================================================================
              .public neo_irq_restore
neo_irq_restore:
              sep     #0x20
              pha
              plp
              rtl
