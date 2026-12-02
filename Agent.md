# Calypsi 65C816 Assembler & Linker Reference (`as65816` / `ln65816`)

This document provides the syntax, directives, operators, calling conventions, and linker memory mapping rules required to write and build 65C816 assembly and ROM-based monitor firmware using the Calypsi toolchain (Release 5.18).

---

## 1. Toolchain Overview & Build Commands

* **Assembler:** `as65816` (compiles `.s` / `.asm` into ELF/DWARF `.o` object files)
* **Linker:** `ln65816` (combines `.o` and `.a` files using a Scheme `.scm` rules file)
* **Librarian:** `nlib` (archives `.o` files into `.a` libraries)

### Common CLI Invocations
```bash
# Assemble source file with debug symbols and list file
as65816 --core 65816 --debug -l -o obj/monitor.o src/monitor.s

# Link a bare-metal ROM monitor (suppressing C data_init_table if pure assembly)
ln65816 --debug --rom-code --no-data-init-table-section \
        -o monitor.elf obj/monitor.o memory.scm \
        --output-format intel-hex --list-file=monitor.lst --cross-reference
```

### Key Linker Options for Bare-Metal / Monitor Systems
* `--rom-code`: Default mode; assumes power-on execution from ROM/Flash.
* `--no-data-init-table-section`: Suppresses generation of `data_init_table` (recommended for pure assembly projects).
* `--no-auto-libraries`: Prevents automatic linking of the C runtime library (`clib-*.a`).
* `--program-root SYMBOL`: Sets the entry root symbol for tree-shaking (defaults to `__program_root_section`).
* `--program-start SYMBOL`: Sets the first executable instruction symbol for debuggers/headers (defaults to `__program_start`).
* `--root-symbol SYMBOL`: Forces a symbol and its section fragment to be retained during tree-shaking.
* `--no-tree-shaking`: Keeps all unused section fragments in the final output.
* `--output-format FORMAT`: Emits an additional output format alongside `.elf`. Supported formats: `intel-hex` (`.hex`), `S-record` (`.srec`), `S19`, `S28`, `S37`, `raw` (`.raw`), `pgz`, `prg`.
* `--raw-multiple-memories`: Emits separate `.raw` files named after each memory block when multiple memories contain data.
* `--stack-size SIZE` / `--heap-size SIZE`: Overrides stack/heap block sizes defined in `.scm`.
* `--no-automatic-placement-rules`: Disables automatic section binding; requires every section to be explicitly mapped in `.scm`.

---

## 2. Assembler Syntax (`as65816`)

### 2.1 Line Format & Comments
```assembly
[label[:]] [instruction [operands]] [; comment]
```
* **Comments:** Single-line comments start with `;`. Standard C comments (`/* ... */` and `//`) are also supported because `as65816` runs the full C preprocessor before assembly.
* **Case Sensitivity:**
  * **Mnemonics, registers, section kinds, modifiers:** Case-insensitive (`LDA`, `lda`, `text`, `TEXT`).
  * **Symbols and Labels:** Case-sensitive (`MainLoop` != `mainloop`).
* **Labels:**
  * Must start in column 1 (colon optional), OR if indented with leading spaces, must end with a colon (`:`).
  * Identifiers start with a letter or `_`, followed by letters, digits, or `_`.
  * Arbitrary characters (spaces, colons, etc.) are allowed if enclosed in back-ticks: `` `Table: 5` ``.
* **Location Counter:** Represented by a single dot `.` (holds the start address of the current instruction, resolved at link time). Example: `bpl .+3`.

### 2.2 Preprocessor
The assembler runs a Standard C99 preprocessor supporting `#include "file.h"`, `#include <file.h>`, `#define`, `#ifdef`, `#if`, etc.
* Built-in predefined macros include `__CALYPSI__`, `__CALYPSI_ASSEMBLER__`, `__CALYPSI_TARGET_65816__`, `__CALYPSI_CORE_65816__`, `__CALYPSI_DEBUG__`.

