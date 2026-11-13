import pytest
from pydantic import ValidationError

from jarvis.sleep.speaker_fix_draft import SpeakerFixDraft


def test_a_draft_holds_turn_speaker_and_reason():
    draft = SpeakerFixDraft.model_validate(
        {"turn_id": "T-1", "speaker": "Maya", "reason": "That was me."}
    )
    assert draft.turn_id == "T-1"
    assert draft.speaker == "Maya"
    assert draft.reason == "That was me."


def test_a_draft_without_a_reason_is_rejected():
    with pytest.raises(ValidationError):
        SpeakerFixDraft.model_validate({"turn_id": "T-1", "speaker": "Maya"})
