from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

WEEKDAY_PATTERN = r"^(-?([1-9]|[1-4][0-9]|5[0-3]))?(mon|tue|wed|thu|fri|sat|sun)$"

Weekday = Annotated[str, StringConstraints(pattern=WEEKDAY_PATTERN)]
DayOfMonth = Annotated[int, Field(ge=-31, le=31)]
Month = Annotated[int, Field(ge=1, le=12)]
WeekOfYear = Annotated[int, Field(ge=-53, le=53)]
DayOfYear = Annotated[int, Field(ge=-366, le=366)]


class Recurrence(BaseModel):
    """A repeat rule as the reminder and calendar tools take it.

    It repeats every `interval` `frequency` units, narrowed by the lists; negative numbers count
    from the end. It ends after `count` times or on `until`, one of them, and repeats forever
    when both are left out.
    """

    frequency: Literal["daily", "weekly", "monthly", "yearly"] = Field(
        description="How often it repeats."
    )
    interval: int = Field(
        1, ge=1, description="How many units apart the repeats are; 1 by default."
    )
    weekdays: list[Weekday] = Field(
        [],
        description="The days it falls on, for example ['mon', 'thu'] in a weekly rule; a number "
        "before the day places it in the month or year of a monthly or yearly rule, for example "
        "['2tue'] for the second Tuesday and ['-1fri'] for the last Friday.",
    )
    days_of_month: list[DayOfMonth] = Field(
        [],
        description="The days of the month of a monthly rule, for example [1, 15]; -1 is the "
        "last day.",
    )
    months: list[Month] = Field(
        [],
        description="The months of a yearly rule, 1 for January to 12 for December, for example "
        "[3, 9].",
    )
    weeks_of_year: list[WeekOfYear] = Field(
        [],
        description="The weeks of the year of a yearly rule, for example [1, 27]; -1 is the last "
        "week.",
    )
    days_of_year: list[DayOfYear] = Field(
        [],
        description="The days of the year of a yearly rule, for example [100]; -1 is the last day.",
    )
    set_positions: list[DayOfYear] = Field(
        [],
        description="Which of each period's matching days count, for example weekdays ['mon', "
        "'tue', 'wed', 'thu', 'fri'] with set_positions [-1] for the last working day of the "
        "month.",
    )
    count: int = Field(None, ge=1, description="How many times it repeats in all.")
    until: str = Field(
        None, description="The last day it repeats, an ISO date, for example '2026-12-31'."
    )


RecurrenceArg = Annotated[
    Recurrence, Field(description="The repeat rule that carries the item into the future.")
]
