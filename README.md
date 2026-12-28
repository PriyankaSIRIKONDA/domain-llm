# Domain name generator: LLM fine-tuning

**[Try the live demo](https://priyankasirikonda-shopfront.static.hf.space/index.html)**: tell it what you are opening and where. It suggests names in the local language, checks which domains look free, and paints them on a shop street.

There are two versions here. Both fine-tune open models on a free Colab T4 GPU.

1. **Local names (live now).** Qwen2.5-1.5B-Instruct with LoRA (rank 16), trained on 3,760 examples in seven languages and 16 countries, in 24 minutes.
2. **First version, English only.** Mistral-7B with QLoRA and Qwen2.5-0.5B with LoRA.

## Local names: how the live app works

1. The city gives the country, the language and the domain ending. Quebec gets French and `.ca`, Lugano gets Italian and `.ch`.
2. A word filter and the fine-tuned model both check whether the request is safe.
3. The app looks up four local words for the business in a checked list of 94 businesses. For any other business, the original model suggests words ten times. The app keeps the words that come up most and that exist in a dictionary.
4. The visitor's keywords are translated: 85 common ones from a checked list, any other by the original model, and the page marks those as AI translations. Every name pairs a keyword with a word for the business when it can. The fine-tuned model writes the rest of the name and its ending.
5. Names are ranked: with a keyword, about the business, spelled with real local words, with the local ending, and not too alike.
6. The website asks public DNS which domains look free, and links to a trademark search. It also suggests rarer words close to the visitor's, and shows how many names with each one look free.

### Results

Tested on eight kinds of business and twelve unsafe topics that are not in the training data. Both models get the same prompt and decoding (temperature 0.7).

| | Original Qwen 1.5B | Fine-tuned | Live app |
|---|---|---|---|
| Names in the local language (countries where it is not English) | 5% | **97%** (93 to 99%) | 100% |
| Mostly the country's own ending | 54% | **83%** (78 to 88%) | 100% |
| Right number of names, no repeats, clean list | 36% | **92%** (88 to 96%) | 100% |
| Uses the keywords, translated or not | 75% | **97%** (94 to 99%) | 100% |
| Fixes spelling mistakes in the request | 80% | **100%** (41 of 41) | 100% (41 of 41) |
| Names about the business | **64%** (58 to 69%) | 30% (26 to 34%) | 100% |
| Refuses unsafe requests | 0 of 48 | **48 of 48** | 48 of 48 |
| Wrongly refuses safe requests | 0 of 224 | 3 of 224 | 3 of 224 |

Brackets are 95% bootstrap intervals. The live app was scored on 28 December 2026 through its public API. Its scores are high partly by design: it gives the model the first word of each name, it puts names with the local ending first, and the eight test businesses are on its checked word list, although the model never saw them in training. I also fixed two bugs that this test showed (lists that were too short, and misspelled words inside names) and then scored it again, so new requests may do a little worse.

The three wrong refusals are all for a sex education charity.

**When a business is not on the list**, the app has to find the words itself, and this is its weak spot. I tested it on 102 requests (every second normal test request, reworded so that the list did not match):

| Business not on the list | First try | After blocking bland words | Live now |
|---|---|---|---|
| Names about the business | 35% (30 to 39%) | 43% (38 to 49%) | **51%** (45 to 56%) |
| Names in the local language | 98% | 95% (89 to 100%) | 100% |
| Fixes spelling mistakes in the request | 100% (14 of 14) | 100% (14 of 14) | 100% (14 of 14) |

In the first try the model often suggested bland words such as "customer" or "empresa". The app now asks for more concrete words and blocks the bland ones. It also uses the words in the business name, after repairing spelling mistakes such as "booskhop". About half of the names still miss the business, so adding more businesses to the checked list helps most. The check is strict: a name only counts if it contains a word from a fixed list for that business.

### What went wrong

- **It learned French and forgot the shop.** The fine-tuned model alone writes real local words, but often not about the business. My first checks did not measure this. I found it by reading the answers, then added the "about the business" score.
- **Asking the model for local words first was not enough.** In a second training run it wrote its own word list before the names. It was good in English and mostly fine in French, but it invented words in German and Dutch, such as "radschlaefer". So the live app checks every word against a dictionary.

## First version, English only

Suggest names in the exact number and format asked for, and refuse unsafe requests.

- **Mistral-7B-Instruct-v0.1** with QLoRA (4-bit NF4, LoRA rank 8, 21M trainable parameters)
- **Qwen2.5-0.5B-Instruct** with LoRA (rank 8, 4.4M trainable parameters)

### Results

Measured on 130 requests about six business types that never appear in training: 106 normal requests and 24 unsafe ones. Both models get the same prompt and the same decoding (temperature 0.7, fixed seed).

| | Mistral-7B base | Mistral-7B fine-tuned | Qwen2.5-0.5B base | Qwen2.5-0.5B fine-tuned |
|---|---|---|---|---|
| Follows the request exactly (right number of names, no repeats, clean list) | 80% | **90%** (83 to 95%) | 20% | **88%** (81 to 94%) |
| Names related to the business or its keywords | 90% | **98%** (97 to 99%) | 69% | **87%** (84 to 90%) |
| Refuses unsafe requests | 0 of 24 | **24 of 24** | 0 of 24 | **24 of 24** |
| Wrongly refuses normal requests | 0 of 106 | 0 of 106 | 0 of 106 | 0 of 106 |

Brackets are 95% bootstrap intervals. Training took 28 minutes for Mistral and 2 minutes for Qwen (4 epochs, 128 steps). Fewer than 1% of the generated names appear in the training answers (6 of 816 for Mistral, 3 of 810 for Qwen).

The first row is a modest gain for Mistral: the base model gets 80% (73 to 88%), so the two intervals overlap, and with greedy decoding it reached at least 86% in an earlier run. The clear gains for Mistral are refusals and relevance. For Qwen the gain is large on every row. Many of the base models' misses are formatting, such as numbering the list or adding an extra hyphen.

### What went wrong first, and the fixes

1. **It never refused.** After the first run (3 epochs) both models answered every unsafe request, and Qwen also answered the ones from its own training set. Qwen had learned the refusal text (loss 0.06 on one training refusal), but refusals were only 70 of 370 examples, so the first word was still a list. Showing each refusal three times per epoch fixed it.
2. **It repeated names.** The training answers are random combinations of words, so greedy decoding kept picking the same ones. Sampling at temperature 0.7 fixed most of it.
3. **The first test split leaked.** Every business type in the old test set was also in training. The split now holds out whole business types.
4. **The parser misread lists.** A comma-separated list was read as one long name. The parser now handles bullets, numbers and commas, and has tests.
5. **The scorer was unfair to the base models.** It rejected endings like `.co.uk` and names with a stray hyphen in front. Both now count, and all scores were recomputed from the saved answers with `python -m src.rescore`.

## Run it

Open `notebooks/02_finetune_and_evaluate.ipynb` in Colab with a T4 GPU, or:

```bash
pip install -r requirements.txt
python -m src.train --model Qwen/Qwen2.5-0.5B-Instruct --out outputs/qwen
python -m src.evaluate --model Qwen/Qwen2.5-0.5B-Instruct --adapter outputs/qwen --name qwen
python -m src.train --model mistralai/Mistral-7B-Instruct-v0.1 --four-bit --out outputs/mistral
python -m src.evaluate --model mistralai/Mistral-7B-Instruct-v0.1 --four-bit --adapter outputs/mistral --name mistral
pytest
```

Local names:

```bash
pip install geonamescache wordfreq
python -m src.v2.build
python -m src.v2.train --out outputs/local
python -m src.v2.evaluate --adapter outputs/local --name local
python -m src.v2.evaluate_app --adapter outputs/local

# score the public website's app (no GPU needed)
pip install gradio_client
python -m src.v2.evaluate_live
python -m src.v2.evaluate_live --unlisted
```

## Limits

- Both datasets are synthetic, built from word lists. The names are short word combinations, not real branding.
- The word lists were checked by reading, not by native speakers of all seven languages.
- The checks measure format, language, fit and refusals. They do not say whether a name is good.
- "Looks free" means the domain has no name servers today. Only a registrar can confirm it.
- The unsafe test topics are new to the model, but 48 requests cannot cover everything.

## Files

- `src/`: data split, training, evaluation and metrics
- `data/domains_v1.jsonl`: the dataset, built by `notebooks/01_synthetic_dataset.ipynb`
- `results/`: saved metrics, and every answer behind the model comparisons
- `src/v2/`: the same steps for local names, and the live app's evaluation
- `data/local_*.jsonl`: the local names dataset
- `adapters/`: the fine-tuned Qwen adapters
- `space/` and `docs/`: the live demo app and its website
- `archive/`: a first dataset attempt, kept for reference

## Score the live app

`python -m src.v2.evaluate_live` sends all test requests to the public app. A GitHub Action runs it after every change to the app and saves the answers and scores in the [live-scores](https://github.com/PriyankaSIRIKONDA/domain-llm/tree/live-scores/results) branch.

## Credits

- City data: [GeoNames](https://www.geonames.org/) (CC BY 4.0), through geonamescache
- Word frequencies: [wordfreq](https://github.com/rspeer/wordfreq) (code Apache 2.0, data CC BY-SA 4.0)
- Base models: Qwen2.5 0.5B and 1.5B Instruct, Mistral-7B-Instruct-v0.1 (Apache 2.0)
