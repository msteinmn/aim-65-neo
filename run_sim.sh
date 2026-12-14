#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIM_ROOT="$(cd "${SCRIPT_DIR}/aim65_neo_sim" && pwd)"

# Unified build artifacts (Monitor, SD-DOS, Editor, and Language ROMs in build/rom/)
ROM_DIR="${SCRIPT_DIR}/build/rom"
SDDOS_ROM="${ROM_DIR}/aim65_neo.raw"
EDITOR_ROM="${ROM_DIR}/Bank20_Editor.raw"
MONITOR_API_ROM="${ROM_DIR}/Bank20_MonitorAPI.raw"
DISASM_ROM="${ROM_DIR}/Bank20_Disasm.raw"
MNEMONIC_ROM="${ROM_DIR}/Bank20_Mnemonic.raw"
LINE_EDITOR_ROM="${ROM_DIR}/Bank20_LineEditor.raw"
MONITOR_ROM="${ROM_DIR}/Bank20_Monitor.raw"

# Combined & standalone Language ROM images produced by unified Makefile
BASIC_ASM_ROM="${ROM_DIR}/Basic_ROM.raw"         # 12 KB: BASIC ($B000-$CFFF) + Assembler ($D000-$DFFF)
FORTH_MATH_ROM="${ROM_DIR}/Forth_ROM.raw"        # 12 KB: Forth ($B000-$CFFF) + Mathpack ($D000-$DFFF)
PL65_ROM="${ROM_DIR}/PL65_ROM.raw"               #  8 KB: PL/65 ($B000-$CFFF)
PASCAL_16K_ROM="${ROM_DIR}/Pascal16K_ROM.raw"    # 16 KB: Pascal P2-P5 ($4000-$7FFF)
PASCAL_P6_ROM="${ROM_DIR}/PascalP6_ROM.raw"      #  4 KB: Pascal P6 ($B000-$BFFF)
MATH_ROM="${ROM_DIR}/Math_ROM.raw"               # 64 KB: Native Math ROM ($250000-$25FFFF)

LISTING_FILE="${ROM_DIR}/aim65_neo.txt"
SD_IMAGE="${SCRIPT_DIR}/build/os_sd.img"

# Locate the Python package directory containing __main__.py inside AIM-65-Neo-Sim
MAIN_PY="$(find "${SIM_ROOT}" -maxdepth 3 -name "__main__.py" | head -n 1)"
if [[ -z "${MAIN_PY}" ]]; then
    echo "ERROR: Could not find __main__.py anywhere under ${SIM_ROOT}" >&2
    exit 1
fi

PKG_DIR="$(dirname "${MAIN_PY}")"
PKG_NAME="$(basename "${PKG_DIR}")"
PKG_PARENT="$(dirname "${PKG_DIR}")"

FUZIX_MODE=0
FORWARD_ARGS=()
for arg in "$@"; do
    if [[ "${arg}" == "--fuzix" ]]; then
        FUZIX_MODE=1
    else
        FORWARD_ARGS+=("${arg}")
    fi
done

if [[ "${FUZIX_MODE}" -eq 1 ]]; then
    FUZIX_SD="${SCRIPT_DIR}/build/fuzix_sd.img"
    FUZIX_HEX="${SCRIPT_DIR}/fuzix/build/fuzix.hex"
    if [[ ! -f "${FUZIX_HEX}" ]]; then
        echo "[INFO] FUZIX kernel not found — running make -C fuzix all..." >&2
        make -C "${SCRIPT_DIR}/fuzix" all
    fi

    if [[ ! -f "${FUZIX_SD}" && -f "${SCRIPT_DIR}/fuzix/tools/mk_sdcard.py" ]]; then
        echo "[INFO] Building FUZIX SD image -> ${FUZIX_SD}..." >&2
        python3 "${SCRIPT_DIR}/fuzix/tools/mk_sdcard.py" -o "${FUZIX_SD}"
    fi

    FUZIX_OPT_ARGS=(--system neo -q --fuzix-hex "${FUZIX_HEX}")
    [[ -f "${FUZIX_SD}" ]] && FUZIX_OPT_ARGS+=(--sd-image "${FUZIX_SD}")

    PYTHONPATH="${PKG_PARENT}${PYTHONPATH:+:${PYTHONPATH}}" \
        exec python3 -m "${PKG_NAME}" \
            --fuzix \
            "${FUZIX_OPT_ARGS[@]}" \
            ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"}
fi

# Build Monitor, SD-DOS, Editor, Language ROMs, and OS SD image if missing
if [[ ! -f "${MONITOR_ROM}" || ! -f "${SDDOS_ROM}" || ! -f "${EDITOR_ROM}" || ! -f "${SD_IMAGE}" ]]; then
    echo "[INFO] Build artifacts or OS SD image not found — running make..." >&2
    make -C "${SCRIPT_DIR}"
fi

