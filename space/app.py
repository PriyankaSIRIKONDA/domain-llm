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
from wordfreq import top_n_list, zipf_frequency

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
LISTS = json.loads(Path(__file__).with_name("words.json").read_text(encoding="utf-8")) if "__file__" in globals() else {"business": {}, "keywords": {}, "tones": {}, "concepts": {}, "near": {}}
TABLE, TRANSLATED, STYLE, CONCEPTS, NEAR = (LISTS[k] for k in ("business", "keywords", "tones", "concepts", "near"))
ALIAS = {"cafe": "coffee shop", "coffee house": "coffee shop", "coffee bar": "coffee shop", "book store": "bookshop", "bookstore": "bookshop", "florist": "flower shop",
         "patisserie": "pastry shop", "cake shop": "pastry shop", "bike shop": "bike repair shop", "hairdresser": "hair salon", "beauty salon": "nail salon", "fitness studio": "gym",
         "lawyer": "law firm", "ceramics studio": "pottery studio", "travel agent": "travel agency", "estate agency": "real estate agency", "ai company": "AI startup",
         "tech startup": "software company", "gelateria": "ice cream shop", "nursery": "daycare", "accountant": "accounting firm", "photographer": "photography studio",
         "vet": "vet clinic", "wine shop": "wine bar", "fashion brand": "clothing store", "boutique": "clothing store", "jeweller": "jewelry store", "garage": "car repair garage"}


TRADE = {w for b in [*TABLE, *ALIAS] for w in plain(b).split() if len(w) > 2}  # words in the names of common businesses


def respell(text, code):
    """Fix one slip per word ("booskhop", "frim"), but only when an uncommon word is one step away from a common word for a business."""
    letters, out = "abcdefghijklmnopqrstuvwxyz", []
    for w in text.split():
        low = w.lower()
        if len(w) > 2 and low.isalpha() and low.isascii() and low not in TRADE and max(zipf_frequency(low, "en"), zipf_frequency(low, code)) < 3:
            cut = [(low[:i], low[i:]) for i in range(len(low) + 1)]
            near = ({a + b[1] + b[0] + b[2:] for a, b in cut if len(b) > 1} | {a + b[1:] for a, b in cut if b}
                    | {a + c + b for a, b in cut for c in letters} | {a + c + b[1:] for a, b in cut if b for c in letters}) & TRADE
            near = {n for n in near if n[0] == low[0] and n != "panel"}  # padel is a sport
            w = max(sorted(near), key=lambda n: zipf_frequency(n, "en")) if near else w
        out.append(w)
    return " ".join(out)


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


@lru_cache
def accents(code):
    """The usual spelling of each plain word, so that the page can show "gorgée" for "gorgee"."""
    out = {}
    for w in top_n_list(code, 50000):
        out.setdefault(plain(w.translate(UMLAUT) if code == "de" else w), w)
    return out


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


GENERIC = BLAND | set("the and for our with studio bar school centre center house place repair rental agency room club maker online local small big best first".split())


def find_words(net, business, language, seed):
    """Start with the words in the business name itself. Then ask the original model for local words several times, and keep the real
    words it suggests most often. Small models sometimes invent words, so each one is checked against a dictionary."""
    own = [w for w in plain(business).split() if len(w) > 2 and w.isalpha() and w not in GENERIC][:2]
    is_local = lambda w: language == "English" or zipf_frequency(w, CODES[language]) > zipf_frequency(w, "en") + .3
    own = [ascii_word(w, CODES[language]) if is_local(w) else translate_word(net, w, language, seed) for w in own]
    ask = (f"Business: {business}. List 5 short {language} words for things you see, use or make there. "
           f"Do not use general words like shop, customer or company. Reply with the {language} words only, separated by commas.")
    with net.disable_adapter():
        lines = write(net, ask, seed, 26, 10)
    lines = [l if l.count(",") < 4 else l.rsplit(",", 1)[0] for l in lines]  # the last word may be cut off
    counts = Counter(w for line in lines for w in dict.fromkeys(ascii_word(w, CODES[language]) for w in re.split(r"[,\n]", line)) if 2 < len(w) < 12)
    words = list(dict.fromkeys(w for w in own if w and len(w) < 12))
    for w, _ in counts.most_common():
        same = any(w.startswith(o[:-1]) or o.startswith(w[:-1]) for o in words)  # libro, libros
        if w in dictionary(CODES[language]) and w not in BLAND and not same:
            words.append(w)
    return words[:4] or [re.sub(r"[^a-z]", "", plain(business))[:12]]


def ascii_word(word, code):
    return re.sub(r"[^a-z]", "", plain(word.lower().translate(UMLAUT) if code == "de" else word))


