from pydantic import BaseModel

from jarvis.sleep.sentence_verdict import SentenceVerdict


class SentenceVerdicts(BaseModel):
    """The reply of a sentence check: one verdict per numbered sentence."""

    verdicts: list[SentenceVerdict]
