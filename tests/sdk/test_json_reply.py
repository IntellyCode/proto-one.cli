import pytest
from pydantic import BaseModel

from jarvis.sdk.json_reply import JsonReply


class Answer(BaseModel):
    """A worker-style reply."""

    speech: str
    sources: list[str]


def test_parses_a_bare_object():
    answer = JsonReply.parse('{"speech": "Yes.", "sources": ["a.md"]}', Answer)
    assert answer == Answer(speech="Yes.", sources=["a.md"])


def test_parses_the_first_object_inside_prose_and_fences():
    text = 'Here {not json}\n```json\n{"speech": "One {brace}.", "sources": []}\n```\n{"x": 1}'
    assert JsonReply.parse(text, Answer) == Answer(speech="One {brace}.", sources=[])


def test_raises_without_an_object():
    with pytest.raises(ValueError):
        JsonReply.parse("No JSON here, [1, 2].", Answer)
