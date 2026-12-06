from pydantic import BaseModel


class MemoryConfig(BaseModel):
    """The text embedding model behind the address classifier."""

    embed_model: str
