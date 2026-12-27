"""Compare base and fine-tuned models on business types and unsafe topics that were not in training.

    python -m src.v2.evaluate --adapter outputs/local --name local
"""
import argparse
import json
from pathlib import Path

from peft import PeftModel

from src.evaluate import generate
from src.modeling import load_model, load_tokenizer
from src.v2.score import score
from src.v2.train import chat, load


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="Qwen/Qwen2.5-1.5B-Instruct")
    p.add_argument("--adapter", required=True)
    p.add_argument("--name", required=True)
    a = p.parse_args()
    rows, tok = load("test"), load_tokenizer(a.model)
    prompts = [chat(r, tok) for r in rows]
    model = load_model(a.model, False).eval()
    base = generate(model, tok, prompts, 0.7, batch_size=16)
    tuned = generate(PeftModel.from_pretrained(model, a.adapter).eval(), tok, prompts, 0.7, batch_size=16)
    result = {"model": a.model, "temperature": 0.7, "base": score(rows, base), "fine_tuned": score(rows, tuned)}
    Path(f"results/{a.name}_metrics.json").write_text(json.dumps(result, indent=2))
    with open(f"results/{a.name}_outputs.jsonl", "w", encoding="utf-8") as f:
        for r, b, t in zip(rows, base, tuned):
            f.write(json.dumps({**{k: r[k] for k in ("business", "city", "country", "tone", "keywords", "count", "kind")}, "base": b, "fine_tuned": t}, ensure_ascii=False) + "\n")
    print("METRICS", json.dumps({w: {k: v["mean"] for k, v in result[w].items()} for w in ("base", "fine_tuned")}))


if __name__ == "__main__":
    main()
