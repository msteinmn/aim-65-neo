;; =============================================================================
;; CALYPSI LINKER CONFIGURATION FILE FOR AIM-65 NEO (ln65816)
;; =============================================================================

(define memories
  '(
    ;; --- Bank 0: Direct Page (Zero Page) limited to #x0000d0 . #x0000fe ---
    (memory DirectPage
      (address (#x0000d0 . #x0000fe))
      (type ram)
      (qualifier near)
      (section direct_page))

    ;; --- Bank 0: CPU Stack ---
    (memory HardwareStack
      (address (#x000100 . #x0001ff))
      (type ram)
      (qualifier near)
      (section stack))

    ;; --- Bank 0: System RAM ($0200 - $9FFF) ---
    (memory Bank0RAM
      (address (#x000200 . #x009fff))
      (type ram)
      (qualifier near)
      (section data bss heap))

    ;; --- Bank 0: Active Language RAM Window ($B000 -$DFFF) ---
    (memory Bank0_LanguageRAM
      (address (#x00b000 . #x00dfff))
      (type ram)
      (qualifier near)
      (section language_ram))

    ;; --- Bank 0: Native Monitor ROM & Trampolines ($E000 -$FFFF) ---
    ;; Relocated at $00E000-$00FFFF; also scattered into Flash Bank $20 ($20E000)
    (memory MonitorROM
      (address (#x00e000 . #x00ffff))
      (scatter-to flash_monitor)
      (section monitor_bridge monitor_code monitor_rodata rodata text)
      (section (calypsi_api_ext         #x00ff7c))
      (section (calypsi_api_table       #x00ff84))
      (section (monitor_trampolines     #x00ff80))
      (section (monitor_native_vectors  #x00ffe4))
      (section (monitor_vectors         #x00fffa)))

    ;; =========================================================================
    ;; BANK 0 RUNTIME OVERLAY SLOTS (Relocated at $004000 / $00B000 / $00D000,
    ;; Scattered to Flash Bank Memories $21-$25 Below)
    ;; =========================================================================

    (memory Slot_Basic
      (address (#x00b000 . #x00cfff))
      (scatter-to flash_basic)
      (section basic_rom))

    (memory Slot_Assembler
      (address (#x00d000 . #x00dfff))
      (scatter-to flash_assembler)
      (section assembler_rom))

    (memory Slot_Forth
      (address (#x00b000 . #x00cfff))
      (scatter-to flash_forth)
      (section forth_rom))

    (memory Slot_Mathpack
      (address (#x00d000 . #x00dfff))
      (scatter-to flash_mathpack)
      (section mathpack_rom))

    (memory Slot_PL65
      (address (#x00b000 . #x00cfff))
      (scatter-to flash_pl65)
      (section pl65_rom))

    (memory Slot_Pascal16K
      (address (#x004000 . #x007fff))
      (scatter-to flash_pascal16k)
      (section pascal_16k_rom))

    (memory Slot_PascalP6
      (address (#x00b000 . #x00bfff))
      (scatter-to flash_pascalp6)
      (section pascal_p6_rom))

    ;; =========================================================================
    ;; FLASH BANK $20 ($200000 - $20FFFF) — UNIFIED SYSTEM FIRMWARE
    ;;   $200000 - $203FFF : Native SD-DOS
    ;;   $204000 - $207FFF : Native Editor
    ;;   $20E000 - $20FFFF : Monitor ROM (boot overlay + shadow copy source)
    ;; =========================================================================
    (memory Bank20_SD_DOS
      (address (#x200000 . #x204fff))
      (type rom)
      (qualifier near)
      (section sd_dos_rom compactcode cnear switch))

    (memory Bank20_Editor
      (address (#x205000 . #x207fff))
      (type rom)
      (qualifier near)
      (section (entry #x205000) editor_code editor_rodata))

    (memory Bank20_MonitorAPI
      (address (#x208000 . #x208fff))
      (type rom)
      (qualifier near)
      (section monitor_api_far data_init_table))

    (memory Bank20_Disasm
      (address (#x209000 . #x209fff))
      (type rom)
      (qualifier near)
      (section disasm816_rom))

    (memory Bank20_Mnemonic
      (address (#x20a000 . #x20afff))
      (type rom)
      (qualifier near)
      (section mnemonic_rom))

    (memory Bank20_LineEditor
      (address (#x20b000 . #x20bfff))
      (type rom)
      (qualifier near)
      (section line_editor_rom))

    (memory Bank20_Monitor
      (address (#x20e000 . #x20ffff))
      (type rom)
      (qualifier near)
      (section flash_monitor))

    ;; =========================================================================
    ;; FLASH BANKS $21 - $25 ($210000 - $25FFFF) — LANGUAGE ROMS
    ;; =========================================================================

    ;; Flash Bank $21: BASIC ($21B000-$21CFFF) & Assembler ($21D000-$21DFFF)
    (memory Basic_ROM
      (address (#x21b000 . #x21cfff))
      (type rom)
      (qualifier near)
      (section flash_basic))

    (memory Assembler_ROM
      (address (#x21d000 . #x21dfff))
      (type rom)
      (qualifier near)
      (section flash_assembler))

    ;; Flash Bank $22: Forth ($22B000-$22CFFF) & Mathpack ($22D000-$22DFFF)
    (memory Forth_ROM
      (address (#x22b000 . #x22cfff))
      (type rom)
      (qualifier near)
      (section flash_forth))

    (memory Mathpack_ROM
      (address (#x22d000 . #x22dfff))
      (type rom)
      (qualifier near)
      (section flash_mathpack))

    ;; Flash Bank $23: PL/65 ($23B000-$23CFFF)
    (memory PL65_ROM
      (address (#x23b000 . #x23cfff))
      (type rom)
      (qualifier near)
      (section flash_pl65))

    ;; Flash Bank $24: Pascal 16K ($244000-$247FFF) & Pascal P6 ($24B000-$24BFFF)
    (memory Pascal16K_ROM
      (address (#x244000 . #x247fff))
      (type rom)
      (qualifier near)
      (section flash_pascal16k))

    (memory PascalP6_ROM
      (address (#x24b000 . #x24bfff))
      (type rom)
      (qualifier near)
      (section flash_pascalp6))

    ;; =========================================================================
    ;; EXTENDED NATIVE RAM (2 MB SRAM pool, full 64 KB banks $01 - $1F)
    ;; Banks $01 - $1E: Contiguous User / Application Extended SRAM (1,920 KB)
    ;; Bank  $1F:       Topmost SRAM Bank dedicated to System & Driver BSS
    ;; =========================================================================
    (memory Bank1_RAM  (address (#x010000 . #x01ffff)) (type ram) (qualifier near))
    (memory Bank2_RAM  (address (#x020000 . #x02ffff)) (type ram) (qualifier near))
    (memory Bank3_RAM  (address (#x030000 . #x03ffff)) (type ram) (qualifier near))
    (memory Bank4_RAM  (address (#x040000 . #x04ffff)) (type ram) (qualifier near))
    (memory Bank5_RAM  (address (#x050000 . #x05ffff)) (type ram) (qualifier near))
    (memory Bank6_RAM  (address (#x060000 . #x06ffff)) (type ram) (qualifier near))
    (memory Bank7_RAM  (address (#x070000 . #x07ffff)) (type ram) (qualifier near))
    (memory Bank8_RAM  (address (#x080000 . #x08ffff)) (type ram) (qualifier near))
    (memory Bank9_RAM  (address (#x090000 . #x09ffff)) (type ram) (qualifier near))
    (memory BankA_RAM  (address (#x0a0000 . #x0affff)) (type ram) (qualifier near))
    (memory BankB_RAM  (address (#x0b0000 . #x0bffff)) (type ram) (qualifier near))
    (memory BankC_RAM  (address (#x0c0000 . #x0cffff)) (type ram) (qualifier near))
    (memory BankD_RAM  (address (#x0d0000 . #x0dffff)) (type ram) (qualifier near))
    (memory BankE_RAM  (address (#x0e0000 . #x0effff)) (type ram) (qualifier near))
    (memory BankF_RAM  (address (#x0f0000 . #x0fffff)) (type ram) (qualifier near))
    (memory Bank10_RAM (address (#x100000 . #x10ffff)) (type ram) (qualifier near))
    (memory Bank11_RAM (address (#x110000 . #x11ffff)) (type ram) (qualifier near))
    (memory Bank12_RAM (address (#x120000 . #x12ffff)) (type ram) (qualifier near))
    (memory Bank13_RAM (address (#x130000 . #x13ffff)) (type ram) (qualifier near))
    (memory Bank14_RAM (address (#x140000 . #x14ffff)) (type ram) (qualifier near))
    (memory Bank15_RAM (address (#x150000 . #x15ffff)) (type ram) (qualifier near))
    (memory Bank16_RAM (address (#x160000 . #x16ffff)) (type ram) (qualifier near))
    (memory Bank17_RAM (address (#x170000 . #x17ffff)) (type ram) (qualifier near))
    (memory Bank18_RAM (address (#x180000 . #x18ffff)) (type ram) (qualifier near))
    (memory Bank19_RAM (address (#x190000 . #x19ffff)) (type ram) (qualifier near))
    (memory Bank1A_RAM (address (#x1a0000 . #x1affff)) (type ram) (qualifier near))
    (memory Bank1B_RAM (address (#x1b0000 . #x1bffff)) (type ram) (qualifier near))
    (memory Bank1C_RAM (address (#x1c0000 . #x1cffff)) (type ram) (qualifier near))
    (memory Bank1D_RAM (address (#x1d0000 . #x1dffff)) (type ram) (qualifier near))
    (memory Bank1E_RAM (address (#x1e0000 . #x1effff)) (type ram) (qualifier near))

    (memory Bank1F_System_BSS
      (address (#x1f0000 . #x1fffff))
      (type ram)
      (qualifier near)
      (section sd_dos_bss sd_dos_data editor_bss znear near))
  )
)
