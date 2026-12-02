import unittest
from pathlib import Path

from dataset import InstructionRecord, clean, contamination, load_records
from experiment import LoraPlan, bnb_kwargs, peft_kwargs


class DatasetTests(unittest.TestCase):
    def test_clean_dedups_on_normalised_text_and_reports_lengths(self):
        records = [InstructionRecord("Restart  NGINX", "", "run systemctl restart"),
                   InstructionRecord("restart nginx", "", "run systemctl restart"),
                   InstructionRecord("add user", "", "useradd and a password")]
        report = clean(records)
        self.assertEqual(report["kept"], 2)
        self.assertEqual(report["dropped"], 1)
        self.assertLessEqual(report["min_output_words"], report["mean_output_words"])
        self.assertLessEqual(report["mean_output_words"], report["max_output_words"])

    def test_contamination_names_the_leaked_instruction(self):
        train = [InstructionRecord("q1", "", "a1"), InstructionRecord("q2", "", "a2")]
        heldout = [InstructionRecord("q2", "", "a2")]
        self.assertEqual(contamination(train, heldout), ["q2"])
        self.assertEqual(contamination(train, [InstructionRecord("other", "", "x")]), [])

    def test_load_records_requires_instruction_and_output(self):
        path = Path(__file__).parent / "_tmp.jsonl"
        path.write_text('{"instruction": "q", "output": ""}\n', encoding="utf-8")
        try:
            with self.assertRaises(ValueError):
                load_records(path)
        finally:
            path.unlink()

    def test_peft_kwargs_come_from_the_plan(self):
        plan = LoraPlan("base", rank=32, alpha=64, target_modules=("q_proj", "v_proj"))
        kwargs = peft_kwargs(plan)
        self.assertEqual(kwargs["r"], 32)
        self.assertEqual(kwargs["lora_alpha"], 64)
        self.assertEqual(kwargs["target_modules"], ["q_proj", "v_proj"])
        self.assertEqual(kwargs["task_type"], "CAUSAL_LM")

    def test_bnb_kwargs_only_when_quantizing(self):
        self.assertIsNone(bnb_kwargs(LoraPlan("base", quantize_4bit=False)))
        quant = bnb_kwargs(LoraPlan("base", quantize_4bit=True))
        self.assertEqual(quant["bnb_4bit_quant_type"], "nf4")
        self.assertTrue(quant["load_in_4bit"])


if __name__ == "__main__": unittest.main()
