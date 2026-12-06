from pydantic import BaseModel, Field


class ReflexConfig(BaseModel):
    """The reflex: a content-free opener that plays first when a turn commits.

    `enabled` switches it on; `threshold` is the probability a class reaches before its opener
    fires.
    """

    enabled: bool
    threshold: float = Field(gt=0.0, le=1.0)
