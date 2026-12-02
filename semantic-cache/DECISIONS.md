# Design decisions

One entry per non-obvious choice: what was decided, why, and what was rejected.
`README.md` says what exists; this file says why it exists this way.

## 1. A hit is scoped to a partition, never global

- **Decided by:** Human.
- **Choice:** the lookup key includes `partition_key(model, system_prompt, params)`.
- **Why:** embedding similarity compares prompts, not questions. Two prompts can be
  near-identical and expect different answers because the model or the system prompt
  differs. A cross-partition hit is a silently wrong answer.
- **Rejected:** one global store keyed on the prompt embedding alone.

## 2. Stdlib sqlite, not a vector database

- **Decided by:** Joint.
- **Choice:** rows live in sqlite and are scanned by cosine similarity; the cache is
  itself the metrics store.
- **Why:** the block exists to be read and to run offline in CI. A vector store is a
  deployment, not a building block. The ceiling is documented and the upgrade path is
  an ANN index, not a rewrite.
- **Rejected:** pulling `faiss`/`chromadb`/`qdrant` into a dependency-free block.

## 3. The threshold is measured, not guessed

- **Decided by:** Human.
- **Choice:** the README states the only defensible way to set the threshold: sweep it
  against labelled paraphrases and near-misses and pick by false-hit rate.
- **Why:** a threshold copied from a blog post turns the cache into a wrong-answer
  generator with a nice hit-rate graph. Hit rate alone cannot see a false hit.
- **Rejected:** a hard-coded `0.9` presented as a recommendation.

## 4. Costs are computed from the operator's price

- **Decided by:** Human.
- **Choice:** `cost_saved = tokens_saved * price_per_token`, with the price supplied at
  construction.
- **Why:** the repository must not embed a vendor's current price, which changes and
  which differs per contract. The formula is the point; the number is the operator's.
- **Rejected:** committing a price table.
