from pydantic import BaseModel


class PlaysAlongBatch(BaseModel):
    """The reply of the plays-along label: the humour turns the owner played along with."""

    plays_along: list[str]
