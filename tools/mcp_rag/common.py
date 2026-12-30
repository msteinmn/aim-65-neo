"""Shared ChromaDB v2 REST, Ollama embedding, and tokenization helpers."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional

import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
CHROMA_DIR = REPO_ROOT / ".chroma_db"
MANIFEST_PATH = CHROMA_DIR / "manifest.json"
BM25_CORPUS_PATH = CHROMA_DIR / "bm25_corpus.json"
SYMBOLS_PATH = CHROMA_DIR / "symbols.json"

CHROMA_URL = os.environ.get("CHROMA_URL", "http://127.0.0.1:8765").rstrip("/")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
EMBED_MODEL = os.environ.get("AIM65_EMBED_MODEL", "nomic-embed-text")
COLLECTION_NAME = os.environ.get("AIM65_CHROMA_COLLECTION", "aim65_neo")
CHROMA_TENANT = os.environ.get("CHROMA_TENANT", "default_tenant")
CHROMA_DATABASE = os.environ.get("CHROMA_DATABASE", "default_database")

_TOKEN_RE = re.compile(r"\$[0-9a-fA-F]+|0x[0-9a-fA-F]+|[A-Za-z_][A-Za-z0-9_]*|[0-9]+")


def log(msg: str) -> None:
    """Write diagnostics exclusively to stderr so MCP stdio stays clean."""
    print(msg, file=sys.stderr, flush=True)


def tokenize_code(text: str) -> List[str]:
    """Code-aware tokenizer preserving hex addresses and splitting identifiers."""
    tokens: List[str] = []
    for raw in _TOKEN_RE.findall(text):
        low = raw.lower()
        tokens.append(low)
        if "_" in low:
            for part in low.split("_"):
                if len(part) >= 2:
                    tokens.append(part)
    return tokens


def ensure_rag_running() -> None:
    """Start Docker Desktop and ChromaDB container on demand if not already up."""
    helper = REPO_ROOT / "scripts" / "ensure_docker.sh"
    if not helper.is_file():
        raise RuntimeError(f"Missing helper script: {helper}")
    proc = subprocess.run(
        [str(helper), "rag"],
        cwd=str(REPO_ROOT),
        stdout=sys.stderr,
        stderr=sys.stderr,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ensure_docker.sh rag failed with exit code {proc.returncode}")


class OllamaEmbedder:
    """Thin client for Ollama /api/embed with /api/embeddings fallback."""

    def __init__(
        self,
        base_url: str = OLLAMA_URL,
        model: str = EMBED_MODEL,
        timeout: float = 120.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.session = requests.Session()
        self._use_legacy: Optional[bool] = None

    def is_available(self) -> bool:
        try:
            r = self.session.get(f"{self.base_url}/api/tags", timeout=2.0)
            if r.status_code != 200:
                return False
            models = r.json().get("models", [])
            return any(m.get("name", "").startswith(self.model) for m in models)
        except Exception:
            return False

    def embed(self, texts: List[str], prefix: str = "search_document: ") -> List[List[float]]:
        if not texts:
            return []
        prepared = [f"{prefix}{t[:6000]}" if prefix else t[:6000] for t in texts]

        if self._use_legacy is not True:
            r = self.session.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model, "input": prepared},
                timeout=self.timeout,
            )
            if r.status_code == 404:
                self._use_legacy = True
            else:
                r.raise_for_status()
                self._use_legacy = False
                data = r.json()
                embs = data.get("embeddings")
                if not isinstance(embs, list) or len(embs) != len(prepared):
                    raise RuntimeError("Unexpected /api/embed response from Ollama")
                return embs

        out: List[List[float]] = []
        for item in prepared:
            r = self.session.post(
                f"{self.base_url}/api/embeddings",
                json={"model": self.model, "prompt": item},
                timeout=self.timeout,
            )
            r.raise_for_status()
            out.append(r.json()["embedding"])
        return out


class ChromaV2Client:
    """Minimal REST client for ChromaDB 1.x /api/v2 (no chromadb wheel needed)."""

    def __init__(
        self,
        base_url: str = CHROMA_URL,
        tenant: str = CHROMA_TENANT,
        database: str = CHROMA_DATABASE,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.collections_url = (
            f"{self.base_url}/api/v2/tenants/{tenant}/databases/{database}/collections"
        )
        self.timeout = timeout
        self.session = requests.Session()

    def heartbeat(self, timeout: float = 2.0) -> bool:
        try:
            r = self.session.get(f"{self.base_url}/api/v2/heartbeat", timeout=timeout)
            return r.status_code == 200
        except Exception:
            return False

    def get_or_create_collection(self, name: str = COLLECTION_NAME) -> str:
        payload = {
            "name": name,
            "get_or_create": True,
            "metadata": {"hnsw:space": "cosine"},
        }
        r = self.session.post(self.collections_url, json=payload, timeout=self.timeout)
        if r.status_code == 422:
            # Fallback for stricter schema variants
            r = self.session.post(
                self.collections_url,
                json={"name": name, "get_or_create": True},
                timeout=self.timeout,
            )
        r.raise_for_status()
        return str(r.json()["id"])

    def delete_collection(self, name: str = COLLECTION_NAME) -> None:
        r = self.session.delete(f"{self.collections_url}/{name}", timeout=self.timeout)
        if r.status_code not in (200, 204, 404):
            r.raise_for_status()

    def count(self, collection_id: str) -> int:
        r = self.session.get(
            f"{self.collections_url}/{collection_id}/count",
            timeout=self.timeout,
        )
        r.raise_for_status()
        return int(r.json())

    def upsert(
        self,
        collection_id: str,
        ids: List[str],
        embeddings: List[List[float]],
        documents: List[str],
        metadatas: List[Dict[str, Any]],
    ) -> None:
        if not ids:
            return
        r = self.session.post(
            f"{self.collections_url}/{collection_id}/upsert",
            json={
                "ids": ids,
                "embeddings": embeddings,
                "documents": documents,
                "metadatas": metadatas,
            },
            timeout=self.timeout,
        )
        r.raise_for_status()

    def delete_by_path(self, collection_id: str, rel_path: str) -> None:
        r = self.session.post(
            f"{self.collections_url}/{collection_id}/delete",
            json={"where": {"path": rel_path}},
            timeout=self.timeout,
        )
        if r.status_code not in (200, 204, 404):
            r.raise_for_status()

    def query(
        self,
        collection_id: str,
        embedding: List[float],
        n_results: int = 12,
        where: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        total = self.count(collection_id)
        if total <= 0:
            return []
        payload: Dict[str, Any] = {
            "query_embeddings": [embedding],
            "n_results": max(1, min(n_results, total)),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            payload["where"] = where
        r = self.session.post(
            f"{self.collections_url}/{collection_id}/query",
            json=payload,
            timeout=self.timeout,
        )
        r.raise_for_status()
        data = r.json()
        ids = (data.get("ids") or [[]])[0]
        docs = (data.get("documents") or [[]])[0]
        metas = (data.get("metadatas") or [[]])[0]
        dists = (data.get("distances") or [[]])[0]
        results: List[Dict[str, Any]] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, dists):
            results.append(
                {
                    "id": cid,
                    "text": doc or "",
                    "meta": meta or {},
                    "distance": float(dist) if dist is not None else 1.0,
                }
            )
        return results
