from typing import Literal

from pydantic import BaseModel, PositiveInt


class LoggingConfig(BaseModel):
    """The log file's settings.

    `level` is the lowest level the file records: `INFO` holds events, decisions and errors;
    `DEBUG` adds the words Jarvis heard and spoke and the text its models wrote.
    `tool_result_chars` is how many characters of each tool result of System 1 and System 2 the
    debug log keeps.
    """

    level: Literal["INFO", "DEBUG"]
    tool_result_chars: PositiveInt
