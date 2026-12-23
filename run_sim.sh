#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIM_ROOT="$(cd "${SCRIPT_DIR}/aim65_neo_sim" && pwd)"

ROM_DIR="${SCRIPT_DIR}/build/rom"
SDDOS_ROM="${ROM_DIR}/aim65_neo.raw"
EDITOR_ROM="${ROM_DIR}/Bank20_Editor.raw"
MONITOR_API_ROM="${ROM_DIR}/Bank20_MonitorAPI.raw"
DISASM_ROM="${ROM_DIR}/Bank20_Disasm.raw"
MNEMONIC_ROM="${ROM_DIR}/Bank20_Mnemonic.raw"
LINE_EDITOR_ROM="${ROM_DIR}/Bank20_LineEditor.raw"
MONITOR_ROM="${ROM_DIR}/Bank20_Monitor.raw"

BASIC_ROM="${ROM_DIR}/Basic_ROM.raw"             #  8 KB: BASIC ($21B000-$21CFFF)
ASM_ROM="${ROM_DIR}/Assembler_ROM.raw"           #  4 KB: Assembler ($21D000-$21DFFF)
FORTH_ROM="${ROM_DIR}/Forth_ROM.raw"             #  8 KB: Forth ($22B000-$22CFFF)
MATHPACK_ROM="${ROM_DIR}/Mathpack_ROM.raw"       #  4 KB: Mathpack ($22D000-$22DFFF)
PL65_ROM="${ROM_DIR}/PL65_ROM.raw"               #  8 KB: PL/65 ($23B000-$23CFFF)
PASCAL_16K_ROM="${ROM_DIR}/Pascal16K_ROM.raw"    # 16 KB: Pascal P2-P5 ($244000-$247FFF)
PASCAL_P6_ROM="${ROM_DIR}/PascalP6_ROM.raw"      #  4 KB: Pascal P6 ($24B000-$24BFFF)
MATH_ROM="${ROM_DIR}/Math_ROM.raw"               # 16 KB: Shared Math ROM ($250000-$253FFF)
FUZIX_ROM="${ROM_DIR}/Fuzix_ROM.raw"             # 64 KB: Flash-resident FUZIX Kernel ($270000-$27FFFF)

LISTING_FILE="${ROM_DIR}/aim65_neo.txt"
SD_IMAGE="${SCRIPT_DIR}/build/dual_sd.img"

MAIN_PY="$(find "${SIM_ROOT}" -maxdepth 3 -name "__main__.py" | head -n 1)"
if [[ -z "${MAIN_PY}" ]]; then
    echo "ERROR: Could not find __main__.py anywhere under ${SIM_ROOT}" >&2
    exit 1
fi

PKG_DIR="$(dirname "${MAIN_PY}")"
PKG_NAME="$(basename "${PKG_DIR}")"
PKG_PARENT="$(dirname "${PKG_DIR}")"

FUZIX_MODE=0
WEB_MODE=0
CUSTOM_SD=0
QUIET_MODE=1
FORWARD_ARGS=()
for arg in "$@"; do
    case "${arg}" in
        --fuzix)
            FUZIX_MODE=1
            ;;
        --sd-image|--sd-image=*)
            CUSTOM_SD=1
            FORWARD_ARGS+=("${arg}")
            ;;
        --web)
            WEB_MODE=1
            ;;
        --verbose)
            QUIET_MODE=0
            ;;
        -q|--quiet)
            QUIET_MODE=1
            ;;
        *)
            FORWARD_ARGS+=("${arg}")
            ;;
    esac
done


_pick_free_port() {
    local py_bin="$1" pref="$2"
    "${py_bin}" -c "
import socket, sys
pref = int(sys.argv[1])
for p in (pref, 0):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', p))
            print(s.getsockname()[1])
            sys.exit(0)
    except OSError:
        continue
" "${pref}"
}

