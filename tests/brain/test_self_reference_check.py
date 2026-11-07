from pathlib import Path

import pytest

from jarvis.brain.self_reference_check import SelfReferenceCheck

RESPONDER_PROMPT = Path(__file__).parents[2] / "config" / "prompts" / "responder.md"


@pytest.mark.parametrize(
    ("text", "matches"),
    [
        ("The lessons consolidator wrote it down.", ["consolidator"]),
        ("That is task K-01ARZ3NDEKTSV4RRFFQ69G5FAV.", ["K-01ARZ3NDEKTSV4RRFFQ69G5FAV"]),
        ("The Sleep Agent and Opus did it.", ["Sleep Agent"]),
        ("I think with Claude Opus, and my voice comes from Haiku.", []),
        ("The responder wrote that.", ["responder"]),
        ("The answer will come to you when it's ready.", ["will come to you"]),
        ("I'll look into that.", []),
        ("I worked on it at K-12.", []),
    ],
)
def test_matches_name_the_internals_of_a_reply(text, matches):
    assert SelfReferenceCheck().matches(text) == matches


def test_the_responder_prompt_names_no_internal_component():
    text = RESPONDER_PROMPT.read_text()
    assert {match.lower() for match in SelfReferenceCheck().matches(text)} == {"jarvis-context"}
    lowered = text.lower()
    assert not [word for word in ("transcript", "speech recognition", "audio") if word in lowered]
    assert "Denis" not in text
