;; =============================================================================
;; CALYPSI LINKER CONFIGURATION FOR MICROPYTHON ON AIM-65 NEO
;; Target: --code-model=large --data-model=large --hosted --cstartup=aim65neo
;; =============================================================================

(define memories
  '(
    ;; Bank $00 Direct Page ($00:0200 - $00:02FF, 256 bytes aligned)
    (memory DirectPage
      (address (#x000200 . #x0002ff))
      (type ram)
      (section (registers ztiny tiny)))

    ;; Bank $00 C Hardware Stack ($00:0300 - $00:8FFF, ~35 KB safely below $A000 I/O)
    (memory LoStack
      (address (#x000300 . #x008fff))
      (type ram)
      (section stack))

    ;; Bank $01 Near RAM ($01:0000 - $01:FFFF, pointed to by DBR)
    (memory NearRAM
      (address (#x010000 . #x01ffff))
      (placement-group near-bits   (section near cnear))
      (placement-group near-nobits (section znear)))

    ;; Bank $02 Startup Entry ($02:0000 - $02:0FFF, deterministic SD-DOS entry)
    (memory UserRAM_Entry
      (address (#x020000 . #x020fff))
      (type rom)
      (section (code #x020000)))

    ;; Per-bank 64 KB Program & Initialized Far Data ($02:1000 - $0D:FFFF)
    ;; Split on 64 KB bank boundaries so no farcode function crosses a .kbank page.
    (memory Bank02 (address (#x021000 . #x02ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank03 (address (#x030000 . #x03ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank04 (address (#x040000 . #x04ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank05 (address (#x050000 . #x05ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank06 (address (#x060000 . #x06ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank07 (address (#x070000 . #x07ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank08 (address (#x080000 . #x08ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank09 (address (#x090000 . #x09ffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank0A (address (#x0a0000 . #x0affff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank0B (address (#x0b0000 . #x0bffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank0C (address (#x0c0000 . #x0cffff)) (section farcode cfar far cdata switch data_init_table))
    (memory Bank0D (address (#x0d0000 . #x0dffff)) (section farcode cfar far cdata switch data_init_table))

    ;; Far BSS ($0E:0000 - $0F:FFFF, 128 KB uninitialized far data)
    ;; Kept separate from initialized 'far' sections so ln65816 never mixes bits & BSS.
    (memory FarBSS
      (address (#x0e0000 . #x0fffff))
      (type ram)
      (section zfar))

    ;; Note: SRAM Banks $10 - $1D ($10:0000 - $1D:FFFF, 896 KB) are reserved for
    ;; MicroPython's split GC heap in port/main.c.

    ;; Bank $1E C Dynamic Heap ($1E:0000 - $1E:FFFF, 64 KB for C malloc/stdio;
    ;; Bank $1F remains reserved for SD-DOS)
    (memory HeapRAM
      (address (#x1e0000 . #x1effff))
      (type ram)
      (section heap))

    (block stack (size #x8000))
    (block heap  (size #xf000))

    (base-address _DirectPageStart DirectPage 0)
    (base-address _NearBaseAddress NearRAM    0)
  )
)
