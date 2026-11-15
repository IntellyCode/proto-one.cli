from typing import Literal

from pydantic import BaseModel


class PanelEvent(BaseModel):
    """One event from the panel helper to Jarvis, sent as one JSON line.

    `ready` (seq 0) reports a started helper with its count of displays; `shown`, `hidden`,
    `error` and `bye` answer the command with the same `seq`; `closed` reports the owner closing
    the panel `panel` while it showed the content of command `seq`. An `error` carries
    `no_display` or `load: <reason>` in `message`. `hidden` (the answer to `release`) and `closed`
    carry `frame`, the content rectangle `[x, y, width, height]` of the panel that left the
    screen; it is empty when the helper held no such panel.
    """

    event: Literal["ready", "shown", "hidden", "closed", "error", "bye"]
    seq: int
    panel: str = ""
    displays: int = 0
    message: str = ""
    frame: list[float] = []
