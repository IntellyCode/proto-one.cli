import random
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

TimeWindow = Literal["morning", "afternoon", "evening", "any"]


class Phrase(BaseModel):
    """One opener line: its `text`, its `language` and the `time` window it belongs to."""

    text: str
    language: str
    time: TimeWindow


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
    and whose time window is `any` or holds `hour`, with `{owner}` as written, or None when the
    class has no such phrase. `templates()` returns every phrase template.
    """

    def __init__(self, path: Path) -> None:
        loaded = yaml.safe_load(path.read_text())
        self._phrases = {
            label: [Phrase.model_validate(phrase) for phrase in phrases]
            for label, phrases in loaded.items()
        }

    @property
    def labels(self) -> list[str]:
        """The class labels, in file order."""
        return list(self._phrases)

    def draw(self, label: str, hour: int, language: str, rng: random.Random) -> str | None:
        """Returns one template of class `label` for `hour` and `language`, or None."""
        fitting = [
            phrase.text
            for phrase in self._phrases[label]
            if phrase.language == language and phrase.time in ("any", window(hour))
        ]
        return rng.choice(fitting) if fitting else None

    def templates(self) -> list[str]:
        """Returns every phrase template of every class."""
        return [phrase.text for phrases in self._phrases.values() for phrase in phrases]
