#!/usr/bin/env python3
"""AIM-65 NEO Hybrid RAG & Symbol MCP Server (MCP Python SDK v2)."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mcp.server import MCPServer
from rank_bm25 import BM25Okapi

from common import (
    BM25_CORPUS_PATH,
    COLLECTION_NAME,
    MANIFEST_PATH,
    SYMBOLS_PATH,
    ChromaV2Client,
    OllamaEmbedder,
    ensure_rag_running,
    log,
    tokenize_code,
)
from indexer import run_index

mcp = MCPServer("aim65-rag")


class LocalIndexCache:
    """Auto-reloading in-memory cache for BM25 corpus and Ctags/65816 symbols."""

    def __init__(self) -> None:
        self._corpus_mtime: float = -1.0
        self._corpus: List[Dict[str, Any]] = []
        self._bm25: Optional[BM25Okapi] = None
        self._symbols_mtime: float = -1.0
        self._symbols: List[Dict[str, Any]] = []

    def get_bm25(self) -> Tuple[List[Dict[str, Any]], Optional[BM25Okapi]]:
        if not BM25_CORPUS_PATH.is_file():
            return [], None
        mtime = BM25_CORPUS_PATH.stat().st_mtime
        if mtime != self._corpus_mtime:
            self._corpus = json.loads(BM25_CORPUS_PATH.read_text(encoding="utf-8"))
            tokenized = [tokenize_code(c.get("text", "")) for c in self._corpus]
            self._bm25 = BM25Okapi(tokenized) if tokenized else None
            self._corpus_mtime = mtime
        return self._corpus, self._bm25

    def get_symbols(self) -> List[Dict[str, Any]]:
        if not SYMBOLS_PATH.is_file():
            return []
        mtime = SYMBOLS_PATH.stat().st_mtime
        if mtime != self._symbols_mtime:
            self._symbols = json.loads(SYMBOLS_PATH.read_text(encoding="utf-8"))
            self._symbols_mtime = mtime
        return self._symbols


_CACHE = LocalIndexCache()


def _bm25_search(query: str, area: str, limit: int) -> List[Dict[str, Any]]:
    corpus, bm25 = _CACHE.get_bm25()
    if not corpus or bm25 is None:
        return []
    q_tokens = tokenize_code(query)
    if not q_tokens:
        return []
    scores = bm25.get_scores(q_tokens)
    ranked: List[Tuple[float, int]] = []
    for idx, score in enumerate(scores):
        if score <= 0.0:
            continue
        if area and corpus[idx]["meta"].get("area") != area:
            continue
        ranked.append((float(score), idx))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    out: List[Dict[str, Any]] = []
    for score, idx in ranked[:limit]:
        item = corpus[idx]
        out.append({"id": item["id"], "text": item["text"], "meta": item["meta"], "bm25": score})
    return out


def _vector_search(query: str, area: str, limit: int) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    try:
        ensure_rag_running()
        embedder = OllamaEmbedder()
        if not embedder.is_available():
            return [], "Ollama / nomic-embed-text unavailable; using BM25 lexical search only."
        chroma = ChromaV2Client()
        cid = chroma.get_or_create_collection(COLLECTION_NAME)
        if chroma.count(cid) == 0:
            return [], "ChromaDB collection is empty (run 'make rag-index'); using BM25 only."
        q_emb = embedder.embed([query], prefix="search_query: ")[0]
        where = {"area": area} if area else None
        hits = chroma.query(cid, q_emb, n_results=limit, where=where)
        return hits, None
    except Exception as exc:
        log(f"[aim65-rag] Vector search fallback: {exc}")
        return [], f"Vector search unavailable ({exc}); using BM25 lexical search only."


def _fuse_rrf(
    vec_hits: List[Dict[str, Any]],
    lex_hits: List[Dict[str, Any]],
    top_k: int,
    rrf_k: int = 60,
) -> List[Dict[str, Any]]:
    fused: Dict[str, Dict[str, Any]] = {}
    for rank, item in enumerate(vec_hits, start=1):
        cid = item["id"]
        entry = fused.setdefault(
            cid,
            {"id": cid, "text": item["text"], "meta": item["meta"], "score": 0.0, "sources": []},
        )
        entry["score"] += 1.0 / (rrf_k + rank)
        entry["sources"].append(f"vec#{rank}")
    for rank, item in enumerate(lex_hits, start=1):
        cid = item["id"]
        entry = fused.setdefault(
            cid,
            {"id": cid, "text": item["text"], "meta": item["meta"], "score": 0.0, "sources": []},
        )
        entry["score"] += 1.0 / (rrf_k + rank)
        entry["sources"].append(f"bm25#{rank}")
    ordered = sorted(fused.values(), key=lambda x: x["score"], reverse=True)
    return ordered[:top_k]


@mcp.tool()
def rag_search(
    query: str,
    top_k: int = 8,
    area: str = "",
    mode: str = "hybrid",
) -> str:
    """Search the AIM-65 NEO codebase and docs using hybrid semantic (ChromaDB) + lexical (BM25) retrieval.

    Args:
        query: Natural-language question, error text, register/symbol name, or architecture topic.
        top_k: Number of top matching chunks to return (1-20, default 8).
        area: Optional top-level directory filter (e.g., src, fuzix, tests, calypsi, hdl, firmware, go_neo, Python, aim65_neo_sim, web).
        mode: Retrieval mode: 'hybrid' (default, vector + BM25 RRF), 'lexical' (BM25 only, no Docker), or 'vector' (ChromaDB only).
    """
    top_k = max(1, min(int(top_k), 20))
    mode = mode.strip().lower()
    area = area.strip()
    if mode not in {"hybrid", "lexical", "vector"}:
        raise ValueError("mode must be one of: hybrid, lexical, vector")

    fetch_k = max(top_k * 2, 16)
    notes: List[str] = []

    vec_hits: List[Dict[str, Any]] = []
    lex_hits: List[Dict[str, Any]] = []

    if mode in {"hybrid", "vector"}:
        vec_hits, note = _vector_search(query, area, fetch_k)
        if note:
            notes.append(note)
    if mode in {"hybrid", "lexical"} or (mode == "vector" and not vec_hits and notes):
        lex_hits = _bm25_search(query, area, fetch_k)

    results = _fuse_rrf(vec_hits, lex_hits, top_k=top_k)
    if not results:
        prefix = ("\n".join(notes) + "\n") if notes else ""
        return (
            f"{prefix}No matches found for {query!r}"
            + (f" in area={area!r}" if area else "")
            + ". Run 'make rag-index' if the index has not been built yet."
        )

    lines: List[str] = []
    if notes:
        lines.append("Notes: " + " | ".join(notes))
    for i, item in enumerate(results, start=1):
        meta = item["meta"]
        loc = f"{meta.get('path', '?')}:{meta.get('start_line', '?')}-{meta.get('end_line', '?')}"
        src_tag = "+".join(item["sources"])
        lines.append(
            f"### [{i}] {loc} ({meta.get('lang', '?')}, area={meta.get('area', '?')}, {src_tag}, rrf={item['score']:.4f})"
        )
        snippet = item["text"]
        if len(snippet) > 1400:
            snippet = snippet[:1400] + "\n... [truncated]"
        lines.append(snippet)
        lines.append("")
    return "\n".join(lines).strip()


@mcp.tool()
def rag_symbol(name: str, exact: bool = False, limit: int = 20) -> str:
    """Look up C, Python, Go, Verilog, Fortran, or 65816 assembly symbols locally without starting Docker.

    Args:
        name: Symbol name or substring (e.g., SD_CMD_BUF, fp_add, AIM65TestHarness).
        exact: If True, match exact symbol name (case-insensitive). Default False (substring match).
        limit: Maximum matches to return (1-50, default 20).
    """
    symbols = _CACHE.get_symbols()
    if not symbols:
        return "Symbol index is empty. Run 'make rag-index' (or './.venv-agent/bin/python3 tools/mcp_rag/indexer.py --no-vectors')."

    needle = name.strip().lower()
    if not needle:
        raise ValueError("name must be non-empty")
    limit = max(1, min(int(limit), 50))

    matches: List[Dict[str, Any]] = []
    for s in symbols:
        sname = s["name"].lower()
        if (sname == needle) if exact else (needle in sname):
            matches.append(s)

    # Prefer exact matches, then prefix matches, then shorter names
    matches.sort(
        key=lambda s: (
            0 if s["name"].lower() == needle else (1 if s["name"].lower().startswith(needle) else 2),
            len(s["name"]),
            s["path"],
            s["line"],
        )
    )
    if not matches:
        return f"No symbols matching {name!r} (exact={exact})."

    out = [f"Found {len(matches)} symbol(s) matching {name!r} (showing {min(len(matches), limit)}):"]
    for s in matches[:limit]:
        extra = f" [{s['scope']}]" if s.get("scope") else ""
        sig = f" :: {s['signature']}" if s.get("signature") else ""
        out.append(f"- {s['name']} ({s['kind']}, {s['lang']}){extra} -> {s['path']}:{s['line']}{sig}")
    return "\n".join(out)


@mcp.tool()
def rag_status() -> str:
    """Inspect local RAG index health (file/chunk/symbol counts, ChromaDB and Ollama status) without starting Docker."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.is_file() else {}
    symbols = _CACHE.get_symbols()
    chroma = ChromaV2Client()
    chroma_up = chroma.heartbeat(timeout=1.5)
    vec_count: Any = "stopped"
    if chroma_up:
        try:
            cid = chroma.get_or_create_collection(COLLECTION_NAME)
            vec_count = chroma.count(cid)
        except Exception as exc:
            vec_count = f"error ({exc})"
    ollama_up = OllamaEmbedder().is_available()

    return json.dumps(
        {
            "indexed_files": len(manifest.get("files", {})),
            "bm25_chunks": manifest.get("chunk_count", 0),
            "symbols": len(symbols),
            "updated_at": manifest.get("updated_at", "never"),
            "chromadb_running": chroma_up,
            "chromadb_vectors": vec_count,
            "ollama_nomic_embed_text": ollama_up,
        },
        indent=2,
    )


@mcp.tool()
def rag_reindex(rebuild: bool = False) -> str:
    """Incrementally re-index changed Git-tracked files into ChromaDB, BM25, and the symbol table.

    Args:
        rebuild: If True, drop and rebuild the entire vector and lexical index from scratch.
    """
    summary = run_index(rebuild=rebuild, no_vectors=False)
    return json.dumps(summary, indent=2)


if __name__ == "__main__":
    mcp.run()
