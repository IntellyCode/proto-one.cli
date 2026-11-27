import re

ESCAPES = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-Z\\-_]"
)
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
TAB = "    "


def clean(text: str) -> str:
    """Returns `text` fit for the terminal: escape sequences drop, tabs become spaces.

    A carriage return starts a new line, and the other control characters drop, so every
    character left occupies the cells the layout counts for it.
    """
    text = ESCAPES.sub("", text).replace("\r\n", "\n").replace("\r", "\n")
    return CONTROLS.sub("", text.replace("\t", TAB))
