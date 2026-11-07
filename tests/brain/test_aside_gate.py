from pathlib import Path

from jarvis.brain.aside_gate import AsideGate
from jarvis.config import JarvisConfig

NARRATOR = JarvisConfig.load(Path(__file__).parents[2] / "config" / "jarvis.yaml").narrator
SENTENCE = "I'm weighing whether maxmin preferences produce a kink at zero holding of an asset."


def gate(**update) -> AsideGate:
    return AsideGate(NARRATOR.model_copy(update=update))


def test_an_open_sentence_releases_nothing():
    subject = gate()
    subject.add("I'm weighing whether maxmin preferences produce a kink at zero holding")
    assert subject.take() is None


def test_the_first_complete_sentence_of_a_paragraph_releases_its_text_once():
    subject = gate()
    subject.add(SENTENCE + " Then I'm turning to")
    assert subject.take() == SENTENCE
    assert subject.take() is None
    assert (subject.deltas, subject.chars) == (1, len(SENTENCE + " Then I'm turning to"))


def test_a_short_sentence_waits_for_enough_words():
    subject = gate()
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
