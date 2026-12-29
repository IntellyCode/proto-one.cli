from pydantic import BaseModel


class OwnerWords(BaseModel):
    """The owner's turns on the record from a time on.

    Args:
        turns: Their count.
        chars: The sum of their text lengths in characters.
        first: The start of the first of them in epoch seconds, None when there are none.
        last: The start of the last of them, None when there are none.
    """

    turns: int
    chars: int
    first: float | None
    last: float | None
