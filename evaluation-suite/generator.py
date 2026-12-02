"""Turn production logs into a reviewed eval set, and diff two model versions.

Pipeline: load redacted logs -> cluster by meaning -> draft expected outputs with an
LLM -> a human reviews -> score a new version and diff it against the last.

Nothing here trusts a draft. A generated case is written `reviewed: false` and
`load_cases()` refuses it until a person has confirmed it, because an eval set scored
against unreviewed LLM output measures the draft model, not the system under test.
"""
from __future__ import annotations
import json
import math
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen


def load_logs(path: str | Path, redact) -> list[dict]:
    """Read a JSONL of `{prompt, response, model?, feedback?}` and redact it.

    `redact` is required and must be callable: production prompts carry personal data,
    and turning logs into training or eval data is exactly where it leaks. Pass the
    redaction from your input filter (e.g. `security-governance`), or any `str -> str`.
    """
    if not callable(redact):
        raise TypeError("redact must be a callable; logs carry personal data")
    items = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        items.append({"prompt": redact(row["prompt"]), "response": redact(row["response"]),
                      "model": row.get("model", ""), "feedback": row.get("feedback")})
    return items


def _cosine(left: list[float], right: list[float]) -> float:
    norm = math.hypot(*left) * math.hypot(*right)
    return sum(x * y for x, y in zip(left, right)) / norm if norm else 0.0


def cluster(items: list[dict], embed, threshold: float = 0.85) -> list[list[dict]]:
    """Greedy leader clustering over prompt embeddings, in input order.

    Deterministic: the same logs and the same embedder give the same clusters. O(N * C).
    ponytail: leader clustering; swap for mini-batch k-means past ~10k items.
    """
    if not 0.0 < threshold <= 1.0:
        raise ValueError("threshold must be in (0, 1]")
    vectors = embed([item["prompt"] for item in items])
    if len(vectors) != len(items):
        raise ValueError("embedder returned a different number of vectors than items")
    groups: list[dict] = []
    for item, vector in zip(items, vectors):
        leader = next((group for group in groups if _cosine(vector, group["leader"]) >= threshold), None)
        if leader is None:
            groups.append({"leader": vector, "items": [item]})
        else:
            leader["items"].append(item)
    return [group["items"] for group in groups]


def representatives(items: list[dict], embed, threshold: float = 0.85) -> list[dict]:
    """One case per cluster, biggest first, with how much negative feedback the cluster carries.

    'Cases that actually matter' is a volume question: a cluster of one rare prompt is a
    curiosity, a cluster of forty with thumbs-down is the product. Ranking by size first
    surfaces the second.
    """
    ranked = sorted(cluster(items, embed, threshold),
                    key=lambda group: (-len(group), group[0]["prompt"]))
    return [{"prompt": group[0]["prompt"], "size": len(group),
             "negatives": sum(1 for item in group if item.get("feedback") == "negative")}
            for group in ranked]


def draft_cases(items: list[dict], draft, embed=None, threshold: float = 0.85) -> list[dict]:
    """Draft an expected output per representative case. Every draft is `reviewed: false`.

    `draft(prompt) -> str` is the model; with `embed` the items are clustered first and one
    draft per cluster is produced, otherwise one per item.
    """
    reps = representatives(items, embed, threshold) if embed else [{"prompt": i["prompt"], "size": 1} for i in items]
    return [{"case_id": f"gen-{index:03d}", "prompt": rep["prompt"], "expected": draft(rep["prompt"]),
             "reviewed": False, "cluster_size": rep.get("size", 1)}
            for index, rep in enumerate(reps, 1)]


def write_cases(cases: list[dict], path: str | Path) -> None:
    Path(path).write_text("".join(json.dumps(case, sort_keys=True) + "\n" for case in cases), encoding="utf-8")


def load_cases(path: str | Path) -> list[dict]:
    """Read a reviewed eval set. Refuses any case a human has not confirmed."""
    cases = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    unreviewed = [case["case_id"] for case in cases if not case.get("reviewed")]
    if unreviewed:
        raise ValueError(f"unreviewed cases present: {unreviewed}")
    return cases


def compare(baseline: dict, candidate: dict, tolerance: float = 0.0) -> dict:
    """Per-case diff between two `evaluate_cases()` results; names what regressed.

    An aggregate can hide a swap (one case up, one down, same mean). The list of regressed
    case ids is the part a release gate acts on.
    """
    base_by_id = {case["case_id"]: case for case in baseline["cases"]}
    regressed, improved = [], []
    for case in candidate["cases"]:
        prior = base_by_id.get(case["case_id"])
        if prior is None:
            continue
        delta = round(case["token_f1"] - prior["token_f1"], 4)
        if delta < -tolerance:
            regressed.append({"case_id": case["case_id"], "delta": delta})
        elif delta > tolerance:
            improved.append({"case_id": case["case_id"], "delta": delta})
    return {"regressed": regressed, "improved": improved, "regressed_count": len(regressed),
            "mean_token_f1_delta": round(candidate["mean_token_f1"] - baseline["mean_token_f1"], 4),
            "passes": not regressed}


def http_drafter(base: str, model: str, timeout: float = 60.0):
    """Return draft(prompt) -> str via an OpenAI-compatible chat endpoint."""
    if urlparse(base).scheme not in ("http", "https"):
        raise ValueError("http(s) base URL required")

    def draft(prompt: str) -> str:
        payload = {"model": model, "temperature": 0,
                   "messages": [{"role": "system", "content": "Write the ideal answer. Reply with the answer only."},
                                {"role": "user", "content": prompt}]}
        request = Request(base.rstrip("/") + "/v1/chat/completions", data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read())["choices"][0]["message"]["content"].strip()

    return draft


if __name__ == "__main__":  # tiny self-check, no framework
    import re
    redact = lambda text: re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[EMAIL]", text)
    logs = [{"prompt": "restart nginx", "response": "ok", "feedback": "negative"},
            {"prompt": "reboot nginx", "response": "ok"},
            {"prompt": "reset password", "response": "ok"}]
    vocab = {"restart": [1.0, 0.0, 0.0], "reboot": [0.99, 0.01, 0.0], "nginx": [0.0, 1.0, 0.0],
             "reset": [0.0, 0.0, 1.0], "password": [0.0, 0.0, 1.0]}
    def embed(texts):
        out = []
        for text in texts:
            words = [vocab.get(w, [0.0, 0.0, 0.0]) for w in text.split()]
            out.append([sum(c) / len(words) for c in zip(*words)] if words else [0.0, 0.0, 0.0])
        return out
    groups = cluster(logs, embed, 0.9)
    assert len(groups) == 2 and len(groups[0]) == 2, groups
    reps = representatives(logs, embed, 0.9)
    assert reps[0]["size"] == 2 and reps[0]["negatives"] == 1, reps
    print("ok", reps)
