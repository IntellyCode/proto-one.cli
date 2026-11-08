from pydantic import BaseModel


class ThinkingParagraph(BaseModel):
    """One complete paragraph of the mind's thinking text."""

    text: str
