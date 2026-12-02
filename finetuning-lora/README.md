# LLMOps LoRA Fine-tuning

A provider-neutral scaffold for documenting and benchmarking parameter-efficient fine-tuning experiments. It starts with the contracts that make experiments reproducible before adding GPU-heavy training dependencies.

## Roadmap

- [x] dataset manifest and validation contract
- [x] experiment configuration example
- [x] LoRA parameter accounting (trainable parameters, scaling, adapter share). `quantize_4bit` is recorded in the plan and changes nothing computed here; no training or quantization code exists yet
- [x] dataset cleaning: normalised dedup, output-length stats, contamination check against the eval set
- [x] `LoraPlan` -> `peft.LoraConfig` / `BitsAndBytesConfig` keyword mapping (a dict, tested without the libraries)
- [~] Transformers + PEFT training script — `train.py` is present but **GPU-only and not run in CI** (needs torch/peft/bitsandbytes and a CUDA device)
- [ ] quantized inference benchmark
- [ ] loss and resource report

## Design

Training data is external to the repository by default. Commit manifests, checksums, licenses and synthetic fixtures, never private datasets or model weights.

## What is tested, and what is not

The deterministic halves run in CI with no GPU: `dataset.py` (validate, dedup,
contamination) and the config mapping in `experiment.py` (`peft_kwargs()`,
`bnb_kwargs()`). The training loop in `train.py` is deliberately outside the test
discovery pattern — CI must pass on a machine with no accelerator, so the loop is a
labelled contract, not a green check. Benchmarking base against adapted outputs reuses
`evaluation-suite.compare()`.

## Run

```bash
python3 -m unittest discover -s tests -v
```

## Authorship

Human thought, machine hand. The author set the direction, took the decisions and reviewed the result; an AI assistant produced the drafting, the code and the prose in this file. Mistakes are the author's.
