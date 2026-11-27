import pytest

from jarvis.audio.sentence_count import count_sentences, ends_in_stop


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


@pytest.mark.parametrize(
    ("text", "ends"),
    [
        ("main branch.", True),
        ("main branch. ", True),
        ("Really?", False),
        ("Wait!", False),
        ("and then...", False),
        ("see e.g.", False),
        ("Ask Dr.", False),
        ("it costs 3.5", False),
        ("no full stop", False),
    ],
)
def test_a_text_ends_in_one_sentence_closing_full_stop(text, ends):
    assert ends_in_stop(text) is ends