# Build optional flags and positional ROM/listing arguments separately
OPT_ARGS=()
if [[ -f "${SD_IMAGE}" ]]; then
    OPT_ARGS+=(--sd-image "${SD_IMAGE}")
fi

# Memory Map: 2 MB SRAM ($000000-$1FFFFF) + 512 KB Flash ($200000-$27FFFF)
#   Flash Bank $20 ($20E000-$20FFFF): Monitor ROM (also overlaid at $00E000 on reset)
#   Flash Bank $21 ($21B000-$21DFFF): Native SD-DOS (currently linked at $03B000)
#   Flash Bank $22 ($22B000-$22DFFF): Native Editor (currently linked at $06B000)
#   Flash Bank $23 ($23B000-$23DFFF): BASIC (8 KB) + Assembler (4 KB)
#   Flash Bank $24 ($24B000-$24DFFF): Forth (8 KB) + Mathpack (4 KB)
#   Flash Bank $25 ($25B000-$25CFFF): PL/65 (8 KB)
#   Flash Bank $26 ($264000-$267FFF): Pascal 16K P2-P5 (16 KB)
#   Flash Bank $27 ($27B000-$27BFFF): Pascal P6 (4 KB)

BASIC_ROM="${ROM_DIR}/Basic_ROM.raw"             #  8 KB: BASIC ($21B000-$21CFFF)
ASM_ROM="${ROM_DIR}/Assembler_ROM.raw"           #  4 KB: Assembler ($21D000-$21DFFF)
FORTH_ROM="${ROM_DIR}/Forth_ROM.raw"             #  8 KB: Forth ($22B000-$22CFFF)
MATHPACK_ROM="${ROM_DIR}/Mathpack_ROM.raw"       #  4 KB: Mathpack ($22D000-$22DFFF)
PL65_ROM="${ROM_DIR}/PL65_ROM.raw"               #  8 KB: PL/65 ($23B000-$23CFFF)
PASCAL_16K_ROM="${ROM_DIR}/Pascal16K_ROM.raw"    # 16 KB: Pascal P2-P5 ($244000-$247FFF)
PASCAL_P6_ROM="${ROM_DIR}/PascalP6_ROM.raw"      #  4 KB: Pascal P6 ($24B000-$24BFFF)
MATH_ROM="${ROM_DIR}/Math_ROM.raw"               # 64 KB: Native Math ROM ($250000-$25FFFF)
FUZIX_ROM="${ROM_DIR}/Fuzix_ROM.raw"             # 64 KB: Flash-resident FUZIX Kernel ($270000-$27FFFF)

POS_ARGS=(
    "${SDDOS_ROM}"   '$200000'
    "${EDITOR_ROM}"  '$205000'
    "${MONITOR_ROM}" '$20E000'
)

[[ -f "${MONITOR_API_ROM}" ]] && POS_ARGS+=("${MONITOR_API_ROM}" '$208000')
[[ -f "${DISASM_ROM}"      ]] && POS_ARGS+=("${DISASM_ROM}"      '$209000')
[[ -f "${MNEMONIC_ROM}"    ]] && POS_ARGS+=("${MNEMONIC_ROM}"    '$20A000')
[[ -f "${LINE_EDITOR_ROM}" ]] && POS_ARGS+=("${LINE_EDITOR_ROM}" '$20B000')

[[ -f "${BASIC_ROM}"      ]] && POS_ARGS+=("${BASIC_ROM}"      '$21B000')
[[ -f "${ASM_ROM}"        ]] && POS_ARGS+=("${ASM_ROM}"        '$21D000')
[[ -f "${FORTH_ROM}"      ]] && POS_ARGS+=("${FORTH_ROM}"      '$22B000')
[[ -f "${MATHPACK_ROM}"   ]] && POS_ARGS+=("${MATHPACK_ROM}"   '$22D000')
[[ -f "${PL65_ROM}"       ]] && POS_ARGS+=("${PL65_ROM}"       '$23B000')
[[ -f "${PASCAL_16K_ROM}" ]] && POS_ARGS+=("${PASCAL_16K_ROM}" '$244000')
[[ -f "${PASCAL_P6_ROM}"  ]] && POS_ARGS+=("${PASCAL_P6_ROM}"  '$24B000')
[[ -f "${MATH_ROM}"       ]] && POS_ARGS+=("${MATH_ROM}"       '$250000')
[[ -f "${FUZIX_ROM}"      ]] && POS_ARGS+=("${FUZIX_ROM}"      '$270000')

if [[ -f "${LISTING_FILE}" ]]; then
    POS_ARGS+=("${LISTING_FILE}")
fi

# Pass all optional flags ($@ and OPT_ARGS) BEFORE positional files_and_addrs
PYTHONPATH="${PKG_PARENT}${PYTHONPATH:+:${PYTHONPATH}}" \
    exec python3 -m "${PKG_NAME}" \
        --system neo \
        ${OPT_ARGS[@]+"${OPT_ARGS[@]}"} \
        "$@" \
        "${POS_ARGS[@]}"
