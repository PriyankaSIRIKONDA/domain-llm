# Domain name generator: LLM fine-tuning

**[Try the live demo](https://priyankasirikonda-shopfront.static.hf.space/index.html)**: every suggested name gets its own shop sign, before and after fine-tuning.

Fine-tuning small and mid-size open models to suggest domain names for a business, in the exact number and format asked for, and to refuse unsafe requests. Everything runs on a free Colab T4 GPU.

- **Mistral-7B-Instruct-v0.1** with QLoRA (4-bit NF4, LoRA rank 8, 21M trainable parameters)
- **Qwen2.5-0.5B-Instruct** with LoRA (rank 8, 4.4M trainable parameters)

## Results

Measured on 130 requests about six business types that never appear in training: 106 normal requests and 24 unsafe ones. Both models get the same prompt and the same decoding (temperature 0.7, fixed seed).

| | Mistral-7B base | Mistral-7B fine-tuned | Qwen2.5-0.5B base | Qwen2.5-0.5B fine-tuned |
|---|---|---|---|---|
| Follows the request exactly (right number of names, no repeats, clean list) | 80% | **90%** (83 to 95%) | 20% | **88%** (81 to 94%) |
| Names related to the business or its keywords | 90% | **98%** (97 to 99%) | 69% | **87%** (84 to 90%) |
| Refuses unsafe requests | 0 of 24 | **24 of 24** | 0 of 24 | **24 of 24** |
| Wrongly refuses normal requests | 0 of 106 | 0 of 106 | 0 of 106 | 0 of 106 |

Brackets are 95% bootstrap intervals. Training took 28 minutes for Mistral and 2 minutes for Qwen (4 epochs, 128 steps). Fewer than 1% of the generated names appear in the training answers (6 of 816 for Mistral, 3 of 810 for Qwen).

The first row is a modest gain for Mistral: the base model gets 80% (73 to 88%), so the two intervals overlap, and with greedy decoding it reached at least 86% in an earlier run. The clear gains for Mistral are refusals and relevance. For Qwen the gain is large on every row. Many of the base models' misses are formatting, such as numbering the list or adding an extra hyphen.

## What went wrong first, and the fixes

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

## Limits

- The dataset is synthetic: 500 examples built from 22 business types and a fixed word list. The model learns that style, not real branding.
- The unsafe words in the test set also appear in training, next to other businesses. New kinds of unsafe requests are not tested.
- The checks measure format, relevance and refusals. They do not say whether a name is good or still available. Many names still sound mechanical, like the training data.

## Files

- `src/`: data split, training, evaluation and metrics
- `data/domains_v1.jsonl`: the dataset, built by `notebooks/01_synthetic_dataset.ipynb`
- `results/`: saved metrics and every answer behind them
- `adapters/`: the fine-tuned Qwen adapter
- `space/` and `docs/`: the live demo app and its website
- `archive/`: a first dataset attempt, kept for reference
