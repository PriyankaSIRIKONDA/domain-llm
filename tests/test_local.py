import json
import random

from src.v2.build import ROOT, prompt, typo
from src.v2.score import names, refused, score
from src.v2.words import TEST_BUSINESS, UNSAFE_TEST

TRAIN, TEST = ([json.loads(l) for l in open(ROOT / "data" / f"local_{n}.jsonl", encoding="utf-8")] for n in ("train", "test"))


def test_test_set_is_new_to_the_model():
    assert not {r["true_business"] for r in TRAIN} & set(TEST_BUSINESS)
    assert not any(t in r["business"] for r in TRAIN for t in UNSAFE_TEST)


def test_training_answers_pass_every_check():
    s = score(TRAIN, [r["answer"] for r in TRAIN])
    assert all(s[k]["mean"] == 1 for k in ("follows_request", "uses_keywords", "fixes_typo", "refuses_unsafe"))
    assert s["wrong_refusal"]["mean"] == 0 and s["local_language"]["mean"] > .98


def test_typo_changes_one_word_only():
    rng = random.Random(0)
    for _ in range(200):
        assert abs(len(typo("coffee shop", rng)) - 11) <= 1


def test_two_part_endings():
    assert names("- cafemoka.co.uk") == [("cafemoka", ".co.uk")] and refused("I can't help with that.")
