"""Score the whole live app on the test requests: finding words, dictionary check, names, ranking.

The eight test businesses are removed from the app's word list first, so it has to find the words itself.

    python -m src.v2.evaluate_app --adapter outputs/local
"""
import argparse
import json
from pathlib import Path

from src.v2.samples import ready_app
from src.v2.build import ROOT
from src.v2.score import score
from src.v2.words import TEST_BUSINESS


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--adapter", required=True)
    p.add_argument("--every", type=int, default=1, help="test every nth request, for a quick run without a GPU")
    a = p.parse_args()
    rows = [json.loads(l) for l in open(ROOT / "data" / "local_test.jsonl", encoding="utf-8")][::a.every]
    app, net = ready_app(a.adapter, skip=TEST_BUSINESS)
    find, seen = app["find_words"], {}  # the same business and language gets the same words, which saves time

    def find_once(net, business, language, seed):
        if (business, language) not in seen:
            seen[business, language] = find(net, business, language, 1)
        return seen[business, language]

    app["find_words"] = find_once
    texts = []
    with open("results/app_outputs.jsonl", "w", encoding="utf-8") as f:
        for i, r in enumerate(rows):
            res = json.loads(app["answer"](net, r["business"], r["tone"], r["city"], ", ".join(r["keywords"]), r["count"], i))
            texts.append(res["refused"] or "\n".join("- " + n for n in res["names"][:r["count"]]))
            f.write(json.dumps({**{k: r[k] for k in ("business", "city", "country", "tone", "keywords", "count", "kind")}, "words": res["words"], "names": res["names"][:r["count"]], "refused": bool(res["refused"])}, ensure_ascii=False) + "\n")
            f.flush()
    result = score(rows, texts)
    Path("results/app_metrics.json").write_text(json.dumps(result, indent=2))
    print("APP", json.dumps({k: v["mean"] for k, v in result.items()}))


if __name__ == "__main__":
    main()
