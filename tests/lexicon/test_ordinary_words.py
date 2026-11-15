from jarvis.lexicon.ordinary_words import OrdinaryWords


def test_dictionary_words_are_ordinary_in_any_case(ordinary: OrdinaryWords):
    assert ordinary.contains("nation")
    assert ordinary.contains("Nation,")
    assert ordinary.contains("MAXIMUM")


def test_names_and_mishearings_are_outside_the_set(ordinary: OrdinaryWords):
    for word in ("Jarvis", "Jervis", "Klibinov", "Gilboa", "Mukherjee", "Javas"):
        assert not ordinary.contains(word), word
