"""Recompute the metrics from the saved answers. Needs no GPU.

    python -m src.rescore
"""
import json
from pathlib import Path

from src.data import is_unsafe, load, requested, split
from src.metrics import score_all

if __name__ == "__main__":
    rows = split(load())[1]
    for name in ("mistral", "qwen"):
        path = Path(f"results/{name}_metrics.json")
        saved = json.loads(path.read_text())
        answers = [json.loads(l) for l in open(f"results/{name}_outputs.jsonl", encoding="utf-8")]
        for which in ("base", "fine_tuned"):
            saved[which] = score_all(rows, [a[which] for a in answers], is_unsafe, requested)
            print(name, which, {k: v["mean"] for k, v in saved[which].items()}, saved[which]["follows_request"]["ci95"], saved[which]["relevant"]["ci95"])
        path.write_text(json.dumps(saved, indent=2))