### 2.3 Numeric Constants & Expressions
* **Hexadecimal:** `0x1ff` (C-style `0x` prefix; do **not** use `$` for hex, as `$` is reserved for local labels).
* **Binary:** `0b1011`
* **Octal:** `077` (leading `0` followed by digits)
* **Decimal:** `65`
* **Character:** `'A'` (evaluates to ASCII value)
* **Operators (by precedence, highest to lowest):**
  1. `~` (bitwise NOT), `!` (logical NOT), `-` (unary negate), `+` (unary plus)
  2. `*`, `/`, `%`
  3. `+`, `-`
  4. `<<`, `>>`
  5. `>`, `<`, `>=`, `<=`
  6. `==`, `!=`
  7. `&` (bitwise AND)
  8. `^` (bitwise XOR)
  9. `|` (bitwise OR)

### 2.4 65C816 Specifics (CRITICAL RULES)

#### 1. Immediate Operand Width (`#` vs `##`)
**`as65816` does NOT track `SEP`/`REP` processor status flags (`M` and `X`).** You must explicitly dictate immediate operand byte width on every immediate instruction:
* **Single `#`:** Emits an **8-bit** immediate operand.
* **Double `##`:** Emits a **16-bit** immediate operand.
```assembly
sep #0x30           ; 8-bit immediate (1 byte operand)
lda #0xAB           ; 8-bit immediate (M=1)
rep #0x30           ; 16-bit immediate (1 byte operand)
ldx ##0x1234        ; 16-bit immediate (X=0, 2 byte operand)
lda ##0x0000        ; 16-bit immediate (M=0, 2 byte operand)
```

#### 2. Addressing Mode Range Prefixes (`dp:`, `abs:`, `long:`)
For symbols whose addresses are unknown at assembly time (e.g., `.extern` symbols), the assembler defaults to 16-bit absolute addressing unless overridden. For known constants, it picks the shortest mode. Use explicit prefixes to force instruction encoding:
* `dp:` — Force 8-bit Direct Page addressing
* `abs:` — Force 16-bit Absolute addressing
* `long:` — Force 24-bit Absolute Long addressing
```assembly
lda dp:foo          ; Direct page addressing (2 bytes)
lda abs:10,x        ; 16-bit absolute indexed (3 bytes)
lda long:foo        ; 24-bit long addressing (4 bytes)
jsl long:subroutine ; 24-bit jump to subroutine long
```

#### 3. Local Labels
* **Dollar Postfix (`name$` or `10$`):** Scoped strictly between two non-local labels. Cannot be exported. Defining a non-local label resets all `name$` labels.
  ```assembly
  init:
      ldx ##0x100
  10$:
      stz 0,x
      dex
      bne 10$
      rts
  ```
* **Sign Style (`+`, `++`, `-`, `--`):** Branch-only local labels. `-` searches backward to the nearest matching length; `+` searches forward to the nearest matching length. Can cross non-local labels.
  ```assembly
  -   lda UART_STATUS
      and #0x01
      beq -           ; branches backward to '-'
  ```

---

## 3. Assembler Directives

All directives begin with a leading dot (`.`).

| Directive | Syntax | Description |
| :--- | :--- | :--- |
| `.section` | `.section name [, kind] [, modifiers...]` | Switches active section. Defaults to `.section code` if omitted at start of file. |
| `.equ` | `SYM .equ expr` or `SYM: .equ expr` | Defines a numeric constant symbol. |
| `.equlab` | `SYM: .equlab expr` | Defines a constant symbol marked as a memory location (shown in debugger disassembly). |
| `.public` | `.public sym1, sym2` | Exports symbols to the linker (symbols are file-local by default). |
| `.global` / `.globl` | `.global sym1, sym2` | Synonyms for `.public`. |
| `.pubweak` | `.pubweak sym1, sym2` | Exports weak symbols (overridden if a non-weak symbol exists). |
| `.extern` | `.extern sym1, sym2` | Imports external symbols defined in other modules. |
| `.require` | `.require sym1, sym2` | Forces the linker to pull in the module/fragment defining `sym` even if unreferenced in code. |
| `.rtmodel` | `.rtmodel key, "value"` | Sets runtime model attribute checked at link time (use `"*"` for wildcard compatibility). |
| `.byte` | `.byte expr1, expr2, ...` | Emits 8-bit byte(s). |
| `.word` | `.word expr1, expr2, ...` | Emits 16-bit word(s). |
| `.address` | `.address expr1, expr2, ...` | Emits 24-bit long address(es). |
| `.long` | `.long expr1, expr2, ...` | Emits 32-bit value(s). |
| `.quad` | `.quad expr1, expr2, ...` | Emits 64-bit value(s). |
| `.ascii` | `.ascii "string"` | Emits raw ASCII bytes without null terminator. |
| `.asciz` | `.asciz "string"` | Emits ASCII bytes followed by a `0x00` null terminator. |
| `.fillto` | `.fillto offset [, fill_val]` | Fills from current location counter up to section-relative `offset` (fill must be 0 in `bss`). |
| `.space` | `.space count [, fill_val]` | Advances/fills `count` bytes (fill must be 0 in `bss`). |
| `.align` | `.align boundary` | Aligns location counter and sets section alignment attribute in ELF object. |
| `.incbin` | `.incbin "filepath"` | Embeds raw binary file contents directly into the current section. |
| `.macro` | `name .macro p1, p2` | Begins a macro definition. |
| `.endm` | `.endm` | Ends a macro definition. |
| `.argdelim` | `.argdelim <>` or `.argdelim <-->` | Defines start/end delimiters so macro arguments can contain commas (e.g., `<2,a>`). |
| `.end` | `.end` | Optional directive to stop assembling the current file immediately. |

