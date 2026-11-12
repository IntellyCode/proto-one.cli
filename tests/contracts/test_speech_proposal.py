from jarvis.contracts import SpeechProposal
from tests.contracts.samples import SPEECH_PROPOSAL


def test_carries_its_injection():
    assert SPEECH_PROPOSAL.injection.lines == ["[Task]: The research is done."]


def test_round_trips_through_json():
    assert SpeechProposal.model_validate_json(SPEECH_PROPOSAL.model_dump_json()) == SPEECH_PROPOSAL
