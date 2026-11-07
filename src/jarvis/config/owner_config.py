from pydantic import BaseModel


class OwnerConfig(BaseModel):
    """The owner's name, substituted for `{owner}` in prompts and used in code strings."""

    name: str
