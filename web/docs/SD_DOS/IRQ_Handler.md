# AIM-65 NEO — 24-Bit Interrupt Architecture & Developer Guide (`IRQV4_FAR`)

| | |
|---|---|
| **Status** | Finalized Design Specification |
| **Target** | W65C816S (Native Mode `E=0` & Emulation Mode `E=1`) |
| **Vector** | `IRQV4_FAR` at `$00:A4EA` (3-byte 24-bit pointer + 1 pad byte at `$00:A4ED`) |
| **Legacy Vector** | `IRQV4` at `$00:A400` — **retired** for native-mode user ISRs (memory reserved) |
| **Consumers** | Monitor (VIA `CA1`), Go VM (preemptive timer), MicroPython (`Pin.irq()`, `Timer`), C & Assembly apps |

---

## 1. Architectural Overview

Hardware interrupts on the AIM-65 NEO are shared across the Monitor and native-mode
applications using a **Monitor-managed prologue/epilogue** and a **24-bit `JSL`/`RTL`
chaining model**:

1. **VIA `CA1` (SD Card Detect) & Bank `$00` CH9350 Capture** are handled in the
   Monitor's `IRQV3` (Native `E=0`) and `IRQV3_EMU` (Emulation `E=1`, zero `XCE`)
   paths, draining CH9350 bytes (`$00:A080`) into the Bank `$00` ring buffer
   (`$00:A500–$00:A61B`) alongside CPLD `IRQ4B_N` (`PIN_77`, active low when
   `!prog_active` and `kbd_irq_flag | sd_irq_flag` is asserted).
2. **All other Native-mode (`E=0`) hardware IRQs** are dispatched through the 24-bit
   vector **`IRQV4_FAR`** at **`$00:A4EA`**.
3. **The Monitor owns register preservation and `RTI`.** User handlers never execute
   `RTI`; they chain to the previous handler via a 24-bit tail-jump (`JML`) or return
   via `RTL`.
4. **Emulation-mode (`E=1`) hardware IRQs** service VIA `CA1` and otherwise return
   safely via `RTI` without invoking native-mode user handlers.

---

## 2. Memory Map & Reset Initialization

| Address | Symbol | Size | Purpose |
|---|---|---|---|
| `$00:A400–$00:A401` | `IRQV4` (legacy) | 2 bytes | **Reserved** for AIM-65 memory-map compatibility; no longer dispatched in native mode |
| `$00:A402–$00:A403` | `NMIV2` | 2 bytes | Monitor NMI vector |
| `$00:A404–$00:A405` | `IRQV2` | 2 bytes | Monitor IRQ vector (points to `IRQV3`) |
| `$00:A4E0–$00:A4E9` | `HIST` | 10 bytes | Single-step trace history |
| **`$00:A4EA–$00:A4EC`** | **`IRQV4_FAR`** | **3 bytes** | **24-bit user IRQ chain head: `[lo, hi, bank]`** |
| **`$00:A4ED`** | *(pad)* | **1 byte** | Zero-initialized pad byte (allows 32-bit C pointer access) |

### Reset Behavior (`RSET`)
On both **cold and warm reset**, `RSET` initializes `IRQV4_FAR` (`$00:A4EA–$00:A4EC`)
to the 24-bit address of `IRQV4_FAR_DEFAULT` (and writes `$00` to `$00:A4ED`), where:

```asm
IRQV4_FAR_DEFAULT:
                RTL
```

---

## 3. Monitor Dispatch Mechanics (`E=0` vs. `E=1`)

### 3.1 Native Mode (`E=0`, Vector `$FFEE` → `NAT_IRQ_BOOT` → `IRQV1` → `IRQV3`)

Because the W65C816S has `JMP [addr]` (`$DC ll hh`, 24-bit indirect long through Bank `$00`)
but no `JSL [addr]` opcode, the Monitor synthesizes an indirect `JSL` using `PHK` + `PER`:

