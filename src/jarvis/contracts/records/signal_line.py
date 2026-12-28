from pydantic import BaseModel

from jarvis.contracts.literals import SignalTag


class SignalLine(BaseModel):
    """One `[tag]: text` line of the prompt paradigm.

    `label` is the person's name of a `Person` line and the name of a `Session` or `Agent` line,
    and `None` on every other line. `text` may span several lines.
    """

    tag: SignalTag
    label: str | None
    text: str
