from pydantic import BaseModel


class Line(BaseModel):
    """One speech line of the owner's, as System 1 reads it.

    `text` holds the words, `typed` marks a line typed at the keyboard, and `unsure` are the words
    heard with low confidence.
    """

    text: str
    typed: bool = False
    unsure: list[str] = []