launch_with_web() {
    local py_bin="${SCRIPT_DIR}/.venv/bin/python3"
    [[ -x "${py_bin}" ]] || py_bin="python3"
    local tcp_port
    local web_port
    tcp_port="$(_pick_free_port "${py_bin}" "${NEO_CONSOLE_TCP:-9650}")"
    web_port="$(_pick_free_port "${py_bin}" "${NEO_WEB_PORT:-8650}")"

    echo "[WEB] Starting AIM-65 NEO simulator on TCP 127.0.0.1:${tcp_port}..."
    PYTHONPATH="${PKG_PARENT}${PYTHONPATH:+:${PYTHONPATH}}" \
        "${py_bin}" -m "${PKG_NAME}" --console-tcp "${tcp_port}" "$@" &
    local sim_pid=$!

    cleanup_web() {
        if kill -0 "${sim_pid}" 2>/dev/null; then
            kill "${sim_pid}" 2>/dev/null || true
            wait "${sim_pid}" 2>/dev/null || true
        fi
    }
    trap cleanup_web EXIT INT TERM
    sleep 0.25

    echo "[WEB] Launching Web Terminal Concentrator on http://127.0.0.1:${web_port} ..."
    "${py_bin}" "${SCRIPT_DIR}/tools/neo_term.py" \
        --ai-proxy-port 8799 \
        --port "${web_port}" \
        --auto-serial "socket://127.0.0.1:${tcp_port}" \
        --open
}

if [[ "${FUZIX_MODE}" -eq 1 ]]; then
    FUZIX_SD="${SCRIPT_DIR}/build/fuzix_sd.img"
    FUZIX_HEX="${SCRIPT_DIR}/fuzix/build/fuzix.hex"
    if [[ ! -f "${FUZIX_HEX}" ]]; then
        echo "[INFO] FUZIX kernel not found — running make -C fuzix all..." >&2
        make -C "${SCRIPT_DIR}/fuzix" all
    fi

    if [[ "${CUSTOM_SD}" -eq 0 && ! -f "${FUZIX_SD}" && -f "${SCRIPT_DIR}/fuzix/tools/mk_sdcard.py" ]]; then
        echo "[INFO] Building FUZIX SD image -> ${FUZIX_SD}..." >&2
        python3 "${SCRIPT_DIR}/fuzix/tools/mk_sdcard.py" -o "${FUZIX_SD}"
    fi

    FUZIX_OPT_ARGS=(--system neo --fuzix-hex "${FUZIX_HEX}")
    [[ "${QUIET_MODE}" -eq 1 ]] && FUZIX_OPT_ARGS+=(-q)
    [[ "${CUSTOM_SD}" -eq 0 && -f "${FUZIX_SD}" ]] && FUZIX_OPT_ARGS+=(--sd-image "${FUZIX_SD}")

    if [[ "${WEB_MODE}" -eq 1 ]]; then
        launch_with_web --fuzix "${FUZIX_OPT_ARGS[@]}" ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"}
        exit $?
    fi
    PYTHONPATH="${PKG_PARENT}${PYTHONPATH:+:${PYTHONPATH}}" \
        exec python3 -m "${PKG_NAME}" \
            --fuzix \
            "${FUZIX_OPT_ARGS[@]}" \
            ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"}
fi

# Build ROMs and dual-boot SD image (active=fat -> boots into Monitor) if missing
if [[ ! -f "${MONITOR_ROM}" || ! -f "${SDDOS_ROM}" || ! -f "${EDITOR_ROM}" || ! -f "${FUZIX_ROM}" ]]; then
    echo "[INFO] Build artifacts not found — running make && make dual-sd..." >&2
    make -C "${SCRIPT_DIR}"
    make -C "${SCRIPT_DIR}" dual-sd
elif [[ "${CUSTOM_SD}" -eq 0 && ! -f "${SD_IMAGE}" ]]; then
    echo "[INFO] Dual-boot SD image not found — running make dual-sd..." >&2
    make -C "${SCRIPT_DIR}" dual-sd
fi

OPT_ARGS=()
[[ "${QUIET_MODE}" -eq 1 ]] && OPT_ARGS+=(-q)
if [[ "${CUSTOM_SD}" -eq 0 && -f "${SD_IMAGE}" ]]; then
    OPT_ARGS+=(--sd-image "${SD_IMAGE}")
fi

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

if [[ "${WEB_MODE}" -eq 1 ]]; then
    launch_with_web --system neo ${OPT_ARGS[@]+"${OPT_ARGS[@]}"} ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"} "${POS_ARGS[@]}"
    exit $?
fi
PYTHONPATH="${PKG_PARENT}${PYTHONPATH:+:${PYTHONPATH}}" \
    exec python3 -m "${PKG_NAME}" \
        --system neo \
        ${OPT_ARGS[@]+"${OPT_ARGS[@]}"} \
        ${FORWARD_ARGS[@]+"${FORWARD_ARGS[@]}"} \
        "${POS_ARGS[@]}"
