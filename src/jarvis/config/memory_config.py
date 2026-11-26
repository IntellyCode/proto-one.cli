from pydantic import BaseModel


class MemoryConfig(BaseModel):
    """The text embedding model that indexes every stored turn."""

    embed_model: str
