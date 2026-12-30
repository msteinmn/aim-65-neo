#!/usr/bin/env python3
"""Diagnostic CLI to inspect Vector (ChromaDB), BM25, RRF fusion, and symbol rankings."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import tokenize_code
import server


def _fmt_loc(meta: Dict[str, Any]) -> str:
    return f"{meta.get('path', '?')}:{meta.get('start_line', '?')}-{meta.get('end_line', '?')}"


def inspect_query(
    query: str,
    top_k: int = 8,
    fetch_k: int = 0,
    area: str = "",
    mode: str = "hybrid",
    rrf_k: int = 60,
) -> Dict[str, Any]:
    fetch_n = fetch_k if fetch_k > 0 else max(top_k * 2, 16)
    tokens = tokenize_code(query)
    notes: List[str] = []
    vec_hits: List[Dict[str, Any]] = []
    lex_hits: List[Dict[str, Any]] = []

    if mode in ("hybrid", "vector"):
        vec_hits, note = server._vector_search(query, area, fetch_n)
        if note:
            notes.append(note)
    if mode in ("hybrid", "lexical") or (mode == "vector" and not vec_hits and notes):
        lex_hits = server._bm25_search(query, area, fetch_n)

    fused = server._fuse_rrf(vec_hits, lex_hits, top_k=top_k, rrf_k=rrf_k)

    vec_by_id = {item["id"]: (rank, item) for rank, item in enumerate(vec_hits, start=1)}
    lex_by_id = {item["id"]: (rank, item) for rank, item in enumerate(lex_hits, start=1)}

    enriched_fused: List[Dict[str, Any]] = []
    for final_rank, item in enumerate(fused, start=1):
        cid = item["id"]
        v_rank, v_item = vec_by_id.get(cid, (None, None))
        b_rank, b_item = lex_by_id.get(cid, (None, None))
        v_term = (1.0 / (rrf_k + v_rank)) if v_rank else 0.0
        b_term = (1.0 / (rrf_k + b_rank)) if b_rank else 0.0
        enriched_fused.append(
            {
                "rank": final_rank,
                "id": cid,
                "loc": _fmt_loc(item["meta"]),
                "lang": item["meta"].get("lang", "?"),
                "area": item["meta"].get("area", "?"),
                "vec_rank": v_rank,
                "vec_dist": v_item["distance"] if v_item else None,
                "bm25_rank": b_rank,
                "bm25_score": b_item["bm25"] if b_item else None,
                "vec_rrf": v_term,
                "bm25_rrf": b_term,
                "rrf_score": item["score"],
                "sources": item["sources"],
                "text": item["text"],
            }
        )

    return {
        "query": query,
        "tokens": tokens,
        "mode": mode,
        "area": area or "(all)",
        "fetch_k": fetch_n,
        "rrf_k": rrf_k,
        "notes": notes,
        "vector_hits": [
            {
                "rank": r,
                "loc": _fmt_loc(h["meta"]),
                "distance": h["distance"],
                "cosine_sim": 1.0 - h["distance"],
            }
            for r, h in enumerate(vec_hits[:top_k], start=1)
        ],
        "bm25_hits": [
            {
                "rank": r,
                "loc": _fmt_loc(h["meta"]),
                "bm25": h["bm25"],
            }
            for r, h in enumerate(lex_hits[:top_k], start=1)
        ],
        "fused_hits": enriched_fused,
    }


def print_report(report: Dict[str, Any], show_snippets: bool = False) -> None:
    print(f"Query   : {report['query']!r}")
    print(f"Tokens  : {report['tokens']}")
    print(
        f"Settings: mode={report['mode']}  area={report['area']}  "
        f"fetch_k={report['fetch_k']}  rrf_k={report['rrf_k']}"
    )
    if report["notes"]:
        for n in report["notes"]:
            print(f"Note    : {n}")

    print("\n=== 1. ChromaDB Vector Ranking (Cosine Distance: lower is closer) ===")
    if not report["vector_hits"]:
        print("  (no vector hits)")
    else:
        print(f"  {'Rank':<5} {'CosDist':>8} {'CosSim':>8}  Location")
        for h in report["vector_hits"]:
            print(f"  #{h['rank']:<4} {h['distance']:8.4f} {h['cosine_sim']:8.4f}  {h['loc']}")

    print("\n=== 2. BM25 Lexical Ranking (Term Score: higher is stronger) ===")
    if not report["bm25_hits"]:
        print("  (no BM25 hits)")
    else:
        print(f"  {'Rank':<5} {'BM25':>8}  Location")
        for h in report["bm25_hits"]:
            print(f"  #{h['rank']:<4} {h['bm25']:8.2f}  {h['loc']}")

    print(f"\n=== 3. Final Hybrid RRF Ranking (score = sum 1/({report['rrf_k']} + rank)) ===")
    if not report["fused_hits"]:
        print("  (no fused hits)")
    else:
        print(f"  {'Rank':<5} {'RRF':>8}  {'Vec#':>5} {'CosDist':>8}  {'BM25#':>5} {'BM25':>7}  Location")
        for h in report["fused_hits"]:
            vr = f"#{h['vec_rank']}" if h["vec_rank"] else "-"
            vd = f"{h['vec_dist']:.4f}" if h["vec_dist"] is not None else "-"
            br = f"#{h['bm25_rank']}" if h["bm25_rank"] else "-"
            bs = f"{h['bm25_score']:.2f}" if h["bm25_score"] is not None else "-"
            print(f"  #{h['rank']:<4} {h['rrf_score']:8.5f}  {vr:>5} {vd:>8}  {br:>5} {bs:>7}  {h['loc']}")
            if show_snippets:
                preview = "\n".join(h["text"].splitlines()[:4])
                for line in preview.splitlines():
                    print(f"        | {line[:110]}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect ChromaDB vector, BM25 lexical, RRF fusion, and symbol rankings."
    )
    parser.add_argument("query", nargs="?", default="", help="Search query text")
    parser.add_argument("--top-k", type=int, default=8, help="Number of results to display (default: 8)")
    parser.add_argument("--fetch-k", type=int, default=0, help="Candidate depth per retriever (default: max(2*top_k, 16))")
    parser.add_argument("--area", default="", help="Optional top-level directory filter (e.g., web, src, fuzix)")
    parser.add_argument("--mode", choices=("hybrid", "lexical", "vector"), default="hybrid")
    parser.add_argument("--rrf-k", type=int, default=60, help="RRF smoothing constant k (default: 60)")
    parser.add_argument("--symbol", default="", help="Also run exact/substring Ctags+65816 symbol lookup")
    parser.add_argument("--exact", action="store_true", help="Use exact case-insensitive match with --symbol")
    parser.add_argument("--snippets", action="store_true", help="Show top 4 lines of each fused chunk")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of formatted tables")
    args = parser.parse_args()

    if not args.query and not args.symbol:
        parser.error("Provide a search query, --symbol, or both.")

    out: Dict[str, Any] = {}
    if args.query:
        out["search"] = inspect_query(
            query=args.query,
            top_k=args.top_k,
            fetch_k=args.fetch_k,
            area=args.area,
            mode=args.mode,
            rrf_k=args.rrf_k,
        )
    if args.symbol:
        out["symbol"] = server.rag_symbol(args.symbol, exact=args.exact)

    if args.json:
        print(json.dumps(out, indent=2))
        return

    if "search" in out:
        print_report(out["search"], show_snippets=args.snippets)
    if "symbol" in out:
        if "search" in out:
            print()
        print("=== Symbol Lookup (Universal Ctags + 65816 Labels, no Docker) ===")
        print(out["symbol"])


if __name__ == "__main__":
    main()
