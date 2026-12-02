; =============================================================================
; entry.s
;
; Fixed editor entry points at $204000 (cold) and $204004 (warm).
;
; Monitor trampolines:
;   Cold start: JSL editor_boot       ($204000)
;   Warm start: JSL editor_warm_boot  ($204004)
; =============================================================================

    #include "editor_defs.h"

    .section entry, text, root, noreorder

    .public editor_boot
    .public editor_warm_boot

    .extern editor_main
    .extern editor_warm
    .extern line_table

; $204000: Cold Start (4 bytes: 3-byte BRL + 1-byte RTL)
editor_boot:
    brl cold_entry
    rtl

; $204004: Warm Start (4 bytes: 3-byte BRL + 1-byte RTL)
editor_warm_boot:
    brl warm_entry
    rtl

cold_entry:
    cld                     ; binary mode
    sep #0x30               ; 8-bit A/X/Y before saving DBR
    phb                     ; save caller DBR ($00)
    lda #.byte2 line_table  ; linker resolves System_BSS bank ($1F) dynamically
    pha
    plb                     ; DBR = $1F
    rep #0x30               ; 16-bit A/X/Y for editor

    jsr .kbank editor_main

    sep #0x30               ; restore 8-bit A/X/Y for Monitor
    plb                     ; restore caller DBR ($00)
    rtl

warm_entry:
    cld                     ; binary mode
    sep #0x30               ; 8-bit A/X/Y before saving DBR
    phb                     ; save caller DBR ($00)
    lda #.byte2 line_table  ; linker resolves System_BSS bank ($1F) dynamically
    pha
    plb                     ; DBR = $1F
    rep #0x30               ; 16-bit A/X/Y for editor

    jsr .kbank editor_warm

    sep #0x30               ; restore 8-bit A/X/Y for Monitor
    plb                     ; restore caller DBR ($00)
    rtl
