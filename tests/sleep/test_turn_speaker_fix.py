from jarvis.sleep.turn_speaker_fix import TurnSpeakerFix


def test_a_fix_names_the_turn_and_both_persons():
    fix = TurnSpeakerFix(turn_id="T-1", from_person_id="PN-L", to_person_id="owner")
    assert fix.model_dump() == {
        "turn_id": "T-1",
        "from_person_id": "PN-L",
        "to_person_id": "owner",
    }
