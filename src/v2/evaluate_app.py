"""Score the whole live app on the test requests: word voting, dictionary check, names, ranking.

The eight test businesses are removed from the app's word list first, so it has to find the words itself.

    python -m src.v2.evaluate_app --adapter outputs/local
"""
import argparse
import json
from pathlib import Path

import torch
from peft import PeftModel

from src.modeling import load_model, load_tokenizer
from src.v2.samples import app_logic
from src.v2.score import score
from src.v2.train import load
from src.v2.words import TEST_BUSINESS


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--adapter", required=True)
    a = p.parse_args()
    rows, app = load("test"), app_logic(skip=TEST_BUSINESS)
    app["tok"] = load_tokenizer(app["MODEL"])
    app["tok"].padding_side = "left"
    net = PeftModel.from_pretrained(load_model(app["MODEL"], False), a.adapter).eval()
    texts = []
    with open("results/app_outputs.jsonl", "w", encoding="utf-8") as f:
        for i, r in enumerate(rows):
            with torch.autocast("cuda", dtype=torch.float16):
                res = json.loads(app["answer"](net, r["business"], r["tone"], r["city"], ", ".join(r["keywords"]), r["count"], i))
            texts.append(res["refused"] or "\n".join("- " + n for n in res["names"][:r["count"]]))
            f.write(json.dumps({**{k: r[k] for k in ("business", "city", "country", "tone", "keywords", "count", "kind")}, "words": res["words"], "names": res["names"][:r["count"]], "refused": bool(res["refused"])}, ensure_ascii=False) + "\n")
    result = score(rows, texts)
    Path("results/app_metrics.json").write_text(json.dumps(result, indent=2))
    print("APP", json.dumps({k: v["mean"] for k, v in result.items()}))


if __name__ == "__main__":
    main()