```asm
IRQV3:          PHP
                SEP #0x20               ; 8-bit A (preserves B)
                PHA
                LDA long:IFR
                AND #0x02               ; VIA CA1 (SD Card Detect)?
                BNE IRQV3_SD_CD$        ; Yes -> Monitor services SD hot-swap & RTI

                ; Restore entry A and P so full 16-bit state is saved cleanly
                PLA
                PLP

                ; Monitor Prologue: save full interrupted CPU state
                REP #0x38               ; E=0, M=0, X=0, D=0 (16-bit C, X, Y)
                PHA                     ; Save 16-bit C
                PHX                     ; Save 16-bit X
                PHY                     ; Save 16-bit Y
                PHD                     ; Save interrupted DPR (e.g. $1000 MathROM, $0200 C)
                PHB                     ; Save interrupted DBR

                PHK
                PLB                     ; Set DBR = $00
                PEA 0x0000
                PLD                     ; Set D = $0000

                ; Synthesized JSL [IRQV4_FAR]
                PHK                     ; Push return bank ($00)
                PER irq_chain_done$-1   ; Push 16-bit (return_addr - 1)
                JMP [IRQV4_FAR]         ; Enter 24-bit handler chain

irq_chain_done$:
                ; Monitor Epilogue: restore full interrupted CPU state & RTI
                REP #0x30               ; Guarantee 16-bit pulls regardless of handler M/X
                PLB                     ; Restore DBR
                PLD                     ; Restore DPR
                PLY                     ; Restore 16-bit Y
                PLX                     ; Restore 16-bit X
                PLA                     ; Restore 16-bit C
                RTI                     ; Pop 4-byte Native [P, PCL, PCH, PBR]
```

### 3.2 Emulation Mode (`E=1`, Vector `$FFFE` → `EMU_IRQ_BOOT`)

Legacy Emulation-mode applications do not install user IRQ handlers. When a hardware
IRQ (non-`BRK`) arrives in `E=1`:
1. The Monitor checks VIA `CA1` (`IFR & $02`) and services SD card hot-swap if set.
2. Otherwise, it restores `A` and executes `RTI` (3-byte Emulation frame) without
   calling `IRQV4_FAR`, ensuring `PBR`, `E`, and the `$01xx` stack remain intact.

---

## 4. Chaining Protocol

Every subsystem installing an IRQ handler must preserve the chain so multiple
interrupt sources can coexist:

1. **Install (with `SEI` / interrupts masked):**
   - Mask/disable your peripheral's interrupt source.
   - Read the current 3 bytes at `$00:A4EA–$00:A4EC` and store them in a 4-byte
     RAM tail-jump stub: `{ 0x5C, prev_lo, prev_hi, prev_bank }` (`JML $bbhhll`).
   - Write your handler's 24-bit address (`lo`, `hi`, `bank`) to `$00:A4EA–$00:A4EC`.
   - Clear any stale peripheral interrupt flag, then enable your interrupt source.
2. **Dispatch:**
   - Check your peripheral's enable and flag bits.
   - If active, acknowledge/clear the flag and perform minimal work.
   - Tail-jump to your 4-byte `JML` stub (`JMP long:my_chain_jml`). The final link
     (`IRQV4_FAR_DEFAULT`) executes `RTL`, returning directly to `irq_chain_done$`.
3. **Teardown (required on clean and error exit):**
   - Disable your peripheral's interrupt source **first**.
   - Drain/clear any pending interrupt flag.
   - Restore the saved 3-byte vector to `$00:A4EA–$00:A4EC`.

---

## 5. Language-Specific Requirements & Templates

### 5.1 Native-Mode Assembly Programs

**Entry contract:** `E=0`, `M=0`, `X=0`, `D=$0000`, `DBR=$00`, `I=1` (IRQs masked).
The Monitor has already saved `C`, `X`, `Y`, `DPR`, and `DBR`.

**Requirements:**
- Do **not** execute `RTI`.
- Keep the stack balanced before tail-chaining (`JML`) or returning (`RTL`).
- Use `long:` addressing for hardware I/O (`$00:Axxx`) if you change `DBR`.
- Do not assume `M`/`X` state across chained handlers; set `SEP`/`REP` explicitly if needed.

```asm
; 4-byte tail-chain trampoline in RAM (patched at install time with previous IRQV4_FAR)
my_chain_jml:   .byte 0x5C, 0x00, 0x00, 0x00    ; JML $bbhhll

my_asm_isr:     SEP #0x20                       ; 8-bit A for I/O registers
                LDA long:VIA_IFR
                AND #0x20                       ; Example: VIA Timer 2 (bit 5)
                BEQ chain$                      ; Not ours -> pass through

                LDA #0x20
                STA long:VIA_IFR                ; Clear T2 interrupt flag
                ; ... minimal ISR work (e.g., increment RAM counter) ...

chain$:         JMP long:my_chain_jml           ; Tail-chain to next handler (ends in RTL)
```

