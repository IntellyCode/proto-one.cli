from jarvis.lexicon.heard_turn import HeardTurn
from tests.memory.samples import turn


def test_raw_reads_the_parakeet_words():
    record = turn("T-1", "C-1", 100.0, "as Jarvis", raw_text="as Jervis")
    assert HeardTurn.raw(record) == "as Jervis"


def test_speaker_returns_the_person_who_spoke_the_turn():
    record = turn("T-1", "C-1", 100.0, "hello", person_id="PN-1")
    assert HeardTurn.speaker(record) == "PN-1"
