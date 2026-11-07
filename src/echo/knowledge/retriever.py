"""Hybrid retrieval: meaning (vectors) + exact words (BM25), fused with Reciprocal Rank Fusion.

A passage is only returned if it is actually relevant: its cosine similarity must
clear `min_score` (calibrated on 2026-11-06: relevant questions scored >= 0.656,
unrelated ones <= 0.567 with bge-small). Exact keyword matches - names, policy
numbers, dates - may get in slightly below the bar (`keyword_margin`).
"""

from __future__ import annotations

from dataclasses import dataclass

from echo.knowledge.embedder import Embedder
from echo.knowledge.store import Hit, KnowledgeStore

RRF_K = 60  # standard constant from the RRF paper


@dataclass
class Retriever:
    store: KnowledgeStore
    embedder: Embedder
    min_score: float = 0.62
    keyword_margin: float = 0.08
    candidates: int = 20

    def search(self, query: str, k: int = 4, min_score: float | None = None) -> list[Hit]:
        query = query.strip()
        if not query:
            return []
        bar = self.min_score if min_score is None else min_score
        vector_hits = self.store.vector_search(self.embedder.embed_query(query), self.candidates)
        keyword_hits = self.store.keyword_search(query, self.candidates // 2)
        similarity = {h.chunk_id: h.score for h in vector_hits}
        by_id = {h.chunk_id: h for h in vector_hits}

        fused: dict[int, float] = {}
        for rank, hit in enumerate(vector_hits):
            fused[hit.chunk_id] = fused.get(hit.chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)
        keyword_ids = set()
        for rank, hit in enumerate(keyword_hits):
            keyword_ids.add(hit.chunk_id)
            fused[hit.chunk_id] = fused.get(hit.chunk_id, 0.0) + 1.0 / (RRF_K + rank + 1)

        results = []
        for chunk_id in sorted(fused, key=fused.get, reverse=True):
            sim = similarity.get(chunk_id, 0.0)
            passes = sim >= bar or (chunk_id in keyword_ids and sim >= bar - self.keyword_margin)
            if passes and chunk_id in by_id:
                hit = by_id[chunk_id]
                results.append(Hit(hit.chunk_id, sim, hit.text, hit.location, hit.title,
                                   hit.uri, hit.kind))
            if len(results) == k:
                break
        return results


def source_label(hit: Hit) -> str:
    kind = {"fact": "something you told me", "episode": "a past conversation"}.get(hit.kind)
    if kind:
        return kind
    return f"{hit.title}, {hit.location}" if hit.location else hit.title
