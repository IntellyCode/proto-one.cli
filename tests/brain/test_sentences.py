import re

from jarvis.brain.sentences import Sentences

KNIGHT = (
    "Knightian uncertainty, from Frank Knight's Risk, Uncertainty and Profit in 1921, means you "
    "cannot even assign reliable probabilities."
)


def streamed(text: str) -> list[str]:
    return re.findall(r"\s*\S+", text)


def test_a_sentence_closes_after_its_end_mark_and_whitespace():
    subject = Sentences()
    assert subject.feed("First one. Second") == ["First one. "]
    assert subject.flush() == ["Second"]


def test_a_newline_closes_a_sentence():
    subject = Sentences()
    assert subject.feed("First one\nSecond") == ["First one\n"]
    assert subject.flush() == ["Second"]


def test_decimals_and_abbreviations_stay_inside_their_sentence():
    """Old `test_keeps_decimals_and_abbreviations_intact` kept "3.2" and "e.g." whole.

    This test asserts the same streamed reply through `Sentences`.
    """
    subject = Sentences()
    assert subject.feed("It grew 3.") == []
    assert subject.feed("2 percent, e.g. in May. Done") == [
        "It grew 3.2 percent, e.g. in May. "
    ]
    assert subject.flush() == ["Done"]


def test_an_empty_string_returns_no_sentence():
    subject = Sentences()
    assert subject.feed("") == []
    assert subject.flush() == []


def test_sentence_marks_close_a_sentence():
    """Old `test_closes_at_sentence_punctuation` closed at `.`, `!` and `?`.

    This test asserts the same marks close a sentence; the old `;` and `:` clause ends belong to
    `ClauseSplitter` (D-055).
    """
    subject = Sentences()
    assert subject.feed("Hello there. How are") == ["Hello there. "]
    assert subject.feed(" you? Fine") == ["How are you? "]
    assert subject.feed("! Ok") == ["Fine! "]
    assert subject.flush() == ["Ok"]


def test_a_title_in_the_first_sentence_keeps_its_commas():
    """Old `test_title_in_first_sentence_stays_whole` kept the title whole.

    This test asserts "Frank Knight's Risk, Uncertainty and Profit" stays one unit; the clause
    boundary after "1921," belonged to the first-clause comma rule (D-055).
    """
    subject = Sentences()
    for word in streamed(KNIGHT):
        assert subject.feed(word) == []
    assert subject.flush() == [KNIGHT]


def test_a_title_in_a_later_sentence_keeps_its_commas():
    """Old `test_title_in_later_sentence_stays_whole` kept the title whole.

    This test asserts the title lands in its own sentence, its commas intact.
    """
    subject = Sentences()
    assert subject.feed("That is the classic case. " + KNIGHT) == ["That is the classic case. "]
    assert subject.flush() == [KNIGHT]


def test_capitalised_names_keep_their_commas():
    """Old `test_capitalised_names_stay_whole` kept "Smith, Jones and Brown" one clause.

    This test asserts the list stays one sentence.
    """
    subject = Sentences()
    text = "I sent the draft to the referees Smith, Jones and Brown today."
    assert subject.feed(text) == []
    assert subject.flush() == [text]


def test_a_later_sentence_keeps_its_commas():
    """Old `test_later_clauses_keep_their_commas` kept a comma inside its later clause.

    This test asserts the comma stays inside its sentence.
    """
    subject = Sentences()
    assert subject.feed("Fine. The answer may already have reached you, so I will check it.") == [
        "Fine. "
    ]
    assert subject.flush() == ["The answer may already have reached you, so I will check it."]
