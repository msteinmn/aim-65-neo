#!/usr/bin/env python3
"""Patch AIM-65 Forth cold-start UKEY vector ($FE83 -> symbolic .word CUREAD_NEO)."""
import sys

def main():
    if len(sys.argv) != 2:
        sys.exit(f"Usage: {sys.argv[0]} <forth.s>")

    path = sys.argv[1]
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    old = "0x4F, 0xC2, 0x4F, 0xC2, 0x83, 0xFE, 0x79, 0xB2"
    new = (
        "0x4F, 0xC2, 0x4F, 0xC2\n"
        "        .extern CUREAD_NEO\n"
        "        .word CUREAD_NEO\n"
        "        .byte 0x79, 0xB2"
    )

    changed = False

    if ".word CUREAD_NEO" in text:
        print(f"[SKIP] {path}: UKEY already patched -> .word CUREAD_NEO")
    elif old in text:
        text = text.replace(old, new, 1)
        changed = True
        print(f"[PATCH] {path}: UKEY $FE83 -> .word CUREAD_NEO")
    else:
        sys.exit(f"ERROR: Could not find UKEY cold-start vector ({old}) in {path}")

    # Patch ?TTY ($C9CA): stop polling VIA DRB ($A800) PB3; always return TRUE (1)
    old_tty = "0xAD, 0x00, 0xA8, 0x29, 0x08, 0xD0, 0x01, 0xC8, 0x98"
    new_tty = "0xA9, 0x01, 0xEA, 0xEA, 0xEA, 0xEA, 0xEA, 0xEA, 0xEA"

    if new_tty in text:
        print(f"[SKIP] {path}: ?TTY ($C9CA) already patched -> always TRUE")
    elif old_tty in text:
        text = text.replace(old_tty, new_tty, 1)
        changed = True
        print(f"[PATCH] {path}: ?TTY ($C9CA) LDA $A800 -> LDA #$01 (always TTY)")
    else:
        sys.exit(f"ERROR: Could not find ?TTY ($C9CA) bytes in {path}")

    if changed:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

if __name__ == "__main__":
    main()
