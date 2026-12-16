import random
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

TimeWindow = Literal["morning", "afternoon", "evening", "any"]
Length = Literal["short", "long"]


class Phrase(BaseModel):
    """One opener line: its `text`, `language`, `time` window and `length`.

    A `long` phrase is the variant an utterance longer than the configured word count draws.
    """

    text: str
    language: str
    time: TimeWindow
    length: Length = "short"


def window(hour: int) -> TimeWindow:
    """Returns the time window of `hour`: morning 05-12, afternoon 12-18, evening 18-05."""
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 18:
        return "afternoon"
    return "evening"


class ReflexPhrases:
    """The opener phrases of a preset, per class, loaded from `path` and validated.

    `draw()` returns the template of one phrase of the class `label` whose language is `language`
    and whose time window is `any` or holds `hour`, or None when the class has no such phrase. An
    utterance of at least `long_words` words draws from the class's `long` phrases when it has
    any, and otherwise from its short ones. `templates()` returns every phrase template.
    """

    def __init__(self, path: Path, long_words: int) -> None:
        loaded = yaml.safe_load(path.read_text())
        self._phrases = {
            label: [Phrase.model_validate(phrase) for phrase in phrases]
            for label, phrases in loaded.items()
        }
        self._long_words = long_words

    @property
    def labels(self) -> list[str]:
        """The class labels, in file order."""
        return list(self._phrases)

    @property
    def silent(self) -> list[str]:
        """The classes without phrases, which open no reply."""
        return [label for label, phrases in self._phrases.items() if not phrases]

    def draw(
        self, label: str, hour: int, language: str, words: int, rng: random.Random
    ) -> str | None:
        """Returns one template of class `label` for `hour`, `language` and `words`, or None."""
        fitting = [
            phrase
            for phrase in self._phrases[label]
            if phrase.language == language and phrase.time in ("any", window(hour))
        ]
        longer = [phrase for phrase in fitting if phrase.length == "long"]
        if words >= self._long_words and longer:
            fitting = longer
        else:
            fitting = [phrase for phrase in fitting if phrase.length == "short"]
        return rng.choice(fitting).text if fitting else None

    def templates(self) -> list[str]:
        """Returns every phrase template of every class."""
        return [phrase.text for phrases in self._phrases.values() for phrase in phrases]
