from pydantic import BaseModel

from jarvis.contracts import ThoughtOutcome, ThoughtTarget


class ThoughtLabel(BaseModel):
    """The owner's reaction to the voiced or absorbed System 2 thought `thought_id`.

    `outcome` is what the reaction was and `target` what it is about. `quote` holds the owner's
    words, or None when the reaction is silence.
    """

    thought_id: str
    outcome: ThoughtOutcome
    target: ThoughtTarget
    quote: str | None = None
