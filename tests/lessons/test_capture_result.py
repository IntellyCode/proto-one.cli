import pytest
from pydantic import ValidationError

from jarvis.lessons.capture_result import CaptureResult
from jarvis.sdk.json_reply import JsonReply
from tests.lessons.samples import capture, observation
from tests.sleep.samples import reply


def test_reply_parses_with_absent_optional_fields():
    payload = capture(
        observations=[observation("Stop summarising what you just said.", "T-2")],
        labels=[{"turn_id": "T-1", "rule_id": "M-1", "label": "n/a", "quote": "Two urns."}],
        retractions=[{"rule_id": "M-2", "turn_id": "T-2", "quote": "Forget that."}],
    )
    result = JsonReply.parse(reply(payload)[0].text, CaptureResult)
    [draft] = result.observations
    assert draft.general_rule_text is None
    assert draft.matches_rule_id is None
    assert draft.relation is None
    assert result.labels[0].label == "n/a"
    assert result.retractions[0].rule_id == "M-2"


@pytest.mark.parametrize(
    "payload",
    [
        capture(labels=[{"turn_id": "T-1", "rule_id": "M-1", "label": "ignored", "quote": "x"}]),
        capture(observations=[observation("x", "T-1", polarity="neutral")]),
        capture(observations=[observation("x", "T-1", relation="extends")]),
    ],
)
def test_values_outside_the_vocabulary_are_rejected(payload):
    with pytest.raises(ValidationError):
        CaptureResult.model_validate(payload)
