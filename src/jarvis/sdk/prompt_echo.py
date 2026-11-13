from pydantic import BaseModel


class PromptEcho(BaseModel):
    """The CLI took up one query; `text` is the query."""

    text: str
