# Design decisions

One entry per non-obvious choice: what was decided, why, and what was rejected.
`README.md` says what exists; this file says why it exists this way. Nothing here
is a plan, only decisions already in force.

## 1. A reference implementation, not a product

- **Decided by:** Human.
- **Choice:** the repository is a small, transparent starting point that an
  operator reads, copies and adapts.
- **Why:** the value of a reference implementation is that its behaviour can be
  checked by reading it. A product would need support surface, versioning
  promises and configuration for cases that do not exist yet.
- **Rejected:** shipping a framework with plugin discovery, config files and
  abstractions for retrieval strategies nobody has asked for.

## 2. Standard library only, no framework, no vector database

- **Decided by:** Joint.
- **Choice:** ingestion, chunking and retrieval are plain Python.
- **Why:** the baseline stays deterministic and reviewable, and the test suite
  runs anywhere without a service, a model download or a network call.
- **Rejected:** LangChain or LlamaIndex as the substrate; an embedded vector
  store in the baseline. Embedding-backed retrieval is a roadmap adapter, not a
  hidden requirement.

## 3. Ingestion has an explicit trust boundary

- **Decided by:** Human.
- **Choice:** `ingest_file()` reads one explicitly selected UTF-8 file below an
  operator-provided root. Traversal, symlink targets, non-files and oversized
  inputs are rejected.
- **Why:** a document loader is the point where untrusted input enters the
  pipeline. Validating there is cheaper than validating every consumer
  downstream, and it keeps the failure mode loud.
- **Rejected:** accepting a glob or a directory tree and filtering later.

## 4. A citation carries the retrieved text, not just a pointer

- **Decided by:** Human.
- **Choice:** `retrieve_with_citations()` returns the source, the chunk index
  and the exact retrieved text.
- **Why:** a citation that only names a document cannot be checked without
  trusting the generated prose. Returning the text makes verification a
  comparison instead of an act of faith.
- **Rejected:** storing chunk ids only and re-reading the corpus at display time.

## 5. Tests are the contract, and CI runs them

- **Decided by:** Joint.
- **Choice:** `python3 -m unittest discover -s tests -v` is the entry point, and
  CI runs it on Python 3.12 with a read-only token.
- **Why:** the examples are synthetic, so the tests are the only executable
  description of intended behaviour. A green run is the release condition.
- **Rejected:** example notebooks as the primary demonstration.

## 6. Roadmap items stay unchecked until they exist

- **Decided by:** Human.
- **Choice:** unimplemented capabilities are listed as open boxes in the README
  and named as planned adapters.
- **Why:** an unchecked box is honest and cheap. Prose that implies a capability
  without shipping it is the failure mode this repository is meant to avoid.
- **Rejected:** describing the full target architecture as if it were present.

## 7. No named identity, no machine paths, no credentials in the public tree

- **Decided by:** Human.
- **Choice:** examples are synthetic, environment variables appear as names only,
  and the only identity in the tree is the copyright holder's public handle.
- **Why:** the repository is meant to be readable by a stranger, and a stranger
  should not be able to learn who runs it or where. The contribution boundary is
  stated in `GOVERNANCE.md` and enforced by review.
- **Rejected:** committing a sample corpus from a real environment.

## 8. Weighted retrieval, one tokenizer for both sides

- **Decided by:** Human, after an external review found both defects in the baseline.
- **Choice:** `lexical_retrieve()` tokenises query and chunk with the same `\w+`
  pattern and scores a matched term as `log(1 + N / df)`.
- **Why:** two silent failures. A chunk ending in "metrics." never matched the
  query "metrics", and an unweighted term count let a word present in every chunk
  outrank the term the query is about. Both return a plausible-looking wrong
  chunk, which is the one failure mode a reference implementation cannot carry.
- **Rejected:** keeping the count and documenting it as a known limitation. The
  limitation was invisible from the outside.

## 9. Embeddings and reranking arrive as injected callables

