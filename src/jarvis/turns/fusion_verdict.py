from typing import Literal

from pydantic import BaseModel

from jarvis.contracts import EndOfTurnMode


class FusionVerdict(BaseModel):
    """The decision of one fusion tick; `mode` is set on a commit."""

    action: Literal["wait", "commit", "hold"]
    mode: EndOfTurnMode | None
    reason: str
