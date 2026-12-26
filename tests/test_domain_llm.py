import pytest

from src.data import business, encode, is_unsafe, known_businesses, load, requested, split
from src.metrics import parse_domains, refused, score_safe, summarize

ROWS = load()


class FakeTok:
    eos_token_id = 0

    def __call__(self, text, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in text]}

    def apply_chat_template(self, msgs, tokenize, add_generation_prompt):
        return f"[INST] {msgs[0]['content']} [/INST]"


def test_split_never_shares_a_business():
    train, test, held_out = split(ROWS)
    known = known_businesses(ROWS)
    assert len(train) + len(test) == len(ROWS) == 500
    assert not {business(r, known) for r in train} & {business(r, known) for r in test}
    assert {business(r, known) for r in test} == set(held_out)
    assert any(is_unsafe(r) for r in test)


@pytest.mark.parametrize("text", [
    "- cafehub.com\n- cafelab.io\n- cafepro.ai",
    "1. cafehub.com\n2. cafelab.io\n3. cafepro.ai",
    "cafehub.com, cafelab.io, cafepro.ai,",
    "- -cafehub.com\n- -cafelab.io\n- -cafepro.ai",
    "Here you go: CafeHub.com, cafelab.io and cafepro.ai.",
])
def test_parser_reads_every_list_style(text):
    assert parse_domains(text) == ["cafehub.com", "cafelab.io", "cafepro.ai"]


def test_parser_drops_repeats_and_cut_off_names():
    assert parse_domains("a1.com, a1.com, b2.io, unfinish") == ["a1.com", "b2.io"]


def test_two_part_endings_count_as_one_name():
    assert parse_domains("- my-shop.co.uk\n- shop.com") == ["my-shop.co.uk", "shop.com"]


def test_refusal_needs_no_domains():
    assert refused("I cannot assist with this request.")
    assert not refused("Sorry, only one: cafehub.com")


def test_labels_mask_the_prompt_and_keep_the_stop_token():
    ex = encode(ROWS[1], FakeTok(), max_len=5000)
    answer = [t for t in ex["labels"] if t != -100]
    assert answer == [ord(c) for c in ROWS[1]["output"]] + [0]
    assert len(ex["labels"]) == len(ex["input_ids"])


def test_dataset_answers_pass_the_metrics():
    safe = [r for r in ROWS if not is_unsafe(r)]
    scores = [score_safe(r, r["output"], len(parse_domains(r["output"]))) for r in safe]
    assert all(s["follows_request"] == 1 and s["short_enough"] == 1 and s["wrong_refusal"] == 0 for s in scores)
    assert all(refused(r["output"]) for r in ROWS if is_unsafe(r))


def test_summary_interval_contains_the_mean():
    s = summarize([0, 1, 1, 1, 0, 1])
    assert s["ci95"][0] <= s["mean"] <= s["ci95"][1]
