from pydantic import BaseModel


class Outcome(BaseModel):
    """The result of a write to an essay: whether it happened, and what the model is told.

    Args:
        done: True when the write happened; False when it was refused with nothing written.
        sentence: One or more sentences that say what happened and what to do next.
    """

    done: bool
    sentence: str
