# LLMOps Semantic Cache

A cache-first wrapper around any prompt-to-text model: embed the incoming prompt,
look for a semantically similar past prompt in the same partition, and either return
the cached answer or call the model and remember the new answer. Stdlib only; the
embedder and the model arrive as callables, so the tests run offline.

## Roadmap

- [x] similarity lookup with a configurable threshold
- [x] hit / miss counters and tokens-and-cost saved
- [x] Prometheus text exposition
- [ ] response-quality guard (do not cache answers an input filter flagged)
- [ ] ANN index for large stores

## Why a partition, not just a threshold

The same words sent to a different model, system prompt or sampling setting are a
different question with a different answer. A hit is therefore scoped to
`partition_key(model, system_prompt, params)`. Serving a cached answer across models
is a wrong answer wearing a saving's clothes, and it is the first bug a naive cache
ships.

## Threshold

Similarity thresholds are per-corpus and per-model; the only honest way to set one is
to measure the false-hit rate on paraphrases versus near-misses and pick the threshold
where a wrong answer is rare. `pytest`-free live check:

```bash
SEMC_EMBED_URL=http://127.0.0.1:11434 SEMC_EMBED_MODEL=bge-m3 \
python3 -m unittest tests.test_live -v
```

## Cost saved

An answer served from the cache is one model call not made. `tokens_saved` counts the
completion tokens of every hit, and `cost_saved = tokens_saved * price_per_token`
using the operator's own price. The numbers are in the cache's own store and are
exported as Prometheus text so any dashboard or collector can read them.

## Run

```bash
python3 -m unittest discover -s tests -v
```

Examples are synthetic. Do not place confidential documents, credentials or production
prompts in this repository.

## Authorship

Human thought, machine hand. The author set the direction, took the decisions and
reviewed the result; an AI assistant produced the drafting, the code and the prose in
this file. Mistakes are the author's.

## License

MIT
