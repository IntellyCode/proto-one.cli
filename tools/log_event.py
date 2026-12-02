from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal[
    "transition",
    "floor",
    "aside",
    "mind_answer",
    "starting",
    "started",
    "stopped",
    "event",
    "other",
]


class LogEvent(BaseModel):
    """One parsed line of `jarvis.log` or `debug.log`.

    `value` holds the new turn state for a transition and the bridge line for a floor event;
    `elapsed_s` holds the seconds the app reports from its commit to the floor line. `fields`
    holds the `k=v` pairs of the message with each value as written, so a repr-quoted string
    keeps its quotes.
    """

    ts: float
    level: str
    kind: Kind
    message: str
    value: str | None = None
    previous: str | None = None
    elapsed_s: float | None = None
    fields: dict[str, str] = Field(default_factory=dict)
