from pydantic import BaseModel


class SelfModelBlock(BaseModel):
    """Self-model lines for a prompt and the memory ids they render, in line order."""

    text: str
    ids: list[str]
