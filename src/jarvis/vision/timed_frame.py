import numpy as np
from pydantic import BaseModel, ConfigDict


class TimedFrame(BaseModel):
    """One camera frame held in memory: wall-clock time and a read-only RGB uint8 array."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    ts: float
    rgb: np.ndarray
