from pydantic import BaseModel


class AnswerUnit(BaseModel):
    """One complete sentence of the mind's answer, its trailing space included.

    `speech_id` is the id of the `speak` call the sentence belongs to, None for a sentence that
    belongs to no call.
    """

    text: str
    speech_id: str | None = None