def translate_word(net, word, language, seed):
    """One English word in the local language, when the original model agrees with itself and the word is in the dictionary."""
    code = CODES[language]
    if code == "en":
        return None
    ask = f'Translate the English word "{word}" into {language}. Reply with one {language} word only.'
    with net.disable_adapter():
        lines = write(net, ask, seed, 9, 6)
    votes = Counter(ascii_word((re.split(r"[\s,.;]+", l.strip()) or [""])[0], code) for l in lines)
    real = [w for w, n in votes.most_common(1) if n >= 3 and 2 < len(w) < 13 and w in dictionary(code)]
    return real[0] if real else None


def translate(net, keywords, language, seed):
    """Returns {form of the word in a name: the word the visitor typed}, with the local form first."""
    code, forms = CODES[language], {}
    for typed in keywords:
        raw = ascii_word(typed, code)
        if len(raw) < 2:
            continue
        local = ascii_word(TRANSLATED.get(plain(typed), {}).get(code, ""), code)
        listed = any(ascii_word(c[code], code) == raw for c in CONCEPTS.values())
        if not local and (listed or zipf_frequency(typed, code) > zipf_frequency(typed, "en") + .3):
            local = raw  # already a word in the local language
        local = local or translate_word(net, typed, language, seed)
        if local:
            forms.setdefault(local, typed)
        forms.setdefault(raw, typed)
    return forms


def uses(name, forms):
    """The visitor's word at the start or the end of a name, if there is one."""
    return next((f for f in sorted(forms, key=len, reverse=True) if name.startswith(f) or name.endswith(f)), None)


def beginnings(words, forms, tone, code, seed):
    """How the names start. When the visitor gave words, most names pair one of them with a word for the business."""
    rng = random.Random(seed)
    style = STYLE.get(tone, {}).get(code, [])
    if not forms:
        return words * 5 + [s + rng.choice(words) for s in rng.sample(style, min(4, len(style)))]
    typed = {ascii_word(t, code) for t in forms.values()}
    starts = []
    for f in forms:
        as_typed = f in typed and code != "en"  # mostly the local form, and a few names with the word exactly as typed
        for w in rng.sample(words, min(2, len(words))) if as_typed and len(forms) > 2 else words:
            if f != w:
                starts += [f + w, w + f]
    return starts + words * 2


def spelled(name, vocab, parts=3):
    """True when the name splits into at most three real words, or an article and a word."""
    if name in vocab:
        return True
    return parts > 1 and any(name[:i] in vocab and spelled(name[i:], vocab, parts - 1) for i in range(1, len(name) - 2))


def rank(answers, words, forms, ends, code):
    """Keep well-formed names once each. Best are names with a word the visitor gave, about the business, in real local words."""
    typed = {ascii_word(t, code) for t in forms.values()}
    foreign = {f for f in forms if f in typed and code != "en" and any(o != f and forms[o] == forms[f] for o in forms)}
    articles = {"le", "la", "l", "il", "lo", "el", "o", "a"}
    local = ({w for w in dictionary(code, 20000) if len(w) > 2} | set(words) | set(forms) | articles) - foreign
    vocab = local | foreign | {w for w in dictionary("en", 20000) if len(w) > 2}
    best = {}
    for order, line in enumerate(l.strip().lower() for a in answers for l in a.splitlines()):
        m = NAME.match(line)
        if m and re.fullmatch(r"(\.(co|com|org|net))?\.[a-z]{2,10}", m[2]):  # no made-up endings such as .hyderabad.in
            name, end = m.groups()
            points = (12 * bool(uses(name, forms)) + 4 * any(w in name for w in words) + 3 * spelled(name, vocab) + 3 * spelled(name, local)
                      + 2 * (end == ends[0]) + (len(name) <= 14))
            if name not in best or best[name][0] < points:
                best[name] = (points, -order, name + end)
    # Pick the best name each time, but mark down names that look like the ones already picked, so that every word gets its turn.
    left, out = sorted(best.values(), reverse=True), []
    while left:
        def value(x):
            name, form = x[2].split(".")[0], uses(x[2].split(".")[0], forms)
            alike = 0
            for o in out:
                other = uses(o.split(".")[0], forms)
                alike += 3 * (o[:4] == name[:4]) + any(w in name and w in o for w in words)
                alike += 2 * (form is not None and form == other) + (form is not None and other is not None and forms[form] == forms[other])
            return x[0] - min(alike, 11), x[1]
        top = max(left, key=value)
        left.remove(top)
        out.append(top[2])
    return out


def top_up(names, count, starts, words, tone, code, ends):
    """Long words can leave too few names that fit. Fill the gap by joining checked words, without the model."""
    style = [s + w for s in STYLE.get(tone, {}).get(code, []) for w in words]
    for stem in dict.fromkeys([*starts, *style]):
        if len(names) >= count:
            break
        if NAME.match(f"- {stem}{ends[0]}") and stem not in {n.split(".")[0] for n in names}:
            names.append(stem + ends[0])
    return names


