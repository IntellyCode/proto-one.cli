from typing import get_args

from jarvis.contracts import ThoughtOutcome, ThoughtTarget


def test_thought_learning_literals_are_exported():
    assert get_args(ThoughtOutcome) == ("welcomed", "taken_up", "waved_off", "rejected", "unclear")
    assert get_args(ThoughtTarget) == (
        "content",
        "relevance",
        "timing",
        "wording",
        "fidelity",
        "unclear",
    )
