from pydantic import BaseModel, ConfigDict


class Event(BaseModel):
    """Base of every bus event: an immutable model stamped with its wall-clock time."""

    model_config = ConfigDict(frozen=True)

    ts: float
