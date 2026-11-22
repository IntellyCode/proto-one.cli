from pydantic import BaseModel, Field


class SeedTraits(BaseModel):
    """The reply of the seed pass: six to ten starting traits read from the `core.md` essay."""

    traits: list[str] = Field(min_length=6, max_length=10)