### Section Kinds & Modifiers (`.section`)
* **Kinds (case-insensitive, defaults to `text`):**
  * `text`: Executable code (ROM/Flash).
  * `rodata`: Initialized read-only data (ROM/Flash).
  * `data`: Initialized read/write data (RAM; cloned to `i<name>` in ROM builds).
  * `bss`: Zero-initialized or uninitialized read/write data (RAM, no-bits).
* **Modifiers:**
  * `noreorder`: Keeps fragments with the same section name contiguous and in source order within the translation unit.
  * `reorder`: Allows linker to place fragments independently (default).
  * `root`: Always includes fragment in output (default for `.o` files).
  * `noroot`: Only includes fragment if referenced by a label (default for `.a` libraries).

```assembly
.section vectors, rodata, root
.section monitor_code, text, noreorder
.section monitor_vars, bss
```

---

## 4. Relocation & Section Operators

Relocation operators extract byte/word slices of addresses at link time. They must appear at the **top level** of an expression. Wrap offset expressions in parentheses: `#.byte0 (table + 4)`.

| Operator | Description | Example |
| :--- | :--- | :--- |
| `.byte0 expr` | Bits `0..7` (lowest byte) of resolved address | `lda #.byte0 target` |
| `.byte1 expr` | Bits `8..15` (second byte) of resolved address | `lda #.byte1 target` |
| `.byte2 expr` | Bits `16..23` (bank byte) of resolved address | `lda #.byte2 target` |
| `.word0 expr` | Bits `0..15` (16-bit offset) of resolved address | `lda ##.word0 target` |
| `.word2 expr` | Bits `16..31` (upper 16-bit word / bank) | `lda ##.word2 target` |
| `.tiny expr` | Offset relative to linker symbol `_DirectPageStart` | `lda dp:.tiny(var+2)` |
| `.near expr` | Offset relative to linker symbol `_NearBaseAddress` | `lda abs:.near(var+2)` |
| `.kbank expr` | Lower 16 bits, verifying destination is in the same 64K bank (`K`) | `jmp .kbank localLabel` |
| `.sectionStart name` | First address of section `name` | `lda ##.word0 .sectionStart bss` |
| `.sectionEnd name` | Last address (inclusive) of section `name` | `lda ##.word0 .sectionEnd bss` |
| `.sectionSize name` | Byte size (`1 + end - start`) of section `name` | `ldx ##.sectionSize bss` |

*Note: To use `.sectionStart`, `.sectionEnd`, or `.sectionSize` on a section not otherwise present in the current `.s` file, forward-declare it with an empty `.section name` directive.*

---

## 5. Macro Language

```assembly
; Define macro
copy_word .macro src, dst
    lda \src
    sta \dst
.endm

; Invoke macro
    copy_word 0x1000, 0x2000
```
* Parameters inside the macro body are referenced with a leading backslash: `\param`.
* Longest parameter name matches first; separate parameters with whitespace or punctuation to avoid accidental partial matches.
* **Local Labels in Macros:** Each macro expansion gets a completely isolated local label (`1$`, `loop$`) scope, preventing collisions with surrounding code or nested macros.
* **Commas in Macro Arguments:** Use `.argdelim` when passing indexed operands like `0x10,x`:
  ```assembly
  .argdelim <>
  load_idx .macro operand
      lda \operand
  .endm
  load_idx <0x10,x>
  ```

---

## 6. C / Assembly Calling Convention (If Interfacing with C)

