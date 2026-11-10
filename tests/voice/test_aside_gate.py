from pathlib import Path

from jarvis.config import JarvisConfig
from jarvis.voice.aside_gate import AsideGate

VOICE = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").voice
SENTENCE = "I'm weighing whether maxmin preferences produce a kink at zero holding of an asset."


def gate(**update) -> AsideGate:
    return AsideGate(VOICE.model_copy(update=update))


def test_an_open_sentence_releases_nothing():
    subject = gate()
    subject.add("I'm weighing whether maxmin preferences produce a kink at zero holding")
    assert subject.take() is None


def test_the_first_complete_sentence_of_a_paragraph_releases_its_text_once():
    subject = gate()
    subject.add(SENTENCE + " Then I'm turning to")
    assert subject.take() == SENTENCE
    assert subject.take() is None


def test_a_short_sentence_waits_for_enough_words():
    subject = gate(excerpt_words=6)
    subject.add("Checking the kink. ")
    assert subject.take() is None
    subject.add(SENTENCE + "\n\n")
    assert subject.take() == f"Checking the kink. {SENTENCE}"


def test_max_asides_caps_the_requests_and_the_excerpt_is_the_tail():
    subject = gate(max_asides=2, excerpt_chars=40)
    for round_ in range(3):
        subject.add(SENTENCE + " ")
        excerpt = subject.take()
        assert (excerpt is None) is (round_ == 2)
        if excerpt is not None:
            assert excerpt == SENTENCE[-40:]


def test_the_first_excerpt_needs_only_the_validator_minimum():
    subject = gate(excerpt_words=12, min_words=2)
    subject.add("Two urns here.")
    assert subject.take(first=True) == "Two urns here."


def test_the_first_excerpt_takes_open_thinking():
    subject = gate(excerpt_words=12, min_words=2)
    subject.add("Two urns")
    assert subject.take(first=True) == "Two urns"


def test_a_later_excerpt_keeps_the_word_minimum():
    subject = gate(excerpt_words=12, min_words=2)
    subject.add("First excerpt here.")
    assert subject.take(first=True) == "First excerpt here."
    subject.add("Checking the kink. ")
    assert subject.take() is None
