import random
from collections import Counter
from pathlib import Path

from tools.build_reflex_dataset import first_sentence, opener_label
from tools.reflex_examples import generated

from jarvis.personality.preset import reflex_path
from jarvis.reflex.reflex_phrases import ReflexPhrases


def test_every_generated_class_is_a_preset_class():
    counts = Counter(label for _, label in generated(random.Random(7)))
    labels = ReflexPhrases(reflex_path(Path(__file__).parents[2] / "config", "jarvis"), 40).labels
    assert set(counts) <= set(labels)
    assert all(count >= 16 for count in counts.values())


def test_unfinished_examples_end_without_a_sentence_mark():
    texts = [text for text, label in generated(random.Random(7)) if label == "silence_unfinished"]
    unfinished = [text for text in texts if text.lower().endswith(("and", "the", "so"))]
    assert unfinished
    assert all(text[-1] not in ".?!" for text in unfinished)


def test_the_first_sentence_of_a_reply_ends_at_its_first_mark():
    assert first_sentence("On it. Checking the calendar now.") == "On it."
    assert first_sentence("Six minutes, the pasta") == "Six minutes, the pasta"


def test_openers_map_to_the_reflex_classes():
    assert opener_label("Good morning, Denis.", "Good morning, Jarvis.") == "greeting"
    assert opener_label("Yes, I'm here.", "You there?") == "presence"
    assert opener_label("Checking.", "Open my calendar.") == "task_ack"
    assert opener_label("Understood.", "From now on be brief.") == "understood"
    assert opener_label("You're welcome.", "Thanks.") == "thanks_received"
    assert opener_label("Good night.", "Night, Jarvis.") == "good_night"
    assert opener_label("Goodbye.", "Bye.") == "goodbye"
    assert opener_label("Six minutes.", "How long is the pasta?") == "silence"
