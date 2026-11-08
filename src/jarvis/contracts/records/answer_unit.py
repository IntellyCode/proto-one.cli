from pydantic import BaseModel


class AnswerUnit(BaseModel):
    """One complete sentence of the mind's answer, its trailing space included."""

    text: str
