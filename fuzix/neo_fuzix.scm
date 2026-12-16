(define memories
  '(
    (memory DirectPage (address (#x000000 . #x0000ff)) (type ram)
      (section (registers ztiny)))

    (memory KernelStack (address (#x000200 . #x0003ff)) (type ram)
      (section stack))

    ;; $001000 - $00105F reserved for Shared Math ROM Direct Page ($00105F = MATH_FPU_MODE)
    (memory KernelLow (address (#x001060 . #x009fff)) (type rom)
      (section code cdata switch data_init_table idata))

    ;; $00A000 - $00AFFF reserved for AIM-65 NEO I/O (CPLD, SD, VIA, DUART)

    (memory KernelHighCode (address (#x00b000 . #x00cf9f)) (type rom)
      (section code cdata switch data_init_table idata))

    (memory KernelHighBss (address (#x00cfa0 . #x00ffe3)) (type ram)
      (section data zdata bss zbss common))

    (memory Vectors (address (#x00ffe4 . #x00ffff)) (type rom)
      (section (native_vectors #x00ffe4) (emu_vectors #x00fff0)))

    (base-address _DirectPageStart DirectPage 0)
    (block stack (size #x0200))
  ))
