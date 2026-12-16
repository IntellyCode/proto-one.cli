from typing import Literal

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