If mixing assembly routines with C modules:
* **CPU State on Entry/Exit:** Native mode (`E=0`), 16-bit accumulator (`M=0`), 16-bit index registers (`X=0`). Routines may change `M`/`X` internally (`sep`/`rep`) but **must restore 16-bit `M=0, X=0` before returning**.
* **Caller vs. Callee Saved:**
  * **Scratch (Destroyed):** `A`/`C`, `X`, `Y`, and direct page pseudo-registers `_Dp[0..7]`.
  * **Preserved (Callee-saved):** Direct page pseudo-registers `_Dp[8..15]`, Data Bank (`DBR`), Direct Page (`D`), and Stack Pointer (`S`).
* **Normal Calling Convention Parameter Passing (Left-to-Right First Fit):**
  * 8-bit (`char`): `A` (low byte)
  * 16-bit (`int`, `short`, `__tiny*`, `__near*`): `C` (16-bit accumulator), then `_Dp[0-1]`, `_Dp[2-3]` (small data model) or `_Dp[4-5]` (other data models).
  * 24/32-bit (`long`, `float`, `__far*`, `__huge*`): `X:C` (`X` = high word/bank, `C` = low word), then `_Dp[0-3]`, `_Dp[4-7]`.
  * Remaining arguments are pushed onto the stack (caller cleans up stack).
* **Simple Calling Convention (`__simple_call`):**
  * First argument passed in register (`A` for 8-bit, `C` for 16-bit, `X:C` for 24/32-bit); all subsequent arguments passed on the stack.
* **Return Values:**
  * 8-bit: `A` | 16-bit: `C` | 24/32-bit: `X:C` (`X` = high word/bank, `C` = low word).

---

## 7. Linker Rules & Memory Mapping (`.scm` File)

The linker control file uses Scheme S-expression syntax (`.scm`) defining a global `memories` list. Hexadecimal literals in Scheme use `#x` (e.g., `#x8000`). Comments start with `;`.

### 7.1 Basic Syntax & Structure
```scheme
(define memories
  '(
    ;; Memory definitions
    (memory MemoryName
      (address (#xStart . #xEnd))
      [(type TYPE)]
      [(qualifier QUALIFIER)]
      [(fill #xFF)]
      [(section ...)]
      [(placement-group ...)]
      [(scatter-to TargetSection) [:generate-instances]]
    )

    ;; Optional linker-generated blocks (stack/heap)
    (block stack (size #x0800))
    (block heap  (size #x0000))

    ;; Optional base address symbols for Direct Page / Data Bank
    (base-address _DirectPageStart DirectPage #x0000)
    (base-address _NearBaseAddress NearRAM    #x0000)
  ))
```

### 7.2 Memory Attributes
* `(address (#xStart . #xEnd))`: Inclusive 24-bit address range.
* `(type TYPE)`: Enables automatic section binding for compiler/standard sections:
  * `ROM`: Code (`text`) + Read-only data (`rodata`).
  * `RAM`: Uninitialized (`bss`) + Initialized data (`data`) in ROM systems.
  * `ANY`: Combined `ROM` + `RAM` (used in RAM-loaded / hosted systems).
  * `text`, `rodata`, `data`, `bss`: Specific single-type bindings.
  * *Omit `(type ...)`* to prevent automatic section placement (useful for I/O windows, VRAM, or strict vector tables where only explicitly listed sections should go).
* `(fill #xFF)`: Fill byte/word value for unused gaps in the memory region (defaults to `0`).

### 7.3 Section Placement Modes
Inside `(section ...)`, sections can be placed in three ways:
1. **Free placement:** `code` — Placed anywhere available within the memory range.
2. **Range-restricted placement:** `(stack (#x0100 . #x01ff))` — Constrained within a sub-range of that memory.
3. **Fixed-address placement:** `(reset #xfffc)` — Placed at an exact fixed address (mandatory for 65C816 hardware vectors).

### 7.4 Placement Groups (Mixing Section Types in One Memory)
Because ELF output prohibits mixing `bits` (`text`/`rodata`/`data`) and `nobits` (`bss`) directly in a flat memory without grouping, use `placement-group` to pack different section types contiguously inside a single parent memory:
```scheme
(memory SystemRAM (address (#x0200 . #x7fff))
  (placement-group ram-data (section data cdata))
  (placement-group ram-bss  (section zdata bss stack)))
```

