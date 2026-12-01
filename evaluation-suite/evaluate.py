from dataclasses import dataclass
import re

@dataclass(frozen=True)
class Case:
    case_id: str
    expected: str
    actual: str

def token_scores(expected: str, actual: str) -> dict:
    """Precision, recall and F1 over token sets.

    Recall alone gives a wrong but chatty answer full marks, because the expected
    word is usually somewhere in the text. Precision is the half that notices the
    noise, so both are reported and F1 is the headline number.
    """
    expected_tokens = set(re.findall(r"\w+", expected.lower()))
    actual_tokens = set(re.findall(r"\w+", actual.lower()))
    overlap = len(expected_tokens & actual_tokens)
    precision = overlap / len(actual_tokens) if actual_tokens else float(not expected_tokens)
    recall = overlap / len(expected_tokens) if expected_tokens else 1.0
    total = precision + recall
    return {"precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(2 * precision * recall / total, 4) if total else 0.0}

def score(case: Case) -> dict:
    scores = token_scores(case.expected, case.actual)
    return {"case_id": case.case_id, "exact_match": case.expected.strip() == case.actual.strip(),
            "token_precision": scores["precision"], "token_recall": scores["recall"],
            "token_f1": scores["f1"]}

def evaluate_cases(cases: list[Case]) -> dict:
    results = [score(case) for case in cases]
    count = len(results)
    if not count:
        raise ValueError("at least one case is required")
    return {
        "schema_version": 2,
        "case_count": count,
        "exact_match_rate": round(sum(r["exact_match"] for r in results) / count, 4),
        "mean_token_f1": round(sum(r["token_f1"] for r in results) / count, 4),
        "mean_token_precision": round(sum(r["token_precision"] for r in results) / count, 4),
        "mean_token_recall": round(sum(r["token_recall"] for r in results) / count, 4),
        "cases": results,
    }

def regression_passes(results: dict, min_exact_match_rate: float = 1.0,
                      min_token_f1: float = 1.0) -> bool:
    return (results["exact_match_rate"] >= min_exact_match_rate and
            results["mean_token_f1"] >= min_token_f1)

@dataclass(frozen=True)
class RetrievalCase:
    """Chunk ids are opaque strings, e.g. "guide.md#3", so any retriever can be scored."""
    case_id: str
    relevant: frozenset
    retrieved: list

def retrieval_scores(cases: list[RetrievalCase], k: int = 5) -> dict:
    """hit@k, recall@k and reciprocal rank: was the right chunk retrieved, and how high.

    Answer-text metrics cannot see this failure: a fluent answer built on the wrong
    chunk scores well on overlap while the retrieval itself was broken. Ranking is
    scored separately for that reason, and reciprocal rank is reported next to hit@k
    because a reranker's effect shows up in rank, not in a hit that was already there.
    """
    if k <= 0 or not cases:
        raise ValueError("k > 0 and at least one case required")
    results = []
    for case in cases:
        if not case.relevant:
            raise ValueError(f"{case.case_id}: relevant set is empty")
        top = case.retrieved[:k]
        rank = next((i for i, chunk_id in enumerate(top, 1) if chunk_id in case.relevant), 0)
        results.append({"case_id": case.case_id, "hit": rank > 0,
                        "recall": round(len(case.relevant & set(top)) / len(case.relevant), 4),
                        "reciprocal_rank": round(1 / rank, 4) if rank else 0.0})
    count = len(results)
    return {
        "schema_version": 1,
        "k": k,
        "case_count": count,
        "hit_rate": round(sum(r["hit"] for r in results) / count, 4),
        "mean_recall": round(sum(r["recall"] for r in results) / count, 4),
        "mrr": round(sum(r["reciprocal_rank"] for r in results) / count, 4),
        "cases": results,
    }

def retrieval_regression_passes(results: dict, min_hit_rate: float = 1.0,
                                min_mrr: float = 0.0) -> bool:
    return results["hit_rate"] >= min_hit_rate and results["mrr"] >= min_mrr
