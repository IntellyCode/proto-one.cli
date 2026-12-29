"""The arguments of the screen tools."""

from typing import Literal

from pydantic import Field

from jarvis.tools import Args


class Look(Args):
    """What to look at."""

    reason: str = Field(description="What you look for, in a few words.")
    scope: Literal["window", "screen"] = Field(
        "window",
        description="window for his front window, the default; screen for the whole display "
        "that window is on.",
    )


class Paste(Args):
    """Text for the field in front."""

    text: str = Field(
        min_length=1,
        description="The text exactly as it belongs in the field, with each line break as a "
        "newline.",
    )


class Copy(Args):
    """Text for the clipboard."""

    text: str = Field(
        min_length=1,
        description="The text to put on the clipboard, exactly as he will paste it.",
    )
