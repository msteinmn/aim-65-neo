#!/usr/bin/env bash
set -euo pipefail

# Local filenames (all in the current directory)
SD_IMG="./sdcard.img"
INJECT_SCRIPT="./inject_sd.py"
SRC_ASM="./AIM-65 Monitor AIM Assembler Format.s"
STRIPPED_OUT="./out.s"
TARGET_SD_NAME="MON.S"
OBJ_SD_NAME="obj.o"
OUT_BIN="./mon_8k.bin"
REF_BIN="./Rockwell AIM-65 Monitor \$B11B Original.bin"

usage() {
    echo "Usage: $0 [inject|verify|all]"
    echo "  inject : Strip source and inject $TARGET_SD_NAME into $SD_IMG (Step a)"
    echo "  verify : Extract $OBJ_SD_NAME from $SD_IMG and compare to reference ROM (Steps b & c)"
    echo "  all    : Run inject, then verify (default)"
    exit 1
}

step_inject() {
    echo "=== Step A: Stripping & injecting $TARGET_SD_NAME into $SD_IMG ==="
    python3 "$INJECT_SCRIPT" \
        --strip \
        --out "$STRIPPED_OUT" \
        "$SD_IMG" \
        "$SRC_ASM" \
        "$TARGET_SD_NAME"
    echo "Done. Ready to assemble $TARGET_SD_NAME -> $OBJ_SD_NAME on AIM-65 NEO."
}

step_verify() {
    echo "=== Step B: Extracting $OBJ_SD_NAME from $SD_IMG ==="
    python3 - "$SD_IMG" "$OBJ_SD_NAME" "$OUT_BIN" <<'PY'
import struct, sys

sd_path, obj_name, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
img = open(sd_path, "rb").read()

# Scan 64 directory entries (22 bytes each across sectors 0..2)
sect = length = None
for idx in range(64):
    ent = img[idx * 22 : (idx + 1) * 22]
    if ent[11] & 0x01:
        name = ent[:11].decode("ascii", errors="ignore").strip()
        if name == obj_name:
            sect, length, _ = struct.unpack("<HHH", ent[12:18])
            break

if sect is None:
    sys.exit(f"ERROR: '{obj_name}' not found in {sd_path} directory.")

print(f"Found '{obj_name}': start_sector=0x{sect:04X}, file_size=0x{length:04X} ({length} bytes)")
raw = img[sect * 512 : sect * 512 + length]

rom = bytearray(0x2000)
i, total, records = 0, 0, 0
while i < len(raw):
    if raw[i] != 0x3B:  # ';'
        i += 1
        continue
    cnt = raw[i + 1]
    if cnt == 0:
        break
    addr = (raw[i + 2] << 8) | raw[i + 3]
    payload = raw[i + 4 : i + 4 + cnt]
    for b_idx, b in enumerate(payload):
        if 0xE000 <= addr + b_idx <= 0xFFFF:
            rom[(addr + b_idx) - 0xE000] = b
    total += cnt
    records += 1
    i += 4 + cnt + 4

open(out_path, "wb").write(rom)
print(f"Unpacked {total} binary bytes across {records} records -> {out_path}")
print(f"Vectors: $FFF9=${rom[0x1FF9]:02X}, NMI=${rom[0x1FFA]|(rom[0x1FFB]<<8):04X}, RST=${rom[0x1FFC]|(rom[0x1FFD]<<8):04X}, IRQ=${rom[0x1FFE]|(rom[0x1FFF]<<8):04X}")
print(f"16-bit sum: ${sum(rom) & 0xFFFF:04X}")
PY

    echo ""
    echo "=== Step C: Comparing $OUT_BIN vs $REF_BIN ==="
    python3 - "$OUT_BIN" "$REF_BIN" <<'PY'
import sys

a = open(sys.argv[1], "rb").read()
b = open(sys.argv[2], "rb").read()

diffs = [0xE000 + i for i, (x, y) in enumerate(zip(a, b)) if x != y]
code_diffs = [addr for addr in diffs if not (0xEFB2 <= addr <= 0xEFFF or 0xFFC4 <= addr <= 0xFFF8)]

print(f"Total differing bytes : {len(diffs)}")
if diffs:
    print(f"Diff address range    : ${min(diffs):04X} .. ${max(diffs):04X}")
print(f"Code/vector diffs     : {len(code_diffs)} {code_diffs if code_diffs else '(PASS - 100% functional match)'}")
PY
}

MODE="${1:-all}"
case "$MODE" in
    inject) step_inject ;;
    verify) step_verify ;;
    all)    step_inject; echo ""; step_verify ;;
    *)      usage ;;
esac
