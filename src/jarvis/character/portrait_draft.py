from pydantic import BaseModel


class PortraitDraft(BaseModel):
    """The reply of the monthly portrait pass: three sentences on how Jarvis changed this month."""

    sentences: list[str]
