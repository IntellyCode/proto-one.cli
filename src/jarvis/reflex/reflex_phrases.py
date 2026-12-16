import random
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

TimeWindow = Literal["morning", "afternoon", "evening", "any"]
Length = Literal["short", "long"]
Family = Literal["done", "wait", "now", "silence"]
SPEAKING_FAMILIES = ("done", "wait", "now")


class Phrase(BaseModel):
    """One opener line: its `text`, `language`, `time` window and `length`.

    A `long` phrase is the variant an utterance longer than the configured word count draws.
    """

    text: str
    language: str
    time: TimeWindow
    length: Length = "short"


class Fallbacks(BaseModel):
    """The phrase of each speaking family, drawn when the class head is not sure of its class."""

    done: str
    wait: str
    now: str


class HeadClass(BaseModel):
    """One head class: its promise `family` and its opener `phrases`.

    A class of family `silence` has no phrases and opens no reply.
    """

    family: Family
    phrases: list[Phrase] = []


class PresetFile(BaseModel):
    """The reflex file of a preset: the fallback phrases and the classes."""

    fallbacks: Fallbacks
    classes: dict[str, HeadClass]


def window(hour: int) -> TimeWindow:
    """Returns the time window of `hour`: morning 05-12, afternoon 12-18, evening 18-05."""
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "evening"


class ReflexPhrases:
    """The opener phrases and fallbacks of a preset, loaded from `path` and validated.

    `family_of()` returns the promise family of a class and `fallback()` the phrase of a
    speaking family. `draw()` returns the template of one phrase of the class `label` whose
    language is `language` and whose time window is `any` or holds `hour`, or None when the class
    has no such phrase. An utterance of at least `long_words` words draws from the class's `long`
    phrases when it has any, and otherwise from its short ones. `templates()` returns every phrase
    template and every fallback.
    """

    def __init__(self, path: Path, long_words: int) -> None:
        loaded = PresetFile.model_validate(yaml.safe_load(path.read_text()))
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
