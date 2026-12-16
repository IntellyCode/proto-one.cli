from typing import Literal

from pydantic import BaseModel, Field


class ReflexConfig(BaseModel):
    """The reflex: a content-free opener that plays first when a turn commits.

    `enabled` switches it on; `threshold` is the probability a class reaches before its opener
    fires; `long_words` is the word count at or above which an utterance draws the long phrases;
    `window_words` is the number of words the embedding reads (None reads the whole utterance)
    and `window` keeps its last words (`tail`) or its first and last halves (`head_tail`).
    """

    enabled: bool
    threshold: float = Field(gt=0.0, le=1.0)
    long_words: int = Field(gt=0)
    window_words: int | None = Field(gt=0)
    window: Literal["tail", "head_tail"]
