import json
import re
import tempfile
import unittest
from pathlib import Path

from evaluate import Case, evaluate_cases
from generator import (cluster, compare, draft_cases, load_cases, load_logs, representatives,
                       write_cases)

VOCAB = {"restart": [1.0, 0.0, 0.0], "reboot": [0.99, 0.01, 0.0], "nginx": [0.0, 1.0, 0.0],
         "reset": [0.0, 0.0, 1.0], "password": [0.0, 0.0, 1.0], "stop": [0.2, 0.98, 0.0]}


def toy_embed(texts):
    out = []
    for text in texts:
        words = [VOCAB.get(w, [0.0, 0.0, 0.0]) for w in text.split()]
        out.append([sum(c) / len(words) for c in zip(*words)] if words else [0.0, 0.0, 0.0])
    return out


redact = lambda text: re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", "[EMAIL]", text)


class GeneratorTests(unittest.TestCase):
    def test_load_logs_redacts_and_requires_a_redactor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "logs.jsonl"
            path.write_text(json.dumps({"prompt": "email me at bob@corp.com", "response": "ok"}) + "\n")
            (item,) = load_logs(path, redact)
            self.assertNotIn("bob@corp.com", item["prompt"])
            self.assertIn("[EMAIL]", item["prompt"])
            with self.assertRaises(TypeError): load_logs(path, None)

    def test_cluster_groups_paraphrases_and_separates_topics(self):
        items = [{"prompt": "restart nginx"}, {"prompt": "reboot nginx"},
                 {"prompt": "reset password"}, {"prompt": "stop nginx"}]
        groups = cluster(items, toy_embed, 0.9)
        self.assertEqual(len(groups), 3)
        self.assertEqual(sorted(len(g) for g in groups), [1, 1, 2])

    def test_representatives_rank_by_cluster_size_then_negatives(self):
        items = [{"prompt": "restart nginx", "feedback": "negative"},
                 {"prompt": "reboot nginx"}, {"prompt": "reset password"}]
        reps = representatives(items, toy_embed, 0.9)
        self.assertEqual(reps[0]["size"], 2)
        self.assertEqual(reps[0]["negatives"], 1)

    def test_draft_cases_are_unreviewed_until_a_human_confirms(self):
        items = [{"prompt": "restart nginx"}, {"prompt": "reset password"}]
        cases = draft_cases(items, lambda prompt: "drafted", toy_embed, 0.9)
        self.assertTrue(all(case["reviewed"] is False for case in cases))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.jsonl"
            write_cases(cases, path)
            with self.assertRaises(ValueError): load_cases(path)  # refuses unreviewed
            reviewed = [{**case, "reviewed": True} for case in cases]
            write_cases(reviewed, path)
            self.assertEqual(len(load_cases(path)), len(cases))

    def test_compare_names_the_regressed_case(self):
        baseline = evaluate_cases([Case("a", "alpha beta", "alpha beta"), Case("b", "gamma delta", "gamma delta")])
        candidate = evaluate_cases([Case("a", "alpha beta", "alpha beta"), Case("b", "gamma delta", "gamma")])
        diff = compare(baseline, candidate)
        self.assertEqual([r["case_id"] for r in diff["regressed"]], ["b"])
        self.assertFalse(diff["passes"])
        self.assertTrue(compare(baseline, baseline)["passes"])


if __name__ == "__main__": unittest.main()
