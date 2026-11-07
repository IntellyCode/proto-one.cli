import pytest
from pydantic import ValidationError

from jarvis.sdk.json_reply import JsonReply
from jarvis.workers.worker_answer import WorkerAnswer

REPLY = (
    "Here is the answer.\n```json\n"
    '{"speech": "The page calls it a preference for known risks.", '
    '"detail": "AmbiguityWiki/wiki/concepts/ambiguity-aversion.md: quote.", '
    '"sources": ["AmbiguityWiki/wiki/concepts/ambiguity-aversion.md"], "confidence": 0.9}\n```'
)


def test_fenced_reply_parses_into_an_answer():
    answer = JsonReply.parse(REPLY, WorkerAnswer)
    assert answer.speech == "The page calls it a preference for known risks."
    assert answer.sources == ["AmbiguityWiki/wiki/concepts/ambiguity-aversion.md"]
    assert answer.confidence == 0.9


def test_reply_without_speech_fails_validation():
    with pytest.raises(ValidationError):
        JsonReply.parse('{"detail": "d", "sources": [], "confidence": 0.5}', WorkerAnswer)