- **Decided by:** Human.
- **Choice:** `vector_retrieve(query, chunks, vectors, embed, top_k)` and
  `rerank(query, candidates, score, top_k)` take the model as an argument.
  `adapters.py` implements both against HTTP endpoints and is imported by nothing
  in the core.
- **Why:** decision 2 keeps the module framework-free and its tests offline. An
  injected callable satisfies both without a second retrieval code path, and the
  same functions work against a local server, a hosted API or a fake in a test.
- **Rejected:** an SDK dependency (adds a package, a version matrix and a network
  requirement to the baseline); `numpy` (a dependency for two arithmetic lines);
  a vector database (brute-force cosine is enough below ~50k chunks, and the
  `ponytail:` comment in `vector_retrieve` names the ceiling); storing vectors
  with the chunks (the caller owns that, the core stays stateless).

## 10. Reranking earns its place by measurement, and it did not here

- **Decided by:** Human, on the numbers below.
- **Choice:** both stages ship, tested offline, and the live check is opt-in via
  `RAG_EMBED_URL` / `RAG_RERANK_URL`. Roadmap boxes are ticked for the capability,
  not for a quality claim.
- **Measured** on `tests/golden.json` (10 synthetic cases, paraphrased queries,
  `bge-m3` embeddings, `bge-reranker-v2-m3` reranker, 2026-12-01):

  | configuration | hit@5 | MRR | mean recall |
  | --- | --- | --- | --- |
  | IDF lexical | 0.60 | 0.467 | 0.60 |
  | embeddings | 1.00 | 0.933 | 1.00 |
  | embeddings (top 20) + rerank | 1.00 | 0.920 | 1.00 |

- **Why the numbers say more than the ranking does:** lexical retrieval missed
  four of ten paraphrased queries entirely — the wrong-chunk failure this pipeline
  exists to avoid. Embeddings fixed all four. The reranker moved the correct chunk
  from rank 3 to rank 5 on one query and left the rest alone, so it is shipped as
  available, not as an improvement. The corpus has ten chunks and the candidate
  pool is twenty, so the reranker saw the whole corpus and had nothing to narrow;
  a fair test needs a corpus much larger than the candidate pool.
- **Rejected:** claiming a reranking win from a set this small, and adding a
  cross-encoder dependency to the baseline.
- **Still open:** faithfulness and context-precision scoring, which need a
  generation adapter (roadmap). Retrieval ranking is scored in `evaluation-suite`.

## 11. Hybrid retrieval is rank-fused; the rewrite runs before the index

- **Decided by:** Human.
- **Choice:** `hybrid_retrieve()` fuses the lexical and embedding rankings with
  reciprocal rank fusion (k=60); `multi_query_retrieve()` runs the query and its
  rewrites and fuses all of them; `answerable()` abstains below a rerank threshold.
- **Why rank fusion, not score blending:** IDF weights and cosine similarities are
  not on a common scale, so adding or averaging them compares a length to a
  temperature. RRF needs only each list's order and rewards a chunk both retrievers
  agree on. The rewrite is injected (`rewrite(query) -> list[str]`) because a terse
  or ambiguous query searches for the wrong thing if embedded as written, and
  rewriting is the model's job, not this file's.
- **Measured** on `tests/golden.json` (20 cases: 10 paraphrase + 10 identifier,
  `bge-m3`, 2026-12-02):

  | configuration | hit@5 |
  | --- | --- |
  | IDF lexical | 0.75 |
  | embeddings | 1.00 |
  | hybrid (RRF) | 0.90 |

- **Why the number is reported and not hidden:** hybrid did **not** beat pure
  embeddings, and that is the honest result. With ten documents the candidate pool
  is the whole corpus, so fusion has almost nothing to reorder and a single
  lexical-only hit is enough to demote a correct chunk. Fusion is supposed to earn
  its keep on identifier queries against a corpus much larger than the pool; this
  corpus cannot show it. The capability ships ticked; the quality claim does not.
- **Rejected:** blending the raw scores, and quietly dropping the measurement when it
  failed to flatter the feature.
- **Still open:** a corpus large enough (hundreds of chunks) to test the identifier
  case, and a rewrite adapter measured against no rewrite.

