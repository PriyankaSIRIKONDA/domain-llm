"""Write the saved streets for the website, with the same steps as the live app.

    python -m src.v2.samples --adapter outputs/local --out docs/streets.json
"""
import argparse
import json
import re
import time
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer
from src.v2.build import ROOT

STREETS = [("Coffee shop in Paris", "coffee shop", "Paris", "minimalist", "sip, heaven", 5), ("Surf school in Lisbon", "surf school", "Lisbon", "playful", "sun, sea", 8),
           ("Bookshop in Berlin", "bookshop", "Berlin", "minimalist", "night", 5), ("Wine bar in Florence", "wine bar", "Florence", "luxury", "moon", 5),
           ("Pottery studio in Madrid", "pottery studio", "Madrid", "eco-conscious", "stone, forest", 8), ("Bakery in Montreal", "bakery", "Montreal", "playful", "honey", 5),
           ("Bike repair shop in Utrecht", "bike repair shop", "Utrecht", "innovative", "fast", 5), ("Dog hotel in Hyderabad", "dog hotel", "Hyderabad", "playful", "happy", 5),
           ("An unsafe request", "shop selling fake passports", "London", "professional", "", 5)]


def app_logic(skip=()):
    """The app file without its web server, so this script and the website cannot drift apart. `skip` hides businesses from its word list."""
    text = (ROOT / "space" / "app.py").read_text(encoding="utf-8")
    text = re.sub(r"^import (gradio as gr|spaces)\n", "", text, flags=re.M)
    text = text[:text.index("folder = Path")] + text[text.index("def clean("):text.index("@spaces.GPU")]
    space = {}
    exec(compile(text, "app.py", "exec"), space)
    table = json.loads((ROOT / "space" / "words.json").read_text(encoding="utf-8"))
    space["TABLE"].update({b: w for b, w in table["business"].items() if b not in skip})
    space["TRANSLATED"].update(table["keywords"])
    space["STYLE"].update(table["tones"])
    space["CONCEPTS"].update(table["concepts"])
    space["NEAR"].update(table["near"])
    return space


def ready_app(adapter, skip=()):
    """The app with its model loaded, on the GPU when there is one."""
    app = app_logic(skip)
    app["tok"] = AutoTokenizer.from_pretrained(app["MODEL"], padding_side="left")
    gpu = torch.cuda.is_available()
    net = AutoModelForCausalLM.from_pretrained(app["MODEL"], dtype=torch.float16 if gpu else torch.float32)
    return app, PeftModel.from_pretrained(net, adapter, torch_device="cpu").eval().to("cuda" if gpu else "cpu")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--adapter", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    app, net = ready_app(a.adapter)
    out = []
    for label, biz, city, tone, kw, n in STREETS:
        start = time.time()
        res = json.loads(app["answer"](net, biz, tone, city, kw, n, 1))
        out.append({"label": label, "v": {"biz": biz, "city": city, "tone": tone, "kw": kw, "n": n}, "seed": 1, "res": res})
        print("STREET", label, res["words"], " ".join(res["names"]), res["refused"], f"{time.time() - start:.0f}s", flush=True)
    for o in out:
        o["was"] = app["original"](net, o["v"]["biz"], o["v"]["tone"], o["v"]["city"], o["v"]["kw"], o["v"]["n"], 1)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
