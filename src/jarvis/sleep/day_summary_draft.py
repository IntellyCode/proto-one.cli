from pydantic import BaseModel


class DaySummaryDraft(BaseModel):
    """The reply of the daily pass: the day's summary and, when one is due, a reflection.

    `text` is None on a day without session episodes and `reflection` is None when none is due;
    `importance` rates the day on a 1 to 10 scale.
    """

    text: str | None
    topics: list[str]
    importance: int
    reflection: str | None
