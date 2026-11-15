from typing import Literal

from pydantic import BaseModel, PositiveInt


class Recurrence(BaseModel):
    """A repeat rule as the reminder and calendar tools take it.

    The rule repeats every `interval` `frequency` units, on `weekdays` for a weekly rule, and
    ends after `count` times, on `until` (ISO date), or repeats forever when neither is
    given.
    """

    frequency: Literal["daily", "weekly", "monthly", "yearly"]
    interval: PositiveInt = 1
    weekdays: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] = []
    count: PositiveInt | None = None
    until: str | None = None
