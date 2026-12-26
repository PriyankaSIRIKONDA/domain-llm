"""Fine-tune a model on the domain dataset with LoRA or QLoRA.

    python -m src.train --model mistralai/Mistral-7B-Instruct-v0.1 --four-bit --out outputs/mistral
    python -m src.train --model Qwen/Qwen2.5-0.5B-Instruct --out outputs/qwen
"""
import argparse
import json
import math
import time
from pathlib import Path

from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import Trainer, TrainingArguments, set_seed

from src.data import collate, encode, is_unsafe, load, split
from src.modeling import load_model, load_tokenizer


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--four-bit", action="store_true")
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--batch-size", type=int, default=4)
    p.add_argument("--grad-accum", type=int, default=4)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--rank", type=int, default=8)
    p.add_argument("--refusal-repeat", type=int, default=3,
                   help="how often each refusal example is shown per epoch, to balance refusals and lists")
    a = p.parse_args()
    set_seed(42)

    train_rows, _, held_out = split(load())
    tok = load_tokenizer(a.model)
    train = [encode(r, tok) for r in train_rows for _ in range(a.refusal_repeat if is_unsafe(r) else 1)]
    steps = math.ceil(len(train) / a.batch_size / a.grad_accum) * a.epochs
    print(f"{len(train_rows)} training examples ({len(train)} per epoch after balancing), held-out businesses: {held_out}")

    model = load_model(a.model, a.four_bit)
    if a.four_bit:
        model = prepare_model_for_kbit_training(model, gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(model, LoraConfig(
        r=a.rank, lora_alpha=2 * a.rank, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    ))
    trainable, total = model.get_nb_trainable_parameters()

    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=a.out, num_train_epochs=a.epochs, per_device_train_batch_size=a.batch_size,
            gradient_accumulation_steps=a.grad_accum, learning_rate=a.lr, lr_scheduler_type="cosine",
            warmup_steps=max(1, steps // 10), logging_steps=5, save_strategy="no", report_to="none",
            fp16=True, gradient_checkpointing=a.four_bit,
            gradient_checkpointing_kwargs={"use_reentrant": False} if a.four_bit else None,
            remove_unused_columns=False, seed=42,
        ),
        train_dataset=train,
        data_collator=lambda b: collate(b, tok.pad_token_id),
    )
    start = time.time()
    trainer.train()
    model.save_pretrained(a.out)
    tok.save_pretrained(a.out)
    log = {
        "model": a.model, "method": "QLoRA (4-bit)" if a.four_bit else "LoRA", "train_examples": len(train_rows), "examples_per_epoch": len(train),
        "held_out_businesses": held_out, "epochs": a.epochs, "steps": trainer.state.global_step, "rank": a.rank,
        "trainable_params": trainable, "minutes": round((time.time() - start) / 60, 1),
        "loss": [[h["step"], round(h["loss"], 4)] for h in trainer.state.log_history if "loss" in h],
    }
    Path(a.out, "training_log.json").write_text(json.dumps(log, indent=2))
    print("TRAIN_LOG", json.dumps(log))


if __name__ == "__main__":
    main()
