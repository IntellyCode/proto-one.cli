from pydantic import BaseModel


class JarvisTurn(BaseModel):
    """The turn of a session's transcript that holds the last message Jarvis sent.

    `report` is the turn's assistant text up to its `turn_duration` entry and `report_id` the
    `uuid` of its last text entry (empty when the turn holds no text yet). `ended` tells whether
    the turn holds its `turn_duration` entry. `owner_after` tells whether a turn the owner typed
    started after it; turns that peers or task notifications start leave it False.
    """

    report: str
    report_id: str
    ended: bool
    owner_after: bool
