"""Live retrieval check. Skipped unless RAG_EMBED_URL is set, so CI stays offline.

Run:  RAG_EMBED_URL=http://127.0.0.1:11434 RAG_EMBED_MODEL=bge-m3 \
      RAG_RERANK_URL=http://127.0.0.1:8012 python3 -m unittest tests.test_live -v

This measures rather than asserts a preference: hit@5 on a ten-case set is a smoke
signal, not a benchmark, and a reranker earns its keep in rank (MRR), not in a hit
that vector retrieval already found.
"""
import json
import os
import unittest
from pathlib import Path

from adapters import http_embedder, http_reranker
from rag_core import (chunk_text, embed_chunks, hybrid_retrieve, lexical_retrieve, rerank,
                      vector_retrieve)

EMBED_URL = os.environ.get("RAG_EMBED_URL", "")
RERANK_URL = os.environ.get("RAG_RERANK_URL", "")
GOLDEN = json.loads((Path(__file__).parent / "golden.json").read_text(encoding="utf-8"))

def hit_rate(retrieve, k: int = 5) -> float:
    # ponytail: hit@k is duplicated from evaluation-suite on purpose; the projects stay unwired.
    hits = 0
    for case in GOLDEN["cases"]:
        found = {f"{chunk.source}#{chunk.index}" for chunk in retrieve(case["query"])[:k]}
        hits += bool(found & set(case["relevant"]))
    return hits / len(GOLDEN["cases"])

@unittest.skipUnless(EMBED_URL, "set RAG_EMBED_URL to check against a live embedder")
class LiveRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chunks = [chunk for source, text in GOLDEN["docs"].items()
                      for chunk in chunk_text(source, text, 200, 20)]
        # staticmethod: a plain function stored on the class would bind as a method.
        cls.embed = staticmethod(http_embedder(EMBED_URL, os.environ.get("RAG_EMBED_MODEL", "bge-m3")))
        cls.vectors = embed_chunks(cls.chunks, cls.embed)

    def test_vector_hit_at_5_beats_or_matches_lexical(self):
        lexical = hit_rate(lambda query: lexical_retrieve(query, self.chunks, 5))
        vector = hit_rate(lambda query: vector_retrieve(query, self.chunks, self.vectors, self.embed, 5))
        print(f"\nhit@5 lexical={lexical:.2f} vector={vector:.2f}")
        self.assertGreaterEqual(vector, max(lexical, 0.8))

    @unittest.skipUnless(RERANK_URL, "set RAG_RERANK_URL to include the reranker")
    def test_rerank_keeps_hit_at_5(self):
        score = http_reranker(RERANK_URL, os.environ.get("RAG_RERANK_MODEL", "bge-reranker-v2-m3"))
        wide = lambda query: vector_retrieve(query, self.chunks, self.vectors, self.embed, 20)
        vector = hit_rate(lambda query: wide(query)[:5])
        reranked = hit_rate(lambda query: rerank(query, wide(query), score, 5))
        print(f"\nhit@5 vector={vector:.2f} vector+rerank={reranked:.2f}")
        self.assertGreaterEqual(reranked, vector)

    def test_hybrid_reports_against_both_single_retrievers(self):
        """Printed, not asserted: on this corpus hybrid may or may not beat vector. Measure, then say."""
        lexical = hit_rate(lambda query: lexical_retrieve(query, self.chunks, 5))
        vector = hit_rate(lambda query: vector_retrieve(query, self.chunks, self.vectors, self.embed, 5))
        hybrid = hit_rate(lambda query: hybrid_retrieve(query, self.chunks, self.vectors, self.embed, 5))
        print(f"\nhit@5 lexical={lexical:.2f} vector={vector:.2f} hybrid={hybrid:.2f}")
        self.assertGreaterEqual(hybrid, max(lexical, vector) - 0.15)  # a sanity floor, not a claim

if __name__ == "__main__": unittest.main()
