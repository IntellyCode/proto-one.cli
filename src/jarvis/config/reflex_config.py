from pydantic import BaseModel, Field


class ReflexConfig(BaseModel):
    """The reflex: a content-free opener that plays first when a turn commits.

    `enabled` switches it on; `threshold` is the probability a class reaches before its opener
    fires; `long_words` is the word count above which an utterance draws the long phrases.
    """

    enabled: bool
    threshold: float = Field(gt=0.0, le=1.0)
    long_words: int = Field(gt=0)
