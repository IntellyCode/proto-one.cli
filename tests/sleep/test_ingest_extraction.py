import pytest
from pydantic import ValidationError

from jarvis.sdk.json_reply import JsonReply
from jarvis.sleep.ingest_extraction import IngestExtraction
from tests.sleep.samples import extraction, fact, reply


def test_fenced_reply_parses_into_drafts():
    payload = extraction(
        facts=[fact("Denis lives in Berlin")],
        stances=[
            {
                "topic": "ambiguity premia",
                "text": "Ambiguity premia widen in crises.",
                "confidence": 0.6,
                "evidence_refs": ["T-1"],
                "source_turn_ids": ["T-1"],
            }
        ],
        escalate=[{"question": "Which reading holds?", "reason": "two stances conflict"}],
    )
    parsed = JsonReply.parse(reply(payload)[0].text, IngestExtraction)
    assert parsed.episode.importance == 4
    assert parsed.facts[0].text == "Denis lives in Berlin"
    assert parsed.stances[0].evidence_refs == ["T-1"]
    assert parsed.escalate[0].reason == "two stances conflict"


def test_reply_without_episode_is_rejected():
    payload = extraction()
    del payload["episode"]
    with pytest.raises(ValidationError):
        IngestExtraction.model_validate(payload)


def test_a_reply_without_speaker_corrections_parses():
    parsed = JsonReply.parse(reply(extraction())[0].text, IngestExtraction)
    assert parsed.speaker_corrections == []
