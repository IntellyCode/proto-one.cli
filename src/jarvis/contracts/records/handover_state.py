from pydantic import BaseModel


class HandoverState(BaseModel):
    """The rolling context of one session owner: its summary, its lines and its pending lines.

    `pending` holds the lines queued for the next query: the responder's catch-up lines or the
    voice's unspoken lines.
    """

    summary: str | None
    lines: list[str]
    pending: list[str]
