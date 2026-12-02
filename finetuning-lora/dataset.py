"""Instruction-dataset preparation: validate, dedup, measure, check contamination.

No model, no GPU. This is the part of a fine-tuning pipeline that is deterministic and
therefore testable in CI; the training loop lives in `train.py` and is GPU-only.
"""
from __future__ import annotations
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class InstructionRecord:
    instruction: str
    input: str
    output: str


def _normalise(text: str) -> str:
    return " ".join(text.lower().split())


def _fingerprint(record: InstructionRecord) -> str:
    payload = _normalise(record.instruction + "\n" + record.input + "\n" + record.output)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_records(path: str | Path) -> list[InstructionRecord]:
    """Read a JSONL of `{instruction, input?, output}`. Instruction and output are required."""
    rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    records = [InstructionRecord(row["instruction"], row.get("input", ""), row["output"]) for row in rows]
    for record in records:
        if not record.instruction.strip() or not record.output.strip():
            raise ValueError("instruction and output are required on every record")
    return records


def clean(records: list[InstructionRecord]) -> dict:
    """Drop exact-normalised duplicates and report output-length statistics.

    Case and whitespace are normalised before hashing, so "Restart  NGINX" and
    "restart nginx" collapse to one example instead of teaching the same thing twice.
    """
    seen: set[str] = set()
    kept: list[InstructionRecord] = []
    for record in records:
        fingerprint = _fingerprint(record)
        if fingerprint not in seen:
            seen.add(fingerprint)
            kept.append(record)
    lengths = [len(_normalise(record.output).split()) for record in kept]
    return {"records": kept, "kept": len(kept), "dropped": len(records) - len(kept),
            "min_output_words": min(lengths) if lengths else 0,
            "max_output_words": max(lengths) if lengths else 0,
            "mean_output_words": round(sum(lengths) / len(lengths), 2) if lengths else 0.0}


def contamination(records: list[InstructionRecord], heldout: list[InstructionRecord]) -> list[str]:
    """Instructions that appear in both the training set and the held-out eval set.

    A training example that is also an eval example inflates the score. Comparison is on the
    same normalised fingerprint, otherwise a near-duplicate slips through and the benchmark lies.
    """
    held = {_fingerprint(record) for record in heldout}
    return sorted({record.instruction for record in records if _fingerprint(record) in held})
