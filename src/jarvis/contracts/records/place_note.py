from pydantic import BaseModel


class PlaceNote(BaseModel):
    """A folder or file a worker noted, with what it holds."""

    path: str
    what: str
