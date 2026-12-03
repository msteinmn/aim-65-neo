;; =============================================================================
;; CALYPSI LINKER SCRIPT FOR HAND-TUNED MATH ROM PRIMITIVES & TRANSCENDENTALS
;; Linked into build/rom/math_opt.raw and merged into Math_ROM.raw at $25:1000
;;   $25:1000-$101F : 32-byte dispatch header (16 vectors)
;;   $25:1020-$17FF : Phase 4 core FP primitives (opt_fmul/fadd/fsub/fdiv)
;;   $25:1800-$1FFF : Phase 4 quarter-square tables (2,046 B)
;;   $25:2000-$2FFF : Phase 5 transcendental routines (fp_trans.s)
;;   $25:3000-$3FFF : Phase 5 transcendental lookup tables (trans_tbl.inc)
;; =============================================================================

(define memories
  '(
    (memory MathOptROM
      (address (#x251000 . #x253fff))
      (type rom)
      (section
        (math_opt_hdr    #x251000)
        (math_opt_code   #x251020)
        (math_opt_tbl    #x251800)
        (math_trans_code #x252000)
        (math_trans_tbl  #x253000)))
  )
)
