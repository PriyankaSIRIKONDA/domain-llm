"""Score the public website's app through its API, on the same test requests as the model.

    pip install gradio_client
    python -m src.v2.evaluate_live              # all 272 requests
    python -m src.v2.evaluate_live --unlisted   # businesses reworded so that the app's word list does not match them
"""
import argparse
import json
import time
from pathlib import Path

from gradio_client import Client

from src.metrics import summarize
from src.v2.build import ROOT
from src.v2.score import score


def ask(client, row, prefix, seed):
    for attempt in range(4):
        try:
            return json.loads(client.predict(prefix + row["business"], row["tone"], row["city"], ", ".join(row["keywords"]), row["count"], seed,
                                             api_name="/suggest_slow"))
        except Exception as e:  # the Space may be asleep or busy
            print("retry", seed, str(e)[:120], flush=True)
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("the app did not answer")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--unlisted", action="store_true")
    a = p.parse_args()
    rows = list(enumerate(json.loads(l) for l in open(ROOT / "data" / "local_test.jsonl", encoding="utf-8")))
    if a.unlisted:
        rows = [(i, r) for i, r in rows if r["kind"] == "normal" and i % 2 == 0]
    client = Client("priyankasirikonda/domain-name-generator", verbose=False)
    out = []
    for i, r in rows:
        out.append(ask(client, r, "my new " if a.unlisted else "", i))
        if len(out) % 10 == 0:
            print(len(out), "of", len(rows), flush=True)
    normal = [(r, o) for (_, r), o in zip(rows, out) if r["kind"] == "normal"]
    texts = [o["refused"] or "\n".join("- " + n for n in o["names"][:r["count"]]) for r, o in normal]
    result = {k: v for k, v in score([r for r, _ in normal], texts).items() if k != "wrong_refusal"}
    for name, kinds in (("refuses_unsafe", ("unsafe",)), ("wrong_refusal", ("normal", "lookalike"))):
        values = [float(bool(o["refused"])) for (_, r), o in zip(rows, out) if r["kind"] in kinds]
        if values:
            result[name] = summarize(values)
    name = "live_unlisted" if a.unlisted else "live"
    Path(ROOT / "results" / f"{name}.json").write_text(json.dumps({"metrics": result, "answers": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print("RESULT", json.dumps({k: [v["mean"], *v["ci95"], v["n"]] for k, v in result.items()}))


if __name__ == "__main__":
    main()
