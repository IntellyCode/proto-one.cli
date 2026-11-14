from pydantic import BaseModel


class ReadChoice(BaseModel):
    """The file a read session chose to read: its absolute path."""

    path: str
