import unittest
from cache import SemanticCache, partition_key

VOCAB = {"restart": [1.0, 0.0, 0.0], "reboot": [0.98, 0.02, 0.0],
         "service": [0.0, 1.0, 0.0], "nginx": [0.0, 0.0, 1.0]}

def toy_embed(texts):
    """Mean of word vectors; unknown words count as zero. Deterministic and offline."""
    out = []
    for text in texts:
        words = [VOCAB.get(w, [0.0, 0.0, 0.0]) for w in text.lower().split()]
        out.append([sum(c) / len(words) for c in zip(*words)] if words else [0.0, 0.0, 0.0])
    return out


class Clock:
    def __init__(self): self.now = 1000.0
    def __call__(self): return self.now


class SemanticCacheTests(unittest.TestCase):
    def test_paraphrase_within_threshold_hits(self):
        cache = SemanticCache(toy_embed, threshold=0.9)
        cache.store("restart the service", "systemctl restart", tokens=100)
        self.assertEqual(cache.lookup("reboot the service"), "systemctl restart")

    def test_different_topic_misses(self):
        cache = SemanticCache(toy_embed, threshold=0.9)
        cache.store("restart the service", "systemctl restart", tokens=100)
        self.assertIsNone(cache.lookup("restart nginx"))

    def test_hit_is_scoped_to_the_partition(self):
        """The same words for another model or system prompt are a different question."""
        cache = SemanticCache(toy_embed, threshold=0.9)
        cache.store("restart the service", "systemctl restart", partition="gpt", tokens=100)
        self.assertIsNone(cache.lookup("restart the service", partition="llama"))
        self.assertEqual(cache.lookup("restart the service", partition="gpt"), "systemctl restart")

    def test_get_or_create_calls_model_once_then_serves_the_hit(self):
        cache = SemanticCache(toy_embed, threshold=0.9)
        calls = []
        complete = lambda prompt: (calls.append(prompt), "answer")[1]
        cache.get_or_create("restart the service", complete, tokens=100)
        cache.get_or_create("reboot the service", complete, tokens=100)
        self.assertEqual(len(calls), 1)

    def test_cost_saved_tracks_tokens_and_price(self):
        cache = SemanticCache(toy_embed, threshold=0.9, price_per_token=0.01)
        cache.store("restart the service", "answer", tokens=100)
        cache.lookup("reboot the service")
        self.assertEqual(cache.stats()["tokens_saved"], 100)
        self.assertEqual(cache.stats()["cost_saved"], 1.0)
        self.assertEqual(cache.stats()["hit_rate"], 1.0)

    def test_ttl_expiry_uses_the_injected_clock(self):
        clock = Clock()
        cache = SemanticCache(toy_embed, threshold=0.9, ttl_s=10, clock=clock)
        cache.store("restart the service", "answer", tokens=1)
        clock.now += 11
        self.assertIsNone(cache.lookup("reboot the service"))

    def test_rejects_empty_response_and_bad_configuration(self):
        cache = SemanticCache(toy_embed)
        with self.assertRaises(ValueError): cache.store("q", "")
        with self.assertRaises(ValueError): SemanticCache(toy_embed, threshold=0.0)
        with self.assertRaises(ValueError): SemanticCache(toy_embed, threshold=1.5)
        with self.assertRaises(ValueError): SemanticCache(toy_embed, price_per_token=-1)

    def test_metrics_text_is_prometheus_shaped(self):
        cache = SemanticCache(toy_embed, threshold=0.9, price_per_token=0.01)
        cache.store("restart the service", "answer", tokens=100)
        cache.lookup("reboot the service")
        text = cache.metrics_text()
        self.assertIn("# TYPE semantic_cache_hits counter", text)
        self.assertIn("semantic_cache_cost_saved_total 1.0", text)

    def test_partition_key_is_stable_and_param_sensitive(self):
        self.assertEqual(partition_key("m", "sys", {"t": 0}), partition_key("m", "sys", {"t": 0}))
        self.assertNotEqual(partition_key("m", "sys", {"t": 0}), partition_key("m", "sys", {"t": 1}))


if __name__ == "__main__": unittest.main()
