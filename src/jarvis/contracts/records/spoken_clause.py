from pydantic import BaseModel

from jarvis.contracts.literals import Lane


class SpokenClause(BaseModel):
    """One clause the voice puts into speech, with its lane and whether it is the opener.

    `opener` marks the line that takes the floor before the answer.
    """

    text: str
    lane: Lane
    opener: bool = False
