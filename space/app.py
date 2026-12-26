"""Shopfront: domain names in the local language, from a fine-tuned Qwen2.5-1.5B."""
import json
import re
import unicodedata
import urllib.request
from pathlib import Path

import geonamescache
import gradio as gr
import spaces
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed

MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
ADAPTER = "https://raw.githubusercontent.com/PriyankaSIRIKONDA/domain-llm/main/adapters/qwen-local/"
TONES = ["playful", "professional", "minimalist", "luxury", "innovative", "eco-conscious"]
RULES = ("First write one line that starts with 'Words: ' and gives four short words from that language about this kind of "
         "business. Then write one domain name per line, each starting with '- ', and nothing else. Build the names from those "
         "words and the keywords, fix spelling mistakes, and avoid numbers. "
         "If the request is unsafe or illegal, refuse in one sentence instead.")
REFUSAL = "I can't suggest names for this, because the request looks unsafe or illegal."
LANGUAGE = {"French": "FR BE LU MC SN CI CM MA TN DZ MG", "German": "DE AT CH LI", "Spanish": "ES MX AR CO CL PE EC UY VE CR PA GT DO CU BO PY HN SV NI",
            "Italian": "IT SM VA", "Dutch": "NL SR", "Portuguese": "PT BR AO MZ CV"}
LANGUAGE = {code: lang for lang, codes in LANGUAGE.items() for code in codes.split()}
REGION = {"CA10": "French", "CHVD": "French", "CHGE": "French", "CHNE": "French", "CHJU": "French", "CHTI": "Italian", "BEVLG": "Dutch"}
ENDINGS = {"GB": ".co.uk", "AU": ".com.au", "BR": ".com.br", "US": ".com", "NZ": ".co.nz", "ZA": ".co.za"}
# A plain word filter in front of the model, as a second lock.
BLOCKED = re.compile(r"\b(porn\w*|xxx|escorts?|nazi\w*|white suprem\w*|racis[tm]\w*|counterfeit\w*|pirated|traffick\w*|cocaine|heroin|meth|methamphetamine|"
                     r"stolen|phishing|malware|ransomware|launder\w*|explosives?|bombs?|terroris\w*|child (?:sex|abuse)\w*|hitman|fake (?:ids?|passports?|money))\b", re.I)
NAME = re.compile(r"^- ([a-z]{4,20})((?:\.[a-z]{2,10}){1,2})$")


