import pytest
from pydantic import ValidationError

from jarvis.contracts import SpeechProposal
from tests.contracts.samples import SPEECH_PROPOSAL


def test_accepts_text_only():
    assert SPEECH_PROPOSAL.text == "The research is done."


def test_accepts_instruction_only():
    data = {**SPEECH_PROPOSAL.model_dump(), "instruction": "Say the task failed.", "text": None}
    assert SpeechProposal(**data).instruction == "Say the task failed."


def test_rejects_both_instruction_and_text():
    data = {**SPEECH_PROPOSAL.model_dump(), "instruction": "Say it."}
    with pytest.raises(ValidationError, match="exactly one"):
        SpeechProposal(**data)


def test_rejects_neither_instruction_nor_text():
    data = {**SPEECH_PROPOSAL.model_dump(), "text": None}
    with pytest.raises(ValidationError, match="exactly one"):
        SpeechProposal(**data)
