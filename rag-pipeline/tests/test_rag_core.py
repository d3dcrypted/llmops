import tempfile
import unittest
from pathlib import Path
from rag_core import (Chunk, answerable, chunk_text, embed_chunks, hybrid_retrieve, ingest_file,
                      lexical_retrieve, multi_query_retrieve, reciprocal_rank_fusion, rerank,
                      rerank_with_scores, retrieve_with_citations, vector_retrieve)

TOY = {"car": [1.0, 0.0, 0.0], "automobile": [0.9, 0.1, 0.0],
       "banana": [0.0, 1.0, 0.0], "fruit": [0.1, 0.9, 0.0]}

def toy_embed(texts):
    """Mean of word vectors; unknown words count as zero. Deterministic and offline."""
    vectors = []
    for text in texts:
        words = [TOY.get(word, [0.0, 0.0, 0.0]) for word in text.lower().split()]
        vectors.append([sum(column) / len(words) for column in zip(*words)] if words else [0.0, 0.0, 0.0])
    return vectors


class RagCoreTests(unittest.TestCase):
    def test_chunks_keep_source_and_overlap(self):
        chunks = chunk_text("guide.md", "alpha beta gamma delta", size=3, overlap=1)
        self.assertEqual(chunks[0].source, "guide.md")
        self.assertIn("gamma", chunks[1].text)

    def test_retrieval_is_deterministic(self):
        chunks = chunk_text("a.md", "python deployment metrics", 10, 0)
        self.assertEqual(lexical_retrieve("metrics", chunks)[0].source, "a.md")

    def test_retrieval_ignores_trailing_punctuation(self):
        chunks = chunk_text("guide.md", "python deployment metrics.", 10, 0)
        self.assertEqual([c.text for c in lexical_retrieve("metrics", chunks)],
                         ["python deployment metrics."])

    def test_common_terms_do_not_outrank_the_query_subject(self):
        chunks = (chunk_text("a.md", "the the the", 10, 0)
                  + chunk_text("b.md", "deployment guide", 10, 0)
                  + chunk_text("c.md", "the handbook", 10, 0))
        self.assertEqual(lexical_retrieve("the deployment", chunks)[0].source, "b.md")

    def test_ingestion_accepts_explicit_relative_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "guide.md").write_text("alpha beta", encoding="utf-8")
            self.assertEqual(ingest_file(root, "guide.md").strip(), "alpha beta")

    def test_ingestion_rejects_traversal_and_oversized_input(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "large.md").write_text("0123456789", encoding="utf-8")
            with self.assertRaises(ValueError): ingest_file(root, "../outside.md")
            with self.assertRaises(ValueError): ingest_file(root, "large.md", max_bytes=5)

    def test_ingestion_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "target.md").write_text("safe", encoding="utf-8")
            (root / "link.md").symlink_to(root / "target.md")
            with self.assertRaises(ValueError): ingest_file(root, "link.md")

    def test_citations_are_source_and_chunk_verifiable(self):
        chunks = chunk_text("guide.md", "python deployment metrics", 10, 0)
        citations = retrieve_with_citations("metrics", chunks)
        self.assertEqual(citations[0]["source"], "guide.md")
        self.assertEqual(citations[0]["chunk_index"], 0)
        self.assertEqual(citations[0]["text"], chunks[0].text)

    def test_vector_retrieval_finds_synonym_lexical_misses(self):
        """The point of the stage: "automobile" appears in no chunk, yet must reach the car chunk."""
        chunks = [Chunk("a.md", 0, "banana fruit"), Chunk("b.md", 0, "car")]
        vectors = embed_chunks(chunks, toy_embed)
        self.assertEqual(lexical_retrieve("automobile", chunks), [])
        self.assertEqual(vector_retrieve("automobile", chunks, vectors, toy_embed, 1)[0].source, "b.md")

    def test_vector_retrieval_rejects_mismatched_index(self):
        chunks = [Chunk("a.md", 0, "car")]
        with self.assertRaises(ValueError): vector_retrieve("car", chunks, [], toy_embed)
        with self.assertRaises(ValueError): vector_retrieve("car", chunks, [[1.0, 0.0]], toy_embed)
        with self.assertRaises(ValueError): vector_retrieve("car", chunks, [[1.0, 0.0, 0.0]], toy_embed, 0)

    def test_zero_vector_scores_zero_not_crash(self):
        chunks = [Chunk("a.md", 0, "unknown"), Chunk("b.md", 0, "car")]
        top = vector_retrieve("car", chunks, embed_chunks(chunks, toy_embed), toy_embed, 2)
        self.assertEqual([c.source for c in top], ["b.md", "a.md"])

    def test_rerank_promotes_best_scored_candidate(self):
        candidates = [Chunk("b.md", 0, "chunk B"), Chunk("c.md", 0, "chunk C"), Chunk("a.md", 0, "chunk A")]
        score = lambda query, texts: [0.1 if "B" in t else 0.2 if "C" in t else 0.9 for t in texts]
        self.assertEqual([c.source for c in rerank("q", candidates, score, 3)], ["a.md", "c.md", "b.md"])

    def test_rerank_truncates_and_validates(self):
        candidates = [Chunk("a.md", 0, "x"), Chunk("b.md", 0, "y")]
        self.assertEqual(len(rerank("q", candidates, lambda query, texts: [1.0, 0.5], 1)), 1)
        self.assertEqual(rerank("q", [], lambda query, texts: [], 3), [])
        with self.assertRaises(ValueError): rerank("q", candidates, lambda query, texts: [1.0], 2)
        with self.assertRaises(ValueError): rerank("q", candidates, lambda query, texts: [1.0, 0.5], 0)

