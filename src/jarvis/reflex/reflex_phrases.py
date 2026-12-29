import random
from pathlib import Path

import yaml

from jarvis.reflex.head_class import Family
from jarvis.reflex.phrase import TimeWindow
from jarvis.reflex.preset_file import PresetFile

SPEAKING_FAMILIES = ("done", "wait", "now")


def window(hour: int) -> TimeWindow:
    """Returns the time window of `hour`: morning 05-12, afternoon 12-18, evening 18-05."""
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "evening"


LONG_WORDS = 30
"""The word count of an utterance from which it draws the long phrases of its class."""


class ReflexPhrases:
    """The opener phrases and fallbacks of a preset, loaded from `path` and validated.

    `family_of()` returns the promise family of a class and `fallback()` the phrase of a
    speaking family. `draw()` returns the template of one phrase of the class `label` whose
    language is `language` and whose time window is `any` or holds `hour`, or None when the class
    has no such phrase. An utterance of at least `long_words` words draws from the class's `long`
    phrases when it has any, and otherwise from its short ones. `templates()` returns every phrase
    template and every fallback.
    """

    def __init__(self, path: Path, long_words: int = LONG_WORDS) -> None:
        loaded = PresetFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        for label, head_class in loaded.classes.items():
            if (head_class.family == "silence") != (not head_class.phrases):
                raise ValueError(f"Class {label} holds phrases exactly when it speaks")
        self._classes = loaded.classes
        self._fallbacks = loaded.fallbacks.model_dump()
        self._long_words = long_words

    @property
    def labels(self) -> list[str]:
        """The class labels, in file order."""
        return list(self._classes)

    @property
    def silent(self) -> list[str]:
        """The classes of family `silence`, which open no reply."""
        return [label for label, head in self._classes.items() if head.family == "silence"]

    def family_of(self, label: str) -> Family:
        """Returns the promise family of class `label`."""
        return self._classes[label].family

    def fallback(self, family: str) -> str:
        """Returns the fallback phrase of the speaking family `family`."""
        return self._fallbacks[family]

    def draw(
        self, label: str, hour: int, language: str, words: int, rng: random.Random
    ) -> str | None:
        """Returns one template of class `label` for `hour`, `language` and `words`, or None."""
        fitting = [
            phrase
            for phrase in self._classes[label].phrases
            if phrase.language == language and phrase.time in ("any", window(hour))
        ]
        longer = [phrase for phrase in fitting if phrase.length == "long"]
        if words >= self._long_words and longer:
            fitting = longer
        else:
            fitting = [phrase for phrase in fitting if phrase.length == "short"]
        return rng.choice(fitting).text if fitting else None

    def templates(self) -> list[str]:
        """Returns every phrase template of every class and every fallback."""
        phrases = [phrase.text for head in self._classes.values() for phrase in head.phrases]
        return [*phrases, *self._fallbacks.values()]
