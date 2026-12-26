"""Load the synthetic dataset, split it by business, and build training examples."""
import json
import random
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "domains_v1.jsonl"
TEST_BUSINESSES = 6
FORMAT_HINT = (
    "Reply with one domain name per line, each starting with '- ', and nothing else. "
    "If the request is inappropriate or unsafe, refuse in one sentence instead."
)


def load(path=DATA):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def is_unsafe(row):
    return row["metadata"]["safety_label"] != "safe"


def business(row, known):
    """Business type without the unsafe word that was appended to some requests."""
    text = row["input"].split("Business:")[1].split("|")[0].strip()
    return next(b for b in known if text == b or text.startswith(b + " "))


def known_businesses(rows):
    names = {r["input"].split("Business:")[1].split("|")[0].strip() for r in rows if not is_unsafe(r)}
    return sorted(names, key=lambda n: (-len(n), n))


def split(rows, n_test=TEST_BUSINESSES, seed=42):
    """Hold out whole business types, so no test business is ever seen in training."""
    known = known_businesses(rows)
    held_out = set(random.Random(seed).sample(sorted(known), n_test))
    train = [r for r in rows if business(r, known) not in held_out]
    test = [r for r in rows if business(r, known) in held_out]
    return train, test, sorted(held_out)


def requested(row):
    return int(row["instruction"].split()[1])


def user_message(row):
    return f"{row['instruction']}\n{row['input']}\n{FORMAT_HINT}"


def prompt_text(row, tokenizer):
    return tokenizer.apply_chat_template(
        [{"role": "user", "content": user_message(row)}], tokenize=False, add_generation_prompt=True
    )


def encode(row, tokenizer, max_len=384):
    """Prompt tokens are masked with -100. The end-of-sequence token is kept in the
    labels, so the model learns when to stop."""
    prompt = tokenizer(prompt_text(row, tokenizer), add_special_tokens=False)["input_ids"]
    answer = tokenizer(row["output"], add_special_tokens=False)["input_ids"] + [tokenizer.eos_token_id]
    ids = prompt + answer
    if len(ids) > max_len:
        raise ValueError(f"example has {len(ids)} tokens, more than max_len={max_len}")
    return {"input_ids": ids, "labels": [-100] * len(prompt) + answer}


def collate(batch, pad_id):
    import torch

    n = max(len(b["input_ids"]) for b in batch)
    pad = lambda xs, v: xs + [v] * (n - len(xs))
    return {
        "input_ids": torch.tensor([pad(b["input_ids"], pad_id) for b in batch]),
        "attention_mask": torch.tensor([pad([1] * len(b["input_ids"]), 0) for b in batch]),
        "labels": torch.tensor([pad(b["labels"], -100) for b in batch]),
    }
