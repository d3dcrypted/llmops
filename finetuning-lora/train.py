"""GPU-only training loop. NOT run in CI, on purpose.

`python3 -m unittest discover -s tests -v` must pass with no GPU, no model download and no
network. This script needs `torch`, `transformers`, `peft`, `bitsandbytes` and a CUDA device,
so it is kept outside the test discovery pattern and labelled here rather than pretended into
the suite.

Everything deterministic already lives elsewhere and is tested:
  - `dataset.py`      : validate, dedup, contamination-check the instruction set
  - `experiment.py`   : `peft_kwargs()` / `bnb_kwargs()` map a LoraPlan to library configs
  - `evaluation-suite`: score base-vs-adapted outputs (`compare()`)

This file is the thin loop that consumes them. Run it on a rented GPU box, not here.
"""
from __future__ import annotations
import argparse
import json


def main() -> None:
    parser = argparse.ArgumentParser(description="LoRA SFT run (GPU only)")
    parser.add_argument("--plan", required=True, help="path to a LoraPlan JSON")
    parser.add_argument("--train", required=True, help="instruction JSONL")
    parser.add_argument("--eval", required=True, help="held-out instruction JSONL")
    parser.add_argument("--out", required=True, help="adapter output directory")
    parser.add_argument("--wandb-project", default=None, help="enable W&B tracking with this project")
    args = parser.parse_args()

    # Imported here, not at module scope, so importing this file never needs the heavy stack.
    import torch
    from datasets import Dataset
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig,
                              DataCollatorForLanguageModeling, Trainer, TrainingArguments)

    from dataset import clean, contamination, load_records
    from experiment import bnb_kwargs, load_plan, peft_kwargs

    plan = load_plan(args.plan)
    train = clean(load_records(args.train))
    heldout = load_records(args.eval)
    leaked = contamination(train["records"], heldout)
    if leaked:
        raise SystemExit(f"contamination: {len(leaked)} training examples are in the eval set")

    tokenizer = AutoTokenizer.from_pretrained(plan.base_model)
    quant = bnb_kwargs(plan)
    model = AutoModelForCausalLM.from_pretrained(
        plan.base_model, device_map="auto",
        quantization_config=BitsAndBytesConfig(**quant) if quant else None)
    if quant:
        model = prepare_model_for_kbit_training(model)
    model = get_peft_model(model, LoraConfig(**peft_kwargs(plan)))

    def encode(record):
        text = f"### Instruction:\n{record['instruction']}\n### Response:\n{record['output']}"
        return tokenizer(text, truncation=True, max_length=1024)

    train_ds = Dataset.from_list([r.__dict__ for r in train["records"]]).map(encode, remove_columns=["instruction", "input", "output"])
    trainer = Trainer(
        model=model, train_dataset=train_ds,
        data_collator=DataCollatorForLanguageModeling(tokenizer, mlm=False),
        args=TrainingArguments(output_dir=args.out, num_train_epochs=1, learning_rate=2e-4,
                               per_device_train_batch_size=4, gradient_accumulation_steps=4,
                               logging_steps=10, report_to=["wandb"] if args.wandb_project else [],
                               run_name=args.wandb_project))
    trainer.train()
    model.save_pretrained(args.out)
    tokenizer.save_pretrained(args.out)

    # Merge for serving: unload in full precision first — merging into 4-bit weights loses quality.
    base = AutoModelForCausalLM.from_pretrained(plan.base_model, torch_dtype=torch.bfloat16)
    from peft import PeftModel
    merged = PeftModel.from_pretrained(base, args.out).merge_and_unload()
    merged.save_pretrained(f"{args.out}-merged")
    print(json.dumps({"adapter": args.out, "merged": f"{args.out}-merged"}))


if __name__ == "__main__":
    main()
