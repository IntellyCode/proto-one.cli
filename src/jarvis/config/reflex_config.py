from pydantic import BaseModel


class ReflexConfig(BaseModel):
    """The reflex: a content-free opener that plays first when a turn commits.

    `enabled` switches it on.
    """

    enabled: bool
