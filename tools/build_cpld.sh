#!/usr/bin/env bash
set -euo pipefail

IMAGE="ghcr.io/muratovas/sdk-docker-cpld-max2:13.0"
PROJECT="AIM65_CPLD"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${REPO_ROOT}/hdl/cpld"
BLD_DIR="${REPO_ROOT}/build/cpld"

# 1. Check Docker CLI & daemon
if ! command -v docker >/dev/null 2>&1; then
    echo "[ERROR] 'docker' CLI not found in PATH. Install Docker Desktop to build the CPLD." >&2
    exit 1
fi

if ! docker info >/dev/null 2>&1; then
    echo "[ERROR] Docker daemon is not running." >&2
    echo "        Start Docker Desktop and re-run 'make cpld'." >&2
    exit 1
fi

# 2. Prepare clean build workspace in build/cpld
mkdir -p "${BLD_DIR}"
tr -d '\r' < "${SRC_DIR}/${PROJECT}.v"   > "${BLD_DIR}/${PROJECT}.v"
tr -d '\r' < "${SRC_DIR}/${PROJECT}.qsf" > "${BLD_DIR}/${PROJECT}.qsf"
tr -d '\r' < "${SRC_DIR}/${PROJECT}.sdc" > "${BLD_DIR}/${PROJECT}.sdc"
printf 'PROJECT_REVISION = "%s"\n' "${PROJECT}" > "${BLD_DIR}/${PROJECT}.qpf"

echo "=== Building ${PROJECT} (EPM570T100C5) via Docker Quartus II 13.0sp1 ==="

docker run --rm --platform linux/amd64 \
    -v "${BLD_DIR}:/work" \
    -w /work \
    "${IMAGE}" \
    bash -c '
        set -euo pipefail
        QUARTUS_SH=$(find /opt -name quartus_sh -type f -perm -111 2>/dev/null | head -n 1)
        QUARTUS_BIN=$(dirname "${QUARTUS_SH}")
        QUARTUS_ROOT=$(dirname "${QUARTUS_BIN}")
        export QUARTUS_ROOTDIR="${QUARTUS_ROOT}"
        export PATH="${QUARTUS_ROOT}/bin:${QUARTUS_BIN}:${PATH}"
        export LD_LIBRARY_PATH="${QUARTUS_BIN}:${QUARTUS_ROOT}/linux:${LD_LIBRARY_PATH:-}"

        echo "[1/5] quartus_map..."
        quartus_map "'"${PROJECT}"'" > quartus_map.log 2>&1 || { grep -E "^Error|^Critical Warning" quartus_map.log | head -n 40; exit 1; }
        echo "[2/5] quartus_fit..."
        quartus_fit "'"${PROJECT}"'" > quartus_fit.log 2>&1 || { grep -E "^Error|^Critical Warning" quartus_fit.log | head -n 40; exit 1; }
        echo "[3/5] quartus_asm..."
        quartus_asm "'"${PROJECT}"'" > quartus_asm.log 2>&1 || { grep -E "^Error|^Critical Warning" quartus_asm.log | head -n 40; exit 1; }
        echo "[4/5] quartus_sta..."
        quartus_sta "'"${PROJECT}"'" > quartus_sta.log 2>&1 || echo "  (STA reported warnings; see build/cpld/quartus_sta.log)"
        echo "[5/5] quartus_cpf (POF -> SVF for openFPGALoader)..."
        quartus_cpf -c -q 1MHz -g 3.3 -n p "'"${PROJECT}"'.pof" "'"${PROJECT}"'.svf" > quartus_cpf.log 2>&1 || { cat quartus_cpf.log; exit 1; }

        echo ""
        echo "--- Resource Summary ---"
        grep -i -E "Device|Total logic elements|Total pins" "'"${PROJECT}"'.fit.rpt" 2>/dev/null | head -n 10 || true
        ls -lh "'"${PROJECT}"'.pof" "'"${PROJECT}"'.svf" 2>/dev/null || true
    '

echo "=== CPLD build complete: build/cpld/${PROJECT}.pof + ${PROJECT}.svf ==="
