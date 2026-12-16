import random
from pathlib import Path

import pytest

from jarvis.personality.preset import reflex_path
from jarvis.reflex.reflex_phrases import ReflexPhrases, window

PRESET = reflex_path(Path(__file__).parents[2] / "config", "jarvis")
LONG_WORDS = 40
CLASSES = [
    "greeting",
    "presence",
    "task_ack",
    "understood",
    "thinking",
    "thanks_received",
    "goodbye",
    "good_night",
    "silence",
]


@pytest.fixture
def phrases() -> ReflexPhrases:
    return ReflexPhrases(PRESET, LONG_WORDS)


@pytest.mark.parametrize(
    ("hour", "greetings"),
    [
        (8, {"Good morning, sir.", "Hello, sir."}),
        (15, {"Good afternoon, sir.", "Hello, sir."}),
        (23, {"Good evening, sir.", "Hello, sir."}),
        (3, {"Good evening, sir.", "Hello, sir."}),
    ],
)
def test_a_greeting_draws_from_the_time_window_of_the_hour(phrases, hour, greetings):
    rng = random.Random(1)
    drawn = {phrases.draw("greeting", hour, "en", 3, rng) for _ in range(60)}
    assert drawn == greetings


def test_the_windows_split_the_day_at_five_twelve_and_eighteen():
    assert [window(hour) for hour in (4, 5, 11, 12, 17, 18, 0)] == [
        "evening",
        "morning",
        "morning",
        "afternoon",
        "afternoon",
        "evening",
        "evening",
    ]


def test_a_class_without_phrases_draws_none(phrases):
    assert phrases.draw("silence", 10, "en", 3, random.Random(1)) is None


def test_a_language_without_phrases_draws_none(phrases):
    assert phrases.draw("presence", 10, "de", 3, random.Random(1)) is None


def test_an_any_phrase_fits_every_hour(phrases):
    rng = random.Random(2)
    drawn = {
        phrases.draw("good_night", hour, "en", 3, rng) for hour in range(24) for _ in range(40)
    }
    assert drawn == {"Good night, sir.", "Sleep well, sir."}


def test_an_utterance_over_the_long_word_count_draws_the_long_phrase(phrases):
    drawn = phrases.draw("thinking", 10, "en", LONG_WORDS + 1, random.Random(1))
    assert drawn == "That's a lot to think through, sir. Give me a moment."


def test_an_utterance_at_the_long_word_count_draws_a_short_phrase(phrases):
    drawn = phrases.draw("thinking", 10, "en", LONG_WORDS, random.Random(1))
    assert drawn == "Hmm, let me think, sir."


def test_a_class_without_a_long_phrase_draws_its_short_phrases_when_long(phrases):
    rng = random.Random(4)
    drawn = {phrases.draw("presence", 10, "en", 99, rng) for _ in range(60)}
    assert drawn == {"Yes, sir.", "Here, sir.", "At your service, sir."}


def test_the_preset_names_the_nine_classes_in_order(phrases):
    assert phrases.labels == CLASSES


def test_every_template_is_listed(phrases):
    templates = phrases.templates()
    assert "On it, sir." in templates
    assert "Good evening, sir." in templates
    assert len(templates) == 22
    assert not any("{owner}" in template for template in templates)
