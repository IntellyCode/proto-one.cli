from typing import Literal

from pydantic import BaseModel


class LoggingConfig(BaseModel):
    """The log file's settings.

    `level` is the lowest level the file records: `INFO` holds events, decisions and errors;
    `DEBUG` adds the words Jarvis heard and spoke and the text its models wrote.
    """

    level: Literal["INFO", "DEBUG"]
