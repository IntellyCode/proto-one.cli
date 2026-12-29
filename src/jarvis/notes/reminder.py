from pydantic import BaseModel


class Reminder(BaseModel):
    """A timed intention a reflector reply asks Jarvis to hold.

    Args:
        slug: The slug of the thread it serves, or its own name.
        at: The local time as `YYYY-MM-DD HH:MM`.
        text: What Jarvis says then.
    """

    slug: str
    at: str
    text: str
