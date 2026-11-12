import pytest
from pydantic import ValidationError

from jarvis.lessons.thought_label import ThoughtLabel


def test_a_label_parses_with_its_outcome_target_and_quote():
    label = ThoughtLabel(
        thought_id="R-1", outcome="welcomed", target="content", quote="that was right"
    )
    assert (label.outcome, label.target, label.quote) == (
        "welcomed",
        "content",
        "that was right",
    )


def test_quote_defaults_to_none():
    label = ThoughtLabel(thought_id="R-1", outcome="unclear", target="unclear")
    assert label.quote is None


def test_an_unknown_target_raises():
    with pytest.raises(ValidationError):
        ThoughtLabel(thought_id="R-1", outcome="welcomed", target="tone")
