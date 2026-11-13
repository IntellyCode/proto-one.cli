from jarvis.memory.guest_letters import GuestLetters


def test_letters_follow_first_appearance():
    letters = GuestLetters()
    assert [letters.letter(person_id) for person_id in ("PN-B", "PN-A", "PN-B")] == [
        "A",
        "B",
        "A",
    ]


def test_a_repeated_person_keeps_its_letter():
    letters = GuestLetters()
    assert letters.letter("PN-A") == "A"
    assert letters.letter("PN-A") == "A"


def test_the_twenty_seventh_person_reads_AA():  # noqa: N802
    letters = GuestLetters()
    assigned = [letters.letter(f"PN-{index}") for index in range(27)]
    assert (assigned[0], assigned[25], assigned[26]) == ("A", "Z", "AA")
