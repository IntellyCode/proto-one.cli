from pydantic import BaseModel, Field


class FindingsConfig(BaseModel):
    """Waiting findings.

    A finding rides with a turn whose words reach `min_cosine` with its text.
    """

    min_cosine: float = Field(gt=0, lt=1)
