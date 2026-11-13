from pydantic import BaseModel


class PulseCard(BaseModel):
    """One part of the system on the pulse panel.

    `title` names the part, `model` is the model it last ran with, `now` says what it does and
    `last` when it last ran. `why` is an optional third sentence. `active` marks a part at work
    this moment.
    """

    title: str
    model: str
    now: str
    last: str
    active: bool = False
    why: str = ""
