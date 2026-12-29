from pydantic import BaseModel

from jarvis.notes.reminder import Reminder


class Applied(BaseModel):
    """What `Notes.apply` made of one reply.

    Args:
        written: The characters of each written block, by path, the reminder paths included.
        refused: The paths of the skills that are the owner's and stay as they are.
        reminders: The timed intentions for the caller to hold.
        overrides: How many lines of the memory file override a default.
    """

    written: dict[str, int]
    refused: list[str]
    reminders: list[Reminder]
    overrides: int