### 7.5 Scatter / Overlay Loading (`scatter-to`)
Used when code/data executes at a runtime RAM address (`#xa000..#xbfff`) but is stored in ROM (`#xe000..#xffff`) and copied at boot:
```scheme
(memory BankSlotRAM
  (address (#xa000 . #xbfff))
  (scatter-to BankSlotROMInit)
  (section banked_code))

(memory BootROM
  (address (#x8000 . #xffff))
  (section code BankSlotROMInit (vectors #xffe4)))
```
* Relocations resolve to `BankSlotRAM` (`#xa000..#xbfff`), while the binary image stores the bytes in `BankSlotROMInit` inside `BootROM`.

---

## 8. Complete Example: Bare-Metal 65C816 Monitor `.scm` & `.s`

### Example `monitor.scm` (32KB RAM at `$0000-$7FFF`, I/O at `$8000-$BFFF`, 16KB ROM at `$C000-$FFFF`)
```scheme
(define memories
  '(
    ;; Direct Page ($0000-$00FF)
    (memory DirectPage (address (#x0000 . #x00ff))
      (section ztiny tiny registers))

    ;; Bank 0 System RAM ($0100-$7FFF)
    (memory LoRAM (address (#x0100 . #x7fff))
      (type RAM)
      (section stack zdata data bss))

    ;; Memory-Mapped I/O ($8000-$BFFF) - No (type) so linker never auto-places code/data here
    (memory IOArea (address (#x8000 . #xbfff))
      (section io_registers))

    ;; Monitor ROM ($C000-$FFE3)
    (memory MonitorROM (address (#xc000 . #xffe3))
      (type ROM)
      (fill #xff)
      (section code farcode cdata rodata switch idata itiny data_init_table))

    ;; 65C816 Native & Emulation Hardware Vectors ($FFE4-$FFFF)
    (memory Vectors (address (#xffe4 . #xffff))
      (fill #x00)
      (section (native_vectors #xffe4)
               (emu_vectors    #xfff4)
               (reset          #xfffc)))

    ;; Stack allocation (placed in LoRAM)
    (block stack (size #x0400))

    ;; Base address symbols
    (base-address _DirectPageStart DirectPage #x0000)
    (base-address _NearBaseAddress LoRAM      #x0000)
  ))
```

### Example `startup.s` (Entry Point & Hardware Vectors)
```assembly
.rtmodel version, "1"
.rtmodel core, "65816"

.public __program_root_section
.public __program_start
.extern monitor_main

;;; ----------------------------------------------------------------------
;;; Hardware Vectors ($FFE4 - $FFFF)
;;; ----------------------------------------------------------------------
.section native_vectors, rodata, root
    .word irq_stub          ; $FFE4 - COP (Native)
    .word irq_stub          ; $FFE6 - BRK (Native)
    .word irq_stub          ; $FFE8 - ABORT (Native)
    .word irq_stub          ; $FFEA - NMI (Native)
    .word 0x0000            ; $FFEC - Reserved
    .word irq_stub          ; $FFEE - IRQ (Native)

.section emu_vectors, rodata, root
    .word irq_stub          ; $FFF4 - COP (Emulation)
    .word 0x0000            ; $FFF6 - Reserved
    .word irq_stub          ; $FFF8 - ABORT (Emulation)
    .word irq_stub          ; $FFFA - NMI (Emulation)

.section reset, rodata, root
__program_root_section:
    .word .word0 __program_start ; $FFFC - RESET Vector
    .word irq_stub               ; $FFFE - IRQ/BRK (Emulation)

;;; ----------------------------------------------------------------------
;;; Reset Entry Point
;;; ----------------------------------------------------------------------
.section code, text, noreorder
__program_start:
    sei                     ; Disable interrupts
    clc                     ; Clear carry
    xce                     ; Switch to 65C816 Native Mode (E=0)
    rep #0x38               ; 16-bit A (M=0), 16-bit X/Y (X=0), Decimal off (D=0)

    ldx ##0x04ff            ; Initialize hardware stack pointer
    txs

    lda ##0x0000            ; Direct Page = $0000
    tcd

    sep #0x20               ; 8-bit A to set Data Bank Register
    lda #0x00               ; Data Bank = $00
    pha
    plb
    rep #0x20               ; Back to 16-bit A

    jml long:monitor_main   ; Jump to monitor main loop

irq_stub:
    rti
```