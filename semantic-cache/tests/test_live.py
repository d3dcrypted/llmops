"""Opt-in live check: sweep the similarity threshold against a real embedder.

Off by default, so CI needs no model. Run with the environment set:

    SEMC_EMBED_URL=http://127.0.0.1:11434 SEMC_EMBED_MODEL=bge-m3 \
    python3 -m unittest tests.test_live -v

It prints, for a small labelled set of paraphrases and near-misses, the false-hit and
false-miss rate at each threshold, so a threshold is chosen from evidence.
"""
import os
import unittest

from cache import SemanticCache, _cosine

PARAPHRASES = [
    ("restart the nginx service", "reload nginx"),
    ("how do I rotate a database password", "change the db credential"),
    ("the backup job failed last night", "last night's backup did not run"),
]
NEAR_MISSES = [
    ("restart the nginx service", "stop the nginx service"),
    ("rotate a database password", "rotate an ssh key"),
    ("backup failed", "restore failed"),
]


def _embedder(base, model):
    """Minimal OpenAI-compatible embedder, inlined: this project imports nothing from its siblings."""
    import json
    from urllib.request import Request, urlopen

    def embed(texts):
        request = Request(base.rstrip("/") + "/v1/embeddings",
                          data=json.dumps({"model": model, "input": texts}).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=60.0) as response:
            rows = sorted(json.loads(response.read())["data"], key=lambda item: item["index"])
        return [row["embedding"] for row in rows]

    return embed


@unittest.skipUnless(os.environ.get("SEMC_EMBED_URL"), "set SEMC_EMBED_URL to run")
class LiveThresholdSweep(unittest.TestCase):
    def test_sweep_thresholds(self):
        base = os.environ["SEMC_EMBED_URL"]
        model = os.environ.get("SEMC_EMBED_MODEL", "bge-m3")
        embed = _embedder(base, model)
        pairs = ([_cosine(*embed([a, b])) for a, b in PARAPHRASES],
                 [_cosine(*embed([a, b])) for a, b in NEAR_MISSES])
        print("\n threshold | false-hit | false-miss")
        for threshold in (0.80, 0.85, 0.90, 0.92, 0.95):
            false_hit = sum(score >= threshold for score in pairs[1]) / len(pairs[1])
            false_miss = sum(score < threshold for score in pairs[0]) / len(pairs[0])
            print(f"   {threshold:.2f}    |   {false_hit:.2f}    |   {false_miss:.2f}")
        self.assertTrue(True)  # a printed sweep, not an assertion on a live model


if __name__ == "__main__":
    unittest.main()
