from typing import Literal

from pydantic import BaseModel, Field


class ReflexConfig(BaseModel):
    """The reflex: a content-free opener that plays first when a turn commits.

    `enabled` switches it on. `gate_threshold` is the speak probability the gate reaches before
    the reflex opens a reply; `class_threshold` is the probability the top speaking class reaches
    before its phrase plays, below it the family fallback plays. `long_words` is the word count
    at or above which an utterance draws the long phrases. `window_words` is the number of words
    the embedding reads (None reads the whole utterance) and `window` keeps its last words (`tail`)
    or its first and last halves (`head_tail`).
    """

    enabled: bool
    gate_threshold: float = Field(gt=0.0, le=1.0)
    class_threshold: float = Field(gt=0.0, le=1.0)
    long_words: int = Field(gt=0)
    window_words: int | None = Field(gt=0)
    window: Literal["tail", "head_tail"]
