from typing import ClassVar

from pydantic import BaseModel, ConfigDict


class Event(BaseModel):
    """Base of every bus event: an immutable model stamped with its wall-clock time.

    A `lossy` event is telemetry: a full subscription drops its oldest lossy event first.
    """

    model_config = ConfigDict(frozen=True)

    lossy: ClassVar[bool] = False

    ts: float
