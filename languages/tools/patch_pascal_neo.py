#!/usr/bin/env python3
"""Patch AIM-65 Pascal P6 ROM assembly (pascal_p6.s) for NEO Monitor."""
import re
import sys
from pathlib import Path
from typing import List, Tuple


def _ensure_externs(text: str, symbols: List[str]) -> str:
    missing = [
        s for s in symbols
        if not re.search(rf"^\s*\.extern\b.*\b{re.escape(s)}\b", text, re.MULTILINE)
    ]
    if not missing:
        return text
    ext_line = "        .extern " + ", ".join(missing) + "\n"
    if re.search(r"^\s*\.extern\b", text, re.MULTILINE):
        return re.sub(
            r"(^\s*\.extern\b[^\n]*\n)",
            r"\1" + ext_line,
            text,
            count=1,
            flags=re.MULTILINE,
        )
    return ext_line + text


def patch_p6(text: str) -> Tuple[str, int]:
    """Replace legacy RIOT $A480/$A482 block ($BF18..$BF3A, 35 bytes) with RCHTTY."""
    old_block = (
        "        .byte 0xAD, 0x82, 0xA4, 0xC9, 0xFF, 0xF0, 0x0A, 0x20, 0x07, 0xE9, 0x10, 0x02, 0xA9, 0x01, 0x49, 0x7F ; BF18  ....... ......I.\n"
        "        .byte 0x60, 0xA9, 0xBF, 0x8D, 0x80, 0xA4, 0xAD, 0x82, 0xA4, 0x49, 0xFD, 0x08, 0xA9, 0xFF, 0x8D, 0x80 ; BF28  `........I......\n"
        "        .byte 0xA4, 0x28, 0x60                                                ; BF38  .(`"
    )
    if old_block not in text:
        print("[SKIP] pascal_p6.s: RIOT $A480/$A482 block not matched (already patched?)")
        return text, 0

    text = _ensure_externs(text, ["RCHTTY"])
    nops = ", ".join(["0xEA"] * 31)
    new_block = (
        "        JSR RCHTTY ; NEO patch: poll UART instead of RIOT $A482/$A480 (3B)\n"
        "        RTS        ; (1B)\n"
        f"        .byte {nops} ; 31B padding to preserve $BF3B offset"
    )
    text = text.replace(old_block, new_block, 1)
    print("[PATCH] pascal_p6.s: replaced 35-byte RIOT $A480/$A482 block with JSR RCHTTY + RTS")
    return text, 1


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <pascal_p6.s>", file=sys.stderr)
        return 1
    p = Path(sys.argv[1])
    if p.name == "pascal_16k.s":
        # pascal_16k.s Monitor calls (INALL, HEX, CRLF_1, OUTPUT) are now decoded natively via --entry flags!
        return 0
    if p.name != "pascal_p6.s":
        print(f"Unsupported Pascal file: {p}", file=sys.stderr)
        return 1

    orig = p.read_text(encoding="utf-8")
    patched, count = patch_p6(orig)
    if count > 0 and patched != orig:
        p.write_text(patched, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
