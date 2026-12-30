#!/usr/bin/env python3
"""Incremental hybrid RAG indexer (ChromaDB v2 + BM25 + Universal Ctags/65816 symbols)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import (
    BM25_CORPUS_PATH,
    CHROMA_DIR,
    COLLECTION_NAME,
    MANIFEST_PATH,
    REPO_ROOT,
    SYMBOLS_PATH,
    ChromaV2Client,
    OllamaEmbedder,
    ensure_rag_running,
    log,
)

TEXT_EXTENSIONS = {
    ".py", ".c", ".h", ".s", ".asm", ".inc", ".v", ".sv",
    ".for", ".f", ".f90", ".go", ".cpp", ".hpp", ".ino",
    ".md", ".txt", ".sh", ".scm", ".mk", ".yml", ".yaml",
    ".json", ".jsonc", ".ini", ".cfg", ".toml", ".patch",
    ".1", ".2", ".3", ".8",
}
SPECIAL_FILENAMES = {"Makefile", "makefile", "Dockerfile", "AGENTS.md", "README"}
MAX_TEXT_BYTES = 512 * 1024
MAX_PDF_BYTES = 10 * 1024 * 1024

CHUNK_MAX_LINES = 65
CHUNK_MAX_CHARS = 2200
CHUNK_OVERLAP_LINES = 12
EMBED_BATCH_SIZE = 16

ASM_LABEL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*):(?:\s*(?:\.(?:equlab|equ)\s+(.+?))?)(?:\s*;.*)?$")
ASM_EQU_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:=|\.(?:equlab|equ))\s+([^;\n]+)")


def detect_lang(rel_path: str) -> str:
    p = Path(rel_path)
    if p.name in ("Makefile", "makefile"):
        return "makefile"
    ext = p.suffix.lower()
    mapping = {
        ".py": "python",
        ".c": "c",
        ".h": "c-header",
        ".cpp": "cpp",
        ".hpp": "cpp-header",
        ".ino": "arduino",
        ".s": "asm65816",
        ".asm": "asm65816",
        ".inc": "asm65816",
        ".v": "verilog",
        ".sv": "verilog",
        ".for": "fortran",
        ".f": "fortran",
        ".f90": "fortran",
        ".go": "go",
        ".md": "markdown",
        ".sh": "shell",
        ".scm": "linker-scm",
        ".pdf": "pdf",
        ".patch": "patch",
        ".1": "manpage",
        ".2": "manpage",
        ".3": "manpage",
        ".8": "manpage",
    }
    return mapping.get(ext, ext.lstrip(".") or "text")


def detect_area(rel_path: str) -> str:
    return rel_path.split("/", 1)[0] if "/" in rel_path else "root"


def list_indexable_files() -> List[str]:
    raw = subprocess.check_output(
        ["git", "ls-files", "-z"],
        cwd=str(REPO_ROOT),
    )
    tracked = [p for p in raw.decode("utf-8", errors="replace").split("\0") if p]
    selected: List[str] = []
    for rel in tracked:
        p = REPO_ROOT / rel
        if not p.is_file() or p.is_symlink():
            continue
        ext = p.suffix.lower()
        size = p.stat().st_size
        if ext == ".pdf":
            if 0 < size <= MAX_PDF_BYTES:
                selected.append(rel)
        elif ext in TEXT_EXTENSIONS or p.name in SPECIAL_FILENAMES:
            if 0 < size <= MAX_TEXT_BYTES:
                selected.append(rel)
    return sorted(selected)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def extract_text_lines(rel_path: str) -> List[str]:
    full = REPO_ROOT / rel_path
    if full.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(full))
        lines: List[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = page.extract_text() or ""
            lines.append(f"--- Page {idx} ---")
            lines.extend(txt.splitlines())
        return lines
    raw = full.read_bytes()
    if b"\x00" in raw[:4096]:
        return []
    return raw.decode("utf-8", errors="replace").splitlines()


def chunk_file(rel_path: str, lines: List[str]) -> List[Dict[str, Any]]:
    if not lines:
        return []
    lang = detect_lang(rel_path)
    area = detect_area(rel_path)
    chunks: List[Dict[str, Any]] = []
    n = len(lines)
    start = 0
    idx = 0

    while start < n:
        end = start
        char_count = 0
        while end < n and (end - start) < CHUNK_MAX_LINES:
            line_len = len(lines[end]) + 1
            if end > start and char_count + line_len > CHUNK_MAX_CHARS:
                break
            char_count += line_len
            end += 1
        if end == start:
            end = min(n, start + 1)

        body = "\n".join(lines[start:end]).strip()
        if body:
            header = f"File: {rel_path} (lines {start + 1}-{end}, {lang})"
            chunks.append(
                {
                    "id": f"{rel_path}::c{idx}",
                    "text": f"{header}\n{body}",
                    "meta": {
                        "path": rel_path,
                        "area": area,
                        "lang": lang,
                        "start_line": start + 1,
                        "end_line": end,
                    },
                }
            )
            idx += 1

        if end >= n:
            break
        next_start = max(start + 1, end - CHUNK_OVERLAP_LINES)
        start = next_start
    return chunks


def find_universal_ctags() -> Optional[str]:
    candidates = [
        shutil.which("ctags"),
        "/usr/local/bin/ctags",
        "/opt/homebrew/bin/ctags",
    ]
    for cand in candidates:
        if not cand or not Path(cand).is_file():
            continue
        try:
            out = subprocess.check_output([cand, "--version"], text=True, stderr=subprocess.DEVNULL)
            if "Universal Ctags" in out:
                return cand
        except Exception:
            continue
    return None


def build_symbol_index(files: List[str]) -> List[Dict[str, Any]]:
    symbols: List[Dict[str, Any]] = []
    seen = set()

    ctags_bin = find_universal_ctags()
    code_files = [
        f for f in files
        if Path(f).suffix.lower() in {
            ".py", ".c", ".h", ".cpp", ".hpp", ".ino", ".v", ".sv",
            ".for", ".f", ".f90", ".go", ".sh", ".s", ".asm", ".inc",
        }
    ]
    if ctags_bin and code_files:
        proc = subprocess.run(
            [
                ctags_bin,
                "--output-format=json",
                "--fields=+nKS",
                "--extras=+q",
                "-L",
                "-",
            ],
            input="\n".join(code_files) + "\n",
            cwd=str(REPO_ROOT),
            text=True,
            capture_output=True,
            check=False,
        )
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            name = rec.get("name")
            path = rec.get("path")
            lineno = rec.get("line")
            if not name or not path or not lineno:
                continue
            key = (name, path, int(lineno))
            if key in seen:
                continue
            seen.add(key)
            symbols.append(
                {
                    "name": name,
                    "path": path,
                    "line": int(lineno),
                    "kind": rec.get("kind", "symbol"),
                    "lang": rec.get("language", detect_lang(path)),
                    "scope": rec.get("scope", ""),
                    "signature": rec.get("signature", ""),
                }
            )

    # Supplement with Calypsi 65816 assembly labels and .equlab/.equ symbols
    for rel in files:
        if Path(rel).suffix.lower() not in {".s", ".asm", ".inc"}:
            continue
        lines = extract_text_lines(rel)
        for lineno, line in enumerate(lines, start=1):
            m = ASM_LABEL_RE.match(line)
            if m:
                name = m.group(1)
                kind = "equate" if m.group(2) else "label"
            else:
                m2 = ASM_EQU_RE.match(line)
                if not m2:
                    continue
                name = m2.group(1)
                kind = "equate"
            if name.startswith(".") or len(name) < 2:
                continue
            key = (name, rel, lineno)
            if key in seen:
                continue
            seen.add(key)
            symbols.append(
                {
                    "name": name,
                    "path": rel,
                    "line": lineno,
                    "kind": kind,
                    "lang": "asm65816",
                    "scope": "",
                    "signature": line.strip()[:120],
                }
            )

    symbols.sort(key=lambda s: (s["name"].lower(), s["path"], s["line"]))
    return symbols


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    tmp.replace(path)


def run_index(rebuild: bool = False, no_vectors: bool = False) -> Dict[str, Any]:
    CHROMA_DIR.mkdir(parents=True, exist_ok=True)
    files = list_indexable_files()

    if rebuild or not MANIFEST_PATH.is_file():
        manifest: Dict[str, Any] = {"files": {}, "vectors_indexed": False}
    else:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        manifest.setdefault("files", {})

    if rebuild or not BM25_CORPUS_PATH.is_file():
        corpus_by_file: Dict[str, List[Dict[str, Any]]] = {}
    else:
        raw_corpus = json.loads(BM25_CORPUS_PATH.read_text(encoding="utf-8"))
        corpus_by_file = {}
        for item in raw_corpus:
            p = item["meta"]["path"]
            corpus_by_file.setdefault(p, []).append(item)

    chroma: Optional[ChromaV2Client] = None
    embedder: Optional[OllamaEmbedder] = None
    collection_id: Optional[str] = None

    if not no_vectors:
        ensure_rag_running()
        chroma = ChromaV2Client()
        embedder = OllamaEmbedder()
        if not embedder.is_available():
            raise RuntimeError(
                "Ollama is not running or 'nomic-embed-text' is not pulled. "
                "Start Ollama and run: ollama pull nomic-embed-text"
            )
        if rebuild:
            chroma.delete_collection(COLLECTION_NAME)
        collection_id = chroma.get_or_create_collection(COLLECTION_NAME)

    current_set = set(files)
    prev_files: Dict[str, Dict[str, Any]] = manifest["files"]

    # Remove deleted or no-longer-tracked files
    removed = [p for p in list(prev_files.keys()) if p not in current_set]
    for rel in removed:
        if chroma and collection_id:
            chroma.delete_by_path(collection_id, rel)
        prev_files.pop(rel, None)
        corpus_by_file.pop(rel, None)

    to_process: List[Tuple[str, str]] = []
    for rel in files:
        digest = sha256_file(REPO_ROOT / rel)
        entry = prev_files.get(rel)
        needs_vec = (not no_vectors) and (not entry or not entry.get("vectorized", False))
        if not entry or entry.get("sha256") != digest or rel not in corpus_by_file or needs_vec:
            to_process.append((rel, digest))

    log(
        f"[rag-index] Tracked: {len(files)} files | To index: {len(to_process)} | "
        f"Removed: {len(removed)} | Mode: {'lexical+symbols' if no_vectors else 'full hybrid'}"
    )

    def flush_state() -> None:
        flat = [c for p in sorted(corpus_by_file.keys()) for c in corpus_by_file[p]]
        manifest["updated_at"] = datetime.now(timezone.utc).isoformat()
        manifest["chunk_count"] = len(flat)
        _atomic_write_json(BM25_CORPUS_PATH, flat)
        _atomic_write_json(MANIFEST_PATH, manifest)

    indexed_chunks = 0
    for idx, (rel, digest) in enumerate(to_process, start=1):
        lines = extract_text_lines(rel)
        chunks = chunk_file(rel, lines)
        corpus_by_file[rel] = chunks

        if chroma and embedder and collection_id:
            chroma.delete_by_path(collection_id, rel)
            for off in range(0, len(chunks), EMBED_BATCH_SIZE):
                batch = chunks[off : off + EMBED_BATCH_SIZE]
                texts = [c["text"] for c in batch]
                embs = embedder.embed(texts, prefix="search_document: ")
                chroma.upsert(
                    collection_id=collection_id,
                    ids=[c["id"] for c in batch],
                    embeddings=embs,
                    documents=texts,
                    metadatas=[c["meta"] for c in batch],
                )

        prev_files[rel] = {
            "sha256": digest,
            "chunks": len(chunks),
            "vectorized": not no_vectors,
        }
        indexed_chunks += len(chunks)

        if idx % 50 == 0 or idx == len(to_process):
            flush_state()
            log(f"[rag-index] Progress: {idx}/{len(to_process)} files ({indexed_chunks} chunks updated)")

    if not to_process:
        flush_state()

    symbols = build_symbol_index(files)
    _atomic_write_json(SYMBOLS_PATH, symbols)

    total_chunks = sum(len(v) for v in corpus_by_file.values())
    vector_count = chroma.count(collection_id) if (chroma and collection_id) else 0
    summary = {
        "tracked_files": len(files),
        "updated_files": len(to_process),
        "removed_files": len(removed),
        "total_chunks": total_chunks,
        "vector_chunks": vector_count,
        "symbols": len(symbols),
    }
    log(
        f"[rag-index] Done: {summary['total_chunks']} chunks "
        f"(vectors={summary['vector_chunks']}), {summary['symbols']} symbols."
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="AIM-65 NEO incremental hybrid RAG indexer")
    parser.add_argument("--rebuild", action="store_true", help="Drop and rebuild the full index")
    parser.add_argument(
        "--no-vectors",
        action="store_true",
        help="Index BM25 lexical corpus and symbols only (skip Docker ChromaDB and Ollama)",
    )
    args = parser.parse_args()
    summary = run_index(rebuild=args.rebuild, no_vectors=args.no_vectors)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
