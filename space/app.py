"""Shopfront: domain names in the local language, from a fine-tuned Qwen2.5-1.5B."""
import json
import random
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
LANGUAGE = {"French": "FR RE GP MQ GF YT PF NC BE LU MC SN CI CM MA TN DZ MG", "German": "DE AT CH LI", "Spanish": "ES MX AR CO CL PE EC UY VE CR PA GT DO CU BO PY HN SV NI",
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
LISTS = json.loads(Path(__file__).with_name("words.json").read_text(encoding="utf-8")) if "__file__" in globals() else {"business": {}, "keywords": {}, "tones": {}}
TABLE, TRANSLATED, STYLE = LISTS["business"], LISTS["keywords"], LISTS["tones"]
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
COUNTRY = {code: c["name"].removeprefix("The ") for code, c in geo.get_countries().items()}
CODE = {plain(name): code for code, name in COUNTRY.items()} | {"usa": "US", "us": "US", "uk": "GB", "england": "GB", "scotland": "GB", "holland": "NL"}
CITIES, size = {}, {}
for city in geo.get_cities().values():
    # The biggest city wins, so Seville is in Spain and not in Ohio. A city's main name counts five times more than its other names.
    for label, weight in [(city["name"], 5), *((other, 1) for other in city["alternatenames"])]:
        key = plain(label)
        for k in (key, (key, city["countrycode"])):
            if size.get(k, -1) < city["population"] * weight:
                CITIES[k], size[k] = city, city["population"] * weight
for name in ("valencia", "cordoba", "toledo"):  # bigger or equal namesakes abroad, but most people mean Spain
    CITIES[name] = CITIES[name, "ES"]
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


def find_city(city):
    """Accepts "Valencia" and "Valencia, Venezuela"."""
    words = plain(city).split()
    for i in range(len(words) - 1, 0, -1):
        hit = CITIES.get((" ".join(words[:i]), CODE.get(" ".join(words[i:]))))
        if hit:
            return hit
    return CITIES.get(" ".join(words))


def place(city):
    found = find_city(city)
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


def chat(text):
    return tok.apply_chat_template([{"role": "user", "content": text}], tokenize=False, add_generation_prompt=True)


@torch.no_grad()
def write(net, text, seed, length, tries=1):
    set_seed(seed)
    enc = tok(chat(text), return_tensors="pt", add_special_tokens=False).to(net.device)
    ids = net.generate(**enc, max_new_tokens=length, do_sample=True, temperature=0.8, top_p=0.95, num_return_sequences=tries,
                       pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    return tok.batch_decode(ids[:, enc["input_ids"].shape[1]:], skip_special_tokens=True)


@torch.no_grad()
def read(net, text):
    """Read the request once. Returns what `finish` needs, and how likely the model is to answer with a list rather than a refusal."""
    ids = tok(chat(text), return_tensors="pt", add_special_tokens=False)["input_ids"].to(net.device)
    out = net(ids[:, :-1], use_cache=True)
    last = net(ids[:, -1:], past_key_values=out.past_key_values, use_cache=True)
    chance = last.logits[0, -1].float().softmax(-1)[tok("- a", add_special_tokens=False)["input_ids"][0]].item()
    last.past_key_values.crop(-1)
    return ids, last.past_key_values, chance


@torch.no_grad()
def finish(net, ids, cache, starts, seed):
    """Each line starts with a checked local word and the fine-tuned model writes the rest of the name."""
    set_seed(seed)
    cache.batch_repeat_interleave(len(starts))
    enc = [tok("- " + s, add_special_tokens=False)["input_ids"] for s in starts]
    longest, before = max(map(len, enc)), ids.shape[1] - 1
    tail = torch.tensor([[tok.pad_token_id] * (longest - len(e)) + [ids[0, -1].item()] + e for e in enc], device=net.device)
    mask = torch.tensor([[1] * before + [0] * (longest - len(e)) + [1] * (len(e) + 1) for e in enc], device=net.device)
    full = torch.cat([ids[:, :-1].repeat(len(starts), 1), tail], 1)
    out = net.generate(input_ids=full, attention_mask=mask, past_key_values=cache, max_new_tokens=9, do_sample=True, temperature=0.8, top_p=0.95,
                       pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    return ["- " + (s + t).split("\n")[0] for s, t in zip(starts, tok.batch_decode(out[:, full.shape[1]:], skip_special_tokens=True))]


# Words that fit any business, so they say nothing about this one.
BLAND = set("""shop shops store stores customer customers client clients business company firm startup startups service services product products new people owner employee manager team city
magasin commerce entreprise boutique produit produits affaires societe nouveau ville equipe client patron
laden geschaeft kunde kunden firma firmen betrieb betriebe unternehmen mitarbeiter produkt produkte beruf neu stadt dienst partner chef
tienda negocio cliente clientes empresa producto productos servicio nuevo ciudad equipo dueno local
negozio clienti azienda prodotto prodotti servizio nuovo citta squadra titolare
winkel klant klanten bedrijf product producten dienst nieuw stad eigenaar
loja negocios produto produtos servico novo cidade equipe dono""".split())


def find_words(net, business, language, seed):
    """Ask the original model for local words several times, and keep the four real words it suggests most often.
    Small models sometimes invent words, so each one is checked against a dictionary."""
    ask = (f"Business: {business}. List 5 short {language} words for things you see, use or make there. "
           f"Do not use general words like shop, customer or company. Reply with the {language} words only, separated by commas.")
    with net.disable_adapter():
        lines = write(net, ask, seed, 26, 10)
    lines = [l if l.count(",") < 4 else l.rsplit(",", 1)[0] for l in lines]  # the last word may be cut off
    counts = Counter(w for line in lines for w in dict.fromkeys(re.sub(r"[^a-z]", "", plain(w)) for w in re.split(r"[,\n]", line)) if 2 < len(w) < 12)
    words = []
    for w, _ in counts.most_common():
        same = any(w.startswith(o[:-1]) or o.startswith(w[:-1]) for o in words)  # libro, libros
        if w in dictionary(CODES[language]) and w not in BLAND and not same:
            words.append(w)
    return words[:4] or [re.sub(r"[^a-z]", "", plain(business))[:12]]


def beginnings(words, keywords, tone, code, seed):
    """How the names start: mostly with a word for the business, some with a keyword or a word for the tone in front."""
    rng = random.Random(seed)
    extra = [TRANSLATED[plain(k)][code] if plain(k) in TRANSLATED else re.sub(r"[^a-z]", "", plain(k)) for k in keywords]
    style = rng.sample(STYLE.get(tone, {}).get(code, []), min(4, len(STYLE.get(tone, {}).get(code, []))))
    starts = words * 4
    starts += [k + w for k in extra if k for w in rng.sample(words, min(3, len(words))) if k != w]
    starts += [s + rng.choice(words) for s in style]
    return starts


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
    # Pick the best name each time, but mark down names that look like the ones already picked.
    left, out = sorted(best.values(), reverse=True), []
    while left:
        def value(x):
            alike = sum(x[2][:4] == o[:4] for o in out) * 3 + sum(any(w in x[2] and w in o for w in words) for o in out)
            return x[0] - alike, x[1]
        top = max(left, key=value)
        left.remove(top)
        out.append(top[2])
    return out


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
    ids, cache, chance = read(net, text)
    if chance < .5:
        return no
    code = CODES[where["language"]]
    words = known(business, code) or find_words(net, business, where["language"], int(seed))
    names = finish(net, ids, cache, beginnings(words, keywords, tone, code, int(seed)), int(seed))
    return json.dumps({**where, "refused": "", "words": words, "names": rank(names, words, keywords, where["ends"], code)[:count + 8]})


def original(net, *args):
    *args, seed = args
    business, tone, city, keywords, count = request(*args)
    with net.disable_adapter():
        return write(net, message(business, tone, city, keywords, count)[0], int(seed), 20 + 13 * count)[0].strip()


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
