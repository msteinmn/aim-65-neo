; ============================================================================
; AIM-65 NEO MicroPython — 24-bit IRQV4_FAR VIA Interrupt Service Routine
; ============================================================================
; Installed on IRQV4_FAR ($00:A4EA). Monitor prologue/epilogue saves and
; restores 16-bit C/X/Y/DPR/DBR and executes RTI. This ISR runs in Native
; Mode (E=0, I=1), checks armed VIA sources (CA2/CB1/CB2/T2), clears them
; in VIA_IFR, records them in neo_via_irq_pending, and tail-chains via JML.
;
; VIA Timer 2 (IFR bit 5 = $20) has no hardware auto-reload latch, so this
; ISR decrements a 16-bit sub-tick counter (neo_t2_ticks_rem) and reloads
; T2CL/T2CH in assembly before latching $20 into neo_via_irq_pending.

                .public neo_via_irq_isr
                .public neo_via_irq_enabled
                .public neo_via_irq_pending
                .public neo_via_irq_chain_jml
                .public neo_t2_reload_lo
                .public neo_t2_reload_hi
                .public neo_t2_ticks_reload
                .public neo_t2_ticks_rem
                .public neo_t2_periodic

VIA_T2CL_ADDR   .equ 0x00A808
VIA_T2CH_ADDR   .equ 0x00A809
VIA_IFR_ADDR    .equ 0x00A80D
VIA_IER_ADDR    .equ 0x00A80E

                .section far, data
neo_via_irq_enabled:
                .byte 0x00
neo_via_irq_pending:
                .byte 0x00
neo_via_irq_chain_jml:
                .byte 0x5C, 0x00, 0x00, 0x00    ; Patched at install: JML prev_irqv4_far
neo_t2_reload_lo:
                .byte 0x00
neo_t2_reload_hi:
                .byte 0x00
neo_t2_ticks_reload:
                .word 0x0001
neo_t2_ticks_rem:
                .word 0x0001
neo_t2_periodic:
                .byte 0x00

                .section farcode, text
neo_via_irq_isr:
                SEP #0x20                       ; 8-bit A
                LDA long:VIA_IFR_ADDR
                AND long:neo_via_irq_enabled
                BEQ chain$

                STA long:VIA_IFR_ADDR           ; Clear triggered VIA IFR bit(s)

                ; Latch non-T2 bits (CA2/CB1/CB2) immediately
                PHA
                AND #0xDF                       ; Mask out T2 (bit 5)
                BEQ check_t2$
                ORA long:neo_via_irq_pending
                STA long:neo_via_irq_pending

check_t2$:      PLA
                AND #0x20                       ; VIA Timer 2 triggered?
                BEQ chain$

                ; 16-bit decrement of neo_t2_ticks_rem
                REP #0x20                       ; 16-bit A
                LDA long:neo_t2_ticks_rem
                DEC A
                STA long:neo_t2_ticks_rem
                BNE t2_reload_hw$               ; More sub-ticks remaining

                ; Period elapsed: latch T2 pending bit for VM scheduler
                SEP #0x20
                LDA long:neo_via_irq_pending
                ORA #0x20
                STA long:neo_via_irq_pending

                ; Periodic mode? Reload sub-tick counter and restart T2
                LDA long:neo_t2_periodic
                BEQ t2_oneshot_stop$

                REP #0x20
                LDA long:neo_t2_ticks_reload
                STA long:neo_t2_ticks_rem

t2_reload_hw$:  SEP #0x20
                LDA long:neo_t2_reload_lo
                STA long:VIA_T2CL_ADDR
                LDA long:neo_t2_reload_hi
                STA long:VIA_T2CH_ADDR          ; Starts next T2 countdown & clears IFR bit 5
                BRA chain$

t2_oneshot_stop$:
                LDA #0x20
                STA long:VIA_IER_ADDR           ; Disable T2 IRQ
                LDA long:neo_via_irq_enabled
                AND #0xDF
                STA long:neo_via_irq_enabled

chain$:         JMP long:neo_via_irq_chain_jml  ; Tail-chain to next IRQV4_FAR handler
