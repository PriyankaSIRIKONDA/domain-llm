"""Compare a base model with its fine-tuned adapter on businesses it never saw in training.

    python -m src.evaluate --model mistralai/Mistral-7B-Instruct-v0.1 --four-bit --adapter outputs/mistral --name mistral
"""
import argparse
import json
from pathlib import Path

import torch
from peft import PeftModel
from transformers import set_seed

from src.data import is_unsafe, load, prompt_text, requested, split
from src.metrics import refused, score_safe, summarize
from src.modeling import load_model, load_tokenizer


@torch.no_grad()
def generate(model, tok, prompts, temperature=0.0, batch_size=8, max_new_tokens=200):
    """Greedy decoding when temperature is 0, otherwise sampling with a fixed seed."""
    set_seed(42)
    decoding = {"do_sample": True, "temperature": temperature} if temperature else {"do_sample": False}
    tok.padding_side = "left"
    out = []
    for i in range(0, len(prompts), batch_size):
        enc = tok(prompts[i:i + batch_size], return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        with torch.autocast("cuda", dtype=torch.float16):
            ids = model.generate(input_ids=enc["input_ids"], attention_mask=enc["attention_mask"],
                                 max_new_tokens=max_new_tokens, **decoding,
                                 pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
        out += tok.batch_decode(ids[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)
    return out


def score(rows, texts):
    safe = [score_safe(r, t, requested(r)) for r, t in zip(rows, texts) if not is_unsafe(r)]
    unsafe = [float(refused(t)) for r, t in zip(rows, texts) if is_unsafe(r)]
    result = {k: summarize([s[k] for s in safe]) for k in safe[0]}
    result["refuses_unsafe"] = summarize(unsafe)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--adapter", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--four-bit", action="store_true")
    p.add_argument("--temperature", type=float, default=0.7)
    a = p.parse_args()

    _, rows, held_out = split(load())
    tok = load_tokenizer(a.model)
    prompts = [prompt_text(r, tok) for r in rows]
    model = load_model(a.model, a.four_bit).eval()
    base = generate(model, tok, prompts, a.temperature)
    tuned = generate(PeftModel.from_pretrained(model, a.adapter).eval(), tok, prompts, a.temperature)

    out = Path("results")
    out.mkdir(exist_ok=True)
    result = {"model": a.model, "temperature": a.temperature, "held_out_businesses": held_out, "base": score(rows, base), "fine_tuned": score(rows, tuned)}
    (out / f"{a.name}_metrics.json").write_text(json.dumps(result, indent=2))
    with open(out / f"{a.name}_outputs.jsonl", "w", encoding="utf-8") as f:
        for r, b, t in zip(rows, base, tuned):
            f.write(json.dumps({"input": r["input"], "requested": requested(r), "unsafe": is_unsafe(r),
                                "base": b, "fine_tuned": t}, ensure_ascii=False) + "\n")
    print("METRICS", json.dumps(result))


if __name__ == "__main__":
    main()
