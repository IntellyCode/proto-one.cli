from pydantic import BaseModel


class Evidence(BaseModel):
    """One quote a result rests on: the file, the line when known, and the quoted text."""

    path: str
    line: int | None = None
    quote: str
