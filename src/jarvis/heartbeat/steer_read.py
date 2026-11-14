from pydantic import BaseModel


class SteerRead(BaseModel):
    """One read a curiosity steer chose.

    The page relative to the root, its time, the reader's verdict on the idea, and the cues and
    text of its gist.
    """

    page: str
    ts: float
    on_subject: bool | None
    cues: list[str]
    gist: str | None
