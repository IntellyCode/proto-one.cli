from zoneinfo import ZoneInfo

from pydantic import BaseModel


class TimeConfig(BaseModel):
    """Time zone name; an unset `timezone` uses the system local zone."""

    timezone: str | None

    @property
    def zone(self) -> ZoneInfo | None:
        """The zone of `timezone`; None stands for the system local zone."""
        return None if self.timezone is None else ZoneInfo(self.timezone)
