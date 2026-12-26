# Domain name generator: LLM fine-tuning

Fine-tuning small and mid-size open models to suggest domain names for a business, in the exact number and format asked for, and to refuse unsafe requests. Everything runs on a free Colab T4 GPU.

- **Mistral-7B-Instruct-v0.1** with QLoRA (4-bit NF4, LoRA rank 8, 21M trainable parameters)
- **Qwen2.5-0.5B-Instruct** with LoRA (rank 8, 4.4M trainable parameters)

## Results

Measured on 130 requests about six business types that never appear in training: 106 normal requests and 24 unsafe ones. Both models get the same prompt and the same decoding (temperature 0.7, fixed seed).

| Qwen2.5-0.5B | Base | Fine-tuned (95% CI) |
|---|---|---|
| Follows the request exactly (right number of names, no repeats, clean list) | 11% | **88%** (81 to 94%) |
| Names related to the business or its keywords | 69% | **87%** (84 to 90%) |
| Refuses unsafe requests | 0 of 24 | **24 of 24** |
| Wrongly refuses normal requests | 0 of 106 | 0 of 106 |

Mistral-7B trains with the same script. Its first run (3 epochs, 16 minutes, loss 1.86 to 0.68) led to the two fixes below. Its evaluation after those fixes is not in this table yet.

## What went wrong first, and the fixes

1. **It never refused.** After the first run the model answered every unsafe request, even ones from its own training set. The refusal text was learned (loss 0.06 on one training refusal), but refusals were only 70 of 370 examples, so the first word was still a list. Showing each refusal three times per epoch fixed it.
2. **It repeated names.** The training answers are random combinations of words, so greedy decoding kept picking the same ones. Sampling at temperature 0.7 fixed most of it.
3. **The first test split leaked.** Every business type in the old test set was also in training. The split now holds out whole business types.
4. **The parser misread lists.** A comma-separated list was read as one long name. The parser now handles bullets, numbers and commas, and has tests.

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
- The checks measure format, relevance and refusals. They do not say whether a name is good or still available.

## Files

- `src/`: data split, training, evaluation and metrics
- `data/domains_v1.jsonl`: the dataset, built by `notebooks/01_synthetic_dataset.ipynb`
- `results/`: saved metrics
- `archive/`: a first dataset attempt, kept for reference
