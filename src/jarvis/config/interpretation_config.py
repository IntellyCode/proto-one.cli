from datetime import time

from pydantic import BaseModel, Field, field_validator


class InterpretationConfig(BaseModel):
    """Interpretation runs: the interpretations Jarvis writes on how he and the owner work together.

    `enabled` switches it on. `at` is the local time of day of the nightly run, written `HH:MM`;
    a whole number is read as minutes after midnight, which is what YAML makes of an unquoted
    `22:00`. `max_running` is the most interpretations written at once. `budget_usd` is the USD cap
    of one
    session, so a run costs up to this for each of its sessions.
    """

    enabled: bool
    at: time
    max_running: int = Field(ge=1)
    budget_usd: float = Field(gt=0)

    @field_validator("at", mode="before")
    @classmethod
    def _minutes_of_the_day(cls, at: object) -> object:
        return time(*divmod(at, 60)) if type(at) is int else at
