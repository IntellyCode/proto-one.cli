from pathlib import Path

import pytest

from jarvis.config import JarvisConfig
from jarvis.turns.token_classifier import TokenClassifier
from tests.turns.fakes import tokens

DEFAULTS = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I would like to know the answers and", "conjunction"),
        ("the answer is, um,", "filler"),
        ("the answer is, um.", "filler"),
        ("I was thinking of", "preposition"),
        ("How are you doing?", "question"),
        ("Do you want to?", "question"),
        ("Hi there.", "period"),
        ("That is great!", "period"),
        ("the second one", "other"),
        ("", "other"),
    ],
)
def test_last_word_class(text: str, expected: str):
    classifier = TokenClassifier(DEFAULTS.turns.eot.hold_words)
    assert classifier.classify(tokens(text, 10.0)) == expected


def test_sub_word_tokens_join_into_the_last_word():
    pieces = tokens("I mean the", 10.0)
    pieces[-1] = pieces[-1].model_copy(update={"text": " the"})
    pieces.append(pieces[-1].model_copy(update={"text": "rapy"}))
    classifier = TokenClassifier(DEFAULTS.turns.eot.hold_words)
    assert TokenClassifier.last_word(pieces) == "therapy"
    assert classifier.classify(pieces) == "other"


def test_last_word_strips_punctuation_and_case():
    assert TokenClassifier.last_word(tokens("And Um,", 10.0)) == "um"
    assert TokenClassifier.last_word([]) is None
