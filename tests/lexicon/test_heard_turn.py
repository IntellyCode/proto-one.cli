from jarvis.lexicon.heard_turn import HeardTurn
from jarvis.memory.person_store import OWNER
from tests.memory.samples import turn


def test_raw_reads_the_parakeet_words():
    record = turn("T-1", "C-1", 100.0, "as Jarvis", raw_text="as Jervis")
    assert HeardTurn.raw(record) == "as Jervis"


def test_raw_reads_the_text_of_a_turn_without_parakeet_words():
    record = turn("T-1", "C-1", 100.0, "as Jarvis")
    assert HeardTurn.raw(record) == "as Jarvis"


def test_speaker_returns_the_person_who_spoke_the_turn():
    record = turn("T-1", "C-1", 100.0, "hello", person_id="PN-1")
    assert HeardTurn.speaker(record) == "PN-1"


def test_speaker_of_a_turn_without_a_person_is_the_owner():
    record = turn("T-1", "C-1", 100.0, "hello")
    assert HeardTurn.speaker(record) == OWNER
