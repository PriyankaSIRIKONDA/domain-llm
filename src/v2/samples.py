"""Write the saved streets for the website, with the same steps as the live app.

    python -m src.v2.samples --adapter outputs/local --out docs/streets.json
"""
import argparse
import json
import re
from pathlib import Path

import torch
from peft import PeftModel

from src.modeling import load_model, load_tokenizer
from src.v2.build import ROOT

STREETS = [("Coffee shop in Paris", "coffee shop", "Paris", "minimalist", "sip, heaven", 5), ("Surf school in Lisbon", "surf school", "Lisbon", "playful", "", 8),
           ("Bookshop in Berlin", "bookshop", "Berlin", "minimalist", "night", 5), ("Wine bar in Florence", "wine bar", "Florence", "luxury", "moon", 5),
           ("Pottery studio in Madrid", "pottery studio", "Madrid", "eco-conscious", "", 8), ("Bakery in Montreal", "bakery", "Montreal", "playful", "honey", 5),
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
    return space


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--adapter", required=True)
    p.add_argument("--out", required=True)
    a = p.parse_args()
    app = app_logic()
    app["tok"] = load_tokenizer(app["MODEL"])
    app["tok"].padding_side = "left"
    net = PeftModel.from_pretrained(load_model(app["MODEL"], False), a.adapter).eval()
    out = []
    for label, biz, city, tone, kw, n in STREETS:
        args = (biz, tone, city, kw, n, 1)
        with torch.autocast("cuda", dtype=torch.float16):
            res, was = json.loads(app["answer"](net, *args)), app["original"](net, *args)
        out.append({"label": label, "v": {"biz": biz, "city": city, "tone": tone, "kw": kw, "n": n}, "seed": 1, "res": res, "was": was})
        print("STREET", label, res.get("words"), res["names"], res["refused"])
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
