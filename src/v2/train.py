"""Fine-tune Qwen2.5-1.5B with LoRA on the localized dataset.

    python -m src.v2.train --out outputs/local
"""
import argparse
import json
import math
import time
from pathlib import Path

from peft import LoraConfig, get_peft_model
from transformers import Trainer, TrainingArguments, set_seed

from src.data import collate
from src.modeling import load_model, load_tokenizer
from src.v2.build import ROOT, user_message


def load(name):
    return [json.loads(l) for l in open(ROOT / "data" / f"local_{name}.jsonl", encoding="utf-8")]


def chat(row, tok):
    return tok.apply_chat_template([{"role": "user", "content": user_message(row)}], tokenize=False, add_generation_prompt=True)


def encode(row, tok):
    prompt = tok(chat(row, tok), add_special_tokens=False)["input_ids"]
    answer = tok(row["answer"], add_special_tokens=False)["input_ids"] + [tok.eos_token_id]
    return {"input_ids": prompt + answer, "labels": [-100] * len(prompt) + answer}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    p.add_argument("--out", required=True)
    p.add_argument("--epochs", type=int, default=2)
    a = p.parse_args()
    set_seed(42)
    tok = load_tokenizer(a.model)
    data = [encode(r, tok) for r in load("train")]
    steps = math.ceil(len(data) / 16) * a.epochs
    model = load_model(a.model, False)
    model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
                           target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    trainer = Trainer(model=model, train_dataset=data, data_collator=lambda b: collate(b, tok.pad_token_id),
                      args=TrainingArguments(output_dir=a.out, num_train_epochs=a.epochs, per_device_train_batch_size=8,
                                             gradient_accumulation_steps=2, learning_rate=2e-4, lr_scheduler_type="cosine",
                                             warmup_steps=steps // 20, logging_steps=20, save_strategy="no", report_to="none",
                                             fp16=True, gradient_checkpointing=True,
                                             gradient_checkpointing_kwargs={"use_reentrant": False}, remove_unused_columns=False, seed=42))
    start = time.time()
    trainer.train()
    model.save_pretrained(a.out)
    log = {"model": a.model, "examples": len(data), "epochs": a.epochs, "steps": trainer.state.global_step,
           "minutes": round((time.time() - start) / 60, 1),
           "loss": [[h["step"], round(h["loss"], 3)] for h in trainer.state.log_history if "loss" in h]}
    Path(a.out, "training_log.json").write_text(json.dumps(log, indent=2))
    print("TRAIN_LOG", json.dumps(log))


if __name__ == "__main__":
    main()
