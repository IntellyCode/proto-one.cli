from typing import Any, Literal

from pydantic import BaseModel, field_validator


class FloorLine(BaseModel):
    """The fast voice's verdict on a turn: its lane and the line Jarvis says first.

    For `social`, `say` is the whole reply; for `mind`, `say` takes the floor while the mind
    answers. Every lane other than `social` reads as `mind`.
    """

    lane: Literal["social", "mind"]
    say: str

    @field_validator("lane", mode="before")
    @classmethod
    def _lane(cls, value: Any) -> str:
        return "social" if value == "social" else "mind"
