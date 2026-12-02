;; =============================================================================
;; CALYPSI LINKER CONFIGURATION FILE FOR AIM-65 NEO USER C APPLICATIONS
;; Target: --code-model=large --data-model=large --hosted --cstartup=aim65neo
;; =============================================================================

(define memories
  '(
    ;; Bank $00 Direct Page ($00:0200 - $00:02FF, 256 bytes aligned)
    (memory DirectPage
      (address (#x000200 . #x0002ff))
      (type ram)
      (section (registers ztiny tiny)))

    ;; Bank $00 C Hardware Stack ($00:0300 - $00:0fff, safely below $4000 overlay)
    (memory LoStack
      (address (#x000300 . #x000fff))
      (type ram)
      (section stack))

    ;; Bank $01 Near RAM ($01:0000 - $01:ffff, pointed to by DBR)
    (memory NearRAM
      (address (#x010000 . #x01ffff))
      (placement-group near-bits   (section near cnear))
      (placement-group near-nobits (section znear)))

    ;; Bank $02 Startup Entry ($02:0000 - $02:0fff, deterministic entry point)
    (memory UserRAM_Entry
      (address (#x020000 . #x020fff))
      (type rom)
      (section (code #x020000)))

    ;; Bank $02 Remainder ($02:1000 - $02:ffff)
    (memory UserRAM_Bank02
      (address (#x021000 . #x02ffff))
      (type ANY))

    ;; Bank $03 C Dynamic Heap ($03:0000 - $03:ffff, 64 KB dedicated heap bank)
    (memory HeapRAM
      (address (#x030000 . #x03ffff))
      (type ram)
      (section heap))

    ;; Extended User RAM Banks $04 - $1E ($04:0000 - $1E:ffff; Bank $1F reserved for SD-DOS)
    (memory UserRAM
      (address (#x040000 . #x1effff))
      (type ANY))

    (block stack (size #x0d00))
    (block heap  (size #xf000))

    (base-address _DirectPageStart DirectPage 0)
    (base-address _NearBaseAddress NearRAM    0)
  )
)
