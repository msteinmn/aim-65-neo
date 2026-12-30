#!/usr/bin/env bash
set -euo pipefail

# On-demand starter for Docker Desktop and the ChromaDB RAG container.
# All logs go to stderr so MCP stdio servers can invoke this safely.
MODE="${1:-docker}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$REPO_ROOT/docker/docker-compose.rag.yml"
DOCKER="${DOCKER:-docker}"
CHROMA_URL="${CHROMA_URL:-http://127.0.0.1:8000}"
DOCKER_WAIT_SECS="${DOCKER_WAIT_SECS:-90}"
CHROMA_WAIT_SECS="${CHROMA_WAIT_SECS:-30}"

chroma_ready() {
  curl -sf --connect-timeout 1 --max-time 2 "$CHROMA_URL/api/v2/heartbeat" >/dev/null 2>&1
}

ensure_docker() {
  if ! command -v "$DOCKER" >/dev/null 2>&1; then
    echo "[ERROR] '$DOCKER' CLI not found. Install Docker Desktop first." >&2
    exit 1
  fi
  if "$DOCKER" info >/dev/null 2>&1; then
    return 0
  fi
  if [[ "$(uname -s)" == "Darwin" ]] && { [[ -d "/Applications/Docker.app" ]] || [[ -d "$HOME/Applications/Docker.app" ]]; }; then
    echo "[INFO] Starting Docker Desktop in background..." >&2
    open -g -a Docker
  else
    echo "[ERROR] Docker daemon is not running; start it manually." >&2
    exit 1
  fi
  local start="$SECONDS"
  local elapsed=0
  while ! "$DOCKER" info >/dev/null 2>&1; do
    elapsed=$((SECONDS - start))
    if (( elapsed >= DOCKER_WAIT_SECS )); then
      echo "[ERROR] Timed out after ${DOCKER_WAIT_SECS}s waiting for Docker daemon." >&2
      exit 1
    fi
    sleep 1
  done
  elapsed=$((SECONDS - start))
  echo "[OK] Docker daemon ready (${elapsed}s)." >&2
}

ensure_rag() {
  if ! command -v curl >/dev/null 2>&1; then
    echo "[ERROR] curl not found; required for ChromaDB health checks." >&2
    exit 1
  fi
  if chroma_ready; then
    return 0
  fi
  ensure_docker
  if [[ ! -f "$COMPOSE_FILE" ]]; then
    echo "[ERROR] Missing $COMPOSE_FILE" >&2
    exit 1
  fi
  echo "[INFO] Starting ChromaDB container (aim65neo-chroma)..." >&2
  "$DOCKER" compose -f "$COMPOSE_FILE" up -d >&2
  local start="$SECONDS"
  local elapsed=0
  while ! chroma_ready; do
    elapsed=$((SECONDS - start))
    if (( elapsed >= CHROMA_WAIT_SECS )); then
      echo "[ERROR] Timed out after ${CHROMA_WAIT_SECS}s waiting for ChromaDB at $CHROMA_URL" >&2
      "$DOCKER" logs --tail 20 aim65neo-chroma >&2 || true
      exit 1
    fi
    sleep 1
  done
  elapsed=$((SECONDS - start))
  echo "[OK] ChromaDB ready at $CHROMA_URL (${elapsed}s)." >&2
}

case "$MODE" in
  docker)
    ensure_docker
    ;;
  rag)
    ensure_rag
    ;;
  *)
    echo "Usage: $0 {docker|rag}" >&2
    exit 1
    ;;
esac
