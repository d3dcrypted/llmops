# LLMOps Building Blocks

Seven small demos of LLMOps building blocks, in one tree. The first five were
published as separate repositories and are merged here, history included; the
last two were added in place. The pieces can be read together, tested by one
pipeline and versioned as a set.

Nothing in this repository needs a GPU, an API key or a network call to run its
default tests. Projects are deliberately dependency-light, deterministic and
provider-neutral: interfaces first, adapters later. One project
(`text-to-sql`) pins a single pure-Python dependency — a real SQL parser — and
one (`semantic-cache`) exports Prometheus text; both stay offline. The retrieval
stages additionally carry an opt-in live check that can be pointed at a local
model server; the default test run skips it.

## What this is not

These are small demos of the building blocks, not a production stack. No model
is trained or fine-tuned here. The projects are not wired to each
other: the flow described below is how they would fit, not something this
repository runs end to end. Only `model-serving` and the opt-in retrieval check
in `rag-pipeline` run a model: the serving stack was checked with a 1 MB test
model, and the retrieval comparison was measured on twenty synthetic cases, which
is a smoke signal rather than a benchmark. Each project's README lists its own
limits.

## Needs and gains

| Project | Need it addresses | What you get |
| --- | --- | --- |
| [`rag-pipeline/`](rag-pipeline) | Answers over your own documents with no way to check where they came from | Deterministic ingestion, chunking, IDF-weighted retrieval, embedding retrieval and second-stage reranking behind injected callables, all returning citations: source, chunk index and the exact retrieved text. Ingest rejects traversal, symlink targets, non-files and oversized input |
| [`evaluation-suite/`](evaluation-suite) | A prompt, model or retrieval change ships with no repeatable way to know whether quality moved | A provider-neutral case format, deterministic exact-match and token precision/recall/F1 scores, retrieval hit@k/recall@k/MRR scoring over chunk ids, explicit regression thresholds, a log-to-eval-set generator with a mandatory redaction step and a human-review gate, a per-case model-version diff, and machine-readable results suitable for CI |
| [`model-serving/`](model-serving) | A local model served behind an opaque endpoint, with no metrics | An OpenAI-compatible endpoint with Prometheus metrics and an empty Grafana next to it, bound to loopback by default, images pinned by tag and digest, plus an explicit list of what production would still require |
| [`finetuning-lora/`](finetuning-lora) | Fine-tuning experiments that cannot be reproduced or compared | A dataset manifest and validation contract, a LoRA plan that computes trainable parameters, deterministic dataset cleaning with a contamination check, a plan-to-`peft`/`bitsandbytes` config mapping, and example configuration files; the training loop is a labelled GPU-only script and training data stays external — only manifests, checksums and licences are committed |
| [`security-governance/`](security-governance) | LLM features that reach users with no input classification, policy, redaction or audit trail | Phrase-list injection heuristics in English and Italian with their known misses kept as a test, redaction for email, IBAN, Italian phone shapes and key-shaped strings, and an append-only decision log that stores a hash of the input instead of the input |
| [`semantic-cache/`](semantic-cache) | Every repeated or paraphrased prompt pays full price for a fresh answer | A cache-first wrapper: embed the prompt, return a past answer above a similarity threshold, otherwise call the model and remember the answer. Scoped to a model-and-prompt partition, with hit/miss counters, tokens-and-cost saved and Prometheus text; the threshold is set by measured false-hit rate, not a copied default |
| [`text-to-sql/`](text-to-sql) | Users ask for data in words and a model writes SQL you cannot trust | Generate SQL, then refuse to trust it: a `sqlglot` AST allow-list (one read-only SELECT; no DML/DDL/PRAGMA/ATTACH/Command; a function allow-list; an enforced LIMIT), execution on a read-only sqlite connection with a `set_authorizer` and a time budget, a deterministic confidence score, a confirm-before-run gate, and results returned with the SQL for audit |

## How the pieces fit

A document enters through `rag-pipeline`, which returns text with citations.
`finetuning-lora` holds the contracts for the data and the experiments behind
the model. `model-serving` exposes a model behind a compatible API and makes it
observable. `evaluation-suite` decides whether a change is an improvement or a
regression, for answer text and for retrieval ranking. `security-governance` sits
across all of them: classify the input, apply policy, redact, keep an auditable
record. `semantic-cache` sits in front of a model call to avoid paying for the
same question twice, and `text-to-sql` sits in front of a database, generating SQL
and then refusing to trust it. `evaluation-suite`'s `compare()` is a seam a LoRA
run could reuse to benchmark an adapter against its base; nothing imports across
directories — the wiring is a description, not a dependency.

Each directory stands alone. Use one project, or use the set.

## Run

```bash
# one project
cd rag-pipeline && python3 -m unittest discover -s tests -v

# everything
for d in */; do echo "== $d"; (cd "$d" && python3 -m unittest discover -s tests) || exit 1; done
```

To run the retrieval stages against a local model server — embeddings and the
reranker, both opt-in — see the live check in
[`rag-pipeline/README.md`](rag-pipeline/README.md).

## Layout

```text
.
├── evaluation-suite/
├── finetuning-lora/
├── model-serving/
├── rag-pipeline/
├── security-governance/
├── semantic-cache/
└── text-to-sql/
```

Each project directory carries its own `README.md`, `DECISIONS.md`, `VERSION`
and tests. Shared files live once at the root: `LICENSE`, `GOVERNANCE.md` and
the CI workflow.

## Design rules

- Synthetic examples only. No secrets, no private data, no credentials, no
  unlicensed datasets, no model weights.
- Tests pass without network access, credentials or a GPU.
- Interfaces stay provider-neutral. An adapter is optional and never required by
  the baseline.
- Trade-offs are documented next to the code that makes them, in `DECISIONS.md`.

## Continuous integration

One workflow, one job per project, each running from its own directory. No
project can break another one's build.

## Merged from

| Directory | Original repository |
| --- | --- |
| `evaluation-suite/` | `llmops-evaluation-suite` |
| `finetuning-lora/` | `llmops-finetuning-lora` |
| `model-serving/` | `llmops-model-serving` |
| `rag-pipeline/` | `llmops-rag-pipeline` |
| `security-governance/` | `llmops-security-governance` |

The original repositories are archived. They stay readable, and each README
points here. `semantic-cache/` and `text-to-sql/` were never separate
repositories; they were added in place.

## Authorship

Human thought, machine hand. The author set the direction, took the decisions
and reviewed the result; an AI assistant produced the drafting, the code and the
prose in these files. Mistakes are the author's.

## License

MIT. See [LICENSE](LICENSE).
