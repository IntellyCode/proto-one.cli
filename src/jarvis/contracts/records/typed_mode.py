from pydantic import BaseModel


class TypedMode(BaseModel):
    """Whether Jarvis answers in text.

    `on` turns True when a typed line arrives and False when a spoken turn commits; it is False
    at startup. One instance is shared by the commit sequence, which sets it, and the speech
    router, which reads it for every reply.
    """

    on: bool = False
