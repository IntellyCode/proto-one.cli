from pydantic import BaseModel

from jarvis.contracts.literals import Lane


class SpokenClause(BaseModel):
    """One clause the voice puts into speech, with its lane and whether it is the opener.

    `opener` marks the line that takes the floor before the answer. `written` is the model's
    sentence as it wrote it, line breaks and punctuation included, and `None` for a clause that
    has no other form than `text`. `speech_id` is the id of the `speak` call the clause belongs
    to, None for a clause that belongs to no call.
    """

    text: str
    lane: Lane
    opener: bool = False
    written: str | None = None
    speech_id: str | None = None
