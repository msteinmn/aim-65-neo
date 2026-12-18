(define memories
  '(
    (memory DirectPage (address (#x000000 . #x0000ff)) (type ram)
      (section (registers ztiny)))

    (memory KernelStack (address (#x000200 . #x0003ff)) (type ram)
      (section stack))

    ;; $001000 - $00105F reserved for Shared Math ROM Direct Page ($00105F = MATH_FPU_MODE)
    ;; Bank 0 constants, switch tables (read via DBR=$00), and vector/reset trampolines
    (memory KernelBank0Const (address (#x001060 . #x001fff)) (type rom)
      (section bank0_tramp cdata switch))

    ;; Bank 0 Kernel RAM low window (32 KiB contiguous for bufpool[])
    (memory KernelLowRam (address (#x002000 . #x009fff)) (type ram)
      (section zbufpool))

    ;; $00A000 - $00AFFF: AIM-65 NEO I/O + Bank 0 SRAM ($A100-$A7FF used by devtty.c MUX/TTY rings)

    ;; Bank 0 Kernel RAM high window (~20 KiB)
    (memory KernelHighRam (address (#x00b000 . #x00ffe3)) (type ram)
      (section data zdata bss zbss common))

    (memory Vectors (address (#x00ffe4 . #x00ffff)) (type rom)
      (section (native_vectors #x00ffe4) (emu_vectors #x00fff0)))

    ;; Flash Bank $27 XIP Kernel Code (60 KiB: $27:1000-$27:FFFF; $27:0000-$27:0FFF holds FZ81 header + Bank 0 copy payload)
    (memory FlashCode (address (#x271000 . #x27ffff)) (type rom)
      (section compactcode code idata data_init_table))

    (base-address _DirectPageStart DirectPage 0)
    (block stack (size #x0200))
  ))
