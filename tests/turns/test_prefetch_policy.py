from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.turns.prefetch_policy import PrefetchPolicy

CONFIG = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").bridge


def test_due_from_four_words():
    policy = PrefetchPolicy(CONFIG)
    assert not policy.due("what is the", 0.0, False)
    assert policy.due("what is the plan", 0.1, False)


def test_restarts_at_most_every_second_while_speaking():
    policy = PrefetchPolicy(CONFIG)
    assert policy.due("what is the plan", 10.0, False)
    assert not policy.due("what is the plan for", 10.9, False)
    assert policy.due("what is the plan for today", 11.0, False)


def test_in_a_pause_every_new_text_is_due_and_a_repeat_is_not():
    policy = PrefetchPolicy(CONFIG)
    assert policy.due("what is the plan", 10.0, False)
    assert policy.due("what is the plan for", 10.3, True)
    assert not policy.due("what is the plan for", 10.6, True)
    assert policy.due("what is the plan for today", 10.9, True)
