from typing import Annotated, Literal

from pydantic import BaseModel, Field, PositiveInt, StringConstraints

WEEKDAY_PATTERN = r"^(-?([1-9]|[1-4][0-9]|5[0-3]))?(mon|tue|wed|thu|fri|sat|sun)$"

Weekday = Annotated[str, StringConstraints(pattern=WEEKDAY_PATTERN)]
DayOfMonth = Annotated[int, Field(ge=-31, le=31)]
Month = Annotated[int, Field(ge=1, le=12)]
WeekOfYear = Annotated[int, Field(ge=-53, le=53)]
DayOfYear = Annotated[int, Field(ge=-366, le=366)]


class Recurrence(BaseModel):
    """A repeat rule as the reminder and calendar tools take it.

    The rule repeats every `interval` `frequency` units. `weekdays` holds days such as `tue`, or
    with a position in the month or year such as `2tue` (the second Tuesday) and `-1fri` (the
    last Friday). `days_of_month`, `months`, `weeks_of_year` and `days_of_year` narrow the
    repeats; negative numbers count from the end. `set_positions` picks occurrences out of each
    period's set, for example -1 for the last weekday of the month. The rule ends after `count`
    times, on `until` (ISO date), or repeats forever when neither is given.
    """

    frequency: Literal["daily", "weekly", "monthly", "yearly"]
    interval: PositiveInt = 1
    weekdays: list[Weekday] = []
    days_of_month: list[DayOfMonth] = []
    months: list[Month] = []
    weeks_of_year: list[WeekOfYear] = []
    days_of_year: list[DayOfYear] = []
    set_positions: list[DayOfYear] = []
    count: PositiveInt | None = None
    until: str | None = None


def _numbers(description: str, low: int, high: int) -> dict:
    return {
        "type": "array",
        "items": {"type": "integer", "minimum": low, "maximum": high},
        "description": description,
    }


RECURRENCE = {
    "type": "object",
    "description": "The repeat rule that carries the item into the future.",
    "properties": {
        "frequency": {
            "type": "string",
            "enum": ["daily", "weekly", "monthly", "yearly"],
            "description": "How often it repeats.",
        },
        "interval": {
            "type": "integer",
            "minimum": 1,
            "description": "How many units apart the repeats are; 1 by default.",
        },
        "weekdays": {
            "type": "array",
            "items": {"type": "string", "pattern": WEEKDAY_PATTERN},
            "description": "The days it falls on, for example ['mon', 'thu'] in a weekly rule; "
            "a number before the day places it in the month or year of a monthly or yearly "
            "rule, for example ['2tue'] for the second Tuesday and ['-1fri'] for the last "
            "Friday.",
        },
        "days_of_month": _numbers(
            "The days of the month of a monthly rule, for example [1, 15]; -1 is the last day.",
            -31,
            31,
        ),
        "months": _numbers(
            "The months of a yearly rule, 1 for January to 12 for December, for example [3, 9].",
            1,
            12,
        ),
        "weeks_of_year": _numbers(
            "The weeks of the year of a yearly rule, for example [1, 27]; -1 is the last week.",
            -53,
            53,
        ),
        "days_of_year": _numbers(
            "The days of the year of a yearly rule, for example [100]; -1 is the last day.",
            -366,
            366,
        ),
        "set_positions": _numbers(
            "Which of each period's matching days count, for example weekdays ['mon', 'tue', "
            "'wed', 'thu', 'fri'] with set_positions [-1] for the last working day of the "
            "month.",
            -366,
            366,
        ),
        "count": {
            "type": "integer",
            "minimum": 1,
            "description": "How many times it repeats in all.",
        },
        "until": {
            "type": "string",
            "description": "The last day it repeats, an ISO date, for example '2026-12-31'.",
        },
    },
    "required": ["frequency"],
}
