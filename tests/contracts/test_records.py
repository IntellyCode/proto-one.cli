import json

from jarvis.contracts import Place, TurnRecord
from tests.contracts.samples import PLACE, TURN_RECORD_V2


def _round_one_json(record, new_fields: set[str]) -> str:
    return json.dumps(record.model_dump(mode="json", exclude=new_fields))


def test_round_one_turn_record_json_takes_the_new_defaults():
    old = _round_one_json(TURN_RECORD_V2, {"utterance_id", "raw_text", "corrections"})
    record = TurnRecord.model_validate_json(old)
    assert (record.utterance_id, record.raw_text, record.corrections) == (None, None, [])


def test_place_is_current_until_it_is_found_gone():
    record = Place.model_validate(PLACE.model_dump(exclude={"stale_ts"}))
    assert record.stale_ts is None
