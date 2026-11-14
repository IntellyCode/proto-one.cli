from pathlib import Path

from pydantic import BaseModel

from jarvis.heartbeat.steer import Steer


class ReadStart(BaseModel):
    """Where one heartbeat read starts.

    A steer's starting page relative to the root with its steer, or neither for a read whose
    model chooses what to read.
    """

    page: Path | None
    steer: Steer | None
