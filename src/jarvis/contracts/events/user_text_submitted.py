from pydantic import Field

from jarvis.contracts.events.event import Event
from jarvis.ids import new_id


class UserTextSubmitted(Event):
    """A line of text typed by the user in the terminal.

    `utterance_id` names the line, on the screen and in its turn record.
    """

    text: str
    utterance_id: str = Field(default_factory=lambda: new_id("U"))
