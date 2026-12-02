# LLMOps Evaluation Suite

A lightweight starting point for repeatable evaluation of prompts, models, and retrieval systems. It defines a provider-neutral case format and produces machine-readable results suitable for CI.

## Run

```bash
python3 -m unittest discover -s tests -v
```

The baseline scorer is deliberately simple and deterministic. Model-graded metrics, lm-evaluation-harness, Promptfoo, and experiment tracking are planned adapters, not hidden requirements.

## Roadmap

- [x] evaluation case schema
- [x] deterministic exact-match and token precision/recall/F1 scores
- [ ] provider adapters
- [ ] cached responses
- [x] regression thresholds
- [x] retrieval hit@k, recall@k and MRR scoring
- [x] eval-set generator: redacted log ingest, clustering, LLM-drafted cases, human review gate
- [x] per-case model-version regression diff (`compare()`)
- [ ] CI artifact
- [ ] RAG faithfulness/context metrics

`evaluate_cases()` produces deterministic per-case and aggregate metrics. `regression_passes()` evaluates explicit minimum thresholds. No model, provider, or network call is required.

`retrieval_scores()` scores retrieval itself: hit@k, recall@k and reciprocal rank
over chunk ids. Answer-text metrics cannot see a fluent answer built on the wrong
chunk, which is why ranking is measured separately. `retrieval_regression_passes()`
turns it into a gate.

## Building an eval set from logs

`generator.py` turns a JSONL of `{prompt, response}` into scored cases:

```python
from generator import load_logs, representatives, draft_cases, write_cases
items = load_logs("logs.jsonl", redact=my_redactor)   # redact is required
reps = representatives(items, embed)                  # biggest clusters first
write_cases(draft_cases(reps, draft=my_model), "cases.jsonl")
```

Every drafted case is written `reviewed: false`, and `load_cases()` refuses an
unreviewed file — an eval scored against unreviewed model output measures the draft
model, not the system under test. `compare(baseline, candidate)` returns the per-case
diffs and names what regressed, so a swap that hides inside a stable mean is still seen.
The log source and the draft model are injected: this file stays offline.

## Limits

The metrics compare sets of tokens. Word order, repetition and meaning are not
measured: "the backup is not encrypted" against "the backup is encrypted" scores
F1 0.89. Use the numbers to catch drift between runs of the same prompt, and do not
read them as correctness. `tests/test_evaluate.py::test_negation_is_not_detected`
keeps that case on record.

## Authorship

Human thought, machine hand. The author set the direction, took the decisions and reviewed the result; an AI assistant produced the drafting, the code and the prose in this file. Mistakes are the author's.
