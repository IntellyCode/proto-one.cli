import random
from pathlib import Path

import pytest

from jarvis.personality.preset import reflex_path
from jarvis.reflex.reflex_phrases import ReflexPhrases, window

PRESET = reflex_path(Path(__file__).parents[2] / "config", "jarvis")
LONG_WORDS = 40
CLASSES = [
    "greeting",
    "how_are_you",
    "presence_check",
    "task_action",
    "task_lookup",
    "task_delegate",
    "reminder",
    "go_ahead",
    "understood",
    "correction",
    "stop_enough",
    "thanks",
    "praise",
    "quick_question",
    "deep_question",
    "opinion_request",
    "status_question",
    "pushback",
    "statement",
    "sympathy",
    "clarify",
    "good_night",
    "goodbye",
    "silence_unfinished",
    "silence_not_for_me",
    "silence_backchannel",
]


FIXTURE = """\
fallbacks:
  done: "Very well, sir."
  wait: "One moment, sir."
  now: "Mm, I see, sir."
classes:
  greeting:
    family: done
    phrases:
      - {text: "Hello, sir.", language: en, time: any}
  silence_unfinished:
    family: silence
    phrases: []
"""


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
    assert phrases.draw("silence_unfinished", 10, "en", 3, random.Random(1)) is None


def test_the_silent_classes_are_the_classes_without_phrases(phrases):
    assert phrases.silent == [
        "silence_unfinished",
        "silence_not_for_me",
        "silence_backchannel",
    ]
    assert len(phrases.labels) == 26


def test_a_language_without_phrases_draws_none(phrases):
    assert phrases.draw("presence_check", 10, "de", 3, random.Random(1)) is None


def test_an_any_phrase_fits_every_hour(phrases):
    rng = random.Random(2)
    drawn = {
        phrases.draw("good_night", hour, "en", 3, rng) for hour in range(24) for _ in range(40)
    }
    assert drawn == {"Good night, sir.", "Sleep well, sir."}


def test_an_utterance_at_the_long_word_count_draws_the_long_phrase(phrases):
    drawn = phrases.draw("deep_question", 10, "en", LONG_WORDS, random.Random(1))
    assert drawn == "That's a lot to think through, sir. Give me a moment."


def test_an_utterance_above_the_long_word_count_draws_the_long_phrase(phrases):
    drawn = phrases.draw("opinion_request", 10, "en", LONG_WORDS + 1, random.Random(1))
    assert drawn == "That deserves a proper answer, sir. Allow me a moment to think it through."


def test_an_utterance_below_the_long_word_count_draws_a_short_phrase(phrases):
    rng = random.Random(1)
    drawn = {phrases.draw("statement", 10, "en", LONG_WORDS - 1, rng) for _ in range(60)}
    assert drawn == {"I see, sir.", "Mm, I see."}


def test_a_silence_class_with_phrases_is_refused(tmp_path):
    path = tmp_path / "reflex.yaml"
    phrase = '    phrases:\n      - {text: "Hm.", language: en, time: any}'
    path.write_text(FIXTURE.replace("    phrases: []", phrase))
    with pytest.raises(ValueError, match="silence_unfinished"):
        ReflexPhrases(path, LONG_WORDS)


def test_a_file_without_all_three_fallbacks_is_refused(tmp_path):
    path = tmp_path / "reflex.yaml"
    path.write_text(FIXTURE.replace("  wait: \"One moment, sir.\"\n", ""))
    with pytest.raises(ValueError, match="wait"):
        ReflexPhrases(path, LONG_WORDS)


def test_a_class_without_a_long_phrase_draws_its_short_phrases_when_long(phrases):
    rng = random.Random(4)
    drawn = {phrases.draw("presence_check", 10, "en", 99, rng) for _ in range(60)}
    assert drawn == {"Yes, sir.", "Here, sir.", "At your service, sir."}


def test_the_preset_names_the_classes_in_order(phrases):
    assert phrases.labels == CLASSES


def test_each_class_carries_the_promise_family_of_its_phrases(phrases):
    assert phrases.family_of("greeting") == "done"
    assert phrases.family_of("task_lookup") == "wait"
    assert phrases.family_of("clarify") == "now"
    assert phrases.family_of("silence_not_for_me") == "silence"
    assert phrases.family_of("silence_backchannel") == "silence"


def test_each_speaking_family_has_its_fallback_phrase(phrases):
    assert phrases.fallback("done") == "Very well, sir."
    assert phrases.fallback("wait") == "One moment, sir."
    assert phrases.fallback("now") == "Mm, I see, sir."


def test_every_template_is_listed(phrases):
    templates = phrases.templates()
    assert "On it, sir." in templates
    assert "Good evening, sir." in templates
    assert "Let me see, sir." in templates
    assert "Mm, I see, sir." in templates
    assert "Yes, sir?" not in templates
    assert not any("{owner}" in template for template in templates)
