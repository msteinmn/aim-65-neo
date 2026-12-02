#!/usr/bin/env python3
"""
Patch AIM-65 BASIC V1.1 in Stage 2 NEO assembly output:
1. Replaces legacy RIOT 6532 ($A480/$A482) polling in L_B640 (ISCNTC) with
   a call to the NEO Monitor's non-blocking RCHTTY trampoline.
2. Replaces Rubout ($7F) check in INLIN with Backspace ($08 / #RUB) so
   standard terminal Backspace edits BASIC lines cleanly.
"""
import re
import sys

OLD_BLOCK = re.compile(
    r"L_B640:\s*\n"
    r"\s*LDA\s+RAM_A480\s*;[^\n]*\n"
    r"\s*PHA\s*;[^\n]*\n"
    r"\s*LDA\s+#0x7F\s*;[^\n]*\n"
    r"\s*STA\s+RAM_A480\s*;[^\n]*\n"
    r"\s*PHA\s*;[^\n]*\n"
    r"\s*PLA\s*;[^\n]*\n"
    r"\s*LDA\s+RAM_A482\s*;[^\n]*\n"
    r"\s*ROL\s+A\s*;[^\n]*\n"
    r"\s*PLA\s*;[^\n]*\n"
    r"\s*STA\s+RAM_A480\s*;[^\n]*\n"
    r"\s*BCS\s+L_B63F\s*;[^\n]*\n"
    r"\s*JSR\s+GETTTY\s*;[^\n]*\n"
    r"\s*LDA\s+#0x03\s*;[^\n]*\n"
    r"\s*CMP\s+#0x03\s*;[^\n]*\n",
    re.MULTILINE,
)

NEW_BLOCK = """\
L_B640:
        PHX                          ; Preserve X across RCHTTY
        PHY                          ; Preserve Y (critical: LIST holds line offset in Y!)
        JSR  RCHTTY                  ; NEO Patch: Poll UART via RCHTTY (C=1 on ESC/^C)
        PLY                          ; Restore Y
        PLX                          ; Restore X
        BCC  L_B63F                  ; No break -> RTS
        LDA  #0x03                   ; Break detected -> set Z=1, C=1 for BREAK
        CMP  #0x03                   ; Z=1, C=1 -> falls into L_B65C -> BREAK
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
        NOP
"""

# Patch INLIN Rubout ($7F) -> Backspace ($08)
BS_OLD = re.compile(
    r"^[ \t]*CMP[ \t]+#0x20[^\n]*\n"
    r"^[ \t]*BCC[ \t]+L_B396[^\n]*\n"
    r"^[ \t]*CMP[ \t]+#0x7F[^\n]*\n"
    r"^[ \t]*BEQ[ \t]+L_B356[^\n]*\n",
    re.MULTILINE,
)

BS_NEW = (
    "        CMP  #0x08                   ; NEO Patch: Use BS ($08) instead of DEL ($7F)\n"
    "        BEQ  L_B356\n"
    "        CMP  #0x20\n"
    "        BCC  L_B396\n"
)


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <path/to/basic.s>", file=sys.stderr)
        return 1

    path = sys.argv[1]
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()

    # Ensure RCHTTY is declared .extern if not already present in basic.s
    if not re.search(r"^\s*\.extern\b.*\bRCHTTY\b", src, re.MULTILINE):
        src = re.sub(
            r"(^\s*\.extern\b[^\n]*\n)",
            r"\1        .extern RCHTTY\n",
            src,
            count=1,
            flags=re.MULTILINE,
        )

    patched, count = OLD_BLOCK.subn(NEW_BLOCK, src, count=1)
    if count != 1:
        print(f"ERROR: Could not locate exact L_B640 RIOT block in {path}", file=sys.stderr)
        return 1

    patched, bs_count = BS_OLD.subn(BS_NEW, patched, count=1)
    if bs_count != 1:
        print(f"ERROR: Could not locate INLIN CMP #0x7F in {path}", file=sys.stderr)
        return 1

    with open(path, "w", encoding="utf-8") as f:
        f.write(patched)

    print(f"[PATCH] Replaced L_B640 RIOT poll (JSR RCHTTY) and INLIN BS ($08) in {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
