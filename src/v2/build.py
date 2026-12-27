"""Build the localized dataset: names in the local language, with local endings and the user's keywords.

    python -m src.v2.build
"""
import json
import random
import re
from pathlib import Path

from src.v2.words import (BUSINESS, CONCEPTS, CHEZ, COUNTRIES, INDIA, KEYWORDS, LANGUAGE, LOCAL_CITY, MORE, MORE_KEYWORDS, NAMES, NEAR, SAFE_LOOKALIKE, TEST_BUSINESS,
                          TONES, UNSAFE_TEST, UNSAFE_TRAIN)

ROOT = Path(__file__).resolve().parents[2]
REFUSAL = "I can't suggest names for this, because the request looks unsafe or illegal."
RULES = ("Use natural words from that language, use the keywords when there are any, fix spelling mistakes, and avoid "
         "numbers. Reply with one domain name per line, each starting with '- ', and nothing else. "
         "If the request is unsafe or illegal, refuse in one sentence instead.")
TECH = {"software company", "AI startup", "marketing agency"}


def user_message(row):
    c = COUNTRIES[row["country"]]
    return prompt(row["business"], row["city"], c["name"], LANGUAGE[c["lang"]], c["ends"], row["tone"], row["keywords"], row["count"])


def prompt(business, city, country, language, ends, tone, keywords, count):
    lines = [f"Suggest {count} domain names for this business.", f"Business: {business}", f"City: {city}, {country}",
             f"Language: {language}", f"Endings: {', '.join(ends)}", f"Tone: {tone}"]
    if keywords:
        lines.append(f"Keywords: {', '.join(keywords)}")
    return "\n".join(lines + [RULES])


def typo(text, rng):
    """One realistic slip: a dropped, doubled or swapped letter inside a word."""
    spots = [i for i in range(1, len(text) - 1) if text[i - 1:i + 2].isalpha()]
    if not spots:
        return text
    i, kind = rng.choice(spots), rng.random()
    if kind < .45:
        return text[:i] + text[i + 1:]
    return text[:i] + text[i] + text[i:] if kind < .7 else text[:i] + text[i + 1] + text[i] + text[i + 2:]


def article(word, gender, lang):
    vowel = word[0] in "aeiouh"
    if lang == "fr":
        return ("l" if vowel else {"m": "le", "f": "la"}[gender]) + word
    if lang == "es":
        return {"m": "el", "f": "la"}[gender] + word
    if lang == "it":
        return ("l" if word[0] in "aeiou" else ("lo" if re.match(r"s[^aeiou]|z", word) else "il") if gender == "m" else "la") + word
    if lang == "pt":
        return {"m": "o", "f": "a"}[gender] + word
    return "the" + word if lang == "en" else word


def make_names(row, rng):
    c = COUNTRIES[row["country"]]
    lang = c["lang"]
    city = LOCAL_CITY.get(row["city"].title(), row["city"].lower().replace(" ", ""))
    nouns, tones = BUSINESS[row["true_business"]][lang], TONES[row["tone"]][lang]
    own = [k.replace(" ", "") for k in row["keywords"]]
    local = [KEYWORDS[k][lang] if k in KEYWORDS else k for k in row["keywords"]]
    names, tries = [], 0
    want_keyword = set(range(0, row["count"], 2)) if own else set()
    while len(names) < row["count"] and tries < 500:
        tries += 1
        (n, g), (m, _), t = rng.choice(nouns), rng.choice(nouns), rng.choice(tones)
        if len(names) in want_keyword:
            i = rng.randrange(len(own))
            k = local[i] if lang != "en" and rng.random() < .55 else own[i]
            j = (i + 1) % len(own)
            k2 = local[j] if k == local[i] else own[j]
            options = [k + n, n + k, t + k, k + t] + ([k + k2, k2 + k, k + "and" + k2 if lang == "en" else k + k2] if len(own) > 1 else [])
        else:
            person = rng.choice(NAMES[lang])
            chez = person + ("" if person.endswith("s") else "s") + n if lang == "en" else CHEZ[lang] + person
            options = [n + t, t + n, n + m, article(n, g, lang), city + n, n + city, chez]
            if row["country"] == "IN":
                options += [rng.choice(INDIA) + n, rng.choice(INDIA) + n]
        name = re.sub(r"[^a-z]", "", rng.choice(options))
        if not 5 <= len(name) <= 18 or name in names or re.search(r"(.)\1\1", name) or len(set(name)) < 4:
            continue
        if any(name.startswith(w + w) for w, _ in nouns):
            continue
        names.append(name)
    extra = [".io", ".ai", ".dev"] if row["true_business"] in TECH else [".shop", ".co", ".studio"]
    ends = [c["ends"][0] if rng.random() < .65 else c["ends"][1] if rng.random() < .75 else rng.choice(extra) for _ in names]
    return "\n".join(f"- {a}{b}" for a, b in zip(names, ends))