def request(business, tone, city, keywords, count):
    business = clean(business, 60)
    if not business:
        raise gr.Error("Please describe the business first.")
    keywords = [k for k in (clean(k, 20) for k in re.split(r"[,;]", keywords or "")) if k][:3]
    return business, tone if tone in TONES else "playful", clean(city, 40) or "London", keywords, int(count) if int(count) in (5, 8, 10) else 5


def answer(net, *args):
    *args, seed = args
    business, tone, city, keywords, count = request(*args)
    typed, code = business, CODES[place(city)[2]]
    if not known(business, code):
        business = respell(business, code)
    text, where = message(business, tone, city, keywords, count)
    no = json.dumps({**where, "refused": REFUSAL, "words": [], "names": []})
    if BLOCKED.search(" ".join([typed, business, city, *keywords])):
        return no
    ids, cache, chance = read(net, text)
    if chance < .5:
        return no
    words = known(business, code) or find_words(net, business, where["language"], int(seed))
    forms = translate(net, keywords, where["language"], int(seed))
    starts = beginnings(words, forms, tone, code, int(seed))
    lines = finish(net, ids, cache, starts, int(seed))
    names = top_up(rank(lines, words, forms, where["ends"], code)[:count + 8], count, starts, words, tone, code, where["ends"])
    spelling = {w: accents(code).get(w, w) for w in [*words, *forms]}
    checked = {ascii_word(t[code], code): t[code] for t in [*TRANSLATED.values(), *CONCEPTS.values()]}
    spelling.update({f: checked[f] for f in forms if not checked.get(f, f).isascii()})
    guessed = [f for f, typed in forms.items() if f != ascii_word(typed, code) and f not in checked]  # translated by the model
    return json.dumps({**where, "refused": "", "words": words, "forms": forms, "spelling": spelling, "guessed": guessed,
                       "names": names})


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


def near_words(typed, language, seed):
    """Rarer words close to `typed`, as (local word, English meaning). Uses the checked list, or else the original model."""
    code, key = CODES[language], plain(typed)
    if key in NEAR:
        return [(CONCEPTS[c][code], c) for c in NEAR[key]]
    same = [c for c, langs in CONCEPTS.items() if ascii_word(langs[code], code) == ascii_word(typed, code)]
    if same:  # a word that came from the list: offer its neighbours
        group = next(g for g in NEAR.values() if same[0] in g)
        return [(CONCEPTS[c][code], c) for c in group if c != same[0]]
    # The small model knows English best, so it thinks in English first and translates afterwards.
    with slow.disable_adapter():
        lines = write(slow, f'List 6 short English words that are close in meaning to "{typed}" and would sound nice in a shop name. '
                            "Reply with the words only, separated by commas.", seed, 28, 8)
        lines = [l if l.count(",") < 5 else l.rsplit(",", 1)[0] for l in lines]
        votes = Counter(w for l in lines for w in dict.fromkeys(ascii_word(w, "en") for w in re.split(r"[,\n]", l)))
        english = []
        for w, n in votes.most_common():
            if n > 1 and 2 < len(w) < 11 and w in dictionary("en") and w not in BLAND and not any(w[:4] == o[:4] for o in [*english, key]):
                english.append(w)
        english = english[:5]
        if code == "en" or not english:
            return [(w, w) for w in english]
        lines = write(slow, f"Translate each English word into one {language} word, in the same order: {', '.join(english)}. "
                            f"Reply with the {language} words only, separated by commas.", seed, 36, 8)
    out = []
    for i, w in enumerate(english):
        votes = Counter(p[i].strip(" .").lower() for p in (l.split("\n")[0].split(",") for l in lines) if len(p) >= len(english) - 1 and len(p) > i)
        votes = [(t, n) for t, n in votes.most_common(1) if n >= 4 and " " not in t and ascii_word(t, code) in dictionary(code)]
        if w in CONCEPTS or (votes and votes[0][0] != w):
            out.append((CONCEPTS[w][code] if w in CONCEPTS else votes[0][0], w))
    return out


def ideas(keywords, city, seed):
    """Less common words close to each word the visitor gave. The page then checks how many names with them look free."""
    _, _, city, keywords, _ = request("shop", "playful", city, keywords, 5)
    language = place(city)[2]
    code, out = CODES[language], []
    if BLOCKED.search(" ".join(keywords)):
        return json.dumps([])
    forms = translate(slow, keywords, language, int(seed))
    for typed in keywords:
        mine = [f for f, t in forms.items() if t == typed]
        words = [{"word": ascii_word(w, code), "shown": w, "means": c} for w, c in near_words(typed, language, int(seed)) if not BLOCKED.search(c)]
        words = [w for w in words if 2 < len(w["word"]) < 13 and w["word"] not in forms]
        if mine and words:
            out.append({"typed": typed, "local": mine[0], "words": words})
    return json.dumps(out)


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
    gr.Button("Rarer words").click(ideas, [fields[3], fields[2], fields[5]], out, api_name="ideas", concurrency_limit=1)

demo.queue(max_size=20).launch()
