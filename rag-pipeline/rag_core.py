"""Dependency-free RAG building blocks for an inspectable baseline."""
from dataclasses import dataclass
import math
from pathlib import Path
import re

@dataclass(frozen=True)
class Chunk:
    source: str
    index: int
    text: str

def ingest_file(root: Path, relative_path: str, max_bytes: int = 1_000_000) -> str:
    """Read one explicitly selected UTF-8 file below root, with safe bounds."""
    if max_bytes <= 0 or Path(relative_path).is_absolute():
        raise ValueError("relative path and positive max_bytes required")
    base = root.resolve()
    selected = root / relative_path
    if selected.is_symlink():
        raise ValueError("symlink input is not allowed")
    candidate = selected.resolve()
    if candidate != base and base not in candidate.parents:
        raise ValueError("path escapes root")
    if candidate.is_symlink() or not candidate.is_file():
        raise ValueError("regular file required")
    if candidate.stat().st_size > max_bytes:
        raise ValueError("input exceeds max_bytes")
    return candidate.read_text(encoding="utf-8")

def chunk_text(source: str, text: str, size: int = 500, overlap: int = 50) -> list[Chunk]:
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("require size > overlap >= 0")
    words = re.findall(r"\S+", text)
    step = size - overlap
    return [Chunk(source, i // step, " ".join(words[i:i + size]))
            for i in range(0, len(words), step) if words[i:i + size]]

def _tokens(text: str) -> list[str]:
    """One tokenizer for queries and chunks, so trailing punctuation cannot break a match."""
    return re.findall(r"\w+", text.lower())

def lexical_retrieve(query: str, chunks: list[Chunk], top_k: int = 3) -> list[Chunk]:
    """Rank chunks by inverse-document-frequency weighted term match.

    Weighting is the point: an unweighted count makes a word that appears in every
    chunk worth as much as the term the query is actually about.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    terms = set(_tokens(query))
    if not terms:
        return []
    document_terms = [set(_tokens(chunk.text)) for chunk in chunks]
    total = len(chunks)
    scored = []
    for chunk, words in zip(chunks, document_terms):
        matched = terms & words
        if not matched:
            continue
        score = sum(math.log(1 + total / sum(term in other for other in document_terms))
                    for term in matched)
        scored.append((-score, chunk.source, chunk.index, chunk))
    scored.sort(key=lambda row: row[:3])
    return [row[3] for row in scored[:top_k]]

def citations(chunks: list[Chunk]) -> list[dict]:
    """Stable source coordinates plus the exact text, for any retriever's output."""
    return [{"schema_version": 1, "source": c.source, "chunk_index": c.index, "text": c.text}
            for c in chunks]

def retrieve_with_citations(query: str, chunks: list[Chunk], top_k: int = 3) -> list[dict]:
    """Return retrieved text plus stable source coordinates for verification."""
    return citations(lexical_retrieve(query, chunks, top_k))

def _cosine(left: list[float], right: list[float]) -> float:
    norm = math.hypot(*left) * math.hypot(*right)
    return sum(x * y for x, y in zip(left, right)) / norm if norm else 0.0

def embed_chunks(chunks: list[Chunk], embed) -> list[list[float]]:
    """Embed the corpus once; the caller keeps the result next to the chunks."""
    vectors = embed([c.text for c in chunks])
    if len(vectors) != len(chunks):
        raise ValueError("embedder returned a different number of vectors than chunks")
    return vectors

def vector_retrieve(query: str, chunks: list[Chunk], vectors: list[list[float]],
                    embed, top_k: int = 3) -> list[Chunk]:
    """Rank chunks by cosine similarity to the query embedding.

    An embedding comparison matches meaning, not characters, so a query word that
    never appears in the text can still find its chunk. The embedder arrives as a
    callable to keep this module dependency-free and its tests offline.

    ponytail: brute-force O(N*d) scan; add an ANN index when N passes ~50k chunks.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    if len(vectors) != len(chunks):
        raise ValueError("one vector per chunk required")
    (query_vector,) = embed([query])
    if any(len(v) != len(query_vector) for v in vectors):
        raise ValueError("query and chunk vectors differ in dimension")
    scored = sorted(((-_cosine(query_vector, v), c.source, c.index, c) for c, v in zip(chunks, vectors)),
                    key=lambda row: row[:3])
    return [row[3] for row in scored[:top_k]]

def rerank(query: str, candidates: list[Chunk], score, top_k: int = 3) -> list[Chunk]:
    """Reorder first-stage candidates by a query-chunk relevance score.

    Retrieve wide, rerank narrow: a cross-encoder reads query and chunk together,
    which is information a pairwise embedding comparison does not have.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    if not candidates:
        return []
    scores = score(query, [c.text for c in candidates])
    if len(scores) != len(candidates):
        raise ValueError("scorer returned a different number of scores than candidates")
    ranked = sorted(zip(scores, candidates), key=lambda pair: (-pair[0], pair[1].source, pair[1].index))
    return [chunk for _, chunk in ranked[:top_k]]

def reciprocal_rank_fusion(rankings: list[list[Chunk]], k: int = 60, top_k: int = 3) -> list[Chunk]:
    """Fuse several rankings of the same chunks into one, by rank.

    Rank-based, not score-based: IDF weights and cosine similarities live on different
    scales, so blending the numbers compares a length to a temperature. Reciprocal rank
    fusion needs only each list's order, the one thing every retriever produces comparably,
    and it rewards a chunk that several retrievers agree on.
    """
    if top_k <= 0 or k <= 0:
        raise ValueError("top_k and k must be positive")
    scores: dict[tuple, float] = {}
    seen: dict[tuple, Chunk] = {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, 1):
            key = (chunk.source, chunk.index)
            seen.setdefault(key, chunk)
            scores[key] = scores.get(key, 0.0) + 1.0 / (k + rank)
    ordered = sorted(seen, key=lambda key: (-scores[key], key[0], key[1]))
    return [seen[key] for key in ordered[:top_k]]

def hybrid_retrieve(query: str, chunks: list[Chunk], vectors: list[list[float]], embed,
                    top_k: int = 3, k: int = 60) -> list[Chunk]:
    """Fuse lexical and embedding retrieval of the same query with reciprocal rank fusion.

    Lexical catches the rare exact token (an id, a hostname); embeddings catch the
    paraphrase. Neither wins everywhere, which is the reason to fuse rather than pick.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    if not chunks:
        return []
    width = min(len(chunks), max(top_k * 4, 10))
    return reciprocal_rank_fusion(
        [lexical_retrieve(query, chunks, width),
         vector_retrieve(query, chunks, vectors, embed, width)], k, top_k)

def multi_query_retrieve(query: str, chunks: list[Chunk], vectors: list[list[float]], embed,
                         rewrite, top_k: int = 3, k: int = 60) -> list[Chunk]:
    """Retrieve for the query and its rewrites, then fuse the rankings.

    The rewrite runs before the index is touched: a terse or ambiguous query embedded as
    written searches for the wrong thing. `rewrite(query) -> list[str]` is injected, so the
    module stays dependency-free and query rewriting stays the model's job, not this file's.
    """
    if top_k <= 0:
        raise ValueError("top_k must be positive")
    if not chunks:
        return []
    width = min(len(chunks), max(top_k * 4, 10))
    variants = [query, *rewrite(query)]
    return reciprocal_rank_fusion(
        [hybrid_retrieve(variant, chunks, vectors, embed, width, k) for variant in variants], k, top_k)

def rerank_with_scores(query: str, candidates: list[Chunk], score) -> list[tuple[Chunk, float]]:
    """Like rerank(), but keeps each candidate's score so a caller can threshold on it."""
    if not candidates:
        return []
    scores = score(query, [c.text for c in candidates])
    if len(scores) != len(candidates):
        raise ValueError("scorer returned a different number of scores than candidates")
    ranked = sorted(zip(candidates, scores), key=lambda pair: (-pair[1], pair[0].source, pair[0].index))
    return [(chunk, value) for chunk, value in ranked]

def answerable(scored: list[tuple[Chunk, float]], min_score: float):
    """Citations for the top chunk if it clears min_score, otherwise None.

    Abstaining is a feature: an answer built on a chunk the reranker scored low is a
    confident wrong answer. Callers should return "not enough evidence" on None instead of
    generating prose over a weak hit.
    """
    if scored and scored[0][1] >= min_score:
        return citations([scored[0][0]])
    return None
