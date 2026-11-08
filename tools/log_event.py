from typing import Literal

from pydantic import BaseModel

Kind = Literal[
    "transition",
    "floor",
    "aside",
    "mind_answer",
    "started",
    "stopped",
    "other",
]


class LogEvent(BaseModel):
    """One parsed line of `jarvis.log`.

    `value` holds the new turn state for a transition and the bridge line for a floor event;
    `elapsed_s` holds the seconds the app reports from its commit to the floor line.
    """

    ts: float
    level: str
    kind: Kind
    message: str
    value: str | None = None
    previous: str | None = None
    elapsed_s: float | None = None
