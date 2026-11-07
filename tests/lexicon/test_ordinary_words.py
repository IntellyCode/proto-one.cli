from jarvis.lexicon.ordinary_words import OrdinaryWords


def test_dictionary_words_are_ordinary_in_any_case(ordinary: OrdinaryWords):
    assert ordinary.contains("nation")
    assert ordinary.contains("Nation,")
    assert ordinary.contains("MAXIMUM")


def test_regular_inflections_are_ordinary(ordinary: OrdinaryWords):
    assert ordinary.contains("jars")
    assert ordinary.contains("jarred")
    assert ordinary.contains("walked")
    assert ordinary.contains("carrying")


def test_whole_word_vocabulary_pieces_are_ordinary(ordinary: OrdinaryWords):
    assert ordinary.contains("Zorblax")
    assert not ordinary.contains("quuxen")


def test_names_and_mishearings_are_outside_the_set(ordinary: OrdinaryWords):
    for word in ("Jarvis", "Jervis", "Klibinov", "Gilboa", "Mukherjee", "Javas"):
        assert not ordinary.contains(word), word
