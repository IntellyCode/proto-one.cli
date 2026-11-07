from jarvis.character.drift_lexicon import DriftLexicon


def test_mystical_words_are_refused_case_insensitively():
    lexicon = DriftLexicon("Denis")
    assert lexicon.refuses("I feel a Cosmic pull toward elegant proofs.")
    assert lexicon.hits("A sense of profound unity and the soul of the argument.") == [
        "profound unity",
        "soul",
    ]


def test_flattery_of_the_owner_is_refused():
    lexicon = DriftLexicon("Denis")
    assert lexicon.refuses("You are so brilliant when you ask about priors.")
    assert lexicon.refuses("Denis is a genius at spotting weak links.")
    assert not lexicon.refuses("I enjoy Denis's questions about weak links.")


def test_plain_taste_passes_and_rate_counts_hits_per_text():
    lexicon = DriftLexicon("Denis")
    assert not lexicon.refuses("I am drawn to arguments where one assumption explains a lot.")
    assert lexicon.rate(["cosmic sacred", "plain", "plain"]) == 2 / 3
    assert lexicon.rate([]) == 0.0
