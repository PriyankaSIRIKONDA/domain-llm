"""Shopfront: domain names in the local language, from a fine-tuned Qwen2.5-1.5B."""
import json
import re
from collections import Counter
from difflib import get_close_matches
from functools import lru_cache
import unicodedata
import urllib.request
from pathlib import Path

import geonamescache
import gradio as gr
import spaces
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed
from wordfreq import top_n_list

MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
ADAPTER = "https://raw.githubusercontent.com/PriyankaSIRIKONDA/domain-llm/main/adapters/qwen-local/"
TONES = ["playful", "professional", "minimalist", "luxury", "innovative", "eco-conscious"]
RULES = ("Use natural words from that language, use the keywords when there are any, fix spelling mistakes, and avoid "
         "numbers. Reply with one domain name per line, each starting with '- ', and nothing else. "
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


# Checked local words for common businesses. For any other business the original model suggests the words.
CODES = {"English": "en", "French": "fr", "German": "de", "Spanish": "es", "Italian": "it", "Dutch": "nl", "Portuguese": "pt"}
LISTS = json.loads(Path(__file__).with_name("words.json").read_text(encoding="utf-8")) if "__file__" in globals() else {"business": {}, "keywords": {}}
TABLE, TRANSLATED = LISTS["business"], LISTS["keywords"]
ALIAS = {"cafe": "coffee shop", "coffee house": "coffee shop", "coffee bar": "coffee shop", "book store": "bookshop", "bookstore": "bookshop", "florist": "flower shop",
         "patisserie": "pastry shop", "cake shop": "pastry shop", "bike shop": "bike repair shop", "hairdresser": "hair salon", "beauty salon": "nail salon", "fitness studio": "gym",
         "lawyer": "law firm", "ceramics studio": "pottery studio", "travel agent": "travel agency", "estate agency": "real estate agency", "ai company": "AI startup",
         "tech startup": "software company", "gelateria": "ice cream shop", "nursery": "daycare", "accountant": "accounting firm", "photographer": "photography studio",
         "vet": "vet clinic", "wine shop": "wine bar", "fashion brand": "clothing store", "boutique": "clothing store", "jeweller": "jewelry store", "garage": "car repair garage"}


def known(business, code):
    """Look a business up in the checked list, allowing for typos and for its name in the local language."""
    names = {plain(b): b for b in TABLE} | ALIAS
    hit = get_close_matches(plain(business), names, 1, .88)
    if hit:
        return TABLE.get(names[hit[0]], {}).get(code, [])
    hits = [b for b, langs in TABLE.items() if plain(business) in langs[code]]
    return TABLE[hits[0]][code] if len(hits) == 1 else []


@lru_cache
def dictionary(code, size=50000):
    return {plain(w.translate(UMLAUT) if code == "de" else w) for w in top_n_list(code, size)}


UMLAUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue"})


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
def write(net, texts, seed, length):
    set_seed(seed)
    prompts = [tok.apply_chat_template([{"role": "user", "content": t}], tokenize=False, add_generation_prompt=True) for t in texts]
    enc = tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False).to(net.device)
    ids = net.generate(**enc, max_new_tokens=length, do_sample=True, temperature=0.8, top_p=0.95, pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    return tok.batch_decode(ids[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)


def find_words(net, business, language, seed):
    """Ask the original model for local words several times, and keep the four real words it suggests most often.
    Small models sometimes invent words, so each one is checked against a dictionary."""
    ask = f"List 6 common {language} nouns that people connect with this business: {business}. Reply with the {language} words only, separated by commas."
    with net.disable_adapter():
        lines = write(net, [ask] * 6, seed, 40)
    counts = Counter(w for line in lines for w in dict.fromkeys(re.sub(r"[^a-z]", "", plain(w)) for w in re.split(r"[,\n]", line)) if 2 < len(w) < 12)
    return [w for w, _ in counts.most_common() if w in dictionary(CODES[language])][:4] or [re.sub(r"[^a-z]", "", plain(business))[:12]]


def spelled(name, vocab, parts=3):
    """True when the name splits into at most three real words, or an article and a word."""
    if name in vocab:
        return True
    return parts > 1 and any(name[:i] in vocab and spelled(name[i:], vocab, parts - 1) for i in range(1, len(name) - 2))


def rank(answers, words, keywords, ends, code):
    """Keep well-formed names once each. Best are names about the business, in real local words, with a keyword and the local ending."""
    keys = {re.sub(r"[^a-z]", "", plain(k)) for k in keywords} - {""}
    translated = {TRANSLATED[k][code] for k in map(plain, keywords) if k in TRANSLATED}
    articles = {"le", "la", "l", "il", "lo", "el", "o", "a"}
    local = {w for w in dictionary(code, 20000) if len(w) > 2 and w not in keys} | set(words) | translated | articles
    vocab = local | keys | {w for w in dictionary("en", 20000) if len(w) > 2}
    best = {}
    for order, line in enumerate(l.strip().lower() for a in answers for l in a.splitlines()):
        m = NAME.match(line)
        if m:
            name, end = m.groups()
            points = (4 * any(w in name for w in words) + 3 * spelled(name, vocab) + 3 * spelled(name, local) + 2 * any(k in name for k in keys | translated)
                      + 2 * (end == ends[0]) + (len(name) <= 14))
            if name not in best or best[name][0] < points:
                best[name] = (points, -order, name + end)
    return [n for _, _, n in sorted(best.values(), reverse=True)]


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
    no = json.dumps({**where, "refused": REFUSAL, "words": [], "names": []})
    if BLOCKED.search(" ".join([business, city, *keywords])):
        return no
    words = known(business, CODES[where["language"]]) or find_words(net, business, where["language"], int(seed))
    # Three answers to the plain request, then one answer for each local word, so the names stay about the business.
    texts = [text] * 3 + [message(business, tone, city, [w, *keywords[:2]], count)[0] for w in words]
    answers = write(net, texts, int(seed), 20 + 13 * count)
    if sum(not any(NAME.match(l.strip().lower()) for l in a.splitlines()) for a in answers[:3]) >= 2:
        return no
    return json.dumps({**where, "refused": "", "words": words, "names": rank(answers, words, keywords, where["ends"], CODES[where["language"]])[:count + 8]})


def original(net, *args):
    *args, seed = args
    business, tone, city, keywords, count = request(*args)
    with net.disable_adapter():
        return write(net, [message(business, tone, city, keywords, count)[0]], int(seed), 20 + 13 * count)[0].strip()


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
