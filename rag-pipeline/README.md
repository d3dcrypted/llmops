# LLMOps RAG Pipeline

A small, transparent retrieval-augmented generation reference implementation. The first milestone covers deterministic ingestion, chunking, retrieval and citations behind testable interfaces; no framework abstraction yet.

## Roadmap

- [x] deterministic text chunking
- [x] source metadata and citation objects
- [x] dependency-free IDF-weighted baseline retriever
- [x] embedding-backed retrieval (injected embedder; OpenAI-compatible HTTP adapter)
- [x] second-stage reranking (injected scorer; `/v1/rerank` adapter)
- [ ] generation adapter
- [ ] faithfulness and context-precision evaluation (retrieval hit@k, recall@k and MRR now live in `evaluation-suite`)
- [ ] REST API and container deployment

## Security baseline

`ingest_file()` reads one explicitly selected UTF-8 file below an operator-provided root. Traversal, symlink targets, non-files, and oversized inputs are rejected. `retrieve_with_citations()` returns the source, chunk index, and exact retrieved text so citations can be verified without trusting generated prose.

## Run

```bash
python3 -m unittest discover -s tests -v
```

The examples are synthetic. Do not place confidential documents, credentials, or production data in this repository.

## Retrieve with embeddings and a reranker

`vector_retrieve()` ranks chunks by cosine similarity, and `rerank()` reorders the
result with a second-stage scorer. Both take the model as a callable, so the module
stays dependency-free and the test suite stays offline. `adapters.py` supplies HTTP
implementations for two endpoints that a local server already speaks:

- `http_embedder(base, model)`: OpenAI-compatible `POST {base}/v1/embeddings`.
- `http_reranker(base, model)`: `POST {base}/v1/rerank`, as served by `llama-server --reranking`.

Retrieve wide and rerank narrow: a cross-encoder reads query and chunk together,
which a pairwise embedding comparison cannot.

## Live check

Off by default, so CI needs no model. Set the environment variables to run the
retrieval stages against a real embedder and a real reranker:

```bash
RAG_EMBED_URL=http://127.0.0.1:11434 RAG_EMBED_MODEL=bge-m3 \
RAG_RERANK_URL=http://127.0.0.1:8012 RAG_RERANK_MODEL=bge-reranker-v2-m3 \
python3 -m unittest tests.test_live -v
```

The reranker above is the pinned `llama.cpp` image from `model-serving`, with a
reranker model loaded:

```bash
docker run --rm -p 127.0.0.1:8012:8012 -v /models:/models:ro \
  ghcr.io/ggml-org/llama.cpp:server-b12767@sha256:b24873ae66a4732e0b4b66dd7dc658066ccad6e8c63524278e92eebc767aacbe \
  -m /models/bge-reranker-v2-m3-Q8_0.gguf --reranking --host 0.0.0.0 --port 8012
```

`tests/golden.json` is a synthetic corpus with paraphrased queries, which gives
lexical retrieval a real handicap so the comparison is not a tie by construction.
On ten cases it measured hit@5 0.60 for lexical retrieval against 1.00 for
embeddings, with MRR 0.467 against 0.933. Reranking changed nothing on that set
(1.00, MRR 0.920); the corpus is smaller than the candidate pool, so there was
little for it to fix. Ten cases is a smoke signal, not a benchmark. See
`DECISIONS.md` for the raw numbers.

## Authorship

Human thought, machine hand. The author set the direction, took the decisions and reviewed the result; an AI assistant produced the drafting, the code and the prose in this file. Mistakes are the author's.

## License

MIT
