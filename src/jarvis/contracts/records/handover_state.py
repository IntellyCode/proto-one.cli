from pydantic import BaseModel


class HandoverState(BaseModel):
    """The rolling context of one session owner: its summary, its lines and its pending lines.

    `pending` holds the lines queued for the next query: the responder's catch-up lines or the
    reflective self's queued thoughts. `subscribed` holds the ids of the tasks whose result
    starts a pass of the reflective self. `room` holds the reflective self's unread room lines
    and gathered notes. `point` holds the responder's latest transcript point, a session id and
    a message uuid, which a reload resumes. `seed_summary` and `seed_lines` are the summary and
    the carried lines the session at `point` opened with, which the resumed session's prompt
    carries again.
    """

    summary: str | None
    lines: list[str]
    pending: list[str]
    subscribed: list[str] = []
    room: list[str] = []
    point: tuple[str, str] | None = None
    seed_summary: str | None = None
    seed_lines: list[str] = []
