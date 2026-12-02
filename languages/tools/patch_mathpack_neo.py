#!/usr/bin/env python3
"""
Patch AIM-65 Forth Floating-Point Math Pack ($D000-$DFFF) disassembly for NEO:
- Redirect floating-point error exit at $D2D4 from `JMP 0xB535` (which runs
  with invalid IP=$C261) to `JMP 0xC282` (Forth V1.3 machine-code ABORT/warm
  entry, which resets stacks via $C2AC and sets IP=$C251 before entering $B535).
"""

import sys
from pathlib import Path


def patch_mathpack(asm_path: Path) -> None:
    text = asm_path.read_text(encoding="utf-8")
    old_line = "        JMP  0xB535                  ; D2D4  4C 35 B5"
    new_line = "        JMP  0xC282                  ; D2D4  4C 82 C2 (ABORT)"

    if new_line in text:
        print(f"[SKIP] {asm_path}: $D2D4 already patched -> $C282 (ABORT)")
        return

    if old_line not in text:
        raise RuntimeError(f"Expected instruction not found in {asm_path}: {old_line!r}")

    text = text.replace(old_line, new_line, 1)
    asm_path.write_text(text, encoding="utf-8")
    print(f"[PATCH] {asm_path}: $D2D4 JMP $B535 -> $C282 (ABORT)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <path/to/mathpack.s>", file=sys.stderr)
        sys.exit(1)
    patch_mathpack(Path(sys.argv[1]))
