"""Semantic cache: reuse a past answer when a new prompt means the same thing.

The store is sqlite (stdlib), the embedder and the model are injected callables, so
the tests run offline and no vendor is baked in.

A hit is only a hit inside the same partition. The same words sent to a different
model, system prompt or sampling settings are a different question with a different
answer; serving one for the other is a wrong answer, not a saving.
"""
from __future__ import annotations
import hashlib
import json
import math
import sqlite3
import time

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    partition TEXT NOT NULL,
    prompt_sha256 TEXT NOT NULL,
    vector TEXT NOT NULL,
    response TEXT NOT NULL,
    tokens INTEGER NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (partition, prompt_sha256)
);
"""

def partition_key(model: str, system_prompt: str = "", params: dict | None = None) -> str:
    """Stable key for 'the same question': model, system prompt and sampling parameters."""
    blob = json.dumps({"model": model, "system": system_prompt, "params": params or {}},
                      sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()

def _cosine(left: list[float], right: list[float]) -> float:
    norm = math.hypot(*left) * math.hypot(*right)
    return sum(x * y for x, y in zip(left, right)) / norm if norm else 0.0

class SemanticCache:
    """Cache-first wrapper around any prompt-to-text model.

    ponytail: brute-force O(N*d) scan over the partition; add an ANN index past ~50k rows.
    """

    def __init__(self, embed, threshold: float = 0.92, store: str = ":memory:",
                 ttl_s: float | None = None, price_per_token: float = 0.0, clock=time.time):
        if not 0.0 < threshold <= 1.0:
            raise ValueError("threshold must be in (0, 1]")
        if price_per_token < 0:
            raise ValueError("price_per_token cannot be negative")
        self.embed = embed
        self.threshold = threshold
        self.ttl_s = ttl_s
        self.price_per_token = price_per_token
        self._clock = clock
        self._db = sqlite3.connect(store)
        self._db.executescript(_SCHEMA)
        self.hits = 0
        self.misses = 0
        self.tokens_saved = 0

    def _embed_one(self, text: str) -> list[float]:
        (vector,) = self.embed([text])
        return [float(x) for x in vector]

    def lookup(self, prompt: str, partition: str = "default") -> str | None:
        """Return the cached response for a semantically equal prompt in this partition, or None."""
        query = self._embed_one(prompt)
        best, best_score = None, -1.0
        for _partition, vector, response, tokens, created_at in self._rows(partition):
            if self.ttl_s is not None and self._clock() - created_at > self.ttl_s:
                continue
            stored = json.loads(vector)
            if len(stored) != len(query):
                continue  # incomparable: a different embedder wrote this row into the partition
            score = _cosine(query, stored)
            if score > best_score:
                best, best_score = (response, tokens), score
        if best is not None and best_score >= self.threshold:
            self.hits += 1
            self.tokens_saved += best[1]
            return best[0]
        self.misses += 1
        return None

    def store(self, prompt: str, response: str, partition: str = "default", tokens: int = 0) -> None:
        if not response:
            raise ValueError("refusing to cache an empty response")
        if tokens < 0:
            raise ValueError("tokens cannot be negative")
        self._db.execute(
            "INSERT OR REPLACE INTO entries VALUES (?,?,?,?,?,?)",
            (partition, hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
             json.dumps(self._embed_one(prompt)), response, int(tokens), self._clock()))
        self._db.commit()

    def get_or_create(self, prompt: str, complete, partition: str = "default", tokens: int = 0) -> str:
        """Cache-first call: return a hit, otherwise call the model and remember the answer."""
        cached = self.lookup(prompt, partition)
        if cached is not None:
            return cached
        response = complete(prompt)
        self.store(prompt, response, partition, tokens)
        return response

    def _rows(self, partition: str):
        return self._db.execute(
            "SELECT partition, vector, response, tokens, created_at FROM entries WHERE partition=?",
            (partition,)).fetchall()

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0,
                "tokens_saved": self.tokens_saved,
                "cost_saved": round(self.tokens_saved * self.price_per_token, 6)}

    def metrics_text(self) -> str:
        """Prometheus text exposition; scrape it or write it to a collector's .prom file."""
        saved = self.stats()
        return "\n".join([
            "# TYPE semantic_cache_hits counter",
            f"semantic_cache_hits {saved['hits']}",
            "# TYPE semantic_cache_misses counter",
            f"semantic_cache_misses {saved['misses']}",
            "# TYPE semantic_cache_tokens_saved_total counter",
            f"semantic_cache_tokens_saved_total {saved['tokens_saved']}",
            "# TYPE semantic_cache_cost_saved_total counter",
            f"semantic_cache_cost_saved_total {saved['cost_saved']}",
        ]) + "\n"


if __name__ == "__main__":  # tiny self-check, no framework
    vocab = {"restart": [1.0, 0.0, 0.0], "reboot": [0.98, 0.02, 0.0],
             "service": [0.0, 1.0, 0.0], "nginx": [0.0, 0.0, 1.0]}
    def embed(texts):
        out = []
        for text in texts:
            words = [vocab.get(w, [0.0, 0.0, 0.0]) for w in text.lower().split()]
            out.append([sum(c) / len(words) for c in zip(*words)] if words else [0.0, 0.0, 0.0])
        return out
    cache = SemanticCache(embed, threshold=0.9, price_per_token=0.01)
    calls = []
    answer = cache.get_or_create("restart the service", lambda p: (calls.append(p), "run: systemctl restart")[1], tokens=100)
    hit = cache.get_or_create("reboot the service", lambda p: (calls.append(p), "run: systemctl restart")[1], tokens=100)
    miss = cache.lookup("restart nginx")
    assert answer == hit == "run: systemctl restart" and len(calls) == 1, "paraphrase must hit"
    assert miss is None, "different topic must miss"
    assert cache.stats()["cost_saved"] == 1.0, cache.stats()
    assert "semantic_cache_hits 1" in cache.metrics_text()
    print("ok", cache.stats())
