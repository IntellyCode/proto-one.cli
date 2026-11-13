from jarvis.contracts import Person
from jarvis.people.display import display


def test_a_named_person_reads_by_name():
    person = Person(
        person_id="PN-1", name="Varga", guest_number=1, created_ts=1.0, last_spoken_ts=None
    )
    assert display(person) == "Varga"


def test_a_guest_reads_guest_and_number():
    person = Person(
        person_id="PN-1", name=None, guest_number=2, created_ts=1.0, last_spoken_ts=None
    )
    assert display(person) == "Guest 2"


def test_a_person_without_name_or_number_reads_the_owner_label():
    person = Person(
        person_id="owner", name=None, guest_number=None, created_ts=1.0, last_spoken_ts=None
    )
    assert display(person) == "the owner"
