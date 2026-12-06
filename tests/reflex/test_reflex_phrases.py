import random
from pathlib import Path

import pytest

from jarvis.personality.preset import reflex_path
from jarvis.reflex.reflex_phrases import ReflexPhrases, window

PRESET = reflex_path(Path(__file__).parents[2] / "config", "jarvis")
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
    return ReflexPhrases(PRESET)


@pytest.mark.parametrize(
    ("hour", "greetings"),
    [
        (8, {"Good morning, {owner}.", "Good morning."}),
        (15, {"Good afternoon, {owner}.", "Good afternoon."}),
        (23, {"Good evening, {owner}.", "Good evening."}),
        (3, {"Good evening, {owner}.", "Good evening."}),
    ],
)
def test_a_greeting_draws_from_the_time_window_of_the_hour(phrases, hour, greetings):
    rng = random.Random(1)
    drawn = {phrases.draw("greeting", hour, "en", rng) for _ in range(60)}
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
    assert phrases.draw("silence", 10, "en", random.Random(1)) is None


def test_a_language_without_phrases_draws_none(phrases):
    assert phrases.draw("presence", 10, "de", random.Random(1)) is None


def test_an_any_phrase_fits_every_hour_and_keeps_the_owner_placeholder(phrases):
    rng = random.Random(2)
    assert {phrases.draw("good_night", hour, "en", rng) for hour in range(24)} == {
        "Good night, {owner}."
    }


def test_the_preset_names_the_nine_classes_in_order(phrases):
    assert phrases.labels == CLASSES


def test_every_template_is_listed(phrases):
    templates = phrases.templates()
    assert "On it." in templates
    assert "Good evening, {owner}." in templates
    assert len(templates) == 23