class HybridAndAbstainTests(unittest.TestCase):
    def test_rrf_rewards_a_chunk_both_retrievers_rank(self):
        c1, c2, c3 = Chunk("a.md", 0, "x"), Chunk("b.md", 0, "y"), Chunk("c.md", 0, "z")
        fused = reciprocal_rank_fusion([[c1, c2], [c2, c3]], top_k=3)
        self.assertEqual(fused[0].source, "b.md")  # in both lists, so ahead of either singleton
        with self.assertRaises(ValueError): reciprocal_rank_fusion([[c1]], top_k=0)
        with self.assertRaises(ValueError): reciprocal_rank_fusion([[c1]], k=0)

    def test_hybrid_keeps_the_synonym_hit_lexical_misses(self):
        chunks = [Chunk("a.md", 0, "banana fruit"), Chunk("b.md", 0, "car")]
        vectors = embed_chunks(chunks, toy_embed)
        self.assertEqual(lexical_retrieve("automobile", chunks), [])
        self.assertEqual(hybrid_retrieve("automobile", chunks, vectors, toy_embed, 1)[0].source, "b.md")

    def test_multi_query_fuses_the_rewrite(self):
        chunks = [Chunk("a.md", 0, "banana"), Chunk("b.md", 0, "car")]
        vectors = embed_chunks(chunks, toy_embed)
        seen = []
        rewrite = lambda query: (seen.append(query), ["automobile"])[1]
        top = multi_query_retrieve("car", chunks, vectors, toy_embed, rewrite, top_k=2)
        self.assertEqual(seen, ["car"])
        self.assertEqual(top[0].source, "b.md")

    def test_rerank_with_scores_orders_and_validates(self):
        candidates = [Chunk("a.md", 0, "A"), Chunk("b.md", 0, "B")]
        scored = rerank_with_scores("q", candidates, lambda query, texts: [0.2, 0.9])
        self.assertEqual([(c.source, s) for c, s in scored], [("b.md", 0.9), ("a.md", 0.2)])
        self.assertEqual(rerank_with_scores("q", [], lambda query, texts: []), [])
        with self.assertRaises(ValueError):
            rerank_with_scores("q", candidates, lambda query, texts: [1.0])

    def test_answerable_abstains_below_threshold(self):
        chunk = Chunk("a.md", 0, "text")
        self.assertIsNone(answerable([(chunk, 0.3)], min_score=0.5))
        self.assertIsNone(answerable([], min_score=0.5))
        citations = answerable([(chunk, 0.8)], min_score=0.5)
        self.assertEqual(citations[0]["source"], "a.md")


if __name__ == "__main__": unittest.main()
