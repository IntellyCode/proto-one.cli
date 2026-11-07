from pydantic import BaseModel


class TimeConfig(BaseModel):
    """Time zone name; an unset `timezone` uses the system local zone."""

    timezone: str | None
