from pydantic import BaseModel, PositiveInt, model_validator

LOG_STEM = "jarvis"
"""The health log is `<LOG_STEM>.log` in `data/logs/`, and its rotated files keep the stem."""
DEBUG_LOG_STEM = "debug"
"""The debug record is `<DEBUG_LOG_STEM>.log`, which holds speech off the record too."""


class LoggingConfig(BaseModel):
    """The log settings: the health log, the debug record and their retention.

    `jarvis.log` holds INFO and above. `debug` adds `debug.log`, which holds every DEBUG line.
    `keep_days` is the age after which a log file is deleted, `max_total_mb` the size that
    `data/logs/` is trimmed to, and `file_mb` the size at which a log file rotates.
    """

    debug: bool
    keep_days: PositiveInt
    max_total_mb: PositiveInt
    file_mb: PositiveInt

    @model_validator(mode="after")
    def _budget_holds_four_files(self) -> "LoggingConfig":
        if self.file_mb * 4 > self.max_total_mb:
            raise ValueError("logging.file_mb times 4 must not exceed logging.max_total_mb")
        return self
