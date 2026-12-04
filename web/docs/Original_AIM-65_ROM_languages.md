# AIM-65-NEO Language ROMs — Manual Reproduction & Test Programs

Use these sequences to manually reproduce language startup, program entry, execution, and known behaviors on **AIM-65-NEO** (either on hardware or via `./run_sim.sh`). Keys like `<CR>` mean pressing **Return / Enter** (`\r`).

## Language ROM Flash Map (`build/rom/`)

All language ROMs are built and parity-verified by the unified `Makefile` and loaded by `run_sim.sh` into the 512 KB Flash (`$200000–$27FFFF`):

| Language | Selector (`1` -> `LANG=`) | ROM Image(s) | Size | Flash Address |
|---|---|---|---:|---|
| **BASIC** | `B` | `Basic_ROM.raw` | 8 KB | `$21B000–$21CFFF` |
| **NMOS 6502 Assembler** | `A` | `Assembler_ROM.raw` | 4 KB | `$21D000–$21DFFF` |
| **Forth + Mathpack** | `F` | `Forth_ROM.raw` + `Mathpack_ROM.raw` | 8 KB + 4 KB | `$22B000–$22CFFF`, `$22D000–$22DFFF` |
| **PL/65** | `L` | `PL65_ROM.raw` | 8 KB | `$23B000–$23CFFF` |
| **Instant Pascal** | `P` | `Pascal16K_ROM.raw` + `PascalP6_ROM.raw` | 16 KB + 4 KB | `$244000–$247FFF`, `$24B000–$24BFFF` |

---

## 1. Pascal (`P` — `Pascal16K_ROM.raw` + `PascalP6_ROM.raw`)

### Multi-Line Program, `END.`, and `R` Execution
1. At the Monitor `<` prompt, type:
   ```text
   1
   ```
   Wait for `LANG=`, then type:
   ```text
   P
   ```
   Wait for `<`, then type:
   ```text
   5
   ```
2. At `MEMORY SIZE?`, press `<CR>` for the default:
   ```text
   <CR>
   ```
3. At `WIDTH?`, type:
   ```text
   72<CR>
   ```
   Wait for the Pascal `+<` prompt.
4. Enter each line using Insert mode (`I`, wait for `*`, type the line, then press `<CR>`):
   ```text
   I
   PROGRAM T;<CR>
   I
   BEGIN<CR>
   I
   WRITELN(42)<CR>
   I
   END.<CR>
   ```
   - **Observed after `END.`:** Prints `#END#.` and returns cleanly to `+<` (does not jump to `$00:0000` or fault with `BRK #$00`).
5. Run the program from `+<`:
   ```text
   R<CR>
   ```
   - If `R>IN=` and `*` appear, press `<CR>`:
     ```text
     <CR>
     ```
   - **Observed:** Finishes cleanly and returns to `+<`.

### Minimal Cold-Start Smoke Check
1. At `<`, type `1`, wait for `LANG=`, type `P`, wait for `<`, type `5`.
2. At `MEMORY SIZE?`, type `4096<CR>`.
3. At `WIDTH?`, type `20<CR>`.
4. Wait for `AIM 65 PASCAL V1.0` and `+<`, then press `<CR>`.

---

## 2. PL/65 (`L` — `PL65_ROM.raw`)

### Prompt & Device Selection (`IN=` and `OUT=`)
1. At the Monitor `<` prompt, type:
   ```text
   1
   ```
   Wait for `LANG=`, then type:
   ```text
   L
   ```
   Wait for `<`, then type:
   ```text
   5
   ```
2. At `IN=`, type:
   ```text
   T<CR>
   ```
   - **Observed:** Prints `LOAD FILE:` / `NOT FOUND` and prompts `OUT=`.
3. At `OUT=`, type:
   ```text
   T<CR>
   ```

### Compilation Probe & Observed `00:BA53 BRK #$60` Behavior
After selecting `IN=T` and `OUT=T`, at `PASS(1 OR 2)?`, typing a short program line-by-line:
```text
BYTE X;<CR>
BEGIN<CR>
X:=42;<CR>
END.<CR>
```
- **Observed:** In the current test run, input character timing/echo interacted with the `PASS(1 OR 2)?` prompt (`PASS(1 OR 2)?B` / `YTE X;`), triggering `00:BA53 00 60 BRK #$60`, printing a token/error trace, and dropping into `<E> EDITOR` (`FROM=`).

---

## 3. BASIC (`B` — `Basic_ROM.raw`)

### Cold Start & Immediate / Program Execution
1. At `<`, type `1`, wait for `LANG=`, type `B`, wait for `<`, and start BASIC (e.g., `5` or cold-start option per prompt).
2. Type immediate statements or numbered lines followed by `<CR>`, for example:
   ```text
   10 PRINT "HELLO AIM-65-NEO"<CR>
   20 END<CR>
   RUN<CR>
   ```
3. For SD-backed save/load checks, use BASIC's save and load commands and confirm file persistence on the SD image.

---

## 4. Forth (`F` — `Forth_ROM.raw` + `Mathpack_ROM.raw`)

### Arithmetic & Stack Smoke Test
1. At `<`, type `1`, wait for `LANG=`, type `F`, wait for `<`, then start Forth with:
   ```text
   5
   ```
   *(Alternatively, start via `N` depending on cold/warm selection.)*
2. At the Forth prompt, type:
   ```text
   2 5 * .<CR>
   ```
   - **Expected output:** `10`.
3. Test colon definitions, loops, and Mathpack words by typing definitions and invoking them followed by `<CR>`.

---

## 5. NMOS 6502 2-Pass Assembler (`A` — `Assembler_ROM.raw`)

> **Note:** `Assembler_ROM.raw` is the original Rockwell R3224 **NMOS 6502** two-pass assembler. For 65C816 mnemonic entry and disassembly, use the Monitor's `I` and `K` commands directly.

### Cold Start & Address Range Prompts
1. At `<`, type `1`, wait for `LANG=`, type `A`, wait for `<`, then type:
   ```text
   N
   ```
2. Wait for `ASSEMBLER` and the `FROM=` prompt, then type start address:
   ```text
   2000<CR>
   ```
3. At `TO=`, enter the end address followed by `<CR>` to proceed with assembly.
````[cite: 4, 6, 7, 17]
