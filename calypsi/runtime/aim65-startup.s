#include "macros.h"

              .rtmodel cstartup,"aim65neo"
              .rtmodel version,"1"

              .section stack
              .section heap
              .section data_init_table

              .extern _DirectPageStart
              .extern _NearBaseAddress
              .extern _Dp, _Vfp
              .extern _InitialStack, _InitialDP, _InitialDBR
              .extern __initialize_sections
              .extern __initialize_global_streams
              .extern __heap_initialize, __default_heap
              .extern _neo_init_args, _neo_argv
              .extern main, exit

; ============================================================================
; Section 2: Program Entry (__program_start at $02:0000)
; ============================================================================
              .section code, noroot, noreorder
              .public __program_root_section
              .public __program_start

__program_root_section:
__program_start:
              clc
              xce
              rep     #0x38

              ; Capture caller SP and DP BEFORE switching to C stack
              tsx
              tdc
              tay

              ; Switch to C stack ($00:0FFF) so Monitor/SD-DOS stack ($01xx) is untouched
              lda     ##(.sectionEnd stack - 1)
              tcs

              ; Push caller SP, DP, and DBR onto C stack across __initialize_sections
              ; (because _Initial* reside in zfar, which __initialize_sections zeroes!)
              phx                         ; Caller SP (16-bit)
              phy                         ; Caller DP (16-bit)
              sep     #0x20
              phb                         ; Caller DBR (8-bit; $1F when launched from SD-DOS)
              rep     #0x20

              ; Initialize C Direct Page ($00:0200), _Vfp, and DBR (_NearBaseAddress = $01)
              lda     ##_DirectPageStart
              tcd
              lda     ##.word2 _NearBaseAddress
              stz     dp:.tiny(_Vfp)
              xba
              pha
              plb
              plb

              call    __low_level_init

; ============================================================================
; Section 3: Data & zfar/zbss Initialization
; ============================================================================
              .section code, root, noreorder
              .pubweak __data_initialization_needed
__data_initialization_needed:
              lda     ##.word2 (.sectionEnd data_init_table)
              sta     dp:.tiny(_Dp+6)
              lda     ##.word0 (.sectionEnd data_init_table)
              sta     dp:.tiny(_Dp+4)
              lda     ##.word2 (.sectionStart data_init_table)
              sta     dp:.tiny(_Dp+2)
              lda     ##.word0 (.sectionStart data_init_table)
              sta     dp:.tiny(_Dp+0)
              call    __initialize_sections

              ; Persist caller DBR, DP, and SP into zfar AFTER __initialize_sections zeroes zfar!
              .section code, root, noreorder
              sep     #0x20
              pla
              sta     long:_InitialDBR
              rep     #0x20
              pla
              sta     long:_InitialDP
              pla
              sta     long:_InitialStack

; ============================================================================
; Section 4 & 5: Global Streams & Heap Initialization
; ============================================================================
              .section code, noroot, noreorder
              .pubweak __call_initialize_global_streams
__call_initialize_global_streams:
              call    __initialize_global_streams

              .section code, noroot, noreorder
              .pubweak __call_heap_initialize
__call_heap_initialize:
              lda     ##.word2 (.sectionStart heap)
              sta     dp:.tiny(_Dp+6)
              lda     ##.word0 (.sectionStart heap)
              sta     dp:.tiny(_Dp+4)
              lda     ##.word2 __default_heap
              sta     dp:.tiny(_Dp+2)
              lda     ##.word0 __default_heap
              sta     dp:.tiny(_Dp+0)
              ldx     ##.word2 (.sectionSize heap)
              lda     ##.word0 (.sectionSize heap)
              call    __heap_initialize

; ============================================================================
; Section 6: Call main() and exit()
; ============================================================================
              .section code, root, noreorder
              call    _neo_init_args
              pha
              lda     long:_neo_argv
              sta     dp:.tiny(_Dp+0)
              lda     long:_neo_argv+2
              sta     dp:.tiny(_Dp+2)
              pla
              call    main
              jump    exit

; ============================================================================
; Section 7 & 8: Default __low_level_init and _neo_exit_restore
; ============================================================================
              .section libcode, noroot
              .pubweak __low_level_init
__low_level_init:
              return

              .section libcode, noroot
              .public _neo_exit_restore
_neo_exit_restore:
              clc
              xce
              rep     #0x38
              tax                         ; Preserve exitCode across DP/SP/DBR restore
              lda     long:_InitialDP
              tcd
              lda     long:_InitialStack
              tcs
              sep     #0x20
              lda     long:_InitialDBR
              pha
              plb
              txa                         ; Return low 8 bits of exitCode in A
              sep     #0x30
              rtl
