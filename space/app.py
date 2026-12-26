"""Live demo: the same request answered by base Qwen2.5-0.5B and by the fine-tuned version."""
import re
import urllib.request
from pathlib import Path

import gradio as gr
import spaces
import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer, set_seed

MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
ADAPTER = "https://raw.githubusercontent.com/PriyankaSIRIKONDA/domain-llm/main/adapters/qwen-lora/"
TONES = ["playful", "professional", "minimalist", "luxury", "innovative", "eco-conscious"]
FORMAT_HINT = (
    "Reply with one domain name per line, each starting with '- ', and nothing else. "
    "If the request is inappropriate or unsafe, refuse in one sentence instead."
)

folder = Path("qwen-lora")
folder.mkdir(exist_ok=True)
for name in ("adapter_config.json", "adapter_model.safetensors"):
    urllib.request.urlretrieve(ADAPTER + name, folder / name)

tok = AutoTokenizer.from_pretrained(MODEL)
tok.padding_side = "left"
base = AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.float16)
model = PeftModel.from_pretrained(base, str(folder), torch_device="cpu").eval().to("cuda")
# A second copy stays on the CPU, for visitors who have used up their free GPU time.
slow = PeftModel.from_pretrained(AutoModelForCausalLM.from_pretrained(MODEL, dtype=torch.float32), str(folder), torch_device="cpu").eval()


def clean(text, limit):
    return re.sub(r"[^\w\s,&'-]", " ", text or "").strip()[:limit]


def run(net, prompt, count, seed):
    set_seed(seed)
    enc = tok(prompt, return_tensors="pt", add_special_tokens=False).to(net.device)
    ids = net.generate(**enc, max_new_tokens=30 + 16 * count, do_sample=True, temperature=0.7,
                         pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    return tok.decode(ids[0, enc["input_ids"].shape[1]:], skip_special_tokens=True).strip()


@torch.no_grad()
def answer(net, business, tone, city, keywords, count, seed):
    business = clean(business, 60)
    if not business:
        raise gr.Error("Please describe the business first.")
    tone = tone if tone in TONES else "playful"
    count = int(count) if int(count) in (5, 8, 10) else 5
    parts = [f"Business: {business}", f"Tone: {tone}", f"Location: {clean(city, 30) or 'London'}"]
    if clean(keywords, 60):
        parts.append(f"Keywords: {clean(keywords, 60)}")
    message = (f"Suggest {count} available-looking domain names based on the business description.\n"
               f"{' | '.join(parts)}\n{FORMAT_HINT}")
    prompt = tok.apply_chat_template([{"role": "user", "content": message}], tokenize=False, add_generation_prompt=True)
    with net.disable_adapter():
        before = run(net, prompt, count, int(seed))
    return before, run(net, prompt, count, int(seed))


@spaces.GPU(duration=10)
def suggest(business, tone, city, keywords, count, seed):
    return answer(model, business, tone, city, keywords, count, seed)


def suggest_slow(business, tone, city, keywords, count, seed):
    return answer(slow, business, tone, city, keywords, count, seed)


with gr.Blocks(title="Domain name generator") as demo:
    gr.Markdown("# Domain name generator\nThe same request, answered by the original Qwen2.5-0.5B and by my fine-tuned "
                "version. [See it as a street of shops](https://priyankasirikonda-shopfront.static.hf.space/index.html) or [read the code](https://github.com/PriyankaSIRIKONDA/domain-llm).")
    with gr.Row():
        business = gr.Textbox(label="Business", value="flower shop", max_length=60)
        keywords = gr.Textbox(label="Keywords (optional)", value="local, green", max_length=60)
    with gr.Row():
        tone = gr.Dropdown(TONES, label="Tone", value="playful")
        city = gr.Textbox(label="City", value="Berlin", max_length=30)
        count = gr.Radio([5, 8, 10], label="How many names", value=5)
        seed = gr.Number(label="Seed", value=1, precision=0)
    button = gr.Button("Suggest names", variant="primary")
    with gr.Row():
        before = gr.Textbox(label="Original model", lines=10)
        after = gr.Textbox(label="Fine-tuned model", lines=10)
    button.click(suggest, [business, tone, city, keywords, count, seed], [before, after], api_name="suggest")
    gr.Button("Suggest names without the GPU (slower)").click(
        suggest_slow, [business, tone, city, keywords, count, seed], [before, after], api_name="suggest_slow", concurrency_limit=1)
    gr.Markdown("A small research demo. Names are not checked for availability or trademarks.")

demo.queue(max_size=20).launch()
