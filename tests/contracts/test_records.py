import json

from jarvis.contracts import Place, TurnRecord
from jarvis.contracts.records.playback_cut import words_heard
from tests.contracts.samples import PLACE, TURN_RECORD_V2


def _round_one_json(record, new_fields: set[str]) -> str:
    return json.dumps(record.model_dump(mode="json", exclude=new_fields))


def test_round_one_turn_record_json_takes_the_new_defaults():
    old = _round_one_json(
        TURN_RECORD_V2, {"utterance_id", "raw_text", "corrections", "humour_types"}
    )
    record = TurnRecord.model_validate_json(old)
    assert (record.utterance_id, record.raw_text, record.corrections, record.humour_types) == (
        None,
        None,
        [],
        [],
    )


def test_place_is_current_until_it_is_found_gone():
    record = Place.model_validate(PLACE.model_dump(exclude={"stale_ts"}))
    assert record.stale_ts is None


def test_words_heard_floors_an_unsealed_clause_and_rounds_a_sealed_one():
    assert words_heard(0.95, 6, True) == 5
    assert words_heard(0.95, 1, True) == 0
    assert words_heard(0.95, 6, False) == 6
    assert words_heard(0.5, 4, False) == 2

