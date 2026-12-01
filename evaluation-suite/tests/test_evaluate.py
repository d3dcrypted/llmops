import unittest
from evaluate import (Case, RetrievalCase, evaluate_cases, regression_passes, retrieval_regression_passes,
                      retrieval_scores, score, token_scores)

class EvaluationTests(unittest.TestCase):
    def test_exact_match(self):
        self.assertTrue(score(Case("x", "A", "A"))["exact_match"])
    def test_partial_overlap(self):
        scores = score(Case("x", "blue sky", "blue ocean"))
        self.assertEqual(scores["token_precision"], 0.5)
        self.assertEqual(scores["token_recall"], 0.5)
        self.assertEqual(scores["token_f1"], 0.5)

    def test_wrong_but_verbose_answer_does_not_score_full_marks(self):
        """The regression this metric has to catch: the expected word appears, the answer is wrong."""
        wrong = Case("x", "Paris", "No, it is not Paris, it is Lyon")
        self.assertEqual(score(wrong)["token_recall"], 1.0)
        self.assertLess(score(wrong)["token_f1"], 0.5)
        self.assertFalse(regression_passes(evaluate_cases([wrong])))

    def test_negation_is_not_detected(self):
        """Known limit of token overlap, kept executable: an answer that says the opposite scores high."""
        scores = token_scores("the backup is not encrypted", "the backup is encrypted")
        self.assertGreater(scores["f1"], 0.85)

    def test_evaluate_cases_returns_aggregate_metrics(self):
        results = evaluate_cases([Case("a", "yes", "yes"), Case("b", "blue sky", "blue ocean")])
        self.assertEqual(results["schema_version"], 2)
        self.assertEqual(results["case_count"], 2)
        self.assertEqual(results["exact_match_rate"], 0.5)
        self.assertEqual(results["mean_token_f1"], 0.75)

    def test_regression_gate_is_explicit(self):
        results = evaluate_cases([Case("a", "yes", "yes")])
        self.assertTrue(regression_passes(results, min_exact_match_rate=1.0, min_token_f1=1.0))
        self.assertFalse(regression_passes(results, min_exact_match_rate=1.1, min_token_f1=1.0))
        self.assertFalse(regression_passes(results, min_exact_match_rate=1.0, min_token_f1=1.1))

    def test_retrieval_hit_recall_and_rank(self):
        results = retrieval_scores([
            RetrievalCase("hit-first", frozenset({"a#0"}), ["a#0", "b#0"]),
            RetrievalCase("hit-third", frozenset({"c#1"}), ["a#0", "b#0", "c#1"]),
            RetrievalCase("miss", frozenset({"z#9"}), ["a#0", "b#0"]),
        ], k=5)
        self.assertEqual([case["hit"] for case in results["cases"]], [True, True, False])
        self.assertEqual(results["cases"][1]["reciprocal_rank"], 0.3333)
        self.assertEqual(results["hit_rate"], 0.6667)
        self.assertEqual(results["mrr"], round((1 + 1 / 3 + 0) / 3, 4))

    def test_retrieval_cutoff_excludes_rank_past_k(self):
        results = retrieval_scores([RetrievalCase("x", frozenset({"c"}), ["a", "b", "c"])], k=2)
        self.assertFalse(results["cases"][0]["hit"])
        self.assertEqual(results["cases"][0]["reciprocal_rank"], 0.0)

    def test_retrieval_recall_counts_every_relevant_chunk(self):
        results = retrieval_scores([RetrievalCase("x", frozenset({"a", "b"}), ["a", "q"])], k=5)
        self.assertEqual(results["cases"][0]["recall"], 0.5)

    def test_retrieval_gate_and_input_validation(self):
        results = retrieval_scores([RetrievalCase("miss", frozenset({"z"}), ["a"])], k=5)
        self.assertFalse(retrieval_regression_passes(results, min_hit_rate=0.8))
        with self.assertRaises(ValueError): retrieval_scores([], k=5)
        with self.assertRaises(ValueError): retrieval_scores([RetrievalCase("x", frozenset(), ["a"])], k=5)
        with self.assertRaises(ValueError): retrieval_scores([RetrievalCase("x", frozenset({"a"}), ["a"])], k=0)

if __name__ == "__main__": unittest.main()
