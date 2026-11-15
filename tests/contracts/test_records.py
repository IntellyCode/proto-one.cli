import json

from jarvis.contracts import (
    AppraisalDraft,
    Place,
    PlaybackCut,
    TurnRecord,
)
from jarvis.contracts.records.playback_cut import words_heard
from tests.character.samples import draft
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


def test_heard_words_takes_the_played_share_of_the_clause():
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="we meet at seven tonight",
        fraction_played=0.6,
        spoken_prefix="we meet at",
    )
    assert cut.heard_words == "we meet at"


def test_heard_words_of_an_unsealed_clause_leave_the_last_word():
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="one two three four five six",
        fraction_played=0.95,
        spoken_prefix="one two three four five",
        unsealed=True,
    )
    assert cut.heard_words == "one two three four five"


def test_heard_words_of_a_sealed_clause_round_the_played_share():
    cut = PlaybackCut(
        utterance_id="U-1",
        clause_index=0,
        clause_text="one two three four five six",
        fraction_played=0.95,
        spoken_prefix="one two three four five six",
    )
    assert cut.heard_words == "one two three four five six"


def test_words_heard_floors_an_unsealed_clause_and_rounds_a_sealed_one():
    assert words_heard(0.95, 6, True) == 5
    assert words_heard(0.95, 1, True) == 0
    assert words_heard(0.95, 6, False) == 6
    assert words_heard(0.5, 4, False) == 2


def test_an_appraisal_draft_holds_the_owner_agency_as_the_stored_value():
    complete = draft("T-1")
    owner = AppraisalDraft.model_validate({**complete, "agency": "owner"})
    assert owner.agency == "denis"
    author = AppraisalDraft.model_validate({**complete, "agency": "author"})
    assert author.agency == "author"