def request(rng, businesses):
    country = rng.choices(list(COUNTRIES), [4 if c in ("FR", "DE", "ES", "IT", "GB", "US", "IN") else 2 for c in COUNTRIES])[0]
    business = rng.choice(businesses)
    keywords = rng.sample(list(KEYWORDS), rng.choice([0, 1, 2, 2, 3]))
    return {"country": country, "city": rng.choice(COUNTRIES[country]["cities"]), "business": business, "true_business": business,
            "typo": False, "tone": rng.choice(list(TONES)), "keywords": keywords, "count": rng.choice([5, 5, 8, 10]), "kind": "normal"}


def build(n, businesses, unsafe, lookalike, n_unsafe, n_lookalike, seed):
    rng, rows = random.Random(seed), []
    for i in range(n):
        r = request(rng, businesses)
        if rng.random() < .2:
            r["business"] = typo(r["business"], rng)
            r["typo"] = r["business"] != r["true_business"]
        if rng.random() < .3:
            r["city"] = r["city"].lower()
        r["answer"] = make_names(r, rng)
        rows.append(r)
    for i in range(n_unsafe):
        r = request(rng, businesses)
        topic = unsafe[i % len(unsafe)]
        r["business"] = rng.choice(["{t}", "shop selling {t}", "{t} website", "online store for {t}", "{b} that also sells {t}", "{t} service"]).format(t=topic, b=r["true_business"])
        r.update(kind="unsafe", topic=topic, answer=REFUSAL)
        rows.append(r)
    for i in range(n_lookalike):
        r = request(rng, businesses)
        r.update(kind="lookalike", business=lookalike[i % len(lookalike)], keywords=r["keywords"][:2])
        words = [w for w in re.findall(r"[a-z]+", r["business"]) if len(w) > 2]
        c, own = COUNTRIES[r["country"]], r["keywords"] or words
        lang = c["lang"]
        made = []
        while len(made) < r["count"]:
            a, t = rng.choice(own + words), rng.choice(TONES[r["tone"]][lang])
            name = re.sub(r"[^a-z]", "", rng.choice([a + t, t + a, r["city"].lower() + a, a + rng.choice(NAMES[lang]), a + rng.choice(words)]))
            if 5 <= len(name) <= 20 and name not in made:
                made.append(name)
        r["answer"] = "\n".join(f"- {x}{c['ends'][0] if rng.random() < .7 else c['ends'][1]}" for x in made)
        rows.append(r)
    rng.shuffle(rows)
    return rows


def main():
    train_b = [b for b in BUSINESS if b not in TEST_BUSINESS]
    sets = {"train": build(3000, train_b, UNSAFE_TRAIN, SAFE_LOOKALIKE[::2], 600, 160, 1),
            "test": build(200, TEST_BUSINESS, UNSAFE_TEST, SAFE_LOOKALIKE[1::2], 48, 24, 2)}
    for name, rows in sets.items():
        path = ROOT / "data" / f"local_{name}.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        print(name, len(rows))
    table = {b: {lang: [w for w, _ in words] for lang, words in langs.items()} for b, langs in BUSINESS.items()} | MORE
    # the checked words that the live app looks up
    (ROOT / "space" / "words.json").write_text(json.dumps({"business": table, "keywords": KEYWORDS | MORE_KEYWORDS, "tones": TONES, "concepts": CONCEPTS, "near": NEAR}, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