---

### 5.2 C Programs (Calypsi 65816, `--code-model=large --data-model=large`)

**Critical Re-entrancy Rule:** Calypsi C code uses DirectPage `$0200–$02FF` for its
virtual register file (`_Dp` / `_R0.._R15`). An IRQ can interrupt C code (or a Math ROM
call with `D=$1000`). Calling a C function from an ISR while `D=$0200` will corrupt the
interrupted C function's registers.

**Requirements:**
- **Preferred pattern:** Write the hardware ISR as a small assembly routine (as in §5.1)
  that clears the hardware flag and sets a `volatile` flag or ring-buffer entry in RAM,
  which your C main loop polls.
- **If calling C from an ISR is unavoidable:**
  1. Use an assembly wrapper that switches `D` to a **dedicated, static 256-byte ISR
     DirectPage** (not `$0200`) and sets `DBR = $01` (`NearRAM`) before `JSL c_isr_func`.
  2. Never call non-reentrant C standard library functions (`printf`, `malloc`), SD-DOS
     calls, or Math ROM functions from inside an ISR.
  3. Always restore `IRQV4_FAR` on exit after silencing the hardware source.
- **SDK Helper (`<aim65neo/irq.h>` / `calypsi/drivers/irq_api.s`):** `libaim65neo.a`
  provides `neo_irq_install(handler)`, `neo_irq_uninstall()`, `neo_irq_disable()`,
  and `neo_irq_restore(saved_p)`. Its assembly trampoline switches `D = $1100` and
  `DBR = $01` before calling the C handler, and tail-chains via `JML` to the saved
  `IRQV4_FAR` vector. See `calypsi/examples/test_irq_sddos.c` (`TESTIRQ.PGZ`) for
  a complete VIA Timer 1 example.

---

### 5.3 MicroPython (`machine.Pin.irq()` and `machine.Timer`)

MicroPython runs as a Calypsi PGZ application and cannot execute Python bytecode or
allocate GC memory inside a hardware interrupt.

**Requirements:**
- **Assembly ISR (`via_irq_isr.s`):** Installed on `IRQV4_FAR` (`$00:A4EA`). Checks
  `VIA_IFR & enabled_mask` (for `CA2`, `CB1`, `CB2`, or `T2`), clears the pending flag(s)
  in `VIA_IFR`, ORs the triggered source bit(s) into a `volatile uint8_t neo_irq_pending`
  flag in RAM, and tail-chains via `JML` to `prev_irqv4_far`.
- **Deferred Python Execution:** `MICROPY_VM_HOOK_LOOP` (and `mp_hal_stdin_rx_chr` /
  `mp_hal_delay_ms`) checks `neo_irq_pending` and invokes `mp_sched_schedule()` to run
  the user's Python callback safely on the VM thread.
- **Lifecycle:** Installed lazily when the first `Pin.irq()` or `Timer` is armed; torn
  down (disable VIA sources → clear `IFR` → restore `IRQV4_FAR`) on soft reset and
  `neo.exit()`.

---

### 5.4 Go VM (Preemptive Scheduler — Migrated)

The Go VM uses a VIA Timer 1 interrupt to drive its preemptive goroutine scheduler
(`go_neo/vm/goz_vm.c`):

- **Installed on `IRQV4_FAR` (`$00:A4EA`):** `goz_preempt_init()` saves the 3-byte
  `IRQV4_FAR` vector, installs a 24-byte native-mode stub at `$00:B002`, and patches its
  trailing `JML` (`$5C`) trampoline to chain to the previous vector.
- **Return & Chaining:** The stub acknowledges `T1CL`, sets `$00:B000`, and tail-chains
  via `JML` (ending in `IRQV4_FAR_DEFAULT` `RTL`), letting the Monitor handle register
  restoration and `RTI`.
- **Teardown:** `goz_preempt_fini()` disables Timer 1, clears `IFR`, and restores the
  saved 3-byte `IRQV4_FAR` vector before returning to SD-DOS.
