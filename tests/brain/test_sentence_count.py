import pytest

from jarvis.brain.sentence_count import count_sentences


@pytest.mark.parametrize(
    ("text", "count"),
    [
        ("", 0),
        ("e.g. this", 0),
        ("I.e. that.", 1),
        ("Use it, e. g. now and then.", 1),
        ("3.5 volts.", 1),
        ("Version v2.1 works.", 1),
        ("Dr. Ruiz said so. Then left.", 2),
        ("Really?! Yes.", 2),
        ("What? Why!", 2),
        ("Mr. and Mrs. Lee, Prof. Kim and St. Anne came", 0),
        ("Apples, pears, etc. Then more.", 1),
        ("I said no. Then left.", 2),
        ("See No. 5 for it.", 1),
        ("Hmm... right.", 2),
    ],
)
def test_count_sentences(text, count):
    assert count_sentences(text) == count