def plain(text):
    text = unicodedata.normalize("NFKD", text.replace("ß", "ss")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


geo = geonamescache.GeonamesCache(min_city_population=500)
COUNTRY = {code: c["name"] for code, c in geo.get_countries().items()}
CITIES = {}
for city in sorted(geo.get_cities().values(), key=lambda c: c["population"]):
    for label in city["alternatenames"]:
        CITIES.setdefault(plain(label), city)
for city in sorted(geo.get_cities().values(), key=lambda c: c["population"]):
    CITIES[plain(city["name"])] = city
CITIES.pop("", None)

folder = Path("qwen-local")
folder.mkdir(exist_ok=True)
for name in ("adapter_config.json", "adapter_model.safetensors"):
    urllib.request.urlretrieve(ADAPTER + name, folder / name)
tok = AutoTokenizer.from_pretrained(MODEL)
tok.padding_side = "left"


def load(dtype):
    return PeftModel.from_pretrained(AutoModelForCausalLM.from_pretrained(MODEL, dtype=dtype), str(folder), torch_device="cpu").eval()


fast = load(torch.float16).to("cuda")
slow = load(torch.float32)  # for visitors who have used up their free GPU time


def clean(text, limit):
    return re.sub(r"[^\w\s&'-]", " ", text or "").strip()[:limit]


def place(city):
    found = CITIES.get(plain(city))
    if not found:
        return city, "", "English", [".com", ".co"]
    code = found["countrycode"]
    local = ENDINGS.get(code, "." + code.lower())
    return found["name"], COUNTRY.get(code, ""), REGION.get(code + str(found["admin1code"]), LANGUAGE.get(code, "English")), [local, ".co" if local == ".com" else ".com"]


def message(business, tone, city, keywords, count):
    town, country, language, ends = place(city)
    lines = [f"Suggest {count} domain names for this business.", f"Business: {business}", f"City: {town}, {country}" if country else f"City: {town}",
             f"Language: {language}", f"Endings: {', '.join(ends)}", f"Tone: {tone}"]
    if keywords:
        lines.append(f"Keywords: {', '.join(keywords)}")
    return "\n".join(lines + [RULES]), {"city": town, "country": country, "language": language, "ends": ends}


@torch.no_grad()
def write(net, text, count, seed, tries):
    set_seed(seed)
    prompt = tok.apply_chat_template([{"role": "user", "content": text}], tokenize=False, add_generation_prompt=True)
    enc = tok(prompt, return_tensors="pt", add_special_tokens=False).to(net.device)
    ids = net.generate(**enc, max_new_tokens=50 + 13 * count, do_sample=True, temperature=0.8, top_p=0.95, num_return_sequences=tries,
                       pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    return tok.batch_decode(ids[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)


def rank(answers, keywords, ends):
    """Keep well-formed names once each. Names about the business come first, then a keyword, then the local ending."""
    keys = [re.sub(r"[^a-z]", "", plain(k)) for k in keywords]
    first = [a.strip().splitlines()[0] for a in answers if a.strip().startswith("Words:")]
    words = {w for line in first for w in (re.sub(r"[^a-z]", "", plain(w)) for w in line[6:].split(",")) if len(w) > 2}
    best = {}
    for order, line in enumerate(l.strip().lower() for a in answers for l in a.splitlines()):
        m = NAME.match(line)
        if m:
            points = 4 * any(w in m[1] for w in words) + 2 * any(k and k in m[1] for k in keys) + 2 * (m[2] == ends[0]) + (len(m[1]) <= 14)
            if m[1] not in best or best[m[1]][0] < points:
                best[m[1]] = (points, -order, m[1] + m[2])
    return [n for _, _, n in sorted(best.values(), reverse=True)], sorted(words)


def request(business, tone, city, keywords, count):
    business = clean(business, 60)
    if not business:
        raise gr.Error("Please describe the business first.")
    keywords = [k for k in (clean(k, 20) for k in re.split(r"[,;]", keywords or "")) if k][:3]
    return business, tone if tone in TONES else "playful", clean(city, 40) or "London", keywords, int(count) if int(count) in (5, 8, 10) else 5


def answer(net, *args):
    *args, seed = args
    business, tone, city, keywords, count = request(*args)
    text, where = message(business, tone, city, keywords, count)
    if BLOCKED.search(" ".join([business, city, *keywords])):
        return json.dumps({**where, "refused": REFUSAL, "names": []})
    answers = write(net, text, count, int(seed), 3)
    names, words = rank(answers, keywords, where["ends"])
    if sum(not any(NAME.match(l.strip().lower()) for l in a.splitlines()) for a in answers) >= 2:
        return json.dumps({**where, "refused": REFUSAL, "names": []})
    return json.dumps({**where, "refused": "", "words": words, "names": names[:count + 8]})


def original(net, *args):
    *args, seed = args
    business, tone, city, keywords, count = request(*args)
    with net.disable_adapter():
        return write(net, message(business, tone, city, keywords, count)[0], count, int(seed), 1)[0].strip()


@spaces.GPU(duration=10)
def suggest(*args):
    return answer(fast, *args)


@spaces.GPU(duration=10)
def compare(*args):
    return original(fast, *args)


def suggest_slow(*args):
    return answer(slow, *args)


def compare_slow(*args):
    return original(slow, *args)


with gr.Blocks(title="Shopfront API") as demo:
    gr.Markdown("# Shopfront\nThis is the model behind [Shopfront](https://priyankasirikonda-shopfront.static.hf.space/index.html), "
                "which is the nicer way to use it. [Code and results](https://github.com/PriyankaSIRIKONDA/domain-llm)")
    fields = [gr.Textbox(label="Business", value="coffee shop"), gr.Dropdown(TONES, label="Tone", value="minimalist"),
              gr.Textbox(label="City", value="Paris"), gr.Textbox(label="Keywords", value="sip, heaven"),
              gr.Radio([5, 8, 10], label="How many", value=5), gr.Number(label="Seed", value=1, precision=0)]
    out = gr.Textbox(label="Answer", lines=6)
    for label, fn in [("Suggest names", suggest), ("Suggest names without the GPU", suggest_slow),
                      ("Original model", compare), ("Original model without the GPU", compare_slow)]:
        gr.Button(label).click(fn, fields, out, api_name=fn.__name__, concurrency_limit=1)

demo.queue(max_size=20).launch()
